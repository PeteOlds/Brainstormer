# Brainstormer — Roadmap

**Single source of truth for outstanding work.** Update on every build: add new items, refine scope, and remove items only when released (record them in `docs/ReleaseNotes.md`).
**Version:** 0.140.4 · **Date:** 2027-01-01 · **Branch:** `agent/non-technical-app-path`

Spec baselines: `docs/Design.md`, `Guardrail.md`. Standing decisions: see **Decisions** below.

## How to use this roadmap

- **No completed items** live here. Shipped work is documented in [`docs/ReleaseNotes.md`](docs/ReleaseNotes.md) (and per-release notes in `docs/release-notes/` where applicable).
- Every item has a **unique ID** (`RM-xxx`) that must not be reused. When scope changes, update the item; when shipped, remove it and add a release note.
- Items are grouped into **phased releases** (`R1`, `R2`, …). Phases are delivery targets, not deadlines: items may move between phases, but the ID stays the same.
- Status: `planned` (default), `in-progress`, or `blocked` (with blocker noted).
- A feature is not complete until it has a usable UI. API-only delivery needs an explicit exemption in the item notes (D-13).
- Keep one blank placeholder row for the **next usable BUG and REQ ID** in Release Unassigned.
- **Design record:** a requirement that touches schema/migrations, a new screen, or a cross-cutting flow gets a short design file at `docs/design/REQ.xxx-<slug>.md` (template: `docs/design/README.md`) *before* implementation, linked from its roadmap row. Bug fixes and minor UI/copy changes need only the row's acceptance notes. `docs/Design.md` gets a short pointer only when system shape changes — the design file is the record; do not dual-write. Fill a row when an item is added, then add the next free ID so the reserve is never empty. IDs must never be reused.

---

## R1 — Stabilisation and quality

| ID | Status | Item | Notes / acceptance |
| --- | --- | --- | --- |
| RM-002 | in-progress | **Coverage ratchet to 85%** | Gate restored to 75% with tests for release and supervision wrappers; the ratchet to 85% remains. |

## R2 — User-visible bug sweep

| ID | Status | Item | Notes / acceptance |
| --- | --- | --- | --- |

## R3 — Features

| ID      | Status  | Item                                         | Notes / acceptance                                                                                                                                                                                                                        |
| ------- | ------- | -------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |

## R4 — Platform follow-through

| ID      | Status  | Item                           | Notes / acceptance                                                                                                                                                                                                                                                                                                                                          |
| ------- | ------- | ------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| RM-004  | planned | **OpenCode attach-mode auth**  | Investigate and fix LAN attach-mode auth: `OPENCODE_PASSWORD`/server password from `~/.config/opencode/service.json` is rejected by the v2 CLI client. Replace the current Ollama workaround for SHIP/SCALE once verified.                                                                                                                                  |
| RM-051  | HOLD    | **Live Stripe billing loop**   | DEFERRED — design recorded only; no Stripe work planned now. If revived: map products/prices to entitlement keys, Checkout + Customer Portal + idempotent webhook grant → gate → revoke, metered usage, prepaid credits, dunning and NZD/GST invoices.                                                                                                      |
| REQ.050 | HOLD    | **Railway deployment adapter** | DEFERRED — design recorded only; no Railway work planned now. If revived: health-gated promotion, automatic rollback, backup-before-upgrade, expand/contract migrations and spend limits.                                                                                                                                                                   |
| REQ.053 | planned | **GitHub deploy hardening**    | Optional hardening, not required for current PAT-based pushes. If enacted: replace per-instance PATs with short-lived App/OIDC credentials, add generated-repo CI workflows, gate pushes on `custom_deploy`, and record an immutable deploy audit row.                                                                                                      |




## R5 — Agentic-ready code (OpenCode + Ollama)

Applies to two targets: apps **generated** by brainstormer, and the brainstormer repo itself. See *Agentic-readiness design notes* below for the principles these items implement. Delivery order follows the sequence below: make GitHub push work first, then ship guardrails and proof gates, then scoped planning and the diff reviewer, then native OpenCode worktrees.

| ID | Status | Item | Notes / acceptance |
| --- | --- | --- | --- |

## R6 — Non-technical app path: visible failures and guided last mile (P0)

Restores the primary objective: a non-technical user can follow one path from Idea to a running app, and any failed step explains itself in plain language with a retry.

| ID | Status | Item | Notes / acceptance |
| --- | --- | --- | --- |
| BUG.191 | planned | **Failed actions are invisible on Idea detail** | Show the latest failed `PromptRun` reason in plain language on the affected Brief/Design/Build tab with a Retry button; strip raw `ApiException(...)` strings across handlers. `app/routes/ideas.py:1176-1205`, `flutter/lib/features/ideas/idea_detail_page.dart:1090,1174,1285`. |
| BUG.192 | planned | **"Build written." claimed before confirm finishes** | Poll confirm-write status instead of showing success on the HTTP 202; show running/failed state with reason. `idea_detail_page.dart:3198-3242`, `app/tasks/ollama_tasks.py:568-591,713-737`. |
| REQ.155 | planned | **Guided "Create your app" journey** | One checklist through Brief → Design → Build preview → Write files → Verify → Start → Open app; "Run full pipeline" continues to write/verify/start or hands off explicitly; "Open app" launches the URL in a browser tab (or instructs plainly) rather than a copy-only dialog. `app/tasks/ollama_tasks.py:1001`, `idea_detail_page.dart:3023-3047,3844-3873`. Design: `docs/design/REQ.155-guided-app-creation.md`. |
| REQ.135 | planned | **Running-task indicator on tabs** | Promoted from HOLD into R6: persistent indicator on a tab while a build/action is in flight (complements BUG.192). |

## R7 — Remove hard stalls in the agentic gates (P0)

| ID | Status | Item | Notes / acceptance |
| --- | --- | --- | --- |
| BUG.193 | planned | **Orphan reconciler kills slow OpenCode runs** | Raise the 45-minute threshold above `OPENCODE_TIME_LIMIT` (2820 s); derive from config so it cannot drift again. `app/tasks/ollama_tasks.py:2527-2534`, `app/config.py:45-49`. |
| BUG.194 | planned | **Proof gate hangs on second written build** | Scope `auto-verify` `TestRun` and failed-check counts to the written build version; add a bounded wait with a plain failure instead of looping forever; ignore stale `FAILED` `IdeaTest` rows from earlier versions. `app/tasks/supervision_tasks.py:669-677`, `app/services/release_pipeline.py:580-595,608-627,680-691,933-964`. Design: `docs/design/BUG.194-version-scoped-proof-gate.md`. |
| BUG.195 | planned | **Scaffold pushes valid preview over 25-file cap** | Exclude server-authored `AGENTS.md` + 4 scaffold files from the 25-file model cap before appending them, so Write files never rejects a valid preview as "corrupt". `app/tasks/ollama_tasks.py:2145-2166`, `app/schemas/ollama_schemas.py:533`. |
| REQ.156 | planned | **Reliable diff-audit gate** | Skip scaffold in diff context so `USER REQUIREMENTS` and generated tests survive `MAX_AUDIT_CHARS=9000`; remove `audit_final=True` from the release pipeline's first audit; disable Write files while audit is in flight; surface fail-open config errors instead of marking the `PromptRun` SUCCESS. `app/services/build_review_context.py:128-193`, `app/services/build_audit.py:19,71-72`, `app/services/release_pipeline.py:435-449`, `app/tasks/ollama_tasks.py:131-172`. Design: `docs/design/REQ.156-audit-gate-reliability.md`. |

## R8 — Isolate checkpoints and harden agent execution (P1)

| ID | Status | Item | Notes / acceptance |
| --- | --- | --- | --- |
| REQ.157 | planned | **Per-target checkpoint isolation** | Replace per-idea `verified-vN` tags / `tag -f` on the shared parent repo with target- and commit-scoped tags; prevent automatic rollback from discarding sibling children's verified work. `app/tasks/supervision_tasks.py:640-661`, `app/services/build_git.py:117-151`, `app/services/release_pipeline.py:686-691`. Design: `docs/design/REQ.157-checkpoint-isolation.md`. |
| BUG.197 | planned | **Release test gate fails without Docker CLI** | Container-build checks must skip with a plain reason (or run via an available runner) when the worker has no Docker CLI/socket. `app/tasks/test_tasks.py:1063-1122`, `Dockerfile`. |
| BUG.198 | planned | **OpenCode worktree mode gaps** | Pass `--server` in worktree mode, stop silent `prompt_text[:24000]` truncation, harvest deletions, align `MAX_HARVEST_FILE_CHARS` with `BUILD_MAX_FILE_CHARS`; depends on RM-004 for attach mode. `app/services/opencode_worktree.py:162-197,213,252-260`. Extends `docs/design/REQ.153-opencode-worktree-builds.md`. Design: `docs/design/BUG.198-worktree-mode-gaps.md`. |

## R9 — First-install self-service (P0/P1)

