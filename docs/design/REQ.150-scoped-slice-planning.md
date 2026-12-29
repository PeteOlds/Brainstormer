# REQ.150 — Scoped slice planning and targeted repo discovery

Status: planned · Roadmap: R5 · Design: 2026-12-30

## Context / problem

`BUILD_CODE` currently receives `build_idea_context()` (up to 8,000 chars), a raw
`existing_repo_snapshot(build_root)` (up to 30,000 chars / 40 files / 12,000 chars per
file) and the Design Contract, all in one prompt. On incremental and release builds
this burns context on untouched files and encourages small models to restate or
rewrite working screens. Design documents have typed `screen_specs`, `entity_specs`
and `endpoint_specs` but no file-level allocation or explicit non-goals, so the coding
turn has no boundary beyond "implement the Design".

## Proposed design

- **Typed slice fields on `DesignDocOutput`** (`app/schemas/ollama_schemas.py`) and
  `app/prompt_templates/design_doc.txt`:
  - `file_plan: List[FilePlanEntry]` (default `[]`, max 15):
    `{"path": "src/routes.py", "action": "create|modify", "purpose": "..."}`
  - `non_goals: List[str]` (default `[]`, max 8): short things explicitly out of scope.
  Both are optional so legacy stored designs validate unchanged. Render them into
  `render_design_contract()` (`app/services/design_contract.py`) under
  `### Slice plan` / `### Non-goals`, capped to keep local-model context small.
- **Targeted discovery** in `app/services/build_service.py`: add
  `scoped_repo_context(build_root, design=None, existing_modules=None)`:
  - full content for paths named in `file_plan` with `action == "modify"` plus their
    1-hop local import graph (reuse `_local_graph` / `_module_name` from
    `app/services/build_manifest_checks.py`), under a tight char budget (12,000);
  - a compact repo map for all other files: path, top-level route decorators, class
    and function names, capped at 4,000 chars;
  - an explicit preamble: "Only change files listed in the slice plan or required by
    an import. Treat the repo map as read-only context; keep its routes intact."
  - Fallback when `file_plan` is empty (legacy designs, phased runs, resumed full
    pipelines): use the existing `existing_repo_snapshot()` but append the same
    read-only instruction, so behaviour never regresses.
- **Prompt wiring:** pass `SUPPORTING_MATERIAL` from `scoped_repo_context()` in
  `run_secondary_action()` (`app/tasks/ollama_tasks.py:1646-1686`). Update
  `app/prompt_templates/build_code.txt` to name the slice plan, non-goals and
  `USER REQUIREMENTS` as the authoritative scope, and to forbid rewriting files
  outside the slice without an explicit import need.
- **Scope check in lint:** `check_manifest_files()` gains an optional
  `contract_routes` / `existing_routes` comparison so an incremental manifest that
  drops a previously working contracted route raises `BuildManifestError` with the
  exact missing route, feeding the existing lint-retry loop.

## Acceptance criteria

- [ ] A DESIGN_DOC can emit `file_plan` and `non_goals`; legacy designs without them still validate and render.
- [ ] `scoped_repo_context()` provides full content for planned files and a compact map for others, and falls back safely when `file_plan` is absent.
- [ ] BUILD_CODE prompts include the slice plan, non-goals and user requirements without exceeding the existing role context cap (`ROLE_CONTEXT_CHARS["code"] = 8000` plus repo budget).
- [ ] An incremental preview that removes a working contracted route is rejected with the route named; a valid slice passes.
- [ ] Phased builds, full-pipeline runs and sequential release builds all produce narrower context and pass the full test suite.

## Alternatives & risks

- *Let the coding model pick files itself* — produces broad rewrites on small local models; the design step is the right place to plan.
- *Hard-cap the manifest to `file_plan` paths* — too brittle when a fix needs a new helper or requirements edit; the check enforces preservation of contracted routes instead.
- Risk: `file_plan` paths may not match conventional layout; they are advisory for
  context selection and prompt scope, not a path allowlist.
- Risk: import-graph expansion can pull in large files; budgets are hard and the
  fallback remains available.

## Files expected to change

- `app/schemas/ollama_schemas.py`, `app/prompt_templates/design_doc.txt`,
  `app/prompt_templates/build_code.txt`
- `app/services/design_contract.py`, `app/services/build_service.py`,
  `app/services/build_manifest_checks.py`, `app/tasks/ollama_tasks.py`
- `tests/unit/test_design_contract.py`, `tests/unit/test_scoped_repo_context.py`,
  `tests/unit/test_build_manifest_checks.py`

## Out of scope

- UI for editing `file_plan` or `non_goals` by hand; they are generated and stored in the design JSON.
- Request/response body validation beyond existing `contract_endpoints()`.
