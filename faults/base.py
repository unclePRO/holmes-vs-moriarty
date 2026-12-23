"""Fault interface, validation helpers, and fault registry (Role B).

Implements the shared contract defined in ``contracts/fault_interface.md`` and
``FINAL_PLAN.md`` section 5.7:

    class Fault:
        NAME: str
        DOMAIN: str

        def inject(self, bundle_dir, seed): ...
        def alerts(self, bundle_dir) -> list: ...
        def expected(self) -> dict: ...

Ground-truth labels returned by ``expected()`` MUST NEVER be written into an
agent-visible bundle.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import pkgutil
import re
import shutil
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Type

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRACTS_DIR = REPO_ROOT / "contracts"
DIAGNOSIS_SCHEMA_PATH = CONTRACTS_DIR / "diagnosis.schema.json"
ALERT_SCHEMA_PATH = CONTRACTS_DIR / "alert.schema.json"

REQUIRED_BUNDLE_FILES: tuple[str, ...] = (
    "incident.json",
    "lineage.json",
)
REQUIRED_BUNDLE_DIRS: tuple[str, ...] = (
    "logs",
    "config",
    "tables",
    "data/incoming",
)
FORBIDDEN_BUNDLE_FILENAMES: frozenset[str] = frozenset(
    {
        "expected.json",
        "ground_truth.json",
        "labels.json",
        "answer.json",
        "fault_meta.json",
        "fault_expected.json",
    }
)
REQUIRED_EXPECTED_KEYS: tuple[str, ...] = (
    "domain",
    "component",
    "cause_keywords",
    "is_real",
)


def _load_schema_enum(field_name: str) -> frozenset[str]:
    """Load a frozen enum directly from ``contracts/diagnosis.schema.json``."""
    if DIAGNOSIS_SCHEMA_PATH.is_file():
        data = json.loads(DIAGNOSIS_SCHEMA_PATH.read_text(encoding="utf-8"))
        enum_vals = data.get("properties", {}).get(field_name, {}).get("enum", [])
        if enum_vals:
            return frozenset(enum_vals)
    raise RuntimeError(
        f"Could not load {field_name} enum from {DIAGNOSIS_SCHEMA_PATH}"
    )


FAILURE_DOMAINS: frozenset[str] = _load_schema_enum("failure_domain")
SEVERITIES: frozenset[str] = _load_schema_enum("severity")
DIAGNOSIS_STATUSES: frozenset[str] = _load_schema_enum("status")


class BundleValidationError(ValueError):
    """Raised when a bundle directory does not satisfy the expected layout."""


class FaultInjectionError(RuntimeError):
    """Raised when applying a fault to a copied bundle fails."""


class FaultContractError(ValueError):
    """Raised when a Fault implementation violates the shared fault contract."""


def validate_bundle_dir(bundle_dir: str | Path) -> Path:
    """Validate that ``bundle_dir`` exists and has the required layout.

    Returns the resolved ``Path``. Raises ``BundleValidationError`` with
    specific details when required files or directories are missing.
    """
    path = Path(bundle_dir)
    if not path.exists():
        raise BundleValidationError(f"Bundle directory does not exist: {path}")
    if not path.is_dir():
        raise BundleValidationError(f"Bundle path is not a directory: {path}")

    missing: list[str] = []
    for rel in REQUIRED_BUNDLE_FILES:
        if not (path / rel).is_file():
            missing.append(f"file:{rel}")
    for rel in REQUIRED_BUNDLE_DIRS:
        if not (path / rel).is_dir():
            missing.append(f"dir:{rel}")

    if missing:
        raise BundleValidationError(
            f"Invalid bundle at {path}; missing required entries: {', '.join(missing)}"
        )
    return path.resolve()


def _rmtree_force(target: Path) -> None:
    """Remove a directory tree reliably on Windows/OneDrive (handles read-only files)."""
    import os
    import stat
    import time

    def _on_exc(func: Any, path_str: str, exc: BaseException) -> None:
        del exc
        try:
            os.chmod(path_str, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        func(path_str)

    for attempt in range(3):
        try:
            shutil.rmtree(target, onexc=_on_exc)
            return
        except PermissionError:
            if attempt == 2:
                raise
            time.sleep(0.25)


def copy_healthy_bundle(src_dir: str | Path, dest_dir: str | Path) -> Path:
    """Copy a healthy bundle to ``dest_dir`` without mutating ``src_dir``.

    Preserves file modification times (``shutil.copytree`` default) and
    refuses to copy into ``src_dir`` itself or any descendant path.
    """
    src = validate_bundle_dir(src_dir)
    dest = Path(dest_dir).resolve()

    if dest == src or src in dest.parents:
        raise BundleValidationError(
            f"Destination {dest} cannot be inside source healthy bundle {src}"
        )
    if dest.exists():
        _rmtree_force(dest)

    shutil.copytree(src, dest, symlinks=True)
    return dest


def validate_iso_timestamp(value: str, context: str = "timestamp") -> None:
    """Validate that a string parses as an ISO-8601 timestamp."""
    if not isinstance(value, str) or not value.strip():
        raise FaultContractError(f"{context} must be a non-empty ISO-8601 string")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FaultContractError(f"Invalid ISO-8601 {context}: {value!r}") from exc


def validate_alert(alert: dict[str, Any]) -> None:
    """Validate a single alert dictionary against ``contracts/alert.schema.json``."""
    if not isinstance(alert, dict):
        raise FaultContractError(f"Alert must be a dict, got {type(alert).__name__}")
    for key in ("alert_id", "time", "signal"):
        if key not in alert or not isinstance(alert[key], str) or not alert[key].strip():
            raise FaultContractError(
                f"Alert missing or invalid required string field {key!r}: {alert!r}"
            )
    validate_iso_timestamp(alert["time"], context=f"alert[{alert['alert_id']}].time")
    if "source" in alert and (not isinstance(alert["source"], str) or not alert["source"].strip()):
        raise FaultContractError(
            f"Alert 'source' must be a non-empty string if provided: {alert!r}"
        )


def validate_alerts(alerts: list[dict[str, Any]]) -> None:
    """Validate a list of alert objects and ensure unique alert IDs."""
    if not isinstance(alerts, list) or not alerts:
        raise FaultContractError("alerts() must return a non-empty list of alerts")
    seen_ids: set[str] = set()
    for alert in alerts:
        validate_alert(alert)
        aid = alert["alert_id"]
        if aid in seen_ids:
            raise FaultContractError(f"Duplicate alert_id generated: {aid!r}")
        seen_ids.add(aid)


def validate_expected(expected: dict[str, Any]) -> None:
    """Validate the private ground-truth dictionary returned by ``expected()``."""
    if not isinstance(expected, dict):
        raise FaultContractError(
            f"expected() must return a dict, got {type(expected).__name__}"
        )
    missing = [k for k in REQUIRED_EXPECTED_KEYS if k not in expected]
    if missing:
        raise FaultContractError(
            f"expected() missing required keys: {', '.join(missing)}"
        )

    domain = expected["domain"]
    if domain not in FAILURE_DOMAINS:
        raise FaultContractError(
            f"expected()['domain']={domain!r} is not in contracts failure_domain enum: "
            f"{sorted(FAILURE_DOMAINS)}"
        )

    component = expected["component"]
    if not isinstance(component, str) or not component.strip():
        raise FaultContractError(
            f"expected()['component'] must be a non-empty string, got {component!r}"
        )

    keywords = expected["cause_keywords"]
    if (
        not isinstance(keywords, list)
        or not keywords
        or not all(isinstance(k, str) and k.strip() for k in keywords)
    ):
        raise FaultContractError(
            "expected()['cause_keywords'] must be a non-empty list of non-empty strings"
        )

    is_real = expected["is_real"]
    if not isinstance(is_real, bool):
        raise FaultContractError(
            f"expected()['is_real'] must be a bool, got {type(is_real).__name__}"
        )
    if not is_real and domain != "none":
        raise FaultContractError(
            f"False alarm (is_real=False) must have domain='none', got {domain!r}"
        )
    if is_real and domain == "none":
        raise FaultContractError(
            "Real incident (is_real=True) cannot have domain='none'"
        )

    # Validate optional enriched ground-truth fields (backward-compatible).
    if "severity" in expected and expected["severity"] not in SEVERITIES:
        raise FaultContractError(
            f"expected()['severity']={expected['severity']!r} not in {sorted(SEVERITIES)}"
        )
    if not is_real and "severity" in expected and expected["severity"] != "none":
        raise FaultContractError(
            f"False alarm must have severity='none', got {expected['severity']!r}"
        )

    if "expected_status" in expected and expected["expected_status"] not in DIAGNOSIS_STATUSES:
        raise FaultContractError(
            f"expected()['expected_status']={expected['expected_status']!r} not in {sorted(DIAGNOSIS_STATUSES)}"
        )

    if "affected_components" in expected:
        aff = expected["affected_components"]
        if not isinstance(aff, list) or not all(isinstance(c, str) and c.strip() for c in aff):
            raise FaultContractError(
                "expected()['affected_components'] must be a list of non-empty strings"
            )

    if "first_affected_component" in expected:
        fac = expected["first_affected_component"]
        if not isinstance(fac, str) or not fac.strip():
            raise FaultContractError(
                "expected()['first_affected_component'] must be a non-empty string"
            )

    if "root_cause_location" in expected:
        loc = expected["root_cause_location"]
        if not isinstance(loc, str) or not loc.strip():
            raise FaultContractError(
                "expected()['root_cause_location'] must be a non-empty relative path string"
            )


def check_no_label_leak(
    bundle_dir: str | Path, expected: dict[str, Any]
) -> list[str]:
    """Return a list of potential ground-truth leakage findings inside ``bundle_dir``.

    Checks for forbidden ground-truth filenames and explicit label markers.
    Does not inspect ``.git`` object internals.
    """
    bundle = Path(bundle_dir)
    findings: list[str] = []
    if not bundle.exists():
        return findings

    marker_re = re.compile(
        r'("cause_keywords"\s*:|"is_real"\s*:|"expected_domain"\s*:|"ground_truth"\s*:)',
        re.IGNORECASE,
    )
    for path in bundle.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(bundle)
        if ".git" in rel.parts:
            continue
        if path.name.lower() in FORBIDDEN_BUNDLE_FILENAMES:
            findings.append(f"Forbidden label file present: {rel.as_posix()}")
            continue
        if path.suffix.lower() in {".json", ".yaml", ".yml", ".log", ".txt", ".csv", ".env"}:
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if marker_re.search(text):
                findings.append(f"Explicit label marker found in {rel.as_posix()}")
            fault_name = expected.get("fault_name")
            if isinstance(fault_name, str) and len(fault_name) >= 8:
                if f"fault_name={fault_name}" in text or f'"fault_name": "{fault_name}"' in text:
                    findings.append(f"Fault name leaked in {rel.as_posix()}")
    return findings


def validate_seed(seed: int) -> int:
    """Validate that ``seed`` is an integer (not a bool)."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an int, got {type(seed).__name__}: {seed!r}")
    return seed


