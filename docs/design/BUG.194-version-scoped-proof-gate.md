# BUG.194 — Version-scoped proof gate

Status: planned · Roadmap: R7 · Design: 2027-01-01

## Context / problem

`app/tasks/supervision_tasks.py:669-677` enqueues exactly one `auto-verify` `TestRun` per idea (`count() == 0`). `app/services/release_pipeline.py:580-595` requires an `auto-verify` `TestRun` whose `started_at >= written_at` (the `SecondaryActionResult.executed_at` of the current written build). On the **second** written build of the same idea — boot-repair confirm, incremental release slice, or retry after failure — no new `auto-verify` run is queued, so `_proof_state()` returns `"waiting"` forever (`release_pipeline.py:680-685, 933-964`). Stale `FAILED` `IdeaTest` rows from earlier versions also cause false proof failures and automatic rollback (`release_pipeline.py:608-627, 686-691`).

## Proposed design

- Add a nullable `build_version_id` (GUID, FK to `secondary_action_results.id`, indexed) to `test_runs` via Alembic migration. Backfill existing `auto-verify` rows by matching `started_at >= executed_at` of the nearest preceding written `BUILD_CODE` result; leave unmatched rows NULL.
- `run_idea_tests(..., triggered_by="auto-verify")` receives `build_version_id` and stores it on the `TestRun`; duplicate check becomes `TestRun.query.filter_by(idea_id=..., triggered_by="auto-verify", build_version_id=version_id).count() == 0`.
- `_proof_state()` selects `auto-verify` runs for `build_version_id == build_row.id` (falling back to `started_at >= written_at` only for legacy NULL rows). Stale `IdeaTest` failures are evaluated by `last_run_at >= written_at`, ignoring earlier-version failures.
- Bound the proof wait: `release_pipeline` tracks when the version was written and, after `PROOF_WAIT_SECONDS` (default 3600, env-overridable), records a plain `"proof timed out waiting for verification/tests"` reason instead of ticking forever. No automatic rollback on timeout; the user can Re-verify or Run tests.

## Acceptance criteria

- [ ] Writing a second version of the same idea queues a new `auto-verify` `TestRun` tied to that version.
- [ ] `_proof_state()` reaches `"ready"` on the second written build when verification is healthy and current tests pass.
- [ ] A `FAILED` `IdeaTest` from version 1 does not block proof for version 2.
- [ ] A never-starting auto-verify run produces a plain timeout reason within the bound instead of an infinite wait.
- [ ] Migration upgrades cleanly on Postgres and SQLite; `test_runs.to_dict()` includes `build_version_id`.

## Alternatives & risks

- Timestamp-only matching avoids a migration but is ambiguous when two writes occur within the same second and still relies on wall-clock ordering; a version FK is unambiguous.
- Legacy NULL `build_version_id` rows fall back to the existing timestamp rule, so in-flight releases survive upgrade.
- Automatic rollback stays disabled on proof timeout to avoid discarding sibling children's work (see also REQ.157).

## Files expected to change

- `app/models/idea_test.py` — `build_version_id` column and `to_dict()`.
- `migrations/versions/<rev>_bug194_test_run_build_version.py` — Alembic migration.
- `app/tasks/supervision_tasks.py` — version-scoped auto-verify enqueue.
- `app/tasks/test_tasks.py` — persist `build_version_id`.
- `app/services/release_pipeline.py` — version-scoped proof state, stale-check filter, bounded wait.
- `tests/` — second-write and stale-check regression tests.

## Out of scope

- Changing test execution semantics or the verification guide.
