-- =====================================================================
--  UniPortal — university database schema (SQLite, 3NF)
--
--  Entities : department, lecturer, student, course, academic_session,
--             term, registration, result, grade_scale, result_audit,
--             level_change, app_user
--  Rules    : enforced with PRIMARY/FOREIGN KEY, UNIQUE, CHECK,
--             a partial unique index and triggers.
--  Reports  : views v_term, v_result_detail, v_term_gpa, v_student_cgpa
--  Version  : 4 (stored in PRAGMA user_version; older databases are
--             upgraded in place by portal/db.py when the app starts)
-- =====================================================================

PRAGMA foreign_keys = OFF;

DROP VIEW    IF EXISTS v_student_cgpa;
DROP VIEW    IF EXISTS v_term_gpa;
DROP VIEW    IF EXISTS v_result_detail;
DROP VIEW    IF EXISTS v_term;
DROP TABLE   IF EXISTS app_user;
DROP TABLE   IF EXISTS level_change;
DROP TABLE   IF EXISTS result_audit;
DROP TABLE   IF EXISTS result;
DROP TABLE   IF EXISTS grade_scale;
DROP TABLE   IF EXISTS registration;
DROP TABLE   IF EXISTS term;
DROP TABLE   IF EXISTS academic_session;
DROP TABLE   IF EXISTS course;
DROP TABLE   IF EXISTS student;
DROP TABLE   IF EXISTS lecturer;
DROP TABLE   IF EXISTS department;

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------
--  Core entities
-- ---------------------------------------------------------------------

