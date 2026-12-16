"""Deterministic checks for generated build manifests.

These run before a preview is stored and again before files are written.
They are intentionally cheap and mechanical: a local model cannot talk its
way past a line cap or a placeholder stub.
"""

import re

MAX_LINES = 300
# Data/config files can legitimately be long; source files cannot.
LONG_FILE_EXTENSIONS = {
    ".json",
    ".lock",
    ".txt",
    ".md",
    ".yml",
    ".yaml",
    ".csv",
    ".svg",
}
PLACEHOLDER_RE = re.compile(
    r"\b(TODO|FIXME|PLACEHOLDER|STUB|XXX)\b|NotImplementedError|" r"#\s*\.\.\.\s*$",
    re.IGNORECASE | re.MULTILINE,
)


class BuildManifestError(ValueError):
    """Raised when a manifest fails a deterministic check."""


def check_manifest_files(
    files: list[dict],
    require_agents_md: bool = False,
    existing_modules: set[str] | None = None,
) -> list[str]:
    """Return human-readable problems; empty list means the manifest is OK."""
    problems: list[str] = []
    paths: list[str] = []

    for entry in files or []:
        if not isinstance(entry, dict):
            problems.append("manifest contains a non-object file entry")
            continue
        path = str(entry.get("path") or "").strip()
        content = entry.get("content")
        if not path:
            problems.append("manifest contains a file with no path")
            continue
        paths.append(path)
        if path.startswith("/") or path.startswith("~") or ".." in path.split("/"):
            problems.append(f"unsafe file path: {path}")
            continue
        if not isinstance(content, str) or not content:
            problems.append(f"empty content: {path}")
            continue
        lines = content.splitlines()
        suffix = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
        if suffix not in LONG_FILE_EXTENSIONS and len(lines) > MAX_LINES:
            problems.append(f"{path} has {len(lines)} lines (max {MAX_LINES})")
        if PLACEHOLDER_RE.search(content):
            problems.append(f"{path} contains a TODO/FIXME/placeholder marker")
        # BUG.120: syntax errors are deterministic — catch at preview and
        # feed the lint-retry loop instead of failing only at boot.
        if suffix == ".py":
            try:
                compile(content, path, "exec")
            except SyntaxError as exc:
                problems.append(
                    f"{path} has a syntax error: {exc.msg} (line {exc.lineno})"
                )

    if require_agents_md and "AGENTS.md" not in paths:
        problems.append("AGENTS.md is missing from the build manifest")

    # BUG.128: a manifest with no runnable entry point can never boot.
    # Confirm-write supplies existing repo paths (files not restated in
    # an incremental preview) via `existing_modules`, which exempts
    # valid incremental builds.
    runnable = any(
        (
            path.endswith(("app.py", "main.py", "server.py", "run.py"))
            or path.endswith("package.json")
            or path.rsplit("/", 1)[-1] in ("Dockerfile", "docker-compose.yml")
        )
        for path in paths
    )
    if len(paths) > 1 and not runnable and not existing_modules:
        problems.append(
            "no runnable entry point — include app.py/main.py/server.py, "
            "a package.json start script, or a Dockerfile CMD"
        )

    # BUG.115 slice 1: every third-party import must be provided by a
    # requirements file (auto-added known packages pass; unmapped
    # imports regenerate with feedback via the lint-retry loop).
    from app.services.build_dependencies import import_problems

    problems.extend(import_problems(files or []))
    # BUG.127: on confirm-write, files already in the repo aren't
    # restated in the manifest — an import of `app` where src/app.py
    # exists on disk is local, not a missing package. Preview lint
    # has no repo context and is unchanged.
    if existing_modules:
        problems = [
            p
            for p in problems
            if not any(f"imports {module} " in p for module in existing_modules)
        ]
    return problems


def ensure_manifest_files(
    files: list[dict],
    require_agents_md: bool = False,
    existing_modules: set[str] | None = None,
) -> None:
    """Raise BuildManifestError with all problems joined into one message."""
    problems = check_manifest_files(
        files, require_agents_md=require_agents_md, existing_modules=existing_modules
    )
    if problems:
        raise BuildManifestError("; ".join(problems))
