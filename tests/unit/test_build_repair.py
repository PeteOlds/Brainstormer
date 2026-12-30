"""In-place repairs on an already written build (BUG.126)."""

from app.services.build_repair import repair_written_build


def test_repair_written_build_fixes_requirements_and_config(tmp_path):
    (tmp_path / "requirements.txt").write_text(
        "Flask==3.0\nosqlite>=3.41.0\nsqlalchemy>=2.6.2\n"
    )
    (tmp_path / "app.py").write_text(
        "from flask import Flask\n"
        "app = Flask(__name__)\n"
        "DATABASE_URL = os.getenv('DATABASE_URL')\n"
    )
    warnings, paths = repair_written_build(str(tmp_path))
    requirements = (tmp_path / "requirements.txt").read_text()
    app_py = (tmp_path / "app.py").read_text()
    assert "osqlite" not in requirements
    assert "SQLAlchemy>=2.0,<2.1" in requirements
    assert "SQLALCHEMY_DATABASE_URI" in app_py
    # REQ.149: Re-verify also adds the missing OpenCode guardrail scaffold.
    assert set(paths) == {
        "requirements.txt",
        "app.py",
        "AGENTS.md",
        ".gitignore",
        "opencode.json",
        ".opencode/agent/reviewer.md",
        ".opencode/agent/explorer.md",
    }
    assert warnings and all(isinstance(w, str) for w in warnings)


def test_repair_written_build_adds_missing_known_imports(tmp_path):
    """BUG.137: IDEA-4794 imports flask_cors but has no requirements file."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        "from flask import Flask\nfrom flask_cors import CORS\n"
        "app = Flask(__name__)\nCORS(app)\n"
    )
    warnings, paths = repair_written_build(str(tmp_path))
    requirements = (tmp_path / "requirements.txt").read_text()
    assert "Flask-Cors" in requirements
    assert "Flask" in requirements
    assert "SQLAlchemy>=2.0,<2.1" in requirements
    assert "requirements.txt" in paths
    assert any("Flask-Cors" in w for w in warnings)
    assert repair_written_build(str(tmp_path))[1] == []


def test_repair_written_build_scopes_new_requirements_to_backend(tmp_path):
    """IDEA-4794: a stale root manifest must not hide backend's needs."""
    (tmp_path / "requirements.txt").write_text("Flask\nflask_cors\n")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "src").mkdir()
    (tmp_path / "backend" / "src" / "app.py").write_text(
        "from flask import Flask\nfrom flask_cors import CORS\n"
        "app = Flask(__name__)\nCORS(app)\n"
    )
    _warnings, paths = repair_written_build(str(tmp_path))
    backend_req = (tmp_path / "backend" / "requirements.txt").read_text()
    assert "Flask-Cors" in backend_req
    assert "backend/requirements.txt" in paths
    assert repair_written_build(str(tmp_path))[1] == []


def test_repair_written_build_is_idempotent(tmp_path):
    (tmp_path / "requirements.txt").write_text("Flask==3.0\n")
    first = repair_written_build(str(tmp_path))
    assert "requirements.txt" in first[1]  # SQLAlchemy compat pin added
    assert repair_written_build(str(tmp_path)) == ([], [])


def test_repair_written_build_keeps_custom_agent_files(tmp_path):
    """REQ.149: user-authored agent files survive Re-verify."""
    (tmp_path / "app.py").write_text("from flask import Flask\napp = Flask(__name__)\n")
    custom = tmp_path / ".opencode" / "agent" / "reviewer.md"
    custom.parent.mkdir(parents=True)
    custom.write_text("# My team's review rules\n")
    _warnings, paths = repair_written_build(str(tmp_path))
    assert custom.read_text() == "# My team's review rules\n"
    assert ".opencode/agent/reviewer.md" not in paths
    assert ".opencode/agent/explorer.md" in paths
    assert "opencode.json" in paths


