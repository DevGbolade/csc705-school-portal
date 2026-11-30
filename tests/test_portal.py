"""End-to-end tests through Flask's test client.

Run from the project folder:   python -m unittest -v
Each test gets a fresh database seeded with the demo data.
"""
import os
import re
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from portal import create_app  # noqa: E402
from portal.db import connect  # noqa: E402

STUDENT = ("CSC/2025/001", "Student@123")
LECTURER = ("CSC/STF/001", "Lecturer@123")      # teaches CSC 705
OTHER_LECTURER = ("CSC/STF/002", "Password@123")  # teaches CSC 707
ADMIN = ("admin", "Admin@123")
CSRF = "test-csrf-token"


class PortalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    # ---------------------------------------------------------- helpers
    def db(self):
        return connect(self.db_path)

    def row(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchone()
        finally:
            conn.close()

    def scalar(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchone()[0]
        finally:
            conn.close()

    def set_csrf(self):
        with self.client.session_transaction() as s:
            s["_csrf"] = CSRF

    def post(self, url, data=None, **kw):
        self.set_csrf()
        payload = {"_csrf": CSRF}
        payload.update(data or {})
        return self.client.post(url, data=payload, **kw)

    def login(self, creds):
        return self.post("/login", {"username": creds[0], "password": creds[1]})

    def course_id(self, code):
        return self.scalar("SELECT course_id FROM course WHERE course_code = ?", (code,))

    def current_term(self):
        return self.scalar("SELECT term_id FROM term WHERE is_current = 1")


class AuthTests(PortalTestCase):
    def test_pages_require_login(self):
        for url in ("/", "/student/", "/lecturer/", "/admin/", "/gpa-calculator"):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302, url)
            self.assertIn("/login", res.headers["Location"])

    def test_login_and_role_redirects(self):
        for creds, home in ((STUDENT, "/student/"), (LECTURER, "/lecturer/"), (ADMIN, "/admin/")):
            self.client = self.app.test_client()
            self.assertEqual(self.login(creds).status_code, 302)
            res = self.client.get("/")
            self.assertTrue(res.headers["Location"].endswith(home), creds[0])

    def test_wrong_password_is_rejected(self):
        res = self.login((STUDENT[0], "nope"))
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Incorrect login ID or password", res.data)

    def test_lockout_after_repeated_failures(self):
        for _ in range(5):
            self.login((STUDENT[0], "wrong-password1"))
        res = self.login(STUDENT)  # correct password, but locked
        self.assertIn(b"Too many failed attempts", res.data)

    def test_post_without_csrf_token_is_rejected(self):
        res = self.client.post("/login", data={"username": STUDENT[0], "password": STUDENT[1]})
        self.assertEqual(res.status_code, 400)

    def test_role_isolation(self):
        self.login(STUDENT)
        self.assertEqual(self.client.get("/admin/").status_code, 403)
        self.assertEqual(self.client.get("/lecturer/").status_code, 403)
        self.client = self.app.test_client()
        self.login(LECTURER)
        self.assertEqual(self.client.get("/admin/students").status_code, 403)
        self.assertEqual(self.client.get("/student/results").status_code, 403)

    def test_disabled_account_cannot_sign_in(self):
        self.login(ADMIN)
        uid = self.scalar("SELECT user_id FROM app_user WHERE username = ?", (STUDENT[0],))
        self.post(f"/admin/users/{uid}/toggle", {"back": "students"})
        self.client = self.app.test_client()
        res = self.login(STUDENT)
        self.assertIn(b"disabled", res.data)

    def test_admin_created_user_must_change_password(self):
        self.login(ADMIN)
        dept = self.scalar("SELECT department_id FROM department WHERE code = 'CSC'")
        self.post("/admin/students", {"matric_number": "CSC/2026/099", "full_name": "New Student",
                                      "level": "100", "department_id": str(dept), "password": "Temp1234"})
        self.client = self.app.test_client()
        self.login(("CSC/2026/099", "Temp1234"))
        res = self.client.get("/student/")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/account", res.headers["Location"])
        self.post("/account/password", {"current_password": "Temp1234", "new_password": "Better123",
                                        "confirm_password": "Better123"})
        self.assertEqual(self.client.get("/student/").status_code, 200)


class StudentTests(PortalTestCase):
    def setUp(self):
        super().setUp()
        self.login(STUDENT)

    def test_pages_render(self):
        for url in ("/student/", "/student/registration", "/student/results", "/gpa-calculator", "/account"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_register_duplicate_and_drop(self):
        cid = self.course_id("CSC 709")
        self.post("/student/registration", {"course_id": cid})
        sid = self.scalar("SELECT student_id FROM student WHERE matric_number = ?", (STUDENT[0],))
        count = lambda: self.scalar(
            "SELECT COUNT(*) FROM registration WHERE student_id = ? AND course_id = ? AND term_id = ?",
            (sid, cid, self.current_term()))
        self.assertEqual(count(), 1)
        res = self.post("/student/registration", {"course_id": cid}, follow_redirects=True)
        self.assertIn(b"already registered", res.data)
        self.assertEqual(count(), 1)
        reg = self.scalar("SELECT registration_id FROM registration WHERE student_id = ? AND course_id = ? AND term_id = ?",
                          (sid, cid, self.current_term()))
        self.post(f"/student/registration/{reg}/drop")
        self.assertEqual(count(), 0)

    def test_cannot_drop_published_course(self):
        sid = self.scalar("SELECT student_id FROM student WHERE matric_number = ?", (STUDENT[0],))
        reg = self.scalar("""SELECT r.registration_id FROM registration r JOIN result res USING (registration_id)
                             WHERE r.student_id = ? AND r.term_id = ? AND res.status = 'published'""",
                          (sid, self.current_term()))
        res = self.post(f"/student/registration/{reg}/drop", follow_redirects=True)
        self.assertIn(b"published result cannot be removed", res.data)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM registration WHERE registration_id = ?", (reg,)), 1)

    def test_cannot_drop_someone_elses_course(self):
        other = self.scalar("""SELECT r.registration_id FROM registration r JOIN student s USING (student_id)
                               WHERE s.matric_number = 'CSC/2025/002' AND r.term_id = ?""", (self.current_term(),))
        self.assertEqual(self.post(f"/student/registration/{other}/drop").status_code, 404)

    def test_credit_unit_limit(self):
        conn = self.db()
        conn.execute("UPDATE term SET max_units = 8 WHERE is_current = 1")  # student already has 6 units
        conn.commit()
        conn.close()
        res = self.post("/student/registration", {"course_id": self.course_id("CSC 709")}, follow_redirects=True)
        self.assertIn(b"credit-unit limit", res.data)

    def test_draft_scores_are_hidden_from_students(self):
        # Put a recognisable draft score on this student's CSC 707 registration.
        conn = self.db()
        reg = conn.execute("""SELECT r.registration_id FROM registration r JOIN student s USING (student_id)
                              JOIN course c USING (course_id)
                              WHERE s.matric_number = ? AND c.course_code = 'CSC 707'""", (STUDENT[0],)).fetchone()[0]
        conn.execute("INSERT INTO result (registration_id, score, status) VALUES (?, 87, 'draft')", (reg,))
        conn.commit()
        conn.close()
        for url in ("/student/", "/student/results", "/gpa-calculator"):
            page = self.client.get(url).get_data(as_text=True)
            self.assertNotRegex(page, r"CSC 707[\s\S]{0,400}\b87\b", url)


class LecturerTests(PortalTestCase):
    def setUp(self):
        super().setUp()
        self.login(LECTURER)
        self.cid = self.course_id("CSC 705")
        self.term = self.current_term()

    def unscored_registration(self):
        return self.scalar("""SELECT r.registration_id FROM registration r
                              LEFT JOIN result res USING (registration_id)
                              WHERE r.course_id = ? AND r.term_id = ? AND res.result_id IS NULL""",
                           (self.cid, self.term))

    def test_gradebook_renders(self):
        self.assertEqual(self.client.get(f"/lecturer/courses/{self.cid}").status_code, 200)
        self.assertEqual(self.client.get("/lecturer/corrections").status_code, 200)
        res = self.client.get(f"/lecturer/courses/{self.cid}/export.csv")
        self.assertEqual(res.mimetype, "text/csv")

    def test_cannot_open_other_lecturers_course(self):
        other = self.course_id("CSC 707")
        self.assertEqual(self.client.get(f"/lecturer/courses/{other}").status_code, 403)
        self.assertEqual(self.post(f"/lecturer/courses/{other}/scores", {"term_id": self.term}).status_code, 403)

    def test_draft_then_publish_then_correct(self):
        reg = self.unscored_registration()
        field = f"score_{reg}"
        status = lambda: self.scalar("SELECT status FROM result WHERE registration_id = ?", (reg,))
        score = lambda: self.scalar("SELECT score FROM result WHERE registration_id = ?", (reg,))

        self.post(f"/lecturer/courses/{self.cid}/scores", {"term_id": self.term, field: "64", "action": "save"})
        self.assertEqual((status(), score()), ("draft", 64))

        self.post(f"/lecturer/courses/{self.cid}/scores", {"term_id": self.term, field: "64", "action": "publish"})
        self.assertEqual(status(), "published")

        audits_before = self.scalar("SELECT COUNT(*) FROM result_audit")
        self.post(f"/lecturer/courses/{self.cid}/scores", {"term_id": self.term, field: "71", "action": "save"})
        self.assertEqual((status(), score()), ("published", 71))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM result_audit"), audits_before + 1)
        self.assertEqual(self.scalar("SELECT new_score FROM result_audit ORDER BY audit_id DESC LIMIT 1"), 71)

    def test_invalid_score_saves_nothing(self):
        reg = self.unscored_registration()
        res = self.post(f"/lecturer/courses/{self.cid}/scores",
                        {"term_id": self.term, f"score_{reg}": "150", "action": "save"}, follow_redirects=True)
        self.assertIn(b"Nothing was saved", res.data)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM result WHERE registration_id = ?", (reg,)), 0)


class AdminTests(PortalTestCase):
    def setUp(self):
        super().setUp()
        self.login(ADMIN)

    def test_pages_render(self):
        for url in ("/admin/", "/admin/students", "/admin/lecturers", "/admin/courses", "/admin/departments",
                    "/admin/terms", "/admin/database", "/admin/database/v_result_detail", "/admin/sql",
                    "/admin/students?q=amaka"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_password_hashes_never_shown(self):
        page = self.client.get("/admin/database/app_user").get_data(as_text=True)
        self.assertNotIn("scrypt:", page)
        self.assertNotIn("pbkdf2:", page)

    def test_create_department_and_duplicate(self):
        self.post("/admin/departments", {"name": "Physics", "code": "phy", "office_location": "Lab 3"})
        self.assertEqual(self.scalar("SELECT code FROM department WHERE name = 'Physics'"), "PHY")
        res = self.post("/admin/departments", {"name": "Physics", "code": "PH2"}, follow_redirects=True)
        self.assertIn(b"already in use", res.data)

    def test_department_in_use_cannot_be_deleted(self):
        dept = self.scalar("SELECT department_id FROM department WHERE code = 'CSC'")
        res = self.post(f"/admin/departments/{dept}/delete", follow_redirects=True)
        self.assertIn(b"still has students", res.data)

    def test_student_with_published_results_is_kept(self):
        sid = self.scalar("SELECT student_id FROM student WHERE matric_number = ?", (STUDENT[0],))
        res = self.post(f"/admin/students/{sid}/delete", follow_redirects=True)
        self.assertIn(b"must be kept", res.data)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM student WHERE student_id = ?", (sid,)), 1)

    def test_switch_current_term_locks_the_old_one(self):
        old = self.scalar("SELECT term_id FROM term WHERE is_current = 1")
        new = self.scalar("SELECT term_id FROM term WHERE is_current = 0 LIMIT 1")
        self.post(f"/admin/terms/{new}/current")
        self.assertEqual(self.scalar("SELECT term_id FROM term WHERE is_current = 1"), new)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM term WHERE is_current = 1"), 1)
        self.assertEqual(self.scalar("SELECT results_locked FROM term WHERE term_id = ?", (old,)), 1)
        self.assertEqual(self.scalar("SELECT registration_open FROM term WHERE term_id = ?", (old,)), 0)
        self.assertEqual(self.scalar("SELECT results_locked FROM term WHERE term_id = ?", (new,)), 0)
        self.assertNotEqual(old, new)

    def test_sql_console_runs_selects_only(self):
        res = self.post("/admin/sql", {"sql": "SELECT COUNT(*) AS n FROM student"})
        self.assertIn(b"1 row", res.data)
        before = self.scalar("SELECT COUNT(*) FROM student")
        for sql in ("DELETE FROM student", "UPDATE app_user SET role = 'admin'",
                    "DROP TABLE student", "ATTACH DATABASE 'x.db' AS x"):
            res = self.post("/admin/sql", {"sql": sql})
            self.assertIn(b"Query failed", res.data, sql)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM student"), before)

    def test_every_sample_query_runs(self):
        with self.app.app_context():
            from portal.views.admin import _sample_queries
            samples = _sample_queries()
        self.assertGreaterEqual(len(samples), 10)
        for s in samples:
            res = self.post("/admin/sql", {"sql": s["sql"]})
            self.assertNotIn(b"Query failed", res.data, s["title"])


class SessionTests(PortalTestCase):
    def past_term(self):
        return self.scalar("""SELECT t.term_id FROM term t JOIN academic_session s USING (session_id)
                              WHERE s.name = '2025/2026' AND t.semester = 'First'""")

    def past_result(self, course_code="CSC 703"):
        """A published result in a locked past term, for a course Dr. Eze teaches."""
        return self.row(
            """SELECT res.result_id, r.registration_id, res.score FROM result res
               JOIN registration r USING (registration_id) JOIN course c USING (course_id)
               WHERE c.course_code = ? AND r.term_id = ? LIMIT 1""",
            (course_code, self.past_term()))

    def test_seed_locks_past_terms_only(self):
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM term WHERE results_locked = 1"), 2)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM term"), 4)  # 2026/2027 Second is ready and open
        self.assertEqual(self.scalar("SELECT results_locked FROM term WHERE is_current = 1"), 0)

    def test_database_refuses_changes_in_locked_term(self):
        result_id, reg_id, _ = self.past_result()
        conn = self.db()
        for sql, args in (("UPDATE result SET score = 1 WHERE result_id = ?", (result_id,)),
                          ("DELETE FROM result WHERE result_id = ?", (result_id,))):
            with self.assertRaises(sqlite3.IntegrityError) as ctx:
                conn.execute(sql, args)
            self.assertIn("locked", str(ctx.exception))
        conn.close()

    def test_lecturer_cannot_edit_locked_term(self):
        self.login(LECTURER)
        result_id, reg_id, score = self.past_result()
        cid = self.course_id("CSC 703")
        res = self.post(f"/lecturer/courses/{cid}/scores",
                        {"term_id": self.past_term(), f"score_{reg_id}": str((score + 5) % 100), "action": "save"},
                        follow_redirects=True)
        self.assertIn(b"are locked", res.data)
        self.assertEqual(self.scalar("SELECT score FROM result WHERE result_id = ?", (result_id,)), score)
        page = self.client.get(f"/lecturer/courses/{cid}?term={self.past_term()}").get_data(as_text=True)
        self.assertIn("read only", page)

    def test_unlock_allows_logged_correction(self):
        term = self.past_term()
        self.login(ADMIN)
        self.post(f"/admin/terms/{term}/lock")  # unlock
        self.assertEqual(self.scalar("SELECT results_locked FROM term WHERE term_id = ?", (term,)), 0)

        self.client = self.app.test_client()
        self.login(LECTURER)
        result_id, reg_id, score = self.past_result()
        new_score = 99 if score != 99 else 98
        self.post(f"/lecturer/courses/{self.course_id('CSC 703')}/scores",
                  {"term_id": term, f"score_{reg_id}": str(new_score), "action": "save"})
        self.assertEqual(self.scalar("SELECT score FROM result WHERE result_id = ?", (result_id,)), new_score)
        self.assertEqual(self.scalar("SELECT new_score FROM result_audit WHERE result_id = ?", (result_id,)), new_score)

    def test_create_session_adds_both_semesters(self):
        self.login(ADMIN)
        self.post("/admin/sessions", {"name": "2027/2028", "start_date": "2027-10-04",
                                      "end_date": "2028-08-25", "max_units": "22"})
        sid = self.scalar("SELECT session_id FROM academic_session WHERE name = '2027/2028'")
        self.assertIsNotNone(sid)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM term WHERE session_id = ? AND max_units = 22", (sid,)), 2)

    def test_session_validation(self):
        self.login(ADMIN)
        cases = [
            ({"name": "2027-2028", "start_date": "2027-10-01", "end_date": "2028-08-01"}, b"two consecutive years"),
            ({"name": "2027/2029", "start_date": "2027-10-01", "end_date": "2028-08-01"}, b"two consecutive years"),
            ({"name": "2027/2028", "start_date": "2028-08-01", "end_date": "2027-10-01"}, b"must end after it starts"),
            ({"name": "2027/2028", "start_date": "2027-01-01", "end_date": "2027-12-01"}, b"overlap the 2026/2027"),
            ({"name": "2026/2027", "start_date": "2030-10-01", "end_date": "2031-08-01"}, b"already exists"),
        ]
        before = self.scalar("SELECT COUNT(*) FROM academic_session")
        for data, message in cases:
            res = self.post("/admin/sessions", data, follow_redirects=True)
            self.assertIn(message, res.data, data)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM academic_session"), before)

    def test_renaming_a_session_renames_its_terms(self):
        self.login(ADMIN)
        sid = self.scalar("SELECT session_id FROM academic_session WHERE name = '2025/2026'")
        start, end = self.row("SELECT start_date, end_date FROM academic_session WHERE session_id = ?", (sid,))
        self.post(f"/admin/sessions/{sid}", {"name": "2024/2025", "start_date": start, "end_date": end})
        conn = self.db()
        labels = {r[0] for r in conn.execute("SELECT term_label FROM v_term WHERE session_id = ?", (sid,))}
        conn.close()
        self.assertEqual(labels, {"2024/2025 First Semester", "2024/2025 Second Semester"})

    def test_session_with_registrations_or_current_term_is_kept(self):
        self.login(ADMIN)
        for name, message in (("2026/2027", b"holds the current term"), ("2025/2026", b"can&#39;t be removed")):
            sid = self.scalar("SELECT session_id FROM academic_session WHERE name = ?", (name,))
            res = self.post(f"/admin/sessions/{sid}/delete", follow_redirects=True)
            self.assertIn(message, res.data)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM academic_session"), 2)

    def test_sessions_page_renders(self):
        self.login(ADMIN)
        page = self.client.get("/admin/terms").get_data(as_text=True)
        self.assertIn("2026/2027", page)
        self.assertIn("Results locked", page)

    def test_login_ignores_next_link_for_another_role(self):
        self.set_csrf()
        res = self.client.post("/login?next=/lecturer/", data={"_csrf": CSRF, "username": ADMIN[0], "password": ADMIN[1]})
        self.assertEqual(res.status_code, 302)
        self.assertFalse(res.headers["Location"].startswith("/lecturer"))


class PromotionTests(PortalTestCase):
    """Level promotion when a new session starts."""

    def setUp(self):
        super().setUp()
        self.ids = {
            "good": self.add_student("CSC/2026/101", 100, score=70),     # promoted
            "final": self.add_student("CSC/2023/104", 400, score=70),    # CSC is a 4-year programme
            "probation": self.add_student("CSC/2025/202", 200, score=20),
            "inactive": self.add_student("CSC/2024/303", 300, register=False),
            "pending": self.add_student("CSC/2026/105", 100),           # registered, nothing published
        }
        self.login(ADMIN)
        self.post("/admin/sessions", {"name": "2027/2028", "start_date": "2027-10-04", "end_date": "2028-08-25"})

    def add_student(self, matric, level, score=None, register=True):
        conn = self.db()
        dept = conn.execute("SELECT department_id FROM department WHERE code = 'CSC'").fetchone()[0]
        sid = conn.execute("INSERT INTO student (matric_number, full_name, level, department_id) VALUES (?, ?, ?, ?)",
                           (matric, f"Student {matric}", level, dept)).lastrowid
        if register:
            course = conn.execute("SELECT course_id FROM course WHERE course_code = 'CSC 709'").fetchone()[0]
            term = conn.execute("SELECT term_id FROM term WHERE is_current = 1").fetchone()[0]
            reg = conn.execute("INSERT INTO registration (student_id, course_id, term_id) VALUES (?, ?, ?)",
                               (sid, course, term)).lastrowid
            if score is not None:
                conn.execute("INSERT INTO result (registration_id, score, status, published_at) "
                             "VALUES (?, ?, 'published', '2026-12-01')", (reg, score))
        conn.commit()
        conn.close()
        return sid

    def term_id(self, session, semester):
        return self.scalar("""SELECT t.term_id FROM term t JOIN academic_session s USING (session_id)
                              WHERE s.name = ? AND t.semester = ?""", (session, semester))

    def level(self, key):
        return self.scalar("SELECT level FROM student WHERE student_id = ?", (self.ids[key],))

    def reason(self, key):
        return self.scalar("SELECT reason FROM level_change WHERE student_id = ?", (self.ids[key],))

    def start_new_session(self):
        return self.post(f"/admin/terms/{self.term_id('2027/2028', 'First')}/current", follow_redirects=True)

    def test_each_rule(self):
        res = self.start_new_session()
        self.assertIn(b"1 promoted", res.data)
        self.assertEqual(self.level("good"), 200)
        for key in ("final", "probation", "inactive", "pending"):
            self.assertEqual(self.level(key), {"final": 400, "probation": 200, "inactive": 300, "pending": 100}[key])
        self.assertEqual({k: self.reason(k) for k in self.ids}, {
            "good": "promoted", "final": "final year", "probation": "probation",
            "inactive": "inactive", "pending": "no results"})
        self.assertEqual(self.scalar("SELECT reason FROM level_change lc JOIN student s USING (student_id) "
                                     "WHERE s.matric_number = 'CSC/2025/001'"), "postgraduate")
        self.assertEqual(self.scalar("SELECT level FROM student WHERE matric_number = 'CSC/2025/001'"), 700)

    def test_moving_back_and_forth_never_promotes_twice(self):
        self.start_new_session()
        self.post(f"/admin/terms/{self.term_id('2026/2027', 'Second')}/current")  # backwards: no promotion
        self.start_new_session()                                                # forwards again
        self.assertEqual(self.level("good"), 200)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM level_change WHERE student_id = ?", (self.ids["good"],)), 1)

    def test_moving_within_a_session_does_not_promote(self):
        self.post(f"/admin/terms/{self.term_id('2026/2027', 'Second')}/current")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM level_change"), 0)
        self.assertEqual(self.level("good"), 100)

    def test_undo_and_run_again(self):
        self.start_new_session()
        session = self.scalar("SELECT session_id FROM academic_session WHERE name = '2027/2028'")
        res = self.post(f"/admin/sessions/{session}/promote/undo", follow_redirects=True)
        self.assertIn(b"1 student moved back", res.data)
        self.assertEqual(self.level("good"), 100)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM level_change"), 0)
        self.post(f"/admin/sessions/{session}/promote")
        self.assertEqual(self.level("good"), 200)

    def test_undo_leaves_manual_level_changes_alone(self):
        self.start_new_session()
        conn = self.db()
        conn.execute("UPDATE student SET level = 300 WHERE student_id = ?", (self.ids["good"],))
        conn.commit()
        conn.close()
        session = self.scalar("SELECT session_id FROM academic_session WHERE name = '2027/2028'")
        self.post(f"/admin/sessions/{session}/promote/undo")
        self.assertEqual(self.level("good"), 300)

    def test_programme_length_controls_final_level(self):
        dept = self.scalar("SELECT department_id FROM department WHERE code = 'CSC'")
        self.post(f"/admin/departments/{dept}", {"name": "Computer Science", "code": "CSC",
                                                  "office_location": "Block A", "final_level": "500"})
        self.start_new_session()
        self.assertEqual(self.level("final"), 500)

    def test_only_the_current_session_can_be_promoted(self):
        old = self.scalar("SELECT session_id FROM academic_session WHERE name = '2025/2026'")
        res = self.post(f"/admin/sessions/{old}/promote", follow_redirects=True)
        self.assertIn(b"session that holds the current term", res.data)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM level_change"), 0)

    def test_database_rejects_inconsistent_decisions(self):
        session = self.scalar("SELECT session_id FROM academic_session WHERE name = '2027/2028'")
        conn = self.db()
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO level_change (student_id, session_id, old_level, new_level, reason) "
                         "VALUES (?, ?, 100, 300, 'promoted')", (self.ids["good"], session))
        conn.close()

    def test_student_sees_their_promotion(self):
        self.start_new_session()
        conn = self.db()
        conn.execute("INSERT INTO app_user (username, password_hash, role, student_id) "
                     "SELECT 'CSC/2026/101', password_hash, 'student', ? FROM app_user WHERE username = ?",
                     (self.ids["good"], STUDENT[0]))
        conn.commit()
        conn.close()
        self.client = self.app.test_client()
        self.login(("CSC/2026/101", STUDENT[1]))
        page = self.client.get("/student/").get_data(as_text=True)
        self.assertIn("Promoted from 100 to 200 Level for 2027/2028", page)

    def test_sessions_page_shows_report(self):
        self.start_new_session()
        page = self.client.get("/admin/terms").get_data(as_text=True)
        self.assertIn("Level promotion", page)
        self.assertIn("View report", page)


