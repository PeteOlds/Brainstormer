# REQ.158 — Working defaults on first install

Status: planned · Roadmap: R9 · Design: 2027-01-01

## Context / problem

A default install does not work for a non-technical user without developer setup:
- `app/services/model_routing.py:30-31` defaults to `ollama` / `llama3:8b` and migration `req134roles01_model_roles.py:30-35` seeds `qwen2.5-coder:14b` + `gemma3:latest`, but `docker-compose.yml:38-46` never pulls any model. First actions fail with an internal Ollama URL.
- Plain `USER` lacks `run_actions` and `change_status` (`app/models/roles.py:11-26`), so the default account cannot run Brief/Design/Build.
- Stock `docker-compose.yml` has no build-root host mounts, so written apps cannot be served.
- Errors tell the user to "Add one in Admin → AI Settings", a screen that does not exist in Flutter.

## Proposed design

- **First-run bootstrap task** (`app/tasks/setup_tasks.py`, queued on default queue once after app startup when Ollama is reachable): check `ollama list`, pull the seeded role models (`qwen2.5-coder:14b` for `code`, `gemma3:latest` for `analysis`/`chat`/`utility`) in the background with a status row in `instance_ai_configs` or a small `setup_state` JSON column (migration if a table/field is needed); report progress in the Setup card, never block startup. Skip when `SETUP_AUTO_PULL_MODELS=0`.
- **Usable default permissions:** grant `USER` `run_actions` and `change_status` for non-destructive idea actions (keep `edit_docs`, `manage_members`, `manage_instances` admin-only). Add a regression test asserting a plain `USER` can reach Brief → Design → Build preview → Write files.
- **Compose defaults:** add documented host build-root mounts to `docker-compose.yml` (`${BUILD_ROOTS:-./projects}` → `/app/projects`, `${BUILDS_ROOT:-./builds}` → `/builds`) on web and all workers, and an `ollama-pull` one-shot service or startup command that pulls the seeded models.
- **In-app Setup screen:** add a Flutter Setup/Getting started page (linked from Admin and from any "not configured" error) showing model pull status, provider/role status, build-root paths and a "Retry setup" button. Replace all "Admin → AI Settings" strings with a link to this screen plus the concrete step needed.

## Acceptance criteria

- [ ] On a fresh `docker compose up`, a plain `USER` can create an Idea and reach a working Build preview without running any shell command.
- [ ] Seeded models are pulled automatically and setup status is visible in the UI with a Retry action.
- [ ] Build roots are mounted by default in compose and pass `scripts/check_web_bundle.py` / deployment checks.
- [ ] No user-facing error references a non-existent "Admin → AI Settings" screen.
- [ ] Permission and bootstrap regression tests pass.

## Alternatives & risks

- Auto-pulling large models can saturate disk/network on small hosts; make it background, idempotent (`ollama list` check) and opt-out via env var, with a plain "Pulling model…" status.
- Granting `change_status` to `USER` broadens permissions; keep terminal/admin-only transitions guarded by the existing stage-gate checks.
- If no Ollama is available (hosted-only deployment), bootstrap records "Local Ollama not reachable — choose a hosted provider" instead of failing.

## Files expected to change

- `app/tasks/setup_tasks.py` — new idempotent bootstrap task.
- `app/models/roles.py` — `USER` permissions.
- `app/config.py`, `docker-compose.yml` — env flags and build-root mounts.
- `flutter/lib/features/settings/` — Setup/Getting started screen and error link replacements.
- `migrations/versions/` — only if persistent setup state requires a column/table.
- `tests/` — permission and bootstrap tests.

## Out of scope

- Automatic OpenCode server installation or Stripe/billing setup (RM-051).
