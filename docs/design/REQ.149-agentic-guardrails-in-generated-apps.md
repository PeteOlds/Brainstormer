# REQ.149 — Agentic guardrails in every generated app

Status: planned · Roadmap: R5 · Design: 2026-12-30

## Context / problem

Every generated build ships a server-authored `AGENTS.md` from
`app/services/build_agents.py`, but it only lists stack, first 25 paths and generic
commands. It does not carry the Design Contract, derived runbook, assigned port or
explicit "do not touch" invariants. Generated repos also have no `.opencode/`
subagents or V2 permission file, so a user who opens the built app in OpenCode for
follow-up vibe coding has no read-only reviewer, no discovery agent and no guardrails
against destructive shell commands or rewriting working screens.

## Proposed design

- **Contract-backed `AGENTS.md`:** extend `render_agents_md(files, target_name,
  design=None, runbook=None)` in `app/services/build_agents.py`:
  - keep the deterministic stack/layout/commands section (derived, never model prose);
  - append `### Authoritative contract` from typed `screen_specs`, `entity_specs` and
    `endpoint_specs` via `app/services/design_contract.py`, capped so the file stays
    short (~80 lines);
  - append `### Invariants` with SQLite `SQLALCHEMY_DATABASE_URI`, the assigned port
    when known, "keep working routes and screens intact", and "verify with the test
    command before declaring done".
- **Scaffold `.opencode/` deterministically** in a new
  `app/services/build_opencode_config.py` (server-authored, never emitted by the model):
  - `.opencode/agent/reviewer.md`: `mode: subagent`, `tools: {write: false, edit: false,
    bash: false}`; audits `git diff` for regressions, auth/SQLite hazards and missing
    tests against `AGENTS.md`, ordered by severity.
  - `.opencode/agent/explorer.md`: `mode: subagent`, same read-only tools; maps routes,
    imports and existing screens without editing files.
  - `opencode.json`: V2 `permission` block allowing `read`, bounded `edit`/`write`
    inside the repo, and `bash` for test/lint commands only, with `ask` for anything
    outside the workspace and `deny` for `rm -rf`, `git push --force`, DB deletion and
    credential reads. Kept generic (no model IDs or secrets), so it works for Ollama
    and hosted OpenCode alike.
  - `.gitignore`: `.venv/`, `venv/`, `__pycache__/`, `*.pyc`, `node_modules/`, `dist/`,
    `*.db`, `*.sqlite3`, `logs/`, `.pytest_cache/`, `.opencode/worktrees/`.
- **Injection points:** `_finalise_build()` in `app/tasks/ollama_tasks.py` (preview,
  replacing any model `AGENTS.md`), `_write_confirmed_build()` (confirm-write, after
  port allocation so the real port is in `AGENTS.md`), and `repair_written_build()`
  (`app/services/build_repair.py`, so older written apps gain the scaffold on
  Re-verify). Never overwrite a user-authored `.opencode/agent/*.md` on disk during
  incremental writes: add only missing files.
- **Lint:** `app/services/build_manifest_checks.py` exempts `.opencode/**` and
  `opencode.json` from the 300-line source cap (config/markdown already covered by
  `LONG_FILE_EXTENSIONS`), and keeps all path-safety checks intact.

## Acceptance criteria

- [ ] A new BUILD_CODE preview and confirmed write contain `AGENTS.md`, `.gitignore`,
  `opencode.json`, `.opencode/agent/reviewer.md` and `.opencode/agent/explorer.md`.
- [ ] `AGENTS.md` contains the current Design Contract entries and derived run commands, and never model-invented run instructions.
- [ ] `opencode.json` denies destructive commands and out-of-workspace writes; both subagents declare read-only tools.
- [ ] Incremental writes and `repair_written_build()` add missing scaffold files without overwriting user edits to existing agent files.
- [ ] All generated scaffolding passes `check_manifest_files()` and `python scripts/check_no_external_calls.py`.

## Alternatives & risks

- *Let the model author the subagents* — rejected; D-09 says derived instructions only,
  and local models produce truncated or permission-less files.
- *Use the newer `.opencode/agents/` plural directory* — the installed CLI convention in
  this repo is `.opencode/agent/` (see `app/services/opencode_backend.py:140`); follow
  that so both local runs and OpenCode sessions discover the agents.
- Risk: OpenCode free tier rejects `--agent`; these files affect interactive and
  worktree runs, not the sandbox JSON path (`OPENCODE_SANDBOX_AGENT=""`).

## Files expected to change

- `app/services/build_agents.py`, `app/services/build_opencode_config.py` (new)
- `app/tasks/ollama_tasks.py`, `app/services/build_repair.py`,
  `app/services/build_manifest_checks.py`
- `tests/unit/test_build_agents.py`, `tests/unit/test_build_opencode_config.py`

## Out of scope

- Model-specific OpenCode provider/model settings or API keys in `opencode.json`.
- Changing the Flask Brainstormer repo's own `.opencode/` config.
