# REQ.139 — Fix failing tests from the Tests tab

Status: planned · Roadmap: Release Unassigned · Design: 2026-12-19

## Context / problem

A written build can pass health verification but fail individual checks. On
IDEA-5132 the Tests tab showed `POST /upload -> 400 (expected 2xx)`; the user
could rerun checks or read a model diagnosis, but there was no way to turn
that diagnosis into a code change. Auto repair existed for boot/verification
failures (`repair_feedback` -> BUILD_CODE) but test failures were never wired
to it, leaving non-technical users stuck with generated-code errors.

## Proposed design

- **No schema change.** Reuse `IdeaTest.last_run_output`, `ManagedApp.spec`
  log path, `SecondaryActionResult` versions and `PromptRun.parent_run_id` /
  `triggered_by` for visibility in Activity and REQ.137 phase rows.
- Backend `POST /api/v1/ideas/<id>/tests/repair` (`app/routes/ideas.py`):
  admin only, scoped to the request instance. Collects failed test names and
  their `last_run_output`, plus the managed app log tail (reusing the
  collection in `diagnose_idea_tests`), into plain-language `repair_feedback`.
  Returns 400 when there are no failed tests or no written build.
- Enqueue a BUILD_CODE repair with that feedback through
  `app.services.idea_helpers._enqueue_action(...)` so it lands on the
  provider-agnostic `code` queue (REQ.134) with a tracked `PromptRun`.
  `run_secondary_action` already appends `repair_feedback` to the BUILD_CODE
  prompt and applies manifest lint/retries. Store the result as a **new
  preview version**; never auto-write over the user's current files.
- Flutter (`idea_detail_page.dart`, `ideas_repository.dart`): a **Fix failing
  tests** button beside Run all tests / Diagnose failures, enabled only when
  checks have failed and a build is written. On success it invalidates the
  detail/build providers, shows a snackbar and navigates to the Build tab so
  the user can review and confirm the preview. Existing verification and test
  flows then re-run as usual.

## Acceptance criteria

- [ ] Failed test names, outputs and app log tail reach the BUILD_CODE prompt.
- [ ] Repair runs on the `code` queue and creates a tracked PromptRun child.
- [ ] A new BUILD_CODE preview version is stored; current written files are untouched until confirmed.
- [ ] UI offers Fix failing tests only when relevant and shows a clear queued result.
- [ ] After confirm-write, Re-verify and Run all tests are available and work.
- [ ] API/task/Flutter tests pass; full suites before merge.

## Alternatives & risks

- *Auto-write the repair* — rejected: it could overwrite hand-applied user changes.
- *Diagnosis text only* — already available and insufficient for non-technical users.
- *New repair table* — unnecessary; PromptRun and versioned results already carry the data.
- Risk: the model may produce another broken manifest; existing deterministic lint/retry and confirm-write gates still apply. Restoring an older written version is already supported.

## Files expected to change

- `app/routes/ideas.py` — new repair endpoint and feedback collection.
- `app/tasks/ollama_tasks.py` / `app/services/idea_helpers.py` — repair_feedback path/queue wiring if needed.
- `flutter/lib/features/ideas/idea_detail_page.dart`, `ideas_repository.dart` — button and API call.
- `tests/integration/test_repair_failing_tests.py`, `flutter/test/...` — tests.
- `docs/ROADMAP.md`, `docs/ReleaseNotes.md`.

## Out of scope

- Editing files on the host or applying a patch directly from diagnosis text.
- Rewriting the generated test cases or changing what a check asserts.
- Automatic confirm-write, verification and test rerun; the user confirms each step.