| ID | Status | Item | Notes / acceptance |
| --- | --- | --- | --- |
| REQ.158 | planned | **Working defaults on first install** | Auto-pull default role models on startup/first run, grant plain `USER` the permissions needed for Brief/Design/Build/Write, document or mount build-root host paths in stock `docker-compose.yml`, and surface AI settings/build-root prerequisites inside Flutter (no "Admin → AI Settings" screen that does not exist). `app/services/model_routing.py:30-31`, `app/utils/roles.py:11-26`, `docker-compose.yml:38-46`. Design: `docs/design/REQ.158-first-run-self-service.md`. |
| BUG.115 | in-progress | **Review poor success in generating working apps** | Measurement gate remains in R9: re-run `scripts/build_funnel_report.py` after ~10 new written builds; close when >80% boot on first verify over a rolling 10-build window. |

## Release Unassigned — no phase

| ID       | Status      | Item                                           | Notes / acceptance                                                                                                                                                                                                                                                                                                                |
| -------- | ----------- | ---------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| RM-040.1 | HOLD        | **Default Guides**                             | Site Administrator should be able to configure default Guides for each phase, and this will apply across all instances. On first configuration, this should be copied to all instances. Instance administrator should be able to Guides should be                                                                                 |
| RM050    | HOLD        | **Updated README**                             | HOLD                                                                                                                                                                                                                                                                                                                              |
| BUG.010  | HOLD        | **Spend/budget tab duplication**               | If AI Provider Spend tab is different from AI Providers / Configure / Monthly budgets, then remove the duplication                                                                                                                                                                                                                |
| BUG.070  | HOLD        | **System settings tile wording**               | On the Admin Panel, update the System settings tile to read "System Settings Platform, location, build location" (old BUG.001 was reused for a different fix)                                                                                                                                                                     |
| REQ.073  | planned     | **Guardrails**                                 | Guardrails.                                                                                                                                                                                                                                                                                                                       |
| REQ.130  | planned     | **Tags on Ideas**                              | Add support for Tags on Ideas<br>An idea can have 1, 1 or many tags<br>A user can search for tags<br>Tags can selected from existing, or new ones added<br><br>The idea is that Tags can allow the user to group related Ideas (by any arbitrary dimension - by Customer, by forecasted release, priority, functional capability) |
| REQ.159  | planned     | _(next REQ id — reserve)_                      | Fill this row when a new requirement is planned, then add the next free REQ id here. IDs are never reused.                                                                                                                                                                                                                        |
| BUG.199  | planned     | _(next BUG id — reserve)_                      | Fill this row when a new bug is planned, then add the next free BUG id here. IDs are never reused.                                                                                                                                                                                                                                |
| BUG.159  | HOLD        |                                                | Format of all buttons should be consistent - eg Reverify, tail logs, enable one click run are not the same as the other buttons                                                                                                                                                                                                   |
| REQ.136  | HOLD        |                                                | An option to allow Instance Administrators to run an AI and assist tuning and setup of:<br>- prompts<br>- jobs (failed, optimal engine, rejection rates, too many similar results)                                                                                                                                                |
| BUG.188  | planned     |                                                | Using Chat to ask AI a question on IDEA-11892 resulted in an answer being generated - and then being lost without a trace.                                                                                                                                                                                                        |

---

- **BUG.160** — New Idea content no longer truncates pasted user stories at 2000 characters; the database and create API keep the full text. *(v0.133.34)*
- **BUG.162** — Idea tab shows the full raw content from the detail payload with a Show full content/Show less toggle instead of the 200-character excerpt alone. *(v0.133.34)*

- **BUG.163** — Full-pipeline child runs now record their real failure immediately (and the resolved provider/model/queue) instead of staying RUNNING until the 45-minute orphan reconciler mislabelled them. *(v0.133.35)*

- **BUG.164** — Empty or incomplete model JSON now triggers one strict retry that lists every required schema key and logs a raw snippet; PRD_DOC no longer fails immediately on `{}`. *(v0.133.36)*

- **REQ.137** — Full-pipeline runs in Admin → Activity expand into their phase child runs (PRD_DOC/DESIGN_DOC/BUILD_CODE) with status, provider/model and duration. Design: `docs/design/REQ.137-full-pipeline-activity.md`. *(v0.133.37)*

- **BUG.165** — Strict validation retry now drops Ollama JSON mode once, so local models that emit only `{}` with `format=json` (gemma3 + injected guideline) get a plain-mode retry whose fenced JSON is stripped and validated. *(v0.133.38)*

- **BUG.166** — Full-pipeline parent runs are marked FAILED on non-retryable failures (e.g. `SoftTimeLimitExceeded`) instead of lingering until the orphan reconciler mislabels them. *(v0.133.39)*

- **BUG.167** — SQLite-incompatible generated column types (ARRAY/UUID/JSONB) are repaired deterministically at preview/write and on Re-verify, and classified as `sqlite_type` so boot repair queues automatically. *(v0.133.40)*
- **BUG.168** — Build tab labels dependency notes as “Auto-repairs applied” and hides them once files are written. *(v0.133.40)*

- **REQ.139** — Failed generated-app tests can be turned into a BUILD_CODE repair preview from the Tests tab; the user confirms the write, then re-verifies and re-runs tests. Design: `docs/design/REQ.139-test-failure-repair.md`. *(v0.133.41)*

- **BUG.169** — Chat streaming no longer 500s on a detached Idea: prompt_config is eager-loaded in the SSE route and route resolution degrades safely. *(v0.133.42)*
- **BUG.170** — Diagnoses that tell a user to contact developers are rejected and replaced with concrete UI steps (Fix failing tests / Re-verify) after one strict retry. *(v0.133.42)*

- **REQ.140** — Stop-the-loop measures: non-ignored comments become explicit USER REQUIREMENTS in Brief/Design/Build prompts, generated checks for unimplemented endpoints are dropped, and test-repair attempts are capped at three. Design: `docs/design/REQ.140-stop-the-loop.md`. *(v0.133.43)*

- **REQ.145** — Built apps render the designed screen rather than Brainstormer's generic upload page; verification and UI tests probe the designed routes, and a no-op full pipeline reports which artefacts were reused. Design: `docs/design/REQ.145-built-screens-and-honest-pipeline.md`. *(v0.134.0)*
- **BUG.176** — A failed BUILD_CODE pipeline step restores the idea's pre-build status instead of leaving it in SHIP with no build. *(v0.134.0)*
- **BUG.177** — Designed-route detection keeps a real `render_template` screen even when the model reuses Brainstormer's injected function name. *(v0.134.1)*
- **BUG.178** — Incremental screen builds must still provide a root route, and verification fails when a screen design has no reachable screen route. *(v0.134.2)*
- **BUG.179** — A failed BUILD_CODE step also moves an idea that was already labelled SHIP back to MAP when it has no written build. *(v0.134.3)*
- **BUG.161** — Similar ideas now shows a plain 'not indexed yet' message with a retry button instead of a raw `ApiException(404)` string. *(v0.134.4)*
- **BUG.181** — Package-layout builds with `flask --app src.app` rewrite sibling imports to relative, so written apps boot.
- **BUG.182** — Verification recognises a built JS frontend (`dist/index.html`) as the designed screen. *(v0.134.5)*
- **BUG.183** — Built frontend detection also checks the workdir, because `dist/` is excluded from repo snapshots. *(v0.134.6)*
- **REQ.146** — Bootability preflight, automatic frontend builds, plain port-conflict diagnosis and seeded test-runner fixtures harden generated apps against recurring false results. Design: `docs/design/REQ.146-build-hardening.md`. *(v0.134.7)*
- **BUG.186** — Child ideas show their parent association (`Child of IDEA-xxxx: <title>`) in the detail heading and list rows. *(v0.135.0)*
- **BUG.187** — `runner v7` seeds multipart uploads and real description query parameters so file-import apps get created resource IDs for follow-on checks; `runner v8` widens the CSV smoke fixture to `time,temperature,pressure` for generated graph checks. *(v0.135.1)*
- **REQ.138** — Editing idea content marks downstream Brief/Design/Build results as Stale (derived from `IdeaEdit` timestamps) while keeping them usable. Design: `docs/design/REQ.138-stale-pipeline-after-edit.md`. *(v0.135.0)*
- **REQ.148** — Prompts list gains keyword/provider/model search, active/paused filtering, server-side pagination, and lifetime runs/failures plus 7-day discard rate on each row. Design: `docs/design/REQ.148-prompts-list.md`. *(v0.135.0)*

