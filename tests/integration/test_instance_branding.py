"""Paid-instance branding and design guide uploads."""

import io
import shutil
from pathlib import Path

import pytest

from app.extensions import db
from app.models import InstanceBranding
from tests.integration.test_build import grant, login, make_instance, make_user

_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _cleanup_uploads():
    yield
    shutil.rmtree(_ROOT / "app" / "static" / "instances", ignore_errors=True)
    shutil.rmtree(_ROOT / "guidelines" / "instances", ignore_errors=True)


def _app_client(app, client, number, email, paid=True):
    with app.app_context():
        inst = make_instance(number, "Branding")
        inst.is_free = not paid
        user = make_user(email)
        grant(user, inst, "INSTANCE_ADMIN")
        db.session.commit()
        inst_id, inst = str(inst.id), inst
    headers = login(client, email, inst.id)
    return inst_id, headers


def test_paid_instance_can_upload_branding(app, client):
    inst_id, headers = _app_client(app, client, 211, "branding@t.test")
    res = client.post(
        f"/api/v1/instances/{inst_id}/branding",
        data={"logo": (io.BytesIO(b"png-bytes"), "logo.png")},
        headers=headers,
        content_type="multipart/form-data",
    )
    assert res.status_code == 200, res.get_json()
    url = res.get_json()["data"]["branding"]["logo_url"]
    assert url.endswith("logo.png")
    with app.app_context():
        assert (
            InstanceBranding.query.filter_by(instance_id=inst_id).one().logo_url == url
        )


def test_free_instance_cannot_upload_branding(app, client):
    inst_id, headers = _app_client(app, client, 212, "branding-free@t.test", paid=False)
    res = client.post(
        f"/api/v1/instances/{inst_id}/branding",
        data={"logo": (io.BytesIO(b"png"), "logo.png")},
        headers=headers,
        content_type="multipart/form-data",
    )
    assert res.status_code == 403


def test_design_guide_upload_and_read(app, client):
    inst_id, headers = _app_client(app, client, 213, "guide@t.test")
    res = client.post(
        f"/api/v1/instances/{inst_id}/design-guide",
        data={"file": (io.BytesIO(b"# Design guide\nUse blue."), "guide.md")},
        headers=headers,
        content_type="multipart/form-data",
    )
    assert res.status_code == 200, res.get_json()
    read = client.get(f"/api/v1/instances/{inst_id}/design-guide", headers=headers)
    assert "Use blue." in read.get_json()["data"]["body"]
