"""One-action release run: PRD → Design → Build → Test.

The Scale tab can start a whole release instead of clicking each phase.
A short Celery tick advances a persisted state machine:

- children are moved up the lifecycle as each phase needs it
  (SPARK → SCOPE for a PRD, SCOPE → MAP for a design, → SHIP for a build),
  with normal ``IdeaStatusHistory`` entries;
- PRDs and designs are only generated when the child has no current one;
- builds run one preview each, then **one write at a time** into the
  release repo (two manifests writing the same file concurrently would
  interleave), and a child that already has a current written build is
  left alone;
- a write stays ``verifying`` until its boot verification is healthy and
  the post-write ``auto-verify`` TestRun completed with zero failed checks
  (REQ.152); a failed child rolls back to its last verified checkpoint and
  reports a plain reason without blocking the other children;
- at the end the release is marked done and its children stay at SHIP.

Failures never stop the release: the child is marked failed with the
worker's reason, later phases for it are skipped, and the rest carry on.
If anything failed the release stays ``in_progress`` with the reasons on
screen, which is safer than declaring a broken release shipped.
"""

from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone

import structlog

from app.extensions import db

logger = structlog.get_logger()

PHASES = ("prd", "design", "build", "test")
PHASE_ACTION = {"prd": "PRD_DOC", "design": "DESIGN_DOC", "build": "BUILD_CODE"}
PHASE_STAGE = {"prd": "SCOPE", "design": "MAP", "build": "SHIP"}
PHASE_LABEL = {
    "prd": "Brief",
    "design": "Design",
    "build": "Build",
    "test": "Test",
}
TERMINAL = frozenset({"done", "skipped", "failed"})
STAGE_RANK = {"SPARK": 0, "SCOPE": 1, "MAP": 2, "SHIP": 3, "SCALE": 4}
STAGE_BY_RANK = ("SPARK", "SCOPE", "MAP", "SHIP")
TICK_SECONDS = 20
MAX_REPORT = 60


def _now():
    return datetime.now(timezone.utc)


def _status_value(idea) -> str:
    status = idea.status
    return status.value if hasattr(status, "value") else str(status)


def _blank_child(idea) -> dict:
    return {
        "reference_code": idea.reference_code,
        "title": idea.prompt_title,
        "prd": "pending",
        "design": "pending",
        "build": "pending",
        "test": "pending",
        "run_ids": {},
        "reason": None,
    }


def _load_state(release, children) -> dict:
    state = copy.deepcopy(release.pipeline_state or {})
    entries = state.get("children") or {}
    for child in children:
        entries.setdefault(str(child.id), _blank_child(child))
    state["children"] = entries
    state.setdefault("report", [])
    return state


def _report(state, line: str) -> None:
    report = state.setdefault("report", [])
    report.append(line)
    if len(report) > MAX_REPORT:
        del report[: len(report) - MAX_REPORT]


def _save(release, state: dict) -> None:
    # JSON columns must be reassigned, never mutated in place.
    release.pipeline_state = state


def _existing_current(idea_id, action_type):
    from app.models import SecondaryActionResult

    return (
        SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type=action_type, is_current=True
        )
        .order_by(SecondaryActionResult.executed_at.desc())
        .first()
    )


def _advance_status(idea, target: str, actor_id):
    """Walk an idea up to ``target`` one legal step at a time.

    Returns ``(ok, reason)``. Archive/Drop children are left alone: a
    release cannot resurrect a rejected idea.
    """
    from app.models import IdeaStatus, IdeaStatusHistory

    current = _status_value(idea)
    if current in ("DROP", "ARCHIVE"):
        return False, f"{idea.reference_code} is {current} and was skipped."
    rank = STAGE_RANK.get(current)
    target_rank = STAGE_RANK.get(target)
    if rank is None or target_rank is None:
        return False, f"{idea.reference_code} cannot move from {current}."
    if rank >= target_rank:
        return True, None
    for next_rank in range(rank + 1, target_rank + 1):
        old = IdeaStatus[STAGE_BY_RANK[next_rank - 1]]
        new = IdeaStatus[STAGE_BY_RANK[next_rank]]
        idea.status = new
        # The column is NOT NULL; a release started by a user always has
        # one. Scripts without an actor still move the status, they just
        # cannot attribute it.
        if actor_id is not None:
            db.session.add(
                IdeaStatusHistory(
                    idea_id=idea.id,
                    old_status=old,
                    new_status=new,
                    changed_by_id=actor_id,
                )
            )
    db.session.flush()
    return True, None


