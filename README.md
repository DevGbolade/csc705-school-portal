# UniPortal: University Database Management System

A web portal for managing **students, lecturers, departments, courses, course
registrations and examination results**. It's built with **Python, Flask and
SQLite** using raw SQL, so all the database work is visible.

- **Login and roles.** There are three roles: student, lecturer and admin. Each
  role sees only its own area.
- **Grades.** Scores become letter grades A–F and grade points on the 5-point
  scale.
- **GPA and CGPA.** Calculated by the database itself (in SQL views), with the
  class of degree.
- **GPA calculator.** A "what-if" planner with a projected CGPA.
- **Academic sessions.** Each session has its own dates and a First and Second
  semester. When a semester ends, its results lock, and only the admin can
  unlock them.
- **Level promotion.** When a new session starts, eligible undergraduates move
  up one level (100 → 200 …). Every decision is recorded with its reason, and
  the admin can undo it.
- **App-like interface.** Pages change without full reloads, and there's a
  mobile tab bar, bottom-sheet dialogs, notifications and dark mode.

---

## 1. Run it

You need Python 3.9 or newer.

**Windows (PowerShell)**
```powershell
cd school-portal
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

**macOS / Linux**
```bash
cd school-portal
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

Then open **http://127.0.0.1:5050**.

The database (`instance/portal.db`) is created and filled with demo data the first
time you run the app. To reset it to the demo data at any time:

```bash
flask --app portal init-db            # recreate tables and demo data
flask --app portal init-db --no-seed  # empty tables only
```

**Upgrades keep your data.** The schema version is stored in `PRAGMA user_version`.
If a database was made by an older version of the app, it's upgraded in place
when the app starts (see `migrate()` in `portal/db.py`). Versions 1 → 4 added
sessions, locked results, both semesters per session, then level promotion. Your registrations and
results are kept.

To use port 5000 instead: `PORT=5000 python run.py` (on Windows: `set PORT=5000`).
To show your own university's name: `SCHOOL_NAME="My University" python run.py`.

### Demo accounts

| Role | Login ID | Password |
|---|---|---|
| Admin | `admin` | `Admin@123` |
| Lecturer (Dr. Ngozi Eze, teaches CSC 705) | `CSC/STF/001` | `Lecturer@123` |
| Student (Amaka Obiora) | `CSC/2025/001` | `Student@123` |
| Every other seeded account | their matric / staff number | `Password@123` |

The login page has one-click demo buttons. To hide them, run with `DEMO_MODE=0`.

### Tests

```bash
python -m unittest discover -s tests -v
```

There are 49 tests. They cover login, lockout, CSRF, keeping each role in its
own area, registration rules, draft → publish → correction, session and term
management, locked results, level promotion, the database upgrade, the read-only
SQL console and the GPA maths.

---

## 2. What each role can do

| Student | Lecturer | Admin |
|---|---|---|
| Dashboard with CGPA ring, GPA per term and this term's courses | Dashboard with every assigned course and how far publishing has got | Overview: totals, grade spread, students by department, top students, recent corrections |
| Register for or drop courses in the current term (credit-unit meter) | Gradebook: type scores, see the grade update as you type, **Save draft** / **Publish** | Add, edit and remove departments, students, lecturers and courses |
| Results & transcript: grade, GP and QP per course; GPA and CGPA per term; printable | Edit a published score: the correction is logged automatically | Create login accounts, set temporary passwords, enable or disable sign-in |
| GPA calculator with projected CGPA | Corrections log, CSV export | **Sessions & terms:** create sessions, set the current semester, open or close registration, lock or unlock results, run or undo level promotion |
| Sees "Promoted from 100 to 200 Level" on their dashboard | | Sets each department's programme length (4, 5 or 6 years) |
| Each term is marked *Final* once its results lock | Locked terms are read-only | Database explorer (live schema, triggers, indexes) and a read-only SQL console |

---

## 3. Database design

### Entities and relationships

