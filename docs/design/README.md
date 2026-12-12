# Requirement designs

One short design file per **significant** requirement, named
`REQ.xxx-<slug>.md` and linked from its row in `docs/ROADMAP.md`.
Write it *before* implementation; it is the design record for that
requirement. Keep it under ~100 lines — if it grows beyond that, it
probably belongs in `docs/Design.md` instead.

**Threshold** — a design file is required when the requirement touches
any of: schema or migrations, a new screen, a cross-cutting flow
(auth, tenancy, billing, notifications), or a decision likely to be
revisited. Bug fixes and minor UI/copy changes do **not** need one;
their roadmap row's acceptance notes are the spec.

`docs/Design.md` stays the system-level design. Add a short pointer
there only when system shape changes (new table, screen, contract) —
never copy the design file into it.

On shipping: the roadmap row is removed and its ID-index entry points
at this file plus the `docs/ReleaseNotes.md` entry. Do not delete
design files.

## Template

Copy the block below into `REQ.xxx-<slug>.md`:

```markdown
# REQ.xxx — <Title>

Status: planned · Roadmap: R<phase> · Design: <date>

## Context / problem

<What exists today, what hurts, evidence (screens, examples, errors).>

## Proposed design

<The behaviour/screen/data changes, concretely. Name real files,
routes, models and fields — no hand-waving.>

## Acceptance criteria

- [ ] <Observable outcome a user/reviewer can check.>

## Alternatives & risks

<What else was considered and why not; migration/compat risks,
what could break, rollback if any.>

## Files expected to change

- `path/to/file.py` — <what>

## Out of scope

- <Explicit non-goals.>
```
