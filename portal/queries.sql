-- Report queries for the university portal.
-- Each block starts with "-- name:" so the admin SQL console can list it.
-- Run them in the app (Admin > SQL console) or in the sqlite3 shell.

-- name: Student transcript
-- Grades, grade points and quality points for one student, oldest term first.
SELECT term_label, course_code, course_title, credit_units AS units,
       score, letter AS grade, grade_point, quality_points
FROM v_result_detail
WHERE matric_number = 'CSC/2025/001' AND status = 'published'
ORDER BY term_sort, course_code;

-- name: GPA per term
-- Term GPA = SUM(grade point x units) / SUM(units), from the v_term_gpa view.
SELECT s.matric_number, s.full_name, t.term_label, t.units, t.quality_points, t.gpa
FROM v_term_gpa t
JOIN student s ON s.student_id = t.student_id
WHERE s.matric_number = 'CSC/2025/001'
ORDER BY t.term_sort;

-- name: CGPA ranking with class of degree
-- Cumulative GPA for every student, with the class of degree worked out in SQL.
SELECT matric_number, full_name, units, quality_points, cgpa,
       CASE
           WHEN cgpa >= 4.50 THEN 'First Class'
           WHEN cgpa >= 3.50 THEN 'Second Class Upper'
           WHEN cgpa >= 2.40 THEN 'Second Class Lower'
           WHEN cgpa >= 1.50 THEN 'Third Class'
           WHEN cgpa >= 1.00 THEN 'Pass'
           ELSE 'Fail'
       END AS class_of_degree
FROM v_student_cgpa
WHERE cgpa IS NOT NULL
ORDER BY cgpa DESC;

-- name: Class list for CSC 705 (current term)
-- Everyone registered for one course in the current term, with result status.
SELECT s.matric_number, s.full_name, d.code AS dept,
       COALESCE(res.status, 'not scored') AS status, res.score
FROM registration r
JOIN student s    ON s.student_id = r.student_id
JOIN department d ON d.department_id = s.department_id
JOIN course c     ON c.course_id = r.course_id
JOIN term t       ON t.term_id = r.term_id
LEFT JOIN result res ON res.registration_id = r.registration_id
WHERE c.course_code = 'CSC 705' AND t.is_current = 1
ORDER BY s.full_name;

-- name: Lecturer workload this term
-- Courses each lecturer teaches and how many students registered for them.
SELECT COALESCE(l.title || ' ', '') || l.full_name AS lecturer,
       COUNT(DISTINCT c.course_id)  AS courses,
       COUNT(r.registration_id)     AS students
FROM lecturer l
LEFT JOIN course c       ON c.lecturer_id = l.lecturer_id
LEFT JOIN registration r ON r.course_id = c.course_id
                        AND r.term_id = (SELECT term_id FROM term WHERE is_current = 1)
GROUP BY l.lecturer_id
ORDER BY students DESC;

-- name: Students per department
SELECT d.name AS department, d.code, COUNT(s.student_id) AS students
FROM department d
LEFT JOIN student s ON s.department_id = d.department_id
GROUP BY d.department_id
ORDER BY students DESC;

-- name: Score statistics per course
-- Average, highest, lowest and pass rate of published scores, all terms.
SELECT course_code, course_title,
       COUNT(*)                    AS scored,
       ROUND(AVG(score), 1)        AS average,
       MAX(score)                  AS highest,
       MIN(score)                  AS lowest,
       ROUND(100.0 * SUM(grade_point > 0) / COUNT(*), 1) AS pass_rate_pct
FROM v_result_detail
WHERE status = 'published'
GROUP BY course_id
ORDER BY average DESC;

-- name: Grade distribution per course
-- A pivot table built with conditional aggregation.
SELECT course_code,
       SUM(letter = 'A') AS A, SUM(letter = 'B') AS B, SUM(letter = 'C') AS C,
       SUM(letter = 'D') AS D, SUM(letter = 'E') AS E, SUM(letter = 'F') AS F
FROM v_result_detail
WHERE status = 'published'
GROUP BY course_id
ORDER BY course_code;

-- name: Registrations still waiting for a published result
SELECT term_label, course_code, matric_number, student_name,
       COALESCE(status, 'not scored') AS status
FROM v_result_detail
WHERE status IS NULL OR status = 'draft'
ORDER BY term_sort DESC, course_code, student_name;

-- name: Corrections audit trail
-- Every change made to a score after it was published (filled by a trigger).
SELECT a.changed_at, c.course_code, s.matric_number, s.full_name,
       a.old_score, a.new_score,
       COALESCE(l.title || ' ', '') || l.full_name AS changed_by
FROM result_audit a
JOIN result res      ON res.result_id = a.result_id
JOIN registration r  ON r.registration_id = res.registration_id
JOIN student s       ON s.student_id = r.student_id
JOIN course c        ON c.course_id = r.course_id
LEFT JOIN lecturer l ON l.lecturer_id = a.changed_by
ORDER BY a.changed_at DESC;

-- name: Credit-unit load this term
-- Units each student has registered in the current term, against the limit.
SELECT s.matric_number, s.full_name, SUM(c.credit_units) AS units, t.max_units
FROM registration r
JOIN student s ON s.student_id = r.student_id
JOIN course c  ON c.course_id = r.course_id
JOIN term t    ON t.term_id = r.term_id
WHERE t.is_current = 1
GROUP BY s.student_id
ORDER BY units DESC;

-- name: Sessions and terms overview
-- Each session's dates and semesters, with registrations and whether results are locked.
SELECT s.name AS session, s.start_date, s.end_date, t.semester,
       CASE WHEN t.is_current = 1 THEN 'current' ELSE '' END    AS current,
       CASE WHEN t.results_locked = 1 THEN 'locked' ELSE 'open' END AS results,
       COUNT(r.registration_id) AS registrations
FROM academic_session s
JOIN term t ON t.session_id = s.session_id
LEFT JOIN registration r ON r.term_id = t.term_id
GROUP BY t.term_id
ORDER BY s.name DESC, t.semester DESC;

-- name: Level promotion report
-- Every promotion decision per session: who moved up, who was held and why.
SELECT a.name AS session, s.matric_number, s.full_name, lc.old_level, lc.new_level, lc.reason, lc.changed_at
FROM level_change lc
JOIN student s          ON s.student_id = lc.student_id
JOIN academic_session a ON a.session_id = lc.session_id
ORDER BY a.name DESC, lc.reason = 'promoted' DESC, s.full_name;
