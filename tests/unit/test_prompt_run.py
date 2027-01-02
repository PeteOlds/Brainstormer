"""REQ.144: PromptRun timing semantics for re-entered pipeline parents."""

from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models import PromptRun, PromptRunStatus
from app.models.types import ensure_aware


def test_mark_running_preserves_original_start_time(app):
    with app.app_context():
        original = datetime.now(timezone.utc) - timedelta(minutes=5)
        run = PromptRun(started_at=original)
        db.session.add(run)
        db.session.commit()
        run.mark_running()
        db.session.commit()
        assert run.status == PromptRunStatus.RUNNING
        assert ensure_aware(run.started_at) == original


def test_mark_running_sets_start_time_when_unset(app):
    with app.app_context():
        run = PromptRun()
        db.session.add(run)
        db.session.commit()
        assert run.started_at is None
        run.mark_running()
        db.session.commit()
        assert run.started_at is not None


def test_mark_success_clears_stale_orphan_error(app):
    """BUG.200: redelivered task succeeding after orphan mark has no stale error."""
    with app.app_context():
        run = PromptRun(status=PromptRunStatus.RUNNING)
        db.session.add(run)
        db.session.commit()
        run.mark_failed("Orphaned: no live job (worker restarted or queue purged)")
        db.session.commit()
        assert run.error and run.error_category

        run.mark_success()
        db.session.commit()
        assert run.status == PromptRunStatus.SUCCESS
        assert run.error is None
        assert run.error_category is None

        # Pipeline no-op SUCCESS uses error/error_category for "skipped":
        # that intentional note must survive mark_success().
        run.error = "skipped: PRD_DOC already generated"
        run.error_category = "skipped"
        run.mark_success()
        db.session.commit()
        assert run.error == "skipped: PRD_DOC already generated"
        assert run.error_category == "skipped"


def test_duration_is_wall_clock_across_reentry(app):
    with app.app_context():
        original = datetime.now(timezone.utc) - timedelta(minutes=10)
        run = PromptRun(started_at=original)
        db.session.add(run)
        db.session.commit()
        run.mark_running()  # re-entry keeps the original start
        run.mark_success()
        db.session.commit()
        assert run.duration_seconds >= 600
