"""Unit tests for the build test runner (helpers + early exits).

``app/tasks/test_tasks.py`` grew a lot with the release-gate work but had
no direct coverage, which dragged the project gate below 75%. These tests
pin the small, pure helpers and the task's guard paths (bad id, missing
idea, no confirmed build, unusable workdir) without running subprocesses
or binding ports.
"""

import json
import urllib.error
from unittest.mock import patch

import pytest

from app.extensions import db
from app.models import Idea, IdeaTest, SecondaryActionResult
from app.models.idea_test import TestRun as RunModel
from app.models.idea_test import TestStatus as RunStatus
from app.models.idea_test import TestType as CaseType
from app.tasks import test_tasks


def _idea(ref="IDEA-TT1", status="SHIP", **kw):
    idea = Idea(
        reference_code=ref,
        prompt_title="T",
        raw_content="c",
        status=status,
        **kw,
    )
    db.session.add(idea)
    db.session.commit()
    return idea


def _row(idea, name, **kw):
    row = IdeaTest(
        idea_id=idea.id,
        instance_id=getattr(idea, "instance_id", None),
        name=name,
        test_type=CaseType.UNIT,
        status=RunStatus.NOT_RUN,
        source="build",
        **kw,
    )
    db.session.add(row)
    db.session.commit()
    return row


