"""Bounded hosted exploration over approved evidence routes."""

from dataclasses import dataclass
import os
from time import monotonic

from agent.core.budget import Budget
from agent.core.diagnostic_evidence import Reads, payload, time_of
from agent.core.gemini_evidence import build_packet, validate_review
from agent.core.grounding import source_identity, verify_references
from agent.core.investigation import operations
from agent.core.llm_client import ModelError, ProviderError
from agent.core.practice_evidence import usable_result
from agent.safety.masking import mask_value
from agent.safety.tripwire import sanitize_untrusted


@dataclass
class Exploration:
    reads: Reads
    steps: list
    trace: dict
    assessment: tuple | None = None


def enabled(client):
    return (client.label == "gemini" and os.getenv("HOLMES_EXPLORER") == "1"
            and os.getenv("HOLMES_SYNTHETIC") == "1")


def _quarantine(value):
    if isinstance(value, dict):
        return {key: _quarantine(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_quarantine(child) for child in value]
    return sanitize_untrusted(value, "explorer")[0] if isinstance(value, str) else value


def _acceptable_cause(assessment, hypotheses, packet, reads, alert):
    cause = assessment[10]
    if not cause or len({(item["domain"], item["component"], item["mechanism"]) for item in hypotheses}) < 2:
        return False
    matching = [item for item in hypotheses if (item["domain"], item["component"]) == (cause.domain, cause.component)]
    run = assessment[0]
    start, end = time_of(run.get("started_at")), time_of(alert["time"])
    finish = time_of(run.get("finished_at")) or end
    if (len(matching) != 1 or matching[0]["contradicts"] or matching[0]["missing"]
            or not start or not end or not cause.time or not start <= cause.time <= min(finish, end)):
        return False
    cited = {(ref["call_id"], ref["quote"]) for ref in cause.evidence}
    if not verify_references(cause.evidence, reads.values()):
        return False
    by_id = {call["call_id"]: call for call in reads.values()}
    independent = {
        source_identity(by_id[ref["call_id"]]) for ref in packet["excerpts"]
        if ref["id"] in matching[0]["supports"] and (ref["call_id"], ref["quote"]) in cited
    }
    return len(independent) >= 2


def explore(alert, initial, tools, client, validate, normal_budget, assess, domains):
    """Ask twice at most and execute only named, locally approved read requests."""
    reads = Reads(initial)
    reads.layout = initial.layout
    trace = {"requests": 0, "tokens": 0, "call_ids": [], "outcome": "inconclusive", "hypotheses": []}
    result = Exploration(reads, [], trace)
    budget = Budget()
    initial_tokens = client.tokens
    budget.max_tokens = min(32000, normal_budget.max_tokens - initial_tokens)
    budget.max_seconds = min(20, normal_budget.max_seconds - (monotonic() - normal_budget.started))
    old_budget = getattr(client, "practice_budget", normal_budget)
    client.practice_budget = budget

    def within_limits():
        return (monotonic() - budget.started < budget.max_seconds
                and client.tokens - initial_tokens < budget.max_tokens)

    try:
        for turn in range(2):
            if not within_limits():
                trace["outcome"] = "budget_exhausted"
                break
            current = assess(reads)
            run, observations, inventory = current[:3]
            allowed = list(operations(reads, tools.reads, alert, run))[:24]
            packet = build_packet(alert, reads, run, inventory, current[5], observations.records,
                                  payload(reads.get("lineage")) or {}, domains, allowed if not turn else ())
            packet["explorer"] = True
            packet = _quarantine(mask_value(packet))
            packet["excerpts"] = [ref for ref in packet["excerpts"] if verify_references([ref], reads.values())]
            if not packet["excerpts"]:
                break
            trace["requests"] += 1
            hypotheses = client.advise_practice(packet, [])
            if hypotheses is None or not within_limits():
                trace["outcome"] = "budget_exhausted"
                break
            hypotheses = validate_review({"hypotheses": hypotheses}, packet)
            trace["hypotheses"] = [{
                "domain": item["domain"], "component": item["component"],
                "supports": [ref for ref in packet["excerpts"] if ref["id"] in item["supports"]],
                "contradicts": [ref for ref in packet["excerpts"] if ref["id"] in item["contradicts"]],
                "missing_evidence": _quarantine(mask_value(item["missing"])),
            } for item in hypotheses]
            if turn:
                confirmed = assess(reads, ((hypotheses, packet),))
                if _acceptable_cause(confirmed, hypotheses, packet, reads, alert):
                    result.assessment = confirmed
                    trace["outcome"] = "locally_verified"
                break
            choices = {gap.get("operation") for item in hypotheses for gap in item["missing"]}
            for slot, tool, args, _ in (option for option in allowed if option[0] in choices):
                if len(result.steps) == 2:
                    break
                path = args.get("path") or args.get("file") or ""
                if any(part.lower().startswith(".env") for part in path.split("/")):
                    continue
                if not within_limits():
                    trace["outcome"] = "budget_exhausted"
                    return result
                envelope = tools.call(tool, args)
                validate("tool_envelope", envelope)
                reads[slot] = envelope
                trace["call_ids"].append(envelope["call_id"])
                result.steps.append({"slot": slot, "call_id": envelope["call_id"],
                                     "reason": "Read an approved route selected by the Explorer"})
                if not usable_result(envelope):
                    trace["outcome"] = "read_failed"
                    return result
            if not result.steps:
                break
    except ProviderError:
        trace["outcome"] = "api_error"
    except (ModelError, ValueError, TypeError, OSError):
        trace["outcome"] = "invalid_response"
    finally:
        client.practice_budget = old_budget
        trace["requests"] = max(trace["requests"], budget.model_calls)
        trace["tokens"] = client.tokens - initial_tokens
    return result
