"""Bookmark API and notification enablement (REQ.066)."""

from app.extensions import db
from app.models import EVENT_TYPES, Bookmark, Idea, NotificationSubscription
from tests.integration.test_build import grant, login, make_instance, make_user


def _setup(app):
    with app.app_context():
        inst = make_instance(266, "Bookmarks")
        other_inst = make_instance(267, "Other")
        owner = make_user("bm-owner@t.test")
        other = make_user("bm-other@t.test")
        grant(owner, inst, "INSTANCE_ADMIN")
        grant(other, inst, "USER")
        grant(other, other_inst, "USER")
        idea = Idea(
            reference_code="IDEA-BM1",
            prompt_title="Bookmark me",
            raw_content="content",
            instance_id=inst.id,
        )
        db.session.add(idea)
        db.session.commit()
        return str(inst.id), str(other_inst.id), str(idea.id), owner.id, other.id


def test_bookmark_create_list_delete_and_enable_notifications(app, client):
    inst_id, _other_inst, idea_id, _owner_id, other_id = _setup(app)
    headers = login(client, "bm-other@t.test", inst_id)

    # Pre-disable one subscription to prove bookmark re-enables.
    with app.app_context():
        db.session.add(
            NotificationSubscription(
                user_id=other_id,
                instance_id=inst_id,
                event_type="new_comment",
                enabled=False,
            )
        )
        db.session.commit()

    res = client.post("/api/v1/bookmarks", json={"idea_id": idea_id}, headers=headers)
    assert res.status_code == 200, res.get_json()
    body = res.get_json()["data"]
    assert body["bookmarked"] is True
    assert body["bookmark"]["idea_id"] == idea_id

    res = client.get("/api/v1/bookmarks", headers=headers)
    assert res.status_code == 200
    items = res.get_json()["data"]["bookmarks"]
    assert len(items) == 1
    assert items[0]["reference_code"] == "IDEA-BM1"

    with app.app_context():
        subs = NotificationSubscription.query.filter_by(
            user_id=other_id, instance_id=inst_id
        ).all()
        assert {s.event_type for s in subs} == set(EVENT_TYPES)
        assert all(s.enabled for s in subs)

    res = client.delete(f"/api/v1/bookmarks/{idea_id}", headers=headers)
    assert res.status_code == 200
    assert res.get_json()["data"]["bookmarked"] is False

    with app.app_context():
        assert Bookmark.query.count() == 0
        subs = NotificationSubscription.query.filter_by(
            user_id=other_id, instance_id=inst_id
        ).all()
        assert subs and all(not s.enabled for s in subs)


def test_bookmark_is_unique_and_instance_scoped(app, client):
    inst_id, other_inst, idea_id, _owner_id, _other_id = _setup(app)
    headers = login(client, "bm-other@t.test", inst_id)

    res = client.post("/api/v1/bookmarks", json={"idea_id": idea_id}, headers=headers)
    assert res.status_code == 200
    res = client.post("/api/v1/bookmarks", json={"idea_id": idea_id}, headers=headers)
    assert res.status_code == 200  # idempotent

    with app.app_context():
        assert Bookmark.query.count() == 1

    # Cross-instance user cannot bookmark an idea from another instance.
    headers_other = login(client, "bm-other@t.test", other_inst)
    res = client.post(
        "/api/v1/bookmarks", json={"idea_id": idea_id}, headers=headers_other
    )
    assert res.status_code == 404

    # Listing is scoped to the current instance.
    res = client.get("/api/v1/bookmarks", headers=headers_other)
    assert res.status_code == 200
    assert res.get_json()["data"]["bookmarks"] == []


def test_dashboard_includes_bookmarks(app, client):
    inst_id, _other_inst, idea_id, _owner_id, _other_id = _setup(app)
    headers = login(client, "bm-other@t.test", inst_id)
    client.post("/api/v1/bookmarks", json={"idea_id": idea_id}, headers=headers)

    res = client.get("/api/v1/dashboard", headers=headers)
    assert res.status_code == 200
    bookmarks = res.get_json()["data"]["bookmarks"]
    assert len(bookmarks) == 1
    assert bookmarks[0]["id"] == idea_id
    assert bookmarks[0]["reference_code"] == "IDEA-BM1"
    # REQ.133: shared dashboard template fields.
    assert bookmarks[0]["status"]
    assert bookmarks[0]["summary"]