CREATE TABLE department (
    department_id   INTEGER PRIMARY KEY,
    name            TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    code            TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    office_location TEXT,
    -- last undergraduate level of the programme (400 = 4-year, 500 = 5-year ...)
    final_level     INTEGER NOT NULL DEFAULT 400 CHECK (final_level IN (400, 500, 600)),
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE lecturer (
    lecturer_id   INTEGER PRIMARY KEY,
    staff_no      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    title         TEXT    CHECK (title IN ('Mr.', 'Mrs.', 'Ms.', 'Dr.', 'Prof.')),
    full_name     TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    department_id INTEGER NOT NULL
                  REFERENCES department (department_id) ON DELETE RESTRICT,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE student (
    student_id    INTEGER PRIMARY KEY,
    matric_number TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    full_name     TEXT    NOT NULL,
    email         TEXT    UNIQUE COLLATE NOCASE,
    level         INTEGER NOT NULL DEFAULT 100
                  CHECK (level IN (100, 200, 300, 400, 500, 600, 700, 800)),
    department_id INTEGER NOT NULL
                  REFERENCES department (department_id) ON DELETE RESTRICT,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE course (
    course_id     INTEGER PRIMARY KEY,
    course_code   TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    course_title  TEXT    NOT NULL,
    credit_units  INTEGER NOT NULL CHECK (credit_units BETWEEN 1 AND 6),
    department_id INTEGER NOT NULL
                  REFERENCES department (department_id) ON DELETE RESTRICT,
    lecturer_id   INTEGER
                  REFERENCES lecturer (lecturer_id) ON DELETE SET NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- An academic session, e.g. "2026/2027", with its calendar dates.
-- Stored once; each of its semesters (terms) points here.
CREATE TABLE academic_session (
    session_id INTEGER PRIMARY KEY,
    name       TEXT    NOT NULL UNIQUE
               CHECK (name GLOB '[0-9][0-9][0-9][0-9]/[0-9][0-9][0-9][0-9]'),
    start_date TEXT    NOT NULL CHECK (date(start_date) = start_date),  -- YYYY-MM-DD
    end_date   TEXT    NOT NULL CHECK (date(end_date) = end_date),
    created_at TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    CHECK (end_date > start_date)
);

-- A semester within a session ("First" or "Second").
CREATE TABLE term (
    term_id           INTEGER PRIMARY KEY,
    session_id        INTEGER NOT NULL
                      REFERENCES academic_session (session_id) ON DELETE CASCADE,
    semester          TEXT    NOT NULL CHECK (semester IN ('First', 'Second')),
    is_current        INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0, 1)),
    registration_open INTEGER NOT NULL DEFAULT 0 CHECK (registration_open IN (0, 1)),
    results_locked    INTEGER NOT NULL DEFAULT 0 CHECK (results_locked IN (0, 1)),
    max_units         INTEGER NOT NULL DEFAULT 24 CHECK (max_units BETWEEN 1 AND 40),
    UNIQUE (session_id, semester),
    -- registration can only be open in the current term
    CHECK (is_current = 1 OR registration_open = 0)
);

-- Only one term can be the current term.
CREATE UNIQUE INDEX ux_term_single_current ON term (is_current) WHERE is_current = 1;

-- ---------------------------------------------------------------------
--  Registration (resolves the many-to-many student <-> course, per term)
-- ---------------------------------------------------------------------

CREATE TABLE registration (
    registration_id INTEGER PRIMARY KEY,
    student_id      INTEGER NOT NULL
                    REFERENCES student (student_id) ON DELETE CASCADE,
    course_id       INTEGER NOT NULL
                    REFERENCES course (course_id) ON DELETE RESTRICT,
    term_id         INTEGER NOT NULL
                    REFERENCES term (term_id) ON DELETE RESTRICT,
    registered_at   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (student_id, course_id, term_id)
);

CREATE INDEX ix_registration_course_term  ON registration (course_id, term_id);
CREATE INDEX ix_registration_student_term ON registration (student_id, term_id);

-- ---------------------------------------------------------------------
--  Grading
-- ---------------------------------------------------------------------

-- Data-driven grading scale (5-point scale). Change the rows, not the code.
CREATE TABLE grade_scale (
    letter      TEXT    PRIMARY KEY CHECK (letter IN ('A', 'B', 'C', 'D', 'E', 'F')),
    min_score   INTEGER NOT NULL CHECK (min_score BETWEEN 0 AND 100),
    max_score   INTEGER NOT NULL CHECK (max_score BETWEEN 0 AND 100),
    grade_point INTEGER NOT NULL CHECK (grade_point BETWEEN 0 AND 5),
    remark      TEXT    NOT NULL,
    CHECK (min_score <= max_score)
);

-- One result per registration (1 : 0..1). Grade is NOT stored: it depends
-- on score, not on the key, so it is derived in v_result_detail (3NF).
CREATE TABLE result (
    result_id       INTEGER PRIMARY KEY,
    registration_id INTEGER NOT NULL UNIQUE
                    REFERENCES registration (registration_id) ON DELETE CASCADE,
    score           INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    status          TEXT    NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'published')),
    published_at    TEXT,
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_by      INTEGER REFERENCES lecturer (lecturer_id) ON DELETE SET NULL,
    CHECK ((status = 'published') = (published_at IS NOT NULL))
);

