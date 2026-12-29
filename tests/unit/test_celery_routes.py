"""Celery task registration and queue routing checks (BUG.189)."""

from unittest.mock import patch


class TestGithubTaskRouting:
    def test_github_tasks_registered_and_routed_to_default(self, celery_app):
        from app.tasks import celery, init_celery

        init_celery(celery_app)
        name = "app.tasks.github_tasks.push_release_to_github"
        assert name in celery.tasks
        assert celery.conf.task_routes["app.tasks.github_tasks.*"] == {
            "queue": "default"
        }
        assert "github" not in celery.conf.task_queues
        assert "default" in celery.conf.task_queues

    def test_enqueue_generation_uses_default_for_github_provider(self, celery_app):
        from app.tasks import enqueue_generation, init_celery
        from app.tasks.github_tasks import push_release_to_github

        init_celery(celery_app)
        with celery_app.app_context():
            with patch.object(push_release_to_github, "delay") as delay:
                enqueue_generation(
                    push_release_to_github, ["idea:123"], {}, provider="github"
                )
        delay.assert_called_once_with("idea:123")
