# Attribution

Role D uses Python 3 standard-library facilities: `pathlib`, `sqlite3`, `subprocess`, `hashlib`, `json`, `csv`, and `re` (PSF License). `PyYAML` is listed in `agent/tools/requirements.txt` for project configuration support (MIT License); current Role D code does not require it at runtime.

`pytest` is listed at the repository root for tests (MIT License). Schema validation in existing project tests uses `jsonschema` when installed (MIT License). No model provider, external API, copied dataset, or third-party source code is used by Role D safety tools or the Role 3 offline evaluation and reporting modules (`agent/level2.py`, `benchmark/level2_scoring.py`, `benchmark/eval_reports.py`), which rely solely on the Python standard library (`argparse`, `datetime`, `hashlib`, `html`, `importlib`, `json`, `os`, `pathlib`, `re`, `subprocess`, `sys`, `time`).

## Libraries used by the app and the optional model

| Used for | Library | Licence |
|---|---|---|
| Server | FastAPI, Pydantic | MIT |
| Server | Uvicorn, HTTPX | BSD-3-Clause |
| Web pages | React, React Router, Recharts, React Flow (`@xyflow/react`), Vite | MIT |
| Web pages | TypeScript | Apache-2.0 |
| Font | Cabin, through Fontsource | OFL-1.1 |
| Optional Gemini mode | `google-genai` | Apache-2.0 |

The app loads all of them from its own files, not from other sites.
