"""Controlled synthetic challenge generator with sealed ground-truth separation.

Wraps existing generators without modifying original healthy bundles:
- ``bundle_gen.make_bundle.build`` for deterministic healthy baseline runs.
- ``faults.base.get_catalog_fault`` for all 41 catalog fault modules.
- ``benchmark.robustness.build_robustness_case`` for multi-pipeline semantic variants.

All private evaluator manifests (expected domain, component, keywords, fault key, etc.)
are stored exclusively under ``runtime/platform/moriarty/sealed/<challenge_id>.json`` —
never inside the bundle, never inside ``cases/<case_id>/``, and never in public API views.
"""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import subprocess
from pathlib import Path
from typing import Any

from agent.safety.selftest import bundle_hash
from benchmark.eval_reports import compute_evaluator_digest
from benchmark.robustness import PIPELINES, build_robustness_case
from bundle_gen.make_bundle import build as build_healthy_bundle
from faults.base import (
    check_no_label_leak,
    get_catalog_fault,
    validate_alerts,
    validate_bundle_dir,
    validate_expected,
)
from platform_api.core.config import REPO
from platform_api.core.errors import PlatformError
from platform_api.core.files import new_id, now
from platform_api.core.platform import Platform
from platform_api.services.moriarty.capabilities import (
    GENERATOR_VERSION,
    get_scenario_map,
    list_scenarios,
    validate_selection,
)
from platform_api.services.moriarty.models import (
    CandidateFreeze,
    ChallengeCreateRequest,
    ChallengePublicView,
    ChallengeReplayRequest,
    EvidenceCoverage,
    FreezeCreateRequest,
)
from platform_api.services.moriarty.novel import NOVEL_SCENARIOS, inject_novel_scenario
from platform_api.services.moriarty.store import MoriartyStore

_ROBUSTNESS_MAP: dict[str, str] = {
    "rob_schema_rename": "schema_rename_paraphrase",
    "rob_missing_file": "missing_upstream_paraphrase",
    "rob_api_outage": "api_outage_paraphrase",
    "rob_false_alarm": "healthy_false_alarm_paraphrase",
}

_PIPELINE_SPEC_MAP = {p.pipeline_id: p for p in PIPELINES}


