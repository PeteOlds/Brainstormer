# REQ.148 — Update Prompts list

Status: planned · Roadmap: Release Unassigned · Design: 2026-12-29

## Context / problem

`flutter/lib/features/prompts/prompts_page.dart` renders each prompt as `<title>` with a subtitle of `provider · modelName · active/paused`. The backend `GET /api/v1/prompts` already returns `is_active`, `provider`, `model_name` and `run_stats` (`run_count`, `failure_count`, `pending_run`, `last_run_status`), and `GET /api/v1/admin/prompts/health` returns 7-day `discard_pct`, but the list offers no keyword search, no state filter wired to the UI, and no run or discard counts. Example target line: `Potential Applications — 163 runs / 3 failures (87% discarded, 7d)`.

## Proposed design

- `GET /api/v1/prompts` (`app/routes/prompts.py`): add case-insensitive `q` search over `title`, `provider` and `model_name`; keep the existing `is_active` filter and server-side `total`/`page`/`pages` pagination (`limit` stays capped). Never re-slice on the client.
- `PromptSummary` / `PromptsRepository.list({String? q, bool? isActive})` in `flutter/lib/features/prompts/`: parse `runCount`, `failureCount`, `pendingRun`, `lastRunStatus` and pass the filters as query params.
- `PromptsPage` gains a search field and an Active / Paused / All filter above the list; `_PromptTile` expands the top line to `<title> — N runs / F failures` and shows `D% discarded (7d)` in the subtitle. `discard_pct` comes from one batched call to `/api/v1/admin/prompts/health` per list refresh (or `null` for admins without health data), so there is no N+1 request.
- Counts are explicitly labelled: `run_count` and `failure_count` are lifetime `PromptRun` aggregates from `PromptConfig.run_stats()`; `discard_pct` is the existing 7-day `Idea.status == DROP` ratio from `_prompts_health()`.

## Acceptance criteria

- [ ] Typing a keyword filters by prompt title, provider or model name; combining it with Active/Paused works server-side.
- [ ] Each row shows its run count, failure count and 7-day discard percentage when available, with clear wording of the time window.
- [ ] A prompt with zero runs shows `0 runs / 0 failures` and no discard percentage (no divide-by-zero).
- [ ] Non-admin users still see the same read-only list without admin controls.
- [ ] Pagination uses `total`/`pages` from the API; one health request per refresh, no per-row queries.

## Alternatives & risks

- **Per-prompt health endpoint:** rejected as an N+1 pattern on a list screen; the batched `/admin/prompts/health` aggregate already exists.
- **Mixing windows without labels:** showing lifetime runs next to 7-day discard could mislead. Both windows are labelled in the UI; if a single window is wanted later, extend `PromptConfig.run_stats()` with a 7-day count (no migration).
- **Searching encrypted `prompt_body`:** body text is encrypted at rest and not searchable with SQL `ILIKE`; search is limited to title, provider and model name as requested.

## Files expected to change

- `app/routes/prompts.py` — `q` filter on `GET /api/v1/prompts`.
- `flutter/lib/features/prompts/prompts_repository.dart`, `prompt_models.dart`, `prompts_page.dart` — search/filter controls, stats parsing and display.
- `tests/unit/`, `tests/integration/`, `flutter/test/` — keyword/state filter tests and Flutter widget tests.

## Out of scope

- Changing the prompt dashboard or `/admin/prompts/health` scoring/flags.
- Adding new run-level metrics beyond `run_stats` and existing 7-day `discard_pct`.
