# REQ.134 — Capability-based model roles and queue isolation

Status: planned · Roadmap: R4 · Design: 2026-12-18

## Context / problem

- Model choice is tied to lifecycle stage: `resolve_stage(idea.instance_id, idea.status.value)`
  (and `resolve_release`) decides provider/model in `app/tasks/ollama_tasks.py`
  (`run_secondary_action`), `app/services/chat.py` (`resolve_route`),
  `app/services/release_pipeline.py`, and `app/services/idea_helpers.py`
  (`_enqueue_action`). Setting SHIP/SCALE to `qwen2.5-coder:14b` therefore also
  sends Chat, secondary analyses, BUILD_REVIEW and release steps at those
  stages to the slow 14B coder model (weaker prose, ~10+ min builds here).
- All Ollama work shares one serial queue (`app/tasks/__init__.py` routes
  `app.tasks.ollama_tasks.* → ollama`; `worker-ollama` runs
  `celery_worker.py ollama 1`). A build blocks chat, analyses and auto-repair;
  embedding backfills also ride the `ollama` queue and timed out while the 14B
  model generated.
- Context size, output caps, skills and guidelines are not tuned per task, and
  BUILD_REVIEW auto-runs after every write with whichever stage model is set.

## Proposed design

### 1. Model roles and resolver (slice 1)

- Four configurable roles per instance: `code`, `analysis`, `chat`, `utility`.
  Embeddings stay on the existing `nomic-embed-text` configuration (no role).
- `model_role` metadata on every `ACTION_REGISTRY` entry
  (`app/services/secondary_actions.py`) plus explicit mappings:
  - `code`: BUILD_CODE, boot/test repair regeneration, future code-writing actions.
  - `analysis`: BUILD_REVIEW, PRD_DOC, DESIGN_DOC, REFINE, all analysis actions.
  - `chat`: chat turns, iterate/rollback, guided-refine questions and finalize.
  - `utility`: diagnose failure endpoints (deterministic classifier first,
    model as fallback only).
- New `app/services/model_routing.py`: `resolve_model(idea=…, instance_id=…,
  action_type=…/role=…, model_override=…, provider_override=…)` returns
  `ModelRoute` (provider, model, role, merged params, skills/guidelines,
  `fallback_model`, `queue`). Precedence per field: explicit per-run override →
  release config → role config → stage config (legacy fallback) → prompt
  config → default. Params (temperature/top_p/num_predict/num_ctx) use the
  same order; skills/guidelines come from the role row when set, else stage.
- All providers configured for the instance are allowed in roles and overrides
  (`ollama`, `opencode`, `openai`, `anthropic`, `gemini`), validated like the
  existing run dialog; hosted entitlement/budget gates unchanged. OpenCode
  model ids keep the `provider/model` form.
- Scheduled prompt generation (`generate_idea`) keeps its existing
  prompt-then-SPARK resolution, so the per-prompt AI engine selector is
  unaffected.
- Per-run overrides on an idea (`provider_override` / `model_override`) stay
  highest precedence; the Flutter action dialog gains an optional provider and
  model picker (any configured provider; "Default" uses the role chain). No
  persisted per-idea override in this requirement.

### 2. Schema, API, UI (slice 1)

- New `model_role_configs` table: `id`, `instance_id` FK CASCADE, `role`,
  `provider`, `model_name`, `fallback_model`, `temperature`, `top_p`,
  `num_predict`, `num_ctx`, `skills` JSON, `guidelines` JSON, timestamps;
  unique `(instance_id, role)`. Alembic migration seeds idempotently for every
  existing instance:
  - `code`: `ollama` / `qwen2.5-coder:14b`, fallback `qwen2.5-coder:7b-instruct`
  - `analysis`, `chat`, `utility`: `ollama` / `gemma3:latest`
- `copy_template_config` (`app/services/instances.py`) copies Template role
  rows on instance creation.
- API: `GET /api/v1/instances/<id>/model-roles` and `PUT
  /api/v1/instances/<id>/model-roles` (instance admin; validation mirrors
  `upsert_stage_config`; `provider` any `PROVIDERS` value).
- Flutter: Settings → AI defaults (`settings_page.dart`) gains a **Model
  roles** section (provider/model/fallback/params per role) beside Phase
  defaults; `admin_repository.dart` gains `modelRoles`/`saveModelRole`.
- After roles are seeded and verified live, clear `provider`/`model_name` on
  the SHIP/SCALE stage rows of instances 90 and 5 (keep rows/params) so Model
  roles is the single source for models.

### 3. Queue isolation and model residency (slice 2)

