# HOLMES × MORIARTY: design document

SHAASTRA 2027, IITM FedEx SMART Center Hackathon, Level 2. Team: Sam Thomas, Shathiya K, Mathivadhini S, Aviral Pandey.

**HOLMES** investigates a failed data pipeline, finds the cause, suggests the smallest safe fix and stops at a person. **MORIARTY** breaks copies of a healthy pipeline in known ways, so we can check whether HOLMES is right. Both work on synthetic data only.

## 1. Architecture

```text
MORIARTY (keeps the answer)
      |  broken copy of the pipeline, called an incident bundle
      v
Bundle adapter -> 12 read-only tools -> Investigation -> Verifier -> Diagnosis
                  (masked, logged)      (playbooks)                      |
                                                                         v
Person <- Approval gate <- Sealed package <- Check on a copy <- Fix playbook
  |  approve, reject
  |  or look again ---------> HOLMES reads more and makes a new version
```

| Part | What it does | Code |
|---|---|---|
| Adapter and tools | The only way to read a bundle. Paths cannot leave it | `agent/tools/` |
| Investigation | Reads the alert, tests possible causes, scores them | `agent/core/` |
| Playbooks | What to check and what to suggest, per failure class | `playbooks/`, `playbooks/remediation/` |
| Remediation and approval | Builds the fix, checks it, seals the package, records decisions | `agent/remediation/`, `agent/approval/` |
| MORIARTY | 41 repeatable faults in the public catalog, plus experimental ones | `faults/`, `platform_api/services/moriarty/` |
| Evaluation | Scores answers with keys that the agent never sees | `benchmark/` |
| App | Dashboard, incidents, Lab and results on the user's own computer | `platform_api/`, `web/` |

The app starts HOLMES in a separate process for each incident. It gives HOLMES the evidence and an output folder, never the answer. A bundle holds the alerts, logs, run history, metrics, settings, table samples, code history, dependency map, tickets and past incidents.

## 2. Investigation framework

1. **Detect.** Read the alerts. Group alerts only when timing and the dependency map connect them. Decide if there is a real incident.
2. **Pick a playbook.** The failing step and the error point to one of nine classes. `generic.yaml` is used when nothing fits.
3. **Test rival causes.** Each cause has checks and a rule-out condition. A missing column, for example, needs the error, the agreed columns and the real file header.
4. **Score.** `score = (1 + support) / (2 + support + contradiction)`. Direct evidence counts 2, indirect 1, and repeats count once. Scores rank causes. They are not probabilities.
5. **Set the confidence.** Independent sources that agree (0.30), rivals ruled out (0.25), a timeline that fits (0.25) and direct evidence (0.20), minus penalties for contradictions and dropped claims.
6. **Verify.** Every quote must exist in real tool output. Claims with made-up quotes are dropped.
7. **Answer.** Cause found, false alarm or not sure. "Not sure" lists the missing evidence and names no cause.

HOLMES works offline with fixed rules. Gemini is optional. It can review the answer or suggest a class for an unknown error, but it cannot add a cause that the evidence does not show.

## 3. From the cause to the approval package

A fix playbook for the class picks one action: change the code, change a setting, correct the data, wait and retry, escalate to the owner, look further, or do nothing.

- **Exact changes need proof.** HOLMES tests the change on a copy or in memory: the patch must fit, and the check must show that the problem goes away. In practice incident 10 the query gives 0.00 as it is and 13,852.40 with the change, the same as the raw orders. Without proof, HOLMES gives advice instead of an edit.
- **The package** holds the cause, evidence, exact change, prerequisites, expected effect, risks, checks, rollback, prevention and HOLMES's own doubts, as JSON and as one HTML page with a summary first.
- **The seal.** The package and the evidence have SHA-256 fingerprints. If either changes, approval is refused.
- **The gate.** Approval is also refused if the cause is not confirmed, confidence is low, a quote fails its second check or the fix looks unsafe. "Look again" makes HOLMES read more and keeps every earlier version.
- **Nothing is applied.** No tool or button can do it. `applied` always stays `false`.

## 4. Tools

| Evidence | Tools |
|---|---|
| Logs, metrics, runs | `read_logs`, `read_metrics`, `read_runs` |
| Files, settings | `list_files`, `read_file_head`, `read_config` |
| Data | `run_sql` (one SELECT on an in-memory copy), `check_schema` |
| Code | `git_log`, `git_show` |
| Context | `lineage`, `search_past_incidents` |

Each call returns masked text, a call number and safety flags. One incident may use at most 12 calls, 15 minutes and 60,000 tokens.

## 5. Guardrails

- **Read-only.** There is no write or free command tool. Fingerprints before and after each run show that the evidence did not change.
- **Untrusted text.** Logs, commits and tickets are data. Lines that try to give orders are replaced with `[QUARANTINED]` and flagged.
- **Secrets.** Known formats of passwords, keys and personal data are masked before a model, trace or report can see them.
- **No hidden answers.** HOLMES never receives the answer keys. The app locks MORIARTY's answer before HOLMES starts.
- **Hosted models.** The organizers have not confirmed permission yet, so only our own synthetic data may go to one. The default is no model.

## 6. Adding a new failure class

The agent code does not have to be rewritten:

1. Add `playbooks/<class>.yaml` with hypotheses, checks, rule-out conditions and error wordings.
2. Add `playbooks/remediation/<class>.yaml` with the action, risks, checks and rollback.
3. Add the class name to `contracts/diagnosis.schema.json`, and to one list if Gemini may suggest it.
4. Add a fault to `faults/catalog/` and run the benchmark.

A new wording for an existing class is one YAML entry. Unknown wordings fall back to clues in the files, such as a header that does not match, or stay "not sure". The full guide is in [ADD_A_FAILURE_CLASS.md](ADD_A_FAILURE_CLASS.md).

## 7. Results

Synthetic incidents, offline, no model, 29 December 2026. The private set ran on 24 December with earlier versions.

| Test | Result |
|---|---:|
| Right kind of cause, 41 known faults with 3 seeds each | 123 / 123 |
| Same faults, 8 further seeds | 321 / 328 |
| Same faults on 2 other pipelines and 4 file formats | 492 / 492 |
| Exact changes that passed their check on a copy | 45 / 45 |
| Approval refused after a package was edited | 114 / 114 |
| Practice incidents where the action matches our key | 8 / 10 |
| Private unseen set, first run | 5 / 12 |
| Same private set after our updates | 7 / 12 |

We wrote both the known faults and the rules, so the private set is the fairer guide. All 7 misses in the second row mix up two causes at the outside email service: "cannot be found" and "wrong password". In the 2 action misses HOLMES suggests renaming the column back in the delivered file, which our key does not list. Runs with the same seed give the same answer. The commands are in the [README](../README.md).

## 8. Known limits

- All data is synthetic and follows one bundle layout. Another layout needs a change in the adapter.
- HOLMES depends on known wordings and file clues. When we replaced error texts with meaningless codes, it solved 34 of 131 cases and said "not sure" in the rest. It gave no wrong cause.
- Three experimental faults with new mechanisms, such as totals counted twice, are still beyond it. It answered "not sure" in all 30 tries.
- A real quote proves that the evidence exists, not that it explains the failure.
- A check on a copy is not a production test. A person must still test the fix.
- Masking and the detection of planted orders use patterns and can miss unusual ones.
- The app saves the reviewer's name but does not check who it is.
- HOLMES gives one diagnosis per run. Two separate problems at once are not handled well.