def test_repair_written_build_adds_missing_upload_handler(tmp_path):
    """BUG.140: injected home page posted to /upload with no handler."""
    (tmp_path / "app.py").write_text(
        "from flask import Flask, jsonify\n"
        "app = Flask(__name__)\n"
        "app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'\n"
        "\n@app.route('/policies', methods=['POST'])\n"
        "def add_policy():\n"
        "    return jsonify({'ok': True}), 201\n"
        "\n@app.route('/')\n"
        "def _brainstormer_home():\n"
        '    return (\'<form action="/upload" method="POST" '
        'enctype="multipart/form-data">\'\n'
        '            \'<input type="file" name="image">\'\n'
        "            '<button type=\"submit\">Upload</button></form>')\n"
    )
    warnings, paths = repair_written_build(str(tmp_path))
    text = (tmp_path / "app.py").read_text()
    compile(text, "app.py", "exec")
    assert "@app.route('/upload', methods=['POST'])" in text
    assert "def _brainstormer_upload():" in text
    assert "app.py" in paths
    assert any("upload" in w for w in warnings)
    assert repair_written_build(str(tmp_path))[1] == []


def test_inject_root_route_includes_working_upload_handler():
    from app.services.build_file_helpers import _inject_root_route

    files = [
        {
            "path": "src/app.py",
            "content": "from flask import Flask\napp = Flask(__name__)\n",
        }
    ]
    _inject_root_route(files)
    content = files[0]["content"]
    compile(content, "src/app.py", "exec")
    assert "@app.route('/')" in content
    assert "@app.route('/upload', methods=['POST'])" in content
    assert "request.files" in content


def test_inject_root_route_leaves_existing_upload_route_alone():
    from app.services.build_file_helpers import _inject_root_route

    files = [
        {
            "path": "app.py",
            "content": (
                "from flask import Flask\napp = Flask(__name__)\n"
                "@app.route('/upload', methods=['POST'])\n"
                "def upload():\n    return 'ok'\n"
            ),
        }
    ]
    _inject_root_route(files)
    assert files[0]["content"].count("@app.route('/upload'") == 1
    assert "@app.route('/')" in files[0]["content"]


def test_inject_root_route_inserted_before_main_block():
    """BUG.140 follow-up: routes must register before app.run() blocks."""
    from app.services.build_file_helpers import _inject_root_route

    files = [
        {
            "path": "app.py",
            "content": (
                "from flask import Flask\napp = Flask(__name__)\n"
                "if __name__ == '__main__':\n    app.run(debug=True)\n"
            ),
        }
    ]
    _inject_root_route(files)
    content = files[0]["content"]
    compile(content, "app.py", "exec")
    assert "@app.route('/upload'" in content
    assert content.index("@app.route('/upload'") < content.index("if __name__")


def test_repair_written_build_adds_create_all_and_to_dict(tmp_path):
    (tmp_path / "app.py").write_text(
        "from flask import Flask, jsonify\n"
        "from flask_sqlalchemy import SQLAlchemy\n"
        "app = Flask(__name__)\n"
        "app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'\n"
        "db = SQLAlchemy(app)\n\n"
        "class Policy(db.Model):\n"
        "    id = db.Column(db.Integer, primary_key=True)\n\n"
        "@app.route('/policies')\n"
        "def list_policies():\n"
        "    return jsonify([p.to_dict() for p in Policy.query.all()])\n\n"
        "if __name__ == '__main__':\n    app.run(debug=True)\n"
    )
    warnings, _paths = repair_written_build(str(tmp_path))
    text = (tmp_path / "app.py").read_text()
    compile(text, "app.py", "exec")
    assert "db.create_all()" in text
    assert "def to_dict(self):" in text
    assert text.index("db.create_all()") < text.index("if __name__")
    assert any("to_dict" in w for w in warnings)
    assert repair_written_build(str(tmp_path))[1] == []


