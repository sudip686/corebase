"""CoreBase POC server: Flask API + static web app + in-process job runner (ADR-017)."""
from __future__ import annotations

import logging
import os
import secrets

from flask import Flask, g, jsonify, send_from_directory

from .db import Database, Session
from .errors import ApiError

VERSION = os.environ.get("APP_VERSION", "0.1.0-poc")
WEB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "web"))


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    is_pg = os.environ.get("DATABASE_URL", "").startswith("postgres")
    app.config.update(
        DATABASE_URL=os.environ.get("DATABASE_URL", "sqlite:///data/corebase.db"),
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        TOKEN_TTL_SECONDS=int(os.environ.get("TOKEN_TTL_SECONDS", 12 * 3600)),
        ADMIN_EMAIL=os.environ.get("ADMIN_EMAIL") or ("" if is_pg else "admin@corebase.local"),
        ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD") or ("" if is_pg else "ChangeMe123!"),  # local SQLite default only
        ADMIN_NAME=os.environ.get("ADMIN_NAME", "Admin"),
        DEMO_DATA=os.environ.get("DEMO_DATA", "true").lower() == "true",
        RUN_JOBS=os.environ.get("RUN_JOBS", "true").lower() == "true",
        EXPORT_TTL_DAYS=int(os.environ.get("EXPORT_TTL_DAYS", 3)),
        MAX_UPLOAD_MB=int(os.environ.get("MAX_UPLOAD_MB", 20)),
        BUILD=os.environ.get("RENDER_GIT_COMMIT", "local")[:9],
    )
    if test_config:
        app.config.update(test_config)
    app.config["MAX_CONTENT_LENGTH"] = app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    if app.config["DATABASE_URL"].startswith("postgres://"):
        app.config["DATABASE_URL"] = app.config["DATABASE_URL"].replace("postgres://", "postgresql://", 1)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    db = Database(app.config["DATABASE_URL"])
    db.init_schema()
    app.extensions["db"] = db

    from .seed import seed
    s = Session(db)
    try:
        seed(s, app.config)
        s.commit()
    finally:
        s.close()

    # ---- per-request transaction -------------------------------------
    @app.before_request
    def _open():
        g.db = Session(db)

    @app.after_request
    def _commit(resp):
        sess = g.pop("db", None)
        if sess is not None:
            if resp.status_code < 400:
                sess.commit()
            else:
                sess.rollback()
            sess.close()
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return resp

    @app.teardown_request
    def _close(exc):
        sess = g.pop("db", None)
        if sess is not None:
            sess.rollback()
            sess.close()

    @app.errorhandler(ApiError)
    def _api_error(e: ApiError):
        return e.response()

    import sqlite3
    _integrity: tuple = (sqlite3.IntegrityError,)
    try:
        import psycopg
        _integrity += (psycopg.errors.IntegrityError,)
    except Exception:  # noqa: BLE001 - psycopg optional locally
        pass

    @app.errorhandler(_integrity[0])
    def _integrity_error(_e):
        return ApiError(409, "CONFLICT", "That name or number is already in use. Choose another and try again.").response()

    for extra in _integrity[1:]:
        app.register_error_handler(extra, _integrity_error)

    @app.errorhandler(413)
    def _too_large(_e):
        return ApiError(413, "TOO_LARGE", f"File is larger than {app.config['MAX_UPLOAD_MB']} MB.").response()

    @app.errorhandler(404)
    def _not_found(_e):
        return ApiError(404, "NOT_FOUND", "Not found.").response()

    from werkzeug.exceptions import HTTPException

    @app.errorhandler(HTTPException)
    def _http_error(e):   # C16: every HTTP error is problem+json (405, 400 …), not a Werkzeug HTML page
        return ApiError(e.code or 500, (e.name or "ERROR").upper().replace(" ", "_"), e.description or e.name).response()

    # ---- API blueprints ---------------------------------------------
    from .api import ai_api, auth, config_api, coordinates, export_templates, groups, holes, jobs_api, posts, projects, reports, rows, sampling, striplog, users
    for bp in (ai_api.bp, auth.bp, users.bp, projects.bp, config_api.bp, holes.bp, rows.bp, jobs_api.bp, posts.bp, export_templates.bp, coordinates.bp, striplog.bp, sampling.bp, reports.bp, groups.bp):
        app.register_blueprint(bp, url_prefix="/api")

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok", version=VERSION, build=app.config["BUILD"])

    @app.get("/api/version")
    def version():
        return jsonify(version=VERSION, build=app.config["BUILD"])

    # ---- static web app (hash-routed SPA) ----------------------------
    @app.get("/")
    def index():
        return send_from_directory(WEB_DIR, "index.html")

    @app.get("/<path:path>")
    def static_files(path: str):
        if path.startswith("api/"):
            raise ApiError(404, "NOT_FOUND", "Not found.")
        return send_from_directory(WEB_DIR, path)

    if app.config["RUN_JOBS"]:
        from .jobs import start_runner
        start_runner(app)

    return app
