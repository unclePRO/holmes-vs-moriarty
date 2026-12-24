# Attribution

HOLMES is team-built: Role A supplies bundle generation and HTML reporting; Role B supplies fault injection and benchmark evaluation; Role C supplies the investigation loop and Gemini client; and Role D supplies the read-only adapter, masking, safety controls, and evidence verifier.

The project uses Python 3 standard-library facilities including `pathlib`, `sqlite3`, `subprocess`, `hashlib`, `json`, `csv`, `re`, `argparse`, and `dataclasses` (PSF License). The repository requirements also include `pytest` (MIT), `jsonschema` (MIT), `PyYAML` (MIT), `python-dotenv` (BSD-3-Clause), and the Google Gen AI SDK, `google-genai` (Apache-2.0). Gemini is used only for documented synthetic development comparisons; no provider credentials or organizer evidence are committed.

The project contains no copied third-party source code or external dataset. Synthetic bundles, fault catalogues, playbooks, reports, benchmarks, and evaluation fixtures were authored for this repository by the team.
