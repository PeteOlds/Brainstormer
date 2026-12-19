"""REQ.142: design contracts are enforceable build requirements."""

from app.services.build_contract import (
    contract_endpoints,
    contract_test_specs,
    contract_violations,
)


def test_extracts_typed_and_legacy_endpoints():
    typed = {
        "endpoint_specs": [
            {"method": "post", "path": "/upload"},
            {"method": "GET", "path": "/metadata/<id>"},
        ]
    }
    assert contract_endpoints(typed) == [
        {"method": "POST", "path": "/upload"},
        {"method": "GET", "path": "/metadata/<id>"},
    ]
    # Legacy prose is prompt context, not an enforceable contract.
    legacy = {"api_contracts": "- GET / returns the page\nPOST /upload saves"}
    assert contract_endpoints(legacy) == []


def test_missing_contract_routes_are_named():
    files = [
        {
            "path": "src/app.py",
            "content": (
                "from flask import Flask\napp = Flask(__name__)\n"
                "@app.route('/upload', methods=['POST'])\ndef up(): pass\n"
            ),
        }
    ]
    endpoints = [
        {"method": "POST", "path": "/upload"},
        {"method": "GET", "path": "/analyze/<id>"},
    ]
    assert contract_violations(files, endpoints) == ["GET /analyze/<id>"]
    assert contract_violations(files, endpoints[:1]) == []


def test_contract_checks_are_marked():
    specs = contract_test_specs([{"method": "POST", "path": "/upload"}])
    assert specs[0]["contract"] is True
    assert "POST /upload" in specs[0]["name"]


def test_contract_checks_are_capped():
    endpoints = [{"method": "GET", "path": f"/r{i}"} for i in range(20)]
    specs = contract_test_specs(endpoints)
    assert len(specs) == 8
    assert specs[0]["name"].startswith("GET /r0")


def test_normalisation_ignores_query_and_params():
    from app.services.build_tests import _normalise_path

    assert _normalise_path("/search?q=x") == "/search"
    assert _normalise_path("/items/{item_id}") == "/items/*"
    assert _normalise_path("/items/<int:item_id>/") == "/items/*"
    assert _normalise_path("health") == "/health"
