# REQ.137 — Full-pipeline phases in Activity

Status: planned · Roadmap: Release Unassigned · Design: 2026-12-18

## Context / problem

`Run full pipeline` creates one parent `PromptRun` (FULL_PIPELINE) plus a
child `PromptRun` for each phase (PRD_DOC, DESIGN_DOC, BUILD_CODE) linked by
`parent_run_id`. Activity (`/admin/activity`) shows only the parent row, so
an instance administrator cannot see how long each phase took or which
provider/model it used. BUG.163 now records provider/model/queue on child
runs and writes their real failures immediately, so the data is available.

Evidence: IDEA-5132's full run failed at 07:01 UTC after two PRD_DOC
attempts; Activity showed one FAILED parent and no phase detail.

## Proposed design

- **No schema change.** Use existing `PromptRun.parent_run_id` and the
  fields in `PromptRun.to_dict()` (`action_type`, `status`, `provider`,
  `model`, `queue`, `duration_seconds`, `started_at`, `finished_at`, `error`).
- Backend `activity_stats` (`app/routes/admin.py`): for each FULL_PIPELINE
  row in the paginated `recent_runs`, attach `phases` — its child runs
  ordered by `created_at` (`apply_scope` scoped to the request instance).
  The parent list and pagination are unchanged; other run types get no
  `phases` key.
- Flutter `AdminActivityPage` (`flutter/lib/features/admin/activity_page.dart`):
  wrap recent-run tiles for FULL_PIPELINE in an expandable control
  (`_RunWithPhases`). Collapsed shows the existing tile and a
  `Phases (N)` toggle; expanded lists each phase as
  `ACTION · status · provider/model · duration`, with the error on failures.
  Tapping the parent still opens the idea.
- Admin Repository/API contract: no new endpoint — `activity()` already
  returns `recent_runs`; only the additional `phases` field is consumed.

## Acceptance criteria

- [ ] Activity shows a `Phases (N)` toggle on every FULL_PIPELINE run with children.
- [ ] Expanding lists each phase with status, provider/model and duration; failures show the error.
- [ ] Non-pipeline runs are unchanged; pagination totals remain server-side.
- [ ] Instance scoping applies to child runs (no cross-instance leakage).
- [ ] Backend + Flutter tests pass; full suites before merge.

## Alternatives & risks

- *Separate Activity tab for pipelines* — more navigation and duplicated
  filters; an inline expansion keeps the existing stream intact.
- *New table for phase timings* — unnecessary; `PromptRun` already has the
  rows and BUG.163 fixed their accuracy.
- Risk: a pipeline with many retries has several children of the same
  action. Show all attempts (ordered by start time); durations make the
  successful/final attempt distinguishable. No rollback needed — the change
  is additive to the API payload and UI.

## Files expected to change

- `app/routes/admin.py` — attach child runs as `phases` to FULL_PIPELINE rows.
- `flutter/lib/features/admin/activity_page.dart` — expandable phase list.
- `tests/integration/test_admin_activity.py` (new) — API payload test.
- `flutter/test/activity_page_test.dart` — widget test for the toggle.
- `docs/ROADMAP.md`, `docs/ReleaseNotes.md`.

## Out of scope

- Per-phase rerun from Activity (existing parent rerun stays).
- Changing pipeline execution or the `PromptRun` schema.
- Showing phases on the Dashboard or idea detail timeline (already has its own banner).
