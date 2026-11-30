"""Admin area: overview, records management, accounts, terms, database tools."""
import re
import sqlite3
import time
from datetime import date

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, url_for)

from ..auth import hash_password, password_problem, restrict_to
from ..db import connect, execute, friendly_error, get_db, query
from ..services import (PROMOTION_REASONS, current_term, previous_session, promote_levels,
                        promotion_summary, undo_promotion)

bp = Blueprint("admin", __name__, url_prefix="/admin")
restrict_to(bp, "admin")

TITLES = ["Dr.", "Prof.", "Mr.", "Mrs.", "Ms."]
LEVELS = [100, 200, 300, 400, 500, 600, 700, 800]


# ---------------------------------------------------------------- helpers

def _form(*fields):
    return {f: (request.form.get(f) or "").strip() for f in fields}


def _require(data, *fields):
    missing = [f.replace("_", " ") for f in fields if not data.get(f)]
    if missing:
        flash(f"Please fill in: {', '.join(missing)}.", "error")
        return False
    return True


def _write(sql, args, success):
    try:
        execute(sql, args)
    except sqlite3.IntegrityError as exc:
        flash(friendly_error(exc), "error")
        return False
    flash(success, "success")
    return True


def _departments():
    return query("SELECT * FROM department ORDER BY name")


def _lecturers():
    return query("SELECT lecturer_id, title, full_name, staff_no FROM lecturer ORDER BY full_name")


# --------------------------------------------------------------- overview

@bp.route("/")
def dashboard():
    term = current_term()
    counts = query(
        """SELECT (SELECT COUNT(*) FROM student)    AS students,
                  (SELECT COUNT(*) FROM lecturer)   AS lecturers,
                  (SELECT COUNT(*) FROM course)     AS courses,
                  (SELECT COUNT(*) FROM department) AS departments""", one=True)
    term_stats, distribution = None, []
    if term:
        term_stats = query(
            """SELECT COUNT(r.registration_id)                          AS registrations,
                      COUNT(DISTINCT r.student_id)                      AS active_students,
                      COUNT(res.result_id)                              AS scored,
                      COUNT(CASE WHEN res.status = 'published' THEN 1 END) AS published
               FROM registration r
               LEFT JOIN result res ON res.registration_id = r.registration_id
               WHERE r.term_id = ?""", (term["term_id"],), one=True)
        distribution = query(
            """SELECT g.letter, COUNT(v.result_id) AS count
               FROM grade_scale g
               LEFT JOIN v_result_detail v
                      ON v.letter = g.letter AND v.status = 'published' AND v.term_id = ?
               GROUP BY g.letter ORDER BY g.min_score DESC""", (term["term_id"],))
    by_dept = query(
        """SELECT d.name, d.code, COUNT(s.student_id) AS students
           FROM department d LEFT JOIN student s ON s.department_id = d.department_id
           GROUP BY d.department_id ORDER BY students DESC, d.name""")
    top = query("""SELECT v.*, d.code AS dept_code FROM v_student_cgpa v
                   JOIN department d ON d.department_id = v.department_id
                   WHERE cgpa IS NOT NULL ORDER BY cgpa DESC, units DESC LIMIT 5""")
    corrections = query(
        """SELECT a.*, s.full_name, c.course_code,
                  COALESCE(l.title || ' ', '') || l.full_name AS changed_by_name
           FROM result_audit a
           JOIN result res     ON res.result_id = a.result_id
           JOIN registration r ON r.registration_id = res.registration_id
           JOIN student s      ON s.student_id = r.student_id
           JOIN course c       ON c.course_id = r.course_id
           LEFT JOIN lecturer l ON l.lecturer_id = a.changed_by
           ORDER BY a.changed_at DESC, a.audit_id DESC LIMIT 5""")
    return render_template("admin/dashboard.html", term=term, counts=counts, term_stats=term_stats,
                           distribution=distribution, by_dept=by_dept, top=top, corrections=corrections)


# ------------------------------------------------------------ departments

@bp.route("/departments")
def departments():
    rows = query(
        """SELECT d.*,
                  (SELECT COUNT(*) FROM student s  WHERE s.department_id = d.department_id) AS students,
                  (SELECT COUNT(*) FROM lecturer l WHERE l.department_id = d.department_id) AS lecturers,
                  (SELECT COUNT(*) FROM course c   WHERE c.department_id = d.department_id) AS courses
           FROM department d ORDER BY d.name""")
    return render_template("admin/departments.html", rows=rows)


