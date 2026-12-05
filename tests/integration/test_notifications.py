"""Notification fan-out and inbox APIs."""

from unittest.mock import patch

from app.extensions import db
from app.models import EVENT_TYPES, Notification, NotificationSubscription
from app.services.notifications import emit
from tests.integration.test_build import grant, login, make_instance, make_user


def _instance(app):
    with app.app_context():
        inst = make_instance(241, "Notify")
        owner = make_user("notify-owner@t.test")
        other = make_user("notify-other@t.test")
        grant(owner, inst, "INSTANCE_ADMIN")
        grant(other, inst, "USER")
        db.session.commit()
        return str(inst.id), owner.id, other.id


def test_emit_skips_actor_and_respects_subscriptions(app):
    inst_id, actor_id, other_id = _instance(app)
    with app.app_context():
        assert (
            emit(
                inst_id,
                "new_comment",
                "idea",
                "IDEA-1",
                {"body": "hello"},
                actor_id=actor_id,
            )
            == 1
        )
        row = Notification.query.one()
        assert row.recipient_id == other_id
        db.session.add(
            NotificationSubscription(
                user_id=other_id,
                instance_id=inst_id,
                event_type="new_comment",
                enabled=False,
            )
        )
        db.session.commit()
        assert (
            emit(inst_id, "new_comment", "idea", "IDEA-2", {}, actor_id=actor_id) == 0
        )


def test_status_change_and_release_emit_events(app, client):
    from app.models import Idea, IdeaStatus

    inst_id, owner_id, other_id = _instance(app)
    with app.app_context():
        idea = Idea(
            reference_code="IDEA-N9",
            prompt_title="Notify me",
            raw_content="content",
            status=IdeaStatus.SPARK,
            instance_id=inst_id,
        )
        db.session.add(idea)
        db.session.commit()
        idea_id, headers = str(idea.id), login(client, "notify-owner@t.test", inst_id)

    res = client.patch(
        f"/api/v1/ideas/{idea_id}/status",
        json={"status": "SCOPE"},
        headers=headers,
    )
    assert res.status_code == 200, res.get_json()
    with app.app_context():
        assert Notification.query.filter_by(event_type="idea_update").count() == 1

    res = client.post(
        f"/api/v1/ideas/{idea_id}/releases",
        json={"name": "v1"},
        headers=headers,
    )
    assert res.status_code == 201, res.get_json()
    with app.app_context():
        release_note = Notification.query.filter_by(event_type="new_release").one()
        assert release_note.payload["parent_idea_id"] == idea_id
        assert release_note.recipient_id == other_id


def test_inbox_and_subscription_endpoints(app, client):
    inst_id, _actor_id, other_id = _instance(app)
    with app.app_context():
        emit(inst_id, "new_idea", "idea", "IDEA-9", {"reference_code": "IDEA-9"})
        headers = login(client, "notify-other@t.test", inst_id)

    res = client.get("/api/v1/notifications", headers=headers)
    assert res.status_code == 200
    assert res.get_json()["data"]["unread_count"] == 1
    note_id = res.get_json()["data"]["notifications"][0]["id"]

    res = client.post(f"/api/v1/notifications/{note_id}/read", headers=headers)
    assert res.status_code == 200
    assert res.get_json()["data"]["notification"]["read_at"]

    subs = client.get("/api/v1/notifications/subscriptions", headers=headers)
    assert [s["event_type"] for s in subs.get_json()["data"]["subscriptions"]] == list(
        EVENT_TYPES
    )
    res = client.put(
        "/api/v1/notifications/subscriptions/new_comment",
        json={"enabled": False},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.get_json()["data"]["enabled"] is False


def test_emit_delivery_failure_does_not_fail_in_app_write(app):
    """REQ.070: email delivery failures are logged, never fatal."""
    inst_id, actor_id, other_id = _instance(app)
    with app.app_context():
        with patch(
            "app.services.email.send_email",
            side_effect=RuntimeError("smtp down"),
        ):
            created = emit(
                inst_id,
                "new_comment",
                "idea",
                "IDEA-3",
                {"body": "hello"},
                actor_id=actor_id,
            )
        assert created == 1
        assert Notification.query.one().recipient_id == other_id


def test_emit_fans_out_email_delivery(app):
    """REQ.070: an emitted event fans out to the email channel."""
    inst_id, actor_id, other_id = _instance(app)
    with app.app_context():
        with patch("app.services.email.send_email") as mock_send:
            created = emit(
                inst_id,
                "new_idea",
                "idea",
                "IDEA-9",
                {"reference_code": "IDEA-9"},
                actor_id=actor_id,
            )
        assert created == 1
        assert mock_send.call_count == 1
        kwargs = mock_send.call_args.kwargs
        assert kwargs["to"] == "notify-other@t.test"
        assert "New idea" in kwargs["subject"]
        assert "new idea" in kwargs["text_body"]
        row = Notification.query.one()
        assert row.recipient_id == other_id
