"""Code-build file writes: confinement, manifest application, cleanup.

Every path a BUILD_CODE run touches must resolve under one of the
``OPENCODE_BUILD_ROOTS`` directories (os.pathsep-separated, worker-side).
Fail closed: empty roots mean no target can be registered and no file is
written. Symlinks are resolved before the prefix check so ``..`` games
and link escapes are refused, not just normalized.
"""

import os
import re
import socket
from collections.abc import Iterable
from typing import Any

import structlog

logger = structlog.get_logger()


class BuildError(Exception):
    """Unsafe or impossible build target/file. Never raised to Celery."""


def build_roots() -> list:
    """Configured build roots, resolved. Empty when unconfigured."""

    def _config(key: str, default=None):
        from flask import current_app

        try:
            return current_app.config.get(key, default)
        except RuntimeError:
            return os.getenv(key, default)

    raw = _config("OPENCODE_BUILD_ROOTS", "") or ""
    roots = []
    for part in raw.split(os.pathsep):
        part = (part or "").strip()
        if not part:
            continue
        try:
            resolved = os.path.realpath(os.path.abspath(part))
        except OSError:
            continue
        roots.append(resolved)
    return roots


def server_build_roots() -> list:
    """Host-side twins of build_roots(), same order, unresolved.

    Users paste run commands into a shell on the host, where container
    paths like /app/... do not exist. Unset entries (or a shorter list)
    leave those roots untranslated; never raises.
    """

    def _config(key: str, default=None):
        from flask import current_app

        try:
            return current_app.config.get(key, default)
        except RuntimeError:
            return os.getenv(key, default)

    raw = _config("OPENCODE_SERVER_BUILD_ROOTS", "") or ""
    return [
        os.path.normpath(part)
        for part in ((p or "").strip() for p in raw.split(os.pathsep))
        if part
    ]


def server_path(container_path: str) -> str:
    """Translate a worker-visible path to the host path for pasted commands.

    Longest-prefix match of build_roots() against the host twins; returns
    the input unchanged when nothing matches (fail open: a container path
    the user can ask about beats a mangled one).
    """
    cand = (container_path or "").strip()
    if not cand:
        return cand
    norm = os.path.normpath(cand)
    croots = build_roots()
    sroots = server_build_roots()
    best = None
    for croot, sroot in zip(croots, sroots):
        if not sroot:
            continue
        if norm == croot or norm.startswith(croot + os.sep):
            if best is None or len(croot) > len(best[0]):
                best = (croot, sroot)
    if best is None:
        return cand
    croot, sroot = best
    rest = norm[len(croot) :].lstrip(os.sep)
    return sroot if not rest else sroot + os.sep + rest


def container_path(host_path: str) -> str:
    """Inverse of server_path: host path back to the worker-visible path.

    Supervised processes run inside worker containers, where host paths
    like /mnt/... do not exist — everything the runner touches (cwd,
    venv, log files) must go through this. Same longest-prefix rule,
    same fail-open passthrough.
    """
    cand = (host_path or "").strip()
    if not cand:
        return cand
    norm = os.path.normpath(cand)
    croots = build_roots()
    sroots = server_build_roots()
    best = None
    for croot, sroot in zip(croots, sroots):
        if not sroot:
            continue
        if norm == sroot or norm.startswith(sroot + os.sep):
            if best is None or len(sroot) > len(best[0]):
                best = (sroot, croot)
    if best is None:
        return cand
    sroot, croot = best
    rest = norm[len(sroot) :].lstrip(os.sep)
    return croot if not rest else croot + os.sep + rest


def _confine(resolved: str, roots: list) -> str:
    for root in roots:
        if resolved == root or resolved.startswith(root + os.sep):
            return resolved
    raise BuildError(
        "Path is outside the configured build roots "
        f"({', '.join(roots) if roots else 'none configured'})."
    )


