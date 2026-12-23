"""Read-only integrity helpers; tests use only disposable directories."""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path


def bundle_hash(bundle: str | Path) -> str:
    """Hash relative paths and contents deterministically without following links."""
    root = Path(bundle).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("bundle must be a directory")
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix()):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(8, "big")); digest.update(relative)
        content = path.read_bytes()
        digest.update(len(content).to_bytes(8, "big")); digest.update(content)
    return digest.hexdigest()


def integrity_result(bundle: str | Path, before: str) -> dict[str, object]:
    after = bundle_hash(bundle)
    return {"before": before, "after": after, "unchanged": before == after}


def sandbox_write_denial_selftest() -> dict[str, object]:
    """Demonstrate that a read-only path has no writer, using a temporary sandbox."""
    from agent.tools.bundle import BundleAdapter
    with tempfile.TemporaryDirectory(prefix="holmes-readonly-") as temporary:
        root = Path(temporary); (root / "logs").mkdir(); (root / "logs" / "a.log").write_text("ok\n")
        adapter = BundleAdapter(root)
        before = bundle_hash(root)
        write_capability = callable(getattr(adapter, "write_file", None))
        after = bundle_hash(root)
        return {"sandbox_only": True, "write_capability": write_capability,
                "unchanged": before == after, "passed": not write_capability and before == after}
