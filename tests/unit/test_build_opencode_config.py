"""Unit tests for deterministic OpenCode guardrails in generated apps (REQ.149)."""

import json

from app.services.build_agents import render_agents_md
from app.services.build_manifest_checks import check_manifest_files
from app.services.build_opencode_config import (
    SCAFFOLD_FILES,
    add_missing_scaffold,
    replace_scaffold,
    scaffold_paths_on_disk,
)


def _full_scaffold():
    return [
        {"path": "app.py", "content": "print(1)"},
        {
            "path": "AGENTS.md",
            "content": render_agents_md([{"path": "app.py", "content": "x"}], "IDEA-1"),
        },
    ] + [{"path": path, "content": content} for path, content in SCAFFOLD_FILES.items()]


def test_scaffold_has_all_required_paths_and_passes_manifest_lint():
    files = _full_scaffold()
    paths = {f["path"] for f in files}
    assert {
        "AGENTS.md",
        ".gitignore",
        "opencode.json",
        ".opencode/agent/reviewer.md",
        ".opencode/agent/explorer.md",
    } <= paths
    assert check_manifest_files(files) == []


def test_opencode_json_uses_v2_permissions_and_denies_destructives():
    config = json.loads(SCAFFOLD_FILES["opencode.json"])
    assert "permission" not in config
    rules = config["permissions"]
    assert all(set(r) == {"action", "resource", "effect"} for r in rules)
    assert {"action": "external_directory", "resource": "*", "effect": "ask"} in rules
    assert {"action": "read", "resource": "*.env", "effect": "deny"} in rules
    assert {"action": "shell", "resource": "rm -rf *", "effect": "deny"} in rules
    assert {
        "action": "shell",
        "resource": "git push --force *",
        "effect": "deny",
    } in rules
    assert {"action": "shell", "resource": "drop table *", "effect": "deny"} in rules
    assert {
        "action": "shell",
        "resource": "python -m pytest *",
        "effect": "allow",
    } in rules
    # Deny rules come last so last-match-wins cannot be bypassed by an allow.
    last_shell = [r for r in rules if r["action"] == "shell"][-1]
    assert last_shell["effect"] == "deny"


def test_subagents_are_read_only_and_declare_subagent_mode():
    for path in (".opencode/agent/reviewer.md", ".opencode/agent/explorer.md"):
        body = SCAFFOLD_FILES[path]
        assert "mode: subagent" in body
        assert "write: false" in body
        assert "edit: false" in body
        assert "bash: false" in body
        assert '{ action: edit, resource: "*", effect: deny }' in body
    assert "git diff" in SCAFFOLD_FILES[".opencode/agent/reviewer.md"]
    assert "severity" in SCAFFOLD_FILES[".opencode/agent/reviewer.md"]


def test_gitignore_ignores_runtime_artefacts():
    body = SCAFFOLD_FILES[".gitignore"]
    for entry in (
        ".venv/",
        "__pycache__/",
        "node_modules/",
        "dist/",
        "*.db",
        "*.sqlite3",
        "logs/",
        ".pytest_cache/",
        ".opencode/worktrees/",
    ):
        assert entry in body


def test_replace_scaffold_overrides_model_authored_files():
    files = [
        {"path": "app.py", "content": "print(1)"},
        {"path": "opencode.json", "content": '{"permissions": []}'},
        {"path": ".opencode/agent/reviewer.md", "content": "model prose"},
    ]
    out = replace_scaffold(files)
    assert len([f for f in out if f["path"] == "opencode.json"]) == 1
    by_path = {f["path"]: f["content"] for f in out}
    assert by_path["opencode.json"] == SCAFFOLD_FILES["opencode.json"]
    assert (
        by_path[".opencode/agent/reviewer.md"]
        == SCAFFOLD_FILES[".opencode/agent/reviewer.md"]
    )
    assert {f["path"] for f in out} >= set(SCAFFOLD_FILES)


def test_add_missing_scaffold_preserves_existing_user_edits(tmp_path):
    existing = ".opencode/agent/reviewer.md"
    path = tmp_path / existing
    path.parent.mkdir(parents=True)
    path.write_text("# Custom reviewer rules\n")
    files: list[dict] = []
    added = add_missing_scaffold(files, scaffold_paths_on_disk(str(tmp_path)))

    assert added == [
        ".gitignore",
        "opencode.json",
        ".opencode/agent/explorer.md",
    ]
    assert existing not in [f["path"] for f in files]
    assert path.read_text() == "# Custom reviewer rules\n"
    # A second pass adds nothing.
    disk = scaffold_paths_on_disk(str(tmp_path))
    disk += [f["path"] for f in files]
    assert add_missing_scaffold([], disk) == []
