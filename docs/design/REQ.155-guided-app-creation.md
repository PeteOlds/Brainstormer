# REQ.155 — Guided "Create your app" journey

Status: planned · Roadmap: R6 · Design: 2027-01-01

## Context / problem

The primary goal of Brainstormer is that a non-technical user can turn an Idea into a working application. Today the UI exposes the vocabulary (Brief, Design, Build preview, Write files, Verify, Start, Open app) but not a path: `PIPELINE_STEPS = ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE")` in `app/tasks/ollama_tasks.py:1001` stops at an unwritten preview, the dialog says "Full pipeline queued", and the user must discover **Write files** themselves. "Open app" (`flutter/lib/features/ideas/idea_detail_page.dart:3023-3047`) only shows a copyable URL dialog, with no launcher or instruction, even though `openExternalUrl` already exists in `flutter/lib/features/settings/oauth_linking_web.dart`.

## Proposed design

- Add a **Create your app** guided checklist card at the top of Idea detail, derived from server state (`/api/v1/ideas/<id>` plus build/verification/test/app status):
  1. Brief (`PRD_DOC` current result)
  2. Design (`DESIGN_DOC` current result)
  3. Build preview (`BUILD_CODE` current preview)
  4. Write files (confirm-write completed for that preview)
  5. Verify (healthy verification for the written version)
  6. Start app (managed app running)
  7. Open app (launch URL in a browser tab via `openExternalUrl`, with a plain "Copy link / paste into your browser" fallback if launch fails)
- Each step shows one of: not started, running, done, failed (with the plain-language reason from BUG.191) and a single primary action. No developer terms (`PIPELINE_STEPS`, `prompt_run`, `manifest`) appear in the card.
- "Run full pipeline" queues PRD → Design → Build preview as today, then updates the checklist to point at **Write files** with a plain sentence ("Preview ready — check it, then click Write files"). A separate "Create your app" button on the card runs the full chain **including** confirm-write, verify and Start once the user has confirmed the preview (an explicit user confirmation is still required before files are written).
- The running indicator (REQ.135) is a persistent pill on the tab and on the checklist while any step is active, not a transient popup.

## Acceptance criteria

- [ ] A new user sees the numbered checklist on Idea detail and can reach a running app by clicking the active step at each point, without touching Admin or API docs.
- [ ] "Open app" calls `openExternalUrl` on web and shows a plain fallback when the browser blocks the launch.
- [ ] Running state persists across the 5 s poll and reload; no transient-only popup.
- [ ] Failures on any step show the plain reason and a Retry action (BUG.191).
- [ ] Flutter integration tests cover the checklist states and the Open app action.

## Alternatives & risks

- Auto-writing files without confirmation risks overwriting a user's repo; we keep explicit Write files confirmation.
- Chaining verify/start in one task would exceed Celery time limits; keep them as separate queued steps linked by version, with the checklist polling status.
- Launching a browser tab can be blocked by browser popup policy; the fallback instruction avoids a dead end.

## Files expected to change

- `flutter/lib/features/ideas/idea_detail_page.dart` — checklist card, running pill, Open app launcher.
- `flutter/lib/features/ideas/ideas_repository.dart` — status parsing for checklist steps.
- `app/routes/ideas.py` — expose current preview/write/verify/app state in detail payload if missing.
- `tests/ui/` — Flutter shell/integration coverage.

## Out of scope

- New database tables; the checklist is derived from existing results, verification rows, `PromptRun` and managed apps.
- Replacing the existing per-tab detailed views.
