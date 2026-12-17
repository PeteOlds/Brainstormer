"""Apply known deterministic repairs to a written build on disk.

BUG.126: verification failures on already-written builds could not be
fixed because the sanitizer only ran at preview/write generation. The
Re-verify path now patches the written repo in place — requirements
pins, Flask config keys, known-bad packages — no model call, no user
edits. Returns warnings for the Build card.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

from app.services.build_dependencies import (
    ensure_sqlalchemy_compat,
    repair_requirements,
    repair_sqlalchemy_config,
    sanitize_known_bad_packages,
)


def repair_written_build(build_root: str) -> Tuple[List[str], List[str]]:
    """Return (warnings, paths written). Only known files are touched.

    Reads requirements*.txt and *.py files at the repository root and
    one level down (src/, backend/); applies exactly the same
    deterministic repairs used on generated manifests.
    """
    root = Path(build_root)
    if not root.is_dir():
        return [], []
    candidates = sorted(
        {
            path
            for path in list(root.glob("*.py"))
            + list(root.glob("*.txt"))
            + list(root.glob("src/*.py"))
            + list(root.glob("src/*.txt"))
            + list(root.glob("backend/*.py"))
            + list(root.glob("backend/*.txt"))
            + list(root.glob("backend/src/*.py"))
            + list(root.glob("backend/src/*.txt"))
            if path.is_file()
        }
    )
    warnings: List[str] = []
    written: List[str] = []
    for path in candidates:
        original = path.read_text(encoding="utf-8", errors="replace")
        content = original
        if path.name.lower().startswith("requirements") and path.suffix == ".txt":
            content, pin_warnings = repair_requirements(content)
            entry = {"path": str(path.relative_to(root)), "content": content}
            pkg_warnings = sanitize_known_bad_packages([entry])
            content = entry["content"]
            warnings.extend(pin_warnings)
            warnings.extend(pkg_warnings)
            warnings.extend(ensure_sqlalchemy_compat([entry]))
            content = entry["content"]
        if path.suffix == ".py":
            entry = {"path": str(path.relative_to(root)), "content": content}
            config_warnings = repair_sqlalchemy_config([entry])
            content = entry["content"]
            warnings.extend(config_warnings)
        if content != original:
            path.write_text(content, encoding="utf-8")
            written.append(str(path.relative_to(root)))
    return warnings, written