def _final_level(d):
    return int(d["final_level"]) if d.get("final_level") in ("400", "500", "600") else 400


@bp.post("/departments")
def create_department():
    d = _form("name", "code", "office_location", "final_level")
    if _require(d, "name", "code"):
        _write("INSERT INTO department (name, code, office_location, final_level) VALUES (?, ?, ?, ?)",
               (d["name"], d["code"].upper(), d["office_location"] or None, _final_level(d)),
               f"Added the {d['name']} department.")
    return redirect(url_for(".departments"))


@bp.post("/departments/<int:department_id>")
def update_department(department_id):
    d = _form("name", "code", "office_location", "final_level")
    if _require(d, "name", "code"):
        _write("UPDATE department SET name = ?, code = ?, office_location = ?, final_level = ? "
               "WHERE department_id = ?",
               (d["name"], d["code"].upper(), d["office_location"] or None, _final_level(d), department_id),
               f"Updated {d['name']}.")
    return redirect(url_for(".departments"))


@bp.post("/departments/<int:department_id>/delete")
def delete_department(department_id):
    try:
        execute("DELETE FROM department WHERE department_id = ?", (department_id,))
        flash("Department removed.", "success")
    except sqlite3.IntegrityError:
        flash("This department still has students, lecturers or courses. Move or remove them first.", "error")
    return redirect(url_for(".departments"))


# --------------------------------------------------------------- students

@bp.route("/students")
def students():
    q = request.args.get("q", "").strip()
    dept = request.args.get("department", type=int)
    sql = """SELECT s.*, d.code AS dept_code, d.name AS dept_name, v.cgpa, v.units,
                    u.user_id, u.is_active, u.last_login_at, u.must_change_password
             FROM student s
             JOIN department d       ON d.department_id = s.department_id
             JOIN v_student_cgpa v   ON v.student_id = s.student_id
             LEFT JOIN app_user u    ON u.student_id = s.student_id
             WHERE 1 = 1"""
    args = []
    if q:
        sql += " AND (s.full_name LIKE ? OR s.matric_number LIKE ? OR s.email LIKE ?)"
        args += [f"%{q}%"] * 3
    if dept:
        sql += " AND s.department_id = ?"
        args.append(dept)
    rows = query(sql + " ORDER BY s.full_name", args)
    return render_template("admin/students.html", rows=rows, departments=_departments(),
                           levels=LEVELS, q=q, dept=dept)


@bp.post("/students")
def create_student():
    d = _form("matric_number", "full_name", "email", "level", "department_id", "password")
    if not _require(d, "matric_number", "full_name", "department_id", "password"):
        return redirect(url_for(".students"))
    problem = password_problem(d["password"])
    if problem:
        flash(problem, "error")
        return redirect(url_for(".students"))
    db = get_db()
    try:
        with db:  # student + login account succeed or fail together
            cur = db.execute(
                "INSERT INTO student (matric_number, full_name, email, level, department_id) VALUES (?, ?, ?, ?, ?)",
                (d["matric_number"].upper(), d["full_name"], d["email"] or None, int(d["level"] or 100),
                 int(d["department_id"])))
            db.execute(
                "INSERT INTO app_user (username, password_hash, role, student_id, must_change_password) "
                "VALUES (?, ?, 'student', ?, 1)",
                (d["matric_number"].upper(), hash_password(d["password"]), cur.lastrowid))
        flash(f"Added {d['full_name']}. They'll choose a new password when they first sign in.", "success")
    except sqlite3.IntegrityError as exc:
        flash(friendly_error(exc), "error")
    return redirect(url_for(".students"))


@bp.post("/students/<int:student_id>")
def update_student(student_id):
    d = _form("matric_number", "full_name", "email", "level", "department_id")
    if _require(d, "matric_number", "full_name", "department_id"):
        db = get_db()
        try:
            with db:
                db.execute(
                    "UPDATE student SET matric_number = ?, full_name = ?, email = ?, level = ?, department_id = ? "
                    "WHERE student_id = ?",
                    (d["matric_number"].upper(), d["full_name"], d["email"] or None, int(d["level"] or 100),
                     int(d["department_id"]), student_id))
                db.execute("UPDATE app_user SET username = ? WHERE student_id = ?",
                           (d["matric_number"].upper(), student_id))
            flash(f"Updated {d['full_name']}.", "success")
        except sqlite3.IntegrityError as exc:
            flash(friendly_error(exc), "error")
    return redirect(url_for(".students"))


