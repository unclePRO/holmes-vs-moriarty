# bundle_gen (Role A)

Makes **healthy** practice bundles: the evidence folder HOLMES investigates. MORIARTY (`faults/`) copies a healthy bundle and breaks the copy.

```bash
python -m bundle_gen.make_bundle                                  # seed 1 -> runtime/bundles/healthy
python -m bundle_gen.make_bundle --seed 7 --out runtime/bundles/b7
pytest tests/a_bundle                                             # generator tests
```
Options: `--seed N` (default 1), `--out DIR`, `--days N` (daily runs, default 7), `--today YYYY-MM-DD` (default 2026-12-23, keeps bundles reproducible).

- Same seed gives the same bundle, git hashes included. Another seed changes names, amounts, row counts, noise and secrets.
- It only deletes an `--out` folder that has a `.bundle_marker.json`; any other non-empty folder is refused.
- Needs `git` on the command line. No other packages.
- Exact file formats: [`BUNDLE_FORMAT.md`](BUNDLE_FORMAT.md).

## Try another pipeline or file format
```bash
python -m bundle_gen.reshape --bundle runtime/bundles/healthy --out runtime/bundles/parcels --profile parcels --input-format jsonl
```
- Works on healthy and on broken bundles. The original is never changed.
- `--profile`: `sales` (names unchanged), `parcels` or `payroll`. `--input-format`: `csv`, `tsv`, `semicolon` or `jsonl`.
- Components, tables, files, columns, change records and the git history are renamed together. Dates and authors stay.
- From Python, `reshape(...)` returns a function that renames an expected component.
- The pipeline code inside `repo/` keeps its CSV reader, so use other formats to test the agent, not to run that code.

## If you read or break a bundle
- Copy a healthy bundle with `shutil.copytree` (keeps file times) and change only the copy. Never write expected answers into a bundle.
- Keep the log grammar. Log messages come from `repo/pipeline/*.py`, so an error line should be something that code could print: `ERROR <step> <exception text>`, then `ERROR run failed status=failed duration=2.4s`.
- Files a fault usually touches: `logs/pipeline.log`, `runs/pipeline_runs.json`, `metrics/run_metrics.csv`, `data/incoming/sales.csv`, `config/`, `changes/change_history.json`, `repo/` (a new commit), `incident.json`. Set times with `os.utime` for files you change (all times are IST).
- Healthy bundles have noise (late file, slow API call, a retry that worked), so a false alarm is believable.
- Do not depend on `.bundle_marker.json`; organizer bundles will not have it.
- `repo/` is a real git repo. If git says `detected dubious ownership` (the bundle was copied by another user), run git with `-c safe.directory=<bundle>/repo`.

## Files
- `make_bundle.py`: the generator
- `reshape.py`: copies a bundle as another pipeline or file format
- `repo_templates.py`: code and commit history of the pipeline repo inside each bundle
- `BUNDLE_FORMAT.md`: exact formats written
- `requirements.txt`: packages for Role A's tools (the generator needs none)
