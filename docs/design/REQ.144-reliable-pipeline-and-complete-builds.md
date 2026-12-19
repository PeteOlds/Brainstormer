# REQ.144 — Reliable, queue-aware pipeline execution and complete builds

Status: shipped (v0.133.46) · Roadmap: Release Unassigned · Design: 2026-12-20

## Context / problem

Log review of IDEA-9419 and IDEA-3638 showed two classes of failure:

- **Pipeline execution is one fragile task.** `run_full_pipeline` calls
  PRD_DOC, DESIGN_DOC and BUILD_CODE synchronously inside one 1800 s task.
  BUILD_CODE ignores the resolved role/queue (runs on `ollama`), the timer
  covers all three steps, and retries/reporting can surface raw errors such as
  `SoftTimeLimitExceeded`. Re-running resets the parent `started_at`.
- **Builds pass lint while incomplete.** IDEA-3638 referenced undefined
  names (`secure_filename`, `analyze_image`) and omitted every screen file the
  Design described. Syntax and import checks did not catch undefined names or
  missing UI files. Designs with prose-only contracts also gave no signal that
  typed endpoint/screen coverage was absent.

## Proposed design

- **Queue-aware step tasks.** `run_full_pipeline` becomes a coordinator: it
  marks the parent `PromptRun` RUNNING, resolves the next missing artefact
  (PRD_DOC → DESIGN_DOC → BUILD_CODE) and enqueues `run_pipeline_step` through
  `enqueue_generation(..., queue=route.queue)` (code role → `code`/`opencode`,
  analysis → `ollama`). It has no aggregate time limit and `max_retries=0`.
- **One step per task.** `run_pipeline_step` owns skip checks, lifecycle
  transitions (`SCOPE` before PRD, `MAP` before Design, `SHIP` before Build,
  target resolution before Build), the linked child `PromptRun`
  (`triggered_by="full_pipeline"`, `parent_run_id`), and the direct
  `run_secondary_action` call. It verifies the artefact was stored, then
  enqueues the next missing step or marks the parent SUCCESS.
- **Honest, bounded failure reporting.** On failure the parent is marked
  FAILED immediately with `"<STEP>: <child reason>"` and the child's
  `error_category`. Soft time limits map to
  `"<STEP>: timed out after N minutes"` (`timeout`), never raw
  `SoftTimeLimitExceeded`. Step tasks do not autoretry.
- **Wall-clock parent duration.** `PromptRun.mark_running()` only sets
  `started_at` when unset, so a re-entered parent keeps its original start
  time and records total duration.
- **Completeness lint (deterministic, preview and confirm).**
  - `build_manifest_checks` runs `pyflakes` AST checks over generated `.py`
    files and reports `UndefinedName` findings (e.g.
    `src/app.py:31 undefined name 'secure_filename'`) into the existing lint
    retry loop.
  - When the current Design has typed `screen_specs` or non-empty `screens`
    prose (unless it explicitly opts out as API-only), the manifest must
    contain UI output (HTML/Jinja/JSX/TSX/Vue/Svelte or templates/static/
    frontend files). Missing UI is a lint problem retried with the exact gap.
  - `build_dependencies.MODULE_TO_PACKAGE` is the single import→package map;
    `build_file_helpers` and `_ensure_requirements` use it (BUG.171).
  - Placeholder detection (BUG.172) only flags comments/standalone markers,
    `NotImplementedError` and `# ...`, not HTML `placeholder=` attributes or
    prose; offending lines are shared with retry prompts and retry logs.
- **Design coverage warning (non-blocking).** `render_design_contract` logs a
  warning when a Design has screens/endpoint prose or user stories but lacks
  typed `screen_specs`/`endpoint_specs` coverage. The contract still renders.

No schema or migration change: everything uses existing `PromptRun`,
`SecondaryActionResult` and Celery queues.

## Acceptance criteria

- [x] PRD_DOC, DESIGN_DOC and BUILD_CODE each run as their own task on the resolved queue; a full run reaches a Build preview and records linked child runs.
- [x] A step failure marks the parent FAILED with `"<STEP>: <reason>"`, the child's category and no raw timeout exception name; no automatic retry loop.
- [x] A parent re-entering RUNNING keeps its original `started_at` and reports wall-clock duration.
- [x] Manifests with an undefined Python name or missing UI files (for a screen-design) are rejected with precise lint messages and retried; clean manifests and API-only designs still store previews.
- [x] A Design with no typed endpoint/screen coverage logs a non-blocking warning when rendered.
- [x] Unit/integration tests cover routing, failure wording, start-time preservation, pyflakes, UI gate, dependency map and placeholder matching; full suites green before merge.

## Alternatives & risks

- *Raise the single task's time limit* — keeps an aggregate timer and queue
  misrouting; rejected.
- *Celery autoretry the whole pipeline* — re-runs completed steps and hides
  the first cause; rejected in favour of explicit per-step failures.
- *Enforce UI by scraping prose* — brittle; only typed `screen_specs` or an
  explicit non-API-only `screens` summary triggers the gate, and API-only
  wording opts out.
- Risk: pyflakes may flag dynamic names in exotic generated code; it is
  limited to `UndefinedName` and the manifest is regenerated with the exact
  report, matching the existing lint loop. Legacy prose-only Designs are not
  contract-enforced (REQ.142); the new warning surfaces that gap.

## Files expected to change

- `app/tasks/ollama_tasks.py` — coordinator, `run_pipeline_step`, failure wording, lint wiring
- `app/models/prompt_run.py` — preserve `started_at`
- `app/services/build_manifest_checks.py` — pyflakes, UI gate, BUG.172 placeholder helpers
- `app/services/build_dependencies.py`, `app/services/build_file_helpers.py` — canonical map (BUG.171)
- `app/services/build_repair.py` — cover repair-injected imports in the same pass (BUG.171)
- `app/services/design_contract.py` — coverage warning
- `requirements.txt` — `pyflakes` runtime dependency
- tests under `tests/unit/`, `tests/tasks/`, `tests/integration/`
- `docs/ROADMAP.md`, `docs/ReleaseNotes.md`

## Out of scope

- New UI screens, schema/migration changes, or auto-writing/confirming builds.
- Reviving IDEA-5132 or changing the REQ.142 contract-check cap.
- Deleting or rewriting older stored manifests.
