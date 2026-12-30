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
    add_missing_import_packages,
    ensure_sqlalchemy_compat,
    missing_imports,
    repair_create_all,
    repair_create_engine_calls,
    repair_duplicate_app_assignments,
    repair_init_db_call,
    repair_missing_os_import,
    repair_model_to_dict,
    repair_requirements,
    repair_sqlalchemy_config,
    repair_sqlite_column_types,
    repair_sqlite_row_usage,
    sanitize_known_bad_packages,
)
from app.services.build_file_helpers import repair_late_routes, repair_upload_route


def repair_written_build(build_root: str) -> Tuple[List[str], List[str]]:
    """Return (warnings, paths written). Only known files are touched.

    Reads requirements*.txt and *.py files at the repository root and
    one level down (src/, backend/); applies exactly the same
    deterministic repairs used on generated manifests. BUG.137: also
    adds known packages for imports the model used but forgot to list
    (IDEA-4794's ``flask_cors``), creating requirements.txt when absent.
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
    entries = [
        {
            "path": str(path.relative_to(root)),
            "content": path.read_text(encoding="utf-8", errors="replace"),
        }
        for path in candidates
    ]
    before = {entry["path"]: entry["content"] for entry in entries}

    warnings: List[str] = []
    written: List[str] = []

    # BUG.137: scope dependency fixes to the folder the app actually runs
    # from. Many builds keep the app in backend/ while the repo root also
    # holds a stale requirements file — adding there leaves the real
    # setup step (run from backend/) without the package (IDEA-4794).
    app_prefix = (
        "backend"
        if any(p.startswith("backend/") and p.endswith(".py") for p in before)
        else ""
    )
    scoped = [
        entry
        for entry in entries
        if not app_prefix or entry["path"].startswith(app_prefix + "/")
    ]
    known_missing = [m for m in missing_imports(scoped) if m[1]]
    if known_missing and not any(
        entry["path"].lower().endswith("requirements.txt") for entry in scoped
    ):
        rel = f"{app_prefix}/requirements.txt" if app_prefix else "requirements.txt"
        synthetic = {"path": rel, "content": ""}
        scoped.insert(0, synthetic)
        entries.append(synthetic)
    added = add_missing_import_packages(scoped)
    if added:
        for entry in entries:
            if entry["path"].lower().endswith("requirements.txt") and entry[
                "content"
            ] != before.get(entry["path"]):
                warnings.append(
                    f"{entry['path']}: added {', '.join(added)} "
                    "for imports used by the app."
                )
                break

    for entry in entries:
        path = root / entry["path"]
        content = entry["content"]
        if entry["path"].lower().endswith("requirements.txt"):
            content, pin_warnings = repair_requirements(content)
            entry["content"] = content
            warnings.extend(pin_warnings)
            sanitize_known_bad_packages([entry])
            content = entry["content"]
            warnings.extend(ensure_sqlalchemy_compat([entry]))
            content = entry["content"]
        if entry["path"].endswith(".py"):
            config_warnings = repair_sqlalchemy_config([entry])
            content = entry["content"]
            warnings.extend(config_warnings)
            warnings.extend(repair_create_engine_calls([entry]))
            warnings.extend(repair_duplicate_app_assignments([entry]))
            warnings.extend(repair_create_all([entry]))
            warnings.extend(repair_model_to_dict([entry]))
            warnings.extend(repair_missing_os_import([entry]))
            warnings.extend(repair_init_db_call([entry]))
            warnings.extend(repair_sqlite_row_usage([entry]))
            warnings.extend(repair_sqlite_column_types([entry]))
            warnings.extend(repair_late_routes([entry]))
            # BUG.140: an injected home page posts to /upload; older
            # written apps got the form without the handler.
            content, upload_warning = repair_upload_route(entry["content"])
            if upload_warning:
                entry["content"] = content
                warnings.append(f"{entry['path']}: {upload_warning}")
            content = entry["content"]
        if content != before.get(entry["path"]):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            written.append(entry["path"])

    # BUG.171: repairs can inject new imports (the upload handler uses
    # werkzeug's secure_filename), so cover them in the same pass —
    # otherwise a second repair call would still rewrite requirements.
    added_late = add_missing_import_packages(scoped)
    if added_late:
        for entry in scoped:
            if not entry["path"].lower().endswith("requirements.txt"):
                continue
            content, pin_warnings = repair_requirements(entry["content"])
            entry["content"] = content
            warnings.extend(pin_warnings)
            warnings.append(
                f"{entry['path']}: added {', '.join(added_late)} "
                "for imports used by the app."
            )
            if content != before.get(entry["path"]):
                path = root / entry["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
                if entry["path"] not in written:
                    written.append(entry["path"])

    # REQ.149: older written apps gain the OpenCode guardrail scaffold on
    # Re-verify. Only missing files are added; user edits are never replaced.
    from app.services.build_agents import render_agents_md
    from app.services.build_opencode_config import (
        add_missing_scaffold,
        scaffold_paths_on_disk,
    )

    if not (root / "AGENTS.md").is_file():
        (root / "AGENTS.md").write_text(
            render_agents_md(entries, root.name), encoding="utf-8"
        )
        written.append("AGENTS.md")
    scaffold: list[dict] = []
    add_missing_scaffold(scaffold, scaffold_paths_on_disk(str(root)))
    for entry in scaffold:
        dest = root / entry["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(entry["content"], encoding="utf-8")
        written.append(entry["path"])
    return warnings, written