@bp.post("/students/<int:student_id>/delete")
def delete_student(student_id):
    published = query(
        "SELECT COUNT(*) AS n FROM v_result_detail WHERE student_id = ? AND status = 'published'",
        (student_id,), one=True)["n"]
    if published:
        flash(f"This student has {published} published result{'s' if published > 1 else ''}, which must be kept. "
              "Disable their account instead.", "error")
    else:
        _write("DELETE FROM student WHERE student_id = ?", (student_id,), "Student removed.")
    return redirect(url_for(".students"))


# -------------------------------------------------------------- lecturers

@bp.route("/lecturers")
def lecturers():
    q = request.args.get("q", "").strip()
    sql = """SELECT l.*, d.code AS dept_code, u.user_id, u.is_active, u.last_login_at, u.must_change_password,
                    (SELECT GROUP_CONCAT(course_code, ', ') FROM
                        (SELECT course_code FROM course c WHERE c.lecturer_id = l.lecturer_id ORDER BY course_code)
                    ) AS course_codes
             FROM lecturer l
             JOIN department d    ON d.department_id = l.department_id
             LEFT JOIN app_user u ON u.lecturer_id = l.lecturer_id"""
    args = []
    if q:
        sql += " WHERE l.full_name LIKE ? OR l.staff_no LIKE ? OR l.email LIKE ?"
        args = [f"%{q}%"] * 3
    rows = query(sql + " ORDER BY l.full_name", args)
    return render_template("admin/lecturers.html", rows=rows, departments=_departments(),
                           titles=TITLES, q=q)


@bp.post("/lecturers")
def create_lecturer():
    d = _form("staff_no", "title", "full_name", "email", "department_id", "password")
    if not _require(d, "staff_no", "full_name", "email", "department_id", "password"):
        return redirect(url_for(".lecturers"))
    problem = password_problem(d["password"])
    if problem:
        flash(problem, "error")
        return redirect(url_for(".lecturers"))
    db = get_db()
    try:
        with db:
            cur = db.execute(
                "INSERT INTO lecturer (staff_no, title, full_name, email, department_id) VALUES (?, ?, ?, ?, ?)",
                (d["staff_no"].upper(), d["title"] or None, d["full_name"], d["email"], int(d["department_id"])))
            db.execute(
                "INSERT INTO app_user (username, password_hash, role, lecturer_id, must_change_password) "
                "VALUES (?, ?, 'lecturer', ?, 1)",
                (d["staff_no"].upper(), hash_password(d["password"]), cur.lastrowid))
        flash(f"Added {d['title']} {d['full_name']}.".replace("  ", " "), "success")
    except sqlite3.IntegrityError as exc:
        flash(friendly_error(exc), "error")
    return redirect(url_for(".lecturers"))


@bp.post("/lecturers/<int:lecturer_id>")
def update_lecturer(lecturer_id):
    d = _form("staff_no", "title", "full_name", "email", "department_id")
    if _require(d, "staff_no", "full_name", "email", "department_id"):
        db = get_db()
        try:
            with db:
                db.execute(
                    "UPDATE lecturer SET staff_no = ?, title = ?, full_name = ?, email = ?, department_id = ? "
                    "WHERE lecturer_id = ?",
                    (d["staff_no"].upper(), d["title"] or None, d["full_name"], d["email"],
                     int(d["department_id"]), lecturer_id))
                db.execute("UPDATE app_user SET username = ? WHERE lecturer_id = ?",
                           (d["staff_no"].upper(), lecturer_id))
            flash(f"Updated {d['full_name']}.", "success")
        except sqlite3.IntegrityError as exc:
            flash(friendly_error(exc), "error")
    return redirect(url_for(".lecturers"))


@bp.post("/lecturers/<int:lecturer_id>/delete")
def delete_lecturer(lecturer_id):
    _write("DELETE FROM lecturer WHERE lecturer_id = ?", (lecturer_id,),
           "Lecturer removed. Their courses are now unassigned.")
    return redirect(url_for(".lecturers"))


