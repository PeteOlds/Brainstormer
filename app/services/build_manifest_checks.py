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


_ENTRY_BASENAMES = ("app.py", "main.py", "server.py", "run.py", "wsgi.py", "asgi.py")
_TEMPLATE_SUFFIXES = (".html", ".htm", ".jinja", ".jinja2")


def _module_name(path: str) -> str:
    normalised = path.replace("\\", "/")
    if normalised.endswith(".py"):
        normalised = normalised[:-3]
    if normalised.endswith("/__init__"):
        normalised = normalised[: -len("/__init__")]
    return normalised.replace("/", ".")


def _resolve_relative(path: str, level: int, module: str | None) -> str | None:
    """Absolute module name for a relative import (``None`` if it escapes)."""
    parts = path.replace("\\", "/").split("/")[:-1]
    if level - 1 > len(parts):
        return None
    base = parts[: len(parts) - (level - 1)]
    if module:
        base = base + module.split(".")
    return ".".join(part for part in base if part)


def local_import_problems(
    files: list, existing_modules: set[str] | None = None
) -> list[str]:
    """BUG.173: Python files importing local modules the build never provides.

    Live tail (IDEA-7121): ``src/routes.py`` did ``from . import app, db`` and
    ``from .models import Instance`` but the manifest had no ``src/models.py``
    and no ``src/__init__.py``, so the file was dead code. Deterministic
    import checks catch it before the user opens a half-built app.
    """
    import ast

    paths = {
        _entry_field(entry, "path").replace("\\", "/")
        for entry in files or []
        if _entry_field(entry, "path").endswith(".py")
    }
    provided = {_module_name(path) for path in paths}
    # A package only exports objects from `__init__.py`; without one,
    # `from . import name` imports a submodule.
    packages = {
        _module_name(path)
        for path in paths
        if path.endswith("/__init__.py") or path == "__init__.py"
    }
    roots = {module.split(".")[0] for module in provided if "." in module}
    known = {str(name) for name in (existing_modules or ()) if name}

    problems: list[str] = []
    seen: set[str] = set()

    def _missing(importer: str, lineno: int, module: str) -> None:
        if not module or module in provided:
            return
        if module.rsplit(".", 1)[-1] in known:
            return
        key = f"{importer}:{lineno}:{module}"
        if key in seen:
            return
        seen.add(key)
        problems.append(
            f"{importer}:{lineno}: imports {module} which is not in the manifest"
        )

    for entry in files or []:
        path = _entry_field(entry, "path").replace("\\", "/")
        content = _entry_field(entry, "content")
        if not path.endswith(".py") or not content:
            continue
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.level:
                    base = _resolve_relative(path, node.level, node.module)
                    if base is None:
                        continue
                    if node.module:
                        _missing(path, node.lineno, base)
                    elif base not in packages:
                        for alias in node.names:
                            _missing(path, node.lineno, f"{base}.{alias.name}")
                elif node.module:
                    root = node.module.split(".")[0]
                    if root in roots:
                        _missing(path, node.lineno, node.module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in roots:
                        _missing(path, node.lineno, alias.name)
    return problems


def _entry_path(files: list) -> str | None:
    candidates = [
        _entry_field(entry, "path").replace("\\", "/")
        for entry in files or []
        if _entry_field(entry, "path").replace("\\", "/").rsplit("/", 1)[-1]
        in _ENTRY_BASENAMES
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda p: (p.count("/"), len(p)))


def local_import_graph(
    entry: str, files: list, max_hops: int | None = None
) -> list[str]:
    """Paths of ``entry`` plus local modules it imports (BFS, bounded hops)."""
    import ast

    contents = {
        _entry_field(entry_file, "path").replace("\\", "/"): _entry_field(
            entry_file, "content"
        )
        for entry_file in files or []
        if _entry_field(entry_file, "path").endswith(".py")
    }
    by_module = {_module_name(path): path for path in contents}
    packages = {
        _module_name(path)
        for path in contents
        if path.endswith("/__init__.py") or path == "__init__.py"
    }

    seen: set[str] = set()
    ordered: list[str] = []
    queue = [(entry, 0)]
    while queue:
        path, hops = queue.pop(0)
        if path in seen or path not in contents:
            continue
        seen.add(path)
        ordered.append(path)
        if max_hops is not None and hops >= max_hops:
            continue
        try:
            tree = ast.parse(contents[path] or "")
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            targets: list[str] = []
            if isinstance(node, ast.ImportFrom):
                if node.level:
                    base = _resolve_relative(path, node.level, node.module)
                    if base:
                        targets.append(base)
                        if not node.module and base not in packages:
                            targets.extend(f"{base}.{a.name}" for a in node.names)
                elif node.module:
                    targets.append(node.module)
            elif isinstance(node, ast.Import):
                targets.extend(alias.name for alias in node.names)
            for module in targets:
                local = by_module.get(module)
                if local and local not in seen:
                    queue.append((local, hops + 1))
    return ordered


def _local_graph(entry: str, files: list) -> list[str]:
    """Contents of ``entry`` plus every manifest module it imports."""
    contents = {
        _entry_field(entry_file, "path").replace("\\", "/"): _entry_field(
            entry_file, "content"
        )
        for entry_file in files or []
    }
    return [
        contents[path] for path in local_import_graph(entry, files) if path in contents
    ]


def ui_wiring_problems(
    files: list, design: dict | None, existing_ui: bool = False
) -> list[str]:
    """BUG.173: designed screens must actually be served by the entry app.

    IDEA-7121 shipped ``src/templates/instance_ports.html`` that no route
    rendered, and ``/`` fell back to the generic upload placeholder — the
    UI gate passed on file presence alone. Require the entry app's local
    import graph to reference a template and define a root route.

    The root-route check applies to incremental builds too: a manifest may
    restate only the API file while the design still needs a real screen.
    ``existing_ui`` only relaxes the dead-template check, because the
    render call may live in a repo module the manifest does not restate.
    """
    if not design_requires_ui(design):
        return []
    entry = _entry_path(files)
    if entry is None:
        return []  # non-Python entry points are covered by other checks
    templates = [
        _entry_field(entry_file, "path").replace("\\", "/")
        for entry_file in files or []
        if _entry_field(entry_file, "path").lower().endswith(_TEMPLATE_SUFFIXES)
    ]

    graph = "\n".join(_local_graph(entry, files))
    problems: list[str] = []
    if templates and not existing_ui:
        referenced = [path for path in templates if path.rsplit("/", 1)[-1] in graph]
        if not referenced:
            names = ", ".join(path.rsplit("/", 1)[-1] for path in templates[:3])
            problems.append(
                f"the Design describes screens but the runnable app never renders "
                f"{names} — add a route in {entry} that renders the designed screen "
                "instead of leaving the template unused"
            )
    if not re.search(r"@\w+\.(?:route|get)\(\s*['\"]/?['\"]", graph):
        problems.append(
            "the app has no '/' route, so users would see a generic placeholder "
            "page instead of the designed screen"
        )
    return problems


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
    start_command: str | None = None,
    contract_routes: list | None = None,
    existing_routes: list | None = None,
    existing_files: list[dict] | None = None,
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
        # REQ.149: generated OpenCode config/subagents and .gitignore are
        # deterministic scaffold, not model source; path-safety checks above
        # still apply.
        scaffold = path.startswith(".opencode/") or path in (
            "opencode.json",
            ".gitignore",
        )
        if (
            suffix not in LONG_FILE_EXTENSIONS
            and not scaffold
            and len(lines) > MAX_LINES
        ):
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

    # REQ.150: an incremental slice must not drop a contracted route that
    # already worked in the repo. Compare routes of the *merged* tree so a
    # preview containing only changed files is judged fairly.
    if contract_routes:
        from app.services.build_tests import _normalise_path, _routes

        if existing_routes is None:
            if existing_files:
                existing_routes = _routes(existing_files)
            else:
                existing_routes = []
        working = {(m, _normalise_path(p)) for m, p in existing_routes}
        required = [
            (m, _normalise_path(p))
            for m, p in contract_routes
            if (m, _normalise_path(p)) in working
        ]
        if required:
            merged = {
                str(entry.get("path")): entry
                for entry in existing_files or []
                if isinstance(entry, dict)
            }
            merged.update(
                {
                    str(entry.get("path")): entry
                    for entry in files or []
                    if isinstance(entry, dict)
                }
            )
            have = {(m, _normalise_path(p)) for m, p in _routes(list(merged.values()))}
            dropped = [f"{m} {p}" for m, p in required if (m, p) not in have]
            if dropped:
                problems.append(
                    "incremental preview drops working contracted route(s): "
                    + ", ".join(dropped[:6])
                )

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

    problems.extend(import_problems(files or [], existing_files=existing_files))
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
    # BUG.173: presence is not reachability — dead templates and broken
    # module imports must regenerate too.
    problems.extend(local_import_problems(files or [], existing_modules))
    problems.extend(ui_wiring_problems(files or [], design, existing_ui=existing_ui))
    # REQ.146: check local imports against the import path of the derived
    # start command (`flask --app src.app` resolves from the repo root).
    if start_command:
        from app.services.build_boot_checks import module_entry_import_problems

        problems.extend(module_entry_import_problems(files or [], start_command))
    return problems


def ensure_manifest_files(
    files: list[dict],
    require_agents_md: bool = False,
    existing_modules: set[str] | None = None,
    design: dict | None = None,
    existing_ui: bool = False,
    start_command: str | None = None,
    contract_routes: list | None = None,
    existing_routes: list | None = None,
    existing_files: list[dict] | None = None,
) -> None:
    """Raise BuildManifestError with all problems joined into one message."""
    problems = check_manifest_files(
        files,
        require_agents_md=require_agents_md,
        existing_modules=existing_modules,
        design=design,
        existing_ui=existing_ui,
        start_command=start_command,
        contract_routes=contract_routes,
        existing_routes=existing_routes,
        existing_files=existing_files,
    )
    if problems:
        raise BuildManifestError("; ".join(problems))