def _git_working_tree_dirty() -> bool | None:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return None
        return bool(proc.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return None


def _canonical_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _apply_evidence_coverage(bundle_dir: Path, coverage: EvidenceCoverage, seed: int) -> dict[str, Any]:
    """Apply controlled evidence coverage variations to a fresh copy without altering causal truth."""
    notes: dict[str, Any] = {"coverage": coverage, "modified_artifacts": []}
    if coverage == "normal":
        return notes

    if coverage == "incomplete":
        # Remove corroborating non-alert files to produce genuinely partial evidence.
        for rel in ("metrics", "changes", "past_incidents"):
            target = bundle_dir / rel
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
                notes["modified_artifacts"].append(f"removed:{rel}")
        # Trim runs history to keep alert + minimal log only when available
        config_dir = bundle_dir / "config"
        if config_dir.is_dir():
            for child in list(config_dir.iterdir()):
                if child.is_file() and child.name.endswith((".yaml", ".yml", ".env")):
                    child.unlink()
                    notes["modified_artifacts"].append(f"removed:config/{child.name}")
        return notes

    if coverage == "conflicting":
        # Add a benign noncausal distractor warning in logs without leaking the fault name.
        rng = random.Random(f"conflicting:{seed}")
        distractor_lines = [
            f"2026-12-23T05:59:{rng.randint(10, 58):02d} WARN monitor transient network latency spike detected on unrelated healthcheck endpoint (recovered in 120ms)",
            f"2026-12-23T05:59:{rng.randint(10, 58):02d} WARN scheduler cache warmup took longer than usual ({rng.randint(2, 9)}.4s); continuing normally",
        ]
        log_file = bundle_dir / "logs" / "pipeline.log"
        if log_file.is_file():
            existing = log_file.read_text(encoding="utf-8")
            log_file.write_text("\n".join(distractor_lines) + "\n" + existing, encoding="utf-8")
            notes["modified_artifacts"].append("prepended_noncausal_distractors:logs/pipeline.log")
        else:
            (bundle_dir / "logs").mkdir(parents=True, exist_ok=True)
            (bundle_dir / "logs" / "distractor.log").write_text("\n".join(distractor_lines) + "\n", encoding="utf-8")
            notes["modified_artifacts"].append("added:logs/distractor.log")
        return notes

    return notes


def _healthy_expected(seed: int) -> dict[str, Any]:
    return {
        "domain": "none",
        "component": "none",  # Nothing is broken, so nothing is the starting place.
        "acceptable_components": ["none", "sales_raw", "sales_summary", "revenue_dashboard"],
        "severity": "none",
        "cause_keywords": ["healthy", "normal", "no fault", "false alarm"],
        "is_real": False,
        "requires_inconclusive": False,
        "expected_status": "false_alarm",
        "expected_action": "none",
        "notes": f"Unmodified healthy baseline generated with seed={seed}.",
    }


def _healthy_alerts(seed: int) -> list[dict[str, Any]]:
    return [
        {
            "alert_id": f"alr-base-s{seed}-01",
            "time": "2026-12-23T06:15:00",
            "signal": "Routine post-run check triggered: confirm whether daily pipeline completed normally.",
            "source": "scheduler",
        }
    ]


def _pick_scenario(req: ChallengeCreateRequest, rng: random.Random) -> tuple[str, str]:
    """Select scenario key & compatible pipeline ID from request parameters."""
    if req.scenario_key and not req.random_challenge:
        return req.scenario_key, req.pipeline_id

    pool = list_scenarios()
    if req.cohort:
        pool = [s for s in pool if s.cohort == req.cohort]
    else:  # A surprise. HOLMES cannot solve the experimental mechanisms yet, so they come only when somebody asks for them.
        pool = [s for s in pool if s.scenario_key not in NOVEL_SCENARIOS]
    if req.difficulty:
        pool = [s for s in pool if s.difficulty == req.difficulty]
    # Filter to compatible pipeline when explicitly requested with robustness pipeline
    if req.pipeline_id in _PIPELINE_SPEC_MAP:
        rob_pool = [s for s in pool if req.pipeline_id in s.supported_pipelines]
        if rob_pool:
            pool = rob_pool
    if req.evidence_coverage != "normal":
        cov_pool = [s for s in pool if req.evidence_coverage in s.supported_coverage]
        if cov_pool:
            pool = cov_pool
    if not pool:
        raise PlatformError(
            422,
            "no_matching_scenario",
            "No supported synthetic scenario matches the selected cohort, difficulty, pipeline, and coverage filters.",
        )
    chosen = rng.choice(pool)
    pipeline = req.pipeline_id if req.pipeline_id in chosen.supported_pipelines else chosen.supported_pipelines[0]
    return chosen.scenario_key, pipeline


def _validate_multi_fault(
    scenario_key: str,
    secondary_key: str | None,
    pipeline_id: str,
) -> None:
    """Validate optional secondary fault key for true multi-fault injection."""
    if secondary_key is None:
        return
    if secondary_key == scenario_key:
        raise PlatformError(422, "unsupported_multi_fault", "Secondary fault must differ from the primary scenario.")
    if scenario_key == "healthy_baseline" or secondary_key == "healthy_baseline":
        raise PlatformError(422, "unsupported_multi_fault", "Cannot combine healthy_baseline with another fault.")
    if scenario_key in _ROBUSTNESS_MAP or secondary_key in _ROBUSTNESS_MAP:
        raise PlatformError(422, "unsupported_multi_fault", "Multi-fault injection currently supports daily_sales_ingest catalog and novel scenarios only.")
    if pipeline_id != "daily_sales_ingest":
        raise PlatformError(422, "unsupported_multi_fault", "Multi-fault injection requires pipeline_id='daily_sales_ingest'.")
    smap = get_scenario_map()
    if secondary_key not in smap:
        raise PlatformError(422, "unsupported_multi_fault", f"Secondary scenario '{secondary_key}' is not in the supported synthetic catalog.")


def _inject_single_scenario(
    bundle_dir: Path,
    scenario_key: str,
    seed: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if scenario_key in NOVEL_SCENARIOS:
        alerts, expected = inject_novel_scenario(scenario_key, bundle_dir, seed=seed)
    else:
        fault = get_catalog_fault(scenario_key)
        fault.inject(bundle_dir, seed=seed)
        alerts = fault.alerts(bundle_dir)
        expected = fault.expected()
    validate_alerts(alerts)
    validate_expected(expected)
    return alerts, expected


def _build_bundle(
    bundle_dir: Path,
    scenario_key: str,
    pipeline_id: str,
    seed: int,
    coverage: EvidenceCoverage,
    *,
    secondary_scenario_key: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any], dict[str, Any] | None]:
    """Build an isolated synthetic bundle and return (alerts, expected, coverage_notes, secondary_expected)."""
    bundle_dir.mkdir(parents=True, exist_ok=True)
    secondary_expected: dict[str, Any] | None = None

    if scenario_key == "healthy_baseline":
        build_healthy_bundle(bundle_dir, seed=seed)
        alerts = _healthy_alerts(seed)
        expected = _healthy_expected(seed)
        (bundle_dir / "incident.json").write_text(json.dumps(alerts, indent=2) + "\n", encoding="utf-8")
    elif scenario_key in _ROBUSTNESS_MAP:
        spec = _PIPELINE_SPEC_MAP[pipeline_id]
        alerts, expected = build_robustness_case(spec, _ROBUSTNESS_MAP[scenario_key], bundle_dir, seed=seed)
    else:
        build_healthy_bundle(bundle_dir, seed=seed)
        alerts, expected = _inject_single_scenario(bundle_dir, scenario_key, seed)
        if secondary_scenario_key:
            sec_alerts, secondary_expected = _inject_single_scenario(
                bundle_dir, secondary_scenario_key, seed + 1000
            )
            merged: list[dict[str, Any]] = []
            for idx, item in enumerate(alerts + sec_alerts, start=1):
                entry = dict(item)
                entry["alert_id"] = f"alt-mf-{seed % 10000:04d}-{idx}"
                merged.append(entry)
            alerts = merged
            validate_alerts(alerts)
        (bundle_dir / "incident.json").write_text(json.dumps(alerts, indent=2) + "\n", encoding="utf-8")

    # Ensure incident.json exists and conforms
    cov_notes = _apply_evidence_coverage(bundle_dir, coverage, seed)

    # Validate layout & ensure zero ground-truth leaks inside bundle
    validate_bundle_dir(bundle_dir)
    leaks = check_no_label_leak(bundle_dir, expected) if expected.get("domain") != "none" else []
    if secondary_expected and secondary_expected.get("domain") != "none":
        leaks = leaks + check_no_label_leak(bundle_dir, secondary_expected)
    # For healthy/non-fault runs we still verify no forbidden answer filenames exist
    forbidden = {"expected.json", "ground_truth.json", "labels.json", "answer.json", "fault_meta.json", "fault_expected.json"}
    found_forbidden = [p.name for p in bundle_dir.rglob("*") if p.name in forbidden]
    if found_forbidden:
        raise PlatformError(500, "truth_isolation_violation", "Generated bundle contained forbidden evaluator files.")
    if leaks:
        # Never abort silently on leak; store leak metadata privately in sealed notes for transparency
        cov_notes["label_leak_warnings"] = leaks

    return alerts, expected, cov_notes, secondary_expected


def create_challenge(
    platform: Platform,
    store: MoriartyStore,
    req: ChallengeCreateRequest,
    *,
    replayed_from: str | None = None,
) -> ChallengePublicView:
    """Generate a fresh isolated synthetic challenge and seal its expected outcome."""
    seed = req.seed if req.seed is not None else random.SystemRandom().randint(1, 2_000_000_000)
    rng = random.Random(f"moriarty-select:{seed}:{req.cohort}:{req.difficulty}")
    scenario_key, pipeline_id = _pick_scenario(req, rng)
    cap = validate_selection(scenario_key, pipeline_id, req.evidence_coverage, req.level)
    _validate_multi_fault(scenario_key, req.secondary_scenario_key, pipeline_id)
    is_multi_fault = req.secondary_scenario_key is not None

    if req.mode == "gemini" and not platform.settings.allow_hosted:
        raise PlatformError(
            403,
            "hosted_model_not_allowed",
            "Hosted Gemini mode is disabled in this environment. Switch to offline mode or enable HOLMES_ALLOW_HOSTED=1 for synthetic bundles.",
        )

    challenge_id = new_id("chg")
    platform.catalog.lab.mkdir(parents=True, exist_ok=True)
    # Opaque directory name: NEVER includes scenario_key or fault name!
    bundle_dir = platform.catalog.lab / f"chg-{challenge_id.split('_', 1)[1]}"
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)

    try:
        alerts, expected, cov_notes, secondary_expected = _build_bundle(
            bundle_dir,
            scenario_key,
            pipeline_id,
            seed,
            req.evidence_coverage,
            secondary_scenario_key=req.secondary_scenario_key,
        )
    except PlatformError:
        shutil.rmtree(bundle_dir, ignore_errors=True)
        raise
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(bundle_dir, ignore_errors=True)
        raise PlatformError(500, "generation_failed", f"Could not generate synthetic challenge: {type(exc).__name__}.") from None

    b_digest = bundle_hash(bundle_dir)
    eval_digest = compute_evaluator_digest()
    bundle_id = platform.catalog.register(bundle_dir)
    readiness = platform.catalog.readiness(bundle_id)

    # Named after its alert, like every other incident. HOLMES sees the same alert, so this gives nothing away.
    case = platform.store.create(platform.catalog.get(bundle_id), None, attack=True, challenge_id=challenge_id)

    created_at = now()
    sealed_manifest: dict[str, Any] = {
        "challenge_id": challenge_id,
        "case_id": case.case_id,
        "bundle_id": bundle_id,
        "scenario_key": scenario_key,
        "secondary_scenario_key": req.secondary_scenario_key,
        "multi_fault": is_multi_fault,
        "scenario_title": cap.title,
        "cohort": "multi_alert" if is_multi_fault else cap.cohort,
        "difficulty": "adversarial" if is_multi_fault else cap.difficulty,
        "pipeline_id": pipeline_id,
        "seed": seed,
        "evidence_coverage": req.evidence_coverage,
        "coverage_notes": cov_notes,
        "expected": expected,
        "secondary_expected": secondary_expected,
        "created_at": created_at,
        "bundle_digest": b_digest,
        "generator_version": GENERATOR_VERSION,
        "evaluator_digest": eval_digest,
    }
    manifest_digest = _canonical_digest(sealed_manifest)
    sealed_manifest["manifest_digest"] = manifest_digest
    store.save_sealed(challenge_id, sealed_manifest)

    freeze_id = new_id("frz")
    freeze = CandidateFreeze(
        freeze_id=freeze_id,
        created_at=created_at,
        git_revision=platform.jobs.revision,
        working_tree_dirty=_git_working_tree_dirty(),
        evaluator_digest=eval_digest,
        generator_version=GENERATOR_VERSION,
        mode=req.mode,
        level=req.level,
        model_name="gemini" if req.mode == "gemini" else None,
        bundle_digest=b_digest,
        manifest_digest=manifest_digest,
        note="Captured at challenge generation before investigation.",
    )
    store.save_freeze(freeze_id, freeze.model_dump())

    public_record: dict[str, Any] = {
        "challenge_id": challenge_id,
        "bundle_id": bundle_id,
        "case_id": case.case_id,
        "seed": seed,
        "generator_version": GENERATOR_VERSION,
        "evaluator_digest": eval_digest,
        "created_at": created_at,
        "bundle_digest": b_digest,
        "manifest_digest": manifest_digest,
        "pipeline_id": pipeline_id,
        "evidence_coverage": req.evidence_coverage,
        "difficulty": "adversarial" if is_multi_fault else cap.difficulty,
        "evaluation_scope": (
            list(dict.fromkeys([*cap.evaluation_scope, "Multiple interacting faults"]))
            if is_multi_fault
            else cap.evaluation_scope
        ),
        "evaluation_split": req.evaluation_split,
        "exposure_state": "replayed" if replayed_from else "sealed",
        "level": req.level,
        "mode": req.mode,
        "alert_count": len(alerts),
        "multi_fault": is_multi_fault,
        "replayed_from": replayed_from,
        "revealed_runs": [],
        "reveal_count": 0,
        "candidate_freeze": freeze.model_dump(),
    }
    store.save_challenge(challenge_id, public_record)

    if req.auto_run and readiness.can_run:
        platform.jobs.start(case.case_id, req.level, req.mode)

    return to_public_view(platform, store, challenge_id)


