"""Source files and commit history for the synthetic pipeline repo inside a bundle.

The agent reads this repo through read-only git tools. Faults (Role B) add a
further "bad" commit on top of this healthy history.

Every message in a bundle's logs/pipeline.log is produced by a log call below
(tests/a_bundle checks this), so a reader can connect a log line to the code that
wrote it. The log format (ISO time, WARN instead of WARNING) is set in pipeline/main.py.
"""

CONFIG_V1 = """pipeline:
  name: daily_sales_ingest
source:
  path: data/incoming/sales.csv
database:
  name: sales
  user: pipeline_rw
  password_env: DB_PASSWORD
load:
  batch_size: 200
"""

CONFIG_V1B = CONFIG_V1 + """enrich:
  base_url: https://api.emailverify.example/v2
  api_key_env: EMAIL_VERIFY_API_KEY
  timeout_seconds: 10
  max_retries: 3
"""

CONFIG_V2 = CONFIG_V1B.replace("batch_size: 200", "batch_size: 500")

INIT = ""

EXTRACT = '''import csv
import logging
from datetime import datetime, time, timedelta, timezone

from google.cloud import storage

log = logging.getLogger("extract")
BUCKET = "acme-sales-drop"
EXPECTED_ARRIVAL = time(5, 30)  # partner delivery time, IST
IST = timezone(timedelta(hours=5, minutes=30))


def sync_from_bucket(day, local_path):
    name = f"daily/sales_{day:%Y%m%d}.csv"
    blob = storage.Client().bucket(BUCKET).get_blob(name)
    if blob is None:
        raise FileNotFoundError(f"source object gs://{BUCKET}/{name} not found")
    blob.download_to_filename(local_path)
    updated = blob.updated.astimezone(IST)
    expected = datetime.combine(updated.date(), EXPECTED_ARRIVAL, tzinfo=IST)
    late = int((updated - expected).total_seconds() // 60)
    if late >= 2:
        log.warning("source object updated %d min after expected arrival (%s)",
                    late, EXPECTED_ARRIVAL.strftime("%H:%M"))
    log.info("synced gs://%s/%s to %s (object updated %s, size=%dB)",
             BUCKET, name, local_path, updated.strftime("%H:%M"), blob.size)


def read_source(path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    log.info("read %d rows from %s", len(rows), path)
    return rows
'''

EXTRACT_V2 = EXTRACT.replace(
    "def read_source(path):\n",
    'def read_source(path):\n    """Read the daily sales feed. Returns a list of dict rows."""\n',
)

VALIDATE = '''import logging

log = logging.getLogger("validate")

EXPECTED = ["order_id", "amount", "customer_email", "created_at"]


def check_header(rows):
    missing = [c for c in EXPECTED if rows and c not in rows[0]]
    if missing:
        raise ValueError(f"Column '{missing[0]}' not found in source")
    log.info("header check ok columns=%d", len(EXPECTED))
    log.info("%d rows passed validation", len(rows))
'''

LOAD = '''import logging
import time

import psycopg2

log = logging.getLogger("load")
SLOW_BATCH_SECONDS = 2.0

INSERT = (
    "INSERT INTO sales_raw (order_id, amount, customer_email, created_at) "
    "VALUES (%s, %s, %s, %s)"
)


def connect(cfg, password, retries=3):
    for attempt in range(1, retries + 1):
        try:
            conn = psycopg2.connect(dbname=cfg["name"], user=cfg["user"], password=password,
                                    host="127.0.0.1")
            if attempt > 1:
                log.warning("connection retry %d/%d succeeded", attempt - 1, retries)
            break
        except psycopg2.OperationalError:
            if attempt == retries:
                raise
            time.sleep(2 ** attempt)
    log.info("connected to %s as %s via cloudsql-proxy", cfg["name"], cfg["user"])
    return conn


def load(conn, rows, batch_size=200):
    cur = conn.cursor()
    for n, i in enumerate(range(0, len(rows), batch_size), 1):
        batch = rows[i:i + batch_size]
        started = time.time()
        cur.executemany(
            INSERT,
            [(r["order_id"], r["amount"], r["customer_email"], r["created_at"]) for r in batch],
        )
        took = time.time() - started
        if took > SLOW_BATCH_SECONDS:
            log.warning("slow insert batch %d took %.1fs (threshold %.1fs)",
                        n, took, SLOW_BATCH_SECONDS)
    conn.commit()
    log.info("wrote %d rows to sales_raw", len(rows))
'''

