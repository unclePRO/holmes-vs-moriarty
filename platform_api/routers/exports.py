from __future__ import annotations

import json

from fastapi import APIRouter, Response

from agent.safety.masking import mask_value
from platform_api.core.errors import PlatformError
from platform_api.core.models import ArtifactKind
from platform_api.core.platform import PlatformDep
from platform_api.core.store import FILES

router = APIRouter(prefix="/api", tags=["exports"])
REPORT_POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox"


@router.get("/cases/{case_id}/runs/{run_id}/artifacts/{kind}")
def artifact(case_id: str, run_id: str, kind: ArtifactKind, platform: PlatformDep, download: bool = False) -> Response:
    """One result from a fixed list. There is no way to ask for a file by name."""
    files = platform.store.files(case_id, run_id)
    if kind == "manifest":
        body, media, name = json.dumps(files.manifest.model_dump(), indent=2), "application/json", "run.json"
    elif kind in {"report", "l1_report"}:
        name, media = FILES[kind], "text/html"
        try:
            body = (files.out / name).read_text(encoding="utf-8")
        except OSError:
            raise PlatformError(409, "artifact_unavailable", "This run did not produce that report.") from None
    else:
        body, media, name = json.dumps(mask_value(files.json(kind)), indent=2, ensure_ascii=False), "application/json", FILES[kind]
    headers = {"Content-Security-Policy": REPORT_POLICY} if media == "text/html" else {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{run_id}_{name}"'
    return Response(body, media_type=media, headers=headers)