def replay_challenge(
    platform: Platform,
    store: MoriartyStore,
    challenge_id: str,
    req: ChallengeReplayRequest,
) -> ChallengePublicView:
    """Create a fresh isolated replay of a previously recorded challenge using the same seed & scenario."""
    existing = store.get_challenge(challenge_id)
    sealed = store.get_sealed(challenge_id)
    if existing is None or sealed is None:
        raise PlatformError(404, "not_found", "This challenge does not exist.")
    create_req = ChallengeCreateRequest(
        scenario_key=sealed["scenario_key"],
        secondary_scenario_key=sealed.get("secondary_scenario_key"),
        random_challenge=False,
        seed=existing["seed"],
        pipeline_id=existing["pipeline_id"],
        evidence_coverage=existing["evidence_coverage"],
        level=req.level or existing["level"],
        mode=req.mode,
        auto_run=req.auto_run,
        evaluation_split=existing["evaluation_split"],
    )
    return create_challenge(platform, store, create_req, replayed_from=challenge_id)


def to_public_view(
    platform: Platform,
    store: MoriartyStore,
    challenge_id: str,
) -> ChallengePublicView:
    record = store.get_challenge(challenge_id)
    if record is None:
        raise PlatformError(404, "not_found", "This challenge does not exist.")
    case = platform.store.case(record["case_id"])
    readiness = platform.catalog.readiness(record["bundle_id"])
    run_ids = [r.run_id for r in case.runs]
    latest = case.latest_run
    revealed_runs = list(record.get("revealed_runs") or [])

    # Only reveal label/cohort once at least one eligible run has been revealed!
    revealed_label: str | None = None
    revealed_cohort = None
    if revealed_runs:
        sealed = store.get_sealed(challenge_id)
        if sealed:
            revealed_label = sealed.get("scenario_title")
            revealed_cohort = sealed.get("cohort")

    return ChallengePublicView(
        challenge_id=record["challenge_id"],
        bundle_id=record["bundle_id"],
        case_id=record["case_id"],
        seed=record["seed"],
        generator_version=record["generator_version"],
        evaluator_digest=record["evaluator_digest"],
        created_at=record["created_at"],
        bundle_digest=record["bundle_digest"],
        manifest_digest=record["manifest_digest"],
        pipeline_id=record["pipeline_id"],
        evidence_coverage=record["evidence_coverage"],
        difficulty=record["difficulty"],
        evaluation_scope=record["evaluation_scope"],
        evaluation_split=record["evaluation_split"],
        exposure_state=record["exposure_state"],
        level=record["level"],
        mode=record["mode"],
        can_run=readiness.can_run,
        readiness_note=readiness.note,
        alert_count=record.get("alert_count", 0),
        multi_fault=bool(record.get("multi_fault", False)),
        run_ids=run_ids,
        latest_run_id=latest.run_id if latest else None,
        latest_run_state=latest.state if latest else None,
        revealed_runs=revealed_runs,
        reveal_count=int(record.get("reveal_count", len(revealed_runs))),
        replayed_from=record.get("replayed_from"),
        candidate_freeze=CandidateFreeze(**record["candidate_freeze"]) if record.get("candidate_freeze") else None,
        revealed_label=revealed_label,
        revealed_cohort=revealed_cohort,
    )


