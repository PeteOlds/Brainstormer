"""Mechanical dependency sanity checks for generated requirements files.

The generator sometimes pairs an old Flask pin with a modern Werkzeug.
That combination fails at import time with a confusing ``url_quote``
error. These helpers are deterministic, cheap, and run before a preview is
stored and again before files are written (D-09).
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Any, List, Tuple

_BAD_FLASK = re.compile(
    r"^\s*flask\s*(?:==|~=)\s*(\d+)\.(\d+)", re.IGNORECASE | re.MULTILINE
)
_WERKZEUG_LINE = re.compile(r"^\s*werkzeug\s*[^\n]*$", re.IGNORECASE | re.MULTILINE)


def _flask_pair(text: str) -> Tuple[int, int] | None:
    match = _BAD_FLASK.search(text or "")
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def check_requirements(text: str) -> List[str]:
    """Return human-readable problems found in a pip requirements file."""
    problems: List[str] = []
    pair = _flask_pair(text or "")
    if pair is not None and pair <= (2, 1):
        line = _WERKZEUG_LINE.search(text or "")
        if (
            line is None
            or re.search(r">=\s*3|<3", line.group(0), re.IGNORECASE) is None
        ):
            problems.append(
                "Flask %d.%d requires Werkzeug <3; the generated requirements "
                "leave Werkzeug 3.x allowed." % pair
            )
    if re.search(r"sqlalchemy\s*==\s*1\.4\.", text or "", re.IGNORECASE):
        problems.append(
            "SQLAlchemy 1.4.x builds from source on Python 3.12; use 2.x for a "
            "faster and supported install."
        )
    # BUG.116: psycopg2 (source) needs PostgreSQL headers (pg_config) that
    # slim workers do not have; stale psycopg2-binary pins have no wheel
    # for modern Python and fall back to that same source build.
    if re.search(r"(?m)^\s*psycopg2(?![-\w])", text or "", re.IGNORECASE):
        problems.append(
            "psycopg2 builds from source and needs PostgreSQL headers; "
            "use psycopg2-binary>=2.9.9 instead."
        )
    binary = re.search(
        r"psycopg2-binary\s*==\s*(\d+)\.(\d+)\.(\d+)", text or "", re.IGNORECASE
    )
    if binary and tuple(int(p) for p in binary.groups()) < (2, 9, 9):
        problems.append(
            "psycopg2-binary %s.%s.%s has no wheel for Python 3.12+ and "
            "falls back to a source build; pin >=2.9.9." % binary.groups()
        )
    return problems


def _stale_psycopg2_binary(line: str) -> bool:
    match = re.search(r"==\s*(\d+)\.(\d+)\.(\d+)", line)
    if match is None:
        return False
    return tuple(int(p) for p in match.groups()) < (2, 9, 9)


# Import name -> distribution package, for the imports small models use
# constantly. Anything not listed here and not in requirements is a lint
# problem (fed back for regeneration); listed ones are auto-added.
MODULE_TO_PACKAGE = {
    "flask": "Flask",
    "django": "Django",
    "celery": "celery",
    "redis": "redis",
    "pytest": "pytest",
    "psycopg2": "psycopg2-binary",
    "psycopg": "psycopg",
    "pymysql": "PyMySQL",
    "pymongo": "pymongo",
    "flask_cors": "Flask-Cors",
    "flask_sqlalchemy": "Flask-SQLAlchemy",
    "flask_socketio": "Flask-SocketIO",
    "flask_login": "Flask-Login",
    "flask_migrate": "Flask-Migrate",
    "socketio": "python-socketio",
    "dotenv": "python-dotenv",
    "yaml": "PyYAML",
    "PIL": "Pillow",
    "sklearn": "scikit-learn",
    "cv2": "opencv-python",
    "bs4": "beautifulsoup4",
    "jwt": "PyJWT",
    "Crypto": "pycryptodome",
    "dateutil": "python-dateutil",
    "requests": "requests",
    "httpx": "httpx",
    "pandas": "pandas",
    "numpy": "numpy",
    "openai": "openai",
    "anthropic": "anthropic",
    "pydantic": "pydantic",
    "uvicorn": "uvicorn",
    "fastapi": "fastapi",
    "sqlalchemy": "SQLAlchemy",
    "gunicorn": "gunicorn",
    "corsheaders": "django-cors-headers",
    # BUG.171: shared canonical import->package map. Preview auto-add and
    # confirm-write requirements repair must agree on these.
    "werkzeug": "werkzeug",
    "jinja2": "Jinja2",
    "alembic": "alembic",
    "fitz": "PyMuPDF",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "serial": "pyserial",
    "usb": "pyusb",
    "magic": "python-magic",
    "exifread": "exifread",
    "pytesseract": "pytesseract",
    "matplotlib": "matplotlib",
    "scipy": "scipy",
}


def _normalise_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _file_field(entry: Any, key: str) -> str:
    if isinstance(entry, dict):
        return str(entry.get(key) or "")
    return str(getattr(entry, key, "") or "")


def _set_content(entry: Any, content: str) -> None:
    if isinstance(entry, dict):
        entry["content"] = content
    else:
        entry.content = content


def requirements_packages(files: list) -> set[str]:
    """Normalised package names provided by any requirements*.txt file."""
    provided: set[str] = set()
    for entry in files or []:
        path = _file_field(entry, "path")
        if Path(path).name.lower().startswith("requirements") and path.endswith(".txt"):
            for line in _file_field(entry, "content").splitlines():
                line = line.split("#", 1)[0].strip()
                match = re.match(r"([A-Za-z0-9_.-]+)", line)
                if match:
                    provided.add(_normalise_pkg(match.group(1)))
    return provided


def python_imports(files: list) -> dict[str, list[str]]:
    """Top-level module -> importing file paths (AST, regex fallback)."""
    found: dict[str, list[str]] = {}
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        modules: set[str] = set()
        try:
            tree = ast.parse(content)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules.update(a.name.split(".")[0] for a in node.names)
                elif (
                    isinstance(node, ast.ImportFrom) and node.level == 0 and node.module
                ):
                    modules.add(node.module.split(".")[0])
        except SyntaxError:
            modules.update(
                re.findall(r"(?m)^\s*(?:from|import)\s+([A-Za-z_]\w*)", content)
            )
        for module in modules:
            found.setdefault(module, []).append(path)
    return found


def _local_modules(files: list) -> set[str]:
    names: set[str] = set()
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
        stem = parts[-1][:-3]
        if stem != "__init__":
            names.add(stem)
        # Package dirs (…/<pkg>/__init__.py or …/<pkg>/mod.py) are importable.
        names.update(parts[:-1])
    return names


def missing_imports(
    files: list, existing_files: list | None = None
) -> List[Tuple[str, Any, List[str]]]:
    """(module, known_package_or_None, importing_paths) not in requirements.

    ``existing_files`` lets incremental previews recognise local modules that
    already exist in the target repo instead of treating them as PyPI packages.
    """
    provided = requirements_packages(files)
    local = _local_modules(files) | _local_modules(existing_files or [])
    stdlib = sys.stdlib_module_names
    missing = []
    for module, paths in sorted(python_imports(files).items()):
        if module in stdlib or module in local:
            continue
        package = MODULE_TO_PACKAGE.get(module)
        if package and _normalise_pkg(package) in provided:
            continue
        if not package and _normalise_pkg(module) in provided:
            continue
        missing.append((module, package, sorted(set(paths))))
    return missing


def import_problems(files: list, existing_files: list | None = None) -> List[str]:
    """Lint problems for imports no requirements file provides (BUG.115).

    Mapped imports are auto-added before lint on both the preview and
    confirm-write paths, so only unmapped imports remain problems —
    those regenerate with feedback instead of guessing a package name.
    """
    problems = []
    for module, package, paths in missing_imports(files, existing_files):
        if package:
            continue
        where = ", ".join(paths[:3])
        problems.append(
            f"{where} imports {module} which is not in any requirements "
            "file and has no known package mapping"
        )
    return problems


def add_missing_import_packages(
    files: list, existing_files: list | None = None
) -> List[str]:
    """Auto-add requirements for imports with a known package mapping.

    Mutates file dicts/objects in place (appends to the first
    requirements*.txt, or creates one). Returns added package names.
    Unmapped imports are left for the manifest lint to reject.
    """
    added: List[str] = []
    target = None
    for entry in files or []:
        path = _file_field(entry, "path")
        if Path(path).name.lower().startswith("requirements") and path.endswith(".txt"):
            target = entry
            break
    for _module, package, _paths in missing_imports(files, existing_files):
        if not package or package in added:
            continue
        if target is None:
            target = {"path": "requirements.txt", "content": ""}
            files.append(target)
        content = _file_field(target, "content")
        if content and not content.endswith("\n"):
            content += "\n"
        _set_content(target, content + package + "\n")
        added.append(package)
    return added


_DATABASE_URL_CONFIG_RE = re.compile(r"(app\.config\[['\"])DATABASE_URL(['\"]\])")
# BUG.123: generated apps also emit a module-level
# `DATABASE_URL = os.getenv(...)` line, which Flask-SQLAlchemy ignores.
_TOPLEVEL_DATABASE_URL_RE = re.compile(r"^\s*DATABASE_URL\s*=\s*[^\n]+$", re.MULTILINE)
_FLASK_CONFIG_LINE = (
    "app.config['SQLALCHEMY_DATABASE_URI'] = "
    "os.getenv('DATABASE_URL', 'sqlite:///app.db')"
)

# Explicit known-bad pins/names seen in generated builds (no network).
_KNOWN_BAD_PACKAGES = {
    "osqlite": None,  # hallucinated — stdlib sqlite3 covers it
    "osqlite>=3.41.0": None,
    "sqlite-utils==0.31.0": "sqlite-utils",  # non-existent pin; unpin
    "sqlalchemy>=2.6.2": "SQLAlchemy>=2.0,<2.1",
    "sqlalchemy>=2.6": "SQLAlchemy>=2.0,<2.1",
    "sqlalchemy>=2.0,<3": "SQLAlchemy>=2.0,<2.1",
    "sqlalchemy": "SQLAlchemy>=2.0,<2.1",
}


_CREATE_ENGINE_BARE_RE = re.compile(r"\bcreate_engine\(\s*\)")
_APP_ASSIGNMENT_RE = re.compile(
    r"^([A-Za-z_]\w*)\s*=\s*(?:Flask|FastAPI)\([^\n]*\)\s*$"
)


def repair_create_engine_calls(files: list) -> List[str]:
    """BUG.141: bare ``create_engine()`` is missing its required URL.

    Models write ``from sqlalchemy import create_engine`` then call
    ``create_engine()`` with no argument (IDEA-11437), crashing at import
    with ``TypeError: missing 1 required positional argument``. Give it
    the same SQLite default Flask apps use.
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        if "create_engine" not in content or not _CREATE_ENGINE_BARE_RE.search(content):
            continue
        has_os = bool(re.search(r"^\s*(?:import os\b|from os\b)", content, re.M))
        url = (
            "os.getenv('DATABASE_URL', 'sqlite:///app.db')"
            if has_os
            else "'sqlite:///app.db'"
        )
        fixed = _CREATE_ENGINE_BARE_RE.sub(f"create_engine({url})", content)
        _set_content(entry, fixed)
        warnings.append(f"{path}: gave bare create_engine() the local SQLite URL.")
    return warnings


