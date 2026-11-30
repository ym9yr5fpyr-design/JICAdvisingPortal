"""Shared helpers: auth decorators, formatting, slot logic."""
from datetime import date, datetime, timedelta
from functools import wraps

from flask import g, session, redirect, url_for, flash, request, abort

from database import query, execute, log_action, notify, WORK_DAYS


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
def login_required(role=None):
    def deco(view):
        @wraps(view)
        def wrapped(*a, **kw):
            if g.user is None:
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("login", next=request.path))
            if role and g.user["role"] != role:
                flash("You do not have permission to open that page.", "error")
                return redirect(url_for("home_for_role"))
            return view(*a, **kw)
        return wrapped
    return deco


def load_user():
    g.user, g.student, g.advisor = None, None, None
    uid = session.get("user_id")
    if not uid:
        return
    user = query("SELECT * FROM user WHERE user_id=? AND status='active'", (uid,), one=True)
    if not user:
        session.clear()
        return
    g.user = user
    if user["role"] == "student":
        g.student = query("SELECT * FROM student WHERE user_id=?", (uid,), one=True)
    elif user["role"] == "advisor":
        g.advisor = query("SELECT * FROM advisor WHERE user_id=?", (uid,), one=True)


# --------------------------------------------------------------------------- #
# Formatting (registered as Jinja filters)
# --------------------------------------------------------------------------- #
def fmt_date(value, style="long"):
    if not value:
        return ""
    d = value if isinstance(value, date) else datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    if style == "short":
        return d.strftime("%d %b")
    if style == "day":
        return d.strftime("%a")
    if style == "num":
        return d.strftime("%d")
    if style == "month":
        return d.strftime("%b")
    return d.strftime("%a, %d %b %Y")


def fmt_time(value):
    if not value:
        return ""
    t = datetime.strptime(str(value)[:5], "%H:%M")
    return t.strftime("%I:%M %p").lstrip("0")


def fmt_dt(value):
    if not value:
        return ""
    try:
        dt = datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
        return dt.strftime("%d %b %Y, %I:%M %p")
    except ValueError:
        return fmt_date(value)


def rel_day(value):
    d = datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    diff = (d - date.today()).days
    if diff == 0:
        return "Today"
    if diff == 1:
        return "Tomorrow"
    if diff == -1:
        return "Yesterday"
    if 0 < diff < 7:
        return f"In {diff} days"
    if -7 < diff < 0:
        return f"{-diff} days ago"
    return fmt_date(d, "short")


def initials(first, last=""):
    return ((first or " ")[0] + (last or " ")[0]).upper().strip()


# --------------------------------------------------------------------------- #
# Domain helpers
# --------------------------------------------------------------------------- #
def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def is_future_slot(d, t):
    now = datetime.now()
    return datetime.strptime(f"{d} {t}", "%Y-%m-%d %H:%M") > now


def upcoming_work_days(n=10):
    out, d = [], date.today()
    while len(out) < n:
        if d.weekday() in WORK_DAYS:
            out.append(d)
        d += timedelta(days=1)
    return out


def open_slots(advisor_id, day):
    rows = query("SELECT * FROM availability WHERE advisor_id=? AND date=? ORDER BY start_time",
                 (advisor_id, day))
    return [dict(r, past=not is_future_slot(r["date"], r["start_time"])) for r in rows]


def free_slot_counts(advisor_id, days):
    counts = {}
    for d in days:
        rows = open_slots(advisor_id, d.isoformat())
        counts[d.isoformat()] = sum(1 for r in rows if r["status"] == "available" and not r["past"])
    return counts


def student_full(student_id):
    return query("""SELECT s.*, u.first_name, u.last_name, u.email, u.status AS user_status, u.user_id AS uid,
                           au.first_name AS adv_first, au.last_name AS adv_last, a.office AS adv_office,
                           a.phone AS adv_phone, a.email AS adv_email
                    FROM student s JOIN user u ON u.user_id = s.user_id
                    LEFT JOIN advisor a ON a.advisor_id = s.advisor_id
                    LEFT JOIN user au ON au.user_id = a.user_id
                    WHERE s.student_id = ?""", (student_id,), one=True)


def degree_progress(student_id):
    rows = query("SELECT * FROM degree_plan WHERE student_id=? ORDER BY semester, course_code", (student_id,))
    total = sum(r["credits"] for r in rows) or 1
    done = sum(r["credits"] for r in rows if r["completion_status"] == "Completed")
    inprog = sum(r["credits"] for r in rows if r["completion_status"] == "In Progress")
    return {
        "rows": rows,
        "total": total,
        "done": done,
        "in_progress": inprog,
        "remaining": total - done - inprog,
        "pct": round(done * 100 / total),
        "count_done": sum(1 for r in rows if r["completion_status"] == "Completed"),
        "count_inprog": sum(1 for r in rows if r["completion_status"] == "In Progress"),
        "count_rem": sum(1 for r in rows if r["completion_status"] == "Remaining"),
    }


