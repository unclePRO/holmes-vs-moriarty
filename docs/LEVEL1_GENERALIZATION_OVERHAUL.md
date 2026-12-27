# HOLMES Level 1 generalization overhaul

The frozen offline candidate scores **15/15 on Round 4** and **18/18 on Round 5** under the unchanged scorer and the 12-call limit. All 33 outputs pass evidence authenticity, schema, integrity and uncertainty checks. These rounds informed development. Member B’s sealed evaluation is required to establish performance on genuinely unseen mechanisms.

## Baseline and evidence

The supplied archive identifies `sam-ml` at `c8d327d58f66c7b09069aef61d5ad061ad2f86cb`. Before edits, the live tree and extracted source both matched all 204 file hashes in its candidate manifest. The dirty tree included the Round 3 recovery. The recorded patch digest differed from a fresh `git diff --binary HEAD` digest, so the comparison used the per-file manifest. Offline execution from the archived source reproduced the supplied Round 4 and Round 5 root-cause scores and each round’s total tool calls.

| Evidence from supplied traces | Round 4 | Round 5 |
| --- | ---: | ---: |
| Offline cases at exactly 12 calls | 15/15 | 18/18 |
| Gemini cases at exactly 12 calls | 15/15 | 18/18 |
| Archived hosted requests | 6 | 13 |
| Provider-reported tokens | 11,944 | 26,885 |
| Cases with validated advice | 6 | 12 |
| Model-requested reads executed | 0 | 0 |
| Final decisions recorded as deterministic, both modes | 30/30 | 36/36 |

The baseline used the final calls for broad supplemental reads and history. It then sent an advisory packet with at most 16 excerpts cut to 280 characters. A validated proposal could select a category of evidence, but the tool budget was already spent. `_assess` had no mechanism to turn a proposal into verified premises. The existing grounding gate verified quotes, scoped causes and checked corroboration after a deterministic detector generated a candidate. The result was accurate citation attribution alongside many missed mechanisms.

### Missed cases in the frozen baseline

“Missing candidate” means a diagnosis was feasible from the listed evidence after targeted collection or interpretation. The two deliberate abstentions are listed separately.

| Case | Primary failure classification | Evidence and interpretation |
| --- | --- | --- |
| R4 01 | Candidate mechanism not generated | Extract reported required lookback 1 and configured 7. The deployed setting and failed-run record support an infra configuration mismatch. Gemini identified it. |
| R4 03 | Candidate mechanism not generated | The extract error names an overlapping partition and staged rows. The run independently failed. Gemini proposed the extraction-window mechanism. |
| R4 07 | Evidence collected but not understood | The validation warning and scoped quality report agree on six negative values. The report used `component` and the warning lacked a check name. |
| R4 08 | Evidence collected but not understood | The warning reported ten duplicate keys and 32 distinct keys from 42 rows. The report corroborated the same count and scoped output. |
| R4 12 | Incorrect domain mapping | Validation failed with a decoder error, and the deployed parser specified UTF-8. The baseline assigned general data quality. |
| R4 13 | Candidate mechanism not generated | The load named its effective skip setting and wrote zero rows. The deployed settings and successful run with zero output corroborated the silent write suppression. |
| R4 14 | Incorrect recovery decision | After HTTP 503, the same dependency stage returned 200. The output reconciled and the dashboard refreshed. Gemini noted recovery. |
| R5 02 | Incorrect recovery decision | The completed backfill concerned an older partition. The current partition had its own successful run and reconciled publication. |
| R5 04 | Evidence available but not collected | The active transform logged a 12-row boundary shift and the materialized summary had 24 of 36 records. A pre-run diff changed the date calculation to UTC. Gemini recognized the shift, with an alternative domain. |
| R5 05 | Incorrect recovery decision | The lookup fallback covered all records, enrichment returned 200, and the current dashboard reconciled despite reduced cache hits. |
| R5 06 | Candidate mechanism not generated | The connection failed at name resolution and the run terminated. DNS cutover context is secondary to the observed connectivity failure. |
| R5 09 | Candidate mechanism not generated | Validation named a NOT NULL primary-key failure. The schema and incoming sample establish the specific required key and missing values. |
| R5 10 | Candidate mechanism not generated | The enrichment error identifies an expired vendor server certificate and exhausted retries. This acts through the external dependency. |
| R5 12 | Incorrect domain mapping | The input contained nested values where the source contract expected a scalar decimal. The baseline attributed general data quality. |
| R5 13 | Evidence collected but not understood | Runtime showed one field under the deployed delimiter. The delivered header produces the expected width under the alternate delimiter. This is parser configuration. |
| R5 14 | Candidate mechanism not generated | Load telemetry records a held lock, deadlock and exhausted retries. The active execution failed. |
| R5 15 | Evidence available but not collected | Summary counts and totals tripled after a SQL change added a join, with a current-run fan-out signal. The baseline lacked the right code and reconciliation combination. |
| R5 16 | Evidence available but not collected | The current warning named an input-scale anomaly. The corresponding earlier delivery gives a comparison sample. The measured anomaly supports diagnosis, while the units remain a suspected explanation. |
| R5 17 | Incorrect domain and component mapping | The extract job failed while staging locally. The record supports a pipeline operation blocked by exhausted space, with no specific infrastructure configuration change established. |
| R5 18 | Verification failure | The stored finish time precedes the dependency error, while the recorded duration and terminal log agree. The original two-second tolerance addressed small skew only. |

