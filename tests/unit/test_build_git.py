"""Unit tests for local Git checkpoints and rollback (REQ.152)."""

from unittest.mock import patch

import pytest

from app.services.build_git import (
    BuildGitError,
    checkpoint_write,
    ensure_local_repo,
    rollback_to_verified,
    tag_verified,
    verified_tag_name,
    verified_versions,
)


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_BUILD_ROOTS", str(tmp_path))
    root = tmp_path / "app"
    root.mkdir()
    (root / "app.py").write_text("print('v1')\n")
    return root


def test_ensure_local_repo_inits_without_a_remote(repo):
    assert ensure_local_repo(str(repo)) is True
    assert (repo / ".git").is_dir()
    assert (repo / ".gitignore").is_file()
    assert ".venv/" in (repo / ".gitignore").read_text()
    assert ensure_local_repo(str(repo)) is True  # idempotent
    from app.services.build_git import _run

    assert "origin" not in _run(["remote"], str(repo))


def test_checkpoint_write_commits_and_tags_then_rolls_back(repo):
    sha = checkpoint_write(str(repo), "IDEA-1", 3)
    assert sha and len(sha) >= 7
    from app.services.build_git import _run

    assert "feat(IDEA-1): build v3" in _run(["log", "-1", "--pretty=%s"], str(repo))
    # No changes on a second call: still returns HEAD sha.
    assert checkpoint_write(str(repo), "IDEA-1", 3) == sha

    assert tag_verified(str(repo), 3) == "verified-v3"
    assert verified_versions(str(repo)) == [3]

    # Unverified edit + untracked source file + ignored venv file.
    (repo / "app.py").write_text("print('broken')\n")
    (repo / "new_feature.py").write_text("raise RuntimeError()\n")
    (repo / ".venv").mkdir()
    (repo / ".venv" / "keep.txt").write_text("installed")
    checkpoint_write(str(repo), "IDEA-1", 4)

    assert rollback_to_verified(str(repo)) is True
    assert (repo / "app.py").read_text() == "print('v1')\n"
    assert not (repo / "new_feature.py").exists()
    assert (repo / ".venv" / "keep.txt").read_text() == "installed"
    assert (repo / ".git").is_dir()


def test_verified_versions_sorted_descending(repo):
    checkpoint_write(str(repo), "IDEA-1", 1)
    tag_verified(str(repo), 1)
    (repo / "app.py").write_text("print('v2')\n")
    checkpoint_write(str(repo), "IDEA-1", 2)
    tag_verified(str(repo), 2)
    (repo / "app.py").write_text("print('v3')\n")
    checkpoint_write(str(repo), "IDEA-1", 3)
    tag_verified(str(repo), 3)
    assert verified_versions(str(repo)) == [3, 2, 1]
    assert rollback_to_verified(str(repo)) is True
    assert (repo / "app.py").read_text() == "print('v3')\n"


def test_rollback_without_verified_tag_is_false(repo):
    checkpoint_write(str(repo), "IDEA-1", 1)
    assert verified_versions(str(repo)) == []
    assert rollback_to_verified(str(repo)) is False


def test_git_absence_degrades_to_warning_not_exception(repo):
    with patch(
        "app.services.build_git._run",
        side_effect=BuildGitError("git is not installed on this worker."),
    ):
        assert checkpoint_write(str(repo), "IDEA-1", 1) is None
        assert tag_verified(str(repo), 1) is None
        assert rollback_to_verified(str(repo)) is False
        assert verified_versions(str(repo)) == []


def test_paths_outside_build_roots_are_refused(repo, tmp_path):
    outside = tmp_path.parent / "outside-build-root"
    outside.mkdir(exist_ok=True)
    assert checkpoint_write(str(outside), "IDEA-1", 1) is None
    assert rollback_to_verified(str(outside)) is False


def test_target_scoped_checkpoints_do_not_overwrite_siblings(repo):
    """REQ.157: sibling children sharing a build root keep separate checkpoints."""
    from app.services.build_git import _run

    target_a = "target-aaaa"
    target_b = "target-bbbb"
    checkpoint_write(str(repo), "IDEA-A", 1)
    tag_a = tag_verified(str(repo), 1, target_id=target_a)
    assert tag_a and tag_a.startswith("verified/target-aaaa/v1-")

    (repo / "app.py").write_text("print('child B')\n")
    checkpoint_write(str(repo), "IDEA-B", 1)
    tag_b = tag_verified(str(repo), 1, target_id=target_b)
    assert tag_b and tag_b.startswith("verified/target-bbbb/v1-")
    assert tag_a != tag_b

    assert verified_versions(str(repo), target_id=target_a) == [1]
    assert verified_versions(str(repo), target_id=target_b) == [1]
    assert verified_tag_name(str(repo), target_id=target_a) == tag_a
    # Target B's latest ref still points at B's own commit.
    assert "verified/target-bbbb/latest" in _run(["tag", "-l"], str(repo))

    (repo / "app.py").write_text("print('broken B')\n")
    assert rollback_to_verified(str(repo), target_id=target_b) is True
    assert (repo / "app.py").read_text() == "print('child B')\n"
    # Target A has no checkpoint if never tagged; never falls back to B.
    assert rollback_to_verified(str(repo), target_id="target-missing") is False
