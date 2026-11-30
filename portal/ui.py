"""Template helpers: icons, navigation, filters."""
import json
from datetime import datetime

from flask import g, request, url_for
from markupsafe import Markup

from .services import current_term

# Stroke icons on a 24x24 grid (drawn for this project).
ICONS = {
    "home": '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
    "grid": '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/>'
            '<rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    "book": '<path d="M4 19V5.5A2.5 2.5 0 0 1 6.5 3H20v14H6.5A2.5 2.5 0 0 0 4 19.5 2.5 2.5 0 0 0 6.5 22H20"/><path d="M9 7h7"/>',
    "clipboard": '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 2.5h6v3H9z"/><path d="M9 11h6M9 15h4"/>',
    "award": '<circle cx="12" cy="9" r="6"/><path d="M8.5 13.9 7 22l5-3 5 3-1.5-8.1"/>',
    "calculator": '<rect x="5" y="2.5" width="14" height="19" rx="2.5"/><path d="M8.5 6.5h7v3h-7z"/>'
                  '<path d="M8.5 13h.01M12 13h.01M15.5 13h.01M8.5 17h.01M12 17h.01M15.5 17h.01"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/>'
             '<path d="M16 4.6a3.5 3.5 0 0 1 0 6.8"/><path d="M18 14.2a6.5 6.5 0 0 1 3.5 5.8"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "cap": '<path d="M2 9.5 12 5l10 4.5-10 4.5z"/><path d="M6 11.5V16c0 1.5 2.7 3 6 3s6-1.5 6-3v-4.5"/><path d="M22 9.5V15"/>',
    "building": '<path d="M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16"/><path d="M16 9h2a2 2 0 0 1 2 2v10"/>'
                '<path d="M2 21h20"/><path d="M8 7h4M8 11h4M8 15h4"/>',
    "calendar": '<rect x="3" y="4.5" width="18" height="16.5" rx="2"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4"/>',
    "database": '<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13"/>'
                '<path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    "terminal": '<rect x="2.5" y="4" width="19" height="16" rx="2.5"/><path d="m7 9 3 3-3 3M13 15h4"/>',
    "logout": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "edit": '<path d="M4 20h4L19 9a2.83 2.83 0 0 0-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
    "trash": '<path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="M6 7l1 13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-13"/>'
             '<path d="M9 7V4h6v3"/>',
    "key": '<circle cx="7.5" cy="15.5" r="4.5"/><path d="m10.7 12.3 9.3-9.3M17 6l3 3M14.5 8.5l2 2"/>',
    "lock": '<rect x="4.5" y="10.5" width="15" height="10.5" rx="2"/><path d="M8 10.5V7a4 4 0 0 1 8 0v3.5"/>',
    "unlock": '<rect x="4.5" y="10.5" width="15" height="10.5" rx="2"/><path d="M8 10.5V7a4 4 0 0 1 7.7-1.5"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "x": '<path d="M6 6l12 12M18 6 6 18"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4'
           'M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "moon": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    "chevron-right": '<path d="m9 6 6 6-6 6"/>',
    "chevron-left": '<path d="m15 6-6 6 6 6"/>',
    "arrow-right": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "chart": '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
    "send": '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M5 20h14"/>',
    "save": '<path d="M5 3h11l3 3v13a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2z"/><path d="M8 3v5h7V3"/><path d="M8 21v-6h8v6"/>',
    "printer": '<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v7H7z"/>',
    "download": '<path d="M12 4v12M7 11l5 5 5-5M5 20h14"/>',
    "history": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    "alert": '<path d="M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9.5v4M12 17h.01"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "eye-off": '<path d="M3 3l18 18"/><path d="M10.6 5.1A10.8 10.8 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-2.9 3.9'
               'M6.6 6.6C3.9 8.3 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
    "table": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 10v10"/>',
    "shield": '<path d="M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6z"/><path d="m9 12 2 2 4-4"/>',
    "play": '<path d="M7 4.5v15l12-7.5z"/>',
    "star": '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9z"/>',
    "trend": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "layers": '<path d="M12 3 2 8l10 5 10-5z"/><path d="m2 13 10 5 10-5"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
}


def icon(name, size=None, cls=""):
    body = ICONS.get(name, ICONS["info"])
    style = f' style="width:{size}px;height:{size}px"' if size else ""
    return Markup(f'<svg class="icon {cls}" viewBox="0 0 24 24" aria-hidden="true"{style}>{body}</svg>')


