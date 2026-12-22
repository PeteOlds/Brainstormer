"""File-level helpers for generated build manifests.

Moved out of build_runtime.py to keep modules focused. Re-exported there
so existing callers keep working.
"""

import ast
import re
import sys
from typing import Any

from app.services.build_dependencies import MODULE_TO_PACKAGE

# Backwards-compatible alias; the canonical map lives in build_dependencies.
_IMPORT_TO_PACKAGE = MODULE_TO_PACKAGE


def _merge_files(base: list, overlay: list) -> list:
    """Repo-context files merged with a build manifest (manifest wins).

    A build preview is usually incremental, so the runtime/runbook sees
    the files already on disk plus the ones this build changes. Insertion
    order follows the base so preference tie-breaks stay stable.
    """
    by_path = {}
    for entry in base or []:
        if isinstance(entry, dict) and entry.get("path"):
            by_path[str(entry["path"])] = entry
    for entry in overlay or []:
        if isinstance(entry, dict) and entry.get("path"):
            by_path[str(entry["path"])] = entry
    return list(by_path.values())


# BUG.140: the injected home page posts to /upload. Without a matching
# handler every app whose home page Brainstormer supplied returned 404
# "File Not Found" on upload (IDEA-3553, IDEA-11334). The handler is
# self-contained (local imports) so it never depends on what the model
# happened to import at the top of the file.
_UPLOAD_ROUTE_RE = re.compile(
    r"@[\w.]+\.(?:route|post)\(\s*['\"]/upload['\"]", re.IGNORECASE
)

_HOME_FORM_SNIPPET = (
    "    return ('<h1>App is running</h1>'\n"
    "            '<p>Your app is live. Upload an image below:</p>'\n"
    '            \'<form action="/upload" method="POST" enctype="multipart/form-data">\'\n'
    '            \'<input type="file" name="image" accept="image/*">\'\n'
    "            '<button type=\"submit\">Upload</button>'\n"
    "            '</form>')\n"
)

_UPLOAD_ROUTE_TEMPLATE = (
    "\n\n@__APP__.route('/upload', methods=['POST'])\n"
    "def _brainstormer_upload():\n"
    "    from flask import jsonify, request\n"
    "    from os import makedirs, path as _brainstormer_path\n"
    "    from werkzeug.utils import secure_filename\n"
    "    file = request.files.get('image')\n"
    "    if file is None:\n"
    "        file = next(iter(request.files.values()), None)\n"
    "    if file is None or not getattr(file, 'filename', ''):\n"
    "        return jsonify({'error': 'No file selected.'}), 400\n"
    "    makedirs('uploads', exist_ok=True)\n"
    "    name = secure_filename(file.filename) or 'upload'\n"
    "    file.save(_brainstormer_path.join('uploads', name))\n"
    "    return jsonify({'ok': True, 'filename': name}), 201\n"
)


def _upload_route_snippet(app_var: str) -> str:
    return _UPLOAD_ROUTE_TEMPLATE.replace("__APP__", app_var)


def _flask_app_var(content: str) -> str:
    match = re.search(r"^(\w+)\s*=\s*Flask\(", content, re.M)
    return match.group(1) if match else "app"


_MAIN_BLOCK_RE = re.compile(r"(?m)^if\s+__name__\s*==\s*['\"]__main__['\"]\s*:")


def repair_late_code_after_main(content: str) -> tuple[str, str | None]:
    """BUG.149: move top-level code found after ``if __name__ == '__main__':``
    to before it.

    Models sometimes append routes after the ``if __name__`` block, and
    older Brainstormer builds injected the home/upload routes there too.
    For script-run apps (``python app.py``) ``app.run()`` blocks at that
    line, so those routes were never registered and every request 404ed.
    """
    if not isinstance(content, str):
        return content, None
    match = _MAIN_BLOCK_RE.search(content)
    if not match:
        return content, None
    lines = content.splitlines()
    # 1-based line number of the main block; find the end of its body
    # (subsequent indented or blank lines) and any code after it.
    start_index = content[: match.start()].count("\n")
    block_end = start_index + 1
    while block_end < len(lines) and (
        lines[block_end].startswith((" ", "\t")) or not lines[block_end].strip()
    ):
        block_end += 1
    late_lines = lines[block_end:]
    while late_lines and not late_lines[-1].strip():
        late_lines.pop()
    if not any(line.strip() for line in late_lines):
        return content, None
    main_lines = lines[start_index:block_end]
    head = lines[:start_index]
    while head and not head[-1].strip():
        head.pop()
    fixed = (
        "\n".join(head)
        + "\n\n"
        + "\n".join(late_lines)
        + "\n\n"
        + "\n".join(main_lines)
        + "\n"
    )
    try:
        compile(fixed, "app.py", "exec")
    except SyntaxError:
        return content, None
    return fixed, "moved route definitions that sat after the main block."


