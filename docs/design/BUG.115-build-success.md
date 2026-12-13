# BUG.115 — Poor success generating working apps (follow-up plan)

Status: in-progress · Roadmap: R2 · Design: 2026-12-13

## Context / problem

Baseline measured 2026-12-13 (`scripts/build_funnel_report.py`):
122 BUILD_CODE runs → 77 previews stored (63%) → 34 written →
3/34 written with a recorded verification outcome, 0/7 managed apps
running. Top failure buckets: provider/OpenCode environment (17),
timeouts (6), confirm-without-preview (4), no runnable entrypoint
(4), worker-restart orphans (4). Last-30d Ollama runs are 5/8 with
the remaining failures in the lint class BUG.110 now retries. The
catastrophic leak is written-but-won't-boot: missing dependencies
(IDEA-4794 imports `flask_cors`, no `requirements.txt` generated),
stale native pins (BUG.116), and verification outcomes that usually
were never recorded.

## Slice 1 (this slice, with BUG.116): deps correctness

1. **Import check at preview:** AST-scan Python imports; stdlib and
   local modules exempt; known module→package mapping auto-added to
   requirements with a recorded warning; unmapped imports are lint
   problems fed into the BUG.110 regeneration loop.
2. **Native pin repair:** `psycopg2` source → `psycopg2-binary>=2.9.9`;
   stale binary pins bumped the same way.
3. **SQLite-by-default stack policy** (BUG.116): prompt requires a
   SQLite `DATABASE_URL` default; supervision env injects one when
   the spec provides none (spec env wins).
4. **Deterministic native-build classification** in
   `verification_guide` so pg_config failures get the pin fix, not
   "install PostgreSQL" prose.

Acceptance: a manifest importing `flask_cors` without requirements
either gains `Flask-Cors` (warning recorded) or regenerates clean —
never reaches write in that state; IDEA-5864-shaped pins repair to
`psycopg2-binary>=2.9.9`; supervised apps get a SQLite DATABASE_URL
unless their spec says otherwise.

## Slice 2: verification reliability

Audit why 31/34 written builds have no verification record
(enqueue failures are swallowed); make `verify_build` always record
an outcome on its exact version row, including its own failure
paths. Acceptance: every new written build ends with
`verification.state` set; funnel `written_with_verification` tracks
the written total.

## Slice 3: boot-repair loop

On verification failure whose kind is deps/import/boot, one bounded
auto-repair generation fed the boot log (BUG.110 pattern), stored
as a new superseding version for the user to confirm-write.

## Slice 4: provider preflight

OpenCode binary + model availability checked at enqueue (mirror of
Ollama's `is_model_available`), failing fast in plain language.
Acceptance: missing binary/model fails in seconds with the cause,
not minutes into a run.

## Measurement

Re-run `scripts/build_funnel_report.py` after each slice; BUG.115
closes when written→verified-booting is measurable and trending
(earmarked target: >80% of written builds booting on first verify
over a rolling 10-build window). BUG.116 is closed by slice 1.
