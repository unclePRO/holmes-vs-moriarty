from __future__ import annotations

import hashlib
import io
import json
import zipfile

from fastapi import APIRouter, Response

from agent.safety.masking import mask_value
from platform_api.core.errors import PlatformError
from platform_api.core.files import now
from platform_api.core.models import ArtifactKind
from platform_api.core.platform import PlatformDep
from platform_api.core.store import FILES, RunFiles

router = APIRouter(prefix="/api", tags=["exports"])
REPORT_POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox"


def _content(files: RunFiles, kind: str) -> tuple[str, str]:
    """The masked text of one result, and its file name."""
    if kind == "manifest":
        return json.dumps(files.manifest.model_dump(), indent=2) + "\n", "run.json"
    if kind in {"report", "l1_report"}:
        try:
            return (files.out / FILES[kind]).read_text(encoding="utf-8"), FILES[kind]
        except OSError:
            raise PlatformError(409, "artifact_unavailable", "This run did not produce that report.") from None
    return json.dumps(mask_value(files.json(kind)), indent=2, ensure_ascii=False) + "\n", FILES[kind]


@router.get("/cases/{case_id}/runs/{run_id}/artifacts/{kind}")
def artifact(case_id: str, run_id: str, kind: ArtifactKind, platform: PlatformDep, download: bool = False) -> Response:
    """One result from a fixed list. There is no way to ask for a file by name."""
    body, name = _content(platform.store.files(case_id, run_id), kind)
    page = name.endswith(".html")
    headers = {"Content-Security-Policy": REPORT_POLICY} if page else {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{run_id}_{name}"'
    return Response(body, media_type="text/html" if page else "application/json", headers=headers)


@router.get("/cases/{case_id}/runs/{run_id}/dossier")
def dossier(case_id: str, run_id: str, platform: PlatformDep) -> Response:
    """Every masked result of one run in a ZIP, with a checksum for each file. The evidence itself is never included."""
    with platform.store.lock(run_id):
        files = platform.store.files(case_id, run_id)
        parts = dict(reversed(_content(files, kind)) for kind in files.manifest.artifacts)
    package = files.json("package") if "package" in files.manifest.artifacts else None
    review_summary = None
    if isinstance(package, dict):
        approval = package.get("approval") or {}
        verification = package.get("verification") or {}
        review_summary = {
            "revision": package.get("revision"),
            "approval_state": approval.get("state"),
            "identity_mode": approval.get("identity_mode"),
            "decisions": mask_value(approval.get("decisions") or []),
            "verification": {
                "evidence_ok": verification.get("evidence_ok"),
                "safety_ok": verification.get("safety_ok"),
                "target_exists": verification.get("target_exists"),
                "gate_rechecked": verification.get("gate_rechecked"),
                "issues": verification.get("issues") or [],
            },
            "proposal_applied": False,
        }
    record = {"case_id": case_id, "run_id": run_id, "exported_at": now(), "synthetic": files.manifest.synthetic, "bundle_digest": files.manifest.bundle_digest,
              "code_revision": files.manifest.code_revision, "applied": False, "review_summary": review_summary, "note": "Secrets are masked. The original evidence is not included. An approved fix has not been applied.",
              "sha256": {name: hashlib.sha256(body.encode("utf-8")).hexdigest() for name, body in parts.items()}}
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in {**parts, "contents.json": json.dumps(record, indent=2) + "\n"}.items():
            archive.writestr(f"{run_id}/{name}", body.encode("utf-8"))
    return Response(memory.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="holmes_{run_id}.zip"'})
