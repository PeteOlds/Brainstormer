# BUG.108 — Brief format matches User Stories

Status: planned · Roadmap: R2 · Design: 2026-12-12

## Context / problem

The Brief (PRD_DOC) is seven prose paragraphs (`PrdOutput` string
fields, `app/schemas/ollama_schemas.py`) rendered through the generic
field renderer — walls of text, unlike the readable US-XX/AC-XX format
User Stories got in BUG.105.

## Proposed design

Restructure `PrdOutput` to the User Stories shape:

- `executive_summary`: prose string, unchanged.
- `user_personas`, `non_functional_requirements`, `ux_guidelines`,
  `assumptions_risks`: `List[str]` bullets.
- `product_scope`: `{must_have: List[str], nice_to_have: List[str]}`.
- `functional_requirements`: `List[{id, title, description,
  acceptance_criteria}]` — renders as `FR-01: Title` + description +
  `AC-01` Given/When/Then lines.
- `open_questions`: unchanged.

Pydantic `mode="before"` validators coerce legacy string shapes
(split into clean bullet lines; scope string → `must_have`), so model
replies in the old format still validate. Renderer
(`result_markdown.dart`) special-cases `functional_requirements`
through the shared stories writer; other sections render as bullets
via the generic path. Historical stored briefs keep rendering.
Embedding extraction joins structured items' text fields.

## Acceptance criteria

- [ ] New-shape PRD JSON validates; legacy string shape coerces.
- [ ] Brief dialog/Copy MD shows FR-XX/AC-XX functional requirements
      and bulleted sections, blank line between items.
- [ ] DESIGN_DOC generation still consumes a restructured Brief.
- [ ] Live rerun on a test idea produces the new format.

## Alternatives & risks

- Renderer-only fix (rejected by requester): old prose would remain
  unstructured content-wise.
- Risk: model output in the new shape fails validation more often —
  mitigated by coercion validators and capped lists.

## Files expected to change

- `app/schemas/ollama_schemas.py` — PrdOutput restructure + coercion.
- `app/prompt_templates/prd_doc.txt` — new schema example/instructions.
- `app/services/embedding_service.py` — structured item text.
- `flutter/lib/core/utils/result_markdown.dart` — FR rendering.
- Tests: schema coercion, renderer FR format, embedding text.

## Out of scope

- Showing Brief sections inline on the Brief tab (still card + dialog).
- Backfilling/reformatting historical stored briefs.