class TestHelpers:
    def test_now_is_utc_aware(self):
        now = test_tasks._now()
        assert now.tzinfo is not None
        assert now.utcoffset().total_seconds() == 0

    @pytest.mark.parametrize(
        "name,expected",
        [
            ("Generated test suite passes", True),
            ("test suite passes", True),
            ("App installs without errors", False),
            ("", False),
        ],
    )
    def test_is_runnable(self, name, expected):
        row = type("R", (), {"name": name})()
        assert test_tasks._is_runnable(row) is expected

    def test_build_env_prepends_venv_bin(self):
        env = test_tasks._build_env("/opt/app/.venv/bin/python")
        assert env["PATH"].startswith("/opt/app/.venv/bin")
        assert env["CI"] == "1"

    def test_build_env_without_venv(self):
        env = test_tasks._build_env(None)
        assert env["CI"] == "1"

    def test_build_env_does_not_leak_worker_database_url(self, monkeypatch):
        """BUG.136: a generated app must not inherit Brainstormer's DB."""
        monkeypatch.setenv("DATABASE_URL", "postgresql://prod/db")
        env = test_tasks._build_env(None, "/app/projects/IDEA-11334")
        assert env["DATABASE_URL"] == "sqlite:////app/projects/IDEA-11334/app.db"
        assert test_tasks._build_env(None).get("DATABASE_URL") != "postgresql://prod/db"

    def test_smoke_jpeg_is_bundled(self):
        import base64

        assert base64.b64decode(test_tasks._SMOKE_JPEG_B64).startswith(
            b"\xff\xd8\xff\xe0"
        )

    def test_upload_form_actions_from_source(self):
        """BUG.138/149: only multipart forms with a file input count."""
        files = [
            {
                "path": "src/app.py",
                "content": (
                    '<form action="/upload" method="POST" '
                    'enctype="multipart/form-data">'
                    '<input type="file" name="image"></form>'
                    '<form action="/avatar" enctype="multipart/form-data">'
                    '<input type="file" name="avatar"></form>'
                    '<form action="/search" method="POST"></form>'
                    '<form action="/skeletons" method="POST" '
                    'enctype="multipart/form-data">'
                    '<textarea name="description"></textarea></form>'
                ),
            }
        ]
        assert test_tasks._upload_form_actions(files) == ["/upload", "/avatar"]

    def test_app_responding_accepts_404(self):
        """BUG.149: a 404 proves the smoke app is up."""

        def _404(req, timeout=5):
            raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)

        with patch("urllib.request.urlopen", side_effect=_404):
            assert test_tasks._app_responding("http://127.0.0.1:5000/") is True

    def test_reset_rows_rearms_a_rerun(self, app):
        """BUG.139: a second Run must re-evaluate, not replay old results."""
        with app.app_context():
            idea = _idea()
            row = _row(idea, "Check")
            row.status = RunStatus.FAILED
            row.last_run_output = "old failure"
            db.session.commit()
            test_tasks._reset_rows([row])
            db.session.refresh(row)
            assert row.status == RunStatus.NOT_RUN
            assert row.last_run_output is None

    def test_find_row(self, app):
        with app.app_context():
            idea = _idea()
            _row(idea, "Generated test suite passes")
            assert test_tasks._find_row(idea, lambda n: "suite" in n) is not None
            assert test_tasks._find_row(idea, lambda n: "missing" in n) is None

    @pytest.mark.parametrize(
        "text,hint",
        [
            ("No tests ran", "No automated tests were found"),
            ("unrecognized arguments: --foo", "Test configuration conflict"),
            ("No module named pytest", "test tool isn't installed"),
            (
                "ModuleNotFoundError: No module named 'requests'",
                "Missing dependency 'requests'",
            ),
            ("Address already in use", "port is already in use"),
            ("SyntaxError: bad", "syntax error"),
            ("timed out", "took too long"),
            ("docker: command not found", "Docker isn't available"),
            ("all good", None),
        ],
    )
    def test_friendly_error(self, text, hint):
        result = test_tasks._friendly_error(text)
        if hint is None:
            assert result is None
        else:
            assert hint.lower() in (result or "").lower()

    @pytest.mark.parametrize(
        "name,description,expected",
        [
            # IDEA-4794 shapes (BUG.107): prefixed names must still match.
            ("Backend API: GET /api/sessions", "", ("GET", "/api/sessions", None)),
            ("GET /api/messages responds", "", ("GET", "/api/messages", None)),
            ("GET / returns the page", "", ("GET", "/", None)),
            (
                "POST /api/items returns 201",
                "",
                ("POST", "/api/items", 201),
            ),
            (
                "Verify creation",
                "POST /api/items with a JSON body returns 201 Created",
                ("POST", "/api/items", 201),
            ),
            # BUG.135: verb in the name, path and status in the description.
            (
                "UI: Add Policy - Successful POST",
                "Opens the app in a browser and navigates to /policies, "
                "performs a POST request with valid JSON data and verifies "
                "a new policy is returned as a 201 Created response.",
                ("POST", "/policies", 201),
            ),
            (
                "DELETE /api/items/<int:item_id> works",
                "",
                ("DELETE", "/api/items/1", None),
            ),
            ("UI: Opencode Context Display", "open the main screen", None),
            ("App installs without errors", "", None),
        ],
    )
    def test_parse_api_check(self, name, description, expected):
        assert test_tasks._parse_api_check(name, description) == expected

    def test_execute_api_check_uses_real_method_and_expected_status(self):
        seen = {}

        class _Resp:
            status = 201

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=5):
            seen["method"] = req.get_method()
            seen["url"] = req.full_url
            return _Resp()

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            ok, evidence = test_tasks._execute_api_check(
                "http://127.0.0.1:8001", "POST", "/api/items", 201
            )
        assert ok is True
        assert seen["method"] == "POST"
        assert seen["url"] == "http://127.0.0.1:8001/api/items"
        assert evidence == "POST /api/items -> 201 (expected 201)"

    def test_execute_api_check_expected_mismatch_fails(self):
        class _Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with patch("urllib.request.urlopen", return_value=_Resp()):
            ok, evidence = test_tasks._execute_api_check(
                "http://127.0.0.1:8001", "POST", "/api/items", 201
            )
        assert ok is False
        assert "expected 201" in evidence

    def test_update_row_sets_status(self, app):
        with app.app_context():
            idea = _idea()
            row = _row(idea, "Check")
            test_tasks._update_row(row, RunStatus.PASSED, "ok")
            db.session.refresh(row)
            assert row.status == RunStatus.PASSED
            assert row.last_run_output == "ok"
            assert row.last_run_at is not None

    def test_update_row_none_is_noop(self):
        test_tasks._update_row(None, RunStatus.PASSED, "x")

    def test_update_row_truncates(self, app):
        with app.app_context():
            idea = _idea()
            row = _row(idea, "Check")
            test_tasks._update_row(row, RunStatus.PASSED, "x" * 5000)
            db.session.refresh(row)
            assert len(row.last_run_output) <= 4000

    def test_update_row_adds_hint_on_failure(self, app):
        with app.app_context():
            idea = _idea()
            row = _row(idea, "Check")
            test_tasks._update_row(row, RunStatus.FAILED, "No tests ran")
            db.session.refresh(row)
            assert row.last_run_output.startswith("No automated tests were found")

    def test_get_or_create_suite_row_prefers_existing(self, app):
        with app.app_context():
            idea = _idea()
            existing = _row(idea, "Generated test suite passes")
            assert test_tasks._get_or_create_suite_row(idea).id == existing.id

    def test_get_or_create_suite_row_creates(self, app):
        with app.app_context():
            idea = _idea()
            row = test_tasks._get_or_create_suite_row(idea)
            assert row.name == "Generated test suite passes"
            assert row.source == "build"

    def test_record_test_failure(self, app):
        with app.app_context():
            idea = _idea()
            test_tasks._record_test_failure(idea, "boom")
            row = IdeaTest.query.filter_by(idea_id=idea.id, source="build").one()
            assert row.status == RunStatus.FAILED
            assert row.last_run_output == "boom"

    def test_free_port(self):
        port = test_tasks._free_port()
        assert 1024 <= port <= 65535

    def test_http_ok_false(self):
        assert test_tasks._http_ok("http://127.0.0.1:1/nope", timeout=0.2) is False