def _actor_id(release, state):
    raw = (state or {}).get("actor_id") or release.created_by_id
    if not raw:
        return None
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError):
        return None


def _merged_config(child, status_value: str, action_type: str | None = None) -> dict:
    from app.services.model_routing import resolve_model

    route = resolve_model(idea=child, action_type=action_type or "BUILD_CODE")
    return route.config


def _prepare_launch(child, action_type: str, extra: dict | None = None) -> dict:
    """Create the run row; the caller enqueues it after committing.

    A worker can pick a task up within milliseconds. Enqueueing before the
    PromptRun row commits meant the worker loaded a row that did not exist
    yet, ran anyway, and never updated the run (seen live: the design step
    stayed PENDING while its document was already saved).
    """
    from app.models import PromptRun, PromptRunStatus
    from app.services.model_routing import resolve_model
    from app.tasks.ollama_tasks import run_secondary_action

    route = resolve_model(idea=child, action_type=action_type)
    provider = route.provider
    model = route.model
    run = PromptRun(
        instance_id=child.instance_id,
        action_type=action_type,
        triggered_by="manual",
        idea_id=child.id,
        status=PromptRunStatus.PENDING,
        job_type="ai",
        provider=provider,
        model=model,
        queue=route.queue,
    )
    db.session.add(run)
    db.session.flush()
    return {
        "run_id": str(run.id),
        "provider": provider,
        "queue": route.queue,
        "task": run_secondary_action,
        "args": [str(child.id), action_type],
        "kwargs": {
            "model_override": model,
            "extra_context": dict(extra or {}),
            "run_id": str(run.id),
            "provider_override": provider,
        },
    }


def _enqueue_launch(launch: dict) -> None:
    from app.tasks import enqueue_generation

    enqueue_generation(
        launch["task"],
        launch["args"],
        launch["kwargs"],
        launch["provider"],
        queue=launch.get("queue"),
    )


def _poll(run_id):
    from app.models import PromptRun

    if not run_id:
        return None
    try:
        return db.session.get(PromptRun, uuid.UUID(str(run_id)))
    except (ValueError, TypeError):
        return None


def _mark_failed(entry, run, phase: str) -> None:
    entry[phase] = "failed"
    error = getattr(run, "error", None) or "the run failed"
    entry["reason"] = str(error)[:500]
    entry["run_ids"].pop(phase, None)


def _skip_child(entry, reason: str) -> None:
    entry["reason"] = reason[:500]
    for phase in PHASES:
        if entry[phase] not in TERMINAL:
            entry[phase] = "skipped"


def _skip_later(entry, after_phase: str) -> None:
    start = PHASES.index(after_phase) + 1
    for phase in PHASES[start:]:
        if entry[phase] not in ("done", "failed"):
            entry[phase] = "skipped"


def _resolve_target(release, child):
    """The repo a release build writes into, plus a reason when there is none.

    The pipeline and the Build tab share one resolver so a child cannot
    build in one place from the tab and fail in another from a release.
    """
    from app.services.build_targets import resolve_build_target

    return resolve_build_target(child, release=release, allow_create=False)


def _missing_target_reason(child, reason: str | None) -> str:
    return (
        f"{getattr(child, 'reference_code', 'This idea')}: "
        f"{reason or 'no build repo could be resolved.'} "
        "Set one on the release card or in Admin → AI Settings."
    )


def _phase_settled(state, phase: str, child_ids) -> bool:
    for idea_id in child_ids:
        if state["children"][idea_id][phase] not in TERMINAL:
            return False
    return True