R4 case 04 has insufficient execution and causal evidence. R5 case 11 contains conflicting evidence that remains unresolved. Both were and remain justified abstentions. All 20 missed root-cause labels were feasible to address locally at the relationship or attribution level. The fixed budget contributed globally through collection order and Gemini starvation. The archive shows three wrong confirmed domains across the two rounds, counted once per case.

## Architecture

### Before

```mermaid
flowchart LR
    A[Alert and lineage] --> B[Batch evidence collection]
    B --> C[Deterministic candidates]
    C --> D[Quote and outcome gate]
    D --> E[Final diagnosis]
    C --> F[Late Gemini review]
    F --> G[Gap selection with remaining calls]
    G -. Budget exhausted in archived rounds .-> B
```

### After

```mermaid
flowchart LR
    A[Alert, lineage and current run] --> B[Normalize observations]
    B --> C[Deterministic candidates and typed premises]
    B --> D[Bounded Gemini review]
    D --> C
    C --> E[Local grounding and causal verification]
    E --> F{Resolved?}
    F -->|Yes| G[Verified diagnosis or health]
    F -->|No| H[Rank next approved evidence operation]
    D --> H
    H -->|Read fits remaining budget| B
    H -->|No useful read or budget exhausted| I[Justified abstention]
```

| Area | Implementation |
| --- | --- |
| Investigation | `investigation.py` ranks core reads, independent observations, contracts, configuration, and pre-run revisions. It excludes duplicates and unavailable paths. `practice_diagnosis.py` reassesses after each read. It preserves impact and contradiction checks on early exits. Reconciliation and relevant transform evidence outrank broader model suggestions when the measured output diverges. |
| Shared adjudication | `causal_hypotheses.py` represents typed proposals, scoped component and run, causal premises, expected consequences, sources, contradictions, gaps and verification status. Locally supported proposals enter the existing cause competition and exact-citation verifier. Existing detectors retain their established representation and enter the same competition through the cause adapter. |
| Proof | Typed checks compare expected, minimum, maximum and deadline values with runtime measurements. Confirmation requires incident scope, distinct sources, compatible values, an independently recorded outcome naming the same check and component, and temporal consistency. A contradicting current measurement blocks confirmation. |
| Offline interpretation | Generic relationship checks cover declared versus effective configuration, parser widths, quality warning/report agreement and delivered schema violations. Operational discovery also uses stage, dependency, terminal outcome, the active partition and observed code changes. For incompatible finish times, the original exact error match must also align with a terminal log and an independently recorded duration. |
| Transform and scale | Changed SQL is evaluated against current raw and materialized counts and totals. The join path requires proportional count and total inflation, a runtime multiplicity signal and a newly added join. The scale comparison uses the same numeric field in comparable bounded samples. Historical observations are inventory context. |
| Model | Packet context prioritizes current evidence and keeps whole excerpts within a combined byte bound. Gemini can point to an approved operation or propose a declaration/measurement pair. Local code validates IDs and recomputes all factual relations. Two rounds and a shared retry allowance bound the hosted interaction. Traces record call IDs, usage, fallback, supported and unresolved proposals, and the counterfactual on the same evidence without model premises. |

