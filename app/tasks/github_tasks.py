"""Push a release's build output to the instance's GitHub repo (A3/A5).

push_release_to_github runs on a worker: it clones the instance repo
shallow with the encrypted PAT (never logged, never returned), syncs the
release's build-target directory into it, commits, and pushes. The
release row records the SHA — once set, the release cannot be pushed
again (further updates need a new release). Failures are recorded as a
scrubbed ``github_error`` on the release so the Scale tab can show them.
"""

import base64
import os
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone

import structlog

from app.extensions import db
from app.models import Release
from app.tasks import BaseTask, celery

logger = structlog.get_logger()

# Aligned with _SNAPSHOT_SKIP_DIRS in app/services/build_service.py. Local
# Git checkpoints (REQ.152) and installed dependencies must never reach GitHub.
_PUSH_SKIP_DIRS = {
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

# Nested paths that are generated at runtime but whose siblings (agent config)
# are part of the app and should be pushed.
_PUSH_SKIP_PATHS = {".opencode/worktrees"}

_PUSH_SKIP_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".log", ".pyc")

# Git's "branch does not exist" errors on a repository with no commits.
_EMPTY_REPO_MARKERS = (
    "remote branch",
    "couldn't find remote ref",
    "could not find remote ref",
)


def _now():
    return datetime.now(timezone.utc)


def _git_env(pat: str | None = None) -> dict:
    """Environment for git, with credentials passed out-of-band.

    Putting the PAT in the clone URL exposes it in `ps` output to every
    local user and persists it in the clone's `.git/config`. Passing it as
    an `http.extraheader` via GIT_CONFIG_* keeps it in this process's
    environment instead, which other users cannot read.
    """
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    if pat:
        token = base64.b64encode(f"x-access-token:{pat}".encode("utf-8")).decode(
            "ascii"
        )
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {token}"
    return env


def _scrub(text: str, secret: str | None) -> str:
    if not secret:
        return text
    encoded = base64.b64encode(f"x-access-token:{secret}".encode("utf-8")).decode(
        "ascii"
    )
    return text.replace(secret, "***").replace(encoded, "***")


def _run_git(args, cwd, timeout=300, pat=None):
    """git with output captured; raises RuntimeError in plain language.

    `pat` supplies the credential through the environment and is redacted
    from any error text (both raw PAT and its base64 Authorization value).
    """
    try:
        proc = subprocess.run(
            ["git"] + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_git_env(pat),
        )
    except FileNotFoundError:
        raise RuntimeError("git is not installed on this worker.")
    except subprocess.TimeoutExpired:
        raise RuntimeError("git took too long — try again.")
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "git failed").strip()
        # Scrub the credential out of anything we surface or log.
        raise RuntimeError(_scrub(err, pat)[:300])
    return (proc.stdout or "").strip()


def _skip_dir(name: str, rel: str = ".") -> bool:
    path = os.path.normpath(os.path.join(rel, name)) if rel != "." else name
    return name in _PUSH_SKIP_DIRS or path in _PUSH_SKIP_PATHS


def _skip_file(name: str) -> bool:
    return name.endswith(_PUSH_SKIP_SUFFIXES)


def _sync_dir(src, dst):
    """Mirror src into dst, skipping build artefacts and deleting stale files."""
    src_files = set()
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        dirs[:] = [d for d in dirs if not _skip_dir(d, rel)]
        target_root = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target_root, exist_ok=True)
        for f in files:
            if _skip_file(f):
                continue
            shutil.copy2(os.path.join(root, f), os.path.join(target_root, f))
            src_files.add(os.path.normpath(os.path.join(rel, f)))
    for root, dirs, files in os.walk(dst):
        rel = os.path.relpath(root, dst)
        if ".git" in dirs:
            dirs.remove(".git")
        dirs[:] = [d for d in dirs if not _skip_dir(d, rel)]
        for f in files:
            path = os.path.normpath(os.path.join(rel, f))
            if path not in src_files:
                os.remove(os.path.join(root, f))


def _clone_or_init(tmp, clone_url, branch, pat):
    """Clone the branch, or initialise it when the GitHub repo is empty."""
    try:
        _run_git(
            ["clone", "--depth", "1", "--branch", branch, clone_url, "repo"],
            cwd=tmp,
            pat=pat,
        )
        return os.path.join(tmp, "repo")
    except RuntimeError as exc:
        message = str(exc).lower()
        if not any(marker in message for marker in _EMPTY_REPO_MARKERS):
            raise
        logger.info("github_empty_repo", branch=branch[:60])
        work = os.path.join(tmp, "repo")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        _run_git(["init"], cwd=work)
        _run_git(["checkout", "-b", branch], cwd=work)
        _run_git(["remote", "add", "origin", clone_url], cwd=work)
        return work