def _phase_failed(state, phase: str, child_ids) -> bool:
    return any(state["children"][idea_id][phase] == "failed" for idea_id in child_ids)


def _process_docs(release, children, phase: str, state, pending: list):
    """Advance PRD or Design: skip existing docs, queue missing ones."""
    action = PHASE_ACTION[phase]
    stage = PHASE_STAGE[phase]
    actor = _actor_id(release, state)
    launched = False
    for child in children:
        entry = state["children"][str(child.id)]
        if entry[phase] in TERMINAL:
            continue

        if entry[phase] == "running":
            run = _poll(entry["run_ids"].get(phase))
            if run is None:
                entry[phase] = "failed"
                entry["reason"] = "The run disappeared; start the release again."
                entry["run_ids"].pop(phase, None)
            elif run.status.value == "SUCCESS":
                entry[phase] = "done"
                entry["run_ids"].pop(phase, None)
            elif run.status.value == "FAILED":
                _mark_failed(entry, run, phase)
            continue

        # Existing current document: no need to spend a model call.
        if _existing_current(child.id, action) is not None:
            entry[phase] = "done"
            continue

        ok, reason = _advance_status(child, stage, actor)
        if not ok:
            _skip_child(entry, reason)
            continue

        launch = _prepare_launch(child, action)
        entry[phase] = "running"
        entry["run_ids"][phase] = launch["run_id"]
        pending.append(launch)
        launched = True
        _report(
            state,
            f"{child.reference_code}: started {PHASE_LABEL[phase]}",
        )

    # Nothing running and still pending means the launch did not take:
    # fail those children with a plain reason instead of ticking forever.
    if not launched:
        for child in children:
            entry = state["children"][str(child.id)]
            if entry[phase] == "pending":
                entry[phase] = "failed"
                entry["reason"] = "Could not start this step."