def repair_duplicate_app_assignments(files: list) -> List[str]:
    """BUG.142: a repeated ``app = Flask(__name__)`` wipes earlier config.

    IDEA-5864's model emitted the Flask app twice; the second assignment
    dropped SQLALCHEMY_DATABASE_URI (and the first app's settings). Keep
    the first assignment and drop exact restatements.
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        if "Flask(" not in content and "FastAPI(" not in content:
            continue
        seen: set[str] = set()
        kept: list[str] = []
        removed = 0
        for line in content.splitlines():
            match = _APP_ASSIGNMENT_RE.match(line)
            if match:
                if match.group(1) in seen:
                    removed += 1
                    continue
                seen.add(match.group(1))
            kept.append(line)
        if removed:
            fixed = "\n".join(kept) + ("\n" if content.endswith("\n") else "")
            _set_content(entry, fixed)
            warnings.append(
                f"{path}: removed {removed} duplicate Flask app "
                "assignment(s) that dropped earlier config."
            )
    return warnings


def repair_missing_os_import(files: list) -> List[str]:
    """BUG.150: add ``import os`` when code uses ``os.`` without it.

    Older injected home pages ran ``os.makedirs('uploads', ...)`` for
    apps that never imported os (IDEA-4794), crashing at import time with
    ``NameError: name 'os' is not defined``.
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        if not re.search(r"\bos\.\w", content):
            continue
        # Only a module-level import makes os available elsewhere — an
        # `import os` inside another function does not (BUG.150).
        if re.search(r"(?m)^(?:import os\b|from os\b)", content):
            continue
        future = list(re.finditer(r"(?m)^from __future__ import [^\n]*\n?", content))
        if future:
            at = future[-1].end()
            fixed = content[:at] + "import os\n" + content[at:]
        else:
            fixed = "import os\n" + content
        try:
            compile(fixed, path, "exec")
        except SyntaxError:
            continue
        _set_content(entry, fixed)
        warnings.append(f"{path}: added the missing 'import os'.")
    return warnings