ENRICH = '''import logging
import time

import requests

log = logging.getLogger("enrich")
SLOW_SECONDS = 3.0


def verify_emails(rows, base_url, api_key, timeout=10, max_retries=3):
    """Verify customer emails with the external API (HTTP 200 expected)."""
    started = time.time()
    emails = [r["customer_email"] for r in rows if r.get("customer_email")]
    for attempt in range(1, max_retries + 1):
        resp = requests.post(f"{base_url}/verify", json={"emails": emails},
                             headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout)
        if resp.status_code == 429:
            log.warning("rate limited, retry %d/%d", attempt, max_retries)
            time.sleep(2 ** attempt)
            continue
        resp.raise_for_status()
        took = time.time() - started
        if took > SLOW_SECONDS:
            log.warning("api latency %.1fs (threshold %.1fs)", took, SLOW_SECONDS)
        log.info("verified %d emails via email_verify_api (status=%d, took %.1fs)",
                 len(emails), resp.status_code, took)
        return resp.json()
    raise RuntimeError("email_verify_api rate limit exceeded after retries")
'''

SUMMARIZE = '''import logging

log = logging.getLogger("summarize")

SQL = (
    "INSERT INTO sales_summary (day, total_amount, order_count) "
    "SELECT created_at::date, SUM(amount), COUNT(*) FROM sales_raw "
    "WHERE created_at::date = %s GROUP BY 1"
)


def summarize(conn, day):
    cur = conn.cursor()
    cur.execute(SQL, (day,))
    cur.execute("SELECT total_amount, order_count FROM sales_summary WHERE day = %s", (day,))
    total, orders = cur.fetchone()
    conn.commit()
    log.info("sales_summary updated for day=%s total=%s orders=%d", day, total, orders)
'''

MAIN = '''"""Nightly entrypoint (cron 0 6 * * *): python -m pipeline.main"""
import logging
import os
import time
from datetime import date, timedelta

import yaml

from pipeline import enrich, extract, load, summarize, validate

# Log format: <ISO time> <LEVEL> <step> <message> (WARN, not WARNING)
logging.addLevelName(logging.WARNING, "WARN")
logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s",
                    datefmt="%Y-%m-%dT%H:%M:%S", level=logging.INFO)
log = logging.getLogger("run")


def step(name, fn, *args):
    """Run one pipeline step. A failure is logged as an ERROR line for that step."""
    try:
        return fn(*args)
    except Exception as exc:
        logging.getLogger(name).error("%s", exc)
        raise


def main():
    started = time.time()
    today = date.today()
    day = today - timedelta(days=1)
    log.info("start run_id=run-%s schedule='0 6 * * *'", today.strftime("%Y%m%d"))
    cfg = yaml.safe_load(open("config.yaml"))
    try:
        step("extract", extract.sync_from_bucket, day, cfg["source"]["path"])
        rows = step("extract", extract.read_source, cfg["source"]["path"])
        step("validate", validate.check_header, rows)
        step("enrich", enrich.verify_emails, rows, cfg["enrich"]["base_url"],
             os.environ[cfg["enrich"]["api_key_env"]], cfg["enrich"]["timeout_seconds"],
             cfg["enrich"]["max_retries"])
        conn = step("load", load.connect, cfg["database"], os.environ[cfg["database"]["password_env"]])
        step("load", load.load, conn, rows, cfg["load"]["batch_size"])
        step("summarize", summarize.summarize, conn, day)
    except Exception:
        log.error("failed status=failed duration=%.1fs", time.time() - started)
        raise
    log.info("complete status=success duration=%.1fs", time.time() - started)


if __name__ == "__main__":
    main()
'''

README = """# daily_sales_ingest

Nightly job (06:00 IST). The partner drops yesterday's sales CSV into the GCS
bucket `gs://acme-sales-drop/daily/`. The job:

1. syncs the file to `data/incoming/sales.csv` and reads it
2. checks the header
3. verifies customer emails with the external email_verify_api
4. loads rows into `sales_raw` (Cloud SQL for PostgreSQL)
5. refreshes `sales_summary` for the previous day

The revenue dashboard reads `sales_summary`.

Logs go to stdout as `<ISO time> <LEVEL> <step> <message>`; cron appends them to
`logs/pipeline.log`.
"""

# (days_before_today, author_index, message, {path: content})
COMMITS = [
    (28, 0, "Initial pipeline skeleton", {
        "README.md": README,
        "config.yaml": CONFIG_V1,
        "pipeline/__init__.py": INIT,
        "pipeline/extract.py": EXTRACT,
    }),
    (24, 0, "Add header validation step", {
        "pipeline/validate.py": VALIDATE,
    }),
    (20, 1, "Load rows into sales_raw in batches", {
        "pipeline/load.py": LOAD,
    }),
    (17, 1, "Add email verification step", {
        "pipeline/enrich.py": ENRICH,
        "config.yaml": CONFIG_V1B,
    }),
    (14, 1, "Add daily summary step and main entrypoint", {
        "pipeline/summarize.py": SUMMARIZE,
        "pipeline/main.py": MAIN,
    }),
    (9, 0, "Document extract function", {
        "pipeline/extract.py": EXTRACT_V2,
    }),
    (5, 1, "Tune batch size to 500", {
        "config.yaml": CONFIG_V2,
    }),
]