- New provider-agnostic serial queue **`code`** and worker
  `worker-code` (`celery_worker.py code 1`) in `docker-compose.yml` and the
  live topology (`AGENTS.md`). Existing `ollama` queue remains the
  fast/interactive lane. `opencode` keeps its dedicated queue.
- `enqueue_generation(..., queue=None)` picks `opencode` for the OpenCode
  provider, `code` for the `code` role (any provider otherwise), else `ollama`;
  explicit `apply_async(queue=…)` overrides `task_routes`. All `_enqueue_action`,
  release, prompt and repair paths pass the resolved queue.
- Route `backfill_embeddings` / `backfill_artefact_embeddings` to `default` so
  backfills do not sit behind builds; rely on existing retry/timeouts for
  concurrent embed calls.
- Short `keep_alive` for the code role (default 15 min, configurable) so the
  14B model unloads after builds.
- If the primary model is missing and `fallback_model` is set and installed,
  retry/run with the fallback and record the actual model; otherwise the
  existing plain "model not installed" error names the model.

### 4. Context and output caps per role (slice 3)

- Role defaults applied unless role config overrides: context caps in
  `build_idea_context(max_chars=…)` (analysis ~12k, chat ~8k, utility ~4k;
  builds keep existing manifest/design-contract scoping); `num_predict`
  analysis 4k, chat 1.5k, utility 0.8k (BUILD_CODE keeps its 16k floor).
- BUILD_REVIEW stays automatic but runs on `analysis`; skip it when a
  BUILD_CODE run is already queued/running for the idea.
- Extend `scripts/build_funnel_report.py` with duration/success per role.

## Acceptance criteria

- [ ] Admin can view/save four roles; any configured provider accepted; invalid
      provider/params rejected; unset fields inherit.
- [ ] At SHIP, BUILD_CODE uses `code` while Chat, REFINE, analyses and
      BUILD_REVIEW use their own roles; per-run and release overrides win.
- [ ] New instances copied from Template inherit role config.
- [ ] The Flutter action dialog lets a user choose provider/model for one run.
- [ ] A long code-role run on the `code` queue does not delay chat/analysis/
      utility on `ollama`; backfills no longer occupy the `ollama` queue.
- [ ] Missing primary code model uses `fallback_model` when available and
      records the model that ran.
- [ ] Existing stage configs still act as fallback; full Python/Flutter suites
      pass.

## Alternatives & risks

- *Hardcode a code model by action list* — no admin control, model names in
  code; rejected.
- *Reuse `stage_ai_configs` with a role column* — mixes stage and role
  semantics in one unique key; rejected.
- *Single queue with higher concurrency* — cheap, but heavy builds still block
  or thrash RAM/VRAM; the extra worker container is small and queue routing is
  reversible.
- Memory: 14B model (~16 GB) plus fast model loaded together can exceed host
  RAM; keep code worker serial and shorten its `keep_alive`. If Ollama cannot
  serve embeddings in parallel, backfill retries/off-peak scheduling apply.
- Migration is additive; downgrade drops only the new table; seeded rows are
  editable config.
- Rollback: unset role rows (falls back to stage/prompt), revert queue routing
  and worker compose entry.

## Files expected to change

- `app/models/model_role_config.py` (new), `app/models/__init__.py`, new
  migration, `app/services/instances.py`
- `app/services/model_routing.py` (new), `app/services/secondary_actions.py`,
  `app/services/chat.py`, `app/services/release_pipeline.py`,
  `app/services/idea_helpers.py`
- `app/tasks/ollama_tasks.py`, `app/tasks/__init__.py`, `app/routes/instances.py`,
  `app/routes/ideas.py`, `app/routes/releases.py`, `docker-compose.yml`,
  `AGENTS.md`, `docs/Design.md`
- Flutter: `flutter/lib/features/settings/settings_page.dart`,
  `flutter/lib/features/admin/admin_repository.dart`,
  `flutter/lib/features/ideas/idea_detail_page.dart`,
  `flutter/lib/features/ideas/ideas_repository.dart`
- Tests: `tests/unit/test_model_routing.py`, `tests/integration/test_model_roles.py`,
  task/queue tests, Flutter tests
- `docs/ROADMAP.md`, `docs/ReleaseNotes.md`

## Out of scope

- Persisted per-idea provider/model override.
- Scheduled prompt generation (`generate_idea`) role routing; it keeps its
  prompt/SPARK resolution.
- Auto-benchmarking/auto-downloading models, a separate `review` role (registry
  hook allows adding later), new provider frameworks, per-action bespoke UI.