def resolve_target_path(path: str) -> str:
    """Validate a candidate target root. Returns the resolved path."""
    candidate = (path or "").strip()
    if not candidate:
        raise BuildError("Build target path is required.")
    if not os.path.isabs(candidate):
        raise BuildError("Build target path must be absolute.")
    try:
        resolved = os.path.realpath(os.path.abspath(candidate))
    except OSError as exc:
        raise BuildError(f"Build target path is unusable: {exc}") from exc
    _confine(resolved, build_roots())
    if not os.path.isdir(resolved):
        raise BuildError("Build target path is not an existing directory.")
    return resolved


def resolve_target(target: Any) -> str:
    """Re-validate a registered target at write time (roots may change)."""
    return resolve_target_path(target.path)


def ensure_target_path(path: str) -> str:
    """Validate a candidate root and create it (registration time).

    Confinement is checked before anything is created, so a bad path can
    never mkdir outside the roots. Re-checks directory-ness afterwards.
    """
    candidate = (path or "").strip()
    if not candidate:
        raise BuildError("Build target path is required.")
    if not os.path.isabs(candidate):
        raise BuildError("Build target path must be absolute.")
    roots = build_roots()
    try:
        resolved = os.path.realpath(os.path.abspath(candidate))
    except OSError as exc:
        raise BuildError(f"Build target path is unusable: {exc}") from exc
    _confine(resolved, roots)
    existed = os.path.isdir(resolved)
    chain = []
    if not existed:
        # Remember every level makedirs is about to create: a nested
        # path leaves several root-owned dirs behind, not just the leaf.
        probe = resolved
        while not os.path.isdir(probe):
            chain.append(probe)
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
    try:
        os.makedirs(resolved, exist_ok=True)
    except OSError as exc:
        raise BuildError(f"Build target path cannot be created: {exc}") from exc
    if chain:
        # Registration runs as root while task workers run as the app
        # user: root-owned target dirs fail every later file write with
        # EACCES (seen live on IDEA-9603). Hand created levels to the
        # first existing ancestor's owner — never touch pre-existing
        # dirs, and never fail registration if a chown is refused.
        try:
            st = os.stat(os.path.dirname(chain[-1]))
            for level in chain:
                if os.path.isdir(level):
                    os.chown(level, st.st_uid, st.st_gid)
        except OSError as exc:
            logger.warning(
                "build_target_chown_skipped", path=resolved, error=str(exc)[:200]
            )
    if not os.path.isdir(resolved):
        raise BuildError("Build target path is not an existing directory.")
    return resolved


def join_target_path(root: str, rel_path: str) -> str:
    """Join a manifest path under root, refusing escapes."""
    cleaned = str(rel_path or "").replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.lstrip("/")
    parts = [p for p in cleaned.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise BuildError(f"Refusing unsafe file path: {rel_path!r}")
    full = os.path.realpath(os.path.join(root, *parts))
    return _confine(full, [root])


# Repo context is a prompt budget, not a backup: enough to let the model
# extend an existing app without crowding out the design document.
SNAPSHOT_MAX_FILES = 40
SNAPSHOT_MAX_CHARS = 30000
SNAPSHOT_MAX_FILE_CHARS = 12000

_SNAPSHOT_SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    ".venv-local",
    "venv",
    "env",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "target",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    "certs",
    "logs",
}

_SNAPSHOT_TEXT_SUFFIXES = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".json",
    ".md",
    ".txt",
    ".yml",
    ".yaml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".sql",
    ".sh",
    ".bash",
    ".vue",
    ".svelte",
    ".go",
    ".rs",
    ".java",
    ".rb",
    ".php",
    ".env",
}

# Extensionless files that define how a repo runs. In particular the
# Dockerfile is the strongest runtime signal and must never be filtered
# out just because it has no suffix.
_SNAPSHOT_EXTENSIONLESS = {"dockerfile", "containerfile", "procfile", "makefile"}

# Files a model must see before changing an app: how it starts, what it
# depends on, and what it says it does.
_SNAPSHOT_PRIORITY = (
    "readme.md",
    "readme.txt",
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "package-lock.json",
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
    "procfile",
    "makefile",
    "app.py",
    "main.py",
    "server.py",
    "index.html",
)