The bundled organizer statement’s Rule 9 describes a proposed 15-minute wall clock and declared model, token and tool-call usage. It does not specify a numerical call cap. The repo’s established defaults remain 12 tool calls, 900 seconds and 60,000 tokens. A separate 16-call experiment produced the same scores and used the same number of calls on these revealed rounds. No capability was added for arbitrary model commands, SQL mutations, artifact execution or remediation.

## Validation

| Variant | Round 4 | Round 5 | Interpretation |
| --- | ---: | ---: | --- |
| Frozen baseline, offline rerun | 8/15 | 5/18 | Unchanged scorer |
| Adaptive controller with frozen deterministic assessment | 12/15 | 13/18 | Isolates the controller and changed evidence access with frozen diagnosis rules |
| Frozen baseline with genuine archived Gemini advice | 8/15 | 5/18 | Advice verified, zero approved follow-up reads |
| Full release, offline | 15/15 | 18/18 | Revealed development |
| Full release, genuine Gemini | 15/15 | 18/18 | Revealed development, with two provider-rate-limit fallbacks in Round 5 |

A separate ablation held both provider responses and reads fixed on the synthetic phase-spacing case. Replaying the recorded responses with the verifier enabled diagnosed the cause. Disabling only the generic verification entry point preserved the model-requested configuration read and returned inconclusive. This isolates verification from the effect of the read. No round-wide causal uplift from model reasoning was observed.

Round 3’s previously scored recovery is **15/15**, from **9/15** before recovery. In the initial overhaul replay with local Round 3 bundles, 14/15 dispositions matched the frozen candidate. The difference was the validation parser’s handling of “expected” versus “expects,” which was corrected with the same contract check and covered by the existing tests. The local Round 3 bundles were in temporary storage and became unavailable before a final replay. The Round 3 answer key was unavailable for fresh scoring. The scored recovery and final overhaul results are therefore reported separately.

The public benchmark scored **123/123** and the renamed-pipeline robustness suite scored **12/12** versus **9/12** on this frozen baseline. The full suite passed **316 tests and 41 subtests**. The six new tests include a novel phase-spacing mechanism and minimal pairs that vary the observed value, opposing telemetry, linked failed check and terminal result. The live version of the phase-spacing case used **2 hosted requests, 2,289 reported tokens, 7 read-only tool calls, and 5.441 seconds**. Configuration was read in response to the first proposal. The second proposal was confirmed from the configuration, the run-scoped measurement and the independent outcome. The runtime derived the domain from the declaration source even though the proposal mechanism itself came from Gemini.

The round counts assess development regressions. The test fixtures exercise structural variation and negative examples. A separately sealed family holdout, the independent known-versus-new breakdown and confidence calibration are still outstanding. Provider traces and sample times vary with model responses and network latency.

### Confidence, latency and resource usage

| Mode | Round | Mean wall time | Calls | Hosted requests | Reported tokens | Model-requested reads |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Frozen offline | 4 | 0.137 s | 180 | 0 | 0 | 0 |
| Frozen offline | 5 | 0.113 s | 216 | 0 | 0 | 0 |
| Archived Gemini | 4 | 1.709 s | 180 | 6 | 11,944 | 0 |
| Archived Gemini | 5 | 2.444 s | 216 | 13 | 26,885 | 0 |
| Release offline | 4 | 0.125 s | 122 | 0 | 0 | 0 |
| Release offline | 5 | 0.125 s | 145 | 0 | 0 | 0 |
| Release Gemini | 4 | 1.815 s | 127 | 10 | 28,280 | 9 |
| Release Gemini | 5 | 1.355 s | 146 | 10 | 21,145 | 6 |

