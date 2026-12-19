# REQ.140 — Stop the loop: sticky requirements and bounded repair

Status: planned · Roadmap: Release Unassigned · Design: 2026-12-19

## Context / problem

IDEA-5132 accumulated ~22 hours of retries: a comment asking for shadcn
styling was present in every AI context but not honoured; generated tests
targeted endpoints the model never implemented (`/analyze/1`, `/metadata/1`);
diagnoses deflected to “contact the developers”; and each failed repair led
to another preview, write, verification and test run with no stopping rule.
BUG.169/BUG.170 fixed the chat 500 and the deflection. This requirement
addresses the remaining loop.

## Proposed design

- **Sticky requirements** — for PRD_DOC, DESIGN_DOC and BUILD_CODE, append
  non-ignored idea comments as a `### USER REQUIREMENTS` block with an
  instruction to address every item and keep what already works. Comments
  already appear in `build_idea_context`; the explicit block makes them
  harder for a small model to skip. No schema change.
- **Test-contract alignment** — in `derive_build_tests()` (`app/services/build_tests.py`),
  drop model-declared checks that name an HTTP endpoint absent from the
  generated files' routes. Deterministic inferred checks still come from
  `_routes(files)`. This stops the runner failing the app for endpoints the
  model invented.
- **Bounded repair** — `POST /ideas/<id>/tests/repair` refuses a fourth
  `test-repair` generation for the same idea and returns a plain message
  asking the user to review manually. The count uses existing `PromptRun`
  rows; no new table. The UI already surfaces the API error in a snackbar.

## Acceptance criteria

- [ ] A non-ignored comment appears in the BUILD_CODE/Design/Brief prompt under USER REQUIREMENTS.
- [ ] A model check for `GET /analyze/1` is dropped when no such route exists in the manifest; real inferred checks remain.
- [ ] A fourth test-repair request is rejected with a clear message; the first three still queue on the `code` queue.
- [ ] Tests for all three behaviours; full suites before merge.

## Alternatives & risks

- *Enforce comments by file diff validation* — rejected for now: brittle across frameworks; the explicit prompt block is reversible and testable.
- *Rewrite/remove failed tests automatically* — rejected: hides real defects; dropping only unimplemented endpoint checks is conservative.
- *Unlimited retries* — rejected: the observed loop wasted hours. A hard cap with a human hand-off is safer.
- Risk: a legitimate comment about a non-code concern still enters the code prompt; the model can ignore it, but at least it is visible.

## Files expected to change

- `app/tasks/ollama_tasks.py` — requirements block.
- `app/services/build_tests.py` — endpoint-aware model-check filter.
- `app/routes/ideas.py` — repair cap.
- `tests/unit/test_build_tests.py`, `tests/integration/test_build.py`, `tests/integration/test_repair_failing_tests.py`.
- `docs/ROADMAP.md`, `docs/ReleaseNotes.md`.

## Out of scope

- Auto-writing repairs, changing test assertions, editing files on the host, or a new escalation screen.