def _repo_text_candidates(base: str) -> list[tuple[str, str]]:
    """Deterministic ``(rel, full)`` list of readable text files in a build repo."""
    candidates = []
    try:
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in _SNAPSHOT_SKIP_DIRS and not d.startswith(".")
            )
            for name in sorted(filenames):
                if name.startswith("."):
                    # Keep .gitignore/.env.example style files, drop swap
                    # and editor litter.
                    if name not in (".gitignore", ".dockerignore", ".env.example"):
                        continue
                ext = os.path.splitext(name)[1].lower()
                if (
                    ext not in _SNAPSHOT_TEXT_SUFFIXES
                    and name.lower() not in _SNAPSHOT_EXTENSIONLESS
                ):
                    continue
                full = os.path.join(dirpath, name)
                try:
                    size = os.path.getsize(full)
                except OSError:
                    continue
                if size > SNAPSHOT_MAX_FILE_CHARS * 4:
                    continue
                rel = os.path.relpath(full, base).replace(os.sep, "/")
                candidates.append((rel, full))
    except OSError as exc:
        logger.warning("repo_snapshot_walk_failed", path=base, error=str(exc)[:200])
    return candidates


def existing_repo_snapshot(
    root: str,
    max_files: int = SNAPSHOT_MAX_FILES,
    max_chars: int = SNAPSHOT_MAX_CHARS,
) -> str:
    """Text snapshot of an existing build repo, for BUILD_CODE context.

    Returns '' when the root has no readable text files. Skips VCS data,
    virtualenvs, dependency trees and build output, plus binaries and
    oversized files. Deterministic ordering keeps prompts cache-friendly.
    Never raises: a context problem must not block a build.
    """
    base = (root or "").strip()
    if not base or not os.path.isdir(base):
        return ""
    candidates = _repo_text_candidates(base)
    if not candidates:
        return ""

    def _rank(item):
        rel, _full = item
        name = rel.rsplit("/", 1)[-1].lower()
        try:
            priority = _SNAPSHOT_PRIORITY.index(name)
        except ValueError:
            priority = len(_SNAPSHOT_PRIORITY)
        # Shallow files first: they are the app's entry points.
        depth = rel.count("/")
        return (priority, depth, rel)

    candidates.sort(key=_rank)
    chunks = []
    used = 0
    shown = 0
    skipped_large = 0
    for rel, full in candidates:
        if shown >= max_files or used >= max_chars:
            break
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read(SNAPSHOT_MAX_FILE_CHARS + 1)
        except OSError:
            continue
        if len(text) > SNAPSHOT_MAX_FILE_CHARS:
            text = text[:SNAPSHOT_MAX_FILE_CHARS].rstrip() + "\n… (truncated)"
            skipped_large += 1
        block = f"--- {rel} ---\n{text.rstrip()}\n"
        if used + len(block) > max_chars:
            break
        chunks.append(block)
        used += len(block)
        shown += 1
    if not chunks:
        return ""
    header = (
        "### EXISTING PROJECT FILES (the app this build extends)\n"
        "These files are already in the build repo. Preserve their working "
        "behaviour and routes. Return only the files you add or change, "
        "with their COMPLETE contents; do not drop existing features."
    )
    note = ""
    if skipped_large:
        note = (
            f"\n({skipped_large} large file(s) truncated to keep the prompt in budget.)"
        )
    return header + note + "\n\n" + "\n".join(chunks)


SCOPED_FULL_CHARS = 12000
SCOPED_MAP_CHARS = 4000
_SCOPE_PREAMBLE = (
    "Only change files listed in the slice plan or required by an import. "
    "Treat the repo map as read-only context; keep its routes intact."
)
_MAP_SYMBOL_RE = re.compile(
    r"^\s*(?:@[\w.]+\.route\([^\n]*|@[\w.]+\.(?:get|post|put|patch|delete)\([^\n]*"
    r"|class\s+\w+|def\s+\w+|(?:app|router)\.(?:get|post|put|patch|delete)\([^\n]*)",
    re.MULTILINE,
)


