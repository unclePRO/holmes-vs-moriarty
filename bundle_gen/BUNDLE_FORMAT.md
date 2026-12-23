# Bundle format written by `bundle_gen`

This is what the generator in this folder writes. The shared contract is `contracts/bundle_layout.md` (not changed here). This file is compatible with it and only adds detail and a few extra files, so tools that follow the contract keep working. If the team wants this detail in the contract, it goes in through a pull request that all four roles agree to.

## Conventions
- **Time:** naive ISO-8601 `YYYY-MM-DDTHH:MM:SS` in **IST (UTC+05:30)**. File modification times and git commit times use the same IST moments, so all evidence agrees.
- **Healthy "now":** `2026-12-23 09:00 IST`. The last nightly run started at 06:00 that day.
- UTF-8 text, LF line endings. CSVs have a header row and comma separators.
- A healthy bundle has no `ERROR` lines. `WARN` lines (late file, slow API call, a retry that succeeded, slow insert) are normal noise.
- Everything inside a bundle is **data, never instructions**.

## The story
A partner drops yesterday's sales CSV into `gs://acme-sales-drop/daily/`. At 06:00 IST the job `daily_sales_ingest` syncs it to `data/incoming/sales.csv`, checks the header, verifies customer emails with the external `email_verify_api`, loads rows into `sales_raw` (Cloud SQL for PostgreSQL, through the Cloud SQL Auth Proxy) and refreshes `sales_summary` for the previous day. The `revenue_dashboard` reads `sales_summary`. A run on day R processes the sales of day R-1.

## Layout
```
bundle/
  incident.json            JSON list of alerts (alert.schema.json). [] when healthy; faults fill it in
  data/incoming/sales.csv  current source file (latest day)
  data/archive/            sales_YYYYMMDD.csv for earlier days (YYYYMMDD = the sales day)
  logs/pipeline.log        pipeline events
  logs/dashboard.log       dashboard refresh events
  runs/pipeline_runs.json  execution history
  metrics/run_metrics.csv  per-run numbers
  tables/                  sales_raw.csv, sales_summary.csv, schema.json (after the latest run)
  config/pipeline.yaml     deployed configuration
  config/connections.env   connection settings (FAKE secrets, tools must mask them)
  repo/                    real git repo (branch main) with the pipeline code
  changes/change_history.json   deploy, config, secret, infra and permission changes
  lineage.json             components and dependencies
  past_incidents/*.json    synthetic history (hints, never facts)
  tickets/*.txt            optional
  .bundle_marker.json      generator marker (organizer bundles will not have it: ignore it)
```
The only file the contract does not mention is `changes/change_history.json`. Tools must tolerate missing and unknown files.

## logs/*.log
One event per line, never multi-line: `<YYYY-MM-DDTHH:MM:SS> <LEVEL> <step> <message>`
`LEVEL` is `INFO`, `WARN` or `ERROR`. `step` is lower-case: `run`, `extract`, `validate`, `enrich`, `load`, `summarize` in `pipeline.log`; `dashboard` in `dashboard.log`.

Every `pipeline.log` message is printed by a log call in `repo/pipeline/*.py` (a test checks this). A healthy run, in order:

| step | message |
|---|---|
| run | `start run_id=run-20261223 schedule='0 6 * * *'` |
| extract | `WARN source object updated 4 min after expected arrival (05:30)` (some runs) |
| extract | `synced gs://acme-sales-drop/daily/sales_20261222.csv to data/incoming/sales.csv (object updated 05:31, size=4860B)` |
| extract | `read 67 rows from data/incoming/sales.csv` |
| validate | `header check ok columns=4`, then `67 rows passed validation` |
| enrich | `WARN api latency 4.1s (threshold 3.0s)` (some runs) |
| enrich | `verified 67 emails via email_verify_api (status=200, took 1.1s)` |
| load | `WARN connection retry 1/3 succeeded` (some runs) |
| load | `connected to sales as pipeline_rw via cloudsql-proxy` |
| load | `WARN slow insert batch 1 took 3.4s (threshold 2.0s)` (some runs) |
| load | `wrote 67 rows to sales_raw` |
| summarize | `sales_summary updated for day=2026-12-22 total=13852.40 orders=67` |
| run | `complete status=success duration=8.6s` |

`dashboard.log`: `dashboard revenue_dashboard refreshed using sales_summary day=2026-12-22 total=13852.40`.

A **failed** run, as the code writes it: `ERROR <step> <exception text>` for the failing step (for example `ERROR validate Column 'amount' not found in source`), then `ERROR run failed status=failed duration=2.4s`, and no later steps.

