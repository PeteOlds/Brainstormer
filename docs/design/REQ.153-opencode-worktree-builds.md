# REQ.153 — Native OpenCode worktree mode for BUILD_CODE

Status: planned · Roadmap: R5 · Design: 2026-12-30
Blocker: RM-004 (OpenCode attach-mode auth) must be verified first.

## Context / problem

`app/services/opencode_backend.py` runs `opencode run --format json` with a single
composed prompt and parses NDJSON text events. For `BUILD_CODE` that forces a 60 KB
JSON manifest out of an agentic CLI with no repo tools, no diff visibility and no
subagents. Users who click OpenCode on a generated app get the full role-separated
workflow described in REQ.149, but Brainstormer's own OpenCode builds do not use it.

## Proposed design

- **Ephemeral worktree per BUILD_CODE preview** in `app/services/opencode_backend.py`
  + new `app/services/opencode_worktree.py`:
  - Require `workspace == "repo"` and a local (non-attach) run, or an attached server
    with a confirmed shared workspace. Use `git worktree add --detach <tmp>/wt <HEAD>`
    from a bare clone/working copy of `build_root` confined under `OPENCODE_BUILD_ROOTS`.
  - Pre-populate REQ.149's `AGENTS.md`, `.opencode/agent/reviewer.md`,
    `.opencode/agent/explorer.md`, `opencode.json` and `.gitignore` in the worktree.
  - Cleanup in `finally`: `git worktree remove --force` + remove the temp clone,
    always leaving `build_root` untouched.
- **Permissioned agentic run:**
  - Invoke `opencode run --format json` with `cwd=<worktree>`, curated `_clean_env()`
    and a prompt that (1) inspects the worktree using `@explorer`, (2) implements the
    Design Contract slice from `SUPPORTING_MATERIAL` (REQ.150), (3) runs the derived
    fast test command, and (4) invokes `@reviewer` on `git diff` before finishing.
  - `opencode.json` denies out-of-workspace writes, destructive shell commands and
    credential reads; OpenCode never receives Brainstormer's `SECRET_KEY`,
    `FERNET_KEY` or `DATABASE_URL` because `_clean_env()` filters them.
- **Harvest back to Brainstormer's contract:**
  - Read `git status --porcelain` and `git diff` in the worktree, build
    `BuildCodeOutput` from added/modified files (excluding ignored paths and
    `.git`), patch into the existing `_finalise_build()` mechanical checks, contract
    route gate, REQ.151 audit and human **Write files** confirmation.
  - Test evidence from the worktree run is appended to generated `tests` only where
    it matches an actual implementation; no invented results.
- **Failure and fallback:** if `git` is unavailable, attach mode is active with no
  shared workspace, or harvesting yields no files, fall back to the existing
  single-shot JSON path with a logged `opencode_worktree_fallback` reason.

## Acceptance criteria

- [ ] With `provider=opencode` and a configured repo workspace, BUILD_CODE runs inside an isolated worktree and leaves `build_root` unchanged until Write files.
- [ ] `@explorer` and `@reviewer` agent files and `opencode.json` permissions are present in the worktree.
- [ ] Changed files are harvested into `BuildCodeOutput`, pass `_finalise_build()` and contract checks, and are written only after user confirmation.
- [ ] Worktrees and temp clones are always removed, including on timeout or error.
- [ ] No application secrets appear in the OpenCode subprocess environment; fallback to the existing JSON path works when git/attach conditions are unmet.
- [ ] Both phased and full-pipeline builds route through `enqueue_generation()` on the `opencode` queue and pass the full suite.

## Alternatives & risks

- *Give the `BUILD_CODE` JSON prompt shell/read tools* — breaks schema reliability and
  path confinement; worktree execution keeps the server-side manifest contract intact.
- *Run OpenCode directly in `build_root`* — would write files before user
  confirmation, violating the preview/write model; rejected.
- Risk: OpenCode CLI v2.0.x has no `--dir` flag for attached servers; local runs
  use subprocess `cwd`, attached runs need RM-004 resolved first.
- Risk: long worktree runs can hit `OPENCODE_TIMEOUT` (1500s); harvested partial
  work is discarded on failure, and the fallback path remains available.

## Files expected to change

- `app/services/opencode_backend.py`, `app/services/opencode_worktree.py` (new),
  `app/tasks/ollama_tasks.py`, `app/config.py`
- `tests/unit/test_opencode_worktree.py`, `tests/unit/test_opencode_backend.py`
- `docs/opencode-workflow.md` (pointer to generated-app agentic config)

## Out of scope

- OpenCode worktree execution for non-build actions (PRD, Design, chat, analysis).
- Changing the `opencode` queue topology or `OPENCODE_SANDBOX_AGENT` escape hatch.
