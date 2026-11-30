"""Lecturer area: course overview, gradebook (draft / publish / correct), corrections log."""
import csv
import io
from collections import Counter

from flask import (Blueprint, Response, abort, flash, g, redirect, render_template,
                   request, url_for)

from ..auth import restrict_to
from ..db import get_db, query
from ..services import all_terms, current_term, grade_scale, pass_mark

bp = Blueprint("lecturer", __name__, url_prefix="/lecturer")
restrict_to(bp, "lecturer")


def _me():
    return g.lecturer["lecturer_id"]


def _own_course(course_id):
    """Authorisation: lecturers can only open courses assigned to them."""
    course = query(
        """SELECT c.*, d.name AS department_name FROM course c
           JOIN department d ON d.department_id = c.department_id
           WHERE c.course_id = ?""", (course_id,), one=True)
    if course is None:
        abort(404)
    if course["lecturer_id"] != _me():
        abort(403)
    return course


def _selected_term():
    term_id = request.args.get("term", type=int)
    if term_id:
        term = query("SELECT * FROM v_term WHERE term_id = ?", (term_id,), one=True)
        if term:
            return term
    return current_term()


@bp.route("/")
def dashboard():
    term = _selected_term()
    courses = []
    if term:
        courses = query(
            """SELECT c.course_id, c.course_code, c.course_title, c.credit_units,
                      COUNT(r.registration_id)                         AS enrolled,
                      COUNT(res.result_id)                             AS scored,
                      COUNT(CASE WHEN res.status = 'published' THEN 1 END) AS published,
                      ROUND(AVG(res.score), 1)                         AS avg_score
               FROM course c
               LEFT JOIN registration r ON r.course_id = c.course_id AND r.term_id = ?
               LEFT JOIN result res     ON res.registration_id = r.registration_id
               WHERE c.lecturer_id = ?
               GROUP BY c.course_id
               ORDER BY c.course_code""", (term["term_id"], _me()))
    enrolled = sum(c["enrolled"] for c in courses)
    published = sum(c["published"] for c in courses)
    corrections = query(
        """SELECT COUNT(*) AS n FROM result_audit a
           JOIN result res ON res.result_id = a.result_id
           JOIN registration r ON r.registration_id = res.registration_id
           JOIN course c ON c.course_id = r.course_id
           WHERE c.lecturer_id = ?""", (_me(),), one=True)["n"]
    return render_template(
        "lecturer/dashboard.html", term=term, terms=all_terms(), courses=courses,
        enrolled=enrolled, published=published, awaiting=enrolled - published,
        corrections=corrections,
    )


def _gradebook_rows(course_id, term_id):
    return query(
        """SELECT r.registration_id, s.student_id, s.matric_number, s.full_name, s.level,
                  d.code AS dept_code, res.result_id, res.score, res.status, res.published_at,
                  g.letter
           FROM registration r
           JOIN student s    ON s.student_id = r.student_id
           JOIN department d ON d.department_id = s.department_id
           LEFT JOIN result res    ON res.registration_id = r.registration_id
           LEFT JOIN grade_scale g ON res.score BETWEEN g.min_score AND g.max_score
           WHERE r.course_id = ? AND r.term_id = ?
           ORDER BY s.full_name""", (course_id, term_id))


@bp.route("/courses/<int:course_id>")
def course(course_id):
    course = _own_course(course_id)
    term = _selected_term()
    if term is None:
        abort(404)
    rows = _gradebook_rows(course_id, term["term_id"])
    scores = [r["score"] for r in rows if r["score"] is not None]
    mark = pass_mark()
    scale = grade_scale()
    letters = Counter(r["letter"] for r in rows if r["letter"])
    stats = {
        "enrolled": len(rows),
        "scored": len(scores),
        "published": sum(1 for r in rows if r["status"] == "published"),
        "average": round(sum(scores) / len(scores), 1) if scores else None,
        "highest": max(scores) if scores else None,
        "lowest": min(scores) if scores else None,
        "pass_rate": round(100 * sum(1 for s in scores if s >= mark) / len(scores)) if scores else None,
    }
    distribution = [{"letter": s["letter"], "count": letters.get(s["letter"], 0)} for s in scale]
    audits = query(
        """SELECT a.*, s.full_name, s.matric_number,
                  COALESCE(l.title || ' ', '') || l.full_name AS changed_by_name
           FROM result_audit a
           JOIN result res      ON res.result_id = a.result_id
           JOIN registration r  ON r.registration_id = res.registration_id
           JOIN student s       ON s.student_id = r.student_id
           LEFT JOIN lecturer l ON l.lecturer_id = a.changed_by
           WHERE r.course_id = ? AND r.term_id = ?
           ORDER BY a.changed_at DESC, a.audit_id DESC""", (course_id, term["term_id"]))
    return render_template(
        "lecturer/course.html", course=course, term=term, terms=all_terms(), rows=rows,
        stats=stats, distribution=distribution, audits=audits, scale=scale,
        scale_json=[{"letter": s["letter"], "min": s["min_score"], "max": s["max_score"]} for s in scale],
    )


