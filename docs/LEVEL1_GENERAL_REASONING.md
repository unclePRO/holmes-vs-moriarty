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

## Blind result, Rounds 8 to 12

90 new cases written by Member B. The code was already pushed and unchanged when it first ran on them.

| Version | Right | Wrong type of failure named |
|---|---:|---:|
| `main` before this work | 26/90 (29%) | see note |
| This work, first run (`0f814fc`) | **56/90 (62%)** | 1 |

A case counts as right only when the status, type and cause details all match. Three more answers named the right type but missed a detail. Most other misses ended as inconclusive.

Note: the scorer counted 7 confirmed but incorrect answers for `main` and 4 for this work, including answers that only missed a detail.

## What the blind rounds changed

The misses were then read and grouped, and these general rules were added:

- More kinds of terminal failure: locks, replication, stream positions, cut-off transfers, network path limits, declared type limits.
- An error inside a file that was edited just before the run points at the code.
- **A setting that loses rows in a run that reports success.** The log, the deployed file and the change history must agree.
- **A quality warning with a measured share of bad rows.** One bad row, or a check that says it is within tolerance, does not count.
- A query that returns nothing for a day that has input.
- A harmless warning is dismissed only when the alert reports no damage and every healthy-run check passes.

## All results (offline)

| Set | Before | Now |
|---|---:|---:|
| Rounds 3 to 7 (revealed) | 59/84 | 84/84 |
| Rounds 8 to 12 (revealed after the first run) | 26/90 | 90/90 |
| Public benchmark, seeds 1 to 3 | 123/123 | 123/123 |

These rounds were read while building, so "Now" is a regression result and not an unseen score.

Four more sets were written and locked before each was run. These are **first-run** scores. They check status and type only.

| Locked set | Before | First run | Wrong answers |
|---|---:|---:|---:|
| 1 to 3: 150 cases, before Rounds 8 to 12 | 51/150 (34%) | 129/150 (86%) | 4 |
| 4: 60 cases, after the rules above | 41/60 (68%) | **47/60 (78%)** | 2 |

"Before" for set 4 is the version that ran on the blind rounds.

## Limits

- The best estimate for unseen cases is 62% from the blind rounds, or 78% on the author's own later set. It is not the 100% on revealed rounds.
- The code changed after each set, so the final version has not had a first run on unseen cases.
- The Gemini path is tested with a stand-in client. It has not been run against the live model.
- Some boundaries are a matter of labelling. A full disk is `gcp_service` when the managed database is named and `data_pipeline` otherwise.
- Two failures at once, or a cause that only shows in an unread file, still end as inconclusive.
