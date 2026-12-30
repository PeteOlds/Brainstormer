# REQ.152 — Local Git checkpoints and observable proof gates

Status: planned · Roadmap: R5 · Design: 2026-12-30

## Context / problem

`build_root` directories have no local Git history, so incremental fixes across a
release cannot be diffed or rolled back cleanly on disk. In
`app/services/release_pipeline.py`, `_process_test()` only calls `_seed_build_tests()`
and marks `test = "done"` — it does not wait for `verify_build` (queued in
`_write_confirmed_build`) or the auto-triggered `run_idea_tests` (`triggered_by=
"auto-verify"`, `app/tasks/supervision_tasks.py:640-666`). A release can therefore be
marked done while its generated app fails to boot or fails its smoke checks.

## Proposed design

- **Local Git checkpoints** in a new `app/services/build_git.py`:
  - `ensure_local_repo(build_root)`: `git init -b main`, local `user.name` /
    `user.email` (`brainstormer` / `brainstormer@localhost`), and write `.gitignore`
    if absent (same ignore set as BUG.189); no remote is configured. Uses the
    out-of-band `subprocess.run` pattern from `app/tasks/github_tasks.py`.
  - `checkpoint_write(build_root, label)` after `write_manifest()` in
    `_write_confirmed_build()`: `git add -A` and commit `feat(<label>): build vN`,
    returning the short SHA or a warning when git is unavailable.
  - `tag_verified(build_root, version)` on `verify_build` healthy, and
    `rollback_to_verified(build_root)` restoring the last `verified-vN` tag via
    `git checkout -- .` / `git clean -fd` (respecting `.gitignore`), exposed as a
    rollback button on the Build tab for failed verification and used by the release
    pipeline on a failed child write. All paths stay confined to `build_roots()`.
- **Proof gate in `release_pipeline.py`:**
  - Add `verifying` and `testing` sub-states to the `build`/`test` phases.
  - `_process_test()` polls, across ticks:
    1. the written version's `result_data["verification"]["state"]`
       (`healthy` / `failed` / `pending`), and
    2. the latest `TestRun` for that idea with `triggered_by="auto-verify"` created
       after the build version's `executed_at` (`passed`, `failed`, `skipped`,
       `error`).
  - `test = "done"` only when verification is `healthy` and the test run finished
    with no failed checks (contract failures always count). Otherwise `test =
    "failed"` with a plain reason and `entry["reason"]`, leaving the release
    `in_progress` with per-idea reasons. A failed child triggers
    `rollback_to_verified()` before the next child previews.
  - `TICK_SECONDS` (20) and `MAX_REPORT` (60) stay unchanged; polling is bounded
    by the existing release tick loop.
- **Proof in `BUILD_REVIEW`:** `build_review_context()` attaches the verification
  state, log tail and test-run counts/evidence so the reviewer cites real
  failing-to-passing proof (REQ.151).

## Acceptance criteria

- [ ] Confirmed writes create a local Git commit in `build_root`; healthy verification adds a `verified-vN` tag.
- [ ] `rollback_to_verified()` restores the last verified tree without touching `.git`, `.venv/` or ignored files.
- [ ] Release `test` phase marks a child `done` only after `verification.state == "healthy"` and a completed post-write `TestRun` with zero failures.
- [ ] A failed child shows a plain reason in Per-idea progress, rolls back to the last verified checkpoint, and does not block later children.
- [ ] `BUILD_REVIEW` context includes actual verification and test evidence when present.
- [ ] Git failure (binary absent) degrades to a recorded warning, not a failed build; full suite passes.

## Alternatives & risks

- *Push checkpoints to GitHub on every write* — rejected; GitHub push is a
  deliberate Scale/release action (BUG.189) and would leak work-in-progress.
- *Synchronous verify/test inside the write task* — would exceed Celery time limits
  and duplicate `verify_build`; polling across ticks is safer.
- Risk: `git init` in an existing non-git `build_root` must not overwrite a user's
  remote or history; `ensure_local_repo()` is a no-op when `.git` already exists.
- Risk: rollback discards unverified local edits made after the last checkpoint;
  the release UI must state that plainly before triggering rollback.

## Files expected to change

- `app/services/build_git.py` (new), `app/services/release_pipeline.py`,
  `app/tasks/ollama_tasks.py`, `app/tasks/supervision_tasks.py`,
  `app/services/build_review_context.py`
- `flutter/lib/features/ideas/` (rollback action on Build tab)
- `tests/unit/test_build_git.py`, `tests/unit/test_release_pipeline.py`

## Out of scope

- Pushing or syncing local checkpoints with GitHub (BUG.189 handles that separately).
- Changing `verify_build` failure classification or repair loops.
