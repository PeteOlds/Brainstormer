"""Deps correctness (BUG.116 + BUG.115 slice 1): pin repair, import
checks/auto-add, supervision SQLite default, deterministic classify."""

from app.services.build_dependencies import (
    add_missing_import_packages,
    check_requirements,
    import_problems,
    missing_imports,
    repair_requirements,
    repair_sqlite_column_types,
)
from app.services.build_manifest_checks import check_manifest_files
from app.services.runner import _supervision_env
from app.services.verification_guide import classify_failure


def test_psycopg2_source_pin_is_flagged_and_repaired():
    text = "Flask==3.0\npsycopg2==2.9.3\n"
    problems = check_requirements(text)
    assert any("psycopg2 builds from source" in p for p in problems)
    fixed, warnings = repair_requirements(text)
    assert "psycopg2-binary>=2.9.9" in fixed
    assert "psycopg2==" not in fixed
    assert warnings
    # Idempotent.
    fixed2, _ = repair_requirements(fixed)
    assert fixed2 == fixed


def test_stale_psycopg2_binary_pin_is_bumped():
    text = "psycopg2-binary==2.9.3\n"
    assert any("no wheel" in p for p in check_requirements(text))
    fixed, _ = repair_requirements(text)
    assert fixed.strip() == "psycopg2-binary>=2.9.9"