@bp.post("/courses/<int:course_id>/scores")
def save_scores(course_id):
    _own_course(course_id)
    term = query("SELECT * FROM v_term WHERE term_id = ?", (request.form.get("term_id", type=int),), one=True)
    if term is None:
        abort(400)
    publish = request.form.get("action") == "publish"
    back = redirect(url_for(".course", course_id=course_id, term=term["term_id"]))
    if term["results_locked"]:
        flash(f"Results for {term['term_label']} are locked. Ask the registry to unlock the term to make a correction.", "error")
        return back

    # 1. Validate everything first — nothing is saved if any score is invalid.
    changes, invalid = [], 0
    for row in _gradebook_rows(course_id, term["term_id"]):
        raw = request.form.get(f"score_{row['registration_id']}")
        if raw is None:
            continue
        raw = raw.strip()
        if raw == "":
            if row["status"] == "draft":
                changes.append(("clear", row, None))
            continue
        if not raw.isdigit() or not 0 <= int(raw) <= 100:
            invalid += 1
            continue
        changes.append(("set", row, int(raw)))
    if invalid:
        flash(f"{invalid} score{'s are' if invalid > 1 else ' is'} not a whole number from 0 to 100. Nothing was saved.", "error")
        return back

    # 2. Apply all changes in one transaction.
    counts = Counter()
    db = get_db()
    now = "datetime('now', 'localtime')"
    with db:
        for kind, row, score in changes:
            if kind == "clear":
                db.execute("DELETE FROM result WHERE result_id = ?", (row["result_id"],))
                counts["cleared"] += 1
            elif row["result_id"] is None:
                if publish:
                    db.execute(f"INSERT INTO result (registration_id, score, status, published_at, updated_by) "
                               f"VALUES (?, ?, 'published', {now}, ?)", (row["registration_id"], score, _me()))
                    counts["published"] += 1
                else:
                    db.execute("INSERT INTO result (registration_id, score, status, updated_by) "
                               "VALUES (?, ?, 'draft', ?)", (row["registration_id"], score, _me()))
                    counts["saved"] += 1
            elif row["status"] == "draft":
                if publish:
                    db.execute(f"UPDATE result SET score = ?, status = 'published', published_at = {now}, "
                               f"updated_at = {now}, updated_by = ? WHERE result_id = ?",
                               (score, _me(), row["result_id"]))
                    counts["published"] += 1
                elif score != row["score"]:
                    db.execute(f"UPDATE result SET score = ?, updated_at = {now}, updated_by = ? WHERE result_id = ?",
                               (score, _me(), row["result_id"]))
                    counts["saved"] += 1
            elif score != row["score"]:  # already published -> correction (logged by trigger)
                db.execute(f"UPDATE result SET score = ?, updated_at = {now}, updated_by = ? WHERE result_id = ?",
                           (score, _me(), row["result_id"]))
                counts["corrected"] += 1

    parts = []
    if counts["published"]:
        parts.append(f"published {counts['published']} result{'s' if counts['published'] > 1 else ''}")
    if counts["saved"]:
        parts.append(f"saved {counts['saved']} draft{'s' if counts['saved'] > 1 else ''}")
    if counts["corrected"]:
        parts.append(f"corrected {counts['corrected']} published score{'s' if counts['corrected'] > 1 else ''} (logged)")
    if counts["cleared"]:
        parts.append(f"cleared {counts['cleared']} draft{'s' if counts['cleared'] > 1 else ''}")
    if parts:
        msg = ", ".join(parts)
        flash(msg[0].upper() + msg[1:] + ".", "success")
    else:
        flash("No changes to save.", "info")
    return back


@bp.route("/courses/<int:course_id>/export.csv")
def export(course_id):
    course = _own_course(course_id)
    term = _selected_term()
    if term is None:
        abort(404)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Matric number", "Full name", "Department", "Score", "Grade", "Status"])
    for r in _gradebook_rows(course_id, term["term_id"]):
        writer.writerow([r["matric_number"], r["full_name"], r["dept_code"],
                         "" if r["score"] is None else r["score"], r["letter"] or "",
                         r["status"] or "not scored"])
    name = f"{course['course_code'].replace(' ', '')}_{term['session'].replace('/', '-')}_{term['semester']}.csv"
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.route("/corrections")
def audit():
    rows = query(
        """SELECT a.*, s.full_name, s.matric_number, c.course_id, c.course_code, c.course_title,
                  t.term_id, t.session, t.semester
           FROM result_audit a
           JOIN result res     ON res.result_id = a.result_id
           JOIN registration r ON r.registration_id = res.registration_id
           JOIN student s      ON s.student_id = r.student_id
           JOIN course c       ON c.course_id = r.course_id
           JOIN v_term t       ON t.term_id = r.term_id
           WHERE c.lecturer_id = ?
           ORDER BY a.changed_at DESC, a.audit_id DESC""", (_me(),))
    return render_template("lecturer/audit.html", rows=rows)