# ---------------------------------------------------------------- accounts

def _back():
    return redirect(url_for(".lecturers" if request.form.get("back") == "lecturers" else ".students"))


@bp.post("/users/<int:user_id>/reset-password")
def reset_password(user_id):
    password = request.form.get("password", "")
    problem = password_problem(password)
    if problem:
        flash(problem, "error")
    else:
        execute("UPDATE app_user SET password_hash = ?, must_change_password = 1, failed_logins = 0, "
                "locked_until = NULL WHERE user_id = ? AND role <> 'admin'", (hash_password(password), user_id))
        flash("Temporary password set. The user must change it at next sign-in.", "success")
    return _back()


@bp.post("/users/<int:user_id>/toggle")
def toggle_user(user_id):
    user = query("SELECT * FROM app_user WHERE user_id = ?", (user_id,), one=True)
    if user is None:
        abort(404)
    if user["user_id"] == g.user["user_id"] or user["role"] == "admin":
        flash("Admin accounts can't be disabled here.", "error")
    else:
        execute("UPDATE app_user SET is_active = 1 - is_active WHERE user_id = ?", (user_id,))
        flash("Account " + ("disabled." if user["is_active"] else "enabled."), "success")
    return _back()


# ----------------------------------------------------------------- courses

@bp.route("/courses")
def courses():
    term = current_term()
    rows = query(
        """SELECT c.*, d.code AS dept_code, l.title, l.full_name AS lecturer_full_name,
                  (SELECT COUNT(*) FROM registration r WHERE r.course_id = c.course_id AND r.term_id = ?) AS enrolled,
                  (SELECT COUNT(*) FROM registration r WHERE r.course_id = c.course_id) AS all_time
           FROM course c
           JOIN department d    ON d.department_id = c.department_id
           LEFT JOIN lecturer l ON l.lecturer_id = c.lecturer_id
           ORDER BY c.course_code""", (term["term_id"] if term else 0,))
    return render_template("admin/courses.html", rows=rows, departments=_departments(),
                           lecturers=_lecturers(), term=term)


def _course_args(d):
    units = int(d["credit_units"]) if d["credit_units"].isdigit() else 0
    return (d["course_code"].upper(), d["course_title"], units, int(d["department_id"]),
            int(d["lecturer_id"]) if d["lecturer_id"] else None)


@bp.post("/courses")
def create_course():
    d = _form("course_code", "course_title", "credit_units", "department_id", "lecturer_id")
    if _require(d, "course_code", "course_title", "credit_units", "department_id"):
        _write("INSERT INTO course (course_code, course_title, credit_units, department_id, lecturer_id) "
               "VALUES (?, ?, ?, ?, ?)", _course_args(d), f"Added {d['course_code'].upper()}.")
    return redirect(url_for(".courses"))


@bp.post("/courses/<int:course_id>")
def update_course(course_id):
    d = _form("course_code", "course_title", "credit_units", "department_id", "lecturer_id")
    if _require(d, "course_code", "course_title", "credit_units", "department_id"):
        _write("UPDATE course SET course_code = ?, course_title = ?, credit_units = ?, department_id = ?, "
               "lecturer_id = ? WHERE course_id = ?", _course_args(d) + (course_id,),
               f"Updated {d['course_code'].upper()}.")
    return redirect(url_for(".courses"))


@bp.post("/courses/<int:course_id>/delete")
def delete_course(course_id):
    try:
        execute("DELETE FROM course WHERE course_id = ?", (course_id,))
        flash("Course removed.", "success")
    except sqlite3.IntegrityError:
        flash("Students have registered for this course, so it can't be removed.", "error")
    return redirect(url_for(".courses"))


# -------------------------------------------------------- sessions & terms

def _session_problem(name, start, end, exclude_id=0):
    """Return a message if the session details are invalid, else None."""
    m = re.fullmatch(r"(\d{4})/(\d{4})", name or "")
    if not m or int(m.group(2)) != int(m.group(1)) + 1:
        return "Session name must look like 2027/2028 (two consecutive years)."
    try:
        starts, ends = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError:
        return "Enter a valid start date and end date."
    if ends <= starts:
        return "A session must end after it starts."
    clash = query("SELECT name FROM academic_session WHERE start_date <= ? AND end_date >= ? AND session_id <> ?",
                  (end, start, exclude_id), one=True)
    if clash:
        return f"Those dates overlap the {clash['name']} session."
    return None


