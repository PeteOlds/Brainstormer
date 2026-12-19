"""Deterministic checks for generated build manifests.

These run before a preview is stored and again before files are written.
They are intentionally cheap and mechanical: a local model cannot talk its
way past a line cap or a placeholder stub.
"""

import re
from typing import Any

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
# BUG.172: only real stubs count — comments carrying a marker, a line
# that *is* a marker, `NotImplementedError`, or a `# ...` body. HTML
# `placeholder=` attributes and prose mentioning a placeholder are not
# stubs and must not reject an otherwise complete manifest.
PLACEHOLDER_RE = re.compile(
    r"^[ \t]*(?:TODO|FIXME|PLACEHOLDER|STUB|XXX)\b(?![ \t]*=)"
    r"|(?:#|//|/\*|<!--)[^\n]*\b(?:TODO|FIXME|PLACEHOLDER|STUB|XXX)\b"
    r"|NotImplementedError"
    r"|#\s*\.\.\.\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def placeholder_offending_lines(files: list, limit: int = 20) -> list[str]:
    """Shared stub report for lint messages, retry prompts and retry logs.

    Accepts file dicts or BuildFile-like objects. Returns
    ``path:line: text`` entries, capped at ``limit``.
    """
    lines: list[str] = []
    for entry in files or []:
        if isinstance(entry, dict):
            path = str(entry.get("path") or "")
            content = str(entry.get("content") or "")
        else:
            path = str(getattr(entry, "path", "") or "")
            content = str(getattr(entry, "content", "") or "")
        for number, text in enumerate(content.splitlines(), 1):
            if PLACEHOLDER_RE.search(text):
                lines.append(f"{path}:{number}: {text.strip()[:160]}")
                if len(lines) >= limit:
                    return lines
    return lines


class BuildManifestError(ValueError):
    """Raised when a manifest fails a deterministic check."""


# REQ.144: UI output for designs that describe screens.
UI_EXTENSIONS = {
    ".html",
    ".htm",
    ".jinja",
    ".jinja2",
    ".jsx",
    ".tsx",
    ".vue",
    ".svelte",
}
UI_DIRS = {"templates", "static", "frontend"}
# Explicit opt-outs: an API-only design must not demand UI files.
_API_ONLY_PHRASES = (
    "api only",
    "api-only",
    "no ui",
    "no screens",
    "backend-only",
    "backend only",
    "headless",
)


def _entry_field(entry: Any, key: str) -> str:
    if isinstance(entry, dict):
        return str(entry.get(key) or "")
    return str(getattr(entry, key, "") or "")


def manifest_has_ui(files: list) -> bool:
    """True when any file is UI output (page, component, template, asset)."""
    for entry in files or []:
        path = _entry_field(entry, "path").replace("\\", "/").lower()
        if not path:
            continue
        parts = path.split("/")
        name = parts[-1]
        suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ""
        if suffix in UI_EXTENSIONS:
            return True
        if any(part in UI_DIRS for part in parts[:-1]):
            return True
    return False


def design_requires_ui(design: dict | None) -> bool:
    """True when the current Design asks for screens without opting out.

    Typed ``screen_specs`` always count. Legacy ``screens`` prose counts
    unless it explicitly says the product is API-only/headless, or the
    design carries ``api_only=True`` / ``ui=False``.
    """
    if not isinstance(design, dict):
        return False
    if design.get("api_only") is True or design.get("ui") is False:
        return False
    specs = design.get("screen_specs")
    if isinstance(specs, list) and any(
        isinstance(s, dict) and str(s.get("name") or "").strip() for s in specs
    ):
        return True
    screens = str(design.get("screens") or "").strip().lower()
    if not screens:
        return False
    return not any(phrase in screens for phrase in _API_ONLY_PHRASES)


def undefined_name_problems(files: list) -> list[str]:
    """REQ.144: pyflakes UndefinedName findings for generated Python.

    Syntax and import checks miss names the model never defined (live
    tail: ``secure_filename`` used without importing it). Only
    UndefinedName is reported — the rest of pyflakes' style advice is
    noise for a regeneration loop.
    """
    import ast

    from pyflakes.checker import Checker
    from pyflakes.messages import UndefinedName

    problems: list[str] = []
    for entry in files or []:
        path = _entry_field(entry, "path")
        content = _entry_field(entry, "content")
        if not path.endswith(".py") or not content:
            continue
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue  # reported by the syntax check instead
        for msg in Checker(tree, path).messages:
            if isinstance(msg, UndefinedName):
                problems.append(
                    f"{path}:{msg.lineno}: undefined name '{msg.message_args[0]}'"
                )
    return problems


def check_manifest_files(
    files: list[dict],
    require_agents_md: bool = False,
    existing_modules: set[str] | None = None,
    design: dict | None = None,
    existing_ui: bool = False,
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
        stub_lines = placeholder_offending_lines([entry], limit=1)
        if stub_lines:
            problems.append(
                f"{path} contains a TODO/FIXME/placeholder marker " f"({stub_lines[0]})"
            )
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

    # REQ.144: completeness, not just validity. Undefined names boot-fail
    # deterministically; a screen-design with no UI files ships an app
    # with none of the screens the Design promised.
    problems.extend(undefined_name_problems(files or []))
    if design_requires_ui(design) and not existing_ui and not manifest_has_ui(files):
        problems.append(
            "the Design describes screens but the manifest has no UI files — "
            "add HTML/templates or frontend components for the designed "
            "screens (or make the Design explicitly API-only)"
        )
    return problems


def ensure_manifest_files(
    files: list[dict],
    require_agents_md: bool = False,
    existing_modules: set[str] | None = None,
    design: dict | None = None,
    existing_ui: bool = False,
) -> None:
    """Raise BuildManifestError with all problems joined into one message."""
    problems = check_manifest_files(
        files,
        require_agents_md=require_agents_md,
        existing_modules=existing_modules,
        design=design,
        existing_ui=existing_ui,
    )
    if problems:
        raise BuildManifestError("; ".join(problems))
