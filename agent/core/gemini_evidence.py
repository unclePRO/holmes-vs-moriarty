"""Bounded advisory packets and validation for the practice-bundle Gemini path."""

from agent.core.diagnostic_evidence import time_of
from agent.core.grounding import verify_references

GAP_TYPES = ("logs", "runs", "metrics", "configuration", "lineage", "samples", "changes", "unknown")


def build_packet(alert, reads, run, inventory, mechanisms, findings, lineage, domains, operations=()):
    evidence = {}
    remaining = 9500
    known = set(reads.layout.names)
    known.update(item["component"] for item in mechanisms if item["component"] != "unknown")

    def cite(ref):
        nonlocal remaining
        quote = ref["quote"]
        key = (ref["call_id"], quote)
        if key in evidence:
            return evidence[key]
        size = len(quote.encode("utf-8"))
        if len(evidence) >= 32 or size > min(4000, remaining) or not verify_references([ref], reads.values()):
            return None
        remaining -= size
        return evidence.setdefault(key, f"e{len(evidence) + 1}")

    def refs(items):
        return [identifier for item in items[:4] if (identifier := cite(item))]

    alternatives = [
        {**{key: item[key] for key in ("mechanism", "domain", "component", "status")},
         "statement": item["statement"][:250], "support": refs(item["support"]),
         "contradictions": refs(item["contradictions"]), "missing": item["missing"][:2]}
        for item in mechanisms[:5]
    ]
    observations = [
        {"kind": row["kind"], "subject": row["subject"][:120], "status": row["status"],
         "references": refs(row["evidence"])}
        for row in sorted(findings, key=lambda row: row["status"] not in ("contradictory", "violated", "reported_failure"))[:8]
    ]
    context = []
    ordered = sorted(inventory["observations"], key=lambda item: (
        item["scope"] == "outside_run",
        0 if item["type"] == "read_runs" else
        1 if item["value"].get("condition") in ("ERROR", "WARN") else
        2 if item["type"] in ("read_config", "run_sql", "git_show") else 3,
        item["scope"] != "current",
    ))
    for item in ordered:
        if len(context) >= 18:
            break
        component = item["component"]
        if item["scope"] == "outside_run" and (not isinstance(component, str) or component not in known):
            continue
        if item["scope"] == "unattributed" and item["type"] not in ("read_logs", "read_config", "run_sql", "git_show", "read_file_head"):
            continue
        timestamp = item["timestamp"]
        if time_of(timestamp) and time_of(alert["time"]) and time_of(timestamp) > time_of(alert["time"]):
            continue
        identifier = cite(item["evidence"])
        if identifier and len(context) < 18:
            context.append({"ref": identifier, "component": component, "scope": item["scope"],
                            "source": item["source"], "timestamp": timestamp, "run_id": item["run_id"]})
    edges = [{"from": edge["from"], "to": edge["to"]} for edge in lineage.get("edges") or []
             if isinstance(edge, dict) and isinstance(edge.get("from"), str) and isinstance(edge.get("to"), str)
             and edge["from"] in known and edge["to"] in known][:10]
    return {
        "alert": {"signal": alert["signal"][:320], "time": alert["time"]},
        "run": {key: run[key] for key in ("run_id", "pipeline", "status", "started_at", "finished_at")
                if isinstance(run.get(key), str)},
        "domains": sorted(domains), "components": sorted(known)[:60], "lineage": edges,
        "deterministic_findings": observations, "competing_mechanisms": alternatives,
        "observations": context,
        "excerpts": [{"id": id_, "call_id": call, "quote": quote} for (call, quote), id_ in evidence.items()],
        "operations": [{"id": slot, "source": source} for slot, _, _, source in operations[:24]],
        "unavailable": sorted({row["slot"] for row in inventory["artifacts"]
                               if row["status"] in ("absent", "partial", "malformed", "unavailable", "not_read")})[:12],
    }


def validate_review(value, packet):
    """Validate all identifiers against this request. Free text remains advisory."""
    if not isinstance(value, dict) or set(value) != {"hypotheses"}:
        raise ValueError("invalid response structure")
    hypotheses = value["hypotheses"]
    if not isinstance(hypotheses, list) or len(hypotheses) > 3:
        raise ValueError("invalid hypothesis list")
    allowed = {row["id"] for row in packet["excerpts"]}
    allowed_operations = {row["id"] for row in packet.get("operations", ())}
    for item in hypotheses:
        if not isinstance(item, dict) or set(item) - {"proof"} != {
            "domain", "component", "mechanism", "supports", "contradicts", "explanation", "uncertainty", "missing"
        }:
            raise ValueError("invalid hypothesis structure")
        if item["domain"] not in packet["domains"] or item["component"] not in [*packet["components"], "unknown"]:
            raise ValueError("unknown domain or component")
        for field in ("mechanism", "explanation", "uncertainty"):
            if not isinstance(item[field], str) or not item[field].strip() or len(item[field]) > 280:
                raise ValueError("invalid hypothesis text")
        for field in ("supports", "contradicts"):
            ids = item[field]
            if not isinstance(ids, list) or len(ids) > 4 or any(not isinstance(ref, str) or ref not in allowed for ref in ids):
                raise ValueError("unknown evidence reference")
            if len(set(ids)) != len(ids):
                raise ValueError("duplicate evidence reference")
        if set(item["supports"]) & set(item["contradicts"]):
            raise ValueError("reference assigned opposing roles")
        if "proof" in item:
            proof = item["proof"]
            if (not isinstance(proof, dict) or set(proof) != {"declaration", "measurement", "check"}
                    or any(not isinstance(proof[key], str) or proof[key] not in item["supports"]
                           for key in ("declaration", "measurement"))
                    or proof["declaration"] == proof["measurement"] or not isinstance(proof["check"], str)
                    or not 0 < len(proof["check"]) <= 160):
                raise ValueError("invalid proof references")
        gaps = item["missing"]
        if not isinstance(gaps, list) or len(gaps) > 3 or any(
            not isinstance(gap, dict) or set(gap) - {"category", "condition", "operation"}
            or not {"category", "condition"} <= gap.keys()
            or ("operation" in gap and (not isinstance(gap["operation"], str)
                                        or gap["operation"] not in allowed_operations))
            or gap["category"] not in GAP_TYPES or not isinstance(gap["condition"], str)
            or not gap["condition"].strip() or len(gap["condition"]) > 200 for gap in gaps
        ):
            raise ValueError("invalid evidence gap")
    return hypotheses


def review_schema(packet):
    """Constrain provider output, then apply the stricter local validation."""
    string = {"type": "string"}

    def choice(values):
        return {**string, "enum": list(values)}

    def array(items, maximum):
        return {"type": "array", "items": items, "maxItems": maximum}

    def object_of(**fields):
        return {"type": "object", "properties": fields, "required": list(fields)}

    refs = array(choice(row["id"] for row in packet["excerpts"]), 4)
    gap = object_of(category=choice(GAP_TYPES), condition=string)
    if packet.get("operations"):
        gap["properties"]["operation"] = choice(row["id"] for row in packet["operations"])
    hypothesis = object_of(
        domain=choice(packet["domains"]), component=choice(dict.fromkeys([*packet["components"], "unknown"])),
        mechanism=string, supports=refs, contradicts=refs, explanation=string, uncertainty=string,
        missing=array(gap, 3),
    )
    ref = choice(row["id"] for row in packet["excerpts"])
    hypothesis["properties"]["proof"] = object_of(declaration=ref, measurement=ref, check=string)
    return object_of(hypotheses=array(hypothesis, 3))
