"""GitHub issue-driven roadmap generator and migration inventory."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen = _load("generate_roadmap", ROOT / "scripts" / "generate_roadmap.py")
migrate = _load(
    "migrate_roadmap_to_issues", ROOT / "scripts" / "migrate_roadmap_to_issues.py"
)


def test_legacy_title_parsing():
    assert gen.LEGACY_RE.match("RM-002 — Coverage ratchet to 85%").groups() == (
        "RM-002",
        "Coverage ratchet to 85%",
    )
    assert gen.LEGACY_RE.match("RM-040.1 — Default Guides").groups() == (
        "RM-040.1",
        "Default Guides",
    )
    assert gen.LEGACY_RE.match("BUG.188 — Chat answer lost on IDEA-11892").groups() == (
        "BUG.188",
        "Chat answer lost on IDEA-11892",
    )
    assert gen.LEGACY_RE.match("Unlabelled issue") is None


def test_render_orders_phases_and_reads_labels():
    issues = [
        {
            "number": 12,
            "title": "BUG.115 — Review poor success in generating working apps",
            "labels": [
                {"name": "type:bug"},
                {"name": "status:in-progress"},
                {"name": "priority:P0"},
                {"name": "phase:Backlog"},
            ],
            "milestone": {"title": "Backlog"},
            "body": "Measurement gate only.",
        },
        {
            "number": 7,
            "title": "REQ.130 — Tags on Ideas",
            "labels": [
                {"name": "type:enhancement"},
                {"name": "status:planned"},
                {"name": "priority:P2"},
                {"name": "design-required"},
            ],
            "milestone": {"title": "R3"},
            "body": "Design: docs/design/REQ.130-tags-on-ideas.md",
        },
        {"number": 99, "title": "Unstructured issue", "labels": [], "body": ""},
    ]
    text = gen.render(issues)
    assert "# Brainstormer — Roadmap" in text
    assert "| R3 | [#7]" in text and "| REQ.130 |" in text
    assert "| Backlog | [#12]" in text
    assert "docs/design/REQ.130-tags-on-ideas.md" in text
    assert "[#99]" not in text
    assert text.index("| R3 |") < text.index("| Backlog |")
    assert "| REQ.159 | BUG.199 |" in text
    assert "## Decisions" in text and "- **D-13 UI completeness:**" in text
    assert "Do not hand-edit the table" in text


def test_inventory_unique_and_excludes_reserves():
    ids = [row[0] for row in migrate.INVENTORY]
    assert len(ids) == len(set(ids)) == 16
    assert "REQ.159" not in ids and "BUG.199" not in ids
    for row in migrate.INVENTORY:
        assert row[3] in {"planned", "in-progress", "hold", "deferred", "blocked"}
        assert row[2] in {"bug", "enhancement", "task", "question"}
        assert row[5] in {"P0", "P1", "P2"}