- **REQ.142** — Contract-first builds: typed Design endpoint_specs are enforced in BUILD_CODE; missing contracted routes reject the preview, and contract-derived checks are seeded and never dropped. Design: `docs/design/REQ.142-contract-first-builds.md`. *(v0.133.44)*
- **BUG.188** — Using Chat to ask AI a question on IDEA-11892 resulted in an answer being generated and then lost without a trace. *(outstanding)*
- **BUG.189** — GitHub push works end-to-end: `idea:<uuid>` parsing, task registration and routing to `default`, `git`/`ca-certificates` in the image, clean file sync, shared target resolution, empty-repo fallback and visible scrubbed `github_error`. Design: `docs/design/BUG.189-github-push-reliability.md`. *(v0.135.2)*
- **REQ.149** — Agentic guardrails in every generated app: contract-backed `AGENTS.md`, `.gitignore`, `opencode.json` V2 ordered `permissions` and read-only `.opencode/agent/{reviewer,explorer}.md`. Design: `docs/design/REQ.149-agentic-guardrails-in-generated-apps.md`. *(v0.136.0)*
- **REQ.150** — Scoped slice planning and repo discovery: typed `file_plan`/`non_goals` on DESIGN_DOC, `scoped_repo_context()` and preservation of working contracted routes. Design: `docs/design/REQ.150-scoped-slice-planning.md`. *(v0.138.0)*
- **REQ.151** — Adversarial diff reviewer gate before write: `BUILD_AUDIT` on the `analysis` role/queue with bounded diff, ordered findings, one regeneration cap and real test evidence in `BUILD_REVIEW`. Design: `docs/design/REQ.151-adversarial-diff-review.md`. *(v0.139.0)*
- **REQ.152** — Local Git checkpoints in `build_root` (`verified-vN` tags and rollback) plus release proof gates that wait for healthy verification and passing post-write tests. Design: `docs/design/REQ.152-checkpoints-and-proof-gates.md`. *(v0.137.0)*
- **REQ.153** — Native OpenCode worktree mode for local `BUILD_CODE` runs with `@explorer`/`@reviewer`, permissioned execution and harvest back into the preview/write contract; attached runs fall back to JSON mode until RM-004 is verified. Design: `docs/design/REQ.153-opencode-worktree-builds.md`. *(v0.140.0)*

## Agentic-readiness design notes

Guidance applied to both generated apps and brainstormer itself. These are standing principles, not work items; outstanding work is tracked in the phased tables above.

- **Small, single-purpose files** — roughly 150–300 lines where practical, with clear entry and exit points.
- **Organise by feature/domain slice** for generated apps; keep brainstormer's existing layer layout (see RM-058).
- **Typed contracts at boundaries** — schemas for LLM output, API payloads, DB records and UI props; derived run instructions, never model prose.
- **Pure logic separate from side effects** — network, file I/O, DB and global state stay at the edges.
- **Fast automated checks** — lint, typecheck, unit tests, manifest lint; quick feedback lets the model self-correct.
- **Concise `AGENTS.md`** in both targets; no repetition of conventions in every prompt.
- **Plan separately from implementation** — read-only planning first, fresh sessions per task, small commits on a branch.
- **Right-size context** — match context window and model to hardware; scope prompts to one slice, name target files, state inputs/outputs/invariants, anchor on an existing pattern, and require a plan before multi-file edits.
- **`main` is an always-working sanctuary** — no direct commits or pushes; every change arrives through a PR with passing checks.
- **One slice = one branch** — short-lived `feat/`, `fix/` or `agent/` branches, atomic commits at verified checkpoints, squash merge on green CI.
- **Isolate agent work with worktrees** — one directory per task, primary checkout stays stable for dev servers, DB and venv.
- **Drive sessions from GitHub Issues** — acceptance criteria in the issue, `Closes #N` in the PR, small diffs, stable tags before risky work.

## ID index — full descriptions

Cross-reference of every ID used in `docs/ReleaseNotes.md` or this roadmap. Shipped IDs show the release they landed in; outstanding IDs show the roadmap status. This is an index only — it adds no work items.

- **REQ.155** — Guided "Create your app" journey from Idea to running app, with plain failure states and a real "Open app" action. Design: `docs/design/REQ.155-guided-app-creation.md`. *(planned, R6)*
- **REQ.156** — Reliable diff-audit gate: scaffold-free context, regeneration allowed on first release audit, in-flight gate state, honest fail-open. Design: `docs/design/REQ.156-audit-gate-reliability.md`. *(planned, R7)*
- **REQ.157** — Per-target checkpoint isolation on shared build repos, preventing sibling rollback. Design: `docs/design/REQ.157-checkpoint-isolation.md`. *(planned, R8)*
- **REQ.158** — Working first-install defaults: auto-pulled models, USER permissions, build-root mounts and in-app setup guidance. Design: `docs/design/REQ.158-first-run-self-service.md`. *(planned, R9)*
- **REQ.159** — _(reserve — next free REQ id.)_ *(outstanding)*
- **BUG.191** — Failed single-action runs are invisible on Idea detail; raw `ApiException(...)` strings leak into the UI. *(planned, R6)*
- **BUG.192** — "Build written." shown before confirm-write finishes; must poll actual status. *(planned, R6)*
- **BUG.193** — 45-minute orphan reconciler falsely fails slow OpenCode runs allowed by the 47-minute ceiling. *(planned, R7)*
- **BUG.194** — Release proof gate waits forever on the second written build of an idea; auto-verify and stale checks must be version-scoped. Design: `docs/design/BUG.194-version-scoped-proof-gate.md`. *(planned, R7)*
- **BUG.195** — Server-authored scaffold can push a valid build preview over the 25-file cap. *(planned, R7)*
- **BUG.197** — Release container-build test gate fails on workers without Docker CLI/socket. *(planned, R8)*
- **BUG.198** — OpenCode worktree mode gaps (`--server`, silent prompt truncation, deletions, harvest cap). Design: `docs/design/BUG.198-worktree-mode-gaps.md`. *(planned, R8)*
- **BUG.199** — _(reserve — next free BUG id.)_ *(outstanding)*

