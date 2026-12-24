"""Inventory and normalize approved evidence without inferring causal claims."""

import csv
import json
from pathlib import PurePosixPath
import re

from agent.core.diagnostic_evidence import entry, time_of
from agent.core.grounding import source_identity
from agent.core.observations import _unique_pairs, _value
from agent.core.practice_evidence import usable_result


def supplemental_reads(reads, approved, alert):
    """Rank discovered artifacts by component match, then diversify across sources."""
    listing = reads.get("listing")
    paths = set(listing["output"].splitlines()) if listing and listing["ok"] else set()
    signal = alert["signal"]
    aliases = {name for name in reads.layout.names
               if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", signal, re.I)}
    aliases.update(reads.layout.step_names)

    def rank(slot):
        tool, args = approved[slot]
        path = args.get("path") or args.get("file") or f"metrics/{args.get('name', '')}"
        scoped = any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", path, re.I) for name in aliases)
        return not scoped, path

    seen = {source_identity(result) for result in reads.values() if result["ok"] and result["tool"] != "read_file_head"}
    groups = {}
    for slot in sorted(approved, key=rank):
        tool, args = approved[slot]
        path = args.get("path") or args.get("file")
        if tool == "read_metrics":
            name = args["name"]
            path = next((item for item in sorted(paths) if item.startswith("metrics/") and
                         name in {PurePosixPath(item).name, PurePosixPath(item).stem}), None)
        if slot in reads or path not in paths or path in seen:
            continue
        if slot == "header":
            continue
        group = path.split("/", 1)[0]
        groups.setdefault(group, []).append(slot)
        seen.add(path)
    # Prefer quality and deployment evidence even when the filenames lack component names.
    for slot in ("quality", "changes"):
        for slots in groups.values():
            if slot in slots:
                slots.remove(slot)
                yield slot
    for index in range(max(map(len, groups.values()), default=0)):
        for slots in groups.values():
            if index < len(slots):
                yield slots[index]


def _records(result, source):
    output = result["output"]
    if result["tool"] == "read_metrics":
        output = output.partition("\n")[2]
    if source.endswith((".json", ".yaml", ".yml")) or result["tool"] in {"lineage", "read_runs", "check_schema", "run_sql"}:
        if source.endswith(".json") and result["tool"] == "read_config":
            try:
                value = json.loads(output, object_pairs_hook=_unique_pairs)
            except ValueError:
                return None
        else:
            value = _value(result)
        if not isinstance(value, (dict, list)):
            return None
        if isinstance(value, dict):
            nested = next((value[key] for key in ("checks", "measurements", "observations", "policies", "runs", "changes")
                           if isinstance(value.get(key), list)), None)
            value = nested if nested is not None else [value]
        if len(output) <= 4000:
            return [(output, row) for row in value[-32:] if isinstance(row, dict)]
        return []  # No bounded verbatim reference to the entire structured document.
    rows = output.splitlines()
    if source.endswith((".csv", ".tsv")) and rows:
        try:
            dialect = "excel-tab" if source.endswith(".tsv") else "excel"
            header = next(csv.reader(rows[:1], dialect=dialect, strict=True))
            records = [(rows[0], {"columns": header})]
            for line in rows[1:17]:
                values = next(csv.reader([line], dialect=dialect, strict=True))
                if len(values) == len(header):
                    records.append((line, dict(zip(header, values))))
            return records
        except (csv.Error, StopIteration):
            return None
    if source.endswith(".jsonl") or result["tool"] == "read_logs":
        records = []
        for line in rows[-32:]:
            if line.lstrip().startswith("{"):
                try:
                    data = json.loads(line, object_pairs_hook=_unique_pairs)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    records.append((line, data))
            elif parsed := entry(line):
                level, component, message = parsed
                records.append((line, {"component": component, "condition": level, "message": message}))
        return records
    return [(row, {"condition": row}) for row in rows[:16]]


def artifact_status(result):
    flags = {flag.partition(":")[0] for flag in result["flags"]}
    if not result["ok"]:
        return "unavailable"
    if (result["tool"] == "read_metrics" and result["output"].partition("\n")[0].endswith(".json")
            and not result["truncated"] and isinstance(_value(result), (dict, list))):
        # The registry also runs CSV checks on metrics with a JSON extension.
        flags -= {"malformed_csv", "no_metric_observations"}
    if flags & {"malformed_config", "malformed_csv"}:
        return "malformed"
    if flags & {"empty_artifact", "empty_directory", "no_matching_lines", "no_run_records", "no_metric_observations"}:
        return "empty" if not result["truncated"] and not result["output"].strip() else "partial"
    advisory = {"missing_run_metadata", "incomplete_run_record", "empty_directory"}
    return "partial" if result["truncated"] or flags - advisory else "complete"


def inventory(reads, approved, current, alert):
    """Keep availability, exact quotes, and execution scope separate from diagnosis."""
    artifacts, observed, seen = [], [], set()
    alert_time = time_of(alert["time"])
    start = time_of(current.get("started_at"))
    for slot, result in reads.items():
        source = source_identity(result)
        if result["tool"] in {"git_log", "git_show"}:
            source = "repo/" + result["args"].get("commit", "history")
        if result["tool"] == "read_metrics" and result["output"].startswith("# "):
            source = "metrics/" + result["output"].splitlines()[0][2:]
        status = artifact_status(result)
        records = []
        bounded_sample = (result["tool"] == "read_file_head" and source.endswith((".csv", ".tsv", ".jsonl"))
                          and result["ok"] and result["truncated"] and "[TRUNCATED]" not in result["output"]
                          and set(result["flags"]) <= {"sample_only"} and len(result["output"].splitlines()) == result["args"].get("n"))
        if (usable_result(result) or bounded_sample) and slot != "listing":
            records = _records(result, source)
            if records is None and status == "complete":
                status = "malformed"
        artifacts.append({"slot": slot, "source": source, "status": status, "call_id": result["call_id"], "flags": result["flags"]})
        for quote, row in records or []:
            if not quote.strip() or len(quote) > 4000 or "[QUARANTINED]" in quote:
                continue
            timestamp = next((row[key] for key in ("timestamp", "time", "started_at", "deployed_at") if row.get(key)), None)
            fallback = re.match(r"^\[?(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d\S*)", quote)
            timestamp = timestamp or (fallback[1].rstrip("]") if fallback else None)
            when = time_of(timestamp)
            run_id = row.get("run_id")
            historical = source.startswith("past_incidents/") or bool(
                run_id and current.get("run_id") and run_id != current["run_id"]
                or when and (start and when < start or alert_time and when > alert_time))
            scoped = not historical and bool(run_id and run_id == current.get("run_id")
                                               or when and start and alert_time and start <= when <= alert_time)
            key = source, quote, repr(row)
            if key in seen:
                continue
            seen.add(key)
            observed.append({"source": source, "type": result["tool"], "component": row.get("component", row.get("table")),
                             "timestamp": timestamp, "run_id": run_id, "scope": "outside_run" if historical else
                             "current" if scoped else "unattributed", "value": row, "completeness": status,
                             "evidence": {"call_id": result["call_id"], "quote": quote}})
    listing = reads.get("listing")
    paths = set(listing["output"].splitlines()) if listing and usable_result(listing) else None
    for slot, (tool, args) in approved.items():
        if slot in reads:
            continue
        path = args.get("path") or args.get("file")
        artifacts.append({"slot": slot, "source": path or args.get("name", tool), "call_id": None,
                          "status": "absent" if paths is not None and path and path not in paths else "not_read"})
    return {"artifacts": artifacts, "observations": observed}
