"""Instance invite creation and acceptance (REQ.072)."""

from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models import InviteToken, Membership, User
from tests.integration.test_build import grant, login, make_instance, make_user


def _setup(app):
    with app.app_context():
        inst = make_instance(272, "Invites")
        admin = make_user("inv-admin@t.test")
        grant(admin, inst, "INSTANCE_ADMIN")
        db.session.commit()
        return str(inst.id), admin.id


def test_admin_can_create_invite_and_email_sent(app, client, monkeypatch):
    inst_id, _admin_id = _setup(app)
    headers = login(client, "inv-admin@t.test", inst_id)
    sent = {}

    def fake_send(name, *, to, **context):
        sent["name"] = name
        sent["to"] = to
        sent["context"] = context

    monkeypatch.setattr("app.services.email.send_email_template", fake_send)

    res = client.post(
        f"/api/v1/instances/{inst_id}/invites",
        json={"email": "NewPerson@Example.com", "role": "USER"},
        headers=headers,
    )
    assert res.status_code == 201, res.get_json()
    body = res.get_json()["data"]
    assert body["email_sent"] is True
    assert body["invite"]["email"] == "newperson@example.com"
    assert body["invite"]["role"] == "USER"

    assert sent["name"] == "invite"
    assert sent["to"] == "newperson@example.com"
    assert "accept-invite?token=" in sent["context"]["link"]
    assert sent["context"]["instance_name"] == "Invites"

    with app.app_context():
        rows = InviteToken.query.all()
        assert len(rows) == 1
        assert rows[0].email == "newperson@example.com"
        assert rows[0].token_hash != sent["context"]["link"]


def test_create_invite_rejects_existing_member(app, client, monkeypatch):
    inst_id, _admin_id = _setup(app)
    with app.app_context():
        from app.models import Instance

        inst = Instance.query.filter_by(name="Invites").first()
        user = make_user("existing@t.test")
        grant(user, inst, "USER")
        db.session.commit()
    headers = login(client, "inv-admin@t.test", inst_id)
    monkeypatch.setattr("app.services.email.send_email_template", lambda *a, **k: None)

    res = client.post(
        f"/api/v1/instances/{inst_id}/invites",
        json={"email": "existing@t.test", "role": "USER"},
        headers=headers,
    )
    assert res.status_code == 409


def test_accept_invite_existing_user_creates_membership(app, client, monkeypatch):
    inst_id, admin_id = _setup(app)
    monkeypatch.setattr("app.services.email.send_email_template", lambda *a, **k: None)
    headers = login(client, "inv-admin@t.test", inst_id)
    with app.app_context():
        make_user("member@t.test")
        db.session.commit()
    res = client.post(
        f"/api/v1/instances/{inst_id}/invites",
        json={"email": "member@t.test", "role": "USER"},
        headers=headers,
    )
    assert res.status_code == 201

    with app.app_context():
        row = InviteToken.query.filter_by(email="member@t.test").first()
        # recover raw token by creating a known one? can't; instead test via API by capturing.
        assert row is not None

    # capture token via monkeypatch
    captured = {}

    def fake_send(name, *, to, **context):
        captured["link"] = context["link"]

    monkeypatch.setattr("app.services.email.send_email_template", fake_send)
    res = client.post(
        f"/api/v1/instances/{inst_id}/invites",
        json={"email": "member@t.test", "role": "USER"},
        headers=headers,
    )
    assert res.status_code == 201
    token = captured["link"].split("token=")[1]

    res = client.post(f"/api/v1/invites/{token}/accept", json={})
    assert res.status_code == 200, res.get_json()
    body = res.get_json()["data"]
    assert body["created_user"] is False
    assert body["access_token"]

    with app.app_context():
        user = User.query.filter_by(email="member@t.test").first()
        m = Membership.query.filter_by(user_id=user.id, instance_id=inst_id).first()
        assert m is not None
        invite = InviteToken.query.filter_by(
            email="member@t.test", used_at=None
        ).first()
        assert invite is None


def test_accept_invite_new_user_creates_user_and_membership(app, client, monkeypatch):
    inst_id, _admin_id = _setup(app)
    headers = login(client, "inv-admin@t.test", inst_id)
    captured = {}

    def fake_send(name, *, to, **context):
        captured["link"] = context["link"]

    monkeypatch.setattr("app.services.email.send_email_template", fake_send)
    res = client.post(
        f"/api/v1/instances/{inst_id}/invites",
        json={"email": "brandnew@t.test", "role": "USER"},
        headers=headers,
    )
    assert res.status_code == 201
    token = captured["link"].split("token=")[1]

    res = client.post(
        f"/api/v1/invites/{token}/accept",
        json={"name": "Brand New", "password": "password123"},
    )
    assert res.status_code == 200, res.get_json()
    body = res.get_json()["data"]
    assert body["created_user"] is True
    assert body["user"]["email"] == "brandnew@t.test"

    with app.app_context():
        user = User.query.filter_by(email="brandnew@t.test").first()
        assert user is not None
        assert user.name == "Brand New"
        m = Membership.query.filter_by(user_id=user.id, instance_id=inst_id).first()
        assert m is not None
        assert m.role == "USER"

    # Token is single-use.
    res = client.post(
        f"/api/v1/invites/{token}/accept",
        json={"name": "Brand New", "password": "password123"},
    )
    assert res.status_code == 404


def test_accept_invite_rejects_invalid_or_expired(app, client):
    res = client.post("/api/v1/invites/not-a-real-token/accept", json={})
    assert res.status_code == 404

    with app.app_context():
        inst = make_instance(273, "ExpiredInv")
        raw, row = InviteToken.create(
            instance_id=inst.id, email="e@t.test", role="USER", hours=1
        )
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.session.commit()
        token = raw
    res = client.post(
        f"/api/v1/invites/{token}/accept", json={"password": "password123"}
    )
    assert res.status_code == 404
