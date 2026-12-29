"""REQ.138: derived staleness of pipeline artefacts after idea content edits."""

from datetime import datetime, timedelta, timezone


def _make_idea(app, ref="IDEA-ST1"):
    from app.extensions import db
    from app.models import Idea, PromptConfig, User

    admin = User.query.filter_by(email="admin@test.com").first()
    prompt = PromptConfig.query.filter_by(created_by_id=admin.id).first()
    idea = Idea(
        reference_code=ref,
        prompt_title="Original title",
        raw_content="Original body",
        status="SHIP",
        prompt_config_id=prompt.id,
    )
    db.session.add(idea)
    db.session.commit()
    return idea.id


def _add_artefact(app, idea_id, action_type, executed_at, version=1, is_current=True):
    from app.extensions import db
    from app.models import SecondaryActionResult

    row = SecondaryActionResult(
        idea_id=idea_id,
        action_type=action_type,
        model_used="llama3:8b",
        result_data={"summary": "generated"},
        executed_at=executed_at,
        version=version,
        is_current=is_current,
    )
    db.session.add(row)
    db.session.commit()
    return str(row.id)


def _add_edit(app, idea_id, field, edited_at):
    from app.extensions import db
    from app.models import IdeaEdit, User

    editor = User.query.filter_by(email="admin@test.com").first()
    row = IdeaEdit(
        idea_id=idea_id,
        editor_id=editor.id,
        field=field,
        old_value="old",
        new_value="new",
        edited_at=edited_at,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _action(detail, action_type):
    matches = [
        a
        for a in detail["actions"]
        if a["action_type"] == action_type and a["is_current"]
    ]
    return matches[0]


def test_content_edit_marks_downstream_artefacts_stale(
    admin_client, app, admin_user, admin_prompt
):
    from app.models import ActionType

    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    with app.app_context():
        idea_id = _make_idea(app)
        _add_artefact(app, idea_id, ActionType.REFINE, t0)
        for action_type in (
            ActionType.PRD_DOC,
            ActionType.DESIGN_DOC,
            ActionType.BUILD_CODE,
        ):
            _add_artefact(app, idea_id, action_type, t0)

    detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
    assert detail["idea"]["content_edited_at"] is None
    for action_type in ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE"):
        assert _action(detail, action_type)["stale"] is False
        assert _action(detail, action_type)["stale_reason"] is None
    assert "stale" not in _action(detail, "REFINE")

    with app.app_context():
        _add_edit(app, idea_id, "raw_content", t0 + timedelta(minutes=5))

    detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
    assert detail["idea"]["content_edited_at"] is not None
    for action_type in ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE"):
        assert _action(detail, action_type)["stale"] is True
        assert "edited" in _action(detail, action_type)["stale_reason"]
    assert "stale" not in _action(detail, "REFINE")


def test_regeneration_clears_staleness_only_for_newer_artefacts(
    admin_client, app, admin_user, admin_prompt
):
    from app.extensions import db
    from app.models import ActionType, SecondaryActionResult

    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    with app.app_context():
        idea_id = _make_idea(app, "IDEA-ST2")
        for action_type in (
            ActionType.PRD_DOC,
            ActionType.DESIGN_DOC,
            ActionType.BUILD_CODE,
        ):
            _add_artefact(app, idea_id, action_type, t0)
        _add_edit(
            app, idea_id, "structured_content.elevator_pitch", t0 + timedelta(minutes=5)
        )
        old_prd = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type=ActionType.PRD_DOC
        ).first()
        old_prd.is_current = False
        db.session.commit()
        _add_artefact(
            app, idea_id, ActionType.PRD_DOC, t0 + timedelta(minutes=10), version=2
        )

    detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
    assert _action(detail, "PRD_DOC")["stale"] is False
    assert _action(detail, "DESIGN_DOC")["stale"] is True
    assert _action(detail, "BUILD_CODE")["stale"] is True

    with app.app_context():
        for action_type in (ActionType.DESIGN_DOC, ActionType.BUILD_CODE):
            old = SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type=action_type, is_current=True
            ).first()
            old.is_current = False
            db.session.commit()
            _add_artefact(
                app, idea_id, action_type, t0 + timedelta(minutes=12), version=2
            )

    detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
    for action_type in ("PRD_DOC", "DESIGN_DOC", "BUILD_CODE"):
        assert _action(detail, action_type)["stale"] is False


def test_non_content_edits_and_same_second_ties_do_not_mark_stale(
    admin_client, app, admin_user, admin_prompt
):
    from app.models import ActionType

    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    with app.app_context():
        idea_id = _make_idea(app, "IDEA-ST3")
        _add_artefact(app, idea_id, ActionType.PRD_DOC, t0)
        _add_edit(
            app,
            idea_id,
            "comment:00000000-0000-0000-0000-000000000001:is_ignored",
            t0 + timedelta(minutes=3),
        )

    detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
    assert detail["idea"]["content_edited_at"] is None
    assert _action(detail, "PRD_DOC")["stale"] is False

    with app.app_context():
        _add_edit(
            app, idea_id, "iterate.prompt_title", t0 + timedelta(milliseconds=200)
        )

    detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
    # A same-second tie with the artefact is within the tolerance.
    assert _action(detail, "PRD_DOC")["stale"] is False

    with app.app_context():
        _add_edit(
            app, idea_id, "rollback.structured_content", t0 + timedelta(minutes=4)
        )

    detail = admin_client.get(f"/api/v1/ideas/{idea_id}").get_json()["data"]
    assert _action(detail, "PRD_DOC")["stale"] is True