class TestRunIdeaTestsEarlyExits:
    def test_bad_id(self, app):
        with app.app_context():
            test_tasks.run_idea_tests.run("not-a-uuid")
            assert RunModel.query.count() == 0

    def test_missing_idea(self, app):
        with app.app_context():
            test_tasks.run_idea_tests.run("00000000-0000-0000-0000-000000000000")
            assert RunModel.query.count() == 0

    def test_no_confirmed_build(self, app):
        with app.app_context():
            idea = _idea()
            test_tasks.run_idea_tests.run(str(idea.id))
            run = RunModel.query.filter_by(idea_id=idea.id).one()
            assert run.status.value == "failed"
            assert "No confirmed build" in run.message

    def test_missing_spec(self, app):
        with app.app_context():
            idea = _idea()
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type="BUILD_CODE",
                    model_used="m",
                    result_data={"written": True},
                    version=1,
                    is_current=True,
                )
            )
            db.session.commit()
            with patch(
                "app.routes.instances._spec_from_build_version",
                return_value=(None, None, "no spec"),
            ):
                test_tasks.run_idea_tests.run(str(idea.id))
            run = RunModel.query.filter_by(idea_id=idea.id).one()
            assert run.status.value == "failed"
            assert "no spec" in run.message

    def test_build_folder_gone(self, app):
        with app.app_context():
            idea = _idea()
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type="BUILD_CODE",
                    model_used="m",
                    result_data={"written": True},
                    version=1,
                    is_current=True,
                )
            )
            db.session.commit()
            spec = {"workdir": "/nonexistent/brainstormer-test-dir"}
            with patch(
                "app.routes.instances._spec_from_build_version",
                return_value=(spec, "cmd", None),
            ):
                test_tasks.run_idea_tests.run(str(idea.id))
            run = RunModel.query.filter_by(idea_id=idea.id).one()
            assert run.status.value == "failed"
            assert "Build folder is gone" in run.message


