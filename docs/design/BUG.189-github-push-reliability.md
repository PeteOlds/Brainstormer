# BUG.189 — Make GitHub push work end-to-end

Status: planned · Roadmap: R5 · Design: 2026-12-30

## Context / problem

Pushing ideas and releases to GitHub has never been exercised live. Code inspection of
`app/tasks/github_tasks.py`, `app/services/idea_helpers.py`, `app/tasks/__init__.py`
and `Dockerfile` shows six independent defects that each stop a push:

1. `push_release_to_github` parses `uuid.UUID(str(release_id))` at line 122 before
   handling the `idea:<uuid>` prefix at line 128. `_maybe_push_on_scale()`
   (`app/services/idea_helpers.py:60`) always passes `idea:<uuid>`, so every auto-push
   exits with `github_bad_id`.
2. `init_celery()` (`app/tasks/__init__.py:148-153`) never imports `github_tasks`, so
   workers do not register the task.
3. `task_routes` sends `app.tasks.github_tasks.*` to queue `github`, but no worker in
   `docker-compose.yml` or the live topology consumes `-Q github`. `FERNET_KEY` is also
   missing from `worker-default`, so decrypting `InstanceGitHubConfig.pat` would fail.
4. `Dockerfile` installs neither `git` nor `ca-certificates`, so `_run_git()` fails with
   "git is not installed on this worker" in containers.
5. `_sync_dir()` copies every file except `.git` into the clone and runs `git add -A`.
   Once a build verifies, `build_root` holds `.venv/`, `node_modules/`,
   `__pycache__/`, `*.db` and logs — polluting or exceeding GitHub's file limit.
6. Target resolution ignores `release.build_target_id` / `resolve_build_target()`
   (breaking instances with several per-idea repos), `git clone --branch <branch>`
   fails on an empty GitHub repo with no commits, and failures are only logged to
   structlog rather than surfaced on the Release or Activity UI.

## Proposed design

- **Prefix parsing first:** in `push_release_to_github`, detect `idea:<uuid>` before
  UUID parsing; keep the existing `release_id` path unchanged.
- **Task registration and routing:** import `github_tasks` in `init_celery()`; route
  `app.tasks.github_tasks.*` to `default` (remove the dead `github` queue from
  `task_queues`); add `FERNET_KEY` to `worker-default` in `docker-compose.yml`.
- **Worker image:** add `git` and `ca-certificates` to `Dockerfile`.
- **Clean sync:** give `_sync_dir()` a shared ignore set aligned with
  `_SNAPSHOT_SKIP_DIRS` in `app/services/build_service.py` (`.git`, `.venv*`, `venv`,
  `env`, `node_modules`, `__pycache__`, `dist`, `build`, `logs`, `.pytest_cache`,
  `*.db`, `*.sqlite*`, `.opencode/worktrees`) and skip ignored dirs during traversal.
  Local `.git` checkpoints from REQ.152 are never copied.
- **Target resolution:** call `resolve_build_target(parent, release=release,
  allow_create=False)` for a release, and `resolve_build_target(idea,
  allow_create=False)` for the `idea:<uuid>` path; fall back to the single-target
  heuristic only when resolution returns nothing.
- **Empty repo fallback:** try `git clone --depth 1 --branch <branch>`; if the remote
  branch does not exist, `git init`, `git checkout -b <branch>`, `git remote add origin
  <url>` and push `HEAD:<branch>`. Keep the PAT in `GIT_CONFIG_VALUE_0` out of argv,
  logs and error text (existing `_git_env` / `_scrub`).
- **Visible outcome:** on failure record `release.github_error` (new nullable
  `db.Text` column + Alembic migration) with a plain-language scrubbed reason; expose
  it in `Release.to_dict()` so the Scale tab can show it. Clear it on success.
  A `PromptRun` row is not required.

## Acceptance criteria

- [ ] `push_release_to_github("idea:<uuid>")` passes the `idea:` branch and resolves the idea's build target.
- [ ] `celery.tasks` includes `app.tasks.github_tasks.push_release_to_github` after `init_celery()`.
- [ ] `github_tasks.*` routes to `default`; `worker-default` receives `FERNET_KEY`; `Dockerfile` installs `git` and `ca-certificates`.
- [ ] No virtualenv, `node_modules`, `__pycache__`, `.db`, `logs` or `.git` file reaches the GitHub clone.
- [ ] A push resolves the release's `build_target_id` and succeeds against an empty GitHub repo.
- [ ] Push failures record a scrubbed plain-language `github_error` visible via `/api/v1/releases`; no PAT appears in argv, logs or errors.
- [ ] Unit tests cover both id forms, ignore rules, empty-repo fallback and error persistence; full suite passes.

## Alternatives & risks

- *Keep a dedicated `github` queue and start another container* — adds an operational
  dependency for a low-volume task; the `default` queue already exists on every setup.
- *Rely on `git clone` alone* — fails on the common "create empty repo on GitHub" flow.
- Risk: adding `github_error` needs a migration on Postgres; SQLite `create_all()`
  masks missing migrations, so verify `flask db upgrade` and `flask db heads` explicitly.
- Risk: PAT permissions (repo scope) and branch protection on the target repo can still
  reject a push; the visible error must name the git reason without leaking the token.

## Files expected to change

- `app/tasks/github_tasks.py`, `app/tasks/__init__.py`, `app/services/idea_helpers.py`
- `app/models/release.py`, `migrations/versions/<rev>_github_error.py`
- `docker-compose.yml`, `Dockerfile`
- `tests/unit/test_github_tasks.py`, `tests/unit/test_celery_routes.py`

## Out of scope

- Replacing per-instance PATs with GitHub App/OIDC credentials (REQ.053).
- Running a live push to production GitHub as part of automated tests.