# ------------------------------------------------------------ navigation
# (label, endpoint, icon, short label for the mobile tab bar, extra endpoints that count as active)
NAV = {
    "student": [
        ("Dashboard", "student.dashboard", "home", "Home", ()),
        ("Course registration", "student.registration", "clipboard", "Register", ()),
        ("Results & transcript", "student.results", "award", "Results", ()),
        ("GPA calculator", "main.gpa_calculator", "calculator", "GPA", ()),
    ],
    "lecturer": [
        ("Dashboard", "lecturer.dashboard", "home", "Home", ("lecturer.course",)),
        ("Corrections log", "lecturer.audit", "history", "Log", ()),
        ("GPA calculator", "main.gpa_calculator", "calculator", "GPA", ()),
    ],
    "admin": [
        ("Overview", "admin.dashboard", "grid", "Overview", ()),
        ("Students", "admin.students", "cap", "Students", ()),
        ("Lecturers", "admin.lecturers", "users", "Lecturers", ()),
        ("Courses", "admin.courses", "book", "Courses", ()),
        ("Departments", "admin.departments", "building", "Depts", ()),
        ("Sessions & terms", "admin.terms", "calendar", "Sessions", ()),
        ("Database explorer", "admin.database", "database", "Database", ("admin.table",)),
        ("SQL console", "admin.sql", "terminal", "SQL", ()),
    ],
}
TABS = {
    "student": ["student.dashboard", "student.registration", "student.results", "main.gpa_calculator", "main.account"],
    "lecturer": ["lecturer.dashboard", "lecturer.audit", "main.gpa_calculator", "main.account"],
    "admin": ["admin.dashboard", "admin.students", "admin.courses", "admin.database"],
}
ROLE_LABEL = {"student": "Student", "lecturer": "Lecturer", "admin": "Administrator"}


def _nav_items(role):
    endpoint = request.endpoint
    items = []
    for label, ep, icon_name, short, extra in NAV[role]:
        items.append({"label": label, "url": url_for(ep), "icon": icon_name, "short": short,
                      "endpoint": ep, "active": endpoint == ep or endpoint in extra})
    return items


def _tab_items(role, nav):
    by_endpoint = {item["endpoint"]: item for item in nav}
    by_endpoint["main.account"] = {"label": "Account", "short": "Account", "icon": "user",
                                   "url": url_for("main.account"),
                                   "active": request.endpoint == "main.account"}
    return [by_endpoint[ep] for ep in TABS[role]]


def _me():
    user = g.user
    if user["role"] == "student" and g.student:
        s = g.student
        return {"name": s["full_name"], "sub": s["matric_number"], "first": s["full_name"].split()[0]}
    if user["role"] == "lecturer" and g.lecturer:
        l = g.lecturer
        name = f"{l['title']} {l['full_name']}" if l["title"] else l["full_name"]
        return {"name": name, "sub": l["staff_no"], "first": name}
    return {"name": "Registry Admin", "sub": user["username"], "first": "Admin"}


# --------------------------------------------------------------- filters

def initials(name):
    parts = [p for p in (name or "").replace(".", " ").split() if p.lower() not in {"dr", "prof", "mr", "mrs", "ms"}]
    return ((parts[0][0] if parts else "?") + (parts[-1][0] if len(parts) > 1 else "")).upper()


def _parse(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def format_dt(value, with_time=True):
    dt = _parse(value)
    if dt is None:
        return value or "—"
    return dt.strftime("%d %b %Y, %H:%M" if with_time else "%d %b %Y")


def ago(value):
    dt = _parse(value)
    if dt is None:
        return "never"
    seconds = int((datetime.now() - dt).total_seconds())
    if seconds < 60:
        return "just now"
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = seconds // size
            if unit == "day" and n > 30:
                return dt.strftime("%d %b %Y")
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


def term_short(session, semester=None):
    """'2025/2026', 'First' -> '25/26 · 1st'"""
    try:
        a, b = session.split("/")
        s = f"{a[2:]}/{b[2:]}"
    except (ValueError, AttributeError):
        s = session
    if semester:
        return f"{s} · {'1st' if semester == 'First' else '2nd'}"
    return s


def gp(value):
    return "—" if value is None else f"{value:.2f}"


def greeting():
    hour = datetime.now().hour
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"


def init_app(app):
    app.jinja_env.globals.update(icon=icon, greeting=greeting)
    app.jinja_env.filters.update(initials=initials, dt=format_dt, ago=ago, term_short=term_short,
                                 gp=gp, tojson_attr=lambda v: json.dumps(v))

    @app.context_processor
    def inject():
        ctx = {"current_term": None}
        user = g.get("user")
        if user:
            nav = _nav_items(user["role"])
            ctx.update(current_term=current_term(), me=_me(), nav_items=nav,
                       tab_items=_tab_items(user["role"], nav), role=user["role"],
                       role_label=ROLE_LABEL[user["role"]])
        return ctx
