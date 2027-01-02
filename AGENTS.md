# Brainstormer

Flask + Celery + Ollama idea pipeline. SQLite for dev/tests, PostgreSQL in prod.

## Commands

```bash
source venv/bin/activate
pytest                              # full suite (~4 min, coverage gate 75%)
pytest tests/unit/ -q --no-cov      # fast subset
pytest path/to/test.py -k name -q --no-cov
python scripts/check_no_external_calls.py
python scripts/check_version_sync.py   # VERSION must match flutter/lib/core/theme/tokens.dart
python scripts/check_web_bundle.py     # built bundle version (--require on deploy)
```

Restart containers after any `.py` change:

```bash
docker restart brainstormer-web brainstormer-worker-default brainstormer-worker-ollama brainstormer-worker-code brainstormer-worker-opencode brainstormer-beat
```

Template changes reload live; Python changes do not.

## Flutter web

The app served at `/` is a Flutter web bundle from `flutter/build/web`. Rebuild it with:

```bash
./scripts/build_web.sh
```

Never use plain `flutter build web`. The script passes `--no-web-resources-cdn`, which is required: the default build points CanvasKit at `www.gstatic.com`, and the app's CSP (`script-src`/`connect-src 'self'`) blocks it, leaving a blank page with console errors. With the flag, CanvasKit is served same-origin from `build/web/canvaskit/`.

`flutter/build/` is git-ignored, so rebuild after pulling or changing Dart code.

## Migrations

Model changes need an Alembic migration. SQLite `create_all()` hides missing migrations.

```bash
flask db migrate -m "msg"           # needs a reachable DB
docker exec brainstormer-web flask db upgrade
docker exec brainstormer-web flask db heads
docker exec brainstormer-web flask db stamp <rev>   # enum ADD VALUE only
```

Enum values (`ideastatus`, `actiontype`) need `ALTER TYPE ... ADD VALUE` via psql autocommit, then `stamp`. Do not expect `upgrade` to run them. There can be multiple heads; check before upgrading.

## Live topology

- Containers use host networking; app is on `:8000`.
- The hand-started `brainstormer-web` container MUST run gunicorn with `--timeout 600` (as in `docker-compose.yml`). Without it the 30s default kills a worker mid-request on slow synchronous calls (chat, guided refine), surfacing as a bare HTML 500. Preserve the live command shape when recreating: `local/brainstormer-web:live`, host network, repo bind-mounted at `/app`, `--certfile /app/certs/server.crt --keyfile /app/certs/server.key --timeout 600`. Verify after recreation via `/proc/<master>/cmdline` inside the container.
- Workers are not auto-started. If builds/releases never complete, start the worker containers manually with `-Q default`, `-Q ollama`, `-Q code`, `-Q opencode`, and beat.
- Use `127.0.0.1`, not `postgres`, in `DATABASE_URL` for host-network workers.
- Check `/api/ready` before restarts; queues should be empty.
- Ollama is at `127.0.0.1:11434`; embedding models use `/api/embeddings` only.
- OpenCode runs on a dedicated serial `opencode` queue. Declare it in `task_queues` and start its worker with `-Q opencode`. Use `enqueue_generation()`, never `.delay()` directly for possibly-OpenCode runs.
- REQ.134: the `code` model role (builds/repairs) runs on the provider-agnostic serial `code` queue; the `ollama` queue is the fast lane for analysis/chat/utility. Start `brainstormer-worker-code` with `-Q code`, and pass `queue=route.queue` to `enqueue_generation()` so code work never blocks chat/analysis.
- REQ.144: the full pipeline is a chain of `run_pipeline_step` tasks (one per artefact, routed like any generation); `run_full_pipeline` is only a coordinator. Steps do not autoretry; a failure marks the parent FAILED with `<STEP>: <reason>` and the child's category. Build lint includes pyflakes undefined-name checks and a UI-file gate for screen designs (explicit API-only designs opt out; repo UI counts for incremental builds).
- OpenCode auth: CLI reads `OPENCODE_PASSWORD`/`OPENCODE_SERVER_PASSWORD`; password is in `~/.config/opencode/service.json` on the server host.
- Workers run as uid 1000. Generated files must stay user-owned.
- Build roots and `/builds` must be bind-mounted into web and workers.
- Container paths never reach users: translate with `server_path()`/`container_path()`.

## Tests

