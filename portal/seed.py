"""Demo data so the portal looks alive on first run.

Demo logins (also listed in README.md):
    admin          / Admin@123
    CSC/STF/001    / Lecturer@123   (Dr. Ngozi Eze — teaches CSC 705)
    CSC/2025/001   / Student@123    (Amaka Obiora)
Every other seeded account uses the password  Password@123
"""
import random

from werkzeug.security import generate_password_hash

from .db import get_db

ADMIN = ("admin", "Admin@123")
DEMO_LECTURER = ("CSC/STF/001", "Lecturer@123")
DEMO_STUDENT = ("CSC/2025/001", "Student@123")
DEFAULT_PASSWORD = "Password@123"

DEPARTMENTS = [
    ("Computer Science", "CSC", "Block A, Room 12"),
    ("Mathematics", "MTH", "Science Complex, Wing B"),
    ("Information Technology", "IFT", "ICT Centre, Floor 2"),
    ("Cyber Security", "CYB", "Block C, Room 4"),
]

LECTURERS = [
    ("CSC/STF/001", "Dr.", "Ngozi Eze", "n.eze@example.edu", "CSC"),
    ("CSC/STF/002", "Prof.", "Babatunde Adeyemi", "b.adeyemi@example.edu", "CSC"),
    ("MTH/STF/001", "Dr.", "Halima Bello", "h.bello@example.edu", "MTH"),
    ("IFT/STF/001", "Mr.", "Tunde Bakare", "t.bakare@example.edu", "IFT"),
    ("CYB/STF/001", "Dr.", "Ifeoma Nwosu", "i.nwosu@example.edu", "CYB"),
]

COURSES = [
    ("CSC 701", "Advanced Algorithms", 3, "CSC", "CSC/STF/002"),
    ("CSC 703", "Distributed Systems", 3, "CSC", "CSC/STF/001"),
    ("CSC 705", "Database Design and Management", 3, "CSC", "CSC/STF/001"),
    ("CSC 707", "Software Engineering", 3, "CSC", "CSC/STF/002"),
    ("CSC 709", "Machine Learning", 3, "CSC", "CSC/STF/002"),
    ("CSC 711", "Research Methodology", 2, "CSC", "CSC/STF/001"),
    ("MTH 701", "Numerical Analysis", 3, "MTH", "MTH/STF/001"),
    ("MTH 705", "Operations Research", 3, "MTH", "MTH/STF/001"),
    ("IFT 702", "Cloud Computing", 3, "IFT", "IFT/STF/001"),
    ("CYB 704", "Network Security", 3, "CYB", "CYB/STF/001"),
]

# (name, start date, end date)
SESSIONS = [
    ("2025/2026", "2025-10-06", "2026-08-28"),
    ("2026/2027", "2026-10-05", "2027-08-27"),
]

# (session, semester, is_current, registration_open, results published on)
TERMS = [
    ("2025/2026", "First", 0, 0, "2026-03-20 10:00:00"),
    ("2025/2026", "Second", 0, 0, "2026-08-14 10:00:00"),
    ("2026/2027", "First", 1, 1, None),
]

STUDENTS = [
    ("CSC/2025/001", "Amaka Obiora", "CSC"),
    ("CSC/2025/002", "Tobi Adebayo", "CSC"),
    ("CSC/2025/003", "Zainab Musa", "CSC"),
    ("CSC/2025/004", "Chinedu Nnamdi", "CSC"),
    ("CSC/2025/005", "Fatima Abubakar", "CSC"),
    ("CSC/2025/006", "Oluwaseun Ajayi", "CSC"),
    ("CSC/2025/007", "Kelechi Uche", "CSC"),
    ("CSC/2025/008", "Aisha Lawal", "CSC"),
    ("MTH/2025/001", "David Etim", "MTH"),
    ("MTH/2025/002", "Grace Okoro", "MTH"),
    ("IFT/2025/001", "Ibrahim Sani", "IFT"),
    ("IFT/2025/002", "Funmilayo Adeleke", "IFT"),
    ("CYB/2025/001", "Precious Johnson", "CYB"),
    ("CYB/2025/002", "Emeka Nwankwo", "CYB"),
]

# Courses taken per department in each of the three terms.
PLAN = {
    "CSC": [["CSC 701", "CSC 703", "MTH 701", "CSC 711"], ["CSC 709", "IFT 702", "CYB 704", "MTH 705"], ["CSC 705", "CSC 707"]],
    "MTH": [["MTH 701", "CSC 701", "CSC 711"], ["MTH 705", "CSC 709"], ["CSC 705"]],
    "IFT": [["IFT 702", "CSC 703", "CSC 711"], ["CYB 704", "CSC 709"], ["CSC 705", "CSC 707"]],
    "CYB": [["CYB 704", "CSC 703", "CSC 711"], ["IFT 702", "CSC 709"], ["CSC 705"]],
}


