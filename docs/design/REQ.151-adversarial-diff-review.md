# REQ.151 — Adversarial diff reviewer gate before write

Status: planned · Roadmap: R5 · Design: 2026-12-30

## Context / problem

Today the same `BUILD_CODE` call plans, edits and self-certifies its manifest. Its
only checks are mechanical (lint, Python AST, contract routes). `BUILD_REVIEW`
(`app/prompt_templates/build_review.txt`, `app/services/build_review_context.py`) runs
after files are written, summarises progress and never sees the actual diff or test
results. There is no fresh-context, read-only adversarial check for regressions,
scope creep, auth/SQLite hazards or missing acceptance coverage before the user clicks
**Write files**.

## Proposed design

- **Diff builder** in `app/services/build_review_context.py`: add
  `manifest_diff_context(build_root, manifest_files)` using `difflib.unified_diff`
  (same bounded style as `app/services/build_version_diff.py`) between
  `existing_repo_files(build_root)` and the candidate manifest. Cap per-file diff
  lines (200) and total chars (6,000); label new files clearly.
- **Audit schema** in `app/schemas/ollama_schemas.py`: `BuildAuditOutput` with
  `verdict: Literal["pass", "warn", "block"]`, `regressions: List[str]`,
  `hazards: List[str]`, `test_gaps: List[str]`, `summary: str`, all short strings.
  New prompt `app/prompt_templates/build_audit.txt` (registered in
  `app/services/internal_prompts.py` and `prompt_templates.py`) instructing a
  read-only reviewer to order findings by those three buckets using only the diff,
  Design Contract, `USER REQUIREMENTS`, `non_goals` and generated `tests`.
- **Separate role, separate task:** add action `BUILD_AUDIT` (registry entry in
  `app/services/secondary_actions.py` with `model_role="analysis"`; add to the
  `actiontype` enum via psql `ALTER TYPE ... ADD VALUE` + `flask db stamp` per
  `AGENTS.md`). Run it on the `analysis` queue between `preview_ready` and `writing`
  in `app/services/release_pipeline.py` (`auditing` sub-state), and from the Build
  tab's preview action for phased/full-pipeline flows. A reviewer model therefore
  gets a fresh context window and, when configured differently from `code`, a
  different model.
- **Outcome handling:**
  - `block` → reject the preview, feed the ordered blockers into one BUILD_CODE
    regeneration retry (mirroring the existing `lint_attempt` pattern), then fail
    with `<BUILD_AUDIT>: <reasons>` if still blocked; no unapproved preview is written.
  - `warn` or `pass` → store `audit_findings` (verdict + lists + audited model) on
    the current `BUILD_CODE` preview `result_data`; render them on the Build tab
    preview card before **Write files** (Flutter Build screen).
  - Timeout or provider failure → degrade to `warn` with a plain note, never block
    a build that already passed deterministic checks.
- **Post-write review enrichment:** `build_review_context()` attaches the latest
  `TestRun` summary (passed/failed/skipped and evidence lines) when a test run
  exists for the written version, so `BUILD_REVIEW` cites real outcomes.

## Acceptance criteria

- [ ] `manifest_diff_context()` produces a bounded unified diff between repo files and a candidate manifest.
- [ ] `BUILD_AUDIT` resolves to the `analysis` role/queue and has a Pydantic-validated structured output.
- [ ] A `block` verdict triggers at most one BUILD_CODE regeneration; still-blocked previews are rejected with ordered reasons.
- [ ] `warn` findings appear on the Build preview card before Write files; timeouts degrade to `warn` rather than failing the run.
- [ ] Phased, full-pipeline and release builds all pass through the gate; `BUILD_REVIEW` shows test-run evidence when present.
- [ ] Postgres `actiontype` enum includes `BUILD_AUDIT` (verified with `flask db heads` and a live insert), and full suite passes.

## Alternatives & risks

- *Run the audit inline inside BUILD_CODE* — risks `SECONDARY_SOFT_TIME_LIMIT` on
  local Ollama and causes a code/analysis model swap in one task; rejected.
- *Use only deterministic checks* — cannot detect scope creep or broken UX flows
  that compile cleanly.
- Risk: extra analysis call increases cost/latency per build; bounded diff and a
  single retry cap keep it predictable, and the timeout fail-open path protects
  slow hosts.
- Risk: enum ADD VALUE is not transactional in older Postgres; follow the documented
  autocommit psql + `flask db stamp` sequence.

## Files expected to change

- `app/schemas/ollama_schemas.py`, `app/prompt_templates/build_audit.txt`,
  `app/services/internal_prompts.py`, `app/services/prompt_templates.py`,
  `app/services/secondary_actions.py`, `app/services/build_review_context.py`
- `app/services/release_pipeline.py`, `app/tasks/ollama_tasks.py`,
  `app/routes/ideas.py` (preview action), `migrations/versions/<rev>_build_audit_enum.py`
- `flutter/lib/features/ideas/` (Build preview findings card)
- `tests/unit/test_build_audit.py`, `tests/integration/test_build.py`

## Out of scope

- Letting the reviewer edit code directly; it is read-only by design.
- Automatic approval or auto-write based on a `pass` verdict; human confirmation stays required.