def test_repair_moves_late_routes_before_main_block(tmp_path):
    """BUG.149: IDEA-4794's injected / route sat after app.run(), so a
    script-run app blocked before registering it (GET / 404)."""
    (tmp_path / "app.py").write_text(
        "from flask import Flask, jsonify\n"
        "app = Flask(__name__)\n"
        "@app.route('/api/sessions')\n"
        "def sessions():\n"
        "    return jsonify([])\n"
        "if __name__ == '__main__':\n"
        "    app.run(debug=True)\n"
        "\n"
        "os.makedirs('uploads', exist_ok=True)\n"
        "@app.route('/')\n"
        "def _brainstormer_home():\n"
        '    return (\'<form action="/upload" method="POST" '
        'enctype="multipart/form-data">\'\n'
        '            \'<input type="file" name="image"></form>\')\n'
    )
    warnings, paths = repair_written_build(str(tmp_path))
    text = (tmp_path / "app.py").read_text()
    compile(text, "app.py", "exec")
    assert text.index("@app.route('/')") < text.index("if __name__")
    assert "@app.route('/upload', methods=['POST'])" in text
    assert text.index("@app.route('/upload'") < text.index("if __name__")
    assert any("after the main block" in w for w in warnings)
    assert repair_written_build(str(tmp_path))[1] == []


def test_repair_written_build_rewrites_postgres_column_types(tmp_path):
    """BUG.167: in-place repair fixes the written model, not just requirements."""
    (tmp_path / "src").mkdir()
    source = (
        "from flask_sqlalchemy import SQLAlchemy\n"
        "class Image(db.Model):\n"
        "    id = db.Column(db.UUID(as_uuid=True), primary_key=True)\n"
        "    tags = db.Column(db.ARRAY(db.String(255)))\n"
    )
    (tmp_path / "src" / "app.py").write_text(source)
    warnings, paths = repair_written_build(str(tmp_path))
    fixed = (tmp_path / "src" / "app.py").read_text()
    assert "db.ARRAY" not in fixed
    assert "db.UUID" not in fixed
    assert "db.JSON" in fixed
    assert "src/app.py" in paths
    assert any("column types" in w for w in warnings)
    assert repair_written_build(str(tmp_path))[1] == []


def test_inject_root_route_skips_designs_with_screens():
    """REQ.145: the generic upload home must not mask a missing screen."""
    from app.services.build_file_helpers import _inject_root_route

    files = [
        {
            "path": "src/app.py",
            "content": "from flask import Flask\napp = Flask(__name__)\n",
        }
    ]
    design = {"screen_specs": [{"name": "Dashboard", "purpose": "Show metrics"}]}
    _inject_root_route(files, design=design)
    assert "_brainstormer_home" not in files[0]["content"]
    assert "_brainstormer_upload" not in files[0]["content"]

    # API-only designs keep the friendly fallback.
    _inject_root_route(files, design={"screens": "API only — no UI."})
    assert "@app.route('/')" in files[0]["content"]


def test_repair_package_local_imports_for_module_entry():
    """BUG.181: flask --app src.app cannot resolve bare sibling imports."""
    from app.services.build_file_helpers import repair_package_local_imports

    files = [
        {
            "path": "src/app.py",
            "content": (
                "from models import OpencodeSession, db\n"
                "from services import summarize_session\n"
                "from flask import Flask\n"
                "app = Flask(__name__)\n"
            ),
        },
        {"path": "src/models.py", "content": "db = None\n"},
        {"path": "src/services.py", "content": "def summarize_session(x): return x\n"},
    ]
    warnings = repair_package_local_imports(files, module_form=True)
    content = files[0]["content"]
    assert "from .models import OpencodeSession, db" in content
    assert "from .services import summarize_session" in content
    assert "from flask import Flask" in content
    assert any("package-relative" in warning for warning in warnings)


def test_repair_package_local_imports_skips_script_entry():
    from app.services.build_file_helpers import repair_package_local_imports

    files = [
        {
            "path": "src/app.py",
            "content": "from models import db\napp = Flask(__name__)\n",
        },
        {"path": "src/models.py", "content": "db = None\n"},
    ]
    assert repair_package_local_imports(files, module_form=False) == []
    assert "from models import db" in files[0]["content"]