def _main_block_start(content: str) -> int | None:
    match = re.search(r"(?m)^if\s+__name__\s*==\s*['\"]__main__['\"]\s*:", content)
    return match.start() if match else None


def repair_create_all(files: list) -> List[str]:
    """BUG.146/155: Flask-SQLAlchemy 3 no longer creates tables implicitly.

    Generated apps define ``db.Model`` classes and query them without a
    module-level ``db.create_all()``, so the first request dies with
    ``no such table``. Insert the call after the models are defined (and
    before an ``if __name__ == '__main__'`` block that would block). A call
    placed *inside* the main block does not run under ``flask run`` either
    (BUG.155: IDEA-11358).
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        if ".Model" not in content:
            continue
        main_start = _main_block_start(content)
        module_level = content[:main_start] if main_start is not None else content
        if "create_all(" in module_level:
            continue
        # The app variable: `app = Flask(...)` or `app = create_app(...)`.
        app_match = re.search(r"^(\w+)\s*=\s*(?:Flask|create_app)\(", content, re.M)
        app_var = app_match.group(1) if app_match else None
        # The SQLAlchemy instance: explicit `db = SQLAlchemy(...)`.
        db_match = re.search(r"^(\w+)\s*=\s*SQLAlchemy\(", content, re.M)
        db_var = db_match.group(1) if db_match else None
        if db_var is None:
            # Split-module pattern (IDEA-11358): the app imports db and
            # defines `class X(db.Model)` then calls db.init_app(app).
            model_match = re.search(r"class\s+\w+\s*\(\s*(\w+)\.Model\s*\)", content)
            if model_match and re.search(
                r"\b" + re.escape(model_match.group(1)) + r"\.init_app\(", content
            ):
                db_var = model_match.group(1)
        # Only files that own a Flask app may run create_all at import —
        # a models-only module has `db = SQLAlchemy()` but no `app`
        # (BUG.157: never inject `with app.app_context()` there).
        if db_var is None or app_var is None:
            continue
        snippet = f"with {app_var}.app_context():\n" f"    {db_var}.create_all()\n"
        if main_start is not None:
            fixed = (
                content[:main_start].rstrip()
                + "\n\n"
                + snippet
                + "\n"
                + content[main_start:]
            )
        else:
            fixed = content.rstrip() + "\n\n" + snippet
        try:
            compile(fixed, path, "exec")
        except SyntaxError:
            continue
        _set_content(entry, fixed)
        warnings.append(
            f"{path}: added {db_var}.create_all() so the "
            "SQLAlchemy tables exist at boot."
        )
    return warnings


def repair_init_db_call(files: list) -> List[str]:
    """BUG.155: call a zero-arg ``init_db()`` that is defined but unused.

    IDEA-11233 defined ``init_db()`` (creating its sqlite table) and never
    called it, so the first request hit ``no such table``.
    """
    warnings: List[str] = []
    names = ("init_db", "init_database", "create_tables", "init_tables")
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        for name in names:
            def_match = re.search(r"(?m)^def\s+" + name + r"\s*\(\s*\)\s*:", content)
            if not def_match:
                continue
            main_start = _main_block_start(content)
            # BUG.158: a call inside the main block never runs under
            # `flask run`, so only calls before the main block count.
            module_level = content[:main_start] if main_start is not None else content
            if len(re.findall(r"\b" + name + r"\b", module_level)) > 1:
                continue
            if main_start is not None:
                fixed = (
                    content[:main_start].rstrip()
                    + "\n\n"
                    + f"{name}()\n"
                    + content[main_start:]
                )
            else:
                fixed = content.rstrip() + "\n\n" + f"{name}()\n"
            try:
                compile(fixed, path, "exec")
            except SyntaxError:
                continue
            _set_content(entry, fixed)
            warnings.append(
                f"{path}: called {name}() so its database setup runs at boot."
            )
            break
    return warnings


_ROW_METHODS = {"keys", "count", "index"}


def repair_sqlite_column_types(files: list) -> List[str]:
    """BUG.167: replace PostgreSQL-only column types for SQLite apps.

    Generated models sometimes use ``db.ARRAY`` / ``db.UUID`` / ``JSONB``
    even though Brainstormer runs written builds on SQLite by default
    (BUG.116). ``db.create_all()`` then dies at boot with a CompileError.
    Rewrite those declarations to SQLite-compatible JSON/String columns.
    """
    warnings: List[str] = []
    array_re = re.compile(
        r"\b(?:db|sa|sqlalchemy)?\.?ARRAY\s*\(\s*"
        r"(?:db\.)?[A-Za-z_][\w.]*(?:\([^)]*\))?\s*\)"
    )
    uuid_re = re.compile(r"\b(?:db|sa|sqlalchemy)?\.?UUID\s*\([^)]*\)")
    jsonb_re = re.compile(r"\b(?:db|postgresql|sa)\.JSONB\b")
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        updated = array_re.sub("db.JSON", content)
        updated = uuid_re.sub("db.String(36)", updated)
        updated = jsonb_re.sub("db.JSON", updated)
        if updated != content:
            _set_content(entry, updated)
            warnings.append(
                f"{path}: replaced PostgreSQL-only column types with "
                "SQLite-compatible db.JSON/db.String(36)."
            )
    return warnings


def repair_sqlite_row_usage(files: list) -> List[str]:
    """BUG.156: make sqlite3.Row results JSON-safe and attribute-safe.

    With ``row_factory = sqlite3.Row`` a ``fetchall()`` list cannot be
    passed straight to ``jsonify`` and a ``fetchone()`` row has no
    attribute access (IDEA-11233: ``jsonify(vulnerabilities)`` and
    ``vulnerability_id.id`` both raised 500).
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        if "sqlite3.Row" not in content:
            continue
        fetchall_vars = set(
            re.findall(r"(?m)^\s*(\w+)\s*=\s*[^\n]*\.fetchall\(\)", content)
        )
        fetchone_vars = set(
            re.findall(r"(?m)^\s*(\w+)\s*=\s*[^\n]*\.fetchone\(\)", content)
        )
        if not fetchall_vars and not fetchone_vars:
            continue
        new_lines: list[str] = []
        for line in content.splitlines():
            updated = line
            for var in fetchall_vars:
                updated = re.sub(
                    r"\bjsonify\(\s*" + re.escape(var) + r"\s*\)",
                    f"jsonify([dict(_row) for _row in {var}])",
                    updated,
                )
            for var in fetchone_vars:
                updated = re.sub(
                    r"\bjsonify\(\s*" + re.escape(var) + r"\s*\)",
                    f"jsonify(dict({var}) if {var} is not None else None)",
                    updated,
                )

                def _attr(match, var=var):
                    attr = match.group(1)
                    if attr in _ROW_METHODS:
                        return match.group(0)
                    return f"{var}['{attr}']"

                updated = re.sub(
                    r"\b" + re.escape(var) + r"\.([A-Za-z_]\w*)\b(?!\s*\()",
                    _attr,
                    updated,
                )
            new_lines.append(updated)
        fixed = "\n".join(new_lines) + ("\n" if content.endswith("\n") else "")
        if fixed == content:
            continue
        try:
            compile(fixed, path, "exec")
        except SyntaxError:
            continue
        _set_content(entry, fixed)
        warnings.append(
            f"{path}: converted sqlite3.Row results for jsonify/field access."
        )
    return warnings


