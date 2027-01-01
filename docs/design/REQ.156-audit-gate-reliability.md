# REQ.156 — Reliable diff-audit gate

Status: planned · Roadmap: R7 · Design: 2027-01-01

## Context / problem

The REQ.151 reviewer gate is intended to compare a build preview against the Design Contract, `USER REQUIREMENTS` and generated tests. In practice `manifest_diff_context()` (`app/services/build_review_context.py:128-193`) treats server-authored scaffold (`AGENTS.md`, `.gitignore`, `opencode.json`, `.opencode/agent/*`) as "NEW FILE", consuming the `MAX_AUDIT_CHARS = 9000` budget (`app/services/build_audit.py:19,71-72`) so requirements and test names are routinely truncated. `release_pipeline.py:435-449` passes `audit_final=True` on the first audit, disabling the one-regeneration path intended for reviewer findings. `idea_detail_page.dart:1348-1355` enables **Write files** while the audit is still in flight, and `_audit_fail_open()` (`app/tasks/ollama_tasks.py:131-172`) marks the `PromptRun` SUCCESS on config failure, hiding a broken gate as a mild WARN.

## Proposed design

- **Scaffold-free diff:** `manifest_diff_context()` takes an `exclude_paths` set from `app/tasks/ollama_tasks.py` scaffold constants; excluded files are omitted from hunks and from the NEW FILE count. Reserve explicit character budgets in `audited_context` (e.g. diff ≤ 4500, requirements ≤ 2000, design contract ≤ 1500, tests ≤ 1000) and append a short `TRUNCATED` marker only when a section actually overflows, never dropping `USER REQUIREMENTS` or generated test names first.
- **Regeneration path:** remove `audit_final=True` from the first release audit in `release_pipeline.py`; keep a single regeneration cap so one reviewer finding can be fed back to `BUILD_CODE` without an unbounded loop.
- **Gate ordering:** expose `audit_status` (`not_run` / `running` / `passed` / `findings` / `unavailable`) on the current preview payload and disable **Write files** in Flutter while `running`, with the text "Checking the build…".
- **Honest fail-open:** `_audit_fail_open()` marks the `PromptRun` FAILED with the real config error, stores a visible `audit_unavailable` warning on the preview with a "Retry check" action, and never presents a failed audit as a passed one. Release proof treats `unavailable` as a plain blocker with a Retry action, not SUCCESS.

## Acceptance criteria

- [ ] Audit context contains no scaffold files and always includes `USER REQUIREMENTS` and generated test names for a typical ≤25-file preview.
- [ ] First release audit may regenerate the preview once on reviewer findings, capped at one.
- [ ] **Write files** is disabled with a plain message while `BUILD_AUDIT` is running.
- [ ] Config failure marks the audit `PromptRun` FAILED and shows a Retry check in the UI; it is never reported as SUCCESS.
- [ ] Unit tests cover budget priority, regeneration cap and fail-open status.

## Alternatives & risks

- Raising `MAX_AUDIT_CHARS` alone does not fix model-context cost on local Ollama; scoped budgets are cheaper and keep the analysis role fast.
- Keeping `audit_final=True` avoids a second ~20 min OpenCode run but leaves reviewer findings unactioned; one capped regeneration balances cost and correctness.

## Files expected to change

- `app/services/build_review_context.py` — scaffold exclusion and section budgets.
- `app/services/build_audit.py` — section budget constants.
- `app/services/release_pipeline.py` — remove `audit_final=True`, treat `unavailable` honestly.
- `app/tasks/ollama_tasks.py` — `_audit_fail_open` status and preview metadata.
- `flutter/lib/features/ideas/idea_detail_page.dart` — in-flight audit gate state.
- `tests/` — context budget and fail-open tests.

## Out of scope

- Replacing the Pydantic audit schema or the read-only `.opencode/agent/reviewer.md` role.