class MigrationTests(unittest.TestCase):
    """A database created by version 1 of the app is upgraded without losing data."""

    def test_v1_database_is_upgraded_in_place(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "v1.db")
        fixture = os.path.join(os.path.dirname(__file__), "fixtures", "schema_v1.sql")
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA foreign_keys = ON")
        with open(fixture, encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.executescript("""
            INSERT INTO department (name, code) VALUES ('Computer Science', 'CSC');
            INSERT INTO student (matric_number, full_name, level, department_id) VALUES ('A/1', 'Ann Ade', 700, 1);
            INSERT INTO course (course_code, course_title, credit_units, department_id) VALUES ('CSC 1', 'One', 3, 1);
            INSERT INTO term (session, semester, is_current, registration_open) VALUES
                ('2025/2026', 'First', 0, 0), ('2025/2026', 'Second', 0, 0), ('2026/2027', 'First', 1, 1);
            INSERT INTO registration (student_id, course_id, term_id) VALUES (1, 1, 1), (1, 1, 2);
            INSERT INTO result (registration_id, score, status, published_at) VALUES (1, 72, 'published', '2026-03-01');
        """)
        conn.commit()
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
        conn.close()

        create_app({"TESTING": True, "DATABASE": path, "SECRET_KEY": "test"})  # runs the migration

        conn = connect(path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        self.assertEqual(conn.execute("SELECT final_level FROM department").fetchone()[0], 400)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM level_change").fetchone()[0], 0)
        sess = conn.execute("SELECT name, start_date, end_date FROM academic_session ORDER BY name").fetchall()
        self.assertEqual([tuple(r) for r in sess], [("2025/2026", "2025-10-01", "2026-08-31"),
                                                    ("2026/2027", "2026-10-01", "2027-08-31")])
        terms = conn.execute("SELECT term_label, is_current, registration_open, results_locked "
                             "FROM v_term ORDER BY term_sort").fetchall()
        self.assertEqual([tuple(r) for r in terms], [
            ("2025/2026 First Semester", 0, 0, 1),
            ("2025/2026 Second Semester", 0, 0, 1),
            ("2026/2027 First Semester", 1, 1, 0),
            ("2026/2027 Second Semester", 0, 0, 0),   # filled in by the v3 step
        ])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM registration").fetchone()[0], 2)
        row = conn.execute("SELECT term_label, letter, results_locked FROM v_result_detail WHERE registration_id = 1").fetchone()
        self.assertEqual(tuple(row), ("2025/2026 First Semester", "A", 1))
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        with self.assertRaises(sqlite3.IntegrityError):  # the new lock triggers are live
            conn.execute("UPDATE result SET score = 10 WHERE registration_id = 1")
        conn.close()

        create_app({"TESTING": True, "DATABASE": path, "SECRET_KEY": "test"})  # second start: nothing to do


class GradingTests(PortalTestCase):
    def test_gpa_matches_manual_calculation(self):
        conn = self.db()
        sid = conn.execute("SELECT student_id FROM student WHERE matric_number = ?", (STUDENT[0],)).fetchone()[0]
        rows = conn.execute("""SELECT r.score, c.credit_units FROM registration r2
                               JOIN result r ON r.registration_id = r2.registration_id
                               JOIN course c ON c.course_id = r2.course_id
                               WHERE r2.student_id = ? AND r.status = 'published'""", (sid,)).fetchall()
        cgpa = conn.execute("SELECT cgpa FROM v_student_cgpa WHERE student_id = ?", (sid,)).fetchone()[0]
        conn.close()

        def point(score):
            return 5 if score >= 70 else 4 if score >= 60 else 3 if score >= 50 else 2 if score >= 45 else 1 if score >= 40 else 0

        units = sum(u for _, u in rows)
        expected = round(sum(point(s) * u for s, u in rows) / units, 2)
        self.assertAlmostEqual(cgpa, expected, places=2)

    def test_grade_boundaries(self):
        conn = self.db()
        got = {s: conn.execute("SELECT letter FROM grade_scale WHERE ? BETWEEN min_score AND max_score", (s,)).fetchone()[0]
               for s in (100, 70, 69, 60, 59, 50, 49, 45, 44, 40, 39, 0)}
        conn.close()
        self.assertEqual(got, {100: "A", 70: "A", 69: "B", 60: "B", 59: "C", 50: "C",
                               49: "D", 45: "D", 44: "E", 40: "E", 39: "F", 0: "F"})


if __name__ == "__main__":
    unittest.main()
