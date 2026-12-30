"""Local Git checkpoints for generated build repos (REQ.152).

Every confirmed write gets a local commit; healthy verification tags that
commit ``verified-vN``; a failed child or an explicit user rollback restores
the last verified tree. Checkpoints stay strictly local — no remote is ever
configured and GitHub pushes remain a deliberate Scale/release action
(BUG.189). Git failures degrade to warnings rather than failing a build.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Iterable

import structlog

from app.services.build_service import BuildError, resolve_target_path

logger = structlog.get_logger()

_VERIFIED_TAG = re.compile(r"^verified-v(\d+)$")


class BuildGitError(RuntimeError):
    """A local git checkpoint command failed or git is unavailable."""


def _run(args: Iterable[str], root: str) -> str:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise BuildGitError("git is not installed on this worker.") from exc
    except subprocess.TimeoutExpired as exc:
        raise BuildGitError("git took too long on this build repo.") from exc
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "git failed").strip()
        raise BuildGitError(err[:300])
    return (proc.stdout or "").strip()


def ensure_local_repo(build_root: str) -> bool:
    """Initialise a local git repo when absent; no-op when .git exists."""
    root = resolve_target_path(build_root)
    if os.path.isdir(os.path.join(root, ".git")):
        return True
    _run(["init", "-b", "main"], root)
    _run(["config", "user.name", "brainstormer"], root)
    _run(["config", "user.email", "brainstormer@localhost"], root)
    ignore = os.path.join(root, ".gitignore")
    if not os.path.isfile(ignore):
        from app.services.build_opencode_config import SCAFFOLD_FILES

        with open(ignore, "w", encoding="utf-8") as fh:
            fh.write(SCAFFOLD_FILES[".gitignore"])
    return True


def _short_sha(root: str) -> str | None:
    try:
        return _run(["rev-parse", "--short", "HEAD"], root) or None
    except BuildGitError:
        return None


def checkpoint_write(
    build_root: str, label: str, version: int | None = None
) -> str | None:
    """Commit the current written tree; return short SHA, or None on failure."""
    try:
        root = resolve_target_path(build_root)
        ensure_local_repo(root)
        _run(["add", "-A"], root)
        if not _run(["status", "--porcelain"], root):
            return _short_sha(root)
        message = (
            f"feat({label}): build v{version}" if version else f"feat({label}): build"
        )
        _run(["commit", "-m", message], root)
        return _short_sha(root)
    except (BuildError, BuildGitError, OSError) as exc:
        logger.warning(
            "build_checkpoint_failed", label=str(label)[:60], error=str(exc)[:200]
        )
        return None


def verified_versions(build_root: str) -> list[int]:
    """Verified tag numbers in descending order (empty when none or no git)."""
    try:
        root = resolve_target_path(build_root)
        if not os.path.isdir(os.path.join(root, ".git")):
            return []
        tags = _run(["tag", "-l", "verified-v*"], root).splitlines()
    except (BuildError, BuildGitError, OSError) as exc:
        logger.warning("build_verified_tags_failed", error=str(exc)[:200])
        return []
    versions = []
    for tag in tags:
        match = _VERIFIED_TAG.match(tag.strip())
        if match:
            versions.append(int(match.group(1)))
    return sorted(versions, reverse=True)


def tag_verified(build_root: str, version: int) -> str | None:
    """Tag the current HEAD as verified-v{version}; None when git fails."""
    tag = f"verified-v{version}"
    try:
        root = resolve_target_path(build_root)
        ensure_local_repo(root)
        _run(["tag", "-f", tag], root)
        return tag
    except (BuildError, BuildGitError, OSError) as exc:
        logger.warning("build_verified_tag_failed", tag=tag, error=str(exc)[:200])
        return None


def rollback_to_verified(build_root: str) -> bool:
    """Restore the last verified-vN tree, keeping .git and ignored files.

    Unverified edits made since that tag are discarded; ignored paths such
    as `.venv/`, `__pycache__/` and logs are left alone by `git clean -fd`.
    Returns False when there is no verified checkpoint or git fails.
    """
    try:
        root = resolve_target_path(build_root)
        versions = verified_versions(root)
        if not versions:
            return False
        tag = f"verified-v{versions[0]}"
        # reset --hard keeps HEAD on `main` while restoring tracked files to
        # the tagged tree; clean -fd removes untracked non-ignored files.
        _run(["reset", "--hard", tag], root)
        _run(["clean", "-fd"], root)
        logger.info("build_rolled_back", tag=tag)
        return True
    except (BuildError, BuildGitError, OSError) as exc:
        logger.warning("build_rollback_failed", error=str(exc)[:200])
        return False
