"""Student area: dashboard, course registration, results and transcript."""
import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import restrict_to
from ..db import execute, friendly_error, query
from ..services import current_term, grade_scale, public_result, standing, student_cgpa, student_terms

bp = Blueprint("student", __name__, url_prefix="/student")
restrict_to(bp, "student")


def _current_courses(student_id, term):
    if not term:
        return []
    rows = query(
        "SELECT * FROM v_result_detail WHERE student_id = ? AND term_id = ? ORDER BY course_code",
        (student_id, term["term_id"]))
    return [public_result(r) for r in rows]


@bp.route("/")
def dashboard():
    sid = g.student["student_id"]
    term = current_term()
    summary = student_cgpa(sid)
    terms = student_terms(sid)
    graded_terms = [t for t in terms if t["gpa"] is not None]
    courses = _current_courses(sid, term)
    published = query(
        "SELECT COUNT(*) AS total, COALESCE(SUM(grade_point > 0), 0) AS passed "
        "FROM v_result_detail WHERE student_id = ? AND status = 'published'", (sid,), one=True)
    recent = [public_result(r) for r in query(
        "SELECT * FROM v_result_detail WHERE student_id = ? AND status = 'published' "
        "ORDER BY published_at DESC, course_code LIMIT 5", (sid,))]
    promotion = None
    if term:
        promotion = query("SELECT * FROM level_change WHERE student_id = ? AND session_id = ? AND reason = 'promoted'",
                          (sid, term["session_id"]), one=True)
    return render_template(
        "student/dashboard.html", promotion=promotion,
        term=term, summary=summary, standing=standing(summary["cgpa"]),
        terms=graded_terms, latest=graded_terms[-1] if graded_terms else None,
        courses=courses, units_now=sum(c["credit_units"] for c in courses),
        published=published, recent=recent,
    )


@bp.route("/registration")
def registration():
    sid = g.student["student_id"]
    term = current_term()
    registered = _current_courses(sid, term)
    available = []
    if term:
        available = query(
            """SELECT c.*, d.code AS dept_code,
                      COALESCE(l.title || ' ', '') || l.full_name AS lecturer_name,
                      (SELECT COUNT(*) FROM registration r
                        WHERE r.course_id = c.course_id AND r.term_id = :term) AS enrolled
               FROM course c
               JOIN department d    ON d.department_id = c.department_id
               LEFT JOIN lecturer l ON l.lecturer_id = c.lecturer_id
               WHERE c.course_id NOT IN (SELECT course_id FROM registration
                                          WHERE student_id = :sid AND term_id = :term)
               ORDER BY (c.department_id = :dept) DESC, c.course_code""",
            {"term": term["term_id"], "sid": sid, "dept": g.student["department_id"]})
    units = sum(c["credit_units"] for c in registered)
    return render_template("student/registration.html", term=term, registered=registered,
                           available=available, units=units)


@bp.post("/registration")
def register():
    term = current_term()
    if not term or not term["registration_open"]:
        flash("Course registration is closed for this term.", "error")
        return redirect(url_for(".registration"))
    course = query("SELECT * FROM course WHERE course_id = ?",
                   (request.form.get("course_id", type=int),), one=True)
    if course is None:
        abort(404)
    try:
        execute("INSERT INTO registration (student_id, course_id, term_id) VALUES (?, ?, ?)",
                (g.student["student_id"], course["course_id"], term["term_id"]))
        flash(f"Registered for {course['course_code']} · {course['course_title']}.", "success")
    except sqlite3.IntegrityError as exc:
        flash(friendly_error(exc), "error")
    return redirect(url_for(".registration"))


@bp.post("/registration/<int:registration_id>/drop")
def drop(registration_id):
    reg = query(
        """SELECT r.registration_id, c.course_code, t.is_current, t.registration_open
           FROM registration r
           JOIN course c ON c.course_id = r.course_id
           JOIN term t   ON t.term_id = r.term_id
           WHERE r.registration_id = ? AND r.student_id = ?""",
        (registration_id, g.student["student_id"]), one=True)
    if reg is None:  # not theirs, or doesn't exist
        abort(404)
    if not (reg["is_current"] and reg["registration_open"]):
        flash("Courses can only be dropped while registration is open for the current term.", "error")
    else:
        try:
            execute("DELETE FROM registration WHERE registration_id = ?", (registration_id,))
            flash(f"Dropped {reg['course_code']}.", "success")
        except sqlite3.IntegrityError as exc:
            flash(friendly_error(exc), "error")
    return redirect(url_for(".registration"))


@bp.route("/results")
def results():
    sid = g.student["student_id"]
    summary = student_cgpa(sid)
    terms = student_terms(sid)
    return render_template("student/results.html", terms=list(reversed(terms)), summary=summary,
                           standing=standing(summary["cgpa"]), scale=grade_scale())