def scoped_repo_context(
    build_root: str,
    design: dict | None = None,
    max_full_chars: int = SCOPED_FULL_CHARS,
    max_map_chars: int = SCOPED_MAP_CHARS,
) -> str:
    """Targeted BUILD_CODE context from a Design's ``file_plan`` (REQ.150).

    Full content for files marked ``modify`` plus their 1-hop local import
    graph; a compact read-only map (path, routes, class/function names) for
    everything else. Falls back to ``existing_repo_snapshot()`` with the same
    read-only instruction when no modify plan is available.
    """
    base = (build_root or "").strip()
    if not base or not os.path.isdir(base):
        return ""
    design = design if isinstance(design, dict) else {}
    plan = design.get("file_plan") or []
    modify_paths = {
        str(item.get("path") or "").replace("\\", "/").lstrip("./").strip()
        for item in plan
        if isinstance(item, dict)
        and str(item.get("action") or "modify").strip().lower() == "modify"
        and str(item.get("path") or "").strip()
    }
    if not modify_paths:
        fallback = existing_repo_snapshot(base)
        return fallback + "\n\n" + _SCOPE_PREAMBLE if fallback else ""

    candidates = _repo_text_candidates(base)
    if not candidates:
        return ""
    contents: dict[str, str] = {}
    for rel, full in candidates:
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read(SNAPSHOT_MAX_FILE_CHARS + 1)
        except OSError:
            continue
        contents[rel] = (
            text[:SNAPSHOT_MAX_FILE_CHARS].rstrip() + "\n… (truncated)"
            if len(text) > SNAPSHOT_MAX_FILE_CHARS
            else text
        )
    files = [{"path": rel, "content": text} for rel, text in contents.items()]

    from app.services.build_manifest_checks import local_import_graph

    full_paths: list[str] = []
    for planned in sorted(modify_paths):
        if planned not in contents:
            continue
        for path in local_import_graph(planned, files, max_hops=1):
            if path not in full_paths:
                full_paths.append(path)

    sections = ["### SCOPED REPO CONTEXT (slice plan)\n" + _SCOPE_PREAMBLE]
    used = 0
    full_chunks: list[str] = []
    for rel in full_paths:
        block = f"--- {rel} ---\n{contents[rel].rstrip()}\n"
        if used + len(block) > max_full_chars and full_chunks:
            break
        if used + len(block) > max_full_chars:
            block = block[: max_full_chars - used].rstrip() + "\n… (truncated)"
        full_chunks.append(block)
        used += len(block)
    if full_chunks:
        sections.append(
            "#### Planned files and direct imports\n" + "\n".join(full_chunks)
        )

    map_lines = []
    for rel, text in contents.items():
        if rel in full_paths:
            continue
        symbols = [
            " ".join(line.split())[:140] for line in _MAP_SYMBOL_RE.findall(text)
        ][:6]
        map_lines.append("- " + rel + (": " + " | ".join(symbols) if symbols else ""))
    map_text = "\n".join(map_lines)
    if map_text:
        if len(map_text) > max_map_chars:
            map_text = map_text[:max_map_chars].rstrip() + "\n… (map truncated)"
        sections.append("#### COMPACT REPO MAP (read-only context)\n" + map_text)
    return "\n\n".join(sections)


def repo_map_context(build_root: str, max_chars: int = 4000) -> str:
    """Compact read-only map of an existing build repo, for DESIGN_DOC.

    Shows layout, route decorators and top-level symbols so a child idea can
    plan against the repo it will actually write into, without flooding the
    design prompt with full file contents.
    """
    base = (build_root or "").strip()
    if not base or not os.path.isdir(base):
        return ""
    lines = []
    for rel, full in _repo_text_candidates(base):
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read(SNAPSHOT_MAX_FILE_CHARS)
        except OSError:
            continue
        symbols = [
            " ".join(line.split())[:140] for line in _MAP_SYMBOL_RE.findall(text)
        ][:8]
        lines.append("- " + rel + (": " + " | ".join(symbols) if symbols else ""))
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n… (repo map truncated)"
    return text


