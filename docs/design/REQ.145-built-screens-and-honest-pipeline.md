# REQ.145 — Built apps show the designed screen; pipeline results tell the truth

Status: planned · Roadmap: R5 · Design: 2026-12-21

## Context / problem

Review of IDEA-3638, IDEA-9419 and IDEA-7121 found three systemic gaps:

- Every app without a root route got the injected "App is running — upload an image" page, even when the Design described different screens. Health checks, UI smoke checks and users all saw the placeholder rather than the designed screen.
- The smoke runner marked `UI: …` rows PASSED on a plain GET of `/`; IDEA-7121's real page was `/instance_ports` and was never probed (404). IDEA-9419's "dashboard" was passed with no dashboard in the manifest. Verification likewise only polled `/`.
- Re-running a completed full pipeline returned SUCCESS in milliseconds (`_has_current_result` skips every step) with no hint that nothing was regenerated, while a failed BUILD_CODE step left the idea in SHIP (IDEA-5799 has no build but shows SHIP).

## Proposed design

1. **No placeholder for screen designs.** `build_file_helpers._inject_root_route(files, design=None)` returns without injecting when `build_manifest_checks.design_requires_ui(design)` is true. API-only designs keep today's fallback. Confirm-write passes the current DESIGN_DOC result into the helper. The existing lint already rejects a screen design with no reachable UI, so this cannot create a 404 app — it stops the placeholder from masking a build that should have been regenerated.
2. **Designed routes are probed.** A new pure helper `app/services/build_ui_paths.py` returns GET paths served by the build's entry-app import graph that render a template or return HTML; it returns `[]` for API-only designs. The smoke runner (`test_tasks.py`) uses it for `UI: …` rows: all listed paths must answer 2xx/3xx, otherwise the row is FAILED with the path and status. Liveness rows (`app responds`, `main screen`) still use `/`. `verify_build` probes the same paths against the app's open URL; a failed screen probe marks verification `failed` with a plain message and keeps boot-repair/notification behaviour.
3. **Honest pipeline activity.** When a full-pipeline parent has every artefact already, it is still marked SUCCESS but its `error`/`error_category` carry the note `skipped: …` and the list of current artefacts. Admin activity serializes this already; the Flutter activity row shows the note in neutral styling for `error_category == 'skipped'` (errors remain red).
4. **No SHIP on failed BUILD_CODE** (BUG.176). `run_pipeline_step` remembers the status before the BUILD_CODE transition and restores it when a step fails, leaving an `IdeaStatusHistory` row (`SHIP -> MAP`/`SCOPE`) so the audit trail explains the move. A simultaneous user-driven status change is never overwritten.

## Acceptance criteria

- [ ] Confirming a build whose Design describes screens never writes `_brainstormer_home`/`_brainstormer_upload`; API-only builds still get the home page.
- [ ] UI smoke rows fail with a named path when a designed screen is missing; liveness rows still pass on `/`.
- [ ] Verification reports `failed` when the app boots but its designed screen does not respond; API-only builds stay healthy.
- [ ] A no-op full pipeline shows SUCCESS plus "skipped: PRD_DOC, DESIGN_DOC, BUILD_CODE already generated" in Admin → Activity (web and Flutter).
- [ ] A failed BUILD_CODE step leaves the idea in its pre-pipeline status with a status-history row, and the parent run still reports the step's error.

## Alternatives & risks

Reusing `PromptRun.error` for a success note avoids a schema migration and works with the existing activity API; the risk is confusing a note with an error, mitigated by the explicit `skipped` category and neutral UI styling. Probing screen paths adds a few HTTP requests per verification; only GET routes from the entry app are probed, capped at six. Old written builds keep their old verification records until re-verified.

## Files expected to change

- `app/services/build_file_helpers.py`, `app/tasks/ollama_tasks.py` — design-aware root injection.
- `app/services/build_ui_paths.py` (new) — designed-route extraction.
- `app/tasks/test_tasks.py`, `app/tasks/supervision_tasks.py` — screen probes and honest results.
- `app/tasks/ollama_tasks.py`, `flutter/lib/features/admin/activity_page.dart` — skip note.
- Tests under `tests/unit/`, `tests/integration/`, plus `VERSION`, `tokens.dart`, roadmap and release notes.

## Out of scope

- Regenerating old artefacts automatically; re-running the pipeline still requires an explicit action.
- Changing the model retry budget or prompts.
- Styling or content of generated apps beyond the injected placeholder rule.
