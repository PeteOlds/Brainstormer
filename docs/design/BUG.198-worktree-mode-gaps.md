# BUG.198 — OpenCode worktree mode gaps

Status: planned · Roadmap: R8 · Design: 2027-01-01

## Context / problem

`app/services/opencode_worktree.py` implements native OpenCode worktree mode for local `BUILD_CODE` runs, but four gaps make it unreliable:
1. `opencode_worktree_generate()` (`:252-260`) omits `--server` when `OPENCODE_WORKTREE_ATTACH=1`, so attached users fall back unexpectedly.
2. `prompt_text[:24000]` (`:213`) silently truncates requirements, design contract and audit feedback.
3. Harvest (`:162-197`) copies/creates files but skips deletions, leaving stale files when a slice removes one.
4. `MAX_HARVEST_FILE_CHARS = 100000` exceeds `BUILD_MAX_FILE_CHARS = 15000`, so harvested previews can be rejected by manifest lint at Write files.

Attached mode also depends on RM-004 (OpenCode attach-mode auth with the v2 CLI).

## Proposed design

- **Attach flag:** pass `--server <resolved endpoint>` whenever `OPENCODE_WORKTREE_ATTACH=1` or the instance `InstanceAIConfig.endpoint` is set, using the same `_attach_url()` resolution as `opencode_backend.opencode_generate()`. If auth fails, surface the CLI error verbatim (BUG.115 error surfacing) rather than silently falling back to JSON mode.
- **No silent truncation:** raise the worktree prompt cap to `WORKTREE_MAX_PROMPT_CHARS` (default 60000, env-overridable) and, if inputs still exceed it, drop low-priority sections in a fixed order (repo snapshot → review notes → build history) while **always** preserving `USER REQUIREMENTS`, Design Contract and audit feedback; record `truncated_sections` in the run metadata and log a warning.
- **Deletion harvest:** compare harvested tree files against the checkout's tracked files for the target slice and emit `deleted_paths` into the preview result; apply deletions on confirm-write, never outside the target build root.
- **Consistent caps:** set `MAX_HARVEST_FILE_CHARS = BUILD_MAX_FILE_CHARS` (15000) and fail the harvest with a plain reason naming the offending file when a single file exceeds it, instead of storing an unwritable preview.

## Acceptance criteria

- [ ] Attached worktree mode invokes the CLI with `--server` and reports auth failures verbatim.
- [ ] `USER REQUIREMENTS`, Design Contract and audit feedback are never silently truncated; any truncation is logged and surfaced.
- [ ] A file removed by the agent is removed from the written build on confirm-write.
- [ ] Harvested previews obey `BUILD_MAX_FILE_CHARS`; oversized files produce a plain rejection reason.
- [ ] Unit tests cover `--server`, ordered truncation, deletion harvest and cap alignment.

## Alternatives & risks

- Removing the prompt cap entirely risks provider context overflow on free-tier models (200k context for `opencode/deepseek-v4.1-flash-free`); ordered section dropping keeps the essential contract intact.
- Deletion harvest must be restricted to the worktree's target paths so unrelated files in a shared build root are never removed.

## Files expected to change

- `app/services/opencode_worktree.py` — `--server`, prompt budgeting, deletion harvest, file cap.
- `app/tasks/ollama_tasks.py` — apply `deleted_paths` on confirm-write.
- `tests/unit/test_opencode_worktree.py` — new coverage.

## Out of scope

- Re-enabling project-local `--agent` on attached servers (RM-004).
