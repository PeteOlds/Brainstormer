"""Site-admin people view and instance date validation."""

from datetime import date, timedelta

from app.extensions import db
from app.models import UserRole
from tests.integration.test_build import grant, login, make_instance, make_user


def test_people_endpoint_is_site_admin_only(app, client):
    with app.app_context():
        inst = make_instance(271, "People")
        site_admin = make_user("people-admin@t.test")
        site_admin.role = UserRole.ADMIN
        grant(site_admin, inst, "INSTANCE_ADMIN")
        member = make_user("people-member@t.test")
        grant(member, inst, "USER")
        db.session.commit()
        headers = login(client, "people-admin@t.test", inst.id)
        inst_id = str(inst.id)

    res = client.get("/api/v1/admin/people", headers=headers)
    assert res.status_code == 200, res.get_json()
    data = res.get_json()["data"]
    assert {p["email"] for p in data["people"]} >= {
        "people-admin@t.test",
        "people-member@t.test",
    }
    site = next(s for s in data["sites"] if s["id"] == inst_id)
    assert len(site["members"]) == 2


def test_renewal_date_must_be_future(app, client):
    with app.app_context():
        inst = make_instance(272, "Dates")
        admin = make_user("dates-admin@t.test")
        admin.role = UserRole.ADMIN
        grant(admin, inst, "INSTANCE_ADMIN")
        db.session.commit()
        headers = login(client, "dates-admin@t.test", inst.id)
        inst_id = str(inst.id)

    past = (date.today() - timedelta(days=1)).isoformat()
    res = client.patch(
        f"/api/v1/instances/{inst_id}",
        json={"renewal_date": past},
        headers=headers,
    )
    assert res.status_code == 400
    future = (date.today() + timedelta(days=30)).isoformat()
    res = client.patch(
        f"/api/v1/instances/{inst_id}",
        json={"renewal_date": future},
        headers=headers,
    )
    assert res.status_code == 200