def _process_build(release, children, state, pending: list):
    """Preview and write one child at a time, in creation order.

    Sequential on purpose: each preview reads the repo, and the next
    preview must see the previous child's written files. Two previews in
    flight would both describe the original app, and the second write
    would drop the first fix. One operation per tick keeps that honest.
    """
    actor = _actor_id(release, state)

    # 1. Poll whatever is in flight (preview, diff audit, or write).
    for child in children:
        entry = state["children"][str(child.id)]
        build_state = entry["build"]
        if build_state not in ("running", "auditing", "writing"):
            continue
        key = {
            "running": "build",
            "auditing": "audit",
            "writing": "build_confirm",
        }[build_state]
        run = _poll(entry["run_ids"].get(key))
        if run is None:
            entry["build"] = "failed"
            entry["reason"] = "The build run disappeared."
            entry["run_ids"].pop(key, None)
        elif run.status.value == "SUCCESS":
            if build_state == "auditing":
                from app.services.build_audit import (
                    audit_block_reasons,
                    findings_for_preview,
                )

                preview = _existing_current(child.id, "BUILD_CODE")
                findings = findings_for_preview(preview)
                reasons = (
                    audit_block_reasons(findings)
                    if findings and findings.get("verdict") == "block"
                    else []
                )
                if reasons or (preview and preview.result_data.get("audit_blocked")):
                    reasons = reasons or ["audit blocked this preview"]
                    if int(entry.get("audit_retries") or 0) < 1:
                        entry["audit_retries"] = 1
                        entry["audit_feedback"] = "\n".join(reasons[:8])
                        entry["build"] = "pending"
                        entry["run_ids"].pop(key, None)
                        _report(
                            state,
                            f"{child.reference_code}: audit blocked; regenerating once",
                        )
                    else:
                        entry["build"] = "failed"
                        entry["test"] = "skipped"
                        entry["reason"] = "<BUILD_AUDIT>: " + "; ".join(reasons[:4])
                        entry["run_ids"].pop(key, None)
                else:
                    entry["build"] = "audit_ready"
                    entry["test"] = "testing"
                    entry["run_ids"].pop(key, None)
                continue
            # REQ.152: a write is only "done" once its verification and
            # automatic test run pass the proof gate.
            entry["build"] = (
                "preview_ready" if build_state == "running" else "verifying"
            )
            entry["test"] = "testing"
            entry["run_ids"].pop(key, None)
            if build_state == "writing":
                _report(state, f"{child.reference_code}: build written, verifying")
        elif run.status.value == "FAILED":
            _mark_failed(entry, run, "build")
            entry["run_ids"].pop(key, None)

    in_flight = any(
        state["children"][str(c.id)]["build"] in ("running", "auditing", "writing")
        for c in children
    )
    if in_flight:
        return

    # 2a. REQ.151: run the fresh-context adversarial diff audit before write.
    for child in children:
        entry = state["children"][str(child.id)]
        if entry["build"] != "preview_ready":
            continue
        target, target_error = _resolve_target(release, child)
        if target is None:
            entry["build"] = "failed"
            entry["reason"] = _missing_target_reason(child, target_error)
            continue
        from app.services.build_audit import audit_context_for_preview
        from app.services.build_service import resolve_target

        preview = _existing_current(child.id, "BUILD_CODE")
        context = audit_context_for_preview(
            child,
            preview.result_data if preview is not None else {},
            resolve_target(target),
        )
        launch = _prepare_launch(
            child,
            "BUILD_AUDIT",
            {
                "audit_context": context,
                "preview_id": str(preview.id) if preview is not None else None,
                "target_id": str(target.id),
            },
        )
        entry["run_ids"]["audit"] = launch["run_id"]
        entry["build"] = "auditing"
        pending.append(launch)
        _report(state, f"{child.reference_code}: auditing diff")
        return

    # 2b. An audited preview must be written before any new preview starts.
    for child in children:
        entry = state["children"][str(child.id)]
        if entry["build"] != "audit_ready":
            continue
        target, target_error = _resolve_target(release, child)
        if target is None:
            entry["build"] = "failed"
            entry["reason"] = _missing_target_reason(child, target_error)
            continue
        ok, reason = _advance_status(child, "SHIP", actor)
        if not ok:
            _skip_child(entry, reason)
            continue
        launch = _prepare_launch(
            child,
            "BUILD_CODE",
            {"confirm_build": True, "target_id": str(target.id)},
        )
        entry["run_ids"]["build_confirm"] = launch["run_id"]
        entry["build"] = "writing"
        pending.append(launch)
        return

    # 3. No write waiting: start the next preview, one per tick.
    for child in children:
        entry = state["children"][str(child.id)]
        if entry["build"] != "pending":
            continue
        target, target_error = _resolve_target(release, child)
        if target is None:
            entry["build"] = "failed"
            entry["reason"] = _missing_target_reason(child, target_error)
            continue
        current = _existing_current(child.id, "BUILD_CODE")
        current_written = bool(
            current
            and current.result_data.get("written")
            and str(current.target_id) == str(target.id)
        )
        if current_written:
            # A child that already has a current build is not rebuilt by a
            # release run; use Recreate on the idea when that is intended.
            entry["build"] = "done"
            entry["reason"] = "Already built in this repo — left unchanged."
            _report(state, f"{child.reference_code}: already built, left alone")
            continue

        ok, reason = _advance_status(child, "SHIP", actor)
        if not ok:
            _skip_child(entry, reason)
            continue
        if (
            current is not None
            and not current.result_data.get("written")
            and str(current.target_id) == str(target.id)
        ):
            # A preview already exists for this repo: confirm it directly.
            entry["build"] = "preview_ready"
            return
        extra = {"confirm_build": False, "target_id": str(target.id)}
        if entry.get("audit_feedback"):
            extra["audit_feedback"] = entry["audit_feedback"]
            extra["audit_retry"] = True
            entry.pop("audit_feedback", None)
        launch = _prepare_launch(child, "BUILD_CODE", extra)
        entry["build"] = "running"
        entry["run_ids"]["build"] = launch["run_id"]
        pending.append(launch)
        _report(state, f"{child.reference_code}: build preview started")
        return

    # Nothing left to act on; the phase is settled for the build step.
    for child in children:
        entry = state["children"][str(child.id)]
        if entry["build"] in ("pending", "preview_ready", "audit_ready", "auditing"):
            entry["build"] = "failed"
            entry["reason"] = entry.get("reason") or "Could not start the build."