@bp.route("/terms")
def terms():
    today = date.today().isoformat()
    sessions = [dict(s) for s in query("SELECT * FROM academic_session ORDER BY name DESC")]
    rows = query(
        """SELECT t.*,
                  (SELECT COUNT(*) FROM registration r WHERE r.term_id = t.term_id) AS registrations,
                  (SELECT COUNT(*) FROM registration r JOIN result res ON res.registration_id = r.registration_id
                    WHERE r.term_id = t.term_id AND res.status = 'published') AS published
           FROM v_term t ORDER BY t.semester""")
    by_session = {}
    for t in rows:
        by_session.setdefault(t["session_id"], []).append(t)
    decisions = {}
    for row in query(
            """SELECT lc.*, st.full_name, st.matric_number FROM level_change lc
               JOIN student st ON st.student_id = lc.student_id
               ORDER BY lc.reason = 'promoted' DESC, lc.reason, st.full_name"""):
        decisions.setdefault(row["session_id"], []).append(row)
    for s in sessions:
        s["decisions"] = decisions.get(s["session_id"], [])
        s["promoted"] = sum(1 for r in s["decisions"] if r["reason"] == "promoted")
        s["held"] = len(s["decisions"]) - s["promoted"]
        s["has_previous"] = previous_session(s["session_id"]) is not None
        s["terms"] = by_session.get(s["session_id"], [])
        s["registrations"] = sum(t["registrations"] for t in s["terms"])
        if any(t["is_current"] for t in s["terms"]):
            s["status"] = "current"
        elif s["end_date"] < today:
            s["status"] = "completed"
        elif s["start_date"] > today:
            s["status"] = "upcoming"
        else:
            s["status"] = "inactive"

    # Pre-fill the "new session" form with the session after the latest one.
    if sessions:
        y = int(sessions[0]["name"][5:])
        suggestion = {"name": f"{y}/{y + 1}", "start": f"{y}-10-01", "end": f"{y + 1}-08-31"}
    else:
        y = date.today().year
        suggestion = {"name": f"{y}/{y + 1}", "start": f"{y}-10-01", "end": f"{y + 1}-08-31"}
    return render_template("admin/terms.html", sessions=sessions, suggestion=suggestion, reasons=PROMOTION_REASONS)


@bp.post("/sessions")
def create_session():
    d = _form("name", "start_date", "end_date", "max_units")
    problem = _session_problem(d["name"], d["start_date"], d["end_date"])
    if problem:
        flash(problem, "error")
        return redirect(url_for(".terms"))
    units = int(d["max_units"]) if d["max_units"].isdigit() else 24
    db = get_db()
    try:
        with db:  # the session and both of its semesters are created together
            cur = db.execute("INSERT INTO academic_session (name, start_date, end_date) VALUES (?, ?, ?)",
                             (d["name"], d["start_date"], d["end_date"]))
            for semester in ("First", "Second"):
                db.execute("INSERT INTO term (session_id, semester, max_units) VALUES (?, ?, ?)",
                           (cur.lastrowid, semester, units))
        flash(f"Added the {d['name']} session with First and Second semesters.", "success")
    except sqlite3.IntegrityError as exc:
        flash(friendly_error(exc), "error")
    return redirect(url_for(".terms"))


@bp.post("/sessions/<int:session_id>")
def update_session(session_id):
    d = _form("name", "start_date", "end_date")
    problem = _session_problem(d["name"], d["start_date"], d["end_date"], session_id)
    if problem:
        flash(problem, "error")
    else:
        _write("UPDATE academic_session SET name = ?, start_date = ?, end_date = ? WHERE session_id = ?",
               (d["name"], d["start_date"], d["end_date"], session_id), f"Updated the {d['name']} session.")
    return redirect(url_for(".terms"))


@bp.post("/sessions/<int:session_id>/delete")
def delete_session(session_id):
    current = query("SELECT 1 FROM term WHERE session_id = ? AND is_current = 1", (session_id,), one=True)
    if current:
        flash("You can't remove the session that holds the current term.", "error")
    else:
        try:
            execute("DELETE FROM academic_session WHERE session_id = ?", (session_id,))
            flash("Session removed.", "success")
        except sqlite3.IntegrityError:
            flash("Students have registered in this session, so it can't be removed.", "error")
    return redirect(url_for(".terms"))


