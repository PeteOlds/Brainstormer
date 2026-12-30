"""Native OpenCode worktree execution mode (REQ.153)."""

import json
import os
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.opencode_backend import opencode_generate
from app.services.opencode_worktree import (
    WorktreeUnavailable,
    harvest_worktree,
    prepare_build_worktree,
    worktree_enabled,
    worktree_prompt,
)


def _git(args, cwd):
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_BUILD_ROOTS", str(tmp_path))
    root = tmp_path / "app"
    root.mkdir()
    (root / "app.py").write_text("from flask import Flask\napp = Flask(__name__)\n")
    return root


def test_worktree_enabled_gating(monkeypatch):
    monkeypatch.setenv("OPENCODE_WORKTREE_ENABLED", "1")
    monkeypatch.setenv("OPENCODE_WORKTREE_ATTACH", "0")
    monkeypatch.setenv("OPENCODE_SERVER_URL", "")
    monkeypatch.setenv("OPENCODE_WORKSPACE_DIR", "")
    assert worktree_enabled(workspace="sandbox") is False
    monkeypatch.setenv("OPENCODE_WORKSPACE_DIR", "/builds")
    assert worktree_enabled(workspace="repo") is True
    assert (
        worktree_enabled(workspace="repo", attach_url="http://127.0.0.1:4096") is False
    )
    monkeypatch.setenv("OPENCODE_WORKTREE_ATTACH", "1")
    assert (
        worktree_enabled(workspace="repo", attach_url="http://127.0.0.1:4096") is True
    )
    monkeypatch.setenv("OPENCODE_WORKTREE_ENABLED", "0")
    assert worktree_enabled(workspace="repo") is False


def test_prepare_build_worktree_has_guardrails_and_cleans_up(repo):
    baseline = (repo / "app.py").read_text()
    with prepare_build_worktree(str(repo)) as wt:
        assert os.path.isdir(wt)
        assert os.path.exists(os.path.join(wt, ".git"))
        for rel in (
            "AGENTS.md",
            ".gitignore",
            "opencode.json",
            ".opencode/agent/reviewer.md",
            ".opencode/agent/explorer.md",
        ):
            assert os.path.isfile(os.path.join(wt, rel)), rel
        # Agentic edits inside the worktree never touch build_root.
        with open(os.path.join(wt, "app.py"), "a", encoding="utf-8") as fh:
            fh.write("\n# worktree-only\n")
        assert (repo / "app.py").read_text() == baseline
        assert (
            _git(["worktree", "list", "--porcelain"], str(repo)).count("worktree ") == 2
        )
    assert not os.path.exists(wt)
    assert _git(["worktree", "list", "--porcelain"], str(repo)).count("worktree ") == 1
    assert (repo / "app.py").read_text() == baseline


def test_harvest_worktree_returns_changed_files_only(repo):
    with prepare_build_worktree(str(repo)) as wt:
        from pathlib import Path

        wt = Path(wt)
        (wt / "app.py").write_text(
            "from flask import Flask\napp = Flask(__name__)\n# edited\n"
        )
        (wt / "helpers.py").write_text("VALUE = 1\n")
        (wt / ".venv").mkdir()
        (wt / ".venv" / "ignored.py").write_text("SECRET = 1\n")
        files = {f["path"]: f["content"] for f in harvest_worktree(wt)}
    assert "app.py" in files and "# edited" in files["app.py"]
    assert "helpers.py" in files
    assert ".venv/ignored.py" not in files
    assert "AGENTS.md" not in files  # scaffold added by harness, not agent edits


def test_worktree_prompt_uses_explorer_and_reviewer():
    text = worktree_prompt("Implement the Design Contract slice.")
    assert "@explorer" in text
    assert "@reviewer" in text
    assert "git diff" in text
    assert "Design Contract slice" in text


def test_opencode_worktree_generate_harvests_manifest_and_cleans_up(repo, monkeypatch):
    from app.services import opencode_worktree as ow

    monkeypatch.setenv("SECRET_KEY", "top-secret")
    monkeypatch.setenv("FERNET_KEY", "fernet-secret")
    monkeypatch.setenv("DATABASE_URL", "postgres://secret")
    monkeypatch.setattr(
        ow,
        "harvest_worktree",
        lambda wt: [
            {
                "path": "app.py",
                "content": "from flask import Flask\napp = Flask(__name__)\n",
            }
        ],
    )
    captured = {}

    real_popen = ow.subprocess.Popen

    class FakeProc:
        returncode = 0

        def communicate(self, timeout=None):
            captured["env"] = self.env
            captured["cwd"] = self.cwd
            captured["argv"] = self.argv
            return (
                json.dumps({"type": "text", "part": {"text": "Implemented the slice."}})
                + "\n",
                "",
            )

    def fake_popen(argv, **kwargs):
        if argv[0] == "git":
            return real_popen(argv, **kwargs)
        captured["worktree_at_run"] = kwargs["cwd"]
        proc = FakeProc()
        proc.env = kwargs["env"]
        proc.cwd = kwargs["cwd"]
        proc.argv = argv
        return proc

    real_which = ow.shutil.which
    monkeypatch.setattr(
        ow.shutil,
        "which",
        lambda name: "/usr/bin/opencode" if name == "opencode" else real_which(name),
    )
    monkeypatch.setattr(ow.subprocess, "Popen", fake_popen)
    from app.services.opencode_worktree import opencode_worktree_generate

    result = opencode_worktree_generate(
        "opencode/beam-free",
        "Implement the slice.",
        system=None,
        options=None,
        timeout=30,
        build_root=str(repo),
    )
    manifest = json.loads(result.text)
    assert manifest["files"][0]["path"] == "app.py"
    assert (
        "### Design Contract" not in manifest["summary"]
        or len(manifest["summary"]) >= 20
    )
    assert "@explorer" in " ".join(captured["argv"])
    assert captured["cwd"] == captured["worktree_at_run"]
    assert not os.path.exists(captured["cwd"])
    for forbidden in ("top-secret", "fernet-secret", "postgres://secret"):
        assert forbidden not in captured["env"].values()
        assert forbidden not in " ".join(captured["argv"])


def test_opencode_generate_falls_back_when_worktree_unavailable(repo, monkeypatch):
    monkeypatch.setenv("OPENCODE_WORKSPACE_DIR", str(repo))
    monkeypatch.setattr(
        "app.services.opencode_worktree.worktree_enabled", lambda *a, **k: True
    )
    monkeypatch.setattr(
        "app.services.opencode_worktree.opencode_worktree_generate",
        lambda *a, **k: (_ for _ in ()).throw(WorktreeUnavailable("git missing")),
    )
    import app.services.opencode_backend as ob

    class FakeProc:
        returncode = 0

        def communicate(self, timeout=None):
            return (
                json.dumps({"type": "text", "part": {"text": '{"summary": "ok"}'}})
                + "\n",
                "",
            )

    def fake_popen(argv, **kwargs):
        captured.append(" ".join(argv))
        return FakeProc()

    captured = []
    monkeypatch.setattr(ob.shutil, "which", lambda name: "/usr/bin/opencode")
    monkeypatch.setattr(ob.subprocess, "Popen", fake_popen)
    result = opencode_generate(
        "opencode/beam-free",
        "Return JSON.",
        workspace="repo",
        action_type="BUILD_CODE",
        build_root=str(repo),
    )
    assert result.text == '{"summary": "ok"}'
    assert len(captured) == 1
    assert "--format json" in captured[0]
