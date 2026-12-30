"""Targeted repo discovery from a design's file_plan (REQ.150)."""

from app.services.build_manifest_checks import local_import_graph
from app.services.build_service import scoped_repo_context

APP_PY = """\
from flask import Flask, render_template
import helpers

app = Flask(__name__)

@app.route('/')
def home():
    return render_template('index.html', value=helpers.format_value())

@app.route('/api/items')
def items():
    return {'items': helpers.load_items()}

if __name__ == '__main__':
    app.run(port=5000)
"""

HELPERS_PY = """\
def format_value():
    return 'ok'

def load_items():
    return []
"""


def _repo(tmp_path):
    (tmp_path / "app.py").write_text(APP_PY)
    (tmp_path / "helpers.py").write_text(HELPERS_PY)
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "index.html").write_text("<h1>{{ value }}</h1>")
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "app.js").write_text("console.log('ready');")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "ignore.py").write_text("SECRET = 'hidden'\n")
    return tmp_path


def _design(path="app.py", action="modify"):
    return {
        "endpoint_specs": [{"method": "GET", "path": "/api/items"}],
        "file_plan": [{"path": path, "action": action, "purpose": "Fix items"}],
        "non_goals": ["Do not redesign the home screen"],
    }


def test_scoped_context_gives_full_planned_file_and_import_graph(tmp_path):
    _repo(tmp_path)
    text = scoped_repo_context(str(tmp_path), design=_design())
    assert "Only change files listed in the slice plan or required by an import" in text
    assert "--- app.py ---" in text
    assert "def items():" in text
    assert "--- helpers.py ---" in text  # 1-hop local import
    assert "def load_items():" in text
    assert "#### COMPACT REPO MAP" in text
    assert "templates/index.html" in text
    assert "static/app.js" in text
    assert "SECRET" not in text  # .venv skipped


def test_compact_map_includes_routes_and_symbols(tmp_path):
    _repo(tmp_path)
    text = scoped_repo_context(str(tmp_path), design=_design("helpers.py"))
    assert "--- helpers.py ---" in text
    assert "app.py: @app.route('/')" in text
    assert "@app.route('/api/items')" in text
    assert "def home" in text


def test_fallback_when_file_plan_is_empty(tmp_path):
    _repo(tmp_path)
    text = scoped_repo_context(str(tmp_path), design={"endpoint_specs": []})
    assert "### EXISTING PROJECT FILES" in text
    assert "Only change files listed in the slice plan" in text
    assert "--- app.py ---" in text


def test_char_budgets_are_hard(tmp_path):
    _repo(tmp_path)
    text = scoped_repo_context(
        str(tmp_path), design=_design(), max_full_chars=200, max_map_chars=120
    )
    full = text.split("#### COMPACT REPO MAP")[0]
    assert len(full) < 500
    assert "truncated" in full


def test_local_import_graph_bounds_hops(tmp_path):
    files = [
        {"path": "a.py", "content": "import b\n"},
        {"path": "b.py", "content": "import c\n"},
        {"path": "c.py", "content": "VALUE = 1\n"},
    ]
    assert local_import_graph("a.py", files, max_hops=1) == ["a.py", "b.py"]
    assert local_import_graph("a.py", files) == ["a.py", "b.py", "c.py"]