@bp.post("/terms/<int:term_id>")
def update_term(term_id):
    d = _form("max_units")
    units = int(d["max_units"]) if d["max_units"].isdigit() else 0
    _write("UPDATE term SET max_units = ? WHERE term_id = ?", (units, term_id), "Credit-unit limit updated.")
    return redirect(url_for(".terms"))


@bp.post("/terms/<int:term_id>/current")
def make_current(term_id):
    term = query("SELECT * FROM v_term WHERE term_id = ?", (term_id,), one=True)
    if term is None:
        abort(404)
    if term["is_current"]:
        flash(f"{term['term_label']} is already the current term.", "info")
        return redirect(url_for(".terms"))
    old = current_term()
    db = get_db()
    with db:
        # Finish the old term: close registration and lock its results.
        db.execute("UPDATE term SET is_current = 0, registration_open = 0, results_locked = 1 WHERE is_current = 1")
        # The partial unique index allows only one current term, so this must come second.
        db.execute("UPDATE term SET is_current = 1, results_locked = 0 WHERE term_id = ?", (term_id,))
    msg = f"{term['term_label']} is now the current term."
    if old:
        msg += f" Results for {old['term_label']} are now locked."
    # Moving forward into a new session starts it: promote student levels (once per session).
    if old and term["session_id"] != old["session_id"] and term["session"] > old["session"]:
        counts = promote_levels(term["session_id"])
        if counts:
            msg += f" Levels for {term['session']}: {promotion_summary(counts)}."
    flash(msg + " Open registration when you're ready.", "success")
    return redirect(url_for(".terms"))


def _current_session_only(session_id):
    current = current_term()
    if not current or current["session_id"] != session_id:
        flash("Promotion can only be run or undone for the session that holds the current term.", "error")
        return False
    return True


@bp.post("/sessions/<int:session_id>/promote")
def run_promotion(session_id):
    if _current_session_only(session_id):
        counts = promote_levels(session_id)
        if counts is None:
            flash("There's no earlier session to judge students on, so nobody can be promoted yet.", "error")
        elif not counts:
            flash("Every student has already been processed for this session.", "info")
        else:
            flash(f"Levels updated: {promotion_summary(counts)}.", "success")
    return redirect(url_for(".terms"))


@bp.post("/sessions/<int:session_id>/promote/undo")
def undo_session_promotion(session_id):
    if _current_session_only(session_id):
        reverted = undo_promotion(session_id)
        flash(f"Promotion undone: {reverted} student{'' if reverted == 1 else 's'} moved back to their previous level. "
              "You can run it again when you're ready.", "success")
    return redirect(url_for(".terms"))


@bp.post("/terms/<int:term_id>/registration")
def toggle_registration(term_id):
    term = query("SELECT * FROM v_term WHERE term_id = ?", (term_id,), one=True)
    if term is None:
        abort(404)
    if not term["is_current"]:
        flash("Only the current term can have registration open.", "error")
    else:
        execute("UPDATE term SET registration_open = 1 - registration_open WHERE term_id = ?", (term_id,))
        flash("Registration " + ("closed." if term["registration_open"] else "opened."), "success")
    return redirect(url_for(".terms"))


@bp.post("/terms/<int:term_id>/lock")
def toggle_lock(term_id):
    term = query("SELECT * FROM v_term WHERE term_id = ?", (term_id,), one=True)
    if term is None:
        abort(404)
    execute("UPDATE term SET results_locked = 1 - results_locked WHERE term_id = ?", (term_id,))
    if term["results_locked"]:
        flash(f"Results for {term['term_label']} are unlocked. Lecturers can make corrections; lock it again when done.", "success")
    else:
        flash(f"Results for {term['term_label']} are locked. Nobody can change them until you unlock the term.", "success")
    return redirect(url_for(".terms"))


# ---------------------------------------------------------- database tools

TABLES = ["department", "lecturer", "student", "course", "academic_session", "term", "registration",
          "result", "grade_scale", "result_audit", "level_change", "app_user"]
VIEWS = ["v_term", "v_result_detail", "v_term_gpa", "v_student_cgpa"]
HIDDEN_COLUMNS = {"password_hash"}