class TestSmokeCommand:
    def test_flask_cli_port_value_rewritten(self):
        """BUG.145: the smoke app must bind the free port, not stale 5000."""
        cmd = [
            "python",
            "-m",
            "flask",
            "--app",
            "src.app",
            "run",
            "--host",
            "0.0.0.0",
            "--port",
            "5000",
        ]
        out = test_tasks._smoke_command(cmd, "/tmp", 35123)
        assert out[-2:] == ["--port", "35123"]
        assert "5000" not in out

    def test_flask_cli_without_port_gets_one(self):
        cmd = ["python", "-m", "flask", "--app", "app", "run"]
        out = test_tasks._smoke_command(cmd, "/tmp", 35124)
        assert out[-2:] == ["--port", "35124"]

    def test_script_app_run_gets_allocated_port(self, tmp_path):
        source = tmp_path / "app.py"
        source.write_text("app = Flask(__name__)\napp.run(debug=True)\n")
        test_tasks._smoke_command(["python", "app.py"], str(tmp_path), 35125)
        assert "app.run(port=35125, debug=True)" in source.read_text()

    def test_script_app_existing_port_replaced(self, tmp_path):
        source = tmp_path / "app.py"
        source.write_text("app.run(host='0.0.0.0', port=5000)\n")
        test_tasks._smoke_command(["python", "app.py"], str(tmp_path), 35126)
        assert "port=35126" in source.read_text()
        assert "5000" not in source.read_text()


def test_execute_api_check_post_accepts_201_for_200_expectation():
    """BUG.148: derived POST checks expect a 2xx, not exactly 200."""

    class _Resp:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with patch("urllib.request.urlopen", return_value=_Resp()):
        ok, evidence = test_tasks._execute_api_check(
            "http://127.0.0.1:8001", "POST", "/policies", 200
        )
    assert ok is True
    assert "expected 2xx" in evidence


def test_execute_api_check_without_expected_status_requires_success():
    """BUG.152: a 404 on a named endpoint must not pass."""

    def _resp(code):
        class _R:
            status = code

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return _R()

    with patch("urllib.request.urlopen", return_value=_resp(404)):
        ok, _evidence = test_tasks._execute_api_check(
            "http://127.0.0.1:8001", "GET", "/tokens"
        )
    assert ok is False
    with patch("urllib.request.urlopen", return_value=_resp(200)):
        ok, _evidence = test_tasks._execute_api_check(
            "http://127.0.0.1:8001", "GET", "/tokens"
        )
    assert ok is True


def test_sample_payload_reads_route_fields():
    """BUG.153: POST checks send fields the handler validates."""
    files = [
        {
            "path": "src/app.py",
            "content": (
                "@app.route('/skeletons', methods=['POST'])\n"
                "def create_new_skeleton():\n"
                "    data = request.get_json()\n"
                "    description = data.get('description')\n"
                "    if not description:\n"
                "        return jsonify({'error': 'required'}), 400\n"
                "    return jsonify({}), 201\n"
            ),
        }
    ]
    payload = test_tasks._sample_payload(
        files, "POST", "/skeletons", "POST /skeletons returns a valid response"
    )
    assert payload == {"description": "sample"}
    negative = test_tasks._sample_payload(
        files,
        "POST",
        "/skeletons",
        "API: POST /skeletons - Missing Description",
        "Send a JSON payload missing the description field; expect 400.",
    )
    assert negative == {}


def test_execute_api_check_posts_sample_payload():
    seen = {}

    class _Resp:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=5):
        seen["body"] = req.data
        return _Resp()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        ok, _evidence = test_tasks._execute_api_check(
            "http://127.0.0.1:8001",
            "POST",
            "/skeletons",
            201,
            {"description": "sample"},
        )
    assert ok is True
    assert seen["body"] == b'{"description": "sample"}'


def test_execute_api_check_get_appends_query_parameters():
    seen = {}

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=5):
        seen["url"] = req.full_url
        return _Resp()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        ok, _evidence = test_tasks._execute_api_check(
            "http://127.0.0.1:8001",
            "GET",
            "/tokens",
            None,
            {"start_time": "2026-01-01T00:00:00"},
        )
    assert ok is True
    assert "start_time=2026-01-01T00" in seen["url"]


