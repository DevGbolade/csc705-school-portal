"""Pages every signed-in user can open: home redirect, account, GPA calculator."""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash

from ..auth import HOME, hash_password, login_required, password_problem
from ..db import execute, query
from ..services import CLASS_BANDS, current_term, grade_scale

bp = Blueprint("main", __name__)


@bp.route("/")
@login_required
def home():
    return redirect(url_for(HOME[g.user["role"]]))


@bp.route("/account")
@login_required
def account():
    return render_template("account.html")


@bp.post("/account/password")
@login_required
def change_password():
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")

    if not check_password_hash(g.user["password_hash"], current):
        flash("Your current password is incorrect.", "error")
    elif new != confirm:
        flash("The new passwords don't match.", "error")
    elif new == current:
        flash("Choose a password different from your current one.", "error")
    elif password_problem(new):
        flash(password_problem(new), "error")
    else:
        was_forced = bool(g.user["must_change_password"])
        execute("UPDATE app_user SET password_hash = ?, must_change_password = 0 WHERE user_id = ?",
                (hash_password(new), g.user["user_id"]))
        flash("Password updated.", "success")
        if was_forced:
            return redirect(url_for("main.home"))
    return redirect(url_for("main.account"))


@bp.route("/gpa-calculator")
@login_required
def gpa_calculator():
    """What-if calculator. Students get their current courses and past record pre-filled."""
    rows, prior = [], {"units": 0, "quality_points": 0}
    term = current_term()
    if g.student and term:
        sid = g.student["student_id"]
        for r in query(
            "SELECT course_code, course_title, credit_units, status, letter "
            "FROM v_result_detail WHERE student_id = ? AND term_id = ? ORDER BY course_code",
            (sid, term["term_id"]),
        ):
            rows.append({
                "code": r["course_code"],
                "title": r["course_title"],
                "units": r["credit_units"],
                "grade": r["letter"] if r["status"] == "published" else "",
                "locked": r["status"] == "published",
            })
        p = query(
            "SELECT COALESCE(SUM(credit_units), 0) AS units, COALESCE(SUM(quality_points), 0) AS qp "
            "FROM v_result_detail WHERE student_id = ? AND status = 'published' AND term_id <> ?",
            (sid, term["term_id"]), one=True)
        prior = {"units": p["units"], "quality_points": p["qp"]}

    if not rows:
        rows = [{"code": "", "title": "", "units": 3, "grade": "", "locked": False} for _ in range(4)]

    scale = grade_scale()
    return render_template(
        "gpa.html", rows=rows, prior=prior, scale=scale,
        points={g_["letter"]: g_["grade_point"] for g_ in scale},
        bands=CLASS_BANDS,
    )