def appointment_full(appointment_id):
    return query("""SELECT ap.*, u.first_name, u.last_name, u.email, s.phone, s.major, s.gpa, s.level,
                           su.user_id AS student_uid,
                           au.first_name AS adv_first, au.last_name AS adv_last, au.user_id AS advisor_uid,
                           a.office AS adv_office, a.phone AS adv_phone, a.email AS adv_email,
                           d.detail_id
                    FROM appointment ap
                    JOIN student s ON s.student_id = ap.student_id
                    JOIN user u ON u.user_id = s.user_id
                    JOIN user su ON su.user_id = s.user_id
                    JOIN advisor a ON a.advisor_id = ap.advisor_id
                    JOIN user au ON au.user_id = a.user_id
                    LEFT JOIN advising_detail d ON d.appointment_id = ap.appointment_id
                    WHERE ap.appointment_id = ?""", (appointment_id,), one=True)


def book_slot(student_id, slot_id, reason, notes, mode, created_by, actor_uid):
    """Create an appointment on an availability slot. Returns (appointment_id, error)."""
    slot = query("SELECT * FROM availability WHERE availability_id=?", (slot_id,), one=True)
    if not slot or slot["status"] != "available":
        return None, "Sorry, that time slot was just taken. Please choose another one."
    if not is_future_slot(slot["date"], slot["start_time"]):
        return None, "That time slot has already passed. Please choose another one."
    clash = query("SELECT 1 FROM appointment WHERE student_id=? AND date=? AND time=? AND status='scheduled'",
                  (student_id, slot["date"], slot["start_time"]), one=True)
    if clash:
        return None, "You already have an appointment at this time."
    adv = query("SELECT a.*, u.first_name, u.last_name, u.user_id AS uid FROM advisor a JOIN user u ON u.user_id=a.user_id "
                "WHERE advisor_id=?", (slot["advisor_id"],), one=True)
    location = adv["office"] if mode == "In person" else "Microsoft Teams (link sent by email)"
    execute("UPDATE availability SET status='booked' WHERE availability_id=?", (slot_id,))
    ap_id = execute("""INSERT INTO appointment (student_id, advisor_id, availability_id, date, time, end_time, location,
                       mode, reason, notes, status, attendance_status, created_by)
                       VALUES (?,?,?,?,?,?,?,?,?,?, 'scheduled', 'pending', ?)""",
                    (student_id, slot["advisor_id"], slot_id, slot["date"], slot["start_time"], slot["end_time"],
                     location, mode, reason, notes, created_by))
    stu = student_full(student_id)
    when = f"{fmt_date(slot['date'])} at {fmt_time(slot['start_time'])}"
    notify(stu["uid"], f"Appointment confirmed with Dr. {adv['first_name']} {adv['last_name']} on {when}.", "success", ap_id)
    notify(adv["uid"], f"New appointment: {stu['first_name']} {stu['last_name']} ({student_id}) on {when}.", "info", ap_id)
    log_action(actor_uid, "Appointment created", f"Appointment #{ap_id} for {student_id} on {when}")
    return ap_id, None


def reschedule(ap, new_slot_id, actor_uid):
    slot = query("SELECT * FROM availability WHERE availability_id=?", (new_slot_id,), one=True)
    if not slot or slot["status"] != "available" or slot["advisor_id"] != ap["advisor_id"]:
        return "That time slot is no longer available. Please choose another one."
    if not is_future_slot(slot["date"], slot["start_time"]):
        return "That time slot has already passed."
    if ap["availability_id"]:
        execute("UPDATE availability SET status='available' WHERE availability_id=?", (ap["availability_id"],))
    execute("UPDATE availability SET status='booked' WHERE availability_id=?", (new_slot_id,))
    execute("UPDATE appointment SET availability_id=?, date=?, time=?, end_time=? WHERE appointment_id=?",
            (new_slot_id, slot["date"], slot["start_time"], slot["end_time"], ap["appointment_id"]))
    when = f"{fmt_date(slot['date'])} at {fmt_time(slot['start_time'])}"
    notify(ap["student_uid"], f"Your appointment was rescheduled to {when}.", "info", ap["appointment_id"])
    notify(ap["advisor_uid"], f"Appointment with {ap['first_name']} {ap['last_name']} rescheduled to {when}.", "info", ap["appointment_id"])
    log_action(actor_uid, "Appointment rescheduled", f"Appointment #{ap['appointment_id']} moved to {when}")
    return None


def cancel(ap, actor_uid):
    if ap["availability_id"]:
        execute("UPDATE availability SET status='available' WHERE availability_id=?", (ap["availability_id"],))
    execute("UPDATE appointment SET status='cancelled' WHERE appointment_id=?", (ap["appointment_id"],))
    when = f"{fmt_date(ap['date'])} at {fmt_time(ap['time'])}"
    notify(ap["student_uid"], f"Your appointment on {when} was cancelled.", "warning", ap["appointment_id"])
    notify(ap["advisor_uid"], f"Appointment with {ap['first_name']} {ap['last_name']} on {when} was cancelled.", "warning", ap["appointment_id"])
    log_action(actor_uid, "Appointment cancelled", f"Appointment #{ap['appointment_id']} ({when})")
