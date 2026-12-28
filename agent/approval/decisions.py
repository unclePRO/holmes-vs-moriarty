"""Record a human decision, or send the case back for one more look. An approval is a record; it runs nothing."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import importlib
import json
import re

from agent.approval.package import build_package, seal_status
from agent.approval.safety_scan import scan
from agent.safety.masking import mask_text
from agent.safety.selftest import bundle_hash
from agent.safety.tripwire import sanitize_untrusted
from agent.tools import BundleAdapter, ToolError

STATES = {"approve": "approved", "reject": "rejected", "send_back": "needs_investigation"}
QUESTIONS = ("recent_changes", "config", "data", "dependency", "other")
MAX_EXTRA_READS = 4


class ApprovalError(ValueError):
    """A decision that is not allowed. The page may hide a button, but this is what refuses."""


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def decision_chain_intact(package: dict) -> bool:
    """Detects a casual edit of the decision list. Someone who can rewrite the whole file can still rebuild it."""
    approval = package.get("approval") or {}
    decisions = approval.get("decisions") or []
    linked = all(item.get("prev_decision_sha256") == (_digest(decisions[index - 1]) if index else "")
                 for index, item in enumerate(decisions))
    current = [item for item in decisions if item.get("revision") == package.get("revision")]
    if current:
        stored = (package.get("seal") or {}).get("package_sha256")
        return linked and approval.get("state") == STATES.get(current[-1].get("decision")) and current[-1].get("package_sha256") == stored
    return linked and approval.get("state") in ("proposed", "not_applicable")


def _refuse_unsafe_approval(package, bundle_path) -> None:
    proposal, checks = package.get("proposal") or {}, package.get("verification") or {}
    state = (package.get("approval") or {}).get("state")
    if bundle_path is None:
        raise ApprovalError("bundle_path is required to approve a package.")
    if state != "proposed":
        raise ApprovalError(f"A package that is {state} cannot be approved.")
    seal = seal_status(package, bundle_path)
    if not seal["package"]:
        raise ApprovalError("Package seal is stale: the content changed after it was sealed.")
    if not seal["bundle"]:
        raise ApprovalError("Bundle seal is stale: the evidence changed after the package was sealed.")
    if (package.get("diagnosis") or {}).get("status") != "diagnosed" or proposal.get("actionable") is not True:
        raise ApprovalError("There is no approvable fix in this package.")
    if proposal.get("applied") is not False:
        raise ApprovalError("The proposal is not marked applied=False.")
    failed = [name for name in ("evidence_ok", "safety_ok", "gate_rechecked") if checks.get(name) is not True]
    if failed:
        raise ApprovalError(f"The package failed its checks: {', '.join(failed)}.")
    if scan(proposal):
        raise ApprovalError("The proposal contains unsafe content.")


def decide(package: dict, decision: str, reviewer: str, comment: str = "", *, bundle_path=None, question_type: str | None = None) -> dict:
    """Return a copy of the package with the decision recorded. The sealed content is never edited."""
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ApprovalError("Reviewer name is required.")
    if decision not in STATES:
        raise ApprovalError(f"Unknown decision: {str(decision)[:40]!r}")
    state = (package.get("approval") or {}).get("state")
    if state in ("approved", "rejected"):
        raise ApprovalError(f"This revision is already {state}. Only a new revision can be decided again.")
    if not decision_chain_intact(package):
        raise ApprovalError("The decision history was edited.")
    if decision == "send_back" and state == "not_applicable":
        raise ApprovalError("A false alarm has nothing to send back.")
    if decision == "approve":
        _refuse_unsafe_approval(package, bundle_path)

    name, name_flags = sanitize_untrusted(" ".join(mask_text(reviewer).split())[:120], "reviewer_name")
    text, text_flags = sanitize_untrusted(mask_text(comment or "")[:4000], "reviewer_comment")
    updated = copy.deepcopy(package)
    history = updated["approval"]["decisions"]
    entry = {"decision": decision, "reviewer": name, "comment": text, "revision": package["revision"],
             "time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "package_sha256": package["seal"]["package_sha256"],
             "bundle_sha256": bundle_hash(bundle_path) if bundle_path is not None else None,
             "prev_decision_sha256": _digest(history[-1]) if history else "", "flags": [*name_flags, *text_flags]}
    if question_type:
        entry["question_type"] = question_type
    history.append(entry)
    updated["approval"]["state"] = STATES[decision]
    updated["approval"].pop("error", None)
    return updated


def extra_reads(question_type: str, trace: dict, bundle_path) -> list[dict]:
    """Fixed read-only calls for a question type. The reviewer's comment never reaches a tool."""
    adapter = BundleAdapter(bundle_path)

    def files(folder, limit):
        try:
            found = sorted(path for path in adapter.directory(folder).iterdir() if path.is_file() and not path.is_symlink())
        except ToolError:
            return []
        return [path.relative_to(adapter.root).as_posix() for path in found][-limit:]

    def heads(folder, limit):
        return [("read_file_head", {"path": path}) for path in files(folder, limit)]

    calls = trace.get("tool_calls") or []
    commits = [commit for call in calls if call.get("tool") == "git_log" for commit in re.findall(r"^([0-9a-f]{40}) ", str(call.get("output")), re.M)]
    wanted = {
        "recent_changes": [*heads("changes", 2), *(("git_show", {"commit": commit}) for commit in commits[:3]), ("git_log", {"n": 10})],
        "config": [*(("read_config", {"path": path}) for path in files("config", 3)), ("git_log", {"n": 10})],
        "data": [*heads("data", 2), ("read_metrics", {}), ("read_runs", {"n": 10}), *heads("tables", 1)],
        "dependency": [("lineage", {}), *(("read_logs", {"file": path, "n": 100}) for path in files("logs", 3)), ("read_metrics", {})],
        "other": [*heads("tickets", 2), *heads("changes", 1), ("list_files", {})],
    }[question_type]
    done = [(call.get("tool"), call.get("args")) for call in calls if call.get("ok")]
    new = [read for read in wanted if read not in done]
    return [{"tool": tool, "args": args} for tool, args in (new or wanted)[:MAX_EXTRA_READS]]


