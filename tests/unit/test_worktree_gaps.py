"""BUG.198 / BUG.197: worktree mode gaps and Docker-less test gate."""

from unittest.mock import MagicMock, patch

from app.schemas.ollama_schemas import BUILD_MAX_FILE_CHARS, BuildCodeOutput
from app.services import opencode_worktree as ow
from app.tasks.test_tasks import _docker_available


def test_worktree_harvest_cap_matches_manifest_cap():
    assert ow.MAX_HARVEST_FILE_CHARS == BUILD_MAX_FILE_CHARS


def test_budget_prompt_keeps_requirements_contract_and_feedback():
    essential = (
        "### USER REQUIREMENTS\n- Must import CSV\n\n"
        "### Design contract\nPOST /api/import\n\n"
        "### Audit feedback\n- Add GET /api/imports\n\n"
    )
    filler = "\n\n".join(f"### Notes {i}\n" + ("x" * 500) for i in range(30))
    body, dropped = ow._budget_prompt(essential + filler, 1000)
    assert "Must import CSV" in body
    assert "POST /api/import" in body
    assert "Add GET /api/imports" in body
    assert dropped
    assert len(body) <= 1000


def test_worktree_prompt_respects_custom_max_chars():
    prompt = ow.worktree_prompt("### USER REQUIREMENTS\n- Keep import", max_chars=3000)
    assert "Keep import" in prompt
    assert len(prompt) <= 3000


def test_worktree_generate_passes_server_in_attach_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_BUILD_ROOTS", str(tmp_path))
    (tmp_path / "app.py").write_text("print('v1')\n")
    argv_seen = {}
    monkeypatch.setattr("app.services.opencode_backend._binary", lambda: "opencode")
    monkeypatch.setattr(ow.shutil, "which", lambda name: "/opt/opencode/opencode")

    class Proc:
        def __init__(self, cwd):
            from pathlib import Path

            self.cwd = Path(cwd)

        def communicate(self, timeout=None):
            with open(self.cwd / "generated.py", "w", encoding="utf-8") as fh:
                fh.write("print('generated')\n")
            return ('{"type":"text","text":"done"}\n', "")

        returncode = 0

    real_popen = ow.subprocess.Popen

    def fake_popen(argv, **kwargs):
        if "opencode" in str(argv[0]):
            argv_seen["argv"] = argv
            return Proc(kwargs["cwd"])
        return real_popen(argv, **kwargs)

    monkeypatch.setattr(ow.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        ow,
        "_config",
        lambda key, default=None: {
            "OPENCODE_WORKTREE_ATTACH": True,
            "WORKTREE_MAX_PROMPT_CHARS": 60000,
        }.get(key, default),
    )
    from app.services.build_git import checkpoint_write, ensure_local_repo

    ensure_local_repo(str(tmp_path))
    checkpoint_write(str(tmp_path), "IDEA-1", 1)

    result = ow.opencode_worktree_generate(
        "opencode/deepseek-v4.1-flash-free",
        "### USER REQUIREMENTS\n- Build importer",
        None,
        {},
        60.0,
        str(tmp_path),
        endpoint="http://127.0.0.1:4096",
    )
    assert "--server" in argv_seen["argv"]
    assert "http://127.0.0.1:4096" in argv_seen["argv"]
    assert result.model == "opencode/deepseek-v4.1-flash-free"


def test_deleted_paths_schema_and_worktree_harvest(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_BUILD_ROOTS", str(tmp_path))
    (tmp_path / "app.py").write_text("print('v1')\n")
    (tmp_path / "obsolete.py").write_text("print('old')\n")
    from app.services.build_git import checkpoint_write, ensure_local_repo

    ensure_local_repo(str(tmp_path))
    checkpoint_write(str(tmp_path), "IDEA-1", 1)
    (tmp_path / "obsolete.py").unlink()
    assert ow.harvest_deletions(str(tmp_path)) == ["obsolete.py"]

    manifest = BuildCodeOutput.model_validate(
        {
            "summary": "Removed obsolete module and updated app",
            "files": [{"path": "app.py", "content": "print('v2')\n"}],
            "deleted_paths": ["obsolete.py", "../escape.py"],
        }
    )
    assert manifest.deleted_paths == ["obsolete.py"]


def test_docker_unavailable_detection(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert _docker_available() is False
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(
        "app.tasks.test_tasks.subprocess.run",
        lambda *a, **kw: MagicMock(returncode=1),
    )
    assert _docker_available() is False
    monkeypatch.setattr(
        "app.tasks.test_tasks.subprocess.run",
        lambda *a, **kw: MagicMock(returncode=0),
    )
    assert _docker_available() is True
