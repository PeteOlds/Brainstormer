"""Build version comparison and rollback."""

from unittest.mock import patch

from app.extensions import db
from app.models import SecondaryActionResult
from app.services.build_version_diff import compare_versions
from tests.integration.test_build import login, make_instance, seed_idea, seed_target

V1 = {
    "written": True,
    "files": [
        {"path": "app.py", "content": "print('v1')\n"},
        {"path": "old.txt", "content": "old file\n"},
    ],
    "target_name": "rb",
}
V2 = {
    "written": True,
    "files": [
        {"path": "app.py", "content": "print('v2')\n"},
        {"path": "new.txt", "content": "new file\n"},
    ],
    "target_name": "rb",
}


def _seed(app, tmp_path, number, email):
    app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    app.config["OPENCODE_SERVER_BUILD_ROOTS"] = str(tmp_path)
    with app.app_context():
        inst = make_instance(number, "Versions")
        idea = seed_idea(db, inst.id, email=email, status="SHIP")
        target = seed_target(inst.id, name="rb", path=str(tmp_path))
        for version, data in ((1, V1), (2, V2)):
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type="BUILD_CODE",
                    model_used="test",
                    provider_used="ollama",
                    result_data=dict(data),
                    is_current=version == 2,
                    version=version,
                    target_id=str(target.id),
                )
            )
        db.session.commit()
        return inst.id, str(idea.id)


def test_compare_versions_reports_changes(app, tmp_path):
    _inst_id, idea_id = _seed(app, tmp_path, 97, "compare@t.test")
    with app.app_context():
        rows = (
            SecondaryActionResult.query.filter_by(
                idea_id=idea_id, action_type="BUILD_CODE"
            )
            .order_by(SecondaryActionResult.version)
            .all()
        )
        diff = compare_versions(rows[0], rows[1])
    assert diff["added"] == ["new.txt"]
    assert diff["removed"] == ["old.txt"]
    assert diff["changed"] == ["app.py"]
    assert any("print('v1')" in line for line in diff["diffs"][0]["lines"])


def test_diff_endpoint(app, client, tmp_path):
    inst_id, idea_id = _seed(app, tmp_path, 98, "diff@t.test")
    with app.app_context():
        headers = login(client, "diff@t.test", inst_id)
    res = client.get(
        f"/api/v1/ideas/{idea_id}/build-versions/diff?from=1&to=2", headers=headers
    )
    assert res.status_code == 200
    assert res.get_json()["data"]["added"] == ["new.txt"]


def test_promote_restores_files_and_requeues_verification(app, client, tmp_path):
    inst_id, idea_id = _seed(app, tmp_path, 99, "promote@t.test")
    with app.app_context():
        headers = login(client, "promote@t.test", inst_id)
    with patch("app.tasks.supervision_tasks.verify_build.apply_async") as queued:
        res = client.post(
            f"/api/v1/ideas/{idea_id}/build-versions/1/promote", headers=headers
        )
    assert res.status_code == 200, res.get_json()
    assert (tmp_path / "app.py").read_text() == "print('v1')\n"
    assert not (tmp_path / "new.txt").exists()
    assert (tmp_path / "old.txt").exists()
    assert queued.called
    with app.app_context():
        current = SecondaryActionResult.query.filter_by(
            idea_id=idea_id, action_type="BUILD_CODE", is_current=True
        ).one()
        assert current.version == 3
        assert current.result_data["rollback_from"] == 1
