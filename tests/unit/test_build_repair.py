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
    assert set(paths) == {"requirements.txt", "app.py"}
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
    assert first[1] == ["requirements.txt"]  # SQLAlchemy compat pin added
    assert repair_written_build(str(tmp_path)) == ([], [])
