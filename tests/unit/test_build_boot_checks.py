"""REQ.146: deterministic bootability, bundle and fixture guardrails."""

import json
from unittest.mock import patch

from app.schemas.ollama_schemas import extract_json_object, validate_ollama_output
from app.services.build_boot_checks import (
    ensure_frontend_built,
    frontend_bundle_ready,
    frontend_source_dir,
    module_entry_import_problems,
    start_command_context,
)
from app.services.build_manifest_checks import check_manifest_files


def test_start_command_context_detects_module_and_script_forms():
    assert start_command_context(
        "python -m flask --app src.app run --host 0.0.0.0"
    ) == ("src", True)
    assert start_command_context("flask --app app run") == ("", True)
    assert start_command_context("uvicorn src.app:app") == ("src", True)
    assert start_command_context("python3 src/app.py") == ("src", False)


def test_module_entry_import_problems_flags_bare_sibling_import():
    files = [
        {
            "path": "src/app.py",
            "content": "from models import db\napp = Flask(__name__)\n",
        },
        {"path": "src/models.py", "content": "db = None\n"},
    ]
    problems = module_entry_import_problems(files, "flask --app src.app run")
    assert any("src/app.py:1" in p and "from models import" in p for p in problems)
    assert module_entry_import_problems(files, "python src/app.py") == []


def test_module_entry_import_problems_allows_relative_import():
    files = [
        {"path": "src/app.py", "content": "from .models import db\n"},
        {"path": "src/models.py", "content": "db = None\n"},
    ]
    assert (
        module_entry_import_problems(files, "python -m flask --app src.app run") == []
    )


def test_manifest_lint_uses_start_command_context():
    files = [
        {"path": "app.py", "content": "print('hello')\n"},
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
        {"path": "src/app.py", "content": "from models import db\n"},
        {"path": "src/models.py", "content": "db = None\n"},
    ]
    problems = check_manifest_files(files, start_command="flask --app src.app run")
    assert any("from models import" in p for p in problems)


def test_frontend_bundle_detection_and_build(tmp_path):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text(
        json.dumps({"scripts": {"build": "vite build"}})
    )
    assert frontend_source_dir(str(tmp_path)) == (str(frontend), "frontend")
    assert not frontend_bundle_ready(str(tmp_path))

    with patch("app.services.build_boot_checks.shutil.which", return_value=None):
        ok, note = ensure_frontend_built(str(tmp_path))
    assert not ok
    assert "npm install && npm run build" in note
    assert "'frontend'" in note

    dist = frontend / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><html><body>CSV</body></html>")
    assert frontend_bundle_ready(str(tmp_path))
    assert ensure_frontend_built(str(tmp_path)) == (True, "")


def test_frontend_build_runs_npm_when_node_available(tmp_path):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text(
        json.dumps({"scripts": {"build": "vite build"}})
    )
    calls = []

    def fake_run(args, cwd=None, **kwargs):
        calls.append((args, cwd))
        if args == ["npm", "run", "build"]:
            dist = frontend / "dist"
            dist.mkdir(exist_ok=True)
            (dist / "index.html").write_text("<!doctype html><html></html>")
        return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    with patch(
        "app.services.build_boot_checks.shutil.which", return_value="/usr/bin/x"
    ):
        with patch(
            "app.services.build_boot_checks.subprocess.run", side_effect=fake_run
        ):
            ok, note = ensure_frontend_built(str(tmp_path))
    assert ok
    assert "built frontend bundle" in note
    assert [c[0] for c in calls] == [["npm", "install"], ["npm", "run", "build"]]


def test_extract_json_object_recovers_prose_prefixed_manifest():
    raw = "I'll build the files on disk now:\n" + json.dumps(
        {"files": [{"path": "app.py", "content": "x = 1\n"}]}
    )
    assert json.loads(extract_json_object(raw)) == {
        "files": [{"path": "app.py", "content": "x = 1\n"}]
    }
    fenced = "Sure!\n```json\n" + json.dumps({"files": []}) + "\n```"
    assert json.loads(extract_json_object(fenced)) == {"files": []}


def test_validate_build_code_output_accepts_prose_prefix():
    raw = "Here is the manifest:\n" + json.dumps(
        {
            "files": [{"path": "app.py", "content": "x = 1\n"}],
            "summary": "Built a complete Flask application with a screen",
        }
    )
    parsed = validate_ollama_output("BUILD_CODE", raw)
    assert parsed.files[0].path == "app.py"