def _seed_build_tests(child) -> int:
    """Safety net: the write seeds checks, but older builds may not have."""
    from app.services.build_contract import current_contract
    from app.services.build_tests import derive_build_tests, seed_idea_tests

    row = _existing_current(child.id, "BUILD_CODE")
    if row is None or not row.result_data.get("written"):
        return 0
    data = row.result_data
    tests = derive_build_tests(
        data.get("files") or [],
        data,
        data.get("tests"),
        data.get("runbook"),
        contract=current_contract(child),
    )
    stats = seed_idea_tests(child, tests)
    return stats["created"] + stats["updated"] + stats["removed"] + (0 if tests else 1)


def _proof_wait_or_timeout(written_at, evidence):
    """Bound the proof wait so a release never ticks forever (BUG.194)."""
    from datetime import datetime, timezone

    from flask import current_app

    wait_seconds = int(current_app.config.get("RELEASE_PROOF_WAIT_SECONDS", 3600))
    elapsed = (datetime.now(timezone.utc) - written_at).total_seconds()
    if elapsed > wait_seconds:
        return (
            "failed",
            "Proof timed out waiting for verification and automatic tests. "
            "Run tests or Re-verify on the Build tab, then resume the release.",
            evidence,
        )
    return "waiting", None, evidence


def _proof_state(child, build_row):
    """Observable proof for a written build: verification + auto test run.

    Returns ``(status, reason, evidence)`` where status is ``waiting``,
    ``passed`` or ``failed``. ``passed`` requires a healthy verification
    and a completed post-write ``auto-verify`` TestRun with zero failed
    checks (contract-derived checks are included).
    """
    from app.models.idea_test import IdeaTest, TestRun, TestRunStatus, TestStatus
    from app.models.types import ensure_aware

    data = build_row.result_data if isinstance(build_row.result_data, dict) else {}
    verification = data.get("verification") or {}
    vstate = str(verification.get("state") or "pending")
    written_at = ensure_aware(build_row.executed_at)
    evidence: dict = {
        "verification": vstate,
        "verification_message": str(verification.get("message") or "")[:300],
        "test_run": None,
        "counts": {},
    }
    if vstate == "failed":
        return (
            "failed",
            f"Verification failed: {evidence['verification_message'] or 'the app did not boot'}.",
            evidence,
        )
    if vstate != "healthy":
        return _proof_wait_or_timeout(written_at, evidence)

    # BUG.194: prefer runs linked to this exact written version; fall back to
    # legacy timestamp matching only when no version-scoped run exists.
    runs = (
        TestRun.query.filter_by(
            idea_id=child.id,
            triggered_by="auto-verify",
            build_version_id=build_row.id,
        )
        .order_by(TestRun.started_at.desc())
        .all()
    )
    if not runs:
        runs = [
            r
            for r in TestRun.query.filter_by(
                idea_id=child.id, triggered_by="auto-verify"
            )
            .order_by(TestRun.started_at.desc())
            .all()
            if r.build_version_id is None
            and (r.started_at is None or ensure_aware(r.started_at) >= written_at)
        ]
    run = runs[0] if runs else None
    if run is None:
        return _proof_wait_or_timeout(written_at, evidence)
    run_status = run.status.value if hasattr(run.status, "value") else str(run.status)
    evidence["test_run"] = run_status
    evidence["test_message"] = str(run.message or "")[:300]
    if run_status == TestRunStatus.FAILED.value:
        return (
            "failed",
            f"Automatic tests did not complete: {evidence['test_message'] or 'test run failed'}.",
            evidence,
        )
    if run_status != TestRunStatus.COMPLETED.value:
        return _proof_wait_or_timeout(written_at, evidence)

    # Ignore failed checks left over from an earlier written version.
    rows = [
        r
        for r in IdeaTest.query.filter_by(idea_id=child.id).all()
        if r.last_run_at is None or ensure_aware(r.last_run_at) >= written_at
    ]
    counts = {
        state.value: sum(1 for r in rows if r.status == state)
        for state in (
            TestStatus.PASSED,
            TestStatus.FAILED,
            TestStatus.SKIPPED,
            TestStatus.NOT_RUN,
        )
    }
    evidence["counts"] = counts
    failed_names = [r.name for r in rows if r.status == TestStatus.FAILED][:4]
    if counts[TestStatus.FAILED.value]:
        detail = ", ".join(failed_names) or "see the Tests tab"
        return (
            "failed",
            f"{counts[TestStatus.FAILED.value]} check(s) failed ({detail}).",
            evidence,
        )
    return "passed", None, evidence