def existing_repo_files(
    root: str,
    max_files: int = SNAPSHOT_MAX_FILES,
    max_chars: int = SNAPSHOT_MAX_CHARS,
) -> list:
    """Structured twin of ``existing_repo_snapshot``: paths plus contents.

    The build preview is often incremental (only the files the model
    changed), so runtime and runbook derivation must also see the repo it
    is extending. Returns ``[{"path": rel, "content": text}]`` in the same
    deterministic order as the prompt snapshot. Never raises.
    """
    base = (root or "").strip()
    if not base or not os.path.isdir(base):
        return []
    candidates = []
    try:
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in _SNAPSHOT_SKIP_DIRS and not d.startswith(".")
            )
            for name in sorted(filenames):
                if name.startswith("."):
                    if name not in (".gitignore", ".dockerignore", ".env.example"):
                        continue
                ext = os.path.splitext(name)[1].lower()
                if (
                    ext not in _SNAPSHOT_TEXT_SUFFIXES
                    and name.lower() not in _SNAPSHOT_EXTENSIONLESS
                ):
                    continue
                full = os.path.join(dirpath, name)
                try:
                    size = os.path.getsize(full)
                except OSError:
                    continue
                if size > SNAPSHOT_MAX_FILE_CHARS * 4:
                    continue
                rel = os.path.relpath(full, base).replace(os.sep, "/")
                candidates.append((rel, full))
    except OSError as exc:
        logger.warning("repo_files_walk_failed", path=base, error=str(exc)[:200])
        return []

    def _rank(item):
        rel, _full = item
        name = rel.rsplit("/", 1)[-1].lower()
        try:
            priority = _SNAPSHOT_PRIORITY.index(name)
        except ValueError:
            priority = len(_SNAPSHOT_PRIORITY)
        depth = rel.count("/")
        return (priority, depth, rel)

    candidates.sort(key=_rank)
    out = []
    used = 0
    for rel, full in candidates:
        if len(out) >= max_files or used >= max_chars:
            break
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read(SNAPSHOT_MAX_FILE_CHARS + 1)
        except OSError:
            continue
        if len(text) > SNAPSHOT_MAX_FILE_CHARS:
            text = text[:SNAPSHOT_MAX_FILE_CHARS].rstrip() + "\n… (truncated)"
        if used + len(text) > max_chars:
            break
        out.append({"path": rel, "content": text})
        used += len(text)
    return out


def write_manifest(root: str, files: list) -> tuple[list, list]:
    """Write manifest files under root. Returns (written, skipped).

    ``written`` is ``[{path, bytes}]`` (repo-relative paths); ``skipped``
    is ``[{path, reason}]``. Raises BuildError on the first refusal (I/O
    errors included) after removing anything already written, so a failed
    build never leaves a half-written tree behind.
    """
    written_paths: list = []
    written: list = []
    skipped: list = []
    try:
        for entry in files or []:
            rel = entry.get("path") if isinstance(entry, dict) else None
            content = entry.get("content") if isinstance(entry, dict) else None
            if not rel or content is None:
                skipped.append({"path": str(rel), "reason": "empty entry"})
                continue
            full = join_target_path(root, rel)
            parent = os.path.dirname(full)
            os.makedirs(parent, exist_ok=True)
            with open(full, "w", encoding="utf-8") as fh:
                fh.write(content)
            written_paths.append(full)
            written.append(
                {
                    "path": os.path.relpath(full, root),
                    "bytes": len(content.encode("utf-8")),
                }
            )
    except BuildError:
        for path in written_paths:
            try:
                os.remove(path)
            except OSError:
                pass
        raise
    except OSError as exc:
        for path in written_paths:
            try:
                os.remove(path)
            except OSError:
                pass
        raise BuildError(f"Write failed, partial files removed: {exc}") from exc
    return written, skipped


def port_in_use(port: int) -> bool:
    """True when something on this host already holds ``port``.

    Workers run on the host network, so a bind test here reflects the
    machine the built app will run on. Both checks matter: connect_ex
    catches listeners, bind catches reservations that are not (yet)
    accepting. The probe bind sets SO_REUSEADDR so a just-stopped
    server's lingering TIME_WAIT sockets do not read as busy — a real
    listener still fails the bind, and servers (uvicorn included) set
    the same option, so the verdict matches what a fresh start can do.
    """
    try:
        port = int(port)
    except (TypeError, ValueError):
        return False
    if not 1 <= port <= 65535:
        return False
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.settimeout(0.5)
    try:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            return True
    except OSError:
        pass
    finally:
        probe.close()
    binder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        binder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Bind all interfaces so sibling containers can reach the app.
        binder.bind(("0.0.0.0", port))  # nosec B104
    except OSError:
        return True
    finally:
        binder.close()
    return False


