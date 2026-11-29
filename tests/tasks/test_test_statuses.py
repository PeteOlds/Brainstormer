"""Generated checks that cannot be automated are marked skipped, not pending."""

from app.extensions import db
from app.models import Idea, IdeaStatus, IdeaTest, TestStatus
from app.tasks.test_tasks import _skip_unrun


def test_skip_unrun_only_touches_pending_build_checks(app):
    with app.app_context():
        idea = Idea(
            reference_code="IDEA-TESTSTATUS",
            prompt_title="Statuses",
            raw_content="content",
            status=IdeaStatus.SPARK,
        )
        db.session.add(idea)
        db.session.flush()
        pending = IdeaTest(
            idea_id=idea.id,
            name="Manual review",
            status=TestStatus.NOT_RUN,
            source="build",
        )
        passed = IdeaTest(
            idea_id=idea.id,
            name="Suite",
            status=TestStatus.PASSED,
            source="build",
        )
        manual = IdeaTest(
            idea_id=idea.id,
            name="Human note",
            status=TestStatus.NOT_RUN,
            source="manual",
        )
        db.session.add_all([pending, passed, manual])
        db.session.commit()
        ids = (pending.id, passed.id, manual.id)

        _skip_unrun(idea, "Verify manually.")

        assert db.session.get(IdeaTest, ids[0]).status == TestStatus.SKIPPED
        assert "Verify manually." in db.session.get(IdeaTest, ids[0]).last_run_output
        assert db.session.get(IdeaTest, ids[1]).status == TestStatus.PASSED
        assert db.session.get(IdeaTest, ids[2]).status == TestStatus.NOT_RUN
