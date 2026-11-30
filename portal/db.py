"""SQLite connection handling and small query helpers.

The portal uses raw SQL (no ORM) so every query is visible and explainable.
"""
import re
import sqlite3

import click
from flask import current_app, g


def connect(path, readonly=False):
    """Open a connection with foreign keys enforced (SQLite has them OFF by default)."""
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.execute("PRAGMA query_only = ON")
    else:
        conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    """One connection per request, stored on Flask's `g`."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def query(sql, args=(), one=False):
    """Run a SELECT and return rows (or a single row with one=True)."""
    rows = get_db().execute(sql, args).fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=()):
    """Run one write statement and commit it (rolled back on error)."""
    conn = get_db()
    try:
        cur = conn.execute(sql, args)
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    return cur


def friendly_error(exc):
    """Turn a SQLite constraint error into a sentence a user can act on."""
    msg = str(exc)
    if msg.startswith("UNIQUE constraint failed:"):
        cols = msg.split(":", 1)[1].strip()
        if cols.startswith("registration."):
            return "You're already registered for this course this term."
        if cols.startswith("term."):
            return "That academic term already exists."
        if cols.startswith("academic_session."):
            return "That academic session already exists."
        field = cols.split(",")[0].split(".")[-1].replace("_", " ")
        if field == "username":
            field = "login ID (matric or staff number)"
        return f"That {field} is already in use."
    if "FOREIGN KEY constraint failed" in msg:
        return "This record is linked to other records, so it can't be removed or changed that way."
    if msg.startswith("CHECK constraint failed"):
        return "One of the values is outside the allowed range."
    if msg.startswith("NOT NULL constraint failed"):
        return "A required field is missing."
    # Trigger messages (RAISE) are already written for humans.
    return msg


def has_schema():
    row = get_db().execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'app_user'"
    ).fetchone()
    return row is not None


def init_schema():
    with current_app.open_resource("schema.sql") as f:
        get_db().executescript(f.read().decode("utf-8"))


# ------------------------------------------------------------- migrations
# The schema version lives in PRAGMA user_version. Databases made by an
# older version of the app are upgraded in place when the app starts, so
# nobody loses their data.

SCHEMA_VERSION = 4


def _schema_objects():
    """Split schema.sql into its CREATE statements, keyed by (kind, name)."""
    with current_app.open_resource("schema.sql") as f:
        text = f.read().decode("utf-8")
    objects, buf = {}, ""
    for line in text.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            body = re.sub(r"^(\s*--[^\n]*\n|\s*\n)+", "", buf).strip()
            m = re.match(r"CREATE\s+(?:UNIQUE\s+)?(TABLE|VIEW|TRIGGER|INDEX)\s+(\w+)", body, re.I)
            if m:
                objects[(m.group(1).lower(), m.group(2))] = body
            buf = ""
    return objects


def _migrate_to_v2(db):
    """v1 -> v2: academic_session table, term.session_id, results_locked, lock triggers.

    Uses SQLite's recommended table rebuild: create the new table, copy the
    rows, drop the old one, rename. Views and triggers are dropped first and
    recreated from schema.sql afterwards.
    """
    objects = _schema_objects()
    db.commit()
    db.execute("PRAGMA foreign_keys = OFF")  # only takes effect outside a transaction
    try:
        db.execute("BEGIN")
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'view'").fetchall():
            db.execute(f'DROP VIEW "{name}"')
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            db.execute(f'DROP TRIGGER "{name}"')

        db.execute(objects[("table", "academic_session")])
        # Old terms only knew the session name, so give each session typical dates
        # (October to August); the admin can correct them on the Sessions page.
        db.execute(
            "INSERT INTO academic_session (name, start_date, end_date) "
            "SELECT DISTINCT session, substr(session, 1, 4) || '-10-01', substr(session, 6, 4) || '-08-31' "
            "FROM term ORDER BY session")
        db.execute(objects[("table", "term")].replace("CREATE TABLE term (", "CREATE TABLE term_new (", 1))
        db.execute(
            "INSERT INTO term_new (term_id, session_id, semester, is_current, registration_open, "
            "                      results_locked, max_units) "
            "SELECT t.term_id, s.session_id, t.semester, t.is_current, "
            "       CASE WHEN t.is_current = 1 THEN t.registration_open ELSE 0 END, "
            "       CASE WHEN t.is_current = 1 THEN 0 ELSE 1 END, t.max_units "
            "FROM term t JOIN academic_session s ON s.name = t.session")
        db.execute("DROP TABLE term")
        db.execute("ALTER TABLE term_new RENAME TO term")

        for (kind, name), sql in objects.items():
            if kind == "index" and re.search(r"\bON\s+term\b", sql, re.I):
                db.execute(sql)
        for kind in ("view", "trigger"):  # dict order follows schema.sql, so views build in order
            for (k, name), sql in objects.items():
                if k == kind:
                    db.execute(sql)

        problems = db.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise sqlite3.IntegrityError(f"Migration left {len(problems)} broken foreign keys")
        db.execute("PRAGMA user_version = 2")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.execute("PRAGMA foreign_keys = ON")


def _migrate_to_v3(db):
    """v2 -> v3: every session has both a First and a Second semester.

    Older databases only had the semesters someone had created, so a session
    could be missing the semester you need to move into next.
    """
    with db:
        db.execute(
            """INSERT INTO term (session_id, semester)
               SELECT s.session_id, x.semester
               FROM academic_session s
               CROSS JOIN (SELECT 'First' AS semester UNION ALL SELECT 'Second') x
               WHERE NOT EXISTS (SELECT 1 FROM term t
                                 WHERE t.session_id = s.session_id AND t.semester = x.semester)""")
        db.execute("PRAGMA user_version = 3")


def _migrate_to_v4(db):
    """v3 -> v4: programme length on department, and the level_change table."""
    objects = _schema_objects()
    db.commit()
    try:
        db.execute("BEGIN")
        db.execute("ALTER TABLE department ADD COLUMN final_level INTEGER NOT NULL DEFAULT 400 "
                   "CHECK (final_level IN (400, 500, 600))")
        db.execute(objects[("table", "level_change")])
        db.execute(objects[("index", "ix_level_change_session")])
        db.execute("PRAGMA user_version = 4")
        db.commit()
    except Exception:
        db.rollback()
        raise


def migrate():
    db = get_db()
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version < 2:
        _migrate_to_v2(db)
    if version < 3:
        _migrate_to_v3(db)
    if version < 4:
        _migrate_to_v4(db)
    if version < SCHEMA_VERSION:
        current_app.logger.info("Database upgraded from schema version %s to %s.", version, SCHEMA_VERSION)


@click.command("init-db")
@click.option("--no-seed", is_flag=True, help="Create empty tables without demo data.")
def init_db_command(no_seed):
    """Drop and recreate all tables (and load demo data)."""
    init_schema()
    if not no_seed:
        from .seed import seed

        seed()
    click.echo("Database ready" + ("" if no_seed else " with demo data") + ".")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    # First run: build the database automatically so `python run.py` just works.
    with app.app_context():
        if not has_schema():
            init_schema()
            if app.config.get("AUTO_SEED", True):
                from .seed import seed

                seed()
        else:
            migrate()
        close_db()
