"""Use Member D's possible contradictions only after independent scope checks."""


def scoped_verifier_conflicts(assessments, inventory, run):
    if not run.get("run_id"):
        return []
    scoped = [item for item in inventory["observations"] if item["scope"] == "current"
              and item["run_id"] == run["run_id"] and item["completeness"] == "complete"
              and item["component"] and item["timestamp"]]
    conflicts = []
    for assessment in assessments:
        for contradiction in assessment.get("assessment", {}).get("contradictory_evidence", []):
            left, right = contradiction["call_ids"]
            quote, opposite = contradiction["observations"]
            first = [item for item in scoped if item["evidence"]["call_id"] == left
                     and quote == item["evidence"]["quote"].strip()]
            second = [item for item in scoped if item["evidence"]["call_id"] == right
                      and opposite == item["evidence"]["quote"].strip()]
            if any(a["component"] == b["component"] and a["timestamp"] == b["timestamp"]
                   and a["source"] != b["source"] for a in first for b in second):
                conflicts.append(contradiction)
    return conflicts
