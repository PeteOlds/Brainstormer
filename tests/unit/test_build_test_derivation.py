"""REQ.140: generated checks must match the generated app's routes."""

from app.services.build_tests import derive_build_tests


def test_model_checks_for_missing_endpoints_are_dropped():
    files = [
        {
            "path": "src/app.py",
            "content": (
                "from flask import Flask\napp = Flask(__name__)\n"
                "@app.route('/', methods=['GET'])\n"
                "def home(): pass\n"
                "@app.route('/upload', methods=['POST'])\n"
                "def upload(): pass\n"
            ),
        }
    ]
    runtime = {
        "start_command": "flask run",
        "app_url": "http://127.0.0.1:5000",
    }
    model_tests = [
        {
            "name": "GET /analyze/1 responds",
            "description": "Request GET /analyze/1. Expect HTTP 200.",
            "test_type": "integration",
        },
        {
            "name": "Upload screen works",
            "description": "Open the page and upload a file.",
            "test_type": "e2e",
        },
    ]
    names = [t["name"] for t in derive_build_tests(files, runtime, model_tests, {})]
    assert not any("analyze" in name.lower() for name in names)
    assert "Upload screen works" in names
    assert any("GET / returns the page" in name for name in names)
    assert any("POST /upload returns a valid response" in name for name in names)


def test_contract_checks_survive_missing_route_filter():
    """REQ.142: a contracted endpoint stays a visible check even if absent."""
    files = [
        {
            "path": "src/app.py",
            "content": (
                "from flask import Flask\napp = Flask(__name__)\n"
                "@app.route('/upload', methods=['POST'])\ndef up(): pass\n"
            ),
        }
    ]
    contract = [{"method": "GET", "path": "/analyze/<id>"}]
    names = [
        t["name"]
        for t in derive_build_tests(
            files,
            {"start_command": "flask run", "app_url": "http://x"},
            [],
            {},
            contract=contract,
        )
    ]
    assert any("GET /analyze/<id>" in name for name in names)