def _rollback_failed_child(release, child, state):
    """Restore the last verified tree for a child that failed its proof gate."""
    from app.services.build_git import rollback_to_verified
    from app.services.build_service import resolve_target

    target, _reason = _resolve_target(release, child)
    if target is None:
        return False
    try:
        restored = rollback_to_verified(resolve_target(target))
    except Exception as exc:
        logger.warning(
            "release_rollback_error", idea_id=str(child.id), error=str(exc)[:200]
        )
        return False
    if restored:
        state["children"][str(child.id)]["rolled_back"] = True
        _report(
            state, f"{child.reference_code}: rolled back to last verified checkpoint"
        )
    return restored


def _process_test(release, children, state):
    for child in children:
        entry = state["children"][str(child.id)]
        if entry["test"] in TERMINAL and entry["build"] in TERMINAL:
            continue
        if entry["build"] in ("pending", "preview_ready", "running", "writing"):
            continue
        if entry["build"] == "failed" or entry["build"] == "skipped":
            entry["test"] = "skipped"
            entry["reason"] = entry.get("reason") or "No build to test."
            continue
        if entry["build"] not in ("done", "verifying"):
            continue
        build_row = _existing_current(child.id, "BUILD_CODE")
        if build_row is None or not build_row.result_data.get("written"):
            entry["build"] = "failed"
            entry["test"] = "failed"
            entry["reason"] = "The written build is no longer available."
            continue
        try:
            proof, reason, evidence = _proof_state(child, build_row)
            entry["proof"] = evidence
        except Exception as exc:
            logger.exception(
                "release_proof_error", idea_id=str(child.id), error=str(exc)
            )
            proof, reason, evidence = "waiting", None, {}
        if proof == "waiting":
            if entry["build"] == "verifying":
                entry["test"] = "testing"
            elif entry["test"] == "pending":
                entry["test"] = "testing"
            continue
        if proof == "failed":
            entry["build"] = "failed"
            entry["test"] = "failed"
            entry["reason"] = reason
            # BUG.194: a proof timeout is not a known-bad tree; do not
            # roll back across sibling children on an inconclusive wait.
            if not str(reason or "").startswith("Proof timed out"):
                _rollback_failed_child(release, child, state)
            continue
        # Proof passed: seed checks (idempotent) and mark both phases done.
        if entry["build"] == "verifying":
            try:
                _seed_build_tests(child)
            except Exception as exc:
                logger.exception(
                    "release_test_seed_failed", idea_id=str(child.id), error=str(exc)
                )
                entry["build"] = "failed"
                entry["test"] = "failed"
                entry["reason"] = (
                    "Build written but its test checklist could not be saved."
                )
                _rollback_failed_child(release, child, state)
                continue
            entry["build"] = "done"
        entry["test"] = "done"
        entry["reason"] = None
    db.session.flush()


