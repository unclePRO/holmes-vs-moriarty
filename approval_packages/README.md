# Approval packages for the practice incidents

HOLMES made these on 29 December 2026 from commit `42a7d18`, offline, without an AI model. It used 90 tool calls and 0 tokens for all ten. Nothing in them has been applied, and none has been approved.

| Incident | Result | Kind of problem | Confidence | Suggestion | Tool calls |
|---|---|---|---|---|---:|
| [practice_01_schema_mismatch](practice_01_schema_mismatch/report.html) | Cause found | `schema_contract` | high, 0.875 | Correct the data | 9 |
| [practice_02_pipeline_failure](practice_02_pipeline_failure/report.html) | Cause found | `data_pipeline` | high, 0.75 | Escalate to the owner | 8 |
| [practice_03_config_mismatch](practice_03_config_mismatch/report.html) | Cause found | `infra_config` | high, 0.75 | Change a setting | 8 |
| [practice_04_false_alarm](practice_04_false_alarm/report.html) | False alarm | `none` | high, 0.917 | Nothing to do | 8 |
| [practice_05_missing_evidence](practice_05_missing_evidence/report.html) | Not sure | `other` | low, 0.3 | Look further | 11 |
| [practice_06_grouped_alerts](practice_06_grouped_alerts/report.html) | Cause found | `data_pipeline` | high, 0.75 | Escalate to the owner | 8 |
| [practice_07_gcp_service](practice_07_gcp_service/report.html) | Cause found | `gcp_service` | high, 0.75 | Wait and retry | 8 |
| [practice_08_api_dependency](practice_08_api_dependency/report.html) | Cause found | `api_dependency` | high, 0.917 | Wait and retry | 8 |
| [practice_09_unrelated_alerts](practice_09_unrelated_alerts/report.html) | Cause found | `schema_contract` | high, 0.875 | Correct the data | 10 |
| [practice_10_distracting_evidence](practice_10_distracting_evidence/report.html) | Cause found | `sql_transform` | high, 0.917 | Change the code | 12 |

Each folder holds:

- `package.json`: the approval package for machines, with diagnosis, evidence, fix, risks, checks, rollback and seal.
- `report.html`: the same package for people. Download it and open it in a browser.
- `trace.json`: the reasoning, step by step, with every tool call, what it returned and which causes were ruled out.
- `integrity.json`: fingerprints of the evidence before and after the run. They match.
- `provenance.json`: the code version, the mode and the time.

Make them again:

```bash
python -m benchmark.build_practice_bundles
python -m benchmark.run_level2_practice --out runtime/l2_practice
```

IDs and times differ on every run. The answers stay the same.