```
DEPARTMENT   1 ── N    STUDENT
DEPARTMENT   1 ── N    LECTURER
DEPARTMENT   1 ── N    COURSE
LECTURER     1 ── N    COURSE          (assigned lecturer)
STUDENT      M ── N    COURSE          resolved by REGISTRATION, per TERM
ACADEMIC_SESSION 1 ── 2 TERM          (First and Second semester)
TERM         1 ── N    REGISTRATION
REGISTRATION 1 ── 0..1 RESULT
RESULT       1 ── N    RESULT_AUDIT    (corrections after publishing)
STUDENT      1 ── N    LEVEL_CHANGE    (one promotion decision per session)
ACADEMIC_SESSION 1 ── N LEVEL_CHANGE
APP_USER     1 ── 0..1 STUDENT | LECTURER   (login account)
GRADE_SCALE  — lookup: score range → letter, grade point
```

### Tables (full SQL in `portal/schema.sql`)

| Table | Key columns | Notes |
|---|---|---|
| `department` | `department_id` PK, `name` UQ, `code` UQ, `final_level` | `final_level` 400/500/600 = programme length |
| `lecturer` | `lecturer_id` PK, `staff_no` UQ, `email` UQ, `department_id` FK | |
| `student` | `student_id` PK, `matric_number` UQ, `level` CHECK, `department_id` FK | |
| `course` | `course_id` PK, `course_code` UQ, `credit_units` CHECK 1–6, `department_id` FK, `lecturer_id` FK | |
| `academic_session` | `session_id` PK, `name` UQ (e.g. `2026/2027`), `start_date`, `end_date` | CHECKs: valid dates, end after start |
| `term` | `term_id` PK, `session_id` FK, UQ(`session_id`, `semester`), `is_current`, `registration_open`, `results_locked`, `max_units` | A partial unique index allows only **one** current term. A CHECK allows registration to be open only in the current term |
| `registration` | `registration_id` PK, `student_id` FK, `course_id` FK, `term_id` FK, UQ(student, course, term) | |
| `result` | `result_id` PK, `registration_id` FK UQ, `score` CHECK 0–100, `status` draft/published | |
| `grade_scale` | `letter` PK, `min_score`, `max_score`, `grade_point` | A 70–100 (5) · B 60–69 (4) · C 50–59 (3) · D 45–49 (2) · E 40–44 (1) · F 0–39 (0) |
| `result_audit` | `audit_id` PK, `result_id` FK, `old_score`, `new_score`, `changed_by` FK | Filled by a trigger |
| `level_change` | `change_id` PK, `student_id` FK, `session_id` FK, UQ(student, session), `old_level`, `new_level`, `reason` | A CHECK makes `new_level = old_level + 100` only when the reason is `promoted` |
| `app_user` | `user_id` PK, `username` UQ, `password_hash`, `role`, `student_id` / `lecturer_id` FK | CHECK makes sure each role links to the right profile |

### Normalisation (3NF)

- **Sessions and terms are their own tables.** A session's name and dates are
  stored once in `academic_session`. Each semester row points to it, and each
  registration points to its semester. Renaming a session (for example
  correcting a typo) updates every semester and transcript at once, with no
  rows left out of date.
- **The grade isn't stored.** It depends on the score, not on the key (a
  transitive dependency), so the `v_result_detail` view derives it by joining
  `grade_scale`.
- **The result is separate from the registration.** A registration exists before
  any score, so splitting them (1 : 0..1) keeps empty columns out of
  `registration` and matches the draft → published lifecycle.
- **Lecturer and department names are stored once.** Other tables refer to them
  by foreign key only.

### Business rules the database enforces

| Rule | How |
|---|---|
| No duplicate registration in a term | `UNIQUE (student_id, course_id, term_id)` |
| A student can't go over the term's credit-unit limit | Trigger `trg_registration_credit_cap` |
| A course with a published result can't be dropped (or its student deleted) | Trigger `trg_registration_keep_published` |
| A published result can't go back to draft | Trigger `trg_result_no_unpublish` |
| Every change to a published score is logged | Trigger `trg_result_audit` |
| Results in a locked term can't be added, changed or cleared | Triggers `trg_result_locked_insert` / `_update` / `_delete` |
| Registration can only be open in the current term | `CHECK (is_current = 1 OR registration_open = 0)` on `term` |
| A student is promoted at most once per session | `UNIQUE (student_id, session_id)` on `level_change` |
| Only one current term | Partial unique index `ux_term_single_current` |
| Departments, courses and terms that are in use can't be deleted | `ON DELETE RESTRICT` foreign keys |
| Scores 0–100, units 1–6, valid levels and roles | `CHECK` constraints |