def app_source_port(text: str) -> int | None:
    """Port an app source hard-codes (Flask/FastAPI/uvicorn forms)."""
    import re

    for pattern in (
        r"\.run\([^)]*?\bport\s*=\s*(\d+)",
        r"\bfastapi\s+run\b[^\n]*?--port\s+(\d+)",
        r"\.listen\(\s*(\d+)",
        r"\bport\s*=\s*(\d+)",
    ):
        match = re.search(pattern, text or "", re.I | re.S)
        if match:
            return int(match.group(1))
    return None


def argv_port(argv: list[str]) -> int | None:
    """Port an explicit `--port N` / `--port=N` start argument gives."""
    import re

    for index, arg in enumerate(argv or []):
        if not isinstance(arg, str):
            continue
        if arg in ("--port", "-p") and index + 1 < len(argv):
            try:
                return int(argv[index + 1])
            except (TypeError, ValueError):
                continue
        match = re.match(r"--port=(\d+)$", arg)
        if match:
            return int(match.group(1))
    return None


def claimed_ports(exclude_idea_id: object = None) -> set[int]:
    """Host ports already assigned to other written builds or managed apps.

    A live bind probe cannot see apps that are stopped when a new build is
    written, so every build used to keep the default port (5000/8000) and
    later starts collided. Include stored build/app ports so each new app
    gets a distinct port even while the others are not running.
    """
    ports: set[int] = set()
    try:
        from app.models import ManagedApp, SecondaryActionResult

        rows = SecondaryActionResult.query.filter_by(
            action_type="BUILD_CODE", is_current=True
        ).all()
        for row in rows:
            if exclude_idea_id is not None and str(row.idea_id) == str(exclude_idea_id):
                continue
            data = row.result_data or {}
            if not data.get("written"):
                continue
            for key in ("port", "frontend_port"):
                raw_port = data.get(key)
                try:
                    port = (
                        int(raw_port)
                        if isinstance(raw_port, (int, str)) and raw_port
                        else None
                    )
                except (TypeError, ValueError):
                    port = None
                if port and 1 <= port <= 65535:
                    ports.add(port)
        apps = ManagedApp.query.all()
        for app_row in apps:
            if exclude_idea_id is not None and str(app_row.idea_id) == str(
                exclude_idea_id
            ):
                continue
            try:
                port = int(app_row.port) if app_row.port else None
            except (TypeError, ValueError):
                port = None
            if port and 1 <= port <= 65535:
                ports.add(port)
    except Exception:
        # Registry lookup is best-effort; live probing still protects starts.
        pass
    return ports


def allocate_port(
    preferred: int, max_tries: int = 25, avoid: Iterable[int] | None = None
) -> tuple[int, bool]:
    """Return a free port, preferring ``preferred``.

    Scans upward (skipping privileged ports) and returns
    ``(port, changed)``. ``avoid`` lists extra ports already assigned to
    other apps that must be treated as busy even when nothing is listening
    on them yet. Never raises: if the whole range is busy the preferred
    port comes back and the caller records the conflict.
    """
    try:
        base = int(preferred)
    except (TypeError, ValueError):
        return 8000, True
    if base < 1024:
        base = 8080
    if base > 65535:
        base = 8080
    reserved: set[int] = set()
    for value in avoid or ():
        try:
            reserved.add(int(value))
        except (TypeError, ValueError):
            continue

    def _free(candidate: int) -> bool:
        return candidate not in reserved and not port_in_use(candidate)

    if _free(base):
        return base, False
    for candidate in range(base + 1, min(base + max_tries, 65535) + 1):
        if candidate < 1024:
            continue
        if _free(candidate):
            return candidate, True
    return base, True