def _parse_release_id(release_id):
    """Return ``(idea_uuid, release_uuid)``; handle ``idea:<uuid>`` first."""
    raw = str(release_id or "")
    if raw.startswith("idea:"):
        try:
            return uuid.UUID(raw.split("idea:", 1)[1]), None
        except (ValueError, TypeError, AttributeError, IndexError):
            return None, None
    try:
        return None, uuid.UUID(raw)
    except (ValueError, TypeError, AttributeError):
        return None, None


def _resolve_target(idea, release, instance_id):
    """Shared build-target resolution, with the legacy single-target fallback."""
    from app.models import InstanceBuildTarget
    from app.services.build_targets import resolve_build_target

    owner = idea
    if release is not None and release.parent_idea_id:
        from app.models import Idea

        parent = db.session.get(Idea, release.parent_idea_id)
        owner = parent or idea
    if owner is not None:
        target, _reason = resolve_build_target(
            owner, release=release, allow_create=False
        )
        if target is not None:
            return target
    options = InstanceBuildTarget.query.filter_by(instance_id=instance_id).all()
    if len(options) == 1:
        return options[0]
    return None


def _fail(release, label, message, pat=None):
    """Log and persist a scrubbed, plain-language failure on the release."""
    clean = _scrub(str(message), pat)[:300]
    logger.warning("github_failed", release_id=label[:40], error=clean)
    if release is not None:
        release.github_error = clean
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            logger.warning("github_error_persist_failed", release_id=label[:40])


@celery.task(
    base=BaseTask,
    bind=True,
    name="app.tasks.github_tasks.push_release_to_github",
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
    reject_on_worker_lost=True,
)
def push_release_to_github(self, release_id: str):
    """Clone, sync the release's build target dir, commit, push."""
    from app.models import Idea, InstanceGitHubConfig
    from app.services.build_service import container_path

    idea_uuid, release_uuid = _parse_release_id(release_id)
    label = str(release_id)[:40]
    if idea_uuid is None and release_uuid is None:
        logger.warning("github_bad_id", release_id=label)
        return

    release = None
    idea = None
    if idea_uuid is not None:
        idea = db.session.get(Idea, idea_uuid)
        if idea is None:
            logger.warning("github_missing", release_id=label)
            return
    else:
        release = db.session.get(Release, release_uuid)
        if release is None:
            logger.warning("github_missing", release_id=label)
            return
        if release.github_sha:
            logger.info("github_already_pushed", release_id=str(release.id))
            return
    instance_id = idea.instance_id if idea is not None else release.instance_id
    config = InstanceGitHubConfig.query.filter_by(instance_id=instance_id).first()
    if config is None or not config.pat:
        _fail(release, label, "GitHub is not set up for this instance.")
        return
    pat = config.pat

    target = _resolve_target(idea, release, instance_id)
    if target is None:
        _fail(release, label, "No build repo matches this release.", pat)
        return
    src = container_path(target.path) or target.path
    if not os.path.isdir(src):
        _fail(release, label, "The build repo folder is missing on the worker.", pat)
        return

    tmp = tempfile.mkdtemp(prefix="github-push-")
    try:
        clone_url = f"https://github.com/{config.repo}.git"
        work = _clone_or_init(tmp, clone_url, config.branch, pat)
        _sync_dir(src, work)
        _run_git(["add", "-A"], cwd=work)
        status = _run_git(["status", "--porcelain"], cwd=work)
        if not status:
            logger.info("github_no_changes", release_id=label)
            if release is not None:
                release.github_error = None
                db.session.commit()
            return
        _run_git(["config", "user.name", "brainstormer"], cwd=work)
        _run_git(["config", "user.email", "brainstormer@localhost"], cwd=work)
        if release is not None:
            parent = None
            if release.parent_idea_id:
                parent = db.session.get(Idea, release.parent_idea_id)
            parent_ref = parent.reference_code if parent else "?"
            message = f"{release.name} ({parent_ref}): {len(status.splitlines())} files"
        else:
            message = f"{idea.reference_code}: initial Scale push ({len(status.splitlines())} files)"
        _run_git(["commit", "-m", message], cwd=work)
        _run_git(["push", "origin", f"HEAD:{config.branch}"], cwd=work, pat=pat)
        sha = _run_git(["rev-parse", "HEAD"], cwd=work)
        if release is not None:
            release.github_sha = sha
            release.github_pushed_at = _now()
            release.github_error = None
            db.session.commit()
        logger.info("github_pushed", release_id=label, sha=sha[:12] if sha else None)
    except RuntimeError as exc:
        _fail(release, label, exc, pat)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
