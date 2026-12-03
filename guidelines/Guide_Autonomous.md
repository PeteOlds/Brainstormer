# Best Practice Guide: Autonomous Runs

> **Status: Adopted.** Select this guideline for stages or releases that must run without a human in the loop. It complements the shared base prompt and the engineering contract.

An autonomous run has no user to answer questions, choose a provider or approve a design. The agent must make the work self-contained and verifiable.

## Rules

1. **Never ask a question.** Where the brief is ambiguous, state an explicit assumption in `assumptions_risks` (or the equivalent field) and continue. Open questions that require a human make an autonomous run incomplete.
2. **Keep outputs typed and bounded.** Return only the JSON required by the action schema. No prose, no markdown fences, no commentary around the object.
3. **Plan before multi-file edits.** Name the files and the intended change, then make small commits or checkpoints. Do not rewrite unrelated code.
4. **Prefer a thin runnable slice.** A working endpoint or screen with a fast test beats broad scaffolding. Keep source files roughly 150–300 lines.
5. **Validate at boundaries.** Validate model output, API payloads and database records with schemas. Never trust prose as a contract.
6. **Separate pure logic from I/O.** Network, file and database access stay at the edges so the core can be tested quickly.
7. **Pin compatible dependencies.** Flask 2.0.x needs Werkzeug <3; prefer Flask >=3 with Werkzeug >=3 and SQLAlchemy >=2 on Python 3.12.
8. **Trust the checks, not the claims.** Manifest lint, dependency repair, tests and health verification decide whether a build is done. If verification fails, read the log tail and apply the suggested fix before declaring success.

## Configuration

- Select `Guide_Autonomous` as a default guideline for SPARK–SCALE in Instance Settings → Phase defaults, or apply it to all stages with the **Apply autonomous defaults** action.
- Release AI settings override stage settings for Scale children; include the guideline there too when relevant.
- Site Administrators can refine the shared wording in Admin → Internal AI Prompts (`base`, `prd_doc`, `design_doc`, `strict_retry`).