def test_sample_payload_ignores_missing_field_clause_in_positive_check():
    """BUG.154: derived positive POST check mentions a missing-field error
    but still expects success and needs a valid sample body."""
    files = [
        {
            "path": "src/app.py",
            "content": (
                "@app.route('/skeletons', methods=['POST'])\n"
                "def create_new_skeleton():\n"
                "    data = request.get_json()\n"
                "    description = data.get('description')\n"
                "    return jsonify({}), 201\n"
            ),
        }
    ]
    payload = test_tasks._sample_payload(
        files,
        "POST",
        "/skeletons",
        "POST /skeletons returns a valid response",
        "Send a valid request to POST /skeletons (use the same fields the UI "
        "submits). Expect a 2xx success response and the documented JSON/HTML "
        "— and a clear error for a missing field.",
    )
    assert payload == {"description": "sample"}

    def test_designed_ui_state_uses_current_design(self, app, tmp_path):
        """REQ.145: UI checks use the design's screens, not GET /."""
        with app.app_context():
            idea = _idea(ref="IDEA-TT-UI")
            db.session.add(
                SecondaryActionResult(
                    idea_id=idea.id,
                    action_type="DESIGN_DOC",
                    model_used="test",
                    provider_used="ollama",
                    result_data={
                        "screen_specs": [{"name": "Ports", "purpose": "List ports"}]
                    },
                    is_current=True,
                    version=1,
                )
            )
            build = SecondaryActionResult(
                idea_id=idea.id,
                action_type="BUILD_CODE",
                model_used="test",
                provider_used="ollama",
                result_data={
                    "written": True,
                    "files": [
                        {
                            "path": "src/app.py",
                            "content": (
                                "from flask import Flask, render_template\n"
                                "app = Flask(__name__)\n"
                                "@app.route('/ports')\n"
                                "def ports():\n"
                                "    return render_template('ports.html')\n"
                            ),
                        }
                    ],
                },
                is_current=True,
                version=1,
            )
            db.session.add(build)
            db.session.commit()
            paths, requires_ui = test_tasks._designed_ui_state(
                idea, build, str(tmp_path)
            )
            assert requires_ui is True
            assert paths == ["/ports"]


def test_parse_api_check_uses_seeded_uuid_resource_id():
    seed = "bc7f19c6-e362-46ba-b126-1646fbfb90e2"
    assert test_tasks._parse_api_check(
        "API: GET /api/table", "Load the table for a file", resource_ids=[seed]
    ) == ("GET", "/api/table", None)
    assert test_tasks._parse_api_check(
        "API: GET /api/graph/<uuid:file_id> responds", "", resource_ids=[seed]
    ) == ("GET", f"/api/graph/{seed}", None)
    assert test_tasks._parse_api_check(
        "API: GET /api/graph/<uuid:file_id> responds", "", resource_ids=[]
    ) == ("GET", "/api/graph/__NO_FIXTURE_ID__", None)


def test_sample_payload_uses_seeded_id():
    seed = "bc7f19c6-e362-46ba-b126-1646fbfb90e2"
    files = [
        {
            "path": "src/app.py",
            "content": (
                "@app.route('/api/graph', methods=['GET'])\n"
                "def graph():\n"
                "    fid = request.args.get('id')\n"
                "    return jsonify({'ok': True})\n"
            ),
        }
    ]
    payload = test_tasks._sample_payload(
        files, "GET", "/api/graph", resource_ids=[seed]
    )
    assert payload == {"id": seed}


def test_seed_resource_ids_collects_created_id():
    seed = "bc7f19c6-e362-46ba-b126-1646fbfb90e2"
    response = json.dumps({"id": seed, "name": "weather.csv"}).encode()

    class _Resp:
        status = 201

        def read(self, _n=None):
            return response

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    with patch("urllib.request.urlopen", return_value=_Resp()):
        ids = test_tasks._seed_resource_ids(
            "http://127.0.0.1:5007",
            [
                (
                    "API: POST /api/import returns 201 Created",
                    "Import a CSV file and return its id",
                ),
                ("API: POST /api/import rejects invalid input", "returns 400"),
            ],
            [],
        )
    assert seed in ids


