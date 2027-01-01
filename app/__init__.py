import os

from flask import Flask, jsonify

from .config import Config, config
from .extensions import db, init_extensions, limiter, migrate, talisman

# NOTE: `from .tasks import init_celery` must stay lazy (inside create_app
# below). A top-level import re-triggers this module mid-execution via the
# app.tasks auto-init, causing a circular import that left workers silently
# half-initialized.


def create_app(config_name: str | None = None, init_celery_app: bool = True):
    if config_name is None:
        config_name = os.getenv("FLASK_ENV", "development")

    app = Flask(__name__)

    # Handle both string config names and config classes
    if isinstance(config_name, str):
        app.config.from_object(config[config_name])
    else:
        app.config.from_object(config_name)

    # Self-contained TLS: a readable cert+key pair implies HTTPS. Do this
    # before init_extensions so Talisman and the cookie flags see it.
    tls_cert = (app.config.get("TLS_CERT_FILE") or "").strip()
    tls_key = (app.config.get("TLS_KEY_FILE") or "").strip()
    if tls_cert and tls_key:
        app.config["FORCE_HTTPS"] = True
        app.config["SESSION_COOKIE_SECURE"] = True
        app.config["JWT_COOKIE_SECURE"] = True

    # Trust X-Forwarded-* only when explicitly enabled (direct exposure of
    # a trusting ProxyFix would let clients spoof their own scheme/IP).
    if app.config.get("TRUST_PROXY_HEADERS"):
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    init_extensions(app)

    # Build version for the UI footer (also a freshness signal: if the
    # footer shows an old version, the browser is rendering cached HTML).
    try:
        with open(os.path.join(os.path.dirname(__file__), "..", "VERSION")) as f:
            app.config["VERSION"] = f.read().strip()
    except OSError:
        app.config["VERSION"] = "dev"

    if init_celery_app:
        from .tasks import init_celery

        init_celery(app)

    # Import models so SQLAlchemy knows about them
    from .models import (  # noqa: F401
        Idea,
        IdeaStatusHistory,
        PromptConfig,
        SecondaryActionResult,
        User,
        Vote,
    )
    from .routes.admin import admin_api_bp
    from .routes.auth import bp as auth_bp
    from .routes.backup import bp as backup_bp
    from .routes.billing import bp as billing_bp
    from .routes.health import bp as health_bp
    from .routes.ideas import bp as ideas_bp
    from .routes.instances import bp as instances_bp
    from .routes.invites import bp as invites_bp
    from .routes.messages import bp as messages_bp
    from .routes.notifications import bp as notifications_bp
    from .routes.oauth import bp as oauth_bp
    from .routes.ollama import bp as ollama_bp

    # Register blueprints
    from .routes.prompts import bp as prompts_bp
    from .routes.releases import bp as releases_bp

    flutter_root = (app.config.get("FLUTTER_WEB_ROOT") or "").strip()
    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp, url_prefix="/api/v1")
    app.register_blueprint(ollama_bp, url_prefix="/api/v1")
    app.register_blueprint(notifications_bp, url_prefix="/api/v1")
    app.register_blueprint(prompts_bp, url_prefix="/api/v1")
    app.register_blueprint(ideas_bp, url_prefix="/api/v1")
    app.register_blueprint(messages_bp, url_prefix="/api/v1")
    app.register_blueprint(admin_api_bp, url_prefix="/api/v1")
    app.register_blueprint(instances_bp, url_prefix="/api/v1")
    app.register_blueprint(backup_bp, url_prefix="/api/v1")
    app.register_blueprint(oauth_bp, url_prefix="/api/v1")
    app.register_blueprint(billing_bp, url_prefix="/api/v1")
    app.register_blueprint(releases_bp, url_prefix="/api/v1")
    app.register_blueprint(invites_bp, url_prefix="/api/v1")
    from .routes.setup import setup_bp

    app.register_blueprint(setup_bp, url_prefix="/api/v1")

    if flutter_root:
        flutter_path = os.path.abspath(flutter_root)
        if os.path.isdir(flutter_path):
            from flask import make_response, send_from_directory

            # The Flutter shell must always be revalidated: a cached
            # index.html or flutter_bootstrap.js pins an old engine/build and
            # shows a blank page until the user clears site data.
            no_cache_files = {
                "index.html",
                "flutter_bootstrap.js",
                "flutter_service_worker.js",
                "version.json",
                "manifest.json",
            }
            asset_dirs = ("assets/", "canvaskit/", "icons/")

            def _no_cache(resp):
                resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                resp.headers["Pragma"] = "no-cache"
                resp.headers["Expires"] = "0"
                return resp

            def _index_response():
                return _no_cache(send_from_directory(flutter_path, "index.html"))

            def _is_asset_path(candidate):
                if candidate.startswith(asset_dirs):
                    return True
                return "." in os.path.basename(candidate)

            def _flutter_response(path):
                # Serve real files (assets, canvaskit, flutter.js, etc.)
                candidate = os.path.abspath(os.path.join(flutter_path, path))
                inside_root = candidate == flutter_path or candidate.startswith(
                    flutter_path + os.sep
                )
                if inside_root and os.path.isfile(candidate):
                    resp = make_response(send_from_directory(flutter_path, path))
                    if path in no_cache_files:
                        _no_cache(resp)
                    return resp
                # A missing asset must never be answered with index.html: a
                # 200 text/html for main.dart.js surfaces as "Refused to
                # execute script ... MIME type ('text/html')", i.e. a blank
                # page with a misleading error. Fail loudly instead.
                if _is_asset_path(path):
                    return (
                        jsonify(
                            {
                                "error": "Not Found",
                                "message": f"Flutter asset not found: {path}",
                            }
                        ),
                        404,
                    )
                # SPA fallback for client-side routes (e.g. /ideas).
                return _index_response()

            @app.route("/", defaults={"path": ""})
            @app.route("/<path:path>")
            def serve_flutter(path):
                # Unknown API paths must fail as JSON, never as the SPA
                # shell: a 200 text/html here surfaces in the client as
                # ApiException(200) "HTML page instead of JSON".
                if path == "api" or path.startswith("api/"):
                    return (
                        jsonify(
                            {"error": "Not Found", "message": "Resource not found."}
                        ),
                        404,
                    )
                # Root of SPA: index.html lives at build/web/index.html
                if path == "" or path == "index.html":
                    return _index_response()
                return _flutter_response(path)

    # API error handlers
    @app.errorhandler(404)
    def not_found(_e):
        return jsonify({"error": "Not Found", "message": "Resource not found."}), 404

    @app.errorhandler(500)
    def server_error(_e):
        return (
            jsonify(
                {
                    "error": "Internal Server Error",
                    "message": "An unexpected error occurred.",
                }
            ),
            500,
        )

    # CLI commands
    from .cli import register_cli

    register_cli(app)

    @app.after_request
    def _no_cache_pages(response):
        """The Flutter HTML shell must never be served stale from browser cache.

        A cached index.html pins an old Flutter build and can show a blank
        page; only real Cache-Control headers prevent that.
        """
        ctype = response.headers.get("Content-Type", "")
        if ctype.startswith("text/html"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    return app
