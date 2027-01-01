"""Observable proof gate and review evidence (REQ.152)."""

from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models import (
    Idea,
    IdeaTest,
    Instance,
    InstanceBuildTarget,
    Release,
    SecondaryActionResult,
)
from app.models.idea_test import TestRun, TestRunStatus, TestStatus
from app.services.build_git import checkpoint_write, tag_verified
from app.services.build_review_context import build_review_context
from app.services.release_pipeline import _process_test, _proof_state


def _now():
    return datetime.now(timezone.utc)


def _seed(app, tmp_path, verification=None, triggered_by="auto-verify"):
    """One written build plus its release state entry."""
    inst = Instance(number=991, name="Proof gate")
    db.session.add(inst)
    db.session.flush()
    parent = Idea(
        instance_id=inst.id,
        reference_code="IDEA-9910",
        prompt_title="Parent",
        raw_content="Parent app",
    )
    child = Idea(
        instance_id=inst.id,
        reference_code="IDEA-9911",
        prompt_title="Child",
        raw_content="Child fix",
        parent_id=None,
    )
    db.session.add_all([parent, child])
    db.session.flush()
    release = Release(
        instance_id=inst.id,
        parent_idea_id=parent.id,
        name="Proof release",
        status="in_progress",
    )
    child.release_id = release.id
    target = InstanceBuildTarget(
        instance_id=inst.id, name="IDEA-9910", path=str(tmp_path)
    )
    db.session.add_all([release, target])
    db.session.flush()
    build = SecondaryActionResult(
        idea_id=child.id,
        action_type="BUILD_CODE",
        model_used="m",
        provider_used="ollama",
        result_data={
            "summary": "fixed",
            "files": [{"path": "app.py", "content": "print(1)"}],
            "written": True,
            "verification": (
                verification
                if verification is not None
                else {"state": "healthy", "message": "App booted."}
            ),
        },
        version=1,
        is_current=True,
        target_id=str(target.id),
        target_name=target.name,
        instance_id=inst.id,
    )
    db.session.add(build)
    db.session.commit()
    state = {
        "children": {
            str(child.id): {
                "reference_code": child.reference_code,
                "prd": "done",
                "design": "done",
                "build": "verifying",
                "test": "pending",
                "run_ids": {},
                "reason": None,
            }
        },
        "report": [],
    }
    return inst, parent, child, release, target, build, state


def _add_test_run(idea, status=TestRunStatus.COMPLETED, started_at=None):
    run = TestRun(
        idea_id=idea.id,
        status=status,
        started_at=started_at or _now(),
        finished_at=_now(),
        message="Completed — 1 passed, 0 failed, 0 skipped",
        triggered_by="auto-verify",
    )
    db.session.add(run)
    db.session.commit()
    return run


def _add_check(idea, name, status=TestStatus.PASSED):
    row = IdeaTest(
        idea_id=idea.id,
        instance_id=idea.instance_id,
        name=name,
        status=status,
        source="build",
    )
    db.session.add(row)
    db.session.commit()
    return row


def test_proof_state_waits_until_verification_is_healthy(app, tmp_path):
    with app.app_context():
        inst, _p, child, _r, _t, build, _s = _seed(
            app, tmp_path, {"state": "starting", "message": "Booting…"}
        )
        assert _proof_state(child, build)[0] == "waiting"
        data = dict(build.result_data)
        data["verification"] = {
            "state": "failed",
            "message": "App did not answer its health check.",
        }
        build.result_data = data
        db.session.commit()
        status, reason, evidence = _proof_state(child, build)
        assert status == "failed"
        assert "Verification failed" in reason
        assert evidence["verification"] == "failed"


def test_proof_state_requires_post_write_auto_test_run(app, tmp_path):
    with app.app_context():
        _inst, _p, child, _r, _t, build, _s = _seed(app, tmp_path)
        assert _proof_state(child, build)[0] == "waiting"
        _add_check(child, "GET / responds", TestStatus.PASSED)
        # Stale run from before this build does not count.
        _add_test_run(child, started_at=build.executed_at - timedelta(minutes=5))
        assert _proof_state(child, build)[0] == "waiting"


def test_proof_state_fails_on_failed_run_or_failed_contract_check(app, tmp_path):
    with app.app_context():
        _inst, _p, child, _r, _t, build, _s = _seed(app, tmp_path)
        _add_test_run(child, TestRunStatus.FAILED)
        status, reason, _evidence = _proof_state(child, build)
        assert status == "failed"
        assert "Automatic tests did not complete" in reason

        db.session.query(TestRun).delete()
        _add_test_run(child)
        _add_check(child, "Contract: GET /api/items", TestStatus.FAILED)
        status, reason, evidence = _proof_state(child, build)
        assert status == "failed"
        assert "1 check(s) failed" in reason
        assert "GET /api/items" in reason
        assert evidence["counts"]["failed"] == 1