@bp.route("/database")
def database():
    objects = []
    for name in TABLES + VIEWS:  # names come from this fixed list, never from the user
        is_view = name in VIEWS
        cols = query(f"PRAGMA table_info({name})")
        fks = {} if is_view else {fk["from"]: f"{fk['table']}.{fk['to']}" for fk in query(f"PRAGMA foreign_key_list({name})")}
        uniques = set()
        if not is_view:
            for idx in query(f"PRAGMA index_list({name})"):
                if idx["unique"] and idx["origin"] == "u":
                    info = query(f"PRAGMA index_info({idx['name']})")
                    if len(info) == 1:
                        uniques.add(info[0]["name"])
        objects.append({
            "name": name,
            "kind": "view" if is_view else "table",
            "rows": query(f"SELECT COUNT(*) AS n FROM {name}", one=True)["n"],
            "sql": query("SELECT sql FROM sqlite_master WHERE name = ?", (name,), one=True)["sql"],
            "columns": [{"name": c["name"], "type": c["type"] or "", "pk": c["pk"],
                         "fk": fks.get(c["name"]), "unique": c["name"] in uniques,
                         "notnull": c["notnull"]} for c in cols],
        })
    triggers = query("SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name")
    indexes = query("SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL ORDER BY name")
    return render_template("admin/database.html", objects=objects, triggers=triggers, indexes=indexes)


@bp.route("/database/<name>")
def table(name):
    if name not in TABLES + VIEWS:
        abort(404)
    per_page = 25
    page = max(1, request.args.get("page", 1, type=int))
    total = query(f"SELECT COUNT(*) AS n FROM {name}", one=True)["n"]
    cols = [c["name"] for c in query(f"PRAGMA table_info({name})")]
    rows = query(f"SELECT * FROM {name} LIMIT ? OFFSET ?", (per_page, (page - 1) * per_page))
    pages = max(1, -(-total // per_page))
    return render_template("admin/table.html", name=name, cols=cols, rows=rows, total=total,
                           page=page, pages=pages, hidden=HIDDEN_COLUMNS, is_view=name in VIEWS)


def _sample_queries():
    """Read the named blocks from queries.sql."""
    with current_app.open_resource("queries.sql") as f:
        text = f.read().decode("utf-8")
    samples = []
    for block in re.split(r"^-- name:", text, flags=re.M)[1:]:
        lines = block.strip().splitlines()
        title = lines[0].strip()
        notes = [l[2:].strip() for l in lines[1:] if l.startswith("--")]
        sql = "\n".join(l for l in lines[1:] if not l.startswith("--")).strip()
        samples.append({"title": title, "note": " ".join(notes), "sql": sql})
    return samples


# SQLite authorizer action codes that a SELECT needs.
_ALLOWED_ACTIONS = {
    getattr(sqlite3, "SQLITE_SELECT", 21),
    getattr(sqlite3, "SQLITE_READ", 20),
    getattr(sqlite3, "SQLITE_FUNCTION", 31),
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}


@bp.route("/sql", methods=["GET", "POST"])
def sql():
    samples = _sample_queries()
    sql_text = request.form.get("sql", "") if request.method == "POST" else samples[0]["sql"]
    result = error = None
    if request.method == "POST" and sql_text.strip():
        # Read-only connection + authorizer: only SELECT statements can run.
        conn = connect(current_app.config["DATABASE"], readonly=True)
        conn.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY)
        deadline = time.perf_counter() + 3
        conn.set_progress_handler(lambda: 1 if time.perf_counter() > deadline else 0, 10_000)
        try:
            start = time.perf_counter()
            cur = conn.execute(sql_text)
            cols = [d[0] for d in cur.description] if cur.description else []
            rows = cur.fetchmany(500)
            result = {"cols": cols, "rows": rows, "ms": round((time.perf_counter() - start) * 1000, 1),
                      "truncated": len(rows) == 500}
        except sqlite3.DatabaseError as exc:
            msg = str(exc)
            if "not authorized" in msg:
                msg = "Only SELECT queries can run here — this console is read-only."
            elif "interrupted" in msg:
                msg = "The query took too long and was stopped."
            error = msg
        finally:
            conn.close()
    return render_template("admin/sql.html", samples=samples, sql_text=sql_text, result=result, error=error)