def repair_model_to_dict(files: list) -> List[str]:
    """BUG.147: add a default ``to_dict()`` to model classes missing one.

    Generated routes return ``obj.to_dict()`` while the model class only
    declares columns, so the endpoint raises AttributeError at runtime.
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        if ".to_dict(" not in content or "def to_dict(" in content:
            continue
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        inserts: List[Tuple[int, int]] = []
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            bases = [ast.unparse(base) for base in node.bases]
            if not any(base.endswith("Model") for base in bases):
                continue
            if any(
                isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                and child.name == "to_dict"
                for child in node.body
            ):
                continue
            if not node.body:
                continue
            indent = " " * node.body[0].col_offset
            end_line = max(
                getattr(child, "end_lineno", child.lineno) for child in node.body
            )
            inserts.append((end_line, len(indent)))
        if not inserts:
            continue
        lines = content.splitlines()
        for end_line, indent_size in sorted(inserts, reverse=True):
            pad = " " * indent_size
            method = [
                f"{pad}def to_dict(self):",
                f"{pad}    return {{",
                f"{pad}        column.name: getattr(self, column.name)",
                f"{pad}        for column in self.__table__.columns",
                f"{pad}    }}",
            ]
            lines[end_line:end_line] = method
        fixed = "\n".join(lines) + ("\n" if content.endswith("\n") else "")
        try:
            compile(fixed, path, "exec")
        except SyntaxError:
            continue
        _set_content(entry, fixed)
        warnings.append(f"{path}: added a default to_dict() to model class(es).")
    return warnings


def repair_sqlalchemy_config(files: list) -> List[str]:
    """BUG.120: rewrite the classic config-key mistake deterministically.

    Generated apps set ``app.config['DATABASE_URL']`` (the env-var name)
    instead of ``SQLALCHEMY_DATABASE_URI`` (the key Flask-SQLAlchemy
    reads) and die at boot. When a file lacks the correct key, rename
    the wrong one in place. Returns warnings for the write report.
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.endswith(".py"):
            continue
        content = _file_field(entry, "content")
        # BUG.133: an existing SQLALCHEMY_DATABASE_URI line with no
        # SQLite default must be replaced, not followed by a second
        # assignment — a duplicate overwrites the good value at import.
        assignment_re = re.compile(
            r"^[ \t]*app\.config\[['\"]SQLALCHEMY_DATABASE_URI['\"]\]\s*=.*$",
            re.MULTILINE,
        )
        assignments = assignment_re.findall(content)
        if assignments:
            canonical = _FLASK_CONFIG_LINE
            good = any("sqlite:///" in line for line in assignments)
            first_index = next(
                i
                for i, line in enumerate(content.splitlines())
                if assignment_re.match(line)
            )
            lines = [
                canonical if (i == first_index and not good) else line
                for i, line in enumerate(content.splitlines())
                if not (assignment_re.match(line) and i != first_index)
            ]
            fixed = "\n".join(lines) + ("\n" if content.endswith("\n") else "")
            if fixed != content:
                _set_content(entry, fixed)
                warnings.append(
                    f"{path}: replaced duplicate/defaultless "
                    "SQLALCHEMY_DATABASE_URI assignment."
                )
            continue
        fixed, count = _DATABASE_URL_CONFIG_RE.subn(
            r"\g<1>SQLALCHEMY_DATABASE_URI\g<2>", content
        )
        if count:
            _set_content(entry, fixed)
            warnings.append(
                f"{path}: renamed DATABASE_URL config key to "
                "SQLALCHEMY_DATABASE_URI (Flask-SQLAlchemy reads the latter)."
            )
            continue
        # BUG.123: module-level `DATABASE_URL = os.getenv(...)` is ignored
        # by Flask-SQLAlchemy too — rewrite it to the exact config line.
        if _TOPLEVEL_DATABASE_URL_RE.search(content):
            fixed = _TOPLEVEL_DATABASE_URL_RE.sub(
                lambda _m: _FLASK_CONFIG_LINE, content, count=1
            )
            _set_content(entry, fixed)
            warnings.append(
                f"{path}: replaced top-level DATABASE_URL assignment with "
                "the SQLALCHEMY_DATABASE_URI config line."
            )
    return warnings


