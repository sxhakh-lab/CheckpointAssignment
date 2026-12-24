from pathlib import Path

from flask import Flask, abort, request, send_from_directory
from werkzeug.utils import safe_join

from .auth import register_auth
from .catalog import Catalog
from .config import Config
from .errors import register_error_handlers
from .evaluation_cache import EvaluationCache
from .logs import configure_logging, register_request_logging
from .dal.repository import Repository
from .routes import evaluate, flags, settings
from .services.api_keys import ApiKeyService
from .services.evaluation import EvaluationService
from .services.flags import FlagService

STATIC_DIR = Path(__file__).parent / "static"  # the React build, copied in by Docker
ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]


def create_app(config: Config | None = None, static_dir: Path = STATIC_DIR) -> Flask:
    config = config or Config.from_env()
    configure_logging(config.log_level)

    app = Flask(__name__, static_folder=None)
    app.json.sort_keys = False
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024

    repository = Repository(config)
    catalog = Catalog(repository, config.eval_cache_ttl_seconds)
    app.extensions["catalog"] = catalog
    app.extensions["flags"] = FlagService(repository, catalog)
    app.extensions["evaluation"] = EvaluationService(
        EvaluationCache(repository, config.eval_cache_ttl_seconds))

    register_request_logging(app)
    register_error_handlers(app)
    register_auth(app, config, ApiKeyService(repository))
    app.register_blueprint(flags.bp)
    app.register_blueprint(evaluate.bp)
    app.register_blueprint(settings.bp)

    @app.after_request
    def disable_caching(response):
        if request.path.startswith(("/api/", "/auth/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.route("/api", defaults={"path": ""}, methods=ALL_METHODS)
    @app.route("/api/<path:path>", methods=ALL_METHODS)
    def unknown_api_path(path):
        abort(404, "This API path does not exist.")

    @app.get("/", defaults={"path": "index.html"})
    @app.get("/<path:path>")
    def frontend(path):
        """Serve the React build; unknown paths get index.html for client-side routes."""
        file = safe_join(str(static_dir), path)
        if file is None or (path.startswith("assets/") and not Path(file).is_file()):
            abort(404)
        return send_from_directory(static_dir, path if Path(file).is_file() else "index.html")

    return app