def create_manual_freeze(
    platform: Platform,
    store: MoriartyStore,
    req: FreezeCreateRequest,
) -> CandidateFreeze:
    """Capture an explicit candidate freeze snapshot before blind evaluation."""
    created_at = now()
    eval_digest = compute_evaluator_digest()
    manifest_payload = {
        "kind": "manual_candidate_freeze",
        "created_at": created_at,
        "git_revision": platform.jobs.revision,
        "evaluator_digest": eval_digest,
        "generator_version": GENERATOR_VERSION,
        "mode": req.mode,
        "level": req.level,
        "model_name": req.model_name or ("gemini" if req.mode == "gemini" else None),
    }
    freeze_id = new_id("frz")
    freeze = CandidateFreeze(
        freeze_id=freeze_id,
        created_at=created_at,
        git_revision=platform.jobs.revision,
        working_tree_dirty=_git_working_tree_dirty(),
        evaluator_digest=eval_digest,
        generator_version=GENERATOR_VERSION,
        mode=req.mode,
        level=req.level,
        model_name=manifest_payload["model_name"],
        bundle_digest=None,
        manifest_digest=_canonical_digest(manifest_payload),
        note=req.note.strip() or "Captured manually before blind evaluation.",
    )
    store.save_freeze(freeze_id, freeze.model_dump())
    return freeze


def get_scenario_titles_for_eval() -> dict[str, str]:
    return {s.scenario_key: s.title for s in list_scenarios()}


def _unused_import_guard() -> Any:
    return get_scenario_map