- Tests use in-memory SQLite and eager Celery.
- Auth tests use headers, so cookie navigation is not covered.
- SQLite masks Postgres enum/column gaps; verify prod schema after migration/task changes.
- `tests/ui/` contains API tests plus `test_flutter_shell.py`, a headless Chromium smoke suite that runs in CI `guardrails` after `./scripts/build_web.sh` (it skips when `flutter/build/web` is absent). An HTTP 200 is not UI proof.
- Pagination is server-side: use `total`/`pages`, never re-slice.
- Do not touch real Redis in tests.
- Model-picker fixtures must use display names whose slug differs from the real ID (e.g. `Hy4.1 flash Free` → `opencode/hy4-flash-free`), and tests must cover the whole chain (API catalogue → Flutter option → `resolve_model` → `opencode_preflight`). See `tests/integration/test_opencode_model_selection.py`; fixtures where name and ID match hide blind-slugification bugs (BUG.199).

## Architecture gotchas

- App factory: `create_app()`; use `init_celery_app=False` for scripts.
- `GUID` and `ensure_aware()` for SQLite naive datetimes.
- JSON columns are never mutated in place.
- Idea lifecycle is V2: `SPARK SCOPE MAP SHIP SCALE DROP FREEZE ARCHIVE`.
- Stage gates: PRD after SPARK, Design after MAP, BUILD_CODE after SHIP/SCALE plus an existing Design doc.
- Secondary actions: registry -> prompt template -> Pydantic schema -> `run_secondary_action`. Run dialog sends overrides via `extra`.
- PRD/DESIGN_DOC are versioned with `is_current`; never deleted.
- Build instructions are derived in `_extract_runtime_info`, `_allocate_build_port`, and `_derive_runbook`; do not trust model prose. No runbook means no write: the confirm run refuses instead of marking a build Built that cannot start.
- Supervision pids are container-local; status is health-first and Stop runs as a worker task.
- `git stash` is broken in this repo; use a patch file instead.

## Build and release

- Run the full test suite before committing. If tests cannot run or failures are pre-existing, document why.
- Bump `VERSION` for every build (semantic: patch for fixes, minor for features, major for breaking) and keep `flutter/lib/core/theme/tokens.dart` in sync (`check_version_sync.py` enforces this).
- On deploy, run `./scripts/deploy.sh` (see `docs/install-config.md`); it drains active/reserved Celery tasks before restarting workers (`DEPLOY_DRAIN_TIMEOUT`, default 600 s, aborts rather than orphaning runs — BUG.200). `flutter/build/` is git-ignored: always rebuild the web bundle with `./scripts/build_web.sh` and run `python scripts/check_web_bundle.py --require`, then verify the served `main.dart.js` contains `Brainstormer v<VERSION>`.
- Update `docs/ReleaseNotes.md` on every release: add version/date and list features and bug fixes shipped with what/why/user impact/config+migration/verification. Present each REQ/BUG as its own headed block with labelled bullets (What changed / Why / What you now see / Migration-configuration / Verification) as specified in that file's "How to add an entry" — not one dense paragraph per item.
- GitHub Issues are the single source of truth for outstanding work; `docs/ROADMAP.md` is generated from open issues by `scripts/generate_roadmap.py --check` (do not hand-edit its table). Every code PR includes `Closes #N`; `docs/ReleaseNotes.md` holds shipped work.
- Requirements above the design threshold (schema/migration, new screen, cross-cutting flow) need a design file in `docs/design/REQ.xxx-<slug>.md` linked from their roadmap row, written before implementation (template: `docs/design/README.md`). Bug fixes and minor UI/copy changes are roadmap-row only.

## Git

- `main` is protected: no direct commits or pushes. These project rules override the global agent defaults.
- Work on short-lived, issue-scoped branches (`feat/`, `fix/`, `agent/`) in a `git worktree`; one slice per branch, atomic commits at verified checkpoints, squash merge via PR. Tag a stable point before risky refactors.
- Semantic commit prefixes.
- Before committing, run lint/checks that apply (`black`, `isort`, `python scripts/check_no_external_calls.py`, and others as relevant; pre-commit is configured in `.pre-commit-config.yaml`).
- Commit code, tests, migrations, `VERSION`, and release records: include `docs/ReleaseNotes.md` in the release commit; the `release` workflow creates the `vX.Y.Z` tag and GitHub Release on merge. Never commit `.env`, secrets, or private keys (e.g. `certs/`); GitHub Secret Scanning + Push Protection are enabled.
- Full session/branch/PR workflow: `docs/opencode-workflow.md`.

## Verification

```bash
python scripts/check_no_external_calls.py
pytest
```

The accepted backup and restore schedule is in `docs/backup-policy.md`.