class Fault(ABC):
    """Abstract base class for all HOLMES/MORIARTY fault injectors.

    Subclasses must define ``NAME`` (unique snake_case identifier) and
    ``DOMAIN`` (exact enum value from ``contracts/diagnosis.schema.json``),
    and implement ``inject``, ``alerts``, and ``expected``.
    """

    NAME: str = ""
    DOMAIN: str = ""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # Skip intermediate abstract base classes.
        if getattr(cls, "__abstractmethods__", None):
            return
        if not getattr(cls, "NAME", None) or not isinstance(cls.NAME, str):
            raise FaultContractError(f"{cls.__name__} must define non-empty string NAME")
        if not getattr(cls, "DOMAIN", None) or cls.DOMAIN not in FAILURE_DOMAINS:
            raise FaultContractError(
                f"{cls.__name__} must define DOMAIN in {sorted(FAILURE_DOMAINS)}, "
                f"got {getattr(cls, 'DOMAIN', None)!r}"
            )

    @abstractmethod
    def inject(self, bundle_dir: str | Path, seed: int) -> None:
        """Mutate a COPY of a healthy bundle deterministically for ``seed``."""

    @abstractmethod
    def alerts(self, bundle_dir: str | Path) -> list[dict[str, Any]]:
        """Return alert dicts generated by this fault (matching alert.schema.json)."""

    @abstractmethod
    def expected(self) -> dict[str, Any]:
        """Return private ground-truth evaluation labels (never placed in bundle)."""

    def _require_injected(self) -> None:
        if not getattr(self, "_injected", False):
            raise FaultInjectionError(
                f"Fault {self.NAME!r} has not been injected yet; call inject(bundle_dir, seed) first."
            )

    def __repr__(self) -> str:
        return f"<{type(self).__name__} NAME={self.NAME!r} DOMAIN={self.DOMAIN!r}>"


