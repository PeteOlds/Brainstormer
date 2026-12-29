"""Unit tests for github_tasks.py - GitHub push task for releases."""

import os
from unittest.mock import MagicMock, patch

import pytest


class FakeRelease:
    def __init__(self, release_id, name, instance_id="inst1", status="done"):
        self.id = release_id
        self.name = name
        self.instance_id = instance_id
        self.parent_idea_id = "p1"
        self.status = status
        self.github_sha = None
        self.github_pushed_at = None


class FakeConfig:
    def __init__(self):
        self.pat = "ghp_token"
        self.repo = "owner/repo"
        self.branch = "main"


class FakeBuildTarget:
    def __init__(self):
        self.id = "t1"
        self.instance_id = "inst1"
        self.name = "myrepo"
        self.path = "/tmp/build"


class TestPushReleaseToGithub:
    def test_release_already_pushed_returns_early(self, app):
        """When release already has github_sha, task returns without pushing."""
        from app.tasks.github_tasks import push_release_to_github

        release = FakeRelease("123e4567-e89b-12d3-a456-426614174000", "R1")
        release.github_sha = "abc123def456"

        with app.app_context():
            with patch("app.tasks.github_tasks.db") as mock_db:
                mock_db.session.get.return_value = release

                result = push_release_to_github(str(release.id))

        assert result is None

    def test_release_not_found_returns_early(self, app):
        """When release doesn't exist, task returns without error."""
        from app.tasks.github_tasks import push_release_to_github

        with app.app_context():
            with patch("app.tasks.github_tasks.db") as mock_db:
                mock_db.session.get.return_value = None

                result = push_release_to_github("123e4567-e89b-12d3-a456-426614174000")

        assert result is None

    def test_no_github_config_returns_early(self, app):
        """When instance has no GitHub config, task returns without pushing."""
        from app.tasks.github_tasks import push_release_to_github

        release = FakeRelease("123e4567-e89b-12d3-a456-426614174000", "R1")

        with app.app_context():
            with patch("app.tasks.github_tasks.db") as mock_db:
                mock_db.session.get.return_value = release
                with patch("app.models.InstanceGitHubConfig") as mock_cls:
                    mock_cls.query.filter_by.return_value.first.return_value = None

                    result = push_release_to_github(str(release.id))

        assert result is None

    def test_no_build_target_returns_early(self, app):
        """When no build target exists, task returns without pushing."""
        from app.tasks.github_tasks import push_release_to_github

        release = FakeRelease("123e4567-e89b-12d3-a456-426614174000", "R1")
        config = FakeConfig()

        with app.app_context():
            with patch("app.tasks.github_tasks.db") as mock_db:
                mock_db.session.get.return_value = release
                with patch("app.models.InstanceGitHubConfig") as mock_cls:
                    mock_cls.query.filter_by.return_value.first.return_value = config
                    with patch("app.models.InstanceBuildTarget") as mock_tgt:
                        mock_tgt.query.filter_by.return_value.all.return_value = []

                        result = push_release_to_github(str(release.id))

        assert result is None

    def test_successful_push(self, app):
        """Successful push records SHA and timestamp on release."""
        from app.models import Idea
        from app.tasks.github_tasks import push_release_to_github

        release = FakeRelease("123e4567-e89b-12d3-a456-426614174000", "R1")
        config = FakeConfig()
        target = FakeBuildTarget()

        with app.app_context():
            with patch("app.tasks.github_tasks.db") as mock_db:

                def _get(model, id):
                    if model is Idea:
                        return None
                    return release

                mock_db.session.get.side_effect = _get
                with patch("app.models.InstanceGitHubConfig") as mock_cls:
                    mock_cls.query.filter_by.return_value.first.return_value = config
                    with patch("app.models.InstanceBuildTarget") as mock_tgt:
                        mock_tgt.query.filter_by.return_value.all.return_value = [
                            target
                        ]
                        with patch(
                            "app.tasks.github_tasks.os.path.isdir", return_value=True
                        ):
                            with patch("app.tasks.github_tasks._run_git") as mock_git:
                                mock_git.return_value = "abc123def456"
                                with patch("app.tasks.github_tasks._now") as mock_now:
                                    mock_now.return_value = "2026-10-17T12:00:00Z"

                                    result = push_release_to_github(str(release.id))

        assert result is None
        assert release.github_sha == "abc123def456"
        assert release.github_pushed_at == "2026-10-17T12:00:00Z"
        mock_db.session.commit.assert_called_once()


