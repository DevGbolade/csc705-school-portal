"""Shared lookups, the grading / GPA logic and level promotion."""
from collections import Counter

from flask import g

from .db import get_db, query

# Class of degree on the 5-point scale (lower bound, label).
CLASS_BANDS = [
    (4.50, "First Class"),
    (3.50, "Second Class Upper"),
    (2.40, "Second Class Lower"),
    (1.50, "Third Class"),
    (1.00, "Pass"),
    (0.00, "Fail"),
]


def current_term():
    """The term flagged is_current (cached for the request)."""
    if "current_term" not in g:
        g.current_term = query("SELECT * FROM v_term WHERE is_current = 1", one=True)
    return g.current_term


def all_terms(newest_first=True):
    order = "DESC" if newest_first else "ASC"
    # term_sort is "2026/2027-First"; 'First' sorts before 'Second', so this orders terms correctly.
    return query(f"SELECT * FROM v_term ORDER BY term_sort {order}")


def term_label(term):
    return f"{term['session']} {term['semester']} Semester" if term else "No current term"


def grade_scale():
    return query("SELECT * FROM grade_scale ORDER BY min_score DESC")


def pass_mark():
    row = query("SELECT MIN(min_score) AS m FROM grade_scale WHERE grade_point > 0", one=True)
    return row["m"] if row and row["m"] is not None else 40


def standing(cgpa):
    """Class of degree for a CGPA."""
    if cgpa is None:
        return "No results yet"
    for floor, label in CLASS_BANDS:
        if cgpa >= floor:
            return label
    return CLASS_BANDS[-1][1]


def lecturer_name(row, prefix=""):
    if row is None:
        return "Unassigned"
    title = row[prefix + "title"] if (prefix + "title") in row.keys() else None
    return f"{title} {row[prefix + 'full_name']}" if title else row[prefix + "full_name"]


def public_result(row):
    """A student's view of a registration: draft scores stay hidden."""
    item = dict(row)
    if item.get("status") != "published":
        for key in ("score", "letter", "grade_point", "quality_points", "remark", "published_at"):
            item[key] = None
        item["status"] = "pending"
    return item


def student_terms(student_id):
    """Results grouped by term (oldest first), with term GPA and running CGPA."""
    rows = query(
        "SELECT * FROM v_result_detail WHERE student_id = ? ORDER BY term_sort, course_code",
        (student_id,),
    )
    terms, index = [], {}
    for row in rows:
        item = public_result(row)
        if item["term_id"] not in index:
            index[item["term_id"]] = len(terms)
            terms.append({
                "term_id": item["term_id"],
                "label": item["term_label"],
                "session": item["session"],
                "semester": item["semester"],
                "locked": bool(item["results_locked"]),
                "courses": [],
            })
        terms[index[item["term_id"]]]["courses"].append(item)

    cum_units = cum_qp = 0
    for term in terms:
        graded = [c for c in term["courses"] if c["status"] == "published"]
        units = sum(c["credit_units"] for c in graded)
        qp = sum(c["quality_points"] for c in graded)
        cum_units += units
        cum_qp += qp
        term.update(
            units_registered=sum(c["credit_units"] for c in term["courses"]),
            units=units,
            quality_points=qp,
            gpa=round(qp / units, 2) if units else None,
            cgpa=round(cum_qp / cum_units, 2) if cum_units else None,
            pending=len(term["courses"]) - len(graded),
        )
    return terms


def student_cgpa(student_id):
    return query("SELECT * FROM v_student_cgpa WHERE student_id = ?", (student_id,), one=True)


# ------------------------------------------------------------ promotion
# When a new session starts, undergraduates move up one level (100 -> 200 ...)
# if they were active last session and are not on probation. Every decision,
# promoted or held, is written to level_change, once per student per session.

MIN_CGPA_TO_PROMOTE = 1.00

PROMOTION_REASONS = {
    "promoted": "Promoted",
    "final year": "Already at the programme's final level",
    "postgraduate": "Postgraduate (700/800) levels don't advance yearly",
    "inactive": "No course registrations last session",
    "no results": "No published results yet",
    "probation": f"CGPA below {MIN_CGPA_TO_PROMOTE:.2f} (probation)",
}

# The eligibility rules, in order. The first rule that matches decides.
_PROMOTION_SQL = """
SELECT s.student_id, s.level,
       CASE
           WHEN s.level >= 700                THEN 'postgraduate'
           WHEN s.level >= d.final_level      THEN 'final year'
           WHEN NOT EXISTS (SELECT 1 FROM registration r JOIN term t ON t.term_id = r.term_id
                            WHERE r.student_id = s.student_id AND t.session_id = :previous)
                                              THEN 'inactive'
           WHEN v.cgpa IS NULL                THEN 'no results'
           WHEN v.cgpa < :min_cgpa            THEN 'probation'
           ELSE 'promoted'
       END AS reason
FROM student s
JOIN department d     ON d.department_id = s.department_id
JOIN v_student_cgpa v ON v.student_id = s.student_id
WHERE NOT EXISTS (SELECT 1 FROM level_change lc
                  WHERE lc.student_id = s.student_id AND lc.session_id = :session)
"""


def previous_session(session_id):
    return query(
        """SELECT p.* FROM academic_session p JOIN academic_session s ON s.session_id = ?
           WHERE p.name < s.name ORDER BY p.name DESC LIMIT 1""", (session_id,), one=True)


def promote_levels(session_id):
    """Apply promotion for a session. Returns a Counter of reasons, or None
    if there is no earlier session to judge students on."""
    previous = previous_session(session_id)
    if previous is None:
        return None
    db = get_db()
    rows = db.execute(_PROMOTION_SQL, {"session": session_id, "previous": previous["session_id"],
                                       "min_cgpa": MIN_CGPA_TO_PROMOTE}).fetchall()
    counts = Counter()
    with db:
        for r in rows:
            promoted = r["reason"] == "promoted"
            new_level = r["level"] + 100 if promoted else r["level"]
            db.execute(
                "INSERT INTO level_change (student_id, session_id, old_level, new_level, reason) "
                "VALUES (?, ?, ?, ?, ?)", (r["student_id"], session_id, r["level"], new_level, r["reason"]))
            if promoted:
                db.execute("UPDATE student SET level = ? WHERE student_id = ?", (new_level, r["student_id"]))
            counts[r["reason"]] += 1
    return counts


def undo_promotion(session_id):
    """Put promoted students back (unless someone changed their level since)
    and forget the session's decisions, so promotion can be run again."""
    db = get_db()
    with db:
        cur = db.execute(
            """UPDATE student
               SET level = (SELECT lc.old_level FROM level_change lc
                            WHERE lc.student_id = student.student_id AND lc.session_id = :s)
               WHERE student_id IN (SELECT lc.student_id FROM level_change lc
                                    WHERE lc.session_id = :s AND lc.reason = 'promoted'
                                      AND lc.new_level = student.level)""", {"s": session_id})
        reverted = cur.rowcount
        db.execute("DELETE FROM level_change WHERE session_id = ?", (session_id,))
    return reverted


def promotion_summary(counts):
    """'5 promoted, 3 held (2 postgraduate, 1 probation)'"""
    if not counts:
        return "no students to process"
    promoted = counts.get("promoted", 0)
    held = {k: v for k, v in counts.items() if k != "promoted" and v}
    text = f"{promoted} promoted"
    if held:
        detail = ", ".join(f"{v} {k}" for k, v in sorted(held.items(), key=lambda kv: -kv[1]))
        text += f", {sum(held.values())} held ({detail})"
    return text
