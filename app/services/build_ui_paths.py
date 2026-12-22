"""Designed screen paths for a written build (REQ.145).

Verification and smoke checks used to treat any 200 on ``/`` as proof that
the designed screen worked. A missing route (or the generic upload page
injected by Brainstormer) made that check pass while users saw the wrong
page. This module derives the GET paths the *runnable* app actually uses
to render UI, so callers can probe those paths instead.
"""

import ast
import os
from typing import Any

from app.services.build_manifest_checks import (
    _entry_path,
    _local_graph,
    design_requires_ui,
)

MAX_SCREEN_PATHS = 6


def _field(entry: Any, key: str) -> str:
    if isinstance(entry, dict):
        return str(entry.get(key) or "")
    return str(getattr(entry, key, "") or "")


def _route_path(decorator: ast.expr) -> str | None:
    """First string argument of a route/get decorator, if present."""
    if not isinstance(decorator, ast.Call):
        return None
    func = decorator.func
    name = ""
    if isinstance(func, ast.Attribute):
        name = str(func.attr).lower()
    elif isinstance(func, ast.Name):
        name = str(func.id).lower()
    if name not in {"route", "get"}:
        return None
    for arg in decorator.args[:1]:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value
    return None


def _calls_render_template(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name) and func.id in {
                "render_template",
                "render_template_string",
            }:
                return True
            if isinstance(func, ast.Attribute) and func.attr in {
                "render_template",
                "render_template_string",
            }:
                return True
    return False


def _renders_ui(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name) and func.id in {
                "render_template",
                "render_template_string",
            }:
                return True
            if isinstance(func, ast.Attribute) and func.attr in {
                "render_template",
                "render_template_string",
            }:
                return True
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            low = child.value.lower()
            if "<html" in low or "<!doctype" in low or "<h1" in low:
                return True
    return False


def designed_ui_paths(
    files: list, design: dict | None = None, workdir: str | None = None
) -> list[str]:
    """GET paths that render designed UI in the entry app's import graph.

    API-only designs (and designs with no typed screen specs) return an
    empty list — liveness checks remain sufficient for them. Dynamic
    paths and the Brainstormer upload stub are ignored; the manifest lint
    already requires a reachable ``/`` for screen designs.
    """
    if not design_requires_ui(design):
        return []
    # BUG.183: built bundles are deliberately excluded from repo snapshots
    # (`dist`/`build` are skipped), so check the workdir directly as well.
    if workdir:
        for relative in (
            "frontend/dist/index.html",
            "dist/index.html",
            "build/index.html",
            "out/index.html",
        ):
            candidate = os.path.join(workdir, relative)
            try:
                with open(candidate, encoding="utf-8", errors="replace") as fh:
                    head = fh.read(2048).lower()
            except OSError:
                continue
            if "<html" in head or "<!doctype" in head:
                return ["/"]
    entry = _entry_path(files)
    if entry is None:
        return []
    reachable = set(_local_graph(entry, files))
    candidates = [
        entry_file
        for entry_file in files or []
        if _field(entry_file, "path") == entry
        or _field(entry_file, "content") in reachable
    ]
    paths: list[str] = []
    for entry_file in candidates:
        content = _field(entry_file, "content")
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            # Brainstormer's injected home/upload stubs are not designed
            # screens even though they contain HTML. A model may reuse the
            # function name but render a real template — keep that route.
            if node.name.startswith("_brainstormer_") and not _calls_render_template(
                node
            ):
                continue
            if not _renders_ui(node):
                continue
            for decorator in node.decorator_list:
                path = _route_path(decorator)
                if not path or not path.startswith("/"):
                    continue
                if "<" in path or "{" in path or path == "/upload":
                    continue
                if path not in paths:
                    paths.append(path)
                if len(paths) >= MAX_SCREEN_PATHS:
                    return paths
    if paths:
        return paths
    # BUG.182: a JS frontend is served from a built bundle, not from a
    # Python render_template call. Once `dist/index.html` exists, `/` is
    # the designed screen even though the entry route merely serves files.
    for entry_file in files or []:
        path = _field(entry_file, "path").replace("\\", "/")
        parts = path.lower().split("/")
        if not path.lower().endswith("index.html"):
            continue
        if not any(part in {"dist", "build", "out"} for part in parts[:-1]):
            continue
        content = _field(entry_file, "content").lower()
        if "<html" in content or "<!doctype" in content:
            return ["/"]
    return paths


def screen_probe_urls(base_url: str, paths: list[str]) -> list[str]:
    """Join a base app URL with designed paths for HTTP probes."""
    root = str(base_url or "").rstrip("/")
    return [f"{root}{path}" for path in paths]
