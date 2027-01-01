import os
from datetime import timedelta

from dotenv import load_dotenv

load_dotenv()


def get_env(key: str, default: str | None = None, required: bool = False) -> str:
    value = os.getenv(key, default)
    if required and not value:
        raise RuntimeError(f"Missing required environment variable: {key}")
    return value


class Config:
    # Flask
    SECRET_KEY = get_env("SECRET_KEY", required=True)
    FLASK_ENV = get_env("FLASK_ENV", "production")
    JSON_SORT_KEYS = False

    # Database
    SQLALCHEMY_DATABASE_URI = get_env("DATABASE_URL", required=True)
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_size": 5,
        "max_overflow": 10,
        "pool_recycle": 300,
    }

    # Redis
    REDIS_URL = get_env("REDIS_URL", "redis://localhost:6379")

    # Ollama
    OLLAMA_BASE_URL = get_env("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_TIMEOUT = int(get_env("OLLAMA_TIMEOUT", "120"))
    # REQ.158: first-run model bootstrap. Idempotent and opt-out.
    SETUP_AUTO_PULL_MODELS = get_env("SETUP_AUTO_PULL_MODELS", "1") == "1"
    SETUP_DEFAULT_MODELS = get_env(
        "SETUP_DEFAULT_MODELS", "qwen2.5-coder:14b,gemma3:latest"
    )

    # OpenCode provider (shared server identity; no per-instance key).
    # OPENCODE_BIN is the CLI binary; OPENCODE_WORKSPACE_DIR is the repo
    # used only in the Site-Admin "repo" workspace mode. Agentic runs get
    # a longer ceiling than Ollama generation.
    OPENCODE_BIN = get_env("OPENCODE_BIN", "opencode")
    OPENCODE_WORKSPACE_DIR = get_env("OPENCODE_WORKSPACE_DIR", "")
    # Attached/free-tier OpenCode runs can take ~20 min per manifest on slow
    # hosts. Allow one lint retry inside a 47-minute task ceiling.
    OPENCODE_TIMEOUT = int(get_env("OPENCODE_TIMEOUT", "2700"))
    OPENCODE_SOFT_TIME_LIMIT = int(get_env("OPENCODE_SOFT_TIME_LIMIT", "2760"))
    OPENCODE_TIME_LIMIT = int(get_env("OPENCODE_TIME_LIMIT", "2820"))
    # Read-only agent for sandbox runs. Empty string disables `--agent`
    # (required for OpenCode's free-tier models, which reject it).
    OPENCODE_SANDBOX_AGENT = get_env("OPENCODE_SANDBOX_AGENT", "brainstormer-sandbox")
    # Remote opencode server (worker-wide fallback when the instance config
    # has no endpoint): `opencode run --attach <url>`. Server basic-auth, if
    # any, comes from OPENCODE_SERVER_USERNAME/OPENCODE_SERVER_PASSWORD.
    OPENCODE_SERVER_URL = get_env("OPENCODE_SERVER_URL", "")
    # REQ.153: native worktree execution for BUILD_CODE when workspace=repo
    # and the run is local. Attached runs need an explicitly confirmed shared
    # workspace (RM-004) before opting in via OPENCODE_WORKTREE_ATTACH=1.
    OPENCODE_WORKTREE_ENABLED = get_env("OPENCODE_WORKTREE_ENABLED", "1") == "1"
    OPENCODE_WORKTREE_ATTACH = get_env("OPENCODE_WORKTREE_ATTACH", "0") == "1"
    # Attached runs start from /tmp because the installed CLI (v2.0.x) has
    # no server-directory flag. These two settings are kept for config
    # compatibility but are no longer required; local (non-attached)
    # sandbox runs still use a throwaway temp dir.
    OPENCODE_SANDBOX_ROOT = get_env("OPENCODE_SANDBOX_ROOT", "")
    OPENCODE_SERVER_SANDBOX_ROOT = get_env("OPENCODE_SERVER_SANDBOX_ROOT", "")
    # Build roots (os.pathsep-separated, worker-visible): the only
    # directories BUILD_CODE runs may write into. Defaults to the repo's
    # own `projects/` folder (resolved per process, so host and container
    # views agree); explicit roots add side mounts like /builds.
    OPENCODE_BUILD_ROOTS = get_env(
        "OPENCODE_BUILD_ROOTS",
        os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "projects",
        ),
    )
    # Host-side build roots, parallel to OPENCODE_BUILD_ROOTS (same order):
    # where the containers' write dirs live on the machine users paste
    # commands into. Run instructions `cd` into these so commands work
    # outside containers. Roots without a host twin stay untranslated.
    # Real container env wins; the repo .env fills the rest (load_dotenv
    # does not override), so this ships without recreating containers.
    OPENCODE_SERVER_BUILD_ROOTS = get_env("OPENCODE_SERVER_BUILD_ROOTS", "")

    # App / Slack
    APP_BASE_URL = get_env("APP_BASE_URL", "http://localhost:8000")
    SLACK_BOT_TOKEN = get_env("SLACK_BOT_TOKEN", "")

    # JWT Authentication
    JWT_SECRET_KEY = get_env("JWT_SECRET_KEY", required=True)
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        seconds=int(get_env("JWT_ACCESS_TOKEN_EXPIRES", "900"))
    )
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(
        seconds=int(get_env("JWT_REFRESH_TOKEN_EXPIRES", "604800"))
    )
    JWT_TOKEN_LOCATION = ["headers", "cookies"]
    JWT_COOKIE_SECURE = FLASK_ENV == "production"
    JWT_COOKIE_CSRF_PROTECT = True
    JWT_COOKIE_SAMESITE = "Strict"
    JWT_ACCESS_COOKIE_NAME = "access_token"
    JWT_REFRESH_COOKIE_NAME = "refresh_token"
    JWT_ACCESS_CSRF_COOKIE_NAME = "csrf_access_token"
    JWT_REFRESH_CSRF_COOKIE_NAME = "csrf_refresh_token"

    # Encryption (Fernet)
    FERNET_KEY = get_env("FERNET_KEY", required=True)

    # Celery
    CELERY_BROKER_URL = get_env("CELERY_BROKER_URL", "redis://localhost:6379/0")
    CELERY_RESULT_BACKEND = get_env("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
    CELERY_TASK_SERIALIZER = "json"
    CELERY_RESULT_SERIALIZER = "json"
    CELERY_ACCEPT_CONTENT = ["json"]
    CELERY_TIMEZONE = "UTC"
    CELERY_ENABLE_UTC = True
    CELERY_TASK_ACKS_LATE = True
    CELERY_TASK_REJECT_ON_WORKER_LOST = True
    CELERY_WORKER_PREFETCH_MULTIPLIER = 1
    CELERY_TASK_SOFT_TIME_LIMIT = 120
    CELERY_TASK_TIME_LIMIT = 150
    CELERY_TASK_ROUTES = {
        "app.tasks.ollama_tasks.*": {"queue": "ollama"},
        "app.tasks.maintenance_tasks.*": {"queue": "default"},
    }
    CELERY_BEAT_SCHEDULE = {
        "check-due-prompts": {
            "task": "app.tasks.ollama_tasks.check_due_prompts",
            "schedule": 60.0,
        },
        "beat-heartbeat": {
            "task": "app.tasks.maintenance_tasks.beat_heartbeat",
            "schedule": 60.0,
        },
        "scheduled-site-backup": {
            "task": "app.tasks.maintenance_tasks.scheduled_site_backup",
            "schedule": 86400.0,
        },
    }

    # Backups (Phase 6): daily site export to BACKUP_DIR (a Docker
    # volume in production). No auto-pruning: files accumulate.
    BACKUP_DIR = get_env("BACKUP_DIR", "./backups")

    # LiteLLM proxy (item 10): sidecar for virtual-key isolation. Empty
    # master key disables provisioning; direct litellm-library calls
    # remain the fallback path.
    LITELLM_PROXY_URL = get_env("LITELLM_PROXY_URL", "http://litellm:4000")
    LITELLM_MASTER_KEY = get_env("LITELLM_MASTER_KEY", "")

    # Stripe billing (Phase 12): webhook signing secret authenticates
    # ingress; empty disables the endpoint with a clear error. The API
    # secret key is only needed for the customer portal link.
    STRIPE_WEBHOOK_SECRET = get_env("STRIPE_WEBHOOK_SECRET", "")
    STRIPE_SECRET_KEY = get_env("STRIPE_SECRET_KEY", "")

    # Flutter web root (served at /). Empty disables the Flutter SPA mount.
    FLUTTER_WEB_ROOT = get_env("FLUTTER_WEB_ROOT", "").strip()

    # Email (password reset). SMTP_HOST unset => console logging in dev.
    SMTP_HOST = get_env("SMTP_HOST", None)
    SMTP_PORT = get_env("SMTP_PORT", "587")
    SMTP_USER = get_env("SMTP_USER", None)
    SMTP_PASSWORD = get_env("SMTP_PASSWORD", None)
    SMTP_FROM = get_env("SMTP_FROM", None)
    SMTP_USE_TLS = get_env("SMTP_USE_TLS", "true")
    # Wrong keys are silently ignored and the limiter falls back to
    # in-memory storage, so limits aren't shared across web workers.
    # Default to the app's own REDIS_URL so the host always resolves; the
    # dedicated env var (if set) wins. In-memory fallback keeps requests
    # serving if Redis is briefly unreachable instead of 500ing.
    RATELIMIT_STORAGE_URI = get_env("RATE_LIMIT_STORAGE_URL", REDIS_URL)
    RATELIMIT_DEFAULT = "100 per minute"
    RATELIMIT_HEADERS_ENABLED = True
    RATELIMIT_IN_MEMORY_FALLBACK_ENABLED = True

    # Security
    SESSION_COOKIE_SECURE = FLASK_ENV == "production"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Strict"

    # Self-contained TLS (Phase E/1). Point both vars at a PEM certificate
    # and key mounted read-only into the container; gunicorn then serves
    # HTTPS itself (no host reverse proxy needed). Leaving them empty keeps
    # plain HTTP. When files are present the app also forces HTTPS, sends
    # HSTS, and marks cookies Secure.
    TLS_CERT_FILE = get_env("TLS_CERT_FILE", "")
    TLS_KEY_FILE = get_env("TLS_KEY_FILE", "")
    FORCE_HTTPS = get_env("FORCE_HTTPS", "False") == "True"
    HSTS_MAX_AGE = int(get_env("HSTS_MAX_AGE", "31536000"))
    # Only enable behind a trusted reverse proxy: trusts X-Forwarded-Proto
    # / X-Forwarded-For from the immediate hop.
    TRUST_PROXY_HEADERS = get_env("TRUST_PROXY_HEADERS", "False") == "True"

    # Prompt Encryption
    ENCRYPT_PROMPTS = True

    # Prompt Templates
    PROMPT_TEMPLATES_DIR = "app/prompt_templates"
    # Guideline applied to every stage unless an admin removes it. Keeps
    # unattended runs self-contained (no questions, typed output, verified
    # results) without requiring per-stage configuration.
    DEFAULT_STAGE_GUIDELINES = [
        name.strip()
        for name in get_env("DEFAULT_STAGE_GUIDELINES", "Guide_Autonomous").split(":")
        if name.strip()
    ]


class DevelopmentConfig(Config):
    FLASK_ENV = "development"
    DEBUG = True
    SQLALCHEMY_ECHO = False
    JWT_COOKIE_SECURE = False


class ProductionConfig(Config):
    FLASK_ENV = "production"
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    JWT_COOKIE_SECURE = True


class TestingConfig(Config):
    FLASK_ENV = "testing"
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    REDIS_URL = "redis://localhost:6379/3"
    CELERY_BROKER_URL = "redis://localhost:6379/3"
    CELERY_RESULT_BACKEND = "redis://localhost:6379/3"
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_TASK_EAGER_PROPAGATES = True
    # Auto post-build reviews would run inline in eager tests and need a
    # second model response; individual tests opt in when testing the trigger.
    AUTO_BUILD_REVIEW = False
    # Artefact indexing calls the embedding model; tests opt in explicitly.
    ARTEFACT_EMBEDDING_ENABLED = False
    WTF_CSRF_ENABLED = False
    JWT_COOKIE_SECURE = False
    SQLALCHEMY_ENGINE_OPTIONS = {}
    RATELIMIT_ENABLED = False
    RATELIMIT_STORAGE_URI = "memory://"
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"
    JWT_TOKEN_LOCATION = ["headers"]
    JWT_COOKIE_CSRF_PROTECT = False
    JWT_ACCESS_CSRF_HEADER_NAME = "X-CSRF-TOKEN"
    JWT_REFRESH_CSRF_HEADER_NAME = "X-CSRF-TOKEN"
    # A deployment .env may point at real certs; create_app() treats a
    # cert+key pair as "serve HTTPS", which breaks the HTTP test client
    # (Talisman redirects, login fixtures get a 302 instead of JSON).
    TLS_CERT_FILE = ""
    TLS_KEY_FILE = ""
    FLUTTER_WEB_ROOT = ""


config = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
    "default": DevelopmentConfig,
}