def repair_late_routes(files: list) -> list[str]:
    """Apply ``repair_late_code_after_main`` across manifest entries."""
    warnings: list[str] = []
    for entry in files or []:
        is_obj = hasattr(entry, "path")
        path = str(entry.path if is_obj else entry.get("path") or "")
        if not path.endswith(".py"):
            continue
        content = str(entry.content if is_obj else entry.get("content") or "")
        fixed, warning = repair_late_code_after_main(content)
        if warning:
            if is_obj:
                entry.content = fixed
            else:
                entry["content"] = fixed
            warnings.append(f"{path}: {warning}")
    return warnings


_PACKAGE_ENTRY_NAMES = ("app.py", "main.py", "server.py", "run.py")


def repair_package_local_imports(files: list, module_form: bool) -> list[str]:
    """Make sibling imports work for ``flask --app src.app`` entrypoints.

    BUG.181: a model wrote ``from models import ...`` in ``src/app.py``.
    The manifest lint accepted it as a local module, but the runbook boots
    with ``python -m flask --app src.app``, where ``models`` is not on the
    import path — the app exited with ``ModuleNotFoundError``. Rewrite
    imports of sibling modules in the entry package to relative imports.
    Script-style apps (``python src/app.py``) are left alone.
    """
    if not module_form:
        return []
    paths = [
        _field(entry, "path").replace("\\", "/")
        for entry in files or []
        if _field(entry, "path").endswith(".py")
    ]
    entries = [
        path for path in paths if path.rsplit("/", 1)[-1] in _PACKAGE_ENTRY_NAMES
    ]
    if not entries:
        return []
    package = min(entries, key=lambda p: (p.count("/"), len(p))).rsplit("/", 1)[0]
    if not package:
        return []
    local_modules = sorted(
        {
            path.rsplit("/", 1)[-1][:-3]
            for path in paths
            if path.rsplit("/", 1)[0] == package and not path.endswith("__init__.py")
        },
        key=len,
        reverse=True,
    )
    if not local_modules:
        return []
    warnings: list[str] = []
    for entry in files or []:
        path = _field(entry, "path").replace("\\", "/")
        if not path.endswith(".py") or path.rsplit("/", 1)[0] != package:
            continue
        content = _field(entry, "content")
        if not content:
            continue
        fixed = content
        for module in local_modules:
            fixed = re.sub(
                rf"(?m)^(from\s+{re.escape(module)}\s+import\b)",
                f"from .{module} import",
                fixed,
            )
            fixed = re.sub(
                rf"(?m)^(\s*import\s+{re.escape(module)}\b)",
                rf"\1from . import {module}",
                fixed,
            )
        if fixed != content:
            try:
                compile(fixed, path, "exec")
            except SyntaxError:
                continue
            if hasattr(entry, "path"):
                entry.content = fixed
            else:
                entry["content"] = fixed
            warnings.append(f"{path}: made sibling imports package-relative")
    return warnings


def _field(entry: Any, key: str) -> str:
    if hasattr(entry, key):
        return str(getattr(entry, key) or "")
    if isinstance(entry, dict):
        return str(entry.get(key) or "")
    return ""


def _append_before_main(content: str, snippet: str) -> str:
    """Insert ``snippet`` before an ``if __name__ == '__main__':`` block.

    Routes defined after ``app.run(...)`` never register for apps started
    as a script, because ``app.run`` blocks at that line.
    """
    match = _MAIN_BLOCK_RE.search(content)
    if not match:
        return content.rstrip() + "\n" + snippet
    return (
        content[: match.start()].rstrip()
        + "\n"
        + snippet
        + "\n"
        + content[match.start() :]
    )


def repair_upload_route(content: str) -> tuple[str, str | None]:
    """Return (content, warning) adding a POST /upload handler when the
    page renders an upload form but the app defines no upload route."""
    if not isinstance(content, str):
        return content, None
    if "/upload" not in content or "multipart/form-data" not in content:
        return content, None
    if _UPLOAD_ROUTE_RE.search(content):
        return content, None
    if "Flask(" not in content:
        return content, None
    app_var = _flask_app_var(content)
    fixed = _append_before_main(content, _upload_route_snippet(app_var))
    return fixed, "added the missing POST /upload handler for the upload form."