- **BUG.001** — BUG.001: clicking an analysis now opens a dialog showing its full content. *(v0.96.1)*
- **BUG.002** — BUG.002: ideas list now shows a spinner and "analyzing…" while a secondary analysis is running. *(v0.96.1)*
- **BUG.003** — BUG.003: vote counts refresh after voting. *(v0.96.3)*
- **BUG.004** — BUG.001/BUG.004: completed secondary analyses now display in the idea Analysis tab (auto-refreshing cached detail view). *(v0.96.0)*
- **BUG.005** — BUG.005: clicking a prompt row opens the editor. *(v0.96.0)*
- **BUG.006** — BUG.006: prompt parameters editable via Advanced section. *(v0.96.0)*
- **BUG.007** — BUG.007: removed `{{topic}} for theme` helper text. *(v0.96.0)*
- **BUG.008** — BUG.008: model allowlists are multi-select. *(v0.96.0)*
- **BUG.009** — BUG.009: provider Test endpoint now returns and displays success/failure. *(v0.96.1)*
- **BUG.010** — BUG.010: spend/budget duplication removed (budget line dropped from Spend tab). *(v0.96.0)*
- **BUG.011** — BUG.011: admin tiles navigate to their sections. *(v0.96.0)*
- **BUG.012** — BUG.012: admin tile counts are instance-scoped. *(v0.96.0)*
- **BUG.013** — BUG.013: System Health traffic lights restored under Admin. *(v0.96.0)*
- **BUG.014** — BUG.014: admin titles consistent. *(v0.96.0)*
- **BUG.015** — BUG.015: analysis results render as readable markdown. *(v0.96.3)*
- **BUG.016** — BUG.016: chat send is now a prominent button with wait hint. *(v0.96.3)*
- **BUG.017** — BUG.017: chat timeout handling improved (gunicorn 600s + friendly message). *(v0.96.3)*
- **BUG.018** — BUG.018: Actions section now loads (fixed missing import). *(v0.96.3)*
- **BUG.019** — BUG.019: vote button colors and counts update after voting. *(v0.96.6)*
- **BUG.020** — BUG.020: dashboard Ideas-by-stage chips are clickable (filter Ideas). *(v0.96.6)*
- **BUG.021** — BUG.021: most-voted and recent-runs rows are clickable. *(v0.96.6)*
- **BUG.022** — BUG.022: dashboard now shows most-commented ideas. *(v0.96.6)*
- **BUG.023** — BUG.023: prompt detail trend chart no longer shows redundant Ideas series. *(v0.96.6)*
- **BUG.024** — BUG.024: dashboard 500 fixed (comment_count -> comments_count). *(v0.96.8)*
- **BUG.025** — BUG.025: editing a paused prompt no longer resets to active (is_active now returned for instance admins). *(v0.96.8)*
- **BUG.026** — BUG.026: recent runs show full job details and link to idea. *(v0.96.13)*
- **BUG.027** — BUG.027: Secondary Analysis list shows human-readable labels instead of raw JSON keys. *(v0.96.17)*
- **BUG.028** — BUG.028: Chat error messages are user-friendly (strips ApiException prefix, retry button). *(v0.96.17)*
- **BUG.029** — BUG.029: Idea List shows "Analysis (N)" indicator for ideas with secondary actions. *(v0.96.17)*
- **BUG.030** — BUG.030: Dashboard comments prefixed with date; Most Commented shows "<IDEA-Number>: <Idea Title>"; ideas linked to detail. *(v0.96.17)*
- **BUG.031** — BUG.031: Dashboard Recent Runs shows "<IDEA Number>: <Title> <Prompt name> <Status> <timestamp> <duration>". *(v0.96.17)*
- **BUG.032** — BUG.032: Dashboard Recent Runs title no longer repeats idea title. *(v0.96.17)*
- **BUG.033** — BUG.033: Search field has Clear button. *(v0.96.17)*
- **BUG.034** — TEST.019/BUG.034: Voting rewritten — server-is-truth with loading spinner, no optimistic local state. *(v0.96.17)*
- **BUG.035** — BUG.034/BUG.035: Create new idea manually or by file upload (.md/.txt). *(v0.96.17)*
- **BUG.036** — BUG.036: Run full pipeline endpoint fixed (wrong import of _membership_allows_admin). *(v0.96.16)*
- **BUG.037** — BUG.037: VRIO validation schema fixed (min_length reduced). *(v0.96.17)*
- **BUG.038** — BUG.038: AI diagnosis of failures added (Diagnose button on failed runs). *(v0.96.17)*
- **BUG.039** — BUG.039: Change Status dropdown added to idea detail overview. *(v0.96.21)*
- **BUG.040** — BUG.040: Refresh button added to dashboard. *(v0.96.21)*
- **BUG.041** — BUG.041: Build and Scale tabs now show content for built ideas. *(v0.96.21)*
- **BUG.042** — BUG.042: BUILD_CODE results moved to Build tab (not Analysis). *(v0.96.21)*
- **BUG.043** — BUG.043: Brief/Design/Build tabs appear only once a result exists or is running; show "Running…" while in flight. *(v0.97.0)*
- **BUG.044** — BUG.044: idea detail auto-polls every 5s while a run is active and stops on completion. *(v0.97.0)*
- **BUG.045** — BUG.045: Activity refresh control is now a labelled button. *(v0.97.0)*
- **BUG.046** — BUG.046: "Run full pipeline" resumes from the current stage, skips existing Brief/Design, works on any non-terminal idea. *(v0.97.0)*
- **BUG.047** — BUG.047: Build tab gains confirm-write, runbook, one-click run (start/stop/open/logs), and a Tests tab. *(v0.97.0)*
- **BUG.048** — BUG.048: Scale tab gains "Suggest an improvement" / "Report a problem" child ideas. *(v0.97.0)*
- **BUG.049** — BUG.049: Scale tab gains release management (create/rename/target/delete, assign/move, bulk actions, pipeline run/stop, mark done, GitHub push). *(v0.97.0)*
- **BUG.050** — BUG.050: vote count now updates (was reading `net_score` instead of `net_votes`). *(v0.97.0)*
- **BUG.051** — BUG.051: Voting now works on both list and detail views (upvote and downvote). *(v0.98.0)*
- **BUG.052** — BUG.052/053/060/061 (reopened): instance scope is restored before the first `/me` request on session reload, and token refresh falls back to the persisted instance id. Expired Test admin sessions on Site 90 keep admin navigation, secondary actions and bulk status changes. *(v0.99.0)*
- **BUG.053** — BUG.053: Run full pipeline no longer shows "Admin access required" (instance context preserved in token refresh). *(v0.98.0)*
- **BUG.054** — BUG.054: Change status no longer returns 403 (instance context preserved in token refresh). *(v0.98.0)*
- **BUG.055** — BUG.055: Version selector added to Brief/Design/Build tabs (Jinja parity). *(v0.98.0)*
- **BUG.056** — BUG.056: Managed app Start button now reflects live state, logs display, Open app shows URL. *(v0.98.0)*
- **BUG.057** — BUG.057: Tests tab now has full Jinja parity (summary, run/diagnose/filter/add/per-test actions). *(v0.98.0)*
- **BUG.058** — BUG.058: Scale tab now has full Jinja parity (children, releases, pipeline, notes, AI settings, bulk actions). *(v0.98.0)*
- **BUG.059** — BUG.059: Page header no longer shown twice on idea detail. *(v0.98.0)*
- **BUG.062** — Brief documents now render as labelled sections and bullets in Flutter; raw JSON stays available via View details. *(v0.109.4)*
- **BUG.063** — Full run now resolves or auto-creates a build repo before the Build step, so it continues past Design to a preview. *(v0.109.6)*
- **BUG.064** — Design documents now render as labelled sections and bullets, including typed screen/entity/endpoint specs. *(v0.109.4)*
- **BUG.065** — Browser-native upload fallback makes Create Idea .md/.txt upload work on Flutter web. *(v0.109.5)*
- **BUG.066** — Build tab can copy runbook commands and the Open App URL. *(v0.109.5)*
- **BUG.067** — Build logs read the `lines` array from the API envelope with a friendly empty state. *(v0.109.5)*
- **BUG.068** — The Ideas list uses a backend-computed `analysis_count`, matching the detail view's Analysis tabs instead of counting Brief, Design and Build. *(v0.109.3)*
- **BUG.069** — Debugging a failed job (Design Doc on IDEA-9263) gave the following error message<br><br>Failed to load: ApiException(0): Network error: ClientException: Failed to fetch, uri=/api/v1/ideas/f588be63-71bf-442f-8ba1-6a75e335a9ba. *(outstanding)*
- **BUG.070** — Bookkeeping: the live Stripe roadmap item is now RM-051, avoiding a clash with the shipped Guides request, and the old System settings tile wording request is recorded as BUG.070. *(v0.101.0)*
- **BUG.071** — Diagnose Failures now returns a safe diagnosis on every failure path, including malformed managed-app specs; regression tests added. Issue: #53 *(v0.109.8)*
- **BUG.072** — Build tab now has a Diagnose failures button using the managed-app diagnose endpoint. Issue: #55 *(v0.109.10)*
- **BUG.073** — Terminal Full pipeline runs stay visible for 60 seconds and the Run button stays disabled while active. Issue: #57 *(v0.109.11)*
- **BUG.074** — HTML 200 responses are detected, refreshed once, then reported clearly; admin Activity no longer shows an opaque Unexpected response (200). Issue: #54 *(v0.109.9)*
- **REQ.040** — Build tab now has Copy logs and Clear logs; the API truncates the log in place. Issue: #56 *(v0.109.10)*
- **REQ.041** — Shared AI prompts are centrally listed and maintainable by Site Administrators under Admin / Internal AI Prompts; per-instance idea prompts stay per-instance. Issue: #62 *(v0.111.1)*
- **RM-073** — Shared base prompt carries a short engineering contract; build reviews check generated apps against it. Issue: #66 *(v0.112.0)*
- **BUG.075** — Ollama timeouts are typed errors; chat retries once then returns a friendly JSON error instead of an HTML 500. Issue: #68 *(v0.112.1)*
- **BUG.076** — Internal AI Prompts is Site Admin only; instance admins no longer see the option under Admin. Issue: #77 *(v0.112.5)*
- **BUG.077** — Review Build is now a build artifact: hidden from Secondary Analysis until a written build exists, and shown on the Build tab. Issue: #70 *(v0.112.3)*
- **BUG.078** — Admin menu is hidden unless the user has admin rights in the selected instance; site-wide grants alone do not unlock instance data. Issue: #71 *(v0.112.2)*
- **BUG.069** — Idempotent GET requests retry once after a dropped connection instead of surfacing a network error. Issue: #81 *(v0.112.7)*
- **BUG.082** — Managed-app diagnosis retries once and returns a friendly JSON result instead of an HTML error. Issue: #85 *(v0.112.7)*
- **BUG.083** — Managed app logs show a state-aware "Starting" message instead of "No output yet". Issue: #86 *(v0.112.9)*
- **BUG.084** — Generated checks not run automatically are marked skipped with a reason; run summaries show passed/failed/skipped counts. Issue: #87 *(v0.112.10)*
- **BUG.085** — Test diagnosis retries once and returns a friendly JSON result instead of an HTML error. Issue: #88 *(v0.112.7)*
- **BUG.086** — Full pipeline runs no longer report SUCCESS when a child step aborts without storing its artefact; the reason reaches the tracking run and the log. Issue: #95 *(v0.112.12)*
- **BUG.087** — Active full runs now name the stage being attempted rather than the newest stored artefact; the API derives it from the first missing Brief/Design/Build result. Issue: #101 *(v0.113.0)*
- **BUG.088** — Sync embedding generation now uses Ollama `/api/embeddings` for `nomic-embed-text` with one retry; ideas with no embedding get a retry button. Issue: #103 *(v0.114.0)*
- **BUG.089** — Full pipeline no longer reports "No build repo selected" when repos exist: the auto-created build target is committed before the Build child starts, and the message now says the target did not match. Issue: #99 *(v0.112.14)*
- **BUG.079** — Web file picker normalises all FileReader result shapes and reports unreadable files clearly. Issue: #82 *(v0.112.8)*
- **BUG.080** — Analysis text renders headings, bullets and bold spans instead of visible Markdown markers. Issue: #83 *(v0.112.8)*
- **BUG.081** — Pipeline status includes the current phase (Brief/Design/Build) in the banner label. Issue: #84 *(v0.112.9)*
- **REQ.042** — Every idea tab now shows a shared `IDEA-number: Title` heading. Issue: #72 *(v0.112.4)*
- **REQ.043** — Pipeline run timeline: per-child PromptRun rows linked by `parent_run_id` (migration pp4b6c7d8e9f), per-step status/duration/error in `/api/v1/pipeline/status`, and an expandable Flutter banner with retry. Issue: #101 *(v0.113.0)*
- **REQ.044** — Similar ideas card in Flutter, `POST /ideas/similar` text duplicate check at creation, and `POST /ideas/<id>/embed` retry endpoint. Issue: #103 *(v0.114.0)*
- **REQ.045** — Confirmed builds now boot and health-check automatically; the result and log tail are stored on the written version and shown in the Build tab. Issue: #105 *(v0.115.0)*
- **REQ.046** — Build versions can be compared and an older written version restored into its repo, followed by automatic re-verification. Issue: #107 *(v0.116.0)*
- **REQ.047** — Chat replies stream token-by-token over SSE for local Ollama; hosted providers arrive as one event. Issue: #109 *(v0.117.0)*
- **REQ.048** — Semantic search across idea pitches and stored Brief/Design/Build results via `POST /api/v1/search/semantic`, with a Flutter search-mode toggle. Issue: #111 *(v0.118.0)*
- **REQ.049** — Idempotent `backfill_artefact_embeddings` task to vectorise existing Brief/Design/Build results. Issue: #113 *(v0.118.1)*
- **REQ.050** — Railway deployment adapter: health-gated promotion, automatic rollback, backup-before-upgrade, expand/contract migrations and spend limits. *(HOLD — deferred design)*
- **REQ.053** — Optional GitHub deploy hardening: short-lived App/OIDC credentials, generated-repo CI workflows, `custom_deploy` gating and an immutable deploy audit trail. *(outstanding)*
- **REQ.051** — `scripts/pr_checks_report.py` prints PR check status, duration and check-run annotations in GitHub UI style. Issue: #119 *(v0.118.4)*
- **BUG.090** — Backfill task casts the artefact/result action-type join to text so it works on Postgres, where one column is an enum and the other is a string. Issue: #115 *(v0.118.2)*
- **BUG.091** — Artefact text extraction includes typed screen/entity/endpoint specs so Design docs with empty prose still index. Issue: #117 *(v0.118.3)*
- **BUG.092** — `pr_checks_report.py` falls back to HEAD with a clear message when the current branch has no PR, and reports unknown PR numbers plainly. Issue: #123 *(v0.118.6)*
- **BUG.093** — The PR check report no longer lists Running or Queued jobs as failures. Issue: #125 *(v0.118.7)*
- **BUG.094** — Instance switching is available from the account menu on every page. Issue: #127 *(v0.118.8)*
- **BUG.095** — Instance-scoped SITE_ADMIN users see the Admin menu; site-only pages stay gated. Issue: #127 *(v0.118.8)*
- **REQ.052** — Versioned idea documents, seeded from builds, editable in situ and exportable. Issue: #133 *(v0.121.0)*
- **REQ.054** — Paid instances can upload a logo, icon and stylesheet. Issue: #131 *(v0.120.0)*
- **REQ.055** — Paid instances can upload a markdown design guide. Issue: #131 *(v0.120.0)*
- **REQ.058** — Gherkin user stories action with versioned editing and downstream context injection. Issue: #135 *(v0.122.0)*
- **REQ.059** — Pre-Mortem analysis action. Issue: #129 *(v0.119.0)*
- **REQ.060** — Inversion audit action. Issue: #129 *(v0.119.0)*
- **REQ.061** — Mom Test critique action. Issue: #129 *(v0.119.0)*
- **REQ.062** — In-app notifications with subscriptions, unread badge and deep links. Issues: #137, #139 *(v0.123.0–v0.124.0)*
- **REQ.063** — Site Admin instances page at `/admin/instances` using the existing APIs. Issue: #140 *(v0.124.0)*
- **BUG.096** — Generated builds repair incompatible Flask/Werkzeug pins before preview/write and record dependency warnings. Issue: #142 *(v0.125.0)*
- **REQ.064** — Failed verification shows a plain-language cause, next steps and one-click recovery; re-verifies after Start and emits verification_failed notifications. Issue: #143 *(v0.125.0)*
- **REQ.065** — Autonomous agent defaults: no-questions prompt wording, Guide_Autonomous, stage-level default guidelines and an Apply-autonomous-defaults action. Issue: #145 *(v0.126.0)*
- **BUG.097** — Any analysis can be copied to the clipboard or exported as Markdown. Issue: #149 *(v0.127.0)*
- **BUG.098** — Branding hint only says "Paid instances only" for free instances; paid instances see a neutral scoped-files hint. Issue: #149 *(v0.127.0)*
- **BUG.099** — Branding/Guides upload buttons not working (reported; fix shipped in v0.130.2). *(v0.130.2)*
- **BUG.100** — Connect Google button not working (reported; fix shipped in v0.130.2). *(v0.130.2)*
- **BUG.102** — Secondary analysis selection buttons now group exactly like the results tab (Idea Refinement & Definition, Internal Capability & Business Model Viability, Market & Competition, Negative & Risk), driven by the registry `group`. *(v0.131.15)*
- **BUG.103** — Guided Refine questions now use plain language: no internal US/AC/idea labels, technical terms explained in the same sentence, questions pitched at user/pain/evidence. *(v0.131.14)*
- **BUG.105** — User stories now render readably in both the Analysis tab and the stored USER_STORIES document: `US-01: <Title>` story sentence, then `Acceptance Criteria` with `AC-01` Given/When/Then lines, blank line between stories. *(v0.131.13)*
- **BUG.104** — Web file pickers use the browser-native input (the same fix Create Idea already used), generalised to a shared `pickUploadFile` for Branding, Guides, avatar and backup restore (JSON accept fixed); picker errors now surface, and Connect Google shows API errors instead of appearing dead. *(v0.131.12)*
- **BUG.101** — Similar ideas rows now show `IDEA-xxxx: <prompt_title>` with the summary excerpt and match score; fixed the `id`/`prompt_title` contract drift that blanked titles and navigation. *(v0.131.11)*
- **REQ.067** — Instance edit uses a Paid switch, future-only renewal date picker and currency-formatted amount. Issue: #149 *(v0.127.0)*
- **REQ.068** — Site-admin People page lists users by site and sites by users with password reset. Issue: #149 *(v0.127.0)*
- **REQ.076** — User stories use numbered US1/AC1 format in the prompt, schema and Markdown renderer. Issue: #150 *(v0.127.0)*
- **REQ.077** — Profile page edits name, email and avatar through /me/settings and /me/avatar. Issue: #150 *(v0.127.0)*
- **REQ.079** — Per-idea, per-release and rolling-window (7 / 30 / 90 days) AI token and cost tracking per provider and model; spend rows now attribute to prompt runs and local Ollama usage is captured; per-idea AI usage panel added to the Analysis tab. *(v0.128.1)*
- **REQ.066** — Bookmark issues: automatically set all notifications and show shortcuts on the dashboard. *(v0.129.0)*
- **REQ.069** — Optional capability for Site admin to connect to Gmail. *(v0.128.3)*
- **REQ.070** — Send notifications via Slack or email. *(v0.129.0)*
- **REQ.071** — Send password resets via email. *(v0.129.0)*
- **REQ.072** — Send invites via email. *(v0.130.0)*
- **REQ.108** — Idea Status dropdown now shows the current status by default; the dropdown includes the current status followed by the admin-legal transition targets. *(v0.131.1)*
- **REQ.078** — Similar ideas for a stored idea: backend `POST /api/v1/ideas/<uuid:idea_id>/similar` added and Flutter client switched to it, so the Similar ideas section renders JSON results instead of an HTML error. *(v0.131.2)*
- **REQ.124** — Refine Idea guided discovery: one focused analytical question per turn, never self-ending, user stop signal delivers the structured snapshot. *(v0.131.3)*
- **BUG.111** — Ideas list pagination controls: Prev/Next bar (`Page X of Y · total`) over the already-paginated backend/controller; selection clears per page. *(v0.133.0)*
- **BUG.112** — Diagnose failures timed out at 20s on cold local models; both diagnose paths now use 120s and the resolved stage model, with a busy state on the button. *(v0.133.0)*
- **BUG.113** — Repeat of BUG.107 reported on IDEA-4794: Dec 13 rerun still showed pre-fix skip behaviour (stale-worker run); test runner now stamps `runner v2` into run messages so stale code is obvious, and checks execute/fail honestly on current workers. *(v0.133.0)*
- **BUG.114** — Copy logs on the Build tab silently did nothing before logs were loaded; it now fetches logs first and reports empty logs. *(v0.133.0)*
- **BUG.122** — Tests now auto-run once after a build verifies healthy (new `test_runs.triggered_by`); failed verification marks seeded checks skipped with the cause instead of leaving them not_run. *(v0.133.10)*
- **BUG.123** — Deterministic sanitizer: module-level DATABASE_URL assignment rewritten to SQLALCHEMY_DATABASE_URI, known-bad package pins/names sanitized (osqlite / sqlite-utils==0.31.0 / sqlalchemy>=2.6), malformed build file entries coerced. *(v0.133.10)*
- **BUG.124** — Build tab Write files button disabled with a plain reason when no valid preview exists (was a silent no-op). *(v0.133.10)*
- **BUG.126** — Re-verify now repairs written files in place (known-bad pins, config keys) before booting — no model call or user edits. *(v0.133.11)*
- **BUG.127** — Confirm-write lint exempts imports of files already present in the build repo (e.g. `from app import db`), so incremental previews aren't rejected. *(v0.133.11)*
- **BUG.128** — Build preview with no runnable entry point fails with a precise reason fed into the retry loop. *(v0.133.11)*
- **BUG.132** — Port validation is now mandatory on every Start: derive the real port from source/argv/spec, allocate a free one (Brainstormer itself owns 8000), rewrite source, argv, health/open URLs. *(v0.133.13)*
- **BUG.133** — SQLAlchemy config repair replaces an existing defaultless assignment and dedupes duplicate assignments instead of appending a second line. *(v0.133.13)*
- **BUG.134** — In-place repair upgrades old Flask-SQLAlchemy pins to >=3.1,<4 and old Flask pins to >=2.2.5,<3 so written builds install a compatible stack. *(v0.133.13)*
- **BUG.155** — Module-level SQLAlchemy table creation hoisted out of the main block / unused zero-arg `init_db()` called so tables exist under `flask run` (IDEA-11358, IDEA-11233). *(v0.133.28)*
- **BUG.156** — sqlite3.Row results are converted for `jsonify` and fetchone attribute access is rewritten to item access (IDEA-11233). *(v0.133.28)*
- **BUG.157** — `db.create_all()` repair only runs in files that own a Flask app; models-only modules are skipped (avoided `NameError: app` from v0.133.28). *(v0.133.29)*
- **BUG.158** — `init_db()` repair only counts calls outside the main block, so an `init_db()` call trapped under `if __name__ == '__main__'` gets a module-level call too (IDEA-11233). *(v0.133.30)*
- **BUG.159** — _(reserve — next free BUG id; fill this row when a new bug is planned, then bump the reserve.)_ *(outstanding)*
- **REQ.134** — Capability model roles (`code`, `analysis`, `chat`, `utility`) with any configured provider, per-run overrides, provider-agnostic `code` queue/worker, embeddings off the ollama queue and role context caps. Design: `docs/design/REQ.134-model-roles-and-queue-routing.md`. *(v0.133.31–v0.133.33)*
- **REQ.135** — Persistent running-task indicator on Idea detail tabs while a build or action is in flight. *(planned, R6)*
- **BUG.154** — Negative-input detection for sample payloads uses the check name (or a description expecting 400/422 without a success code), so derived positive POST checks get valid data. *(v0.133.26)*
- **BUG.153** — Positive POST/GET API checks send sample payloads derived from the handler's fields (negative checks still send `{}`). *(v0.133.25)*
- **BUG.152** — API checks without a named expected status require a 2xx/3xx response (404 no longer passes). *(v0.133.24)*
- **BUG.151** — Missing-`os`-import repair only counts a module-level `import os` (a local one inside another handler did not cover module-level use). *(v0.133.23)*
- **BUG.150** — Code using `os.` without importing `os` (older injected uploads step) gets `import os` added at preview, confirm-write and in-place repair. *(v0.133.22)*
- **BUG.149** — Late routes after `if __name__ == '__main__':` are moved before it; smoke readiness accepts any HTTP response (404 = app up); upload-form detection requires a file input. *(v0.133.21)*
- **BUG.148** — Derived POST checks accept any 2xx (201 Created no longer flagged as a failure of an expected-200 check). *(v0.133.20)*
- **BUG.146** — Generated Flask-SQLAlchemy apps get `db.create_all()` before the main block when models exist without it. *(v0.133.19)*
- **BUG.147** — Model classes referenced via `.to_dict()` get a default column-based `to_dict()` method. *(v0.133.19)*
- **BUG.145** — Test runner's smoke app now binds a freshly allocated free port (rewriting flask CLI/script port), and readiness requires its own process to stay alive. *(v0.133.18)*
- **BUG.144** — Port rewrite handles `--port N` value pairs correctly (`flask run --port 5000` → `--port 5002`, not `--port 5002 5000`). *(v0.133.17)*
- **BUG.143** — Busy port on Start now relocates the app (old early conflict check failed before the preflight could run), and verification requires the managed app to be running instead of trusting any 200 on the URL. *(v0.133.16)*
- **BUG.140** — Injected root route now includes a working `POST /upload` handler (plus in-place repair for written apps), fixing the 404 on the upload form Brainstormer itself adds. *(v0.133.15)*
- **BUG.141** — Bare `create_engine()` without a URL is given the local SQLite default URL. *(v0.133.15)*
- **BUG.142** — Duplicate `app = Flask(__name__)` re-assignments are removed so earlier config (SQLAlchemy URI) survives. *(v0.133.15)*
- **BUG.135** — Generated e2e checks that name a verb and path separately are executed instead of skipped. *(v0.133.14)*
- **BUG.136** — Test runner no longer leaks Brainstormer's Postgres `DATABASE_URL` into the smoke app, so HTTP checks run against a real app. *(v0.133.14)*
- **BUG.137** — Re-verify adds known packages for imports missing from requirements (creating the file in the app's workdir) and re-derives the pip step so they install. *(v0.133.14)*
- **BUG.138** — Upload forms found in the generated app are submitted by the test runner; a missing endpoint now fails as 404. *(v0.133.14)*
- **BUG.139** — Re-running tests re-evaluates every check instead of replaying the previous run's results. *(v0.133.14)*
- **BUG.130** — SQLAlchemy 2.1 removed `__all__` and broke Flask-SQLAlchemy at boot; pin sanitizer narrowed to `SQLAlchemy>=2.0,<2.1` (applies to generated manifests and in-place repair). *(v0.133.12)*
- **BUG.129** — Test-run status marks runs started before the current build verification as stale. *(v0.133.11)*
- **BUG.125** — Orphaned auto-repair runs release their one-shot flag so Re-verify can queue a new repair after a worker restart. *(v0.133.10)*
- **BUG.121** — Pip dependency-resolution failures (`osqlite`, unresolvable `sqlite-utils` pin on IDEA-11334/11422) classified `unknown` so no repair queued; new `bad_dependency` kind (repairable) + prompt package guidance. *(v0.133.9)*
- **BUG.120** — Boot-repair regeneration reproduced the SQLAlchemy config-key mistake (and a syntax error): added deterministic config-key repair at preview/confirm and a Python syntax check in manifest lint feeding the retry loop. *(v0.133.7)*
- **BUG.119** — Generated Flask apps set `config['DATABASE_URL']` instead of `SQLALCHEMY_DATABASE_URI`, so first boot died with a RuntimeError classified `unknown` (no repair queued). Found live on IDEA-11358's first confirm-write; classifier + repairable kind + exact prompt idiom added. *(v0.133.6)*
- **BUG.118** — Build preview lint rejection now regenerates up to twice, feeding back the exact offending lines and escalating instructions, after Dec 15 evidence that gemma3 re-emitted stubs after the single BUG.110 retry. *(v0.133.5)*
- **BUG.117** — BUILD_REVIEW auto-reviews could never store on Postgres: registered and auto-queued after every write but missing from the ActionType enum and PG `actiontype`; member + migration `bug117enum01` added and registry↔enum parity guard extended. *(v0.133.4)*
- **BUG.116** — Startup diagnosis blamed missing PostgreSQL for IDEA-5864: stale `psycopg2-binary==2.9.3` pin fell back to a source build needing `pg_config`, and the app had no `DATABASE_URL` default. Fixed by SQLite-by-default policy, pin repair, and deterministic native-build classification. *(v0.133.1)*
- **BUG.115** — Poor success generating working apps: measured funnel (122 runs → 77 previews → 34 written → 0/7 running) via `scripts/build_funnel_report.py`; slice 1 (deps import check, pin repair, SQLite-default supervision) shipped v0.133.1 — all four slices shipped (v0.133.1–v0.133.3); measurement gate remains. *(in-progress)*
- **BUG.106** — App start failed with `name '_re' is not defined` (runner called `_re.fullmatch` with only `re` imported) for bare-interpreter specs like IDEA-4794's `python3 src/app.py`; diagnose endpoints now send real log context and never echo a raw fragment. *(v0.131.17)*
- **BUG.107** — Generated API checks now actually run: method+path parsed from each check's name/description and executed against the smoke app with its real HTTP method and evidence recorded, instead of silently skipped on exact-prefix mismatch. *(v0.131.18)*
- **BUG.110** — Build preview lint rejection (TODO/FIXME/placeholder marker) now regenerates once with the deterministic problems fed back instead of failing the run. *(v0.131.21)*
- **BUG.109** — Postgres `actiontype` enum was missing the REQ.103–107 values (no migration/psql ADD VALUE), so SWOT/Unit Economics/Risk Register results could not be stored; migration + CI parity guard + coercive secondary-output validators added. *(v0.131.20)*
- **BUG.108** — Brief (PRD) restructured to the User Stories shape: bulleted sections, typed scope, and FR-XX requirements with AC-XX acceptance criteria; legacy string shapes coerced. Design: `docs/design/BUG.108-brief-format.md`. *(v0.131.19)*
- **REQ.125** — Similar Ideas list format `IDEA-XXX: Prompt name (STATUS)`, `Match: xx%`, then idea content. *(v0.132.0)*
- **REQ.126** — Dashboard Most Voted format: title with (STATUS), up/down vote counts, then idea summary. *(v0.132.0)*
- **REQ.127** — Dashboard Most Commented format: title with (STATUS), idea summary, then latest comment (date, user, body). *(v0.132.0)*
- **REQ.128** — Dashboard Recently Run format: title with idea (STATUS), then run status · job at datetime for duration. *(v0.132.0)*
- **REQ.129** — Dashboard pie chart: `<count>: <STATUS>` labels outside slices, legend removed, tap-to-filter unchanged. *(v0.132.0)*
- **REQ.133** — Dashboard Bookmarked format: shared `IDEA-XXX: Prompt name (STATUS)` template with summary excerpt (payload gains `summary`). *(v0.133.8)*
- **REQ.130** — Tags on Ideas: many-to-many tags, searchable, selectable from existing or newly created, for grouping ideas by any dimension. *(planned)*
- **REQ.132** — Apply Guided Refine snapshot to the idea via diff-confirm dialog and audited PATCH merge; applied state persists across reload. Design: `docs/design/REQ.132-apply-refine-snapshot.md`. *(v0.132.0)*
- **REQ.131** — Analysis tab rows now record the provider and model after the version number (`Label v2 · provider · model (current)`). *(v0.131.16)*
- **REQ.124** — Interactive Guided refine panel on the Idea tab: one question at a time in prose, Stop (or a typed stop signal) delivers the validated snapshot as the current Refine result; additive, idea fields untouched. *(v0.131.9)*
- **REQ.103** — Value Proposition Canvas: new secondary analysis action mapping the idea through Customer Profile → Jobs/Pains/Gains, Value Map → Products/Pain Relievers/Gain Creators, strongest fit and mismatches; ordered after User Stories; the Analysis list now renders grouped by refinement, capability and risk sections. *(v0.131.8)*
- **REQ.104** — SWOT Analysis: new secondary analysis action with strengths, weaknesses, opportunities, threats and 2-3 strategic insights; ordered after VRIO. *(v0.131.4)*
- **REQ.105** — Unit Economics & Financial Modeling: new secondary analysis action covering CAC, ARPU/AOV, gross margin, LTV, LTV:CAC, CAC payback, burn/break-even and sensitivity; ordered after the Business Model Canvas. *(v0.131.5)*
- **REQ.106** — Regulatory/IP/Compliance Check: new secondary analysis action with compliance areas, IP notes and counsel-verification questions; ordered after Pre-Mortem. *(v0.131.6)*
- **REQ.107** — Risk Register & Mitigation Matrix: new secondary analysis action with risk entries (likelihood, impact, early warning, mitigation, contingency, owner); ordered after Pre-Mortem. *(v0.131.7)*
- **REQ.022** — Vote on comments. Comments now support up/down voting from the idea detail thread and the Dashboard Most-commented list; backend comment-vote endpoint and dashboard vote fields. *(v0.131.0)*
- **REQ.023** — Comment votes on Dashboard for all roles. Dashboard comment voting UI for all user roles. *(v0.131.0)*
- **REQ.073** — Guardrails. *(outstanding)*
- **REQ.074** — Cost and tokens per instance. Delivered under **REQ.079** (v0.128.0): instance-level `instance_spend_cents` with window/provider/model breakdowns and per-idea/per-release usage endpoints. *(v0.128.0)*
- **REQ.075** — Cost and tokens per release. Delivered under **REQ.079** (v0.128.0): release-level ledger rollup over run attribution. *(v0.128.0)*
- **BUG.094** — Instance switching is available from the account menu on every page, with one shared entry path for picker and deep links. Issue: #127 *(v0.118.8)*
- **BUG.095** — Instance-scoped SITE_ADMIN users now see the Admin menu; site-only pages remain gated. Issue: #127 *(v0.118.8)*
- **REQ.001** — REQ.001/REQ.002: user avatars (URL-based) with upload and display on admin/users. *(v0.96.7)*
- **REQ.002** — REQ.001/REQ.002: user avatars (URL-based) with upload and display on admin/users. *(v0.96.7)*
- **REQ.003** — REQ.003-REQ.008: Product Manager role, password reset, Prompts visibility gating, test user. *(v0.96.3)*
- **REQ.008** — REQ.003-REQ.008: Product Manager role, password reset, Prompts visibility gating, test user. *(v0.96.3)*
- **REQ.009** — REQ.009: more visible upvote/downvote controls (filled tonal buttons + larger count). *(v0.96.4)*
- **REQ.010** — REQ.010-REQ.014: user/admin/PM dashboard page with ideas-by-stage, most-voted, recent runs; rerun button on activity runs. *(v0.96.5)*
- **REQ.014** — REQ.010-REQ.014: user/admin/PM dashboard page with ideas-by-stage, most-voted, recent runs; rerun button on activity runs. *(v0.96.5)*
- **REQ.015** — REQ.015: admin can edit member name/email. *(v0.96.4)*
- **REQ.016** — REQ.016: user avatar upload (file upload to /static/avatars). *(v0.96.9)*
- **REQ.017** — REQ.017: paid instance guide upload (markdown, max 10 MB) via Settings > Guides. *(v0.96.11)*
- **REQ.018** — REQ.018: dashboard ideas-by-stage now a pie chart. *(v0.96.9)*
- **REQ.019** — REQ.019: most-voted shows voting details. *(v0.96.9)*
- **REQ.020** — REQ.020: most-commented shows latest comment. *(v0.96.9)*
- **REQ.021** — REQ.021: recent runs show job/provider/model/duration. *(v0.96.9)*
- **REQ.022** — Vote on comments. Allow voting on comments *(outstanding)*
- **REQ.023** — Comment votes on Dashboard for all roles. Include voting on comments on the Dashboard shown for all roles *(outstanding)*
- **REQ.024** — REQ.024: Analysis list shows first 3 lines of Exec Summary. *(v0.96.17)*
- **REQ.025** — REQ.025: Chat no longer starts with generic comment. *(v0.96.17)*
- **REQ.026** — REQ.026: Rerun creates V2 not V1. *(v0.96.17)*
- **REQ.027** — REQ.027: Shows COMPETITOR_ANALYSIS not COMPETITOR. *(v0.96.17)*
- **REQ.028** — REQ.028: Copy analysis output to clipboard. *(v0.96.17)*
- **REQ.029** — REQ.029: Refresh button on Activity/Recent Runs. *(v0.96.17)*
- **REQ.030** — REQ.030: Dashboard comments show user who posted. *(v0.96.21)*
- **REQ.031** — REQ.031: Idea title format updated (IDEA-number: Prompt title - first 2 lines). *(v0.96.21)*
- **REQ.032** — REQ.032: Pipeline running indicator on idea detail. *(v0.96.21)*
- **REQ.033** — REQ.033: Lifecycle actions (Brief/Design/Build) separated from secondary analysis. *(v0.96.21)*
- **REQ.034** — REQ.034: Run full pipeline available for all phases after spark. *(v0.96.21)*
- **REQ.035** — REQ.035: Idea numbers continue to lead Ideas list titles, and idea detail now uses the same format. *(v0.101.0)*
- **REQ.036** — REQ.036: Admin Activity → Recent Runs has an Idea number filter. Partial matches such as `9401` work alongside the existing outcome, job and model filters. *(v0.101.0)*
- **REQ.037** — REQ.037: Idea detail titles now show the idea number before the title, for example `IDEA-9401: Title check idea`. *(v0.101.0)*
- **REQ.038** — Bookkeeping: the v0.100.0 status-bar items were renumbered to REQ.038/REQ.039, the duplicated v0.96.21 release block was merged, and the roadmap regained RM-005. *(v0.101.0)*
- **REQ.039** — Bookkeeping: the v0.100.0 status-bar items were renumbered to REQ.038/REQ.039, the duplicated v0.96.21 release block was merged, and the roadmap regained RM-005. *(v0.101.0)*
- **RM-002** — Coverage ratchet to 85%. Gate restored to 75% with tests for release and supervision wrappers; the ratchet to 85% remains. *(outstanding)*
- **RM-003** — Added a local git clone/commit/push round-trip plus a live scratch-repo test gated by `CI_TEST_PAT`; PAT stays out of argv and output. *(v0.109.7)*
- **RM-004** — OpenCode attach-mode auth. Investigate and fix LAN attach-mode auth: `OPENCODE_PASSWORD`/server password from `~/.config/opencode/service.json` is rejected by the v2 CLI client. Replace the current Ollama workaround for SHIP/SCALE once verified. *(outstanding)*
- **RM-005** — Bookkeeping: the v0.100.0 status-bar items were renumbered to REQ.038/REQ.039, the duplicated v0.96.21 release block was merged, and the roadmap regained RM-005. *(v0.101.0)*
- **RM-010** — Roadmap updated: RM-010 completed (cutover flip) and replaced by RM-013 for template removal after monitoring. *(v0.89.0)*
- **RM-011** — Roadmap reset to outstanding-only work with unique IDs and phased releases; added `ReleaseNotes.md`. Removed RM-011 (Tests tab) as already shipped in earlier releases (e.g. v0.77.0). *(v0.88.2)*
- **RM-012** — Roadmap cleanup: removed RM-012 (forgotten password flow) and RM-020 (multi-instance membership/switching) as already shipped in earlier releases. *(v0.89.0)*
- **RM-013** — **Flutter/legacy web cutover:** legacy Jinja web routes were retired by default (`LEGACY_WEB_ENABLED=False`, returning 410) in v0.89.0, then fully removed in v0.112.11: page routes, admin HTML pages, templates and legacy static assets are deleted, and `LEGACY_WEB_ENABLED` is gone. User-management APIs moved to `/api/v1/admin/users/...`; old `/jinja/*` URLs now open the Flutter app. *(v0.112.11)*
- **RM-020** — Roadmap cleanup: removed RM-012 (forgotten password flow) and RM-020 (multi-instance membership/switching) as already shipped in earlier releases. *(v0.89.0)*
- **RM-040.1** — HOLD<br>Site Administrator should be able to configure default Guides for each phase, and this will apply across all instances.  On first configuration, this should be copied to all instances.  Instance administrator should be able to Guides should be. *(outstanding)*
- **RM-051** — Live Stripe loop (deferred design): product/price to entitlement mapping, Checkout and Customer Portal, idempotent webhook grant/gate/revoke, metered usage, prepaid credits, dunning and NZD/GST invoices. *(HOLD — deferred)*
- **RM-052** — Design documents now carry typed screen/entity/endpoint specs; legacy summaries are filled from them, and BUILD_CODE receives a capped "Design contract" section instead of a key-only analysis summary. *(v0.102.0)*
- **RM-053** — Build manifests are rejected by deterministic checks for unsafe paths, source files over 300 lines and TODO/FIXME/placeholder stubs, both at preview and before writing. *(v0.103.0)*
- **RM-054** — Generated builds ship a server-authored `AGENTS.md` with stack, layout, commands and editing rules, replacing any model-generated copy. *(v0.103.0)*
- **RM-055** — BUILD_CODE offers three selectable checkpoints (data/happy path, screens/routes, hardening); each narrows the prompt, records its stage, and extends the existing repo snapshot. *(v0.104.0)*
- **RM-056** — `num_ctx` is configurable on stage and release AI settings, forwarded to Ollama and local OpenCode sandbox runs, with documented VRAM trade-offs and a schema migration. *(v0.103.1)*
- **RM-057** — Added `docs/opencode-workflow.md` covering read-only planning, worktree isolation, checkpoint commits, fast checks, PR review, squash merge and cleanup; linked from `AGENTS.md`. *(v0.101.2)*
- **RM-058** — Decomposed the four oversized modules into focused helper modules (`build_file_helpers`, `build_port_helpers`, `task_helpers`, `idea_helpers`, `instance_helpers`), re-exported for compatibility; URLs and behaviour unchanged. *(v0.108.0)*
- **RM-059** — Pydantic request contracts on idea creation and action runs, with early 400s; `check_api_contract.py` verifies both schemas and the response envelope keys. *(v0.105.0)*
- **RM-060** — Consolidated `Guides/` and `guidelines/` into one `guidelines/` catalogue; duplicates removed, unique guides moved and all spec/doc references updated. *(v0.105.1)*
- **RM-061** — Added black/isort/mypy pre-commit hooks and an advisory `fast-checks` CI job; required enforcement is tracked as RM-069 until the existing baseline is clean. *(v0.104.1)*
- **RM-062** — `main` is protected: PRs required, with `guardrails` and `drill` as required status checks. *(v0.101.2)*
- **RM-063** — Documented worktree isolation and `session_move` for agent sessions; the primary checkout, dev servers, DB and venv stay untouched. *(v0.101.2)*
- **RM-064** — One GitHub issue per outstanding R5 item, linked from its roadmap row, plus a PR template requiring `Closes #N`, scope checks, verification commands and release bookkeeping. *(v0.101.2)*
- **RM-065** — RM-065: removed the GitHub PAT embedded in the `origin` remote URL; git now authenticates through the `gh` credential helper. Added `scripts/check_no_credentials_in_config.py` to pre-commit and CI so credential-bearing remote URLs are rejected before they leak. *(v0.101.1)*
- **RM-066** — RM-066: untracked `certs/server.key` and `certs/server.crt` and added `certs/` to `.gitignore`; local TLS material is generated by `scripts/gen_certs.sh` and is never committed. *(v0.101.1)*
- **RM-067** — RM-067: the backup drill now runs with `--no-cov` so the narrow test suite is not failed by the global coverage gate. Both workflows now trigger on PRs and pushes to `main` only, removing duplicate CI runs. *(v0.101.1)*
- **RM-068** — `pip-audit` gates CI on new advisories; dependency upgrades cleared all accepted advisories and the baseline is now empty. *(v0.106.0)*
- **RM-069** — `fast-checks` is required: black/isort clean across `app` and `tests`, and mypy gated by a reviewed baseline that fails only on new errors. *(v0.107.0)*
- **RM-070** — Upgraded the 12 flagged packages plus boto3/botocore; `pip-audit` now reports zero advisories and the reviewed baseline is empty. *(v0.106.0)*
- **RM-071** — Automatic post-build release review with structured suggestions, shown in the Build tab; analysis only. *(v0.109.0)*
- **RM-072** — Required CI guardrail ensuring Flutter's `kAppVersion` matches the backend `VERSION` file. *(v0.109.2)*
- **RM042** — RM042: full run from Spark to Build preview (instance admin only). *(v0.96.7)*
- **RM050** — HOLD. *(outstanding)*
- **BUG.186** — Child ideas show their parent association (`Child of IDEA-xxxx: <title>`) in the Flutter idea detail heading and list rows; backend already returns `parent_reference_code` and `parent_title`. *(v0.135.0)*
- **BUG.187** — `runner v8` seeds multipart upload endpoints (CSV `time,temperature,pressure`) and description query parameters so generated apps with file-import APIs get real resource IDs for follow-on checks; unseedable dependent checks are skipped with a reason. *(v0.135.1)*
- **REQ.138** — Editing idea content marks downstream Brief/Design/Build results as Stale (derived from `IdeaEdit` timestamps) while keeping them usable. Design: `docs/design/REQ.138-stale-pipeline-after-edit.md`. *(v0.135.0)*
- **REQ.148** — Prompts list gains keyword/provider/model search, active/paused filtering, server-side pagination, and lifetime runs/failures plus 7-day discard rate on each row. Design: `docs/design/REQ.148-prompts-list.md`. *(v0.135.0)*

## Additional comments

Decisions made in the agentic-readiness planning session (2026-11-27):

- **Bandit policy:** fail on medium and above; nine reviewed intentional findings carry `# nosec` annotations, low-severity cleanup remains outstanding.
- **TLS material:** `certs/` is generated locally by `scripts/gen_certs.sh` and is never committed.
- **Branch protection:** initially requires `guardrails` and `drill` only; Flutter checks are not yet required.
- **RM-052 compatibility:** typed design fields keep the legacy string fields populated so current document views and comments stay working.
- **Traceability:** each outstanding R5 item has a GitHub issue linked in its roadmap row; PRs close it with `Closes #N` and squash-merge.
- **Merge order:** CI repairs landed before the RM-065 release PR; stable tags mark known-good points before risky work.
- **Backup policy (accepted 2026-12-01):** daily snapshot with 7-day rolling retention, one monthly snapshot kept for 12 months, a pre-upgrade snapshot, quarterly restore drill, target RPO 24 hours and RTO 1 hour, and deletion only on that published schedule. Full policy in `docs/backup-policy.md`.
- **Agentic phase designs (2026-12-30):** all R5 designs cover phased builds, full-pipeline runs and sequential release builds through the shared `run_secondary_action()` / `_write_confirmed_build()` path. GitHub push is treated as a prerequisite (BUG.189) before generated `.opencode/` scaffolding and local Git checkpoints are trusted end-to-end. The pre-existing local Chat bug row took BUG.188; next reserves are REQ.154 and BUG.190.

## Decisions

Standing decisions that constrain delivery (do not relitigate without cause). Historical context lives in git history and prior release notes.

- **D-01 Tenancy:** single database with `instance_id`; server-side scoping enforces access, Postgres RLS is a defence-in-depth failsafe.
- **D-02 Provisioning:** copy-on-create from the template instance for config only; never copy keys or content.
- **D-03 Tokens:** JWT `instance_id` remains optional for legacy compatibility until the Flutter client is the only client; treat unscoped traffic as legacy.
- **D-04 Lifecycle:** skip-level moves allowed, no gates; Archive is reversible (restore to prior stage) and read-only for secondary actions.
- **D-05 Providers:** LiteLLM-based routing; budgets refuse-fast by default with explicit queue/degrade options where configured.
- **D-06 Backups:** backup before upgrades and prove by restore; no silent auto-pruning. The accepted policy in `docs/backup-policy.md` sets daily/monthly retention, quarterly drills and RPO/RTO targets.
- **D-07 UI strategy:** retire legacy Jinja once Flutter parity is proven; avoid long-lived dual maintenance.
- **D-08 Integrations:** GitHub uses a per-instance PAT with direct push; Slack messaging is two-way.
- **D-09 Agentic builds:** generated apps ship a server-authored `AGENTS.md`, pass manifest lint, and derive run instructions in code; model prose never defines how to run a build.
- **D-10 Refactor strategy:** keep brainstormer's layer-based Flask layout; decompose oversized modules incrementally, never reorganise into feature folders.
- **D-11 GitHub flow:** `main` is protected and PR-only; work happens on short-lived issue-scoped branches in worktrees and lands via squash merge. The project Git rules override the global agent defaults.
- **D-12 Deployment safety:** deploy credentials are short-lived and per-instance, never baked into repos or images; data volumes stay outside deployed artefacts. Every upgrade requires a verified backup and restore, health-gated promotion, automatic rollback, and expand/contract migrations. Spend is capped with soft and hard limits.
- **D-13 UI completeness:** a feature is not done until the relevant user can use it through the app. API-only delivery is acceptable only when the item explicitly records an exemption.