-- Every change to an already-published score is recorded here (by trigger).
CREATE TABLE result_audit (
    audit_id   INTEGER PRIMARY KEY,
    result_id  INTEGER NOT NULL REFERENCES result (result_id) ON DELETE CASCADE,
    old_score  INTEGER NOT NULL,
    new_score  INTEGER NOT NULL,
    changed_by INTEGER REFERENCES lecturer (lecturer_id) ON DELETE SET NULL,
    changed_at TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- ---------------------------------------------------------------------
--  Level promotion
-- ---------------------------------------------------------------------

-- One row per student per session: the promotion decision made when the
-- session started (promoted, or held with a reason). UNIQUE makes sure a
-- student can never be promoted twice in the same session.
CREATE TABLE level_change (
    change_id  INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES student (student_id) ON DELETE CASCADE,
    session_id INTEGER NOT NULL REFERENCES academic_session (session_id) ON DELETE CASCADE,
    old_level  INTEGER NOT NULL,
    new_level  INTEGER NOT NULL,
    reason     TEXT    NOT NULL CHECK (reason IN ('promoted', 'final year', 'postgraduate',
                                                  'inactive', 'no results', 'probation')),
    changed_at TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (student_id, session_id),
    CHECK ((reason = 'promoted' AND new_level = old_level + 100) OR
           (reason <> 'promoted' AND new_level = old_level))
);

CREATE INDEX ix_level_change_session ON level_change (session_id);

-- ---------------------------------------------------------------------
--  Login accounts and roles
-- ---------------------------------------------------------------------

CREATE TABLE app_user (
    user_id              INTEGER PRIMARY KEY,
    username             TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash        TEXT    NOT NULL,
    role                 TEXT    NOT NULL CHECK (role IN ('admin', 'lecturer', 'student')),
    student_id           INTEGER UNIQUE REFERENCES student (student_id)   ON DELETE CASCADE,
    lecturer_id          INTEGER UNIQUE REFERENCES lecturer (lecturer_id) ON DELETE CASCADE,
    is_active            INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
    failed_logins        INTEGER NOT NULL DEFAULT 0,
    locked_until         TEXT,
    last_login_at        TEXT,
    created_at           TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    -- each role links to exactly the right profile
    CHECK (
        (role = 'admin'    AND student_id IS NULL     AND lecturer_id IS NULL) OR
        (role = 'student'  AND student_id IS NOT NULL AND lecturer_id IS NULL) OR
        (role = 'lecturer' AND lecturer_id IS NOT NULL AND student_id IS NULL)
    )
);

-- ---------------------------------------------------------------------
--  Triggers (business rules the database itself guarantees)
-- ---------------------------------------------------------------------

-- 1. A student cannot exceed the term's credit-unit limit.
CREATE TRIGGER trg_registration_credit_cap
BEFORE INSERT ON registration
WHEN (
    SELECT COALESCE(SUM(c.credit_units), 0)
    FROM registration r
    JOIN course c ON c.course_id = r.course_id
    WHERE r.student_id = NEW.student_id AND r.term_id = NEW.term_id
) + (SELECT credit_units FROM course WHERE course_id = NEW.course_id)
  > (SELECT max_units FROM term WHERE term_id = NEW.term_id)
BEGIN
    SELECT RAISE(ABORT, 'This would take you over the credit-unit limit for the term.');
END;

-- 2. A course cannot be dropped once its result is published.
CREATE TRIGGER trg_registration_keep_published
BEFORE DELETE ON registration
WHEN EXISTS (
    SELECT 1 FROM result
    WHERE registration_id = OLD.registration_id AND status = 'published'
)
BEGIN
    SELECT RAISE(ABORT, 'A course with a published result cannot be removed.');
END;

-- 3. A published result can never go back to draft.
CREATE TRIGGER trg_result_no_unpublish
BEFORE UPDATE OF status ON result
WHEN OLD.status = 'published' AND NEW.status <> 'published'
BEGIN
    SELECT RAISE(ABORT, 'A published result cannot be moved back to draft.');
END;

-- 4. Corrections to published scores are logged automatically.
CREATE TRIGGER trg_result_audit
AFTER UPDATE OF score ON result
WHEN OLD.status = 'published' AND NEW.score <> OLD.score
BEGIN
    INSERT INTO result_audit (result_id, old_score, new_score, changed_by)
    VALUES (NEW.result_id, OLD.score, NEW.score, NEW.updated_by);
END;

-- 5-7. Results in a locked term cannot be added, changed or removed.
--      A term is locked automatically when it stops being the current term;
--      only the admin can unlock it again.
CREATE TRIGGER trg_result_locked_insert
BEFORE INSERT ON result
WHEN (SELECT t.results_locked FROM registration r JOIN term t ON t.term_id = r.term_id
      WHERE r.registration_id = NEW.registration_id) = 1
BEGIN
    SELECT RAISE(ABORT, 'Results for this term are locked.');
END;

CREATE TRIGGER trg_result_locked_update
BEFORE UPDATE ON result
WHEN (SELECT t.results_locked FROM registration r JOIN term t ON t.term_id = r.term_id
      WHERE r.registration_id = OLD.registration_id) = 1
BEGIN
    SELECT RAISE(ABORT, 'Results for this term are locked.');
END;

CREATE TRIGGER trg_result_locked_delete
BEFORE DELETE ON result
WHEN (SELECT t.results_locked FROM registration r JOIN term t ON t.term_id = r.term_id
      WHERE r.registration_id = OLD.registration_id) = 1
BEGIN
    SELECT RAISE(ABORT, 'Results for this term are locked.');
END;

-- ---------------------------------------------------------------------
--  Views
-- ---------------------------------------------------------------------

-- A term with its session details (what the app reads instead of `term`).
CREATE VIEW v_term AS
SELECT
    t.term_id,
    t.session_id,
    s.name                                     AS session,
    t.semester,
    s.name || ' ' || t.semester || ' Semester' AS term_label,
    s.name || '-' || t.semester                AS term_sort,
    t.is_current,
    t.registration_open,
    t.results_locked,
    t.max_units,
    s.start_date                               AS session_start,
    s.end_date                                 AS session_end
FROM term t
JOIN academic_session s ON s.session_id = t.session_id;

-- Everything about one registration, with the derived grade.
CREATE VIEW v_result_detail AS
SELECT
    r.registration_id,
    r.student_id,
    r.course_id,
    r.term_id,
    s.matric_number,
    s.full_name                                   AS student_name,
    c.course_code,
    c.course_title,
    c.credit_units,
    c.lecturer_id,
    COALESCE(l.title || ' ', '') || l.full_name   AS lecturer_name,
    t.session_id,
    t.session,
    t.semester,
    t.term_label,
    t.term_sort,
    t.results_locked,
    res.result_id,
    res.score,
    res.status,
    res.published_at,
    g.letter,
    g.grade_point,
    g.remark,
    g.grade_point * c.credit_units                AS quality_points
FROM registration r
JOIN student s       ON s.student_id = r.student_id
JOIN course c        ON c.course_id  = r.course_id
JOIN v_term t        ON t.term_id    = r.term_id
LEFT JOIN lecturer l ON l.lecturer_id = c.lecturer_id
LEFT JOIN result res ON res.registration_id = r.registration_id
LEFT JOIN grade_scale g ON res.score BETWEEN g.min_score AND g.max_score;

-- GPA per student per term (published results only).
CREATE VIEW v_term_gpa AS
SELECT
    student_id,
    term_id,
    session,
    semester,
    term_label,
    term_sort,
    SUM(credit_units)                                       AS units,
    SUM(quality_points)                                     AS quality_points,
    ROUND(1.0 * SUM(quality_points) / SUM(credit_units), 2) AS gpa
FROM v_result_detail
WHERE status = 'published'
GROUP BY student_id, term_id;

-- Cumulative GPA per student (students with no results get NULL).
CREATE VIEW v_student_cgpa AS
SELECT
    s.student_id,
    s.matric_number,
    s.full_name,
    s.department_id,
    COALESCE(SUM(v.credit_units), 0)                                    AS units,
    COALESCE(SUM(v.quality_points), 0)                                  AS quality_points,
    ROUND(1.0 * SUM(v.quality_points) / NULLIF(SUM(v.credit_units), 0), 2) AS cgpa
FROM student s
LEFT JOIN v_result_detail v
       ON v.student_id = s.student_id AND v.status = 'published'
GROUP BY s.student_id;

-- ---------------------------------------------------------------------
--  Reference data
-- ---------------------------------------------------------------------

INSERT INTO grade_scale (letter, min_score, max_score, grade_point, remark) VALUES
    ('A', 70, 100, 5, 'Excellent'),
    ('B', 60,  69, 4, 'Very good'),
    ('C', 50,  59, 3, 'Good'),
    ('D', 45,  49, 2, 'Fair'),
    ('E', 40,  44, 1, 'Pass'),
    ('F',  0,  39, 0, 'Fail');

PRAGMA user_version = 4;
