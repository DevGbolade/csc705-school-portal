"""UniPortal — a university portal built with Flask and SQLite."""
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, render_template


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    instance = Path(app.instance_path)
    instance.mkdir(parents=True, exist_ok=True)

    app.config.from_mapping(
        APP_NAME="UniPortal",
        SCHOOL_NAME=os.environ.get("SCHOOL_NAME", "Crestview University"),
        DATABASE=str(instance / "portal.db"),
        DEMO_MODE=os.environ.get("DEMO_MODE", "1") == "1",
        AUTO_SEED=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_FAILED_LOGINS=5,
        LOCKOUT_MINUTES=5,
    )
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or _secret_key(instance)
    if test_config:
        app.config.update(test_config)

    from . import auth, db, ui

    db.init_app(app)
    auth.init_app(app)
    ui.init_app(app)

    from .views import admin, lecturer, main, student

    for blueprint in (auth.bp, main.bp, student.bp, lecturer.bp, admin.bp):
        app.register_blueprint(blueprint)

    def error_page(code, title, message):
        return render_template("error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def bad_request(e):
        return error_page(400, "That request didn't go through", e.description)

    @app.errorhandler(403)
    def forbidden(_e):
        return error_page(403, "You don't have access to this page",
                          "Your account role doesn't allow this. If you think that's a mistake, contact the registry.")

    @app.errorhandler(404)
    def not_found(_e):
        return error_page(404, "Page not found",
                          "The page you're looking for doesn't exist or has moved.")

    return app


def _secret_key(instance):
    """Keep one random key on disk so logins survive a server restart."""
    path = instance / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()