class TestPatHandling:
    """The GitHub PAT must never reach argv, error text, or .git/config."""

    def test_run_git_keeps_the_pat_out_of_argv(self, app):
        from unittest.mock import MagicMock, patch

        from app.tasks.github_tasks import _run_git

        with app.app_context():
            with patch("app.tasks.github_tasks.subprocess.run") as run:
                run.return_value = MagicMock(returncode=0, stdout="", stderr="")
                _run_git(
                    ["clone", "https://github.com/owner/repo.git", "repo"],
                    cwd="/tmp",
                    pat="ghp_supersecret",
                )

        argv = " ".join(run.call_args[0][0])
        assert "ghp_supersecret" not in argv
        # The credential travels in the environment instead.
        env = run.call_args[1]["env"]
        assert env.get("GIT_CONFIG_KEY_0", "").endswith("extraheader")
        assert "ghp_supersecret" not in env.get("GIT_CONFIG_VALUE_0", "")
        assert env["GIT_CONFIG_VALUE_0"].lower().startswith("authorization: basic ")

    def test_run_git_scrubs_the_pat_from_errors(self, app):
        from unittest.mock import MagicMock, patch

        from app.tasks.github_tasks import _run_git

        with app.app_context():
            with patch("app.tasks.github_tasks.subprocess.run") as run:
                run.return_value = MagicMock(
                    returncode=128,
                    stdout="",
                    stderr=(
                        "fatal: unable to access "
                        "'https://x-access-token:ghp_supersecret@github.com/o/r.git'"
                    ),
                )
                with pytest.raises(RuntimeError) as excinfo:
                    _run_git(["fetch"], cwd="/tmp", pat="ghp_supersecret")

        assert "ghp_supersecret" not in str(excinfo.value)
        assert "***" in str(excinfo.value)

    def test_clone_url_passed_to_git_has_no_credentials(self, app):
        from unittest.mock import MagicMock, patch

        from app.models import Idea
        from app.tasks.github_tasks import push_release_to_github

        release = FakeRelease("123e4567-e89b-12d3-a456-426614174000", "R1")
        config = FakeConfig()
        target = FakeBuildTarget()

        with app.app_context():
            with patch("app.tasks.github_tasks.db") as mock_db:
                mock_db.session.get.side_effect = lambda model, ident: (
                    None if model is Idea else release
                )
                with patch("app.models.InstanceGitHubConfig") as mock_cls:
                    mock_cls.query.filter_by.return_value.first.return_value = config
                    with patch("app.models.InstanceBuildTarget") as mock_tgt:
                        mock_tgt.query.filter_by.return_value.all.return_value = [
                            target
                        ]
                        with patch(
                            "app.tasks.github_tasks.os.path.isdir",
                            return_value=True,
                        ):
                            with patch("app.tasks.github_tasks._run_git") as mock_git:
                                mock_git.return_value = "abc123"
                                push_release_to_github(str(release.id))

        clone_call = mock_git.call_args_list[0]
        argv = " ".join(clone_call[0][0])
        assert "ghp_token" not in argv
        assert clone_call[1].get("pat") == "ghp_token"

    @pytest.mark.skipif(
        not os.getenv("GITHUB_TEST_PAT"),
        reason="GITHUB_TEST_PAT secret is not configured in this environment",
    )
    def test_ci_secret_is_scrubbed_without_a_live_git_call(self, app):
        """Exercise the real CI secret without contacting GitHub.

        The PAT only travels through the mocked subprocess environment; it
        must never appear in argv or in surfaced error text.
        """
        from app.tasks.github_tasks import _run_git

        token = os.environ["GITHUB_TEST_PAT"]
        with app.app_context():
            with patch("app.tasks.github_tasks.subprocess.run") as run:
                run.return_value = MagicMock(
                    returncode=128, stdout="", stderr=f"fatal: rejected {token}"
                )
                with pytest.raises(RuntimeError) as excinfo:
                    _run_git(["fetch"], cwd="/tmp", pat=token)

        assert token not in str(excinfo.value)
        assert "***" in str(excinfo.value)
        assert token not in " ".join(run.call_args[0][0])


