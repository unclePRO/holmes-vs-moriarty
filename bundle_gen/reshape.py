"""Turn any practice bundle into a different pipeline, without touching the original.

    python -m bundle_gen.reshape --bundle runtime/bundles/healthy --out runtime/bundles/parcels \
        --profile parcels --input-format jsonl

It renames components, tables, files, columns and the git history, and can deliver the source file in another
format. It works on healthy and on broken bundles, so every fault can be tried on every pipeline.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# names: replaced everywhere, in this order. columns: replaced as whole words only.
PROFILES = {
    "sales": {"names": [], "columns": {}},
    "parcels": {
        "names": [("daily_sales_ingest", "nightly_parcel_load"), ("ingest_sales", "load_parcels"),
                  ("sales_raw", "parcel_scans"), ("sales_summary", "depot_volume"), ("revenue_dashboard", "ops_board"),
                  ("cloud_sql_sales", "parcel_db"), ("source_csv", "scan_feed"), ("email_verify_api", "address_api"),
                  ("sales", "parcels"), ("Sales", "Parcels")],
        "columns": {"order_id": "parcel_id", "amount": "weight_kg", "customer_email": "contact_email",
                    "created_at": "scanned_at", "total_amount": "total_weight", "order_count": "parcel_count"},
    },
    "payroll": {
        "names": [("daily_sales_ingest", "payroll_sync"), ("ingest_sales", "sync_timesheets"),
                  ("sales_raw", "timesheet_lines"), ("sales_summary", "payroll_by_day"), ("revenue_dashboard", "hr_portal"),
                  ("cloud_sql_sales", "hr_warehouse"), ("source_csv", "timesheet_export"), ("email_verify_api", "directory_api"),
                  ("sales", "timesheets"), ("Sales", "Timesheets")],
        "columns": {"order_id": "line_id", "amount": "gross_pay", "customer_email": "staff_email",
                    "created_at": "logged_at", "total_amount": "total_pay", "order_count": "line_count"},
    },
}
FORMATS = {"csv": (".csv", ","), "tsv": (".tsv", "\t"), "semicolon": (".csv", ";"), "jsonl": (".jsonl", None)}


def renamer(profile: str):
    """Return a function that applies one profile's names to text."""
    spec = PROFILES[profile]
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, spec["columns"])) + r")\b") if spec["columns"] else None

    def rename(text: str) -> str:
        for old, new in spec["names"]:
            text = text.replace(old, new)
        return pattern.sub(lambda match: spec["columns"][match[1]], text) if pattern else text

    return rename


def _git(repo: Path, *args: str, data: bytes | None = None) -> bytes:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-c", f"safe.directory={repo.resolve()}", *args], cwd=repo, env=env,
                          input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout


def _rename_bytes(data: bytes, rename) -> bytes:
    try:
        return rename(data.decode("utf-8")).encode("utf-8")
    except UnicodeDecodeError:
        return data  # Damaged or binary content stays exactly as it was.


def _rewrite_history(old_repo: Path, new_repo: Path, rename) -> dict[str, str]:
    """Replay every commit with the new names. Dates and authors stay. Returns old hash -> new hash."""
    stream = io.BytesIO(_git(old_repo, "fast-export", "--all", "--show-original-ids"))
    result, marks, mark = [], {}, None
    while line := stream.readline():
        if line.startswith(b"data "):
            data = _rename_bytes(stream.read(int(line[5:])), rename)
            result.append(b"data %d\n%s" % (len(data), data))
            continue
        if line.startswith(b"mark :"):
            mark = line[5:].strip().decode()
        elif line.startswith(b"original-oid "):
            marks[mark] = line[13:].strip().decode()
        elif line[:2] in (b"M ", b"D ", b"R ", b"C "):
            line = _rename_bytes(line, rename)
        result.append(line)
    branch = _git(old_repo, "symbolic-ref", "--short", "HEAD").decode().strip()
    _git(new_repo, "init", "-q", "-b", branch)
    table = new_repo / ".git" / "marks"
    _git(new_repo, "fast-import", "--quiet", f"--export-marks={table.resolve()}", data=b"".join(result))
    _git(new_repo, "reset", "-q")
    hashes = dict(line.split() for line in table.read_text().splitlines())
    table.unlink()
    return {old: hashes[mark] for mark, old in marks.items() if mark in hashes}


def _convert(path: Path, input_format: str) -> Path:
    """Rewrite one delivered CSV in another format. Empty or damaged files are left alone."""
    suffix, delimiter = FORMATS[input_format]
    target = path.with_suffix(suffix)
    try:
        rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"), newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error):
        rows = []
    if rows and rows[0]:
        out = io.StringIO(newline="")
        if delimiter:
            csv.writer(out, delimiter=delimiter, lineterminator="\n").writerows(rows)
        else:
            for row in rows[1:]:
                out.write(json.dumps(dict(zip(rows[0], row))) + "\n")
        path.write_text(out.getvalue(), encoding="utf-8", newline="\n")
    path.rename(target)
    return target


def reshape(bundle: Path, out: Path, profile: str = "parcels", input_format: str = "csv"):
    """Write a reshaped copy of bundle to out and return the rename function for expected answers."""
    bundle, out = Path(bundle), Path(out)
    if not (bundle / "incident.json").is_file():
        raise ValueError(f"{bundle} is not a bundle (incident.json is missing).")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} is not empty. Choose a new folder.")
    names = renamer(profile)
    suffix = FORMATS[input_format][0]
    delivered = {path.name for folder in ("incoming", "archive") for path in (bundle / "data" / folder).glob("*.csv")}
    # The configured name matters even when a fault removed the file itself.
    delivered |= {"sales.csv"}

    def rename(text: str) -> str:
        text = names(text)
        if suffix != ".csv":
            for name in map(names, sorted(delivered)):
                text = text.replace(name, Path(name).with_suffix(suffix).name)
            text = re.sub(r"(?<=\d{8})\.csv\b", suffix, text)
        if input_format != "csv":  # Keep the deployed setting in step with the delivered file.
            setting = "format: jsonl" if input_format == "jsonl" else f"delimiter: {json.dumps(FORMATS[input_format][1])}"
            text = text.replace('delimiter: ","', setting)
        return text

    shutil.copytree(bundle, out, dirs_exist_ok=True, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    hashes = _rewrite_history(bundle / "repo", out / "repo", rename) if (bundle / "repo" / ".git").exists() else {}
    for path in sorted(item for item in out.rglob("*") if item.is_file() and ".git" not in item.relative_to(out).parts):
        times = path.stat()
        data = _rename_bytes(path.read_bytes(), rename)
        for old, new in hashes.items():
            data = data.replace(old.encode(), new.encode())
            data = re.sub(rb"\b" + old[:7].encode() + rb"\b", new[:7].encode(), data)
        path.write_bytes(data)
        in_data = path.relative_to(out).parts[0] == "data"
        path = path.rename(path.with_name(names(path.name)))
        if in_data and path.suffix == ".csv" and input_format != "csv":
            path = _convert(path, input_format)
        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
    return rename


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Copy a bundle as a different pipeline.")
    parser.add_argument("--bundle", required=True, type=Path, help="Bundle to copy (healthy or broken)")
    parser.add_argument("--out", required=True, type=Path, help="New folder for the copy")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="parcels")
    parser.add_argument("--input-format", choices=sorted(FORMATS), default="csv")
    args = parser.parse_args(argv)
    try:
        reshape(args.bundle, args.out, args.profile, args.input_format)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"{args.profile} bundle ({args.input_format} input) written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