Offline investigation used 6–11 calls per case. Gemini used 6–12. Across both release modes, the same 27 cases had high-confidence diagnoses, four had high-confidence false alarms and two had low-confidence abstentions. All four release scorecards show 100% citation authenticity, schema validity, bundle integrity and temporal grounding. The Gemini runs recorded two rate-limit fallbacks in Round 5 on the scale and join cases. Both recovered locally. Model-assisted reads did not create a net accuracy difference between the revealed-round modes. The genuine phase-spacing replay separately established a decision change from a verified novel proposal.

Raw scorecards and traces are under [the replay directory](../runtime/generalization-replay). The scorer and shared schemas match the frozen source.

### Remaining errors and boundaries

- R4 case 08 and R5 case 16 retain medium severity where the labels expect high. The runtime measures invalid output and lacks independent business-impact evidence supporting a higher tier.
- Rule coverage is bounded. A typed proposal currently needs the policy/measurement/outcome record pattern or existing local verification. Arbitrary causal graphs, automatic checks from novel code syntax, and independently measured join-side key multiplicities remain gaps.
- Member B should review DNS versus infrastructure configuration, external server certificate versus access authentication, and local staging disk failure versus infrastructure configuration. Member D can help expose a partition-scoped relationship or operation identity when a bundle does not report one. Existing tool and scorer contracts are the integration boundary.

## Reproduction

Use Python 3.14 and install `requirements.txt` in an isolated virtual environment. Put working directories outside the checkout so pytest cannot collect duplicate source tests. The replay wrapper in Downloads runs diagnoses before it loads the answer key and reuses `benchmark.scoring`.

```bash
root="$PWD"
pack="$HOME/Downloads/HOLMES-Rounds-4-and-5-with-Gemini.zip"
wrapper="$HOME/Downloads/evaluate_round3.py"
replay="$(mktemp -d)"
unzip -q "$pack" -d "$replay"
for round in 4 5; do
  base="$replay/round$round"
  unzip -q "$base/round${round}_bundles_for_sam.zip" -d "$base/bundles"
  (cd "$replay/source" && PYTHONPATH=. "$root/.venv/bin/python" "$wrapper" \
    "$base/bundles" "$base/answers$round.json" "$replay/baseline-$round")
  PYTHONPATH=. .venv/bin/python "$wrapper" "$base/bundles" \
    "$base/answers$round.json" "$replay/candidate-$round"
  MAX_TOOL_CALLS=16 PYTHONPATH=. .venv/bin/python "$wrapper" "$base/bundles" \
    "$base/answers$round.json" "$replay/experimental-16-$round"
  # Authorized synthetic data and configured provider required for hosted execution.
  PYTHONPATH=. .venv/bin/python "$wrapper" "$base/bundles" \
    "$base/answers$round.json" "$replay/gemini-$round" --mode gemini
done
.venv/bin/python -m pytest -q
.venv/bin/python -m benchmark.run_benchmark --split development --mode agent \
  --no-hidden-dev --seeds 3 --output-dir "$replay/public"
.venv/bin/python -m benchmark.robustness --mode offline --output "$replay/robustness.json"
.venv/bin/python -m pytest -q tests/c_agent/test_adaptive_investigation.py
# Round 3 needs the Round 3 bundles and original Member B labels.
PYTHONPATH=. .venv/bin/python "$wrapper" "$ROUND3_BUNDLES" "$ROUND3_LABELS" "$replay/candidate-3"
```

For the controller-only ablation, make a separate copy of the final candidate. In that copy only, replace the body of `_assess` in `agent/core/practice_diagnosis.py` with the body from the frozen archive. Keep the final signature and execute the offline replay from the copy. This uses the final planner with the frozen diagnostic assessment.

## Member B handoff

The [source archive](../runtime/generalization-replay/holmes-level1-generalization-candidate.zip) contains the exact runtime and test source with its [208-file SHA-256 manifest](../runtime/generalization-replay/release-manifest.json). Archive SHA-256 is `bc7b54e188f1d830e070830c9e93000120ca9f4c2fee2f0d527e65ae1c22d4b4`. The package excludes labels, incident bundles, runtime outputs and credentials. It is ready for Member B’s offline blind evaluation, subject to the open Round 3 rerun and independent acceptance gate. The working-tree candidate has no new commit.
