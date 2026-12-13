# REQ.132 — Apply Guided Refine snapshot to the idea

Status: planned · Roadmap: R4 · Design: 2026-12-13

## Context / problem

A Guided Refine session (REQ.124) stores its snapshot as the current
REFINE result and displays it in the panel, but the idea's own fields
are deliberately untouched (additive). Nothing consumes the snapshot:
downstream actions build context from the idea's structured fields,
and prior analyses are summarised by key names only
(`action_context.py`), so the refined elevator pitch / audience / value
proposition / monetization never reach the Brief, Design or analyses.
There is also no UI path to apply it: the backend edit endpoint exists
but Flutter never calls it for this. Users must currently ignore the
snapshot or hand-copy values through tooling they don't have.

## Proposed design

**Backend: no new endpoint.** Reuse `PATCH /api/v1/ideas/<id>`
(`update_idea_content`): it merges `structured_content` into the
idea's existing fields, writes audited `IdeaEdit` rows per changed
field, and already enforces owner-or-instance-admin. The snapshot's
four keys (`elevator_pitch`, `target_audience`,
`core_value_proposition`, `monetization_strategy`) are exactly the
structured-content keys the merge handles.

**Flutter:**

1. Carry current structured values in the detail model:
   `IdeaSummary.structuredContent` parsed from `structured_content`
   (the detail endpoint already returns it via
   `to_dict(include_content=True)`; list payloads without it default
   to `{}`).
2. On the snapshot card in `_guidedRefineSection`, add an
   **Apply to idea** `FilledButton` (key `guided_refine_apply`),
   shown when a snapshot exists and the snapshot differs from the
   idea's current structured fields. Visibility: owner
   (`createdById` == current user) or instance/site admin via
   `currentUserProvider`; the backend enforces regardless and its
   403 surfaces as a snackbar.
3. Tapping opens a confirm dialog listing per-field diffs
   (current → snapshot; unchanged fields omitted). Confirm calls
   `IdeasRepository.applyStructuredFields(id, fields)` →
   `PATCH` with only the changed snapshot fields. On success:
   snackbar "Refined snapshot applied to this idea", detail provider
   invalidated/refetched, button becomes **Applied** (disabled)
   because snapshot now equals current fields.
4. Seed the panel from the current REFINE result on detail load
   (it's already in `detail.actions`), so the snapshot card and its
   applied state survive a page reload instead of resetting.

**Downstream effect (intended):** after applying, Brief/Design/
analyses read the refined fields through `build_idea_context`
structured content. Existing documents are untouched; rerunning
Brief/Design supersedes as versioned versions, per existing rules.

## Acceptance criteria

- [ ] Applying a snapshot updates exactly the four snapshot fields
      (changed ones only), preserves other structured keys, and
      writes `IdeaEdit` audit rows.
- [ ] Non-owner/non-admin users cannot apply (backend 403 surfaced);
      the button is hidden for them.
- [ ] Confirm dialog shows accurate old → new diffs; cancelling
      changes nothing.
- [ ] After apply + reload, the snapshot card shows the applied
      state and a rerun Brief reflects the refined pitch/audience.
- [ ] Guided Refine snapshot creation itself is unchanged (still
      additive until Apply is pressed).

## Alternatives & risks

- *Auto-apply on Stop:* rejected — surprised edits to a live idea,
  and the snapshot is meant to be reviewed first (REQ.124 design).
- *Feed snapshot values into `build_idea_context` prior analyses:*
  rejected for this slice — applying to the fields is the canonical
  path and keeps one source of truth; context change can be a
  follow-up if unapplied snapshots should still inform runs.
- Risk: structured keys on very old ideas may differ; merge only
  overwrites the four snapshot keys present, so nothing is lost.

## Files expected to change

- `flutter/lib/features/ideas/idea_models.dart` — `structuredContent`
  on `IdeaSummary` (+ freezed regen).
- `flutter/lib/features/ideas/ideas_repository.dart` —
  `applyStructuredFields` (PATCH merge).
- `flutter/lib/features/ideas/idea_detail_page.dart` — Apply button,
  diff dialog, applied state, seed panel from current REFINE result.
- Tests: repository payload test, diff-helper unit tests, widget
  test for button visibility/label; backend PATCH merge already
  covered — extend with a snapshot-shaped payload case if missing.

## Out of scope

- Applying snapshots from the Analysis tab REFINE row (panel only).
- Auto-rerunning Brief/Design after apply (user decides, per the
  post-refine guidance: wording-only vs material changes).
- Migration/configuration: none.