def ensure_sqlalchemy_compat(files: list) -> List[str]:
    """BUG.130: Flask-SQLAlchemy 2.x needs SQLAlchemy <2; 3.x needs >=2,<2.1.

    Adds a compatible pin when requirements has none, so a fresh venv
    can't pull SQLAlchemy 2.1 (which removed ``__all__``).
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.lower().endswith("requirements.txt"):
            continue
        lines = _file_field(entry, "content").splitlines()
        # Flask-SQLAlchemy <3.1 reads sqlalchemy.__all__, removed in SQLAlchemy
        # 2.x — bump old pins rather than downgrading SQLAlchemy.
        old_fs = [
            line
            for line in lines
            if re.search(r"flask[-_]sqlalchemy\s*==\s*(2\.|3\.0\.)", line, re.I)
        ]
        if old_fs:
            lines = [
                "Flask-SQLAlchemy>=3.1,<4" if line in old_fs else line for line in lines
            ]
            # Flask-SQLAlchemy 3.1 requires Flask >=2.2.5.
            lines = [
                (
                    "Flask>=2.2.5,<3"
                    if re.search(r"flask\s*==\s*2\.(?:0|1)\.", line, re.I)
                    else line
                )
                for line in lines
            ]
            _set_content(entry, "\n".join(lines) + ("\n" if lines else ""))
            warnings.append(f"{path}: upgraded Flask-SQLAlchemy to >=3.1,<4.")
        if any(
            re.search(r"flask[-_]sqlalchemy\s*>=\s*3\.1", line, re.I) for line in lines
        ):
            lines = [
                (
                    "Flask>=2.2.5,<3"
                    if re.search(r"flask\s*==\s*2\.(?:0|1)\.", line, re.I)
                    else line
                )
                for line in lines
            ]
            _set_content(entry, "\n".join(lines) + ("\n" if lines else ""))
        if any(re.match(r"\s*sqlalchemy\s*(?:[<>=~!])", line, re.I) for line in lines):
            continue
        content = _file_field(entry, "content")
        if content and not content.endswith("\n"):
            content += "\n"
        pin = "SQLAlchemy>=2.0,<2.1"
        _set_content(entry, content + pin + "\n")
        warnings.append(f"{path}: added compatible {pin}.")
    return warnings


def sanitize_known_bad_packages(files: list) -> List[str]:
    """BUG.123: deterministic fixes for packages known to be unresolvable.

    Explicit map only (your "known-bad only" choice) — plausible packages
    the map doesn't know about are left untouched. Applies at preview and
    confirm-write; returns warnings for the write report.
    """
    warnings: List[str] = []
    for entry in files or []:
        path = _file_field(entry, "path")
        if not path.lower().endswith("requirements.txt"):
            continue
        lines = _file_field(entry, "content").splitlines()
        changed = False
        out: List[str] = []
        for line in lines:
            key = line.strip().split("#", 1)[0].strip().lower()
            # Match the whole pin first, then bare package name (e.g.
            # hallucinated `osqlite>=3.41.0` from IDEA-11334).
            bare = re.split(r"[<>=!~\[]", key, 1)[0].strip()
            replacement = _KNOWN_BAD_PACKAGES.get(key)
            if key not in _KNOWN_BAD_PACKAGES:
                replacement = _KNOWN_BAD_PACKAGES.get(bare)
                key = bare
            if replacement is None and key not in _KNOWN_BAD_PACKAGES:
                out.append(line)
                continue
            if replacement:
                out.append(replacement)
                if replacement.lower() != line.strip().lower():
                    changed = True
                    warnings.append(f"{path}: replaced {key} with {replacement}.")
            else:
                changed = True
                warnings.append(
                    f"{path}: removed hallucinated package {key} "
                    "(use the standard library instead)."
                )
        if changed:
            _set_content(entry, "\n".join(out) + ("\n" if out else ""))
    return warnings


def repair_requirements(text: str) -> Tuple[str, List[str]]:
    """Return repaired text and the warnings that should be shown to users."""
    warnings = check_requirements(text)
    if not warnings:
        return text, []
    lines = (text or "").splitlines()
    pair = _flask_pair(text)
    repaired: List[str] = []
    werkzeug_seen = False
    for line in lines:
        if _WERKZEUG_LINE.match(line):
            werkzeug_seen = True
            if pair is not None and pair <= (2, 1):
                repaired.append("Werkzeug>=2.0,<3")
                continue
        # BUG.116: source psycopg2 / stale binary pins -> current binary.
        if re.match(r"\s*psycopg2(?![-\w])", line, re.IGNORECASE) or (
            re.match(r"\s*psycopg2-binary\s*==", line, re.IGNORECASE)
            and _stale_psycopg2_binary(line)
        ):
            repaired.append("psycopg2-binary>=2.9.9")
            continue
        repaired.append(line)
    if pair is not None and pair <= (2, 1) and not werkzeug_seen:
        repaired.append("Werkzeug>=2.0,<3")
    return "\n".join(repaired) + "\n", warnings
