"""Deterministic bootability checks for generated app manifests.

REQ.146: each incident in the IDEA-9419/3638/5799 batch was a mechanical
gap between what a manifest promised and what the derived start command or
verification could actually run. Keep those checks in plain Python so a
model cannot paper over them with plausible prose.
"""

import ast
import json
import os
import re
import shutil
import subprocess
import sys

_APP_FLAG_RE = re.compile(r"--app\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)")
_SCRIPT_RE = re.compile(r"(?:^|\s)(?:[^\s/]*python3?(?:\.\d+)?)\s+([^\s]+\.py)")
_MODULE_RUN_RE = re.compile(r"(?:^|\s)-m\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)")
_ASGI_RE = re.compile(r"\b([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*):[A-Za-z_]\w*")


def start_command_context(start_command: str) -> tuple[str, bool]:
    """Return ``(package_dir, module_form)`` implied by a start command.

    ``flask --app src.app run`` resolves modules from the repo root with
    ``src`` as a package, so ``from models import ...`` in ``src/app.py``
    fails. ``python src/app.py`` puts ``src`` itself on ``sys.path``, so
    the same import works.
    """
    cmd = str(start_command or "")
    app = _APP_FLAG_RE.search(cmd)
    if app:
        parts = app.group(1).split(".")
        return ("/".join(parts[:-1]), True) if len(parts) > 1 else ("", True)
    module = _MODULE_RUN_RE.search(cmd)
    if module:
        parts = module.group(1).split(".")
        return ("/".join(parts[:-1]), True) if len(parts) > 1 else ("", True)
    asgi = _ASGI_RE.search(cmd)
    if asgi:
        parts = asgi.group(1).split(".")
        return ("/".join(parts[:-1]), True) if len(parts) > 1 else ("", True)
    script = _SCRIPT_RE.search(cmd)
    if script:
        return (os.path.dirname(script.group(1).replace("\\", "/")).strip("/"), False)
    return ("", False)


def _local_modules(files: list) -> dict[str, str]:
    """Map dotted module names of manifest files to their paths."""
    modules: dict[str, str] = {}
    for entry in files or []:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or "").replace("\\", "/")
        if not path.endswith(".py"):
            continue
        parts = path.split("/")
        if parts[-1] == "__init__.py":
            modules[".".join(parts[:-1])] = path
        else:
            modules[".".join(parts)[:-3]] = path
    return modules


def module_entry_import_problems(files: list, start_command: str) -> list[str]:
    """Report local imports that will not resolve under ``start_command``.

    Only checks imports of modules supplied by the same manifest (existing
    repo modules are exempt on confirm-write). Returns plain ``path:line``
    messages suitable for lint feedback and write reports.
    """
    package, module_form = start_command_context(start_command)
    if not module_form or not package:
        return []
    modules = _local_modules(files)
    package_dir = package.replace(".", "/")
    siblings = {
        name.split("/")[-1][:-3]
        for name in modules.values()
        if name.startswith(package_dir + "/")
        and "/" not in name[len(package_dir) + 1 :]
        and not name.endswith("__init__.py")
    }
    problems: list[str] = []
    for entry in files or []:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path") or "").replace("\\", "/")
        content = str(entry.get("content") or "")
        if not path.endswith(".py") or not path.startswith(package_dir + "/"):
            continue
        try:
            tree = ast.parse(content, filename=path)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.level:
                    continue
                base = node.module or ""
                root = base.split(".", 1)[0]
                if root in siblings:
                    problems.append(
                        f"{path}:{node.lineno}: 'from {base} import ...' will not "
                        f"resolve under '{start_command.strip()}'; use a relative "
                        f"or '{package}.{base}' import"
                    )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0]
                    if root in siblings:
                        problems.append(
                            f"{path}:{node.lineno}: 'import {alias.name}' will not "
                            f"resolve under '{start_command.strip()}'; use a "
                            f"relative or '{package}.{alias.name}' import"
                        )
    return problems


def frontend_source_dir(workdir: str | None) -> tuple[str, str] | None:
    """Return ``(absolute_dir, relative_label)`` for a JS app with a build."""
    base = str(workdir or "")
    if not base or not os.path.isdir(base):
        return None
    for rel in ("frontend", "web", "."):
        candidate = os.path.join(base, rel)
        pkg = os.path.join(candidate, "package.json")
        if not os.path.isfile(pkg):
            continue
        try:
            with open(pkg, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        scripts = data.get("scripts") if isinstance(data, dict) else None
        if isinstance(scripts, dict) and "build" in scripts:
            return candidate, rel.rstrip("/") or "."
    return None


def frontend_bundle_ready(workdir: str | None) -> bool:
    """True when a built HTML bundle exists for the generated frontend."""
    source = frontend_source_dir(workdir)
    if source is None:
        return False
    folder, _ = source
    for out in ("dist", "build", "out"):
        index = os.path.join(folder, out, "index.html")
        try:
            with open(index, encoding="utf-8", errors="replace") as fh:
                head = fh.read(2048).lower()
        except OSError:
            continue
        if "<html" in head or "<!doctype" in head:
            return True
    return False


def ensure_frontend_built(workdir: str | None, timeout: int = 300) -> tuple[bool, str]:
    """Build a generated JS frontend when Node is available.

    Returns ``(ok, note)``. When Node is absent, the note names the exact
    command and folder so the user is never left with a vague "no screen".
    """
    source = frontend_source_dir(workdir)
    if source is None or frontend_bundle_ready(workdir):
        return True, ""
    folder, label = source
    if not (shutil.which("node") and shutil.which("npm")):
        return (
            False,
            f"frontend bundle is missing — run 'npm install && npm run build' "
            f"in '{label}' on a host with Node, then Re-verify",
        )
    for args in (["npm", "install"], ["npm", "run", "build"]):
        try:
            proc = subprocess.run(
                args,
                cwd=folder,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"frontend build failed: {exc}"
        if proc.returncode != 0:
            tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-400:]
            return False, f"frontend build failed ({' '.join(args)}): {tail}"
    if not frontend_bundle_ready(workdir):
        return (
            False,
            f"frontend build completed but no index.html was produced in '{label}'",
        )
    return True, f"built frontend bundle in '{label}'"
