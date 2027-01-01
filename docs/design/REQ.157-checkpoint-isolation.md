# REQ.157 — Per-target checkpoint isolation

Status: planned · Roadmap: R8 · Design: 2027-01-01

## Context / problem

`app/services/build_git.py:117-151` tags the shared parent repo `verified-vN` using a per-idea version number with `tag -f`, and `rollback_to_verified()` restores the highest `verified-vN` tag (`supervision_tasks.py:640-661`). When several child ideas share one build root (a release parent plus its slices), they overwrite each other's `verified-vN` checkpoint. An automatic rollback on proof failure (`release_pipeline.py:686-691`) can then restore a sibling child's tree instead of the failing child's last known-good state, discarding verified work.

## Proposed design

- Replace the single global `verified-vN` namespace with target- and commit-scoped tags: `verified/<target_slug>/v<N>/<short_sha>` (or `verified-<target_id>-v<N>-<short_sha>` if git ref rules require), where `target_slug` is derived from `BuildTarget.id` (or idea `reference_code` for legacy targets) and `<short_sha>` is HEAD at tag time. Keep a per-target `verified/<target_slug>/latest` pointer updated only by that target's own verified builds.
- `tag_verified(build_root, version, *, target_id, commit_sha)` writes both the immutable per-commit tag and the per-target `latest` ref; never uses `tag -f` across targets.
- `rollback_to_verified(build_root, *, target_id)` restores only that target's `latest` tree; if no tag exists for that target, refuse with a plain reason instead of falling back to another target's tag.
- `verified_versions(build_root, *, target_id)` lists versions for that target only. `supervision_tasks.tag_verified` and `release_pipeline` pass `target_id`; `checkpoint_write` records `target_id` and `commit_sha` in its metadata.
- **Automatic rollback across sibling children is disabled**: proof timeout or test failure records a plain reason and offers a manual "Restore last working version" action scoped to the failing child's target.
- One-time migration: scan existing `verified-vN` tags, map them to their target where metadata allows, and keep old tags untouched (no deletion) for manual recovery.

## Acceptance criteria

- [ ] Two children in one build root each retain their own `latest` checkpoint; tagging child B never overwrites child A.
- [ ] Rollback for child A restores child A's tree and never child B's or the parent's.
- [ ] No automatic rollback runs across sibling children; the user sees a plain reason and a scoped Restore action.
- [ ] Legacy `verified-vN` tags remain readable for manual recovery and do not break existing `verified_versions()` callers.
- [ ] Tests cover two targets sharing one repo and the missing-tag refusal path.

## Alternatives & risks

- Separate git worktrees per target give stronger isolation but require changing build-root mounting across web and workers; target-scoped tags restore safety without an infrastructure change.
- `tag -f` on a per-target `latest` ref remains necessary to advance that target's checkpoint, but is never shared across targets.
- Tag names must be valid git refs (no spaces, UUIDs are fine); use a slug helper and unit-test it.

## Files expected to change

- `app/services/build_git.py` — tag naming, `tag_verified`, `rollback_to_verified`, `verified_versions`, `checkpoint_write`.
- `app/tasks/supervision_tasks.py` — pass `target_id` to tag/rollback calls.
- `app/services/release_pipeline.py` — disable cross-sibling auto-rollback, scoped manual restore.
- `tests/` — shared-repo isolation tests.

## Out of scope

- Changing `BuildTarget` schema or build-root directory layout.