def _files(*extra):
    base = [
        {"path": "src/app.py", "content": "from flask_cors import CORS\n"},
        {"path": "requirements.txt", "content": "Flask==3.0\n"},
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    base.extend(extra)
    return base


def test_missing_import_reported_with_package():
    missing = missing_imports(_files())
    assert [(m, p) for m, p, _ in missing] == [("flask_cors", "Flask-Cors")]
    # Mapped imports are auto-added before lint, so they are not problems.
    assert import_problems(_files()) == []


def test_missing_import_package_is_auto_added():
    files = _files()
    added = add_missing_import_packages(files)
    assert added == ["Flask-Cors"]
    req = next(f for f in files if f["path"] == "requirements.txt")
    assert "Flask-Cors" in req["content"]
    assert missing_imports(files) == []


def test_import_package_map_is_shared_between_preview_and_write():
    from app.services.build_dependencies import MODULE_TO_PACKAGE
    from app.services.build_file_helpers import _IMPORT_TO_PACKAGE, _ensure_requirements

    assert _IMPORT_TO_PACKAGE is MODULE_TO_PACKAGE
    expected = {
        "werkzeug": "werkzeug",
        "jinja2": "Jinja2",
        "alembic": "alembic",
        "fitz": "PyMuPDF",
        "docx": "python-docx",
        "pptx": "python-pptx",
        "serial": "pyserial",
        "usb": "pyusb",
        "magic": "python-magic",
        "exifread": "exifread",
        "pytesseract": "pytesseract",
        "matplotlib": "matplotlib",
        "scipy": "scipy",
    }
    for module, package in expected.items():
        assert MODULE_TO_PACKAGE[module] == package

    files = [
        {
            "path": "src/app.py",
            "content": "import fitz\nimport docx\nimport pytesseract\n",
        }
    ]
    _ensure_requirements(files)
    req = next(f for f in files if f["path"] == "requirements.txt")
    for package in ("PyMuPDF", "python-docx", "pytesseract"):
        assert package in req["content"]


def test_import_check_ignores_stdlib_and_local_modules():
    files = [
        {
            "path": "src/app.py",
            "content": "import os, json\nfrom helpers import util\n",
        },
        {"path": "src/helpers.py", "content": "x = 1\n"},
        {"path": "requirements.txt", "content": "Flask==3.0\n"},
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    assert missing_imports(files) == []
    assert check_manifest_files(files, require_agents_md=True) == []


def test_unmapped_import_is_a_manifest_problem():
    files = _files({"path": "src/other.py", "content": "import obscure_wibble\n"})
    problems = check_manifest_files(files, require_agents_md=True)
    assert any("obscure_wibble" in p for p in problems)


def test_supervision_env_defaults_sqlite_and_spec_wins(tmp_path):
    env = _supervision_env(str(tmp_path), ["python3", "src/app.py"])
    assert env["DATABASE_URL"] == f"sqlite:///{tmp_path}/app.db"
    overridden = _supervision_env(
        str(tmp_path),
        ["python3", "src/app.py"],
        {"DATABASE_URL": "postgresql://db/app"},
    )
    assert overridden["DATABASE_URL"] == "postgresql://db/app"


def test_classify_pg_config_failure_is_native_build_dep():
    guide = classify_failure(
        "Setup failed",
        "error: pg_config executable not found\n" "psycopg2: building wheel failed",
    )
    assert guide["failure_kind"] == "native_build_dep"
    assert guide["suggested_requirements"] == ["psycopg2-binary>=2.9.9"]


def test_classify_sqlalchemy_uri_missing_is_missing_config():
    """BUG.119: IDEA-11358 live case — wrong config key name."""
    guide = classify_failure(
        "The app exited immediately.",
        "RuntimeError: Either 'SQLALCHEMY_DATABASE_URI' or "
        "'SQLALCHEMY_BINDS' must be set.",
    )
    assert guide["failure_kind"] == "missing_config"
    assert "SQLALCHEMY_DATABASE_URI" in guide["cause"]
    assert any("SQLALCHEMY_DATABASE_URI" in step for step in guide["next_steps"])


def test_repair_sqlalchemy_config_renames_wrong_key():
    """BUG.120 live case (IDEA-11358): DATABASE_URL config key renamed."""
    from app.services.build_dependencies import repair_sqlalchemy_config

    files = [
        {
            "path": "src/app.py",
            "content": "app.config['DATABASE_URL'] = 'sqlite:///app.db'\n",
        },
        {"path": "notes.txt", "content": "app.config['DATABASE_URL']\n"},
    ]
    warnings = repair_sqlalchemy_config(files)
    assert "SQLALCHEMY_DATABASE_URI" in files[0]["content"]
    assert "app.config['DATABASE_URL']" not in files[0]["content"]
    assert len(warnings) == 1
    # Already-correct files untouched; second call is a no-op.
    assert repair_sqlalchemy_config(files) == []


def test_manifest_syntax_error_is_a_problem():
    from app.services.build_manifest_checks import check_manifest_files

    files = [
        {"path": "app.py", "content": "class Broken(\n"},
        {"path": "requirements.txt", "content": "Flask==3.0\n"},
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    problems = check_manifest_files(files, require_agents_md=True)
    assert any("app.py has a syntax error" in p for p in problems)


def test_classify_pip_resolution_failure_is_bad_dependency():
    """BUG.121 live tails: invented osqlite (IDEA-11334) and unresolvable
    sqlite-utils pin (IDEA-11422)."""
    from app.services.verification_guide import classify_failure

    for tail in (
        "ERROR: Could not find a version that satisfies the requirement "
        "osqlite>=3.41.0 (from versions: none)",
        "ERROR: No matching distribution found for sqlite-utils==0.31.0",
    ):
        guide = classify_failure("Setup failed (step pip install exited 1)", tail)
        assert guide["failure_kind"] == "bad_dependency"
        assert guide["suggested_requirements"] is None


def test_repair_toplevel_database_url_assignment():
    """BUG.123: IDEA-11358 v3 / IDEA-11233 v1 shape — module-level
    DATABASE_URL assignment rewritten to the Flask config line."""
    from app.services.build_dependencies import repair_sqlalchemy_config

    files = [
        {
            "path": "src/app.py",
            "content": (
                "from flask import Flask\n"
                "app = Flask(__name__)\n"
                "DATABASE_URL = os.getenv('DATABASE_URL', 'sqlite:///app.db')\n"
            ),
        }
    ]
    warnings = repair_sqlalchemy_config(files)
    assert "SQLALCHEMY_DATABASE_URI" in files[0]["content"]
    assert "\nDATABASE_URL =" not in files[0]["content"]
    assert warnings and "top-level DATABASE_URL" in warnings[0]


def test_sanitize_known_bad_packages_live_shapes():
    """BUG.123: hallucinated osqlite + bad sqlalchemy pin + bad sqlite-utils."""
    from app.services.build_dependencies import sanitize_known_bad_packages

    files = [
        {
            "path": "src/requirements.txt",
            "content": (
                "Flask==3.0\n"
                "osqlite>=3.41.0\n"
                "sqlalchemy>=2.6.2\n"
                "sqlite-utils==0.31.0\n"
            ),
        }
    ]
    warnings = sanitize_known_bad_packages(files)
    text = files[0]["content"]
    assert "osqlite" not in text
    assert "sqlite-utils==0.31.0" not in text
    assert "sqlite-utils" in text
    assert "SQLAlchemy>=2.0,<2.1" in text
    assert "Flask==3.0" in text  # untouched
    assert len(warnings) == 3


def test_build_code_output_coerces_bad_file_entries():
    """BUG.123: IDEA-11437 shape — files.1 was a string, not an object."""
    from app.schemas.ollama_schemas import BuildCodeOutput

    out = BuildCodeOutput.model_validate(
        {
            "summary": "A complete little app with a working endpoint and UI.",
            "files": [
                {"path": "src/app.py", "content": "print('hello')\n"},
                "plain string entry",
            ],
        }
    )
    assert len(out.files) == 2
    assert out.files[1].path == "src/file_2.txt"


def test_repair_dedupes_sqlalchemy_config_assignments():
    """BUG.133: two assignments (one with no SQLite default) collapse
    to a single correct line; an already-correct file is unchanged."""
    from app.services.build_dependencies import repair_sqlalchemy_config

    files = [
        {
            "path": "src/app.py",
            "content": (
                "app = Flask(__name__)\n"
                "app.config['SQLALCHEMY_DATABASE_URI'] = "
                "os.getenv('DATABASE_URL', 'sqlite:///app.db')\n"
                "app.config['SQLALCHEMY_DATABASE_URI'] = "
                "os.getenv('DATABASE_URL')\n"
            ),
        }
    ]
    warnings = repair_sqlalchemy_config(files)
    content = files[0]["content"]
    assert content.count("SQLALCHEMY_DATABASE_URI") == 1
    assert "sqlite:///app.db" in content
    assert warnings
    assert repair_sqlalchemy_config(files) == []


def test_repair_replaces_defaultless_config_assignment():
    from app.services.build_dependencies import repair_sqlalchemy_config

    files = [
        {
            "path": "app.py",
            "content": "app = Flask(__name__)\n"
            "app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL')\n",
        }
    ]
    repair_sqlalchemy_config(files)
    assert files[0]["content"].count("SQLALCHEMY_DATABASE_URI") == 1
    assert "sqlite:///app.db" in files[0]["content"]


def test_ensure_compat_upgrades_old_flask_sqlalchemy():
    """SQLAlchemy 2.x needs Flask-SQLAlchemy >=3.1 (3.0.x fails __all__)."""
    from app.services.build_dependencies import ensure_sqlalchemy_compat

    files = [
        {
            "path": "requirements.txt",
            "content": (
                "Flask==2.1\nFlask-SQLAlchemy==2.5.1\n" "SQLAlchemy>=2.0,<2.1\n"
            ),
        }
    ]
    warnings = ensure_sqlalchemy_compat(files)
    text = files[0]["content"]
    assert "Flask-SQLAlchemy>=3.1,<4" in text
    assert "==2.5.1" not in text
    assert warnings and "Flask-SQLAlchemy" in warnings[0]


def test_repair_create_engine_gives_bare_call_a_url():
    """BUG.141: bare create_engine() crashes at import (IDEA-11437)."""
    from app.services.build_dependencies import repair_create_engine_calls

    files = [
        {
            "path": "src/app.py",
            "content": (
                "import os\n"
                "from sqlalchemy import create_engine\n"
                "engine = create_engine()\n"
                "other = create_engine('sqlite:///x.db')\n"
            ),
        }
    ]
    warnings = repair_create_engine_calls(files)
    text = files[0]["content"]
    assert (
        "engine = create_engine(os.getenv('DATABASE_URL', 'sqlite:///app.db'))" in text
    )
    assert "other = create_engine('sqlite:///x.db')" in text
    assert warnings and "create_engine" in warnings[0]
    assert repair_create_engine_calls(files) == []


def test_repair_duplicate_flask_assignment_keeps_first():
    """BUG.142: a second app = Flask(__name__) drops earlier config."""
    from app.services.build_dependencies import repair_duplicate_app_assignments

    files = [
        {
            "path": "backend/src/app.py",
            "content": (
                "app = Flask(__name__)\n"
                "app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'\n"
                "app = Flask(__name__)\n"
                "app.config['SECRET_KEY'] = 'x'\n"
            ),
        }
    ]
    warnings = repair_duplicate_app_assignments(files)
    text = files[0]["content"]
    assert text.count("app = Flask(__name__)") == 1
    assert "SQLALCHEMY_DATABASE_URI" in text
    assert "SECRET_KEY" in text
    assert warnings and "duplicate Flask app" in warnings[0]
    assert repair_duplicate_app_assignments(files) == []


def test_repair_create_all_before_main_block():
    """BUG.146: models without db.create_all() fail with no such table."""
    from app.services.build_dependencies import repair_create_all

    content = (
        "from flask import Flask\nfrom flask_sqlalchemy import SQLAlchemy\n"
        "app = Flask(__name__)\napp.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///a.db'\n"
        "db = SQLAlchemy(app)\n\nclass Item(db.Model):\n"
        "    id = db.Column(db.Integer, primary_key=True)\n\n"
        "@app.route('/items')\ndef items():\n    return str(Item.query.all())\n\n"
        "if __name__ == '__main__':\n    app.run(debug=True)\n"
    )
    files = [{"path": "app.py", "content": content}]
    warnings = repair_create_all(files)
    fixed = files[0]["content"]
    compile(fixed, "app.py", "exec")
    assert "with app.app_context():\n    db.create_all()" in fixed
    assert fixed.index("db.create_all()") < fixed.index("if __name__")
    assert warnings and "create_all" in warnings[0]
    assert repair_create_all(files) == []


def test_repair_model_to_dict_adds_method_to_model():
    """BUG.147: routes call model.to_dict() with no method defined."""
    from app.services.build_dependencies import repair_model_to_dict

    content = (
        "from flask import Flask, jsonify\n"
        "from flask_sqlalchemy import SQLAlchemy\n"
        "app = Flask(__name__)\ndb = SQLAlchemy(app)\n\n"
        "class Policy(db.Model):\n"
        "    id = db.Column(db.Integer, primary_key=True)\n"
        "    code = db.Column(db.String(50))\n\n"
        "@app.route('/policies')\n"
        "def list_policies():\n"
        "    return jsonify([p.to_dict() for p in Policy.query.all()])\n"
    )
    files = [{"path": "app.py", "content": content}]
    warnings = repair_model_to_dict(files)
    fixed = files[0]["content"]
    compile(fixed, "app.py", "exec")
    assert "    def to_dict(self):" in fixed
    assert "self.__table__.columns" in fixed
    assert warnings and "to_dict" in warnings[0]
    assert repair_model_to_dict(files) == []


def test_repair_model_to_dict_ignores_unreferenced_models():
    from app.services.build_dependencies import repair_model_to_dict

    files = [{"path": "app.py", "content": "class M(db.Model):\n    id = 1\n"}]
    assert repair_model_to_dict(files) == []


def test_repair_missing_os_import():
    """BUG.150: os.makedirs without import os crashes at import time."""
    from app.services.build_dependencies import repair_missing_os_import

    files = [
        {
            "path": "app.py",
            "content": (
                "from flask import Flask\n"
                "os.makedirs('uploads', exist_ok=True)\n"
                "app = Flask(__name__)\n"
            ),
        }
    ]
    warnings = repair_missing_os_import(files)
    fixed = files[0]["content"]
    compile(fixed, "app.py", "exec")
    assert fixed.startswith("import os\n")
    assert warnings and "import os" in warnings[0]
    assert repair_missing_os_import(files) == []
    already = [{"path": "a.py", "content": "import os\nos.getcwd()\n"}]
    assert repair_missing_os_import(already) == []


def test_repair_missing_os_import_ignores_function_local_import():
    """BUG.150: a local `import os` inside a handler does not cover
    module-level os.makedirs (IDEA-4794)."""
    from app.services.build_dependencies import repair_missing_os_import

    files = [
        {
            "path": "app.py",
            "content": (
                "from flask import Flask\n"
                "os.makedirs('uploads', exist_ok=True)\n"
                "app = Flask(__name__)\n"
                "def handler():\n"
                "    import os\n"
                "    return os.getcwd()\n"
            ),
        }
    ]
    warnings = repair_missing_os_import(files)
    assert files[0]["content"].startswith("import os\n")
    assert warnings
    compile(files[0]["content"], "app.py", "exec")


def test_repair_create_all_handles_split_module_and_main_block():
    """BUG.155: create_all inside the main block never runs under flask run;
    db.init_app(app) with imported db must still get a module-level call."""
    from app.services.build_dependencies import repair_create_all

    content = (
        "from flask import Flask\n"
        "from src.db import db\n\n"
        "def create_app():\n"
        "    app = Flask(__name__)\n"
        "    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///a.db'\n"
        "    db.init_app(app)\n"
        "    return app\n\n"
        "app = create_app()\n\n"
        "class Document(db.Model):\n"
        "    id = db.Column(db.Integer, primary_key=True)\n\n"
        "if __name__ == '__main__':\n"
        "    with app.app_context():\n"
        "        db.create_all()\n"
        "    app.run(debug=True)\n"
    )
    files = [{"path": "src/app.py", "content": content}]
    warnings = repair_create_all(files)
    fixed = files[0]["content"]
    compile(fixed, "src/app.py", "exec")
    assert fixed.count("db.create_all()") == 2
    assert fixed.index("with app.app_context():") < fixed.index("if __name__")
    assert warnings and "create_all" in warnings[0]
    assert repair_create_all(files) == []


def test_repair_init_db_call_added_when_defined_but_unused():
    """BUG.155: an uncalled init_db() left IDEA-11233 without its table."""
    from app.services.build_dependencies import repair_init_db_call

    content = (
        "from flask import Flask\napp = Flask(__name__)\n\n"
        "def init_db():\n"
        "    with app.app_context():\n"
        "        pass\n\n"
        "@app.route('/')\ndef home():\n    return 'ok'\n\n"
        "if __name__ == '__main__':\n    app.run(debug=True)\n"
    )
    files = [{"path": "app.py", "content": content}]
    warnings = repair_init_db_call(files)
    fixed = files[0]["content"]
    compile(fixed, "app.py", "exec")
    assert "\ninit_db()\n" in fixed
    assert fixed.index("\ninit_db()\n") < fixed.index("if __name__")
    assert warnings and "init_db()" in warnings[0]
    assert repair_init_db_call(files) == []
    called = [{"path": "app.py", "content": "def init_db():\n    pass\ninit_db()\n"}]
    assert repair_init_db_call(called) == []


def test_repair_sqlite_row_usage_makes_json_and_attrs_safe():
    """BUG.156: sqlite3.Row fetchall/fetchone cannot go through jsonify or
    attribute access directly."""
    from app.services.build_dependencies import repair_sqlite_row_usage

    content = (
        "import sqlite3\nfrom flask import Flask, jsonify, request\n\n"
        "def get_db():\n"
        "    conn = sqlite3.connect('app.db')\n"
        "    conn.row_factory = sqlite3.Row\n"
        "    return conn\n\n"
        "@app.route('/api/vulnerabilities', methods=['POST'])\n"
        "def add_vulnerability():\n"
        "    data = request.get_json()\n"
        "    conn = get_db()\n"
        "    conn.execute('INSERT INTO vulnerability_scans (project_name) VALUES (?)', (data.get('project_name'),))\n"
        "    vulnerability_id = conn.execute('SELECT id FROM vulnerability_scans').fetchone()\n"
        "    return jsonify({'id': vulnerability_id.id}), 201\n\n"
        "@app.route('/api/vulnerabilities', methods=['GET'])\n"
        "def get_vulnerabilities():\n"
        "    conn = get_db()\n"
        "    vulnerabilities = conn.execute('SELECT * FROM vulnerability_scans').fetchall()\n"
        "    return jsonify(vulnerabilities)\n"
    )
    files = [{"path": "src/app.py", "content": content}]
    warnings = repair_sqlite_row_usage(files)
    fixed = files[0]["content"]
    compile(fixed, "src/app.py", "exec")
    assert "jsonify([dict(_row) for _row in vulnerabilities])" in fixed
    assert "vulnerability_id['id']" in fixed
    assert warnings and "sqlite3.Row" in warnings[0]
    assert repair_sqlite_row_usage(files) == []


def test_repair_create_all_skips_models_only_module():
    """BUG.157: a models module has db = SQLAlchemy() but no Flask app —
    injecting with app.app_context() there raised NameError."""
    from app.services.build_dependencies import repair_create_all

    content = (
        "from flask_sqlalchemy import SQLAlchemy\n\n"
        "db = SQLAlchemy()\n\n"
        "class Document(db.Model):\n"
        "    id = db.Column(db.Integer, primary_key=True)\n"
    )
    files = [{"path": "src/models.py", "content": content}]
    assert repair_create_all(files) == []
    assert "app_context" not in files[0]["content"]


def test_repair_init_db_call_moves_past_main_only_call():
    """BUG.158: init_db() called only inside the main block never runs
    under flask run (IDEA-11233)."""
    from app.services.build_dependencies import repair_init_db_call

    content = (
        "from flask import Flask\napp = Flask(__name__)\n\n"
        "def init_db():\n"
        "    pass\n\n"
        "if __name__ == '__main__':\n"
        "    init_db()\n"
        "    app.run(debug=True)\n"
    )
    files = [{"path": "src/app.py", "content": content}]
    warnings = repair_init_db_call(files)
    fixed = files[0]["content"]
    compile(fixed, "src/app.py", "exec")
    before_main = fixed[: fixed.index("if __name__")]
    assert [line.strip() for line in before_main.splitlines()].count("init_db()") == 1
    assert warnings and "init_db()" in warnings[0]
    assert repair_init_db_call(files) == []


def test_repair_sqlite_column_types():
    """BUG.167: PostgreSQL-only columns are rewritten for SQLite."""
    files = [
        {
            "path": "src/app.py",
            "content": (
                "class Image(db.Model):\n"
                "    id = db.Column(db.UUID(as_uuid=True), primary_key=True)\n"
                "    tags = db.Column(db.ARRAY(db.String(255)))\n"
                "    data = db.Column(db.JSONB)\n"
            ),
        }
    ]
    warnings = repair_sqlite_column_types(files)
    content = files[0]["content"]
    assert "db.ARRAY" not in content
    assert "db.UUID" not in content
    assert "db.JSONB" not in content
    assert "db.JSON" in content
    assert "db.String(36)" in content
    assert warnings and "src/app.py" in warnings[0]
    assert repair_sqlite_column_types(files) == []
