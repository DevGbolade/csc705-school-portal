"""Login, logout, CSRF protection and role-based access control.

How authorisation works:
  * Every request loads the signed-in user into `g.user` (plus `g.student`
    or `g.lecturer` for their profile).
  * Each blueprint calls `restrict_to(bp, role)`, so a student can never
    open /admin/... and a lecturer can never open /student/...
  * Inside views, ownership is checked too (a lecturer can only grade
    courses assigned to them; a student can only drop their own courses).
"""
import hmac
import re
import secrets
from datetime import datetime, timedelta
from functools import wraps

from flask import (Blueprint, abort, current_app, flash, g, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, query

bp = Blueprint("auth", __name__)

HOME = {"admin": "admin.dashboard", "lecturer": "lecturer.dashboard", "student": "student.dashboard"}

# Compared against when the username doesn't exist, so response time
# doesn't reveal which usernames are real.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


# ---------------------------------------------------------------- helpers

def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def hash_password(password):
    return generate_password_hash(password)


def password_problem(password):
    """Return a message if the password is too weak, else None."""
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain at least one letter and one number."
    return None


ROLE_AREAS = {"admin": "/admin", "lecturer": "/lecturer", "student": "/student"}


def _safe_next(target, role=None):
    """Only follow a local `next` link that this role is allowed to open."""
    if not (target and target.startswith("/") and not target.startswith("//") and "\\" not in target):
        return False
    for area_role, prefix in ROLE_AREAS.items():
        if target.startswith(prefix) and role != area_role:
            return False  # e.g. an admin signing in from a lecturer link goes to their own home
    return True


def _login_redirect():
    return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return _login_redirect()
        return view(*args, **kwargs)
    return wrapped


def restrict_to(blueprint, *roles):
    """Guard every route in a blueprint: signed in AND one of `roles`."""
    @blueprint.before_request
    def _guard():
        if g.user is None:
            return _login_redirect()
        if g.user["role"] not in roles:
            abort(403)


# ------------------------------------------------------------- app hooks

def init_app(app):
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def load_user():
        g.user = g.student = g.lecturer = None
        user_id = session.get("user_id")
        if user_id is None:
            return
        user = query("SELECT * FROM app_user WHERE user_id = ? AND is_active = 1", (user_id,), one=True)
        if user is None:  # deleted or disabled while signed in
            session.clear()
            return
        g.user = user
        if user["role"] == "student":
            g.student = query(
                """SELECT s.*, d.name AS department_name, d.code AS department_code
                   FROM student s JOIN department d ON d.department_id = s.department_id
                   WHERE s.student_id = ?""", (user["student_id"],), one=True)
        elif user["role"] == "lecturer":
            g.lecturer = query(
                """SELECT l.*, d.name AS department_name, d.code AS department_code
                   FROM lecturer l JOIN department d ON d.department_id = l.department_id
                   WHERE l.lecturer_id = ?""", (user["lecturer_id"],), one=True)

    @app.before_request
    def check_csrf():
        """Every POST must carry the token from this user's session."""
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            expected = session.get("_csrf")
            sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token", "")
            if not expected or not hmac.compare_digest(expected, sent):
                abort(400, description="Your session expired or the form was out of date. "
                                       "Refresh the page and try again.")

    @app.before_request
    def require_password_change():
        """Accounts created or reset by an admin must pick their own password first."""
        if g.user and g.user["must_change_password"]:
            if request.endpoint not in {"main.account", "main.change_password", "auth.logout", "static"}:
                if request.method == "GET":
                    flash("Choose a new password to finish setting up your account.", "warning")
                return redirect(url_for("main.account"))


# ----------------------------------------------------------------- routes

@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("main.home"))

    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = query("SELECT * FROM app_user WHERE username = ?", (username,), one=True)
        now = datetime.now()
        error = None

        if user and user["locked_until"] and datetime.fromisoformat(user["locked_until"]) > now:
            minutes = max(1, int((datetime.fromisoformat(user["locked_until"]) - now).total_seconds() // 60) + 1)
            error = f"Too many failed attempts. Try again in {minutes} minute{'s' if minutes > 1 else ''}."
        elif user is None:
            check_password_hash(_DUMMY_HASH, password)
            error = "Incorrect login ID or password."
        elif not check_password_hash(user["password_hash"], password):
            error = _record_failure(user)
        elif not user["is_active"]:
            error = "This account has been disabled. Contact the registry."

        if error is None:
            db = get_db()
            db.execute(
                "UPDATE app_user SET failed_logins = 0, locked_until = NULL, "
                "last_login_at = datetime('now', 'localtime') WHERE user_id = ?",
                (user["user_id"],))
            db.commit()
            session.clear()  # new session on login (prevents session fixation)
            session.permanent = True
            session["user_id"] = user["user_id"]
            target = request.args.get("next", "")
            return redirect(target if _safe_next(target, user["role"]) else url_for("main.home"))

        flash(error, "error")

    return render_template("auth/login.html", username=username)


def _record_failure(user):
    cfg = current_app.config
    failures = user["failed_logins"] + 1
    locked_until = None
    message = "Incorrect login ID or password."
    if failures >= cfg["MAX_FAILED_LOGINS"]:
        locked_until = (datetime.now() + timedelta(minutes=cfg["LOCKOUT_MINUTES"])).isoformat(sep=" ", timespec="seconds")
        failures = 0
        message = f"Too many failed attempts. The account is locked for {cfg['LOCKOUT_MINUTES']} minutes."
    db = get_db()
    db.execute("UPDATE app_user SET failed_logins = ?, locked_until = ? WHERE user_id = ?",
               (failures, locked_until, user["user_id"]))
    db.commit()
    return message


@bp.post("/logout")
def logout():
    session.clear()
    flash("You've been signed out.", "info")
    return redirect(url_for("auth.login"))