def _finish(release, state, children):
    from app.models import Idea

    failed = [
        c for c in state["children"].values() if "failed" in {c[p] for p in PHASES}
    ]
    release.pipeline_phase = "done"
    release.pipeline_finished_at = _now()
    if failed:
        codes = ", ".join(str(c.get("reference_code") or "?") for c in failed)
        first_reason = next((c.get("reason") for c in failed if c.get("reason")), None)
        release.pipeline_status = "failed"
        release.status = "in_progress"
        release.pipeline_error = (
            f"{len(failed)} of {len(children)} idea(s) did not finish"
            f"{f' ({codes})' if codes else ''}."
            f"{f' {first_reason}' if first_reason else ''} "
            "See Per-idea progress for every reason, then run again."
        )
        _report(state, "Release stopped with failures — review and re-run.")
    else:
        release.pipeline_status = "done"
        release.status = "done"
        release.completed_at = _now()
        release.pipeline_error = None
        shipped = [c for c in children if _status_value(c) not in ("DROP", "ARCHIVE")]
        from app.services.release_notes import build_release_notes

        release.notes = build_release_notes(
            release, children, len(shipped), len(children) - len(shipped)
        )
        _report(state, "Release finished.")
    _save(release, state)
    db.session.commit()
    if not failed:
        try:
            from app.services.release_notes import write_release_notes_file

            parent = db.session.get(Idea, release.parent_idea_id)
            write_release_notes_file(release, parent)
        except Exception:
            logger.exception("release_notes_write_failed", release_id=str(release.id))
    logger.info(
        "release_pipeline_finished",
        release_id=str(release.id),
        status=release.pipeline_status,
        failed=len(failed),
    )


def _schedule(release_id: str, countdown: int = TICK_SECONDS) -> None:
    from flask import current_app

    # Eager tests drive advance_release() directly; scheduling inside an
    # eager task would recurse.
    try:
        if current_app.config.get("CELERY_TASK_ALWAYS_EAGER"):
            return
    except RuntimeError:
        return
    from app.tasks.release_tasks import release_pipeline_tick

    release_pipeline_tick.apply_async(
        args=[str(release_id)], countdown=countdown, queue="default"
    )


def start_release_pipeline(release, user=None, force=False, target_phase=None):
    """Start (or resume) the one-action run. Returns (ok, message)."""
    from app.models import Idea

    if release.pipeline_status in ("running", "stopping"):
        return False, "This release is already running."
    children = (
        Idea.query.filter_by(release_id=release.id)
        .order_by(Idea.created_at.asc())
        .all()
    )
    if not children:
        return False, "Nothing in this release yet — add ideas to it first."

    # Fail fast. The build phase used to discover a missing repo only after
    # PRD and Design had already spent model calls, leaving a broken release
    # that had done half the work. Resolve (and, when allowed, lazily create)
    # every child's repo before anything moves.
    from app.services.build_service import BuildError, resolve_target_path
    from app.services.build_targets import resolve_build_target

    creator_id = user.id if user is not None else release.created_by_id
    for child in children:
        if _status_value(child) in ("DROP", "ARCHIVE"):
            continue
        target, reason = resolve_build_target(
            child,
            release=release,
            allow_create=True,
            created_by_id=creator_id,
        )
        if target is None:
            return False, (
                f"Cannot start: {child.reference_code} has no build repo. " f"{reason}"
            )
        try:
            resolve_target_path(target.path)
        except BuildError as exc:
            return False, (
                f"Cannot start: the repo for {child.reference_code} "
                f"({target.name}) is unusable. {exc}"
            )

    state = _load_state(release, children)
    if target_phase:
        state["target_phase"] = target_phase
    # Re-runs keep finished work and retry the rest. Skipped steps are
    # retried too (they were skipped because an earlier step failed), but
    # rejected ideas stay untouched.
    for child in children:
        entry = state["children"][str(child.id)]
        if _status_value(child) in ("DROP", "ARCHIVE"):
            continue
        for phase in PHASES:
            if force or entry[phase] in ("failed", "skipped"):
                entry[phase] = "pending"
                entry["reason"] = None
                entry.pop("proof", None)
                entry.pop("rolled_back", None)
                entry.pop("audit_retries", None)
                entry.pop("audit_feedback", None)
                entry["run_ids"].pop(phase, None)
                entry["run_ids"].pop("build_confirm", None)
    state["report"] = []
    state["actor_id"] = (
        str(user.id)
        if user is not None
        else (str(release.created_by_id) if release.created_by_id else None)
    )
    _report(state, f"Release run started by {getattr(user, 'email', 'system')}")

    phase = "prd"
    for candidate in PHASES:
        if not _phase_settled(state, candidate, [str(c.id) for c in children]):
            phase = candidate
            break
    else:
        # Everything already done — a re-run just refreshes the end state.
        release.pipeline_status = "running"
        release.pipeline_phase = "done"
        release.pipeline_state = state
        release.pipeline_started_at = _now()
        release.pipeline_finished_at = None
        release.pipeline_error = None
        _save(release, state)
        db.session.commit()
        _finish(release, state, children)
        return True, "Release was already complete."

    release.pipeline_status = "running"
    release.pipeline_phase = phase
    release.pipeline_started_at = _now()
    release.pipeline_finished_at = None
    release.pipeline_error = None
    release.status = "in_progress"
    _save(release, state)
    db.session.commit()
    _schedule(release.id, countdown=0)
    logger.info("release_pipeline_started", release_id=str(release.id), phase=phase)
    return True, "Release run started."