def _inject_root_route(files: list, design: dict | None = None) -> None:
    """Add a simple root route to Flask/FastAPI apps that lack one.

    Non-technical users expect "Open app" to show something. If the app
    has no '/' route, append a minimal one so they don't see a 404.
    Flask apps also get the matching POST /upload handler (BUG.140), so
    the form on the injected page actually works.

    REQ.145: a Design with screens must never get this placeholder — it
    hid builds where the designed page was missing or unreachable. The
    build lint rejects those manifests, so skipping injection exposes a
    real failure instead of a healthy-looking wrong page.
    """
    from app.services.build_manifest_checks import design_requires_ui

    if design_requires_ui(design):
        return
    for entry in files or []:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or "")
        content = str(entry.get("content") or "")
        if not (path.endswith(".py")):
            continue
        if "Flask(" not in content and "FastAPI(" not in content:
            continue
        if re.search(r"@\w+\.route\(\s*['\"]/?['\"]", content) or re.search(
            r"@\w+\.(get|post)\(\s*['\"]/?['\"]", content, re.I
        ):
            continue
        # Determine the app variable name.
        app_var = "app"
        m = re.search(r"^(\w+)\s*=\s*(?:Flask|FastAPI)\(", content, re.M)
        if m:
            app_var = m.group(1)
        if "Flask(" in content:
            snippet = (
                f"\n@{app_var}.route('/')\n"
                "def _brainstormer_home():\n" + _HOME_FORM_SNIPPET
            )
            if not _UPLOAD_ROUTE_RE.search(content):
                snippet += _upload_route_snippet(app_var)
        else:
            # FastAPI file uploads need python-multipart; keep the home
            # page simple so the injected route cannot break boot.
            snippet = (
                f"\n@{app_var}.get('/')\n"
                "def _brainstormer_home():\n"
                "    return '<h1>App is running</h1>'\n"
            )
        entry["content"] = _append_before_main(content, snippet)


def _ensure_requirements(files: list) -> list[str]:
    """Make sure requirements.txt covers every third-party import.

    Scans Python files for ``import`` / ``from … import`` statements,
    filters out stdlib modules, and appends any missing packages to the
    requirements.txt entry (creating one if needed). This prevents the
    common 'ModuleNotFoundError' at startup for non-technical users.
    """
    import ast
    import sys

    stdlib = (
        set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else set()
    )

    imported = set()
    for entry in files or []:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or "")
        if not path.endswith(".py"):
            continue
        content = str(entry.get("content") or "")
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.level == 0:
                    imported.add(node.module.split(".")[0])

    # Filter to third-party (not stdlib, not local).
    local_modules = set()
    for entry in files or []:
        if isinstance(entry, dict):
            p = str(entry.get("path") or "")
            if p.endswith(".py"):
                local_modules.add(p.rsplit("/", 1)[-1].replace(".py", ""))
                if "/" in p:
                    local_modules.add(p.split("/")[0])
    third_party = (
        imported
        - stdlib
        - local_modules
        - {
            "os",
            "sys",
            "json",
            "re",
            "math",
            "datetime",
            "typing",
            "pathlib",
            "collections",
            "itertools",
            "functools",
            "io",
            "base64",
            "hashlib",
            "uuid",
            "time",
            "random",
            "string",
            "enum",
            "dataclasses",
            "abc",
            "contextlib",
            "logging",
            "warnings",
            "traceback",
            "inspect",
            "textwrap",
            "shutil",
            "tempfile",
            "subprocess",
            "socket",
            "http",
            "urllib",
            "html",
            "xml",
            "csv",
            "sqlite3",
            "argparse",
            "configparser",
            "secrets",
            "hmac",
            "struct",
            "array",
            "copy",
            "pprint",
            "textwrap",
            "types",
            "weakref",
            "gc",
            "atexit",
            "signal",
            "threading",
            "multiprocessing",
            "concurrent",
            "asyncio",
            "queue",
            "heapq",
            "bisect",
            "cmath",
            "decimal",
            "fractions",
            "statistics",
            "numbers",
            "operator",
            "pickle",
            "shelve",
            "dbm",
            "gzip",
            "bz2",
            "lzma",
            "zipfile",
            "tarfile",
            "csv",
            "configparser",
            "netrc",
            "xdrlib",
            "plistlib",
            "hashlib",
            "hmac",
            "secrets",
            "os",
            "sys",
        }
    )

    # Find or create requirements.txt entry.
    req_entry = None
    for entry in files or []:
        if (
            isinstance(entry, dict)
            and str(entry.get("path") or "").rsplit("/", 1)[-1] == "requirements.txt"
        ):
            req_entry = entry
            break

    if not third_party:
        third_party = set()

    existing = set()
    if req_entry is not None:
        for line in str(req_entry.get("content") or "").splitlines():
            line = line.split("#", 1)[0].strip()
            if line and not line.startswith("-"):
                name = (
                    line.split("==", 1)[0]
                    .split(">=", 1)[0]
                    .split("<=", 1)[0]
                    .split("!=", 1)[0]
                    .split("~=", 1)[0]
                    .strip()
                    .lower()
                )
                existing.add(name)

    missing = []
    for mod in sorted(third_party):
        pkg = MODULE_TO_PACKAGE.get(mod, mod)
        if pkg.lower() not in existing and mod.lower() not in existing:
            missing.append(pkg)

    if missing:
        new_lines = "\n".join(missing)
        if req_entry is not None:
            content = str(req_entry.get("content") or "").rstrip()
            req_entry["content"] = content + "\n" + new_lines + "\n"
        else:
            req_entry = {"path": "requirements.txt", "content": new_lines + "\n"}
            files.append(req_entry)

    # Repair known-incompatible pins before the manifest is stored/written.
    warnings: list[str] = []
    if req_entry is not None:
        from app.services.build_dependencies import repair_requirements

        fixed, warnings = repair_requirements(str(req_entry.get("content") or ""))
        req_entry["content"] = fixed
    return warnings