# ---------------------------------------------------------------- Registry

CATALOG_REGISTRY: dict[str, Type[Fault]] = {}


def register_fault(cls: Type[Fault]) -> Type[Fault]:
    """Class decorator to register a public catalog fault."""
    if not issubclass(cls, Fault):
        raise TypeError(f"register_fault requires a Fault subclass, got {cls!r}")
    existing = CATALOG_REGISTRY.get(cls.NAME)
    if existing is not None and existing is not cls:
        raise ValueError(
            f"Duplicate fault NAME {cls.NAME!r}: {existing.__name__} vs {cls.__name__}"
        )
    CATALOG_REGISTRY[cls.NAME] = cls
    return cls


def discover_catalog_faults() -> dict[str, Type[Fault]]:
    """Import all modules under ``faults.catalog`` and return the catalog registry.

    Private folders (``hidden_dev/`` and ``final_holdout/``) are intentionally
    NOT loaded here to protect holdout isolation.
    """
    pkg = importlib.import_module("faults.catalog")
    pkg_paths = getattr(pkg, "__path__", [])
    for module_info in pkgutil.iter_modules(pkg_paths):
        if module_info.name.startswith("_"):
            continue
        importlib.import_module(f"faults.catalog.{module_info.name}")
    return dict(CATALOG_REGISTRY)