def stop_release_pipeline(release):
    if release.pipeline_status not in ("running", "stopping"):
        return False, "This release is not running."
    release.pipeline_status = "stopping"
    db.session.commit()
    return True, "Stopping after the current step."


def advance_release(release_id) -> bool:
    """Advance one tick. Returns True when another tick is needed."""
    from app.models import Idea, Release

    try:
        key = uuid.UUID(str(release_id))
    except (ValueError, TypeError):
        return False
    release = db.session.query(Release).filter_by(id=key).with_for_update().first()
    if release is None:
        return False

    if release.pipeline_status == "stopping":
        state = _load_state(
            release,
            Idea.query.filter_by(release_id=release.id).all(),
        )
        release.pipeline_status = "idle"
        release.pipeline_phase = "done"
        release.pipeline_finished_at = _now()
        _report(state, "Stopped by request.")
        _save(release, state)
        db.session.commit()
        return False
    if release.pipeline_status != "running":
        return False

    children = (
        Idea.query.filter_by(release_id=release.id)
        .order_by(Idea.created_at.asc())
        .all()
    )
    if not children:
        release.pipeline_status = "failed"
        release.pipeline_error = "Nothing in this release yet."
        release.pipeline_finished_at = _now()
        db.session.commit()
        return False

    state = _load_state(release, children)
    child_ids = [str(c.id) for c in children]

    # One phase at a time; a settled phase falls through to the next.
    start = PHASES.index(release.pipeline_phase or "prd")
    for phase in PHASES[start:]:
        release.pipeline_phase = phase
        pending = []
        if phase in ("prd", "design"):
            _process_docs(release, children, phase, state, pending)
        elif phase == "build":
            _process_build(release, children, state, pending)
            _process_test(release, children, state)
        else:
            _process_test(release, children, state)

        _save(release, state)
        db.session.commit()

        # Only now can a worker see the PromptRun row. Enqueueing before
        # this commit let a fast worker run without a run row to update.
        for launch in pending:
            try:
                _enqueue_launch(launch)
            except Exception:
                logger.exception("release_launch_failed", run_id=launch["run_id"])
                from app.models import PromptRun

                run = _poll(launch["run_id"])
                if run is not None:
                    run.mark_failed("Could not queue this step.")
                    db.session.commit()

        if not _phase_settled(state, phase, child_ids):
            _schedule(release.id)
            return True

        if phase != "test":
            for child in children:
                entry = state["children"][str(child.id)]
                if entry[phase] == "failed":
                    _skip_later(entry, phase)

        target_phase = state.get("target_phase")
        if target_phase and phase == target_phase:
            _finish(release, state, children)
            return False

    _finish(release, state, children)
    return False
