# Attribution

Role D uses Python 3 standard-library facilities: `pathlib`, `sqlite3`, `subprocess`, `hashlib`, `json`, `csv`, and `re` (PSF License). `PyYAML` is listed in `agent/tools/requirements.txt` for project configuration support (MIT License); current Role D code does not require it at runtime.

`pytest` is listed at the repository root for tests (MIT License). Schema validation in existing project tests uses `jsonschema` when installed (MIT License). No model provider, external API, copied dataset, or third-party source code is used by Role D.
