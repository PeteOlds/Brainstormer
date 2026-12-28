# REQ.138 — Edit idea content → stale pipeline

Status: planned · Roadmap: Release Unassigned · Design: 2026-12-29

## Context / problem

`PATCH /api/v1/ideas/<uuid:idea_id>` lets the author or an instance admin edit `prompt_title`, `raw_content` and `structured_content`, and writes an `IdeaEdit` audit row for each change. Brief (`PRD_DOC`), Design (`DESIGN_DOC`) and Build (`BUILD_CODE`) results are stored in `secondary_action_results` with `executed_at`, remain `is_current=True`, and give no indication that they were generated from older idea text. A user can edit the idea and then present stale Brief/Design/Build output as current (D-09: model prose must never define how to run a build; staleness must be deterministic).

## Proposed design

- New pure helper `app/services/idea_staleness.py`:
  - `content_edit_cutoff(idea_id)` finds the newest `IdeaEdit.edited_at` whose `field` affects idea content: suffix after the last `.` is `raw_content` or `prompt_title`, or the field contains `structured_content.`. Comment flags (`comment:<id>:is_ignored`) and other metadata edits are excluded.
  - `staleness_for(idea, results)` compares that cutoff (ensured aware via `ensure_aware()` for SQLite naive datetimes) with `executed_at` of each current `PRD_DOC`, `DESIGN_DOC` and `BUILD_CODE` result. An artefact produced before the last content edit is stale; `PRD_DOC` being stale implies downstream artefacts are stale too.
- `GET /api/v1/ideas/<uuid:idea_id>` includes `stale` and `stale_reason` on each current artefact in `actions`, plus `content_edited_at` on the idea payload.
- No schema or migration change. No artefact is deleted, hidden, or blocked: View, Confirm, Start and Regenerate all stay enabled.
- Flutter `idea_detail_page.dart` shows a "Stale — based on an earlier version of this idea" badge on affected Brief/Design/Build tabs, with a Regenerate action that produces a new current version and clears the badge.

## Acceptance criteria

- [ ] Editing `raw_content`, `prompt_title` or `structured_content` marks current artefacts produced before that edit as `stale: true`; artefacts produced after stay current.
- [ ] Comment-flag or other non-content `IdeaEdit` rows never mark an artefact stale.
- [ ] Stale artefacts remain readable and usable (including confirming/writing an existing Build preview).
- [ ] Regenerating a stale artefact clears its stale flag; older versions stay available in version history.
- [ ] Works on both SQLite (naive datetimes) and Postgres (aware datetimes).

## Alternatives & risks

- **Explicit `content_version` / `stale_after` column on `ideas`:** clearer to query but needs an Alembic migration and a backfill; rejected because `IdeaEdit` already records the exact time and field of every content change.
- **Timestamp ties** (edit and run in the same second): break ties by treating `edited_at <= executed_at` as not stale only when the edit row ID is older, or add a 1-second tolerance so a just-finished run is not falsely flagged.
- **Prefixed chat edit fields** (`iterate.raw_content`): handled by matching the field suffix, so guided-refine/chat edits also mark stale when they change idea content.

## Files expected to change

- `app/services/idea_staleness.py` — new pure helper.
- `app/routes/ideas.py` — attach `stale` / `stale_reason` / `content_edited_at` to the detail payload.
- `flutter/lib/features/ideas/idea_detail_page.dart` (and `idea_models.dart`) — stale badge and Regenerate affordance.
- `tests/unit/`, `tests/integration/` — staleness helper and payload tests.

## Out of scope

- Auto-regenerating downstream artefacts after an edit, or invalidating stored build files on disk.
- Changing `IdeaEdit` auditing or version-retention rules.