### Views

- `v_term` gives each semester with its session name and dates. The app reads
  terms through this view.
- `v_result_detail` gives every registration with its student, course, term,
  lecturer, score, **letter**, **grade point** and **quality points**.
- `v_term_gpa` gives GPA per student per term: `SUM(gp × units) / SUM(units)`.
- `v_student_cgpa` gives the cumulative GPA per student.

### Report queries

`portal/queries.sql` has 13 named queries: transcript, GPA per term, CGPA
ranking with class of degree, class list, lecturer workload, students per
department, score statistics, grade distribution (a pivot), results still to
publish, corrections audit, credit-unit load, a sessions-and-terms overview and a level promotion report. You can run any of them from
**Admin → SQL console**.

### How academic sessions work

1. The admin creates a session (for example 2027/2028, 4 Oct 2027 to 25 Aug
   2028). Its First and Second semesters are created at the same time.
2. **Make current** moves the school into a semester. The old current semester
   closes registration and its results lock, both in one transaction.
3. **Open registration** lets students add and drop courses. **Close
   registration** ends add/drop.
4. Lecturers enter and publish scores for the current semester. Older
   semesters are read-only.
5. If a past result needs correcting, the admin **unlocks** that semester, the
   lecturer makes the change (logged in `result_audit`), and the admin locks it
   again.

### How level promotion works

Promotion runs automatically when the admin moves into the **first current
semester of a later session** (for example from 2026/2027 Second to 2027/2028
First). Moving back to an older session, or between semesters of the same
session, never promotes anyone.

For each student, the first rule that matches decides the outcome:

| Rule | Outcome |
|---|---|
| Level is 700 or 800 | **Held**, postgraduate levels don't advance yearly |
| Level has reached the department's final level (for example 400 for a 4-year programme) | **Held**, final year |
| No course registrations in the previous session | **Held**, inactive |
| No published results at all | **Held**, no results yet |
| CGPA below 1.00 | **Held**, probation |
| Otherwise | **Promoted** to the next level (+100) |

Every decision is saved in `level_change`, once per student per session. On the
Sessions page the admin can **view the report**, **undo** the promotion (students
go back unless their level was changed by hand since), and **run** it again, for
example after late results are published. The rules are one SQL `CASE`
expression in `portal/services.py` (`_PROMOTION_SQL`).

---

## 4. Security and authorisation

- Passwords are hashed with Werkzeug (scrypt) and never stored in plain text.
- The session is cleared when you sign in (to prevent session fixation). Cookies
  are HTTP-only with SameSite=Lax.
- Every form has a CSRF token, checked on every POST.
- After 5 failed sign-ins the account is locked for 5 minutes.
- Accounts created or reset by the admin must choose a new password at their
  first sign-in.
- **Role checks:** each section (`/student`, `/lecturer`, `/admin`) has a guard
  that returns 403 to the other roles.
- **Ownership checks:** lecturers can only open and grade courses assigned to
  them. Students can only drop their own registrations.
- Students never see draft scores.
- Results in a locked semester can't be changed, even through direct SQL,
  because triggers block it.
- After signing in, a `next` link is followed only if it belongs to the
  user's own area. An admin following a lecturer link goes to the admin home,
  not a 403 page.
- The SQL console uses a read-only connection plus an authorizer that allows
  only `SELECT`. Password hashes are hidden in the database explorer.

---

## 5. Project layout

```
school-portal/
├── run.py                 start the server
├── requirements.txt
├── portal/
│   ├── __init__.py        app factory, error pages
│   ├── schema.sql         tables, triggers, views, grade scale
│   ├── queries.sql        report queries
│   ├── seed.py            demo data
│   ├── db.py              SQLite connection + helpers
│   ├── auth.py            login, roles, CSRF, lockout
│   ├── services.py        GPA / transcript / class-of-degree logic
│   ├── ui.py              icons, navigation, template filters
│   ├── views/             student.py, lecturer.py, admin.py, main.py
│   ├── templates/         Jinja pages
│   └── static/            app.css (design system), app.js (app-like navigation)
└── tests/test_portal.py
```