def test_upload_route_info_detects_request_files_handler():
    files = [
        {
            "path": "src/api.py",
            "content": (
                '@api.post("/api/import")\n'
                "def import_csv():\n"
                '    upload = request.files.get("file")\n'
                '    text = upload.read().decode("utf-8-sig")\n'
                "    return jsonify({'id': 'x'}), 201\n"
                "\n"
                '@api.get("/api/table")\n'
                "def table():\n"
                '    fid = request.args.get("id")\n'
                "    return jsonify({})\n"
                "\n"
                '@api.post("/upload")\n'
                "def upload_image():\n"
                "    img = request.files['image']\n"
                "    return jsonify({'ok': True}), 201\n"
            ),
        }
    ]
    assert test_tasks._upload_route_info(files, "POST", "/api/import") == (
        "file",
        "csv",
    )
    assert test_tasks._upload_route_info(files, "POST", "/upload") == ("image", "image")
    assert test_tasks._upload_route_info(files, "GET", "/api/table") is None
    assert test_tasks._upload_route_info(files, "POST", "/api/unknown") is None

    body, content_type = test_tasks._multipart_body(("file", "csv"))
    assert content_type.startswith("multipart/form-data; boundary=")
    assert b'name="file"; filename="smoke.csv"' in body
    assert b"time,temperature,pressure" in body


def test_description_query_params_substitutes_seeded_ids():
    seed = "bc7f19c6-e362-46ba-b126-1646fbfb90e2"
    description = (
        "curl 'http://localhost:5000/api/table?id=<id>&filter=1012&limit=10' "
        "must return HTTP 200"
    )
    assert test_tasks._description_query_params(description, [seed]) == {
        "id": seed,
        "filter": "1012",
        "limit": "10",
    }
    assert test_tasks._description_query_params(description, []) == {
        "id": test_tasks._MISSING_ID,
        "filter": "1012",
        "limit": "10",
    }
    assert (
        test_tasks._description_query_params("Design contract requires GET /api/table.")
        == {}
    )


def test_seed_resource_ids_sends_multipart_for_upload_handler():
    seed = "bc7f19c6-e362-46ba-b126-1646fbfb90e2"
    files = [
        {
            "path": "src/api.py",
            "content": (
                '@api.post("/api/import")\n'
                "def import_csv():\n"
                '    upload = request.files.get("file")\n'
                '    text = upload.read().decode("utf-8-sig")\n'
                "    return jsonify({'id': uuid.uuid4()}), 201\n"
            ),
        }
    ]
    seen = {}

    class _Resp:
        status = 201

        def read(self, _n=None):
            return json.dumps({"id": seed}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def fake_urlopen(req, timeout=5):
        seen["content_type"] = req.get_header("Content-type")
        seen["body"] = req.data
        seen["url"] = req.full_url
        return _Resp()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        ids = test_tasks._seed_resource_ids(
            "http://127.0.0.1:5007",
            [("API: POST /api/import", "returns 201 Created with JSON id")],
            files,
        )
    assert seed in ids
    assert "multipart/form-data" in seen["content_type"]
    assert b'name="file"; filename="smoke.csv"' in seen["body"]
    assert seen["url"] == "http://127.0.0.1:5007/api/import"


def test_execute_multipart_check_full_reports_real_status():
    class _Resp:
        status = 400

        def read(self, _n=None):
            return json.dumps({"error": "No CSV file"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    with patch("urllib.request.urlopen", return_value=_Resp()):
        ok, evidence, body = test_tasks._execute_multipart_check_full(
            "http://127.0.0.1:5007", "POST", "/api/import", 201, ("file", "csv")
        )
    assert ok is False
    assert "400 (expected 201)" in evidence
    assert body == {"error": "No CSV file"}
