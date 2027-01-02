"""Issue traceability and release bookkeeping guardrails."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


trace = _load(
    "check_issue_traceability", ROOT / "scripts" / "check_issue_traceability.py"
)
book = _load(
    "check_release_bookkeeping", ROOT / "scripts" / "check_release_bookkeeping.py"
)


def test_closes_and_refs_regex():
    assert trace.CLOSES_RE.findall("Closes #12\nRefs #13") == ["12"]
    assert trace.CLOSES_RE.findall("fixes #42") == ["42"]
    assert trace.REFS_RE.findall("Refs #13 (docs only)") == ["13"]
    assert trace.CLOSES_RE.findall("no linkage here") == []


def test_legacy_re_matches_issue_titles():
    assert (
        trace.LEGACY_RE.match("RM-002 — Coverage ratchet to 85%").group(1) == "RM-002"
    )
    assert trace.LEGACY_RE.match("BUG.188 — Chat answer lost").group(1) == "BUG.188"
    assert trace.LEGACY_RE.match("unlabelled issue") is None


def test_release_notes_have_current_version_section():
    version = (ROOT / "VERSION").read_text().strip()
    assert f"## v{version} " in (ROOT / "docs" / "ReleaseNotes.md").read_text()
    assert book.VERSION == version