class TestBug189Reliability:
    """BUG.189: prefix parsing, clean sync, target resolution, empty repos, errors."""

    @staticmethod
    def _fixtures(app, tmp_path):
        from app.extensions import db
        from app.models import (
            Idea,
            Instance,
            InstanceBuildTarget,
            InstanceGitHubConfig,
            Release,
        )

        instance = Instance(number=998, name="Push Test")
        db.session.add(instance)
        db.session.flush()
        idea = Idea(
            instance_id=instance.id,
            reference_code="IDEA-9988",
            prompt_title="Pushable app",
            raw_content="A build to push",
        )
        db.session.add(idea)
        db.session.flush()
        src = tmp_path / "build"
        (src / "app").mkdir(parents=True)
        (src / "app" / "app.py").write_text("print('hi')")
        target = InstanceBuildTarget(
            instance_id=instance.id, name="IDEA-9988", path=str(src)
        )
        db.session.add(target)
        db.session.flush()
        config = InstanceGitHubConfig(
            instance_id=instance.id, repo="owner/repo", branch="main", pat="ghp_secret"
        )
        db.session.add(config)
        release = Release(
            instance_id=instance.id,
            parent_idea_id=idea.id,
            build_target_id=target.id,
            name="R1",
            status="done",
        )
        db.session.add(release)
        db.session.commit()
        return instance, idea, target, config, release, src

    def test_sync_dir_ignores_artefacts_and_keeps_agent_config(self, tmp_path):
        from app.tasks.github_tasks import _sync_dir

        src = tmp_path / "src"
        dst = tmp_path / "dst"
        keep = ["app.py", ".opencode/agent/reviewer.md", "AGENTS.md"]
        for rel in keep + [
            ".git/HEAD",
            ".venv/bin/python",
            "node_modules/pkg/index.js",
            "__pycache__/app.cpython-312.pyc",
            "logs/run.log",
            "data.db",
            "sqlite.db",
            ".opencode/worktrees/wt/app.py",
        ]:
            p = src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x")
        (dst / "stale.py").parent.mkdir(parents=True, exist_ok=True)
        (dst / "stale.py").write_text("old")

        _sync_dir(str(src), str(dst))

        for rel in keep:
            assert (dst / rel).is_file(), rel
        assert not (dst / "stale.py").exists()
        for rel in [
            ".git/HEAD",
            ".venv/bin/python",
            "node_modules/pkg/index.js",
            "__pycache__/app.cpython-312.pyc",
            "logs/run.log",
            "data.db",
            "sqlite.db",
            ".opencode/worktrees/wt/app.py",
        ]:
            assert not (dst / rel).exists(), rel

    def test_idea_prefix_resolves_target_and_pushes(self, app, tmp_path):
        from app.tasks.github_tasks import push_release_to_github

        with app.app_context():
            _inst, idea, _target, _config, _release, _src = self._fixtures(
                app, tmp_path
            )
            with patch(
                "app.tasks.github_tasks._run_git", return_value="deadbeef"
            ) as git:
                push_release_to_github(f"idea:{idea.id}")

        calls = [" ".join(c[0][0]) for c in git.call_args_list]
        assert any(c.startswith("clone --depth 1 --branch main") for c in calls)
        assert any(c.startswith("push origin HEAD:main") for c in calls)

    def test_release_uses_stored_build_target_and_clears_error(self, app, tmp_path):
        from app.extensions import db
        from app.tasks.github_tasks import push_release_to_github

        with app.app_context():
            _inst, _idea, _target, _config, release, src = self._fixtures(app, tmp_path)
            (src / "app" / "extra.py").write_text("extra")
            release.github_error = "previous failure"
            db.session.commit()
            with patch("app.tasks.github_tasks._run_git", return_value="abc123") as git:
                push_release_to_github(str(release.id))

            # BaseTask pushes its own app context, so refresh from the DB.
            db.session.expire_all()
            release = db.session.get(type(release), release.id)
            assert release.github_sha == "abc123"
            assert release.github_error is None
            assert any("commit -m" in " ".join(c[0][0]) for c in git.call_args_list)

    def test_failure_persists_scrubbed_error_on_release(self, app, tmp_path):
        from app.extensions import db
        from app.tasks.github_tasks import push_release_to_github

        def _git(args, **kwargs):
            if args[0] == "clone":
                raise RuntimeError("fatal: Authentication failed for ghp_secret")
            return ""

        with app.app_context():
            _inst, _idea, _target, _config, release, _src = self._fixtures(
                app, tmp_path
            )
            with patch("app.tasks.github_tasks._run_git", side_effect=_git):
                push_release_to_github(str(release.id))

            db.session.expire_all()
            release = db.session.get(type(release), release.id)
            assert release.github_sha is None
            assert release.github_error
            assert "ghp_secret" not in release.github_error
            assert "***" in release.github_error
            assert "github_error" in release.to_dict()

    def test_empty_repo_fallback_inits_and_adds_remote(self, tmp_path):
        from app.tasks.github_tasks import _clone_or_init

        calls = []

        def _git(args, **kwargs):
            calls.append(args)
            if args[0] == "clone":
                raise RuntimeError(
                    "fatal: Remote branch main not found in upstream origin"
                )
            return ""

        with patch("app.tasks.github_tasks._run_git", side_effect=_git):
            work = _clone_or_init(
                str(tmp_path), "https://github.com/owner/repo.git", "main", "ghp_secret"
            )

        assert work.endswith("repo")
        assert ["init"] in calls
        assert ["checkout", "-b", "main"] in calls
        assert ["remote", "add", "origin", "https://github.com/owner/repo.git"] in calls

    def test_auth_failure_does_not_trigger_empty_repo_fallback(self, tmp_path):
        from app.tasks.github_tasks import _clone_or_init

        with patch(
            "app.tasks.github_tasks._run_git",
            side_effect=RuntimeError("fatal: Authentication failed"),
        ):
            with pytest.raises(RuntimeError, match="Authentication failed"):
                _clone_or_init(
                    str(tmp_path),
                    "https://github.com/owner/repo.git",
                    "main",
                    "ghp_secret",
                )

    def test_parse_release_id_handles_both_forms(self):
        from app.tasks.github_tasks import _parse_release_id

        uid = "123e4567-e89b-12d3-a456-426614174000"
        assert str(_parse_release_id(f"idea:{uid}")[0]) == uid
        assert _parse_release_id(f"idea:{uid}")[1] is None
        assert str(_parse_release_id(uid)[1]) == uid
        assert _parse_release_id("idea:not-a-uuid") == (None, None)
        assert _parse_release_id("garbage") == (None, None)