def seed():
    db = get_db()
    rng = random.Random(705)
    hashes = {pw: generate_password_hash(pw) for pw in
              {ADMIN[1], DEMO_LECTURER[1], DEMO_STUDENT[1], DEFAULT_PASSWORD}}

    with db:
        dept = {}
        for name, code, office in DEPARTMENTS:
            cur = db.execute(
                "INSERT INTO department (name, code, office_location) VALUES (?, ?, ?)",
                (name, code, office))
            dept[code] = cur.lastrowid

        lect = {}
        for staff_no, title, name, email, code in LECTURERS:
            cur = db.execute(
                "INSERT INTO lecturer (staff_no, title, full_name, email, department_id) VALUES (?, ?, ?, ?, ?)",
                (staff_no, title, name, email, dept[code]))
            lect[staff_no] = cur.lastrowid
            pw = DEMO_LECTURER[1] if staff_no == DEMO_LECTURER[0] else DEFAULT_PASSWORD
            db.execute(
                "INSERT INTO app_user (username, password_hash, role, lecturer_id) VALUES (?, ?, 'lecturer', ?)",
                (staff_no, hashes[pw], cur.lastrowid))

        course = {}
        for code, title, units, dcode, staff_no in COURSES:
            cur = db.execute(
                "INSERT INTO course (course_code, course_title, credit_units, department_id, lecturer_id) VALUES (?, ?, ?, ?, ?)",
                (code, title, units, dept[dcode], lect[staff_no]))
            course[code] = (cur.lastrowid, lect[staff_no])

        sessions = {}
        for name, start, end in SESSIONS:
            cur = db.execute("INSERT INTO academic_session (name, start_date, end_date) VALUES (?, ?, ?)",
                             (name, start, end))
            sessions[name] = cur.lastrowid

        terms = []
        for session, semester, current, open_, published_on in TERMS:
            cur = db.execute(
                "INSERT INTO term (session_id, semester, is_current, registration_open) VALUES (?, ?, ?, ?)",
                (sessions[session], semester, current, open_))
            terms.append((cur.lastrowid, published_on))
        # The current session's next semester exists too, ready to be made current.
        db.execute("INSERT INTO term (session_id, semester) VALUES (?, 'Second')", (sessions["2026/2027"],))

        db.execute("INSERT INTO app_user (username, password_hash, role) VALUES (?, ?, 'admin')",
                   (ADMIN[0], hashes[ADMIN[1]]))

        current_regs = {}  # course code -> list of registration ids (current term)
        for i, (matric, name, dcode) in enumerate(STUDENTS):
            first, last = name.split(" ", 1)
            cur = db.execute(
                "INSERT INTO student (matric_number, full_name, email, level, department_id) VALUES (?, ?, ?, 700, ?)",
                (matric, name, f"{first}.{last}@students.example.edu".lower(), dept[dcode]))
            sid = cur.lastrowid
            pw = DEMO_STUDENT[1] if matric == DEMO_STUDENT[0] else DEFAULT_PASSWORD
            db.execute(
                "INSERT INTO app_user (username, password_hash, role, student_id) VALUES (?, ?, 'student', ?)",
                (matric, hashes[pw], sid))

            ability = 74 if i == 0 else min(80, max(48, rng.gauss(63, 8)))
            for t_index, (term_id, published_on) in enumerate(terms):
                for code in PLAN[dcode][t_index]:
                    course_id, lecturer_id = course[code]
                    cur = db.execute(
                        "INSERT INTO registration (student_id, course_id, term_id, registered_at) VALUES (?, ?, ?, ?)",
                        (sid, course_id, term_id, (published_on or "2026-10-06 09:00:00")[:10] + " 09:00:00"))
                    reg_id = cur.lastrowid
                    if published_on:  # past terms: everything published
                        score = int(min(97, max(24, round(rng.gauss(ability, 9)))))
                        db.execute(
                            "INSERT INTO result (registration_id, score, status, published_at, updated_at, updated_by) "
                            "VALUES (?, ?, 'published', ?, ?, ?)",
                            (reg_id, score, published_on, published_on, lecturer_id))
                    else:
                        current_regs.setdefault(code, []).append((reg_id, ability, lecturer_id))

        # Current term, CSC 705: a mix of published, draft and not-yet-scored,
        # so every state is visible in the demo. The demo student gets 75.
        for n, (reg_id, ability, lecturer_id) in enumerate(current_regs.get("CSC 705", [])):
            score = 75 if n == 0 else int(min(96, max(30, round(rng.gauss(ability, 9)))))
            if n < 7:
                db.execute(
                    "INSERT INTO result (registration_id, score, status, published_at, updated_at, updated_by) "
                    "VALUES (?, ?, 'published', '2026-11-28 09:21:54', '2026-11-28 09:21:54', ?)",
                    (reg_id, score, lecturer_id))
            elif n < 11:
                db.execute(
                    "INSERT INTO result (registration_id, score, status, updated_by) VALUES (?, ?, 'draft', ?)",
                    (reg_id, score, lecturer_id))

        # One correction, so the audit trail has something to show.
        regs_705 = current_regs.get("CSC 705", [])
        if len(regs_705) > 1:
            reg_id, _, lecturer_id = regs_705[1]
            db.execute(
                "UPDATE result SET score = score + 3, updated_by = ?, updated_at = datetime('now', 'localtime') "
                "WHERE registration_id = ?",
                (lecturer_id, reg_id))

        # Past terms are finished: lock their results (done last, because the
        # lock triggers would otherwise block the inserts above).
        past = [term_id for term_id, published_on in terms if published_on]
        db.executemany("UPDATE term SET results_locked = 1 WHERE term_id = ?", [(t,) for t in past])
