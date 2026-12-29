"""python -m platform_api.make_sample

Runs HOLMES on a few practice incidents and saves the real answers for `npm run sample`. Nothing in the sample is written by hand.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time

from fastapi.testclient import TestClient

from platform_api.app import create_app
from platform_api.core.config import REPO, Settings

TARGET = REPO / "web" / "src" / "shared" / "fixtures"
PICKED = (0, 3, 4, 7, 9)  # A changed column, a false alarm, missing evidence, an outside service, a wrong query.
KINDS = ("diagnosis", "trace", "proposal", "package", "integrity")


def main() -> None:
    with tempfile.TemporaryDirectory() as folder, TestClient(create_app(Settings(data=Path(folder))), base_url="http://127.0.0.1") as client:
        get = lambda path: client.get(f"/api{path}").json()  # noqa: E731
        bundles, artifacts, studio = get("/bundles"), {}, {}
        for number in PICKED:
            case = client.post("/api/cases", json={"bundle_id": bundles[number]["bundle_id"]}).json()
            job = client.post(f"/api/cases/{case['case_id']}/runs", json={}).json()
            while job["state"] in {"queued", "running"}:
                time.sleep(0.1)
                job = get(f"/jobs/{job['job_id']}")
            base = f"/cases/{case['case_id']}/runs/{job['run_id']}/artifacts"
            artifacts[job["run_id"]] = {kind: get(f"{base}/{kind}") for kind in KINDS}
            view = get(f"/cases/{case['case_id']}/runs/{job['run_id']}/investigation")
            for item in view["evidence"]:  # The same text is already in the trace.
                item["output_masked"] = item["output_preview"] = ""
            studio[job["run_id"]] = view
        cases = [get(f"/cases/{row['case_id']}") for row in get("/cases")["items"]]
        memory = {"all": get("/memory/incidents")["items"], "similar": {row["case_id"]: get(f"/memory/incidents?similar_to={row['case_id']}")["items"] for row in cases}, "guides": get("/memory/playbooks")["items"]}
        sample = {"app": get("/app"), "overview": get("/overview"), "bundles": bundles, "cases": cases,
                  "readiness": {row["bundle_id"]: get(f"/bundles/{row['bundle_id']}/readiness") for row in bundles}}
    TARGET.mkdir(parents=True, exist_ok=True)
    (TARGET / "sample.json").write_text(json.dumps(sample, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (TARGET / "sample-studio.json").write_text(json.dumps({"runs": studio, "memory": memory}, ensure_ascii=False) + "\n", encoding="utf-8")
    (TARGET / "sample-artifacts.json").write_text(json.dumps(artifacts, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