def _role_1(module: str, name: str):
    """Role 1's functions are looked up when needed, so this package works before that part is merged."""
    try:
        found = getattr(importlib.import_module(module), name, None) or importlib.import_module(f"{module}.{name}")
    except ModuleNotFoundError as error:
        raise ApprovalError(f"{module}.{name} is not available yet.") from error
    return found if callable(found) else getattr(found, name)


def _check_history(old: dict, merged: dict) -> list[int]:
    """Old calls must come back untouched and new ones must have new numbers. Returns the new numbers."""
    before, after = old.get("tool_calls") or [], merged.get("tool_calls") or []
    if after[:len(before)] != before:
        raise ValueError("earlier tool calls were changed")
    used = [call["call_id"] for call in [old.get("alert_read") or {}, *before] if type(call.get("call_id")) is int]
    new = [call.get("call_id") for call in after[len(before):]]
    if any(type(number) is not int or number <= max(used, default=0) for number in new) or len(new) != len(set(new)):
        raise ValueError("tool call numbers were reused")
    return new


def _differences(old, new, old_proposal, new_proposal) -> list[dict]:
    pairs = [(key, old.get(key), new.get(key)) for key in ("status", "failure_domain", "first_affected_component", "root_cause")]
    pairs.append(("confidence", (old.get("confidence") or {}).get("level"), (new.get("confidence") or {}).get("level")))
    if isinstance(new_proposal, dict):
        pairs += [(key, old_proposal.get(key), new_proposal.get(key)) for key in ("action_type", "summary")]
    return [{"field": key, "before": str(before), "after": str(after)} for key, before, after in pairs if before != after]


def review_again(package, trace, bundle_path, question_type, reviewer, comment="", *, reinvestigate_fn=None, propose_fn=None):
    """Return (this revision with the decision, the next revision or None, the trace to keep)."""
    if question_type not in QUESTIONS:
        raise ApprovalError(f"Unsupported question_type: {str(question_type)[:40]!r}")
    if not all(seal_status(package, bundle_path).values()):
        raise ApprovalError("The seal is stale: the package or its evidence changed. Run a new diagnosis instead.")
    # Without Role 1's part there is nobody to send it to, so refuse before using up this revision.
    reinvestigate_fn = reinvestigate_fn or _role_1("agent.core", "reinvestigate")
    propose_fn = propose_fn or _role_1("agent.remediation", "propose")
    sent = decide(package, "send_back", reviewer, comment, bundle_path=bundle_path, question_type=question_type)
    revision = package["revision"] + 1
    try:
        diagnosis, merged = reinvestigate_fn(bundle_path, copy.deepcopy(trace), extra_reads(question_type, trace, bundle_path))
        new_calls = _check_history(trace, merged)
        proposal = propose_fn(diagnosis, merged, bundle_path)
        old = package["diagnosis"]
        same = all(diagnosis.get(key) == old.get(key) for key in ("failure_domain", "first_affected_component", "root_cause"))
        loop = {"from": "review", "to": "investigate", "question_type": question_type,
                "reason": f"The reviewer asked for another look at: {question_type.replace('_', ' ')}", "call_ids": new_calls,
                "revision": revision, "outcome": "unchanged" if same else "changed",
                "changes": _differences(old, diagnosis, package["proposal"], proposal)}
        following = build_package(diagnosis, merged, proposal, bundle_path, revision=revision, loops=[*package["loops"], loop],
                                  prior_decisions=sent["approval"]["decisions"], notes=sent["approval"]["decisions"][-1]["flags"])
    except Exception as error:  # Any failure keeps this revision, which can no longer be approved.
        sent["approval"]["error"] = mask_text(f"The second look did not finish: {error}")[:300]
        return sent, None, trace
    return sent, following, merged


def send_back(package: dict, trace: dict, bundle_path, question_type: str, reviewer: str, comment: str = "", *,
              reinvestigate_fn=None, propose_fn=None) -> tuple[dict, dict]:
    """The next revision and its trace. If the second look fails, this revision comes back as needs_investigation."""
    sent, following, merged = review_again(package, trace, bundle_path, question_type, reviewer, comment,
                                           reinvestigate_fn=reinvestigate_fn, propose_fn=propose_fn)
    return following or sent, merged
