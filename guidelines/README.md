# Guides Index

This directory is the **single source of truth** for shared guides used by **Brainstormer (BS)** and by the run dialog's guideline injection (`guidelines/*.md`). It is also a reusable template library for future projects and the planned replatforming. Guides are deliberately generalised — **not every guide applies to every project**.

There is no second `Guides/` copy: reference paths in specs and docs use `guidelines/`.

## Key terms

- **BS** = Brainstormer. Where a guide says "check the BS baseline", it means the Brainstormer project baseline: `AGENTS.md` (root), `Guardrail.md` (root), and `docs/Design.md` (root) for V1 work, or `docs/Design.md` for V2 (multi-tenant / multi-provider / Flutter) work. When reusing these guides as templates in another project, substitute that project's own baseline documents.
- **Canonical project standards** always win on conflict: root `AGENTS.md` (venv layout, black/isort/mypy, pytest) and `Guardrail.md` (security controls). If a guide disagrees with them, follow `AGENTS.md`/`Guardrail.md` and raise the discrepancy.

## Status labels

Each guide carries a status header:

| Status | Meaning |
|---|---|
| **Adopted** | Applies to Brainstormer today. Follow it now. |
| **Aspirational** | Not yet implemented in Brainstormer but planned (e.g. replatforming targets). Use for new work only where noted. |
| **Template** | Reusable pattern for future/greenfield projects. Does not describe Brainstormer as-built. |

## Guide catalogue

| Guide | Status | Applies to Brainstormer today? |
|---|---|---|
| `Guide_ProjectOverview.md` | Adopted (with BS deltas) | Yes — architecture rules, AI interaction, backend contract |
| `Guide_Python.md` | Adopted (with BS deltas) | Yes — with project tooling (`venv/`, black/isort/mypy) |
| `Guide_Database.md` | Adopted (with BS deltas) | Yes — ORM-first, SQLite/Postgres, safe migrations |
| `Guide_SecurityBasic.md` | Adopted | Yes — complements `Guardrail.md` (which remains authoritative) |
| `Guide_Upgrades.md` | Adopted (selectively) | Container, migration, and rollback practices — yes; Flutter/Supabase-specific tooling — no (see Aspirational) |
| `Policy_Privacy.md` | Template (placeholder) | No — placeholder text; tailor + legal review before any release relies on it (required gate before any hosted-AI or social-login rollout per `docs/Design.md` §12) |
| `Guide_Flutter.md` | Adopted | Yes — the `flutter/` client (Riverpod, dumb widgets, tokens) |
| `Guide_UITesting.md` | Adopted | Yes — pytest owns API behaviour; widget/golden/integration in `flutter/test/` |
| `Guide_Autonomous.md` | Adopted | Yes — default guideline for unattended runs; no questions, typed output, verified results |
| `Guide_SocialLogin.md` | Adopted-for-V2 (Template otherwise) | V2 only — social login + multi-tenancy per `docs/Design.md` §4; no social login in V1 |
| `Guide_MultiTenantAIConnectivity.md` | Adopted-for-V2 (Template otherwise) | V2 only — proxy, virtual keys, budgets per `docs/Design.md` §7; V1 calls local Ollama directly |
| `Guide_SecuringWithSSL.md` | Adopted | Yes — local self-signed TLS and production certificate guidance |
| `Guide_FullStack.md` | Template | Reusable full-stack pattern; not an as-built Brainstormer description |
| `Guide_FullStack2.md` | Template | Alternative full-stack pattern; not an as-built Brainstormer description |

## Conventions used across guides

- Python virtual environment: `venv/` (activate with `source venv/bin/activate`).
- Formatting/linting/typing: `black`, `isort`, `mypy`.
- Tests: `pytest` (see root `pyproject.toml` for coverage gates).
- Secrets: `.env` (gitignored) + `.env.example`. Never commit secrets; never store them under `docs/`.
- Spelling: New Zealand English.
