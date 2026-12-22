# REQ.146 — Harden generated-app build, verification and tests

Status: planned · Roadmap: R1 · Design: 2026-12-22

## Context / problem

IDEA-9419, IDEA-3638 and IDEA-5799 each needed manual recovery after the pipeline reported progress:
- A manifest passed lint while `src/app.py` used `from models import …`; `flask --app src.app` resolves from the repo root, so first boot died with `ModuleNotFoundError` (BUG.181).
- IDEA-5799's React/Vite frontend was never built (`frontend/dist` absent), so `/` served backend JSON; detection then missed the built bundle because `dist/` is excluded from repo snapshots (BUG.182/183).
- OpenCode emitted prose before JSON and an indent syntax error across retries, wasting full model calls.
- The Test tab reported failures on working apps because checks used fabricated `id=1` for UUID keys and omitted required query parameters.
- Leftover pytest child processes held host ports 5006–5008, so verification reported "did not answer its health check" against healthy code.

These are the same class of defect: a deterministic gap between the written app and the checks that claim it works.

## Proposed design

1. **Bootability preflight** — `app/services/build_boot_checks.py` adds:
   - `resolve_imports(files, start_command)`: AST-scans every Python file, derives the import root from the start command (`flask --app`, `python -m`, `python path/app.py`), and reports unresolved local imports or bare sibling imports that module-form launches cannot resolve. Called from manifest lint and confirm-write.
   - `check_frontend_bundle(workdir)`: finds `package.json` with a `build` script (root or `frontend/`), checks for the built `dist/index.html`, and reports `needs_build`, `built`, `node_available`. Confirm-write and Re-verify run `npm install && npm run build` when Node is available; otherwise verification fails with a plain instruction naming the folder.
   - `extract_json_object(text)` in `validate_ollama_output`: strips fences and leading prose before Pydantic validation, so one prose-prefixed JSON response no longer burns a retry.
2. **Port ownership diagnosis** — `verify_build` checks whether another process already answers on the app's assigned port before declaring the app failed; reports "port <n> is already in use by another process" instead of a misleading health-check failure.
3. **Test-runner fixtures** — `app/tasks/test_tasks.py` seeds real resources from successful POST checks first and records returned IDs; path parameters and `*_id` payload fields use those IDs. A UUID-typed parameter with no created resource is marked `SKIPPED (no fixture id)` rather than `FAILED`. `RUNNER_VERSION` becomes `6`.
4. **Node in worker image** — add `nodejs`/`npm` to `Dockerfile` so future worker images can build generated frontends automatically.

## Acceptance criteria

- [ ] A package-layout manifest with a bare sibling import is reported at lint/confirm-write with the exact import and derived start command.
- [ ] A JSON response with leading prose or code fences validates without a regeneration retry.
- [ ] A generated Vite app with Node available gets `dist/index.html` built automatically; without Node, verification names the exact `npm install && npm run build` step.
- [ ] A port already held by another process produces a plain port-conflict message in verification.
- [ ] Test checks that need a real resource ID use an ID from a created resource; unseedable UUID checks are skipped with a reason, not failed.

## Alternatives & risks

- Installing Node into running containers is not done here (live containers are hand-started); adding it to `Dockerfile` covers future builds while runtime detection handles current ones.
- Seeding POST checks changes state on the supervised smoke app; that app is already an isolated throwaway instance, and only positive, parameter-free create checks are seeded.

## Files expected to change

- `app/services/build_boot_checks.py`, `app/services/build_manifest_checks.py`, `app/services/build_ui_paths.py` — imports and frontend bundle checks.
- `app/schemas/ollama_schemas.py` — JSON extraction before validation.
- `app/tasks/ollama_tasks.py`, `app/tasks/supervision_tasks.py`, `app/tasks/test_tasks.py` — call sites and fixture seeding.
- `Dockerfile` — Node/npm packages.
- `tests/unit/`, `tests/integration/` — regression tests.

## Out of scope

- Rebuilding or recreating the live hand-started containers.
- Installing vision models for IDEA-3638's image tagging, or changing the generated apps themselves.