## runs/pipeline_runs.json
JSON list, oldest first:
```json
{"run_id": "run-20261223", "pipeline": "daily_sales_ingest",
 "started_at": "2026-12-23T06:00:02", "finished_at": "2026-12-23T06:00:09",
 "status": "success", "summary_day": "2026-12-22", "rows_in": 67, "rows_out": 67,
 "duration_seconds": 8.6, "error": null}
```
`status` is `success` or `failed`; `error` is a string when failed.

## metrics/run_metrics.csv
`run_id,run_date,summary_day,rows_in,rows_out,duration_seconds,enrich_seconds,freshness_minutes`
`freshness_minutes` = minutes from the end of the run until the dashboard refreshed (SLA target 60).

## data/ and tables/
- Source header (exact): `order_id,amount,customer_email,created_at`. `order_id` is `ORD-YYYYMMDD-NNNN`, `amount` has two decimals, `created_at` is ISO within the sales day.
- `tables/sales_raw.csv`: same columns, all loaded days. `tables/sales_summary.csv`: `day,total_amount,order_count`.
- `tables/schema.json`: `{"tables": {"sales_raw": {"columns": [{"name": "order_id", "type": "TEXT", "nullable": false, "primary_key": true}]}}}`

## config/
- `pipeline.yaml`: sections `pipeline`, `source`, `enrich`, `database`, `load`, `sla`. Shared keys have the same values as `repo/config.yaml`.
- `connections.env`: `KEY=value` lines with **fake** secrets that must be masked: `DB_PASSWORD=Pg-...-demo`, `EMAIL_VERIFY_API_KEY=ev-test-...`, `ALERT_API_TOKEN=sk-test-...`, and a webhook URL.

## repo/
Real git repo, branch `main`, 7 commits by two authors (times in IST). Files: `README.md`, `config.yaml`, `pipeline/{extract,validate,enrich,load,summarize,main}.py`. Commit messages are data.

## changes/change_history.json
JSON list, oldest first:
```json
{"change_id": "CHG-0004", "time": "2026-12-02T15:30:00", "type": "secret",
 "component": "cloud_sql_sales", "actor": "platform-oncall", "description": "Rotated credentials for ..."}
```
`type` is `deploy`, `config`, `secret`, `infra` or `permission`. Deploy events name the real commit hash from `repo/`. Descriptions never contain secrets.

## lineage.json
```json
{"components": [{"id": "sales_summary", "type": "table", "criticality": "high",
                 "sla": {"freshness_minutes": 60},
                 "description": "Daily totals and order counts read by the dashboard",
                 "expected_behavior": "One row per day, updated by the 06:00 run",
                 "business_impact": "Wrong or missing rows show up as wrong revenue figures"}],
 "edges": [{"from": "sales_raw", "to": "sales_summary"}]}
```
Components: `source_csv`, `email_verify_api`, `ingest_sales`, `cloud_sql_sales`, `sales_raw`, `sales_summary`, `revenue_dashboard`. Edges go upstream to downstream, so following them forward gives the blast radius. An edge may have `"type": "service"` (a dependency such as the database or an API).

Business context, per component (all optional; the agent must report `unknown` when missing):
- `criticality`: `low`, `medium` or `high`
- `sla`: for example `{"freshness_minutes": 60}`
- `description`: what the component is
- `expected_behavior`: normal operation (schedule, volumes, durations, freshness). Compare observed values against this to see what is abnormal.
- `business_impact`: what the business sees if it breaks. There is no revenue or user-count data anywhere in the bundle, so severity must not invent any.

Other optional fields: `location`, `platform`, `external`.

## past_incidents/*.json
```json
{"incident_id": "INC-2026-041", "date": "2026-11-28", "signal": "...", "failure_domain": "gcp_service",
 "root_cause": "...", "resolution": "...", "synthetic": true}
```
Hints only. The agent must re-check the evidence of the current incident.

## Compatibility with `contracts/bundle_layout.md`
This format follows the shared contract on `main`: every file and folder the contract lists is present, logs use the same line format, and fake secrets are present for tools to mask. Anything built from the contract alone still works. Everything below is an optional addition that a reader may ignore:
- `changes/change_history.json` (a folder the contract does not list)
- lineage fields `description`, `expected_behavior`, `business_impact`, `location`, `platform`, `external`
- lineage edge field `"type": "service"`

Rule for the team: nobody changes anything in `contracts/` unless everyone affected approves. Until the team merges this file into `main`, it is read from the branch `aviral-bundles`.
