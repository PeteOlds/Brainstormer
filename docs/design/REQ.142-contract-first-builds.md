# REQ.142 — Contract-first builds

Status: planned · Roadmap: Release Unassigned · Design: 2026-12-19

## Context / problem

Generated apps can pass weaker checks while missing requested features. On
IDEA-5132 the model never implemented `/analyze` and `/metadata`; REQ.140
stopped false failures by dropping those checks, but that hid the gap.
Design documents already carry typed `endpoint_specs` and BUILD_CODE already
renders them (`design_contract.py`); nothing enforced that the manifest
actually defines them.

## Proposed design

- **Contract source:** the current DESIGN_DOC typed `endpoint_specs` (method,
  path, request/response) is authoritative. Legacy `api_contracts` prose stays
  prompt context only; parsing sentences as hard requirements caused false
  rejections.
- **Deterministic gate:** `app/services/build_contract.py` extracts required
  endpoints and compares them with routes found in the generated manifest.
  Missing contracted routes raise `BuildManifestError` inside the existing
  BUILD_CODE lint loop, so the preview is rejected and retried with the exact
  violation. After the existing retry budget the run fails — no preview is
  stored, so **Write files** is never offered for a contract-breaking build.
- **Contract tests:** `derive_build_tests()` gains an optional `contract`
  argument. Contract endpoints become checks marked `contract=True` and are
  never dropped by REQ.140's missing-route filter. Tests therefore come from
  the design contract, not only from model prose or inferred routes.
- **No schema change:** uses existing DESIGN_DOC/BUILD_CODE results and
  PromptRun errors. No new table, screen or endpoint.

## Acceptance criteria

- [ ] A manifest missing a contracted route is rejected with the missing route named; retries receive the violation.
- [ ] A manifest satisfying the contract is stored as a preview as before.
- [ ] Contract endpoint checks are seeded and survive the missing-route filter.
- [ ] Legacy string API contracts remain prompt context but are not enforced.
- [ ] Tests for extraction, violation checking, gating and test derivation; full suites before merge.

## Alternatives & risks

- *Drop missing endpoint checks (REQ.140 only)* — hides missing features; rejected as the sole rule.
- *Let the model grade itself* — unreliable; deterministic route comparison is cheap and honest.
- *Require a full OpenAPI schema* — too heavy for small local models; method+path is enforceable now and can grow later.
- Risk: legacy prose designs are not enforced; typed specs are the reliable path. This is deliberate to avoid false rejections.

## Files expected to change

- `app/services/build_contract.py` (new)
- `app/services/build_tests.py`, `app/tasks/ollama_tasks.py`, `app/services/release_pipeline.py`
- `tests/unit/test_build_contract.py`, `tests/unit/test_build_test_derivation.py`, `tests/integration/test_build.py`
- `docs/ROADMAP.md`, `docs/ReleaseNotes.md`

## Out of scope

- Request/response payload validation, authentication enforcement, or OpenAPI generation.
- Changing the Design doc schema or adding a new UI screen.