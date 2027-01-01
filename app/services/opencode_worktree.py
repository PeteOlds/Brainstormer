"""Native OpenCode worktree execution for BUILD_CODE (REQ.153).

Runs an agentic OpenCode session inside an isolated `git worktree` of the
target build repo, then harvests its changed files back into Brainstormer's
`BuildCodeOutput` manifest contract. `build_root` is untouched until the
user confirms the write; worktree and temp directories are always removed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import structlog

from app.services.build_git import checkpoint_write, ensure_local_repo
from app.services.build_opencode_config import SCAFFOLD_FILES, add_missing_scaffold
from app.services.build_service import BuildError, resolve_target_path, server_path
from app.services.llm_backends import GenerationResult

logger = structlog.get_logger()

from app.schemas.ollama_schemas import BUILD_MAX_FILE_CHARS

# BUG.198: harvested files must obey the same cap as BuildFile.content so
# a worktree preview is never rejected at Write files.
MAX_HARVEST_FILE_CHARS = BUILD_MAX_FILE_CHARS
MAX_HARVEST_FILES = 25
DEFAULT_WORKTREE_PROMPT_CHARS = 60000


class WorktreeUnavailable(RuntimeError):
    """Conditions for worktree mode are unmet; fall back to JSON mode."""


def _config(key: str, default: Any = None) -> Any:
    from flask import current_app

    try:
        return current_app.config.get(key, default)
    except RuntimeError:
        return os.getenv(key, default)


def _bool_config(key: str, default: bool = False) -> bool:
    value = _config(key, None)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _attach_url(endpoint: str | None) -> str:
    return (endpoint or "").strip() or str(
        _config("OPENCODE_SERVER_URL", "") or ""
    ).strip()


def worktree_enabled(
    config: Any = None, attach_url: str = "", workspace: str = "sandbox"
) -> bool:
    """Worktree mode requires `workspace == "repo"` and a local run.

    Attached runs need an explicitly confirmed shared workspace
    (`OPENCODE_WORKTREE_ATTACH=1`) because RM-004 attach-mode auth and
    directory handling are not yet verified.
    """
    if not _bool_config("OPENCODE_WORKTREE_ENABLED", True):
        return False
    mode = str(
        workspace or getattr(config, "opencode_workspace", None) or "sandbox"
    ).strip()
    if mode != "repo":
        return False
    if _attach_url(getattr(config, "endpoint", None)) or attach_url:
        return _bool_config("OPENCODE_WORKTREE_ATTACH", False)
    return True


def _git(args: list[str], cwd: str) -> str:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise WorktreeUnavailable(f"git unavailable for worktree: {exc}") from exc
    if proc.returncode != 0:
        raise WorktreeUnavailable(
            (proc.stderr or proc.stdout or "git failed").strip()[:300]
        )
    # Do not strip leading spaces: `git status --porcelain` uses them.
    return (proc.stdout or "").rstrip("\n")


@contextmanager
def prepare_build_worktree(build_root: str) -> Iterator[str]:
    """Yield an isolated worktree path; always clean up, leave build_root as-is."""
    if not shutil.which("git"):
        raise WorktreeUnavailable("git is not installed on this worker")
    try:
        root = resolve_target_path(build_root)
        ensure_local_repo(root)
    except (BuildError, OSError) as exc:
        raise WorktreeUnavailable(f"build root unusable: {exc}") from exc
    try:
        _git(["rev-parse", "--verify", "HEAD"], root)
    except WorktreeUnavailable:
        if not checkpoint_write(root, os.path.basename(root), 0):
            raise WorktreeUnavailable("could not create a baseline commit for worktree")

    tmp = tempfile.mkdtemp(prefix="brainstormer-wt-")
    wt = os.path.join(tmp, "wt")
    try:
        _git(["worktree", "add", "--detach", wt, "HEAD"], root)
        # REQ.149 guardrails inside the worktree only (never touch build_root).
        scaffold: list[dict] = []
        add_missing_scaffold(scaffold)
        existing = set()
        for dirpath, dirnames, filenames in os.walk(wt):
            dirnames[:] = [
                d for d in dirnames if d not in (".git", ".venv", "node_modules")
            ]
            for name in filenames:
                existing.add(
                    os.path.relpath(os.path.join(dirpath, name), wt).replace(
                        os.sep, "/"
                    )
                )
        for entry in scaffold:
            if entry["path"] not in existing:
                dest = os.path.join(wt, entry["path"])
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "w", encoding="utf-8") as fh:
                    fh.write(entry["content"])
        if "AGENTS.md" not in existing:
            from app.services.build_agents import render_agents_md

            with open(os.path.join(wt, "AGENTS.md"), "w", encoding="utf-8") as fh:
                fh.write(render_agents_md([], os.path.basename(root)))
        yield wt
    finally:
        try:
            _git(["worktree", "remove", "--force", wt], root)
        except WorktreeUnavailable:
            shutil.rmtree(wt, ignore_errors=True)
        try:
            _git(["worktree", "prune"], root)
        except WorktreeUnavailable:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def harvest_worktree(worktree: str) -> list[dict]:
    """Return changed non-ignored files from `git status --porcelain`."""
    status = _git(["status", "--porcelain", "--untracked-files=all"], worktree)
    files: list[dict] = []
    for line in status.splitlines():
        if len(line) < 4:
            continue
        code, rel = line[:2], line[3:].strip()
        rel = rel.strip('"').replace("\\", "/")
        if "D" in code or "R" in code:
            continue
        if rel.startswith(".git/") or rel.startswith(".opencode/worktrees/"):
            continue
        full = os.path.join(worktree, rel)
        if not os.path.isfile(full):
            continue
        try:
            if os.path.getsize(full) > MAX_HARVEST_FILE_CHARS:
                raise WorktreeUnavailable(
                    f"Worktree file '{rel}' exceeds the {MAX_HARVEST_FILE_CHARS}-"
                    "character per-file limit; split or shrink it."
                )
            with open(full, "r", encoding="utf-8", errors="replace") as fh:
                content = fh.read()
        except OSError as exc:
            logger.warning("worktree_harvest_read_failed", path=rel, error=str(exc))
            continue
        # Server-authored REQ.149 scaffold added by prepare_build_worktree is
        # not an agent edit and must not be harvested back into the manifest.
        if rel in SCAFFOLD_FILES and content == SCAFFOLD_FILES[rel]:
            continue
        if rel == "AGENTS.md" and content.startswith(
            "# AGENTS.md\n\nGenerated by Brainstormer"
        ):
            continue
        if content:
            files.append({"path": rel, "content": content})
            if len(files) >= MAX_HARVEST_FILES:
                break
    return files


def harvest_deletions(worktree: str) -> list[str]:
    """BUG.198: return repo-relative paths deleted in the worktree."""
    status = _git(["status", "--porcelain", "--untracked-files=all"], worktree)
    deleted: list[str] = []
    for line in status.splitlines():
        if len(line) < 4:
            continue
        code, rel = line[:2], line[3:].strip()
        if "D" not in code:
            continue
        rel = rel.strip('"').replace("\\", "/")
        if rel.startswith(".git/") or rel.startswith(".opencode/worktrees/"):
            continue
        if rel in SCAFFOLD_FILES or rel == "AGENTS.md":
            continue
        deleted.append(rel)
    return sorted(set(deleted))


_ESSENTIAL_HEADERS = (
    "USER REQUIREMENTS",
    "Design contract",
    "audit feedback",
    "Generated tests",
)


def _budget_prompt(text: str, limit: int) -> tuple[str, list[str]]:
    """Drop low-priority sections before truncating essential contract text."""
    if len(text) <= limit:
        return text, []
    blocks = text.split("\n\n")
    essential = [
        b for b in blocks if any(h.lower() in b.lower() for h in _ESSENTIAL_HEADERS)
    ]
    droppable = [b for b in blocks if b not in essential]
    dropped: list[str] = []
    kept = list(blocks)
    for block in droppable:
        if sum(len(b) + 2 for b in kept) <= limit:
            break
        kept.remove(block)
        dropped.append(block.splitlines()[0][:80] if block.strip() else "blank")
    result = "\n\n".join(kept)
    if len(result) > limit:
        # Last resort: trim non-essential blocks, then the tail with a marker.
        marker = "\n\n[...prompt truncated; requirements and contract kept...]"
        result = result[: max(0, limit - len(marker))].rstrip() + marker
        dropped.append("prompt tail")
    return result, dropped


def worktree_prompt(prompt_text: str, *, max_chars: int | None = None) -> str:
    """Wrap the single-shot JSON prompt as a role-separated agentic slice."""
    limit = int(
        max_chars or _config("WORKTREE_MAX_PROMPT_CHARS", DEFAULT_WORKTREE_PROMPT_CHARS)
    )
    body, dropped = _budget_prompt(prompt_text, max(0, limit - 1200))
    if dropped:
        logger.warning("worktree_prompt_trimmed", dropped=dropped, limit=limit)
    return (
        "Work only inside this isolated git worktree. Follow AGENTS.md and "
        "opencode.json (read-only @explorer and @reviewer subagents).\n"
        "1. Use @explorer to map the existing routes and imports you need.\n"
        "2. Implement the Design Contract slice from the supporting material "
        "below. Change only the files in the slice plan or required by an "
        "import; keep working routes and screens intact.\n"
        "3. Run the derived fast test command if available.\n"
        "4. Use @reviewer on `git diff` and fix any blocking findings.\n"
        "5. Return a short summary of what you changed. The harness harvests "
        "the changed files from the worktree — do not emit a JSON manifest.\n\n" + body
    )


def opencode_worktree_generate(
    model: str,
    prompt_text: str,
    system: str | None,
    options: dict | None,
    timeout: float,
    build_root: str,
    *,
    config: Any = None,
    endpoint: str | None = None,
) -> GenerationResult:
    """Run OpenCode in an isolated worktree and harvest a BuildCodeOutput JSON."""
    import time as _time

    from app.schemas.ollama_schemas import BuildCodeOutput
    from app.services.llm_backends import ProviderError
    from app.services.opencode_backend import (
        _attach_url,
        _binary,
        _clean_env,
        _compose_message,
        _kill_group,
        _parse_events,
    )

    attach = bool(_config("OPENCODE_WORKTREE_ATTACH", False)) or bool(endpoint)
    attach_url = _attach_url(endpoint) if attach else None
    if attach and not attach_url:
        raise WorktreeUnavailable(
            "Attached OpenCode worktree mode needs a reachable OpenCode server "
            "endpoint. Set OPENCODE_SERVER_URL or check the instance endpoint."
        )

    binary = _binary()
    resolved = shutil.which(binary)
    if resolved is None and os.path.isabs(binary) and os.path.exists(binary):
        resolved = binary
    if not resolved:
        raise WorktreeUnavailable(f"OpenCode binary '{binary}' not found")
    env = _clean_env()
    for forbidden in ("SECRET_KEY", "FERNET_KEY", "DATABASE_URL"):
        env.pop(forbidden, None)
    started = _time.monotonic()
    with prepare_build_worktree(build_root) as wt:
        argv = [
            resolved,
            "run",
            "--format",
            "json",
            "--model",
            model,
            *(["--server", attach_url] if attach_url else []),
            _compose_message(worktree_prompt(prompt_text), system),
        ]
        try:
            proc = subprocess.Popen(
                argv,
                cwd=wt,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            raise WorktreeUnavailable(f"OpenCode binary could not run: {exc}") from exc
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _kill_group(proc)
            raise ProviderError(
                f"OpenCode worktree run timed out after {timeout:.0f}s.", retryable=True
            ) from exc
        text, prompt_tokens, completion_tokens, cost_cents = _parse_events(stdout or "")
        if proc.returncode != 0 and not text:
            detail = (stderr or stdout or "").strip().splitlines()
            raise ProviderError(
                f"OpenCode worktree run failed: {detail[0][:200] if detail else 'unknown'}",
                retryable=True,
            )
        harvested = harvest_worktree(wt)
        deletions = harvest_deletions(wt)
        if not harvested and not deletions:
            raise WorktreeUnavailable("worktree run produced no changed files")
        summary = " ".join(text.split())[:600] or (
            f"Agentic worktree build of {os.path.basename(build_root)}."
        )
        if len(summary) < 20:
            summary += " — role-separated worktree slice."
        manifest = BuildCodeOutput.model_validate(
            {
                "summary": summary,
                "files": [
                    {"path": f["path"], "content": f["content"]} for f in harvested
                ],
                "deleted_paths": deletions,
                "tests": [],
                "target_path": server_path(build_root),
            }
        )
        logger.info(
            "opencode_worktree_ok",
            files=len(harvested),
            seconds=round(_time.monotonic() - started, 1),
        )
        return GenerationResult(
            text=manifest.model_dump_json(),
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_cents=cost_cents,
        )
