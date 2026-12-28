# Level 1: explaining failures no rule has seen

## What was wrong

Rounds 6 and 7 scored 3/18 and 8/18 while rounds 3 to 5 scored 48/48. The evidence was not missing. In most failed cases the log stated the cause and the run record repeated it, for example `ChecksumMismatchError: staged payments.csv sha256=... does not match manifest`.

- **A cause was accepted only if a wording rule knew it.** Each round added rules for its own wordings, so the next round started again from zero.
- **Gemini could not win.** A proposal was accepted only with structured `check` and `expected` records. Ordinary logs do not contain them, so 0 of 40 proposals passed.

## What changed

`agent/core/general_reasoning.py` runs after the specific rules and asks three questions:

1. **Did an error end the run, and does the run record confirm it?** The error is then classified by meaning: what failed, which component it names and in which step. A setting is blamed only if the deployed file holds the reported value.
2. **Did the run succeed but miss its destination?** Deployed settings are compared with what the load used.
3. **Is the output wrong?** Output that disagrees with its input, plus one changed query, points at the SQL. Output that matches a measurably abnormal input points at the data.

Every answer cites at least two artifacts. An error that does not say what went wrong, or that the run record contradicts, stays inconclusive.

**Gemini's role:** it may name the class of an error that is already verified. It must cite that exact error and report no contradiction. It cannot blame a setting, and confidence is capped at medium.

**When a wording rule disagrees:** if that rule rests on the same single log line, the general reading decides, provided its evidence is strong.

## Results (offline)

| Set | Before | After |
|---|---:|---:|
| Rounds 3, 4, 5 (revealed) | 48/48 | 48/48 |
| Round 6 (revealed) | 3/18 | 18/18 |
| Round 7 (revealed) | 8/18 | 18/18 |
| Public benchmark, seeds 1 to 3 | 123/123 | 123/123 |

Rounds 6 and 7 were read while building this, so they are regression results. Three more sets were written and locked before each was run. These are the **first-run** scores, before any fix based on them. They check status and class, not the exact component or severity.

| Locked set | Before | After, first run | Wrong answers, first run |
|---|---:|---:|---:|
| 1: 58 unfamiliar errors | 20/58 | 54/58 | 2 |
| 2: 42 errors, 14 silent failures, healthy runs and traps | 24/56 | 49/56 | 2 |
| 3: 36 errors in different words | 7/36 | 26/36 | 0 |
| **Total** | **51/150 (34%)** | **129/150 (86%)** | **4** |

## Limits

- The locked sets were written by the author of this change, on two of the Round 6 and 7 pipelines. A fresh blind round from Member B is the real test.
- The code changed after each set. The final version has not had a first run on unseen cases.
- The Gemini path is tested with a stand-in client. It has not been run against the live model.
- Some boundaries are a matter of labelling. A full disk is `gcp_service` when the managed database is named and `data_pipeline` otherwise.
- Two failures at once, or a cause that only shows in an unread file, still end as inconclusive.
