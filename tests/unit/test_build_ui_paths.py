"""REQ.145: designed screens are probed, not the generic app root."""

from app.services.build_ui_paths import designed_ui_paths, screen_probe_urls

APP = """
from flask import Flask, render_template
app = Flask(__name__)

@app.route('/api/health')
def health():
    return {'ok': True}

@app.route('/instance_ports')
def ports():
    return render_template('instance_ports.html', ports=[])

@app.route('/')
def home():
    return '<html><body>Designed home</body></html>'
"""

DESIGN = {"screen_specs": [{"name": "Instance Ports", "purpose": "List ports"}]}


def test_designed_ui_paths_finds_rendered_screens():
    files = [{"path": "src/app.py", "content": APP}]
    assert designed_ui_paths(files, DESIGN) == ["/instance_ports", "/"]


def test_designed_ui_paths_ignores_api_only_designs():
    files = [{"path": "src/app.py", "content": APP}]
    assert designed_ui_paths(files, {"screens": "API only, no screens"}) == []
    assert designed_ui_paths(files, None) == []


def test_designed_ui_paths_ignores_injected_home_and_dynamic_routes():
    content = """
from flask import Flask
app = Flask(__name__)

@app.route('/')
def _brainstormer_home():
    return '<h1>App is running</h1>'

@app.route('/item/<item_id>')
def item(item_id):
    return render_template('item.html', item_id=item_id)
"""
    files = [{"path": "app.py", "content": content}]
    assert designed_ui_paths(files, DESIGN) == []


def test_designed_ui_paths_uses_entry_import_graph():
    entry = """
from flask import Flask
from . import views
app = Flask(__name__)
"""
    views = """
from flask import render_template
from app import app

@app.route('/ports')
def ports():
    return render_template('ports.html')
"""
    files = [
        {"path": "src/app.py", "content": entry},
        {"path": "src/views.py", "content": views},
    ]
    assert designed_ui_paths(files, DESIGN) == ["/ports"]


def test_screen_probe_urls():
    assert screen_probe_urls("http://127.0.0.1:5002/", ["/", "/ports"]) == [
        "http://127.0.0.1:5002/",
        "http://127.0.0.1:5002/ports",
    ]


def test_designed_ui_paths_keeps_model_route_named_like_injected_home():
    """Models may reuse the injected function name for a real screen."""
    content = """
from flask import Flask, render_template
app = Flask(__name__)

@app.route('/')
def _brainstormer_home():
    return render_template('dashboard.html')
"""
    files = [{"path": "src/app.py", "content": content}]
    assert designed_ui_paths(files, DESIGN) == ["/"]


def test_designed_ui_paths_detects_built_js_frontend():
    """BUG.182: a Vite build's dist/index.html is the designed screen."""
    files = [
        {
            "path": "src/app.py",
            "content": (
                "from flask import Flask, send_from_directory\n"
                "app = Flask(__name__)\n"
                "@app.route('/')\n"
                "def frontend():\n"
                "    return send_from_directory('frontend/dist', 'index.html')\n"
            ),
        },
        {
            "path": "frontend/dist/index.html",
            "content": "<!doctype html><html><body>App</body></html>",
        },
    ]
    assert designed_ui_paths(files, DESIGN) == ["/"]


def test_designed_ui_paths_detects_built_bundle_on_disk(tmp_path):
    """BUG.183: dist/ is excluded from repo snapshots, so check the disk."""
    import os

    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><html>CSV</html>")
    assert designed_ui_paths([], DESIGN, workdir=str(tmp_path)) == ["/"]
    assert designed_ui_paths([], DESIGN, workdir=str(tmp_path / "missing")) == []