def test_proof_state_passes_with_healthy_build_and_clean_test_run(app, tmp_path):
    with app.app_context():
        _inst, _p, child, _r, _t, build, _s = _seed(app, tmp_path)
        _add_test_run(child)
        _add_check(child, "GET / responds", TestStatus.PASSED)
        _add_check(child, "Contract: GET /api/items", TestStatus.SKIPPED)
        status, reason, evidence = _proof_state(child, build)
        assert status == "passed"
        assert reason is None
        assert evidence["counts"]["passed"] == 1
        assert evidence["counts"]["skipped"] == 1
        assert evidence["counts"]["failed"] == 0


def test_process_test_waits_then_passes_and_rolls_back_on_failure(
    app, tmp_path, monkeypatch
):
    import app.services.release_pipeline as rp

    app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    monkeypatch.setenv("OPENCODE_BUILD_ROOTS", str(tmp_path))
    (tmp_path / "app.py").write_text("print('v1')\n")
    checkpoint_write(str(tmp_path), "IDEA-9910", 1)
    tag_verified(str(tmp_path), 1)

    with app.app_context():
        _inst, _p, child, release, _t, build, state = _seed(app, tmp_path)
        rp._process_test(release, [child], state)
        entry = state["children"][str(child.id)]
        assert entry["build"] == "verifying"
        assert entry["test"] == "testing"

        _add_test_run(child)
        _add_check(child, "GET / responds", TestStatus.PASSED)
        rp._process_test(release, [child], state)
        assert entry["build"] == "done"
        assert entry["test"] == "done"
        assert entry["reason"] is None

        # REQ.157: a failing check reports honestly without auto-rolling back
        # the shared repo (sibling children's work must stay intact).
        (tmp_path / "app.py").write_text("print('broken')\n")
        _add_check(child, "Contract: GET /api/items", TestStatus.FAILED)
        entry["build"] = "verifying"
        entry["test"] = "testing"
        rp._process_test(release, [child], state)
        assert entry["build"] == "failed"
        assert entry["test"] == "failed"
        assert "1 check(s) failed" in entry["reason"]
        assert not entry.get("rolled_back")
        assert (tmp_path / "app.py").read_text() == "print('broken')\n"
        assert any("Restore on the Build tab" in line for line in state["report"])


def test_build_review_context_cites_real_verification_and_test_evidence(app, tmp_path):
    with app.app_context():
        _inst, _p, child, _r, _t, _build, _s = _seed(
            app,
            tmp_path,
            {
                "state": "healthy",
                "message": "App booted.",
                "log_tail": "Tail of the server log",
            },
        )
        _add_test_run(child)
        _add_check(child, "Contract: GET /api/items", TestStatus.FAILED)
        text = build_review_context(child)
        assert "### Verification and test evidence" in text
        assert "Verification: healthy" in text
        assert "Tail of the server log" in text
        assert "Auto test run: completed" in text
        assert "failed: 1" in text
        assert "Contract: GET /api/items" in text


def test_rollback_api_restores_checkpoint_and_reports_tag(
    admin_client, app, tmp_path, monkeypatch
):
    with app.app_context():
        _inst, _p, child, _r, target, _build, _state = _seed(app, tmp_path)
        target_name = target.name
    app.config["OPENCODE_BUILD_ROOTS"] = str(tmp_path)
    monkeypatch.setenv("OPENCODE_BUILD_ROOTS", str(tmp_path))
    (tmp_path / "app.py").write_text("print('good')\n")

    url = f"/api/v1/ideas/{child.id}/build-rollback"
    res = admin_client.post(url)
    assert res.status_code == 400
    assert "No verified checkpoint" in res.get_json()["message"]

    assert checkpoint_write(str(tmp_path), target_name, 1)
    assert tag_verified(str(tmp_path), 1) == "verified-v1"
    (tmp_path / "app.py").write_text("print('bad')\n")
    res = admin_client.post(url)
    assert res.status_code == 200
    assert res.get_json()["data"]["tag"] == "verified-v1"
    assert (tmp_path / "app.py").read_text() == "print('good')\n"

    res = admin_client.get(f"/api/v1/ideas/{child.id}/build-verification")
    assert res.status_code == 200
    assert res.get_json()["data"]["last_verified"] == "verified-v1"
