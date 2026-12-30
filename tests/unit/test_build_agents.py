"""Contract-backed AGENTS.md tests (REQ.149)."""

from app.services.build_agents import render_agents_md
from app.services.build_manifest_checks import check_manifest_files

DESIGN = {
    "screen_specs": [
        {
            "name": "Dashboard",
            "purpose": "Show recent readings",
            "components": ["chart"],
        }
    ],
    "entity_specs": [{"name": "Reading", "fields": ["time", "value"]}],
    "endpoint_specs": [{"method": "GET", "path": "/api/readings"}],
}
RUNBOOK = {
    "setup": "python3 -m venv /builds/app/.venv && pip install -r /builds/app/requirements.txt",
    "command": "python3 /builds/app/app.py --port 5123",
}


def test_agents_md_carries_contract_runbook_port_and_invariants():
    files = [
        {"path": "app.py", "content": "print(1)"},
        {"path": "requirements.txt", "content": "Flask>=3"},
        {"path": "AGENTS.md", "content": "model prose"},
        {"path": "opencode.json", "content": "{}"},
    ]
    content = render_agents_md(
        files,
        target_name="IDEA-1234",
        design=DESIGN,
        runbook=RUNBOOK,
        runtime={"port": 5123},
    )
    assert "### Authoritative contract" in content
    assert "Dashboard: Show recent readings" in content
    assert "- Reading: time, value" in content
    assert "- GET /api/readings" in content
    assert "python3 /builds/app/app.py --port 5123" in content
    assert "### Invariants" in content
    assert "SQLALCHEMY_DATABASE_URI" in content
    assert "port 5123" in content
    assert "Keep working routes and screens intact" in content
    assert "python -m pytest -q" in content
    assert len(content.splitlines()) <= 85
    assert check_manifest_files([{"path": "AGENTS.md", "content": content}]) == []


def test_agents_md_supports_legacy_design_strings_and_stays_compact():
    content = render_agents_md(
        [{"path": "app.py", "content": "print(1)"}],
        design={
            "screens": "Home page with a form",
            "api_contracts": "POST /items creates an item",
        },
    )
    assert "Home page with a form" in content
    assert "POST /items creates an item" in content
    assert "### Invariants" in content
    assert len(content.splitlines()) < 60