def get_catalog_fault(name: str) -> Fault:
    """Instantiate a registered public catalog fault by name."""
    registry = discover_catalog_faults()
    if name not in registry:
        available = ", ".join(sorted(registry)) or "(none)"
        raise KeyError(f"Unknown catalog fault {name!r}. Available: {available}")
    return registry[name]()


def list_catalog_faults() -> list[str]:
    """Return sorted names of all registered public catalog faults."""
    return sorted(discover_catalog_faults())


def _load_fault_classes_from_dir(directory: Path, namespace_prefix: str) -> dict[str, Type[Fault]]:
    """Dynamically load ``Fault`` subclasses from Python files in a private directory."""
    loaded: dict[str, Type[Fault]] = {}
    if not directory.is_dir():
        return loaded

    for py_file in sorted(directory.glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        mod_name = f"{namespace_prefix}.{py_file.stem}"
        spec = importlib.util.spec_from_file_location(mod_name, py_file)
        if spec is None or spec.loader is None:
            raise FaultInjectionError(f"Unable to load fault module from {py_file}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for attr_name in dir(module):
            obj = getattr(module, attr_name)
            if (
                isinstance(obj, type)
                and issubclass(obj, Fault)
                and obj is not Fault
                and not getattr(obj, "__abstractmethods__", None)
                and obj.__module__ == module.__name__
            ):
                if obj.NAME in loaded:
                    raise ValueError(
                        f"Duplicate private fault NAME {obj.NAME!r} in {directory}"
                    )
                loaded[obj.NAME] = obj
    return loaded


def discover_private_faults(split: str) -> dict[str, Type[Fault]]:
    """Load private faults from ``hidden_dev`` or ``final_holdout``.

    Caller MUST enforce holdout safeguards before invoking with ``'final_holdout'``.
    """
    if split not in {"hidden_dev", "final_holdout"}:
        raise ValueError(f"Invalid private split {split!r}; expected 'hidden_dev' or 'final_holdout'")
    target_dir = Path(__file__).resolve().parent / split
    return _load_fault_classes_from_dir(target_dir, f"faults._{split}")


FaultFactory = Callable[[], Fault]
