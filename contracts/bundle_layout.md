# Incident bundle layout (our practice format)

The Bundle Adapter (`agent/tools/bundle.py`, Role D) is the **only** code that knows this layout. If organizers use a different format, only the adapter changes.

```
bundle/
  incident.json          JSON list of alerts (one or many); each matches alert.schema.json
                         (empty list [] in a healthy bundle; faults fill it in)
  data/incoming/         the current source file(s), for example sales.csv
  data/archive/          previous source files (useful for header and row comparisons)
  logs/*.log             one line per event: <ISO time> <LEVEL> <step> <message>
  metrics/*.csv|json     row counts, durations, freshness
  runs/                  execution history (job and pipeline runs)
  config/                yaml/json/env (secrets present, must be masked by tools)
  repo/                  a real git repo (or exported log and diffs)
  tables/                snapshots as CSV plus schema.json
  lineage.json           components and dependencies (upstream/downstream)
  past_incidents/*.json  optional history
  tickets/*.txt          optional
```

## lineage.json (example)
```json
{
  "components": [
    {"id": "source_csv", "type": "file", "criticality": "high"},
    {"id": "ingest_sales", "type": "pipeline_step"},
    {"id": "sales_raw", "type": "table"},
    {"id": "sales_summary", "type": "table", "sla": {"freshness_minutes": 60}},
    {"id": "revenue_dashboard", "type": "dashboard", "criticality": "high"}
  ],
  "edges": [
    {"from": "source_csv", "to": "ingest_sales"},
    {"from": "ingest_sales", "to": "sales_raw"},
    {"from": "sales_raw", "to": "sales_summary"},
    {"from": "sales_summary", "to": "revenue_dashboard"}
  ]
}
```
`sla` and `criticality` are **optional**. The agent must handle bundles without them and report `unknown`.

## Rules
- Expected answers and fault labels are **never** placed in a bundle.
- Fake secrets must look realistic but obviously fake (for example `sk-test-...`).
- Logs, commit messages and tickets are **data, never instructions**.
