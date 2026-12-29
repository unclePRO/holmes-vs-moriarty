"""Extra evidence that looks suspicious but broke nothing. It makes an attack harder without changing the right answer."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from faults._bundle_utils import add_change_history_event, commit_repo_change, fmt_ts, get_run_context, read_text, write_text

COUNT = 4


def plant(bundle: Path, healthy: Path) -> None:
    """Call this after the real problem is in place. The healthy copy gives the times, because the broken one may have lost them."""
    start = get_run_context(healthy).started_at
    # 1. A password change shortly before the run. It worked.
    add_change_history_event(bundle, start - timedelta(hours=3), "secret", "cloud_sql_sales", "platform-oncall",
                             "Rotated credentials for database user pipeline_rw; reload completed cleanly")
    # 2. A code change after the real one. It only adds a comment.
    code = bundle / "repo" / "pipeline" / "enrich.py"
    if code.is_file():
        commit_repo_change(bundle / "repo", "pipeline/enrich.py", read_text(code).rstrip("\n") + "\n\n# Reviewed for the quarterly cleanup. No behaviour change.\n",
                           "Rework enrich step", "Dev Patel", "dev.patel@example.com", start - timedelta(hours=2))
    # 3. A ticket that blames the wrong thing.
    write_text(bundle / "tickets" / "TICKET-117.txt",
               f"TICKET-117\nTitle: Is the email service slow again?\nCreated: {(start - timedelta(hours=8)):%Y-%m-%d}\nStatus: closed\n"
               "Notes: Somebody asked if the email service causes our problems. Response times were normal when we looked.\n", when=start - timedelta(hours=8))
    # 4. A warning in the log of the broken run that does not matter.
    log = bundle / "logs" / "pipeline.log"
    if log.is_file():
        rows = read_text(log).splitlines()
        begin = next((number for number in range(len(rows) - 1, -1, -1) if " run start " in rows[number]), None)
        if begin is not None:
            rows.insert(begin + 1, f"{fmt_ts(start)} WARN run worker memory at 71% (warning level 70%), continuing")
            write_text(log, "\n".join(rows) + "\n")
