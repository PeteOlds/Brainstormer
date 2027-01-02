# Brainstormer — Roadmap

**Generated from GitHub issues** by `scripts/generate_roadmap.py`. Do not hand-edit the table; open or close an issue instead. Shipped work is in [docs/ReleaseNotes.md](docs/ReleaseNotes.md) and GitHub Releases.
**Version:** 0.141.1 · [Open issues](https://github.com/PeteOlds/Brainstormer/issues)

Spec baselines: `docs/Design.md`, `Guardrail.md`. Standing decisions: see **Decisions** below.

## How to use this roadmap

- **One item = one GitHub issue** titled `<ID> — Short title`, with type/status/phase/priority labels and a milestone.
- **One slice = one branch = one PR** with `Closes #N`; squash merge on green CI closes the issue automatically.
- **Status is orthogonal to type.** `status:hold` means intentionally parked with a revival trigger; abandon with `gh issue close N --reason "not planned"` rather than leaving it on hold.
- **Design record:** a requirement touching schema/migrations, a new screen or a cross-cutting flow gets `docs/design/REQ.xxx-<slug>.md` *before* implementation (template: `docs/design/README.md`) and the `design-required` label.
- **UI completeness (D-13):** an item is not done until usable in the app; API-only delivery needs an explicit `api-only-exemption` label.
- **ID reserves** are recorded below and never reused; run `python scripts/setup_github.py` to keep labels/milestones in sync.

## Outstanding work by phase

| Phase | Issue | ID | Title | Status | Priority | Design |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | [#290](https://github.com/PeteOlds/Brainstormer/issues/290) | RM-002 | Coverage ratchet to 85% | in-progress | P2 | — |
| R4 | [#294](https://github.com/PeteOlds/Brainstormer/issues/294) | REQ.053 | GitHub deploy hardening | planned | P2 | — |
| R4 | [#291](https://github.com/PeteOlds/Brainstormer/issues/291) | RM-004 | OpenCode attach-mode auth | planned | P1 | — |
| Backlog | [#300](https://github.com/PeteOlds/Brainstormer/issues/300) | BUG.115 | Review poor success in generating working apps | in-progress | P0 | — |
| Backlog | [#304](https://github.com/PeteOlds/Brainstormer/issues/304) | BUG.188 | Chat answer lost on IDEA-11892 | planned | P1 | — |
| Backlog | [#305](https://github.com/PeteOlds/Brainstormer/issues/305) | QST.001 | Clarify value question | planned | P2 | — |
| Backlog | [#299](https://github.com/PeteOlds/Brainstormer/issues/299) | REQ.073 | Guardrails | planned | P2 | — |
| Backlog | [#301](https://github.com/PeteOlds/Brainstormer/issues/301) | REQ.130 | Tags on Ideas | planned | P2 | docs/design/REQ.130-tags-on-ideas.md |
| Deferred | [#297](https://github.com/PeteOlds/Brainstormer/issues/297) | BUG.010 | Spend/budget tab duplication | hold | P2 | — |
| Deferred | [#298](https://github.com/PeteOlds/Brainstormer/issues/298) | BUG.070 | System settings tile wording | hold | P2 | — |
| Deferred | [#302](https://github.com/PeteOlds/Brainstormer/issues/302) | BUG.159 | Consistent button formatting | hold | P2 | — |
| Deferred | [#293](https://github.com/PeteOlds/Brainstormer/issues/293) | REQ.050 | Railway deployment adapter | hold | P2 | — |
| Deferred | [#303](https://github.com/PeteOlds/Brainstormer/issues/303) | REQ.136 | AI-assisted prompt and job tuning | hold | P2 | — |
| Deferred | [#295](https://github.com/PeteOlds/Brainstormer/issues/295) | RM-040.1 | Default Guides | hold | P2 | — |
| Deferred | [#292](https://github.com/PeteOlds/Brainstormer/issues/292) | RM-051 | Live Stripe billing loop | hold | P2 | — |
| Deferred | [#296](https://github.com/PeteOlds/Brainstormer/issues/296) | RM050 | Updated README | hold | P2 | — |

## ID reserve register

| Next REQ | Next BUG |
| --- | --- |
| REQ.159 | BUG.199 |

## Agentic-readiness design notes

Guidance applied to both generated apps and brainstormer itself. These are standing principles, not work items; outstanding work is tracked in the tables above.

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
