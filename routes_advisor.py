"""Advisor routes - Use Case 2: Search student -> profile/degree plan -> document the session (visit report)."""
from datetime import date

from flask import Blueprint, g, render_template, request, redirect, url_for, flash, abort, send_from_directory

from database import query, execute, log_action, notify
import helpers
from helpers import login_required

bp = Blueprint("advisor", __name__, url_prefix="/advisor")

CATEGORIES = ["Course Registration", "Academic Warning", "Degree Plan Review", "Missing Requirement",
              "Cooperative Training", "Graduation", "Major / Program", "Personal / Wellbeing", "Other"]
ISSUE_TYPES = ["Academic Warning", "Low GPA", "Missing Requirement", "Attendance", "Other"]
STATUSES = ["Open", "In Progress", "Resolved"]


def _aid():
    return g.advisor["advisor_id"]


def _my_appointment(ap_id):
    ap = helpers.appointment_full(ap_id)
    if not ap or ap["advisor_id"] != _aid():
        abort(404, "Appointment not found.")
    return ap


def _student_or_404(sid):
    s = helpers.student_full(sid)
    if not s:
        abort(404, "Student not found.")
    return s


def _profile_ctx(sid, tab):
    s = _student_or_404(sid)
    return dict(
        s=s, tab=tab, progress=helpers.degree_progress(sid),
        is_mine=s["advisor_id"] == _aid(),
        open_issues=query("SELECT COUNT(*) c FROM academic_issue WHERE student_id=? AND status!='Resolved'", (sid,), one=True)["c"],
        sessions_count=query("SELECT COUNT(*) c FROM advising_detail WHERE student_id=?", (sid,), one=True)["c"],
        has_support=bool(query("SELECT 1 FROM student_support_needs WHERE student_id=?", (sid,), one=True)),
    )


# --------------------------------------------------------------------------- #
# Dashboard
# --------------------------------------------------------------------------- #
@bp.route("/")
@login_required("advisor")
def dashboard():
    aid = _aid()
    today = date.today().isoformat()
    todays = query("""SELECT ap.*, u.first_name, u.last_name, s.major, d.detail_id FROM appointment ap
                      JOIN student s ON s.student_id=ap.student_id JOIN user u ON u.user_id=s.user_id
                      LEFT JOIN advising_detail d ON d.appointment_id=ap.appointment_id
                      WHERE ap.advisor_id=? AND ap.date=? AND ap.status!='cancelled' ORDER BY ap.time""", (aid, today))
    stats = {
        "today": len(todays),
        "week": query("SELECT COUNT(*) c FROM appointment WHERE advisor_id=? AND status='scheduled' AND date BETWEEN date('now','localtime') AND date('now','localtime','+7 days')", (aid,), one=True)["c"],
        "advisees": query("SELECT COUNT(*) c FROM student WHERE advisor_id=?", (aid,), one=True)["c"],
        "issues": query("SELECT COUNT(*) c FROM academic_issue WHERE advisor_id=? AND status!='Resolved'", (aid,), one=True)["c"],
        "rating": query("SELECT ROUND(AVG(f.rating),1) r FROM feedback f JOIN advising_detail d ON d.detail_id=f.detail_id WHERE d.advisor_id=?", (aid,), one=True)["r"] or "–",
        "pending_reports": query("""SELECT COUNT(*) c FROM appointment ap LEFT JOIN advising_detail d ON d.appointment_id=ap.appointment_id
                                    WHERE ap.advisor_id=? AND ap.attendance_status='attended' AND d.detail_id IS NULL""", (aid,), one=True)["c"],
    }
    missed = query("""SELECT ap.*, u.first_name, u.last_name FROM appointment ap
                      JOIN student s ON s.student_id=ap.student_id JOIN user u ON u.user_id=s.user_id
                      LEFT JOIN advising_detail d ON d.appointment_id=ap.appointment_id
                      WHERE ap.advisor_id=? AND ap.attendance_status='absent' AND d.detail_id IS NULL
                      ORDER BY ap.date DESC LIMIT 4""", (aid,))
    recent = query("""SELECT d.*, u.first_name, u.last_name FROM advising_detail d
                      JOIN student s ON s.student_id=d.student_id JOIN user u ON u.user_id=s.user_id
                      WHERE d.advisor_id=? ORDER BY d.date DESC, d.detail_id DESC LIMIT 4""", (aid,))
    pending = query("""SELECT r.*, u.first_name, u.last_name FROM special_request r JOIN student s ON s.student_id=r.student_id
                       JOIN user u ON u.user_id=s.user_id WHERE r.advisor_id=? AND r.status='Pending' ORDER BY r.request_id DESC""", (aid,))
    stats["requests"] = len(pending)
    return render_template("advisor/dashboard.html", todays=todays, stats=stats, missed=missed, recent=recent, pending=pending)


# --------------------------------------------------------------------------- #
# UC2 step 1 - Search student by ID
# --------------------------------------------------------------------------- #
@bp.route("/search")
@login_required("advisor")
def search():
    """Search students by Student ID (full or partial). Click a result to open contact info + support needs."""
    q = request.args.get("student_id", "").strip()
    results, error, searched = [], None, request.args.get("student_id") is not None
    if searched:
        if not q:
            error = "Please enter a Student ID to search."
        elif not q.isdigit():
            error = f"\u201c{q}\u201d is not valid. Student IDs contain numbers only (e.g. 441200301)."
        elif len(q) > 9:
            error = "Student IDs are 9 digits. Please check the number you entered."
        elif len(q) < 3:
            error = "Enter at least 3 digits of the Student ID."
        else:
            results = query("""SELECT s.*, u.first_name, u.last_name, u.email, au.last_name AS adv_last
                               FROM student s JOIN user u ON u.user_id=s.user_id
                               LEFT JOIN advisor a ON a.advisor_id=s.advisor_id LEFT JOIN user au ON au.user_id=a.user_id
                               WHERE s.student_id LIKE ? ORDER BY s.student_id LIMIT 20""", (q + "%",))
            if not results:
                error = f"No student found with ID {q}. Please check the number and try again."
            log_action(g.user["user_id"], "Student searched", f"Student ID {q} ({len(results)} result(s))")
    return render_template("advisor/search.html", q=q, results=results, error=error, searched=searched)


@bp.route("/students")
@login_required("advisor")
def students():
    q = request.args.get("q", "").strip()
    sql = """SELECT s.*, u.first_name, u.last_name, u.email,
                    (SELECT COUNT(*) FROM academic_issue i WHERE i.student_id=s.student_id AND i.status!='Resolved') AS open_issues,
                    (SELECT MAX(date) FROM advising_detail d WHERE d.student_id=s.student_id) AS last_session
             FROM student s JOIN user u ON u.user_id=s.user_id WHERE s.advisor_id=?"""
    args = [_aid()]
    if q:
        sql += " AND (s.student_id LIKE ? OR u.first_name LIKE ? OR u.last_name LIKE ? OR s.major LIKE ?)"
        args += [f"%{q}%"] * 4
    return render_template("advisor/students.html", rows=query(sql + " ORDER BY u.first_name", args), q=q)


# --------------------------------------------------------------------------- #
# UC2 step 2 - Student profile tabs
# --------------------------------------------------------------------------- #
@bp.route("/students/<sid>")
@login_required("advisor")
def profile(sid):
    ctx = _profile_ctx(sid, "overview")
    ctx["upcoming"] = query("SELECT * FROM appointment WHERE student_id=? AND status='scheduled' AND date>=date('now','localtime') ORDER BY date,time", (sid,))
    ctx["last_sessions"] = query("SELECT * FROM advising_detail WHERE student_id=? ORDER BY date DESC LIMIT 3", (sid,))
    ctx["issues"] = query("SELECT * FROM academic_issue WHERE student_id=? AND status!='Resolved' ORDER BY created_at DESC", (sid,))
    ctx["requests"] = query("SELECT * FROM special_request WHERE student_id=? ORDER BY request_id DESC LIMIT 3", (sid,))
    _support_ctx(ctx, sid)
    log_action(g.user["user_id"], "Student profile viewed", f"Student ID {sid}")
    return render_template("advisor/profile_overview.html", **ctx)


@bp.route("/students/<sid>/degree-plan")
@login_required("advisor")
def degree_plan(sid):
    ctx = _profile_ctx(sid, "degree")
    sems = {}
    for r in ctx["progress"]["rows"]:
        sems.setdefault(r["semester"], []).append(r)
    ctx["semesters"] = sems
    return render_template("advisor/profile_degree.html", **ctx)


@bp.route("/students/<sid>/history")
@login_required("advisor")
def history(sid):
    ctx = _profile_ctx(sid, "history")
    q = request.args.get("q", "").strip()
    sql = """SELECT d.*, ap.time, ap.reason, f.rating, f.comments, u.first_name AS adv_first, u.last_name AS adv_last
             FROM advising_detail d LEFT JOIN appointment ap ON ap.appointment_id=d.appointment_id
             LEFT JOIN feedback f ON f.detail_id=d.detail_id
             JOIN advisor a ON a.advisor_id=d.advisor_id JOIN user u ON u.user_id=a.user_id
             WHERE d.student_id=?"""
    args = [sid]
    if q:
        sql += " AND (d.issue LIKE ? OR d.actions_taken LIKE ? OR d.solution LIKE ? OR d.notes LIKE ? OR d.category LIKE ?)"
        args += [f"%{q}%"] * 5
    ctx.update(rows=query(sql + " ORDER BY d.date DESC, d.detail_id DESC", args), q=q,
               highlight=request.args.get("highlight", type=int))
    return render_template("advisor/profile_history.html", **ctx)


@bp.route("/students/<sid>/issues", methods=["GET", "POST"])
@login_required("advisor")
def issues(sid):
    ctx = _profile_ctx(sid, "issues")
    error = None
    if request.method == "POST":
        t, desc = request.form.get("issue_type"), request.form.get("description", "").strip()
        if t not in ISSUE_TYPES or not desc:
            error = "Please choose an issue type and describe the issue."
        else:
            execute("INSERT INTO academic_issue (student_id, advisor_id, issue_type, description, status) VALUES (?,?,?,?,?)",
                    (sid, _aid(), t, desc, request.form.get("status", "Open")))
            log_action(g.user["user_id"], "Academic issue recorded", f"{t} for {sid}")
            flash("Academic issue recorded successfully.", "success")
            return redirect(url_for("advisor.issues", sid=sid))
    ctx.update(rows=query("SELECT * FROM academic_issue WHERE student_id=? ORDER BY CASE status WHEN 'Resolved' THEN 1 ELSE 0 END, created_at DESC", (sid,)),
               issue_types=ISSUE_TYPES, statuses=STATUSES, error=error)
    return render_template("advisor/profile_issues.html", **ctx)


@bp.route("/issues/<int:issue_id>/status", methods=["POST"])
@login_required("advisor")
def issue_status(issue_id):
    issue = query("SELECT * FROM academic_issue WHERE issue_id=?", (issue_id,), one=True)
    status = request.form.get("status")
    if not issue or status not in STATUSES:
        abort(404)
    execute("UPDATE academic_issue SET status=?, updated_at=datetime('now','localtime') WHERE issue_id=?", (status, issue_id))
    log_action(g.user["user_id"], "Academic issue updated", f"Issue #{issue_id} -> {status}")
    flash(f"Issue status updated to “{status}”.", "success")
    return redirect(request.form.get("next") or url_for("advisor.issues", sid=issue["student_id"]))


def _support_ctx(ctx, sid):
    """Student support needs are visible only to the student's own advisor with full authorization (audited)."""
    authorized = ctx["is_mine"] and g.advisor["auth_level"] == "full"
    ctx["authorized"] = authorized
    ctx["support"] = query("SELECT * FROM student_support_needs WHERE student_id=?", (sid,), one=True) if authorized else None
    log_action(g.user["user_id"], "Sensitive data accessed" if authorized else "Sensitive data access denied",
               f"Support needs of {sid}")


@bp.route("/students/<sid>/schedule", methods=["GET", "POST"])
@login_required("advisor")
def schedule(sid):
    s = _student_or_404(sid)
    if request.method == "POST":
        ap_id, err = helpers.book_slot(sid, request.form.get("slot", type=int), request.form.get("reason", "Advisor follow-up"),
                                       request.form.get("notes", ""), request.form.get("mode", "In person"), "advisor", g.user["user_id"])
        if err:
            flash(err, "error")
        else:
            flash(f"Appointment created and {s['first_name']} has been notified.", "success")
            return redirect(url_for("advisor.appointments", highlight=ap_id))
    days = helpers.upcoming_work_days(10)
    counts = helpers.free_slot_counts(_aid(), days)
    selected = request.args.get("date") or next((d.isoformat() for d in days if counts[d.isoformat()]), days[0].isoformat())
    return render_template("advisor/schedule.html", s=s, days=days, counts=counts, selected=selected,
                           slots=helpers.open_slots(_aid(), selected), categories=CATEGORIES)


# --------------------------------------------------------------------------- #
# Appointments
# --------------------------------------------------------------------------- #
@bp.route("/appointments")
@login_required("advisor")
def appointments():
    tab = request.args.get("tab", "upcoming")
    aid = _aid()
    base = """SELECT ap.*, u.first_name, u.last_name, s.phone, u.email, d.detail_id, d.kind FROM appointment ap
              JOIN student s ON s.student_id=ap.student_id JOIN user u ON u.user_id=s.user_id
              LEFT JOIN advising_detail d ON d.appointment_id=ap.appointment_id WHERE ap.advisor_id=? """
    where = {
        "upcoming": "AND ap.status='scheduled' AND ap.date>=date('now','localtime') ORDER BY ap.date, ap.time",
        "past": "AND ap.status='completed' AND ap.attendance_status='attended' ORDER BY ap.date DESC, ap.time DESC",
        "missed": "AND ap.attendance_status='absent' ORDER BY ap.date DESC",
        "cancelled": "AND ap.status='cancelled' ORDER BY ap.date DESC",
    }
    tab = tab if tab in where else "upcoming"
    counts = {k: len(query(base + v, (aid,))) for k, v in where.items()}
    overdue = query(base + "AND ap.status='scheduled' AND ap.date<date('now','localtime') ORDER BY ap.date DESC", (aid,))
    return render_template("advisor/appointments.html", rows=query(base + where[tab], (aid,)), tab=tab, counts=counts,
                           overdue=overdue, highlight=request.args.get("highlight", type=int))


@bp.route("/appointments/<int:ap_id>/absent", methods=["POST"])
@login_required("advisor")
def mark_absent(ap_id):
    ap = _my_appointment(ap_id)
    execute("UPDATE appointment SET status='completed', attendance_status='absent' WHERE appointment_id=?", (ap_id,))
    notify(ap["student_uid"], f"You missed your advising appointment on {helpers.fmt_date(ap['date'])}. Please book a new one.", "alert", ap_id)
    log_action(g.user["user_id"], "Marked absent", f"Appointment #{ap_id} ({ap['student_id']})")
    flash(f"{ap['first_name']} was marked as absent. You can follow up using the contact details below.", "warning")
    return redirect(url_for("advisor.follow_up", ap_id=ap_id))


@bp.route("/appointments/<int:ap_id>/follow-up", methods=["GET", "POST"])
@login_required("advisor")
def follow_up(ap_id):
    ap = _my_appointment(ap_id)
    error = None
    if request.method == "POST":
        method, note = request.form.get("method", "Phone call"), request.form.get("note", "").strip()
        if not note:
            error = "Please describe the follow-up action."
        elif ap["detail_id"]:
            error = "A follow-up was already logged for this appointment."
        else:
            execute("""INSERT INTO advising_detail (appointment_id, student_id, advisor_id, category, issue, actions_taken,
                       solution, notes, date, issue_status, kind) VALUES (?,?,?,?,?,?,?,?,date('now','localtime'),?, 'follow_up')""",
                    (ap_id, ap["student_id"], _aid(), "Missed Appointment", "Student did not attend the scheduled appointment.",
                     f"Contacted student by {method.lower()}.", note, "", "Resolved" if request.form.get("rebooked") else "Open"))
            log_action(g.user["user_id"], "Absent follow-up recorded", f"Appointment #{ap_id}")
            flash("Follow-up recorded in the student's session log.", "success")
            return redirect(url_for("advisor.appointments", tab="missed"))
    return render_template("advisor/follow_up.html", ap=ap, error=error)


@bp.route("/appointments/<int:ap_id>/reschedule", methods=["GET", "POST"])
@login_required("advisor")
def reschedule(ap_id):
    ap = _my_appointment(ap_id)
    if request.method == "POST":
        err = helpers.reschedule(ap, request.form.get("slot", type=int), g.user["user_id"])
        if err:
            flash(err, "error")
        else:
            flash("Appointment rescheduled. The student has been notified.", "success")
            return redirect(url_for("advisor.appointments", highlight=ap_id))
    days = helpers.upcoming_work_days(10)
    counts = helpers.free_slot_counts(ap["advisor_id"], days)
    selected = request.args.get("date") or next((d.isoformat() for d in days if counts[d.isoformat()]), days[0].isoformat())
    return render_template("shared/reschedule.html", ap=ap, days=days, counts=counts, selected=selected,
                           slots=helpers.open_slots(ap["advisor_id"], selected),
                           back=url_for("advisor.appointments"), self_endpoint="advisor.reschedule")


@bp.route("/appointments/<int:ap_id>/cancel", methods=["POST"])
@login_required("advisor")
def cancel(ap_id):
    ap = _my_appointment(ap_id)
    if ap["status"] == "scheduled":
        helpers.cancel(ap, g.user["user_id"])
        flash("Appointment cancelled. The student has been notified.", "success")
    return redirect(url_for("advisor.appointments"))


# --------------------------------------------------------------------------- #
# UC2 step 3 - Visit report (form -> review -> saved)
# --------------------------------------------------------------------------- #
FIELDS = ["category", "issue", "actions_taken", "solution", "notes", "issue_status", "follow_up_date",
          "record_issue", "issue_type"]


@bp.route("/appointments/<int:ap_id>/visit-report", methods=["GET", "POST"])
@login_required("advisor")
def visit_report(ap_id):
    ap = _my_appointment(ap_id)
    if ap["detail_id"]:
        flash("A visit report already exists for this appointment.", "info")
        return redirect(url_for("advisor.session_detail", detail_id=ap["detail_id"]))
    if ap["status"] == "cancelled":
        flash("This appointment was cancelled.", "error")
        return redirect(url_for("advisor.appointments"))

    s = helpers.student_full(ap["student_id"])
    progress = helpers.degree_progress(ap["student_id"])
    open_issues = query("SELECT * FROM academic_issue WHERE student_id=? AND status!='Resolved'", (ap["student_id"],))
    last = query("SELECT * FROM advising_detail WHERE student_id=? ORDER BY date DESC LIMIT 1", (ap["student_id"],), one=True)
    form = {k: request.form.get(k, "") for k in FIELDS}
    if request.method == "GET":
        form.update(category=_guess_category(ap["reason"]), issue_status="Open", issue_type="Academic Warning")
    ctx = dict(ap=ap, s=s, progress=progress, open_issues=open_issues, last=last, form=form,
               categories=CATEGORIES, statuses=STATUSES, issue_types=ISSUE_TYPES, errors={})

    action = request.form.get("action")
    if request.method == "POST" and action in ("review", "submit"):
        errors = {}
        if form["category"] not in CATEGORIES:
            errors["category"] = "Please choose a category."
        if len(form["issue"].strip()) < 10:
            errors["issue"] = "Describe the student's issue (at least 10 characters)."
        if len(form["actions_taken"].strip()) < 10:
            errors["actions_taken"] = "Describe the actions taken (at least 10 characters)."
        if form["issue_status"] not in STATUSES:
            errors["issue_status"] = "Please choose a status."
        if form["issue_status"] != "Resolved" and not form["solution"].strip() and not form["follow_up_date"]:
            errors["follow_up_date"] = "Unresolved issues need a solution plan or a follow-up date."
        if errors:
            ctx["errors"] = errors
            return render_template("advisor/visit_report.html", **ctx)
        if action == "review":
            return render_template("advisor/visit_report_review.html", **ctx)

        # submit -> save
        detail_id = execute("""INSERT INTO advising_detail (appointment_id, student_id, advisor_id, category, issue, actions_taken,
                               solution, notes, date, issue_status, follow_up_date, kind)
                               VALUES (?,?,?,?,?,?,?,?,date('now','localtime'),?,?, 'session')""",
                            (ap_id, ap["student_id"], _aid(), form["category"], form["issue"].strip(), form["actions_taken"].strip(),
                             form["solution"].strip(), form["notes"].strip(), form["issue_status"], form["follow_up_date"] or None))
        execute("UPDATE appointment SET status='completed', attendance_status='attended' WHERE appointment_id=?", (ap_id,))
        if form["record_issue"] and form["issue_type"] in ISSUE_TYPES:
            execute("INSERT INTO academic_issue (student_id, advisor_id, issue_type, description, status) VALUES (?,?,?,?,?)",
                    (ap["student_id"], _aid(), form["issue_type"], form["issue"].strip(), form["issue_status"]))
        notify(ap["student_uid"], f"Your advising session on {helpers.fmt_date(ap['date'])} was documented. Please rate your experience.", "feedback", ap_id)
        log_action(g.user["user_id"], "Visit report submitted", f"Session #{detail_id} for {ap['student_id']}")
        return redirect(url_for("advisor.session_detail", detail_id=detail_id, saved=1))

    return render_template("advisor/visit_report.html", **ctx)


def _guess_category(reason):
    r = (reason or "").lower()
    for key, cat in [("regist", "Course Registration"), ("warning", "Academic Warning"), ("graduat", "Graduation"),
                     ("coop", "Cooperative Training"), ("training", "Cooperative Training"), ("plan", "Degree Plan Review"),
                     ("major", "Major / Program"), ("prereq", "Missing Requirement")]:
        if key in r:
            return cat
    return "Degree Plan Review" if "review" in r or "check" in r else "Other"


@bp.route("/sessions/<int:detail_id>")
@login_required("advisor")
def session_detail(detail_id):
    d = query("""SELECT d.*, ap.time, ap.reason, ap.location, u.first_name, u.last_name, s.major, f.rating, f.comments AS fb_comments
                 FROM advising_detail d LEFT JOIN appointment ap ON ap.appointment_id=d.appointment_id
                 JOIN student s ON s.student_id=d.student_id JOIN user u ON u.user_id=s.user_id
                 LEFT JOIN feedback f ON f.detail_id=d.detail_id WHERE d.detail_id=?""", (detail_id,), one=True)
    if not d:
        abort(404, "Session not found.")
    return render_template("advisor/session_detail.html", d=d, saved=request.args.get("saved"))


# --------------------------------------------------------------------------- #
# Issues / availability / feedback
# --------------------------------------------------------------------------- #
@bp.route("/issues")
@login_required("advisor")
def all_issues():
    status = request.args.get("status", "")
    sql = """SELECT i.*, u.first_name, u.last_name FROM academic_issue i JOIN student s ON s.student_id=i.student_id
             JOIN user u ON u.user_id=s.user_id WHERE i.advisor_id=?"""
    args = [_aid()]
    if status in STATUSES:
        sql += " AND i.status=?"
        args.append(status)
    rows = query(sql + " ORDER BY CASE i.status WHEN 'Open' THEN 0 WHEN 'In Progress' THEN 1 ELSE 2 END, i.updated_at DESC", args)
    counts = {st: query("SELECT COUNT(*) c FROM academic_issue WHERE advisor_id=? AND status=?", (_aid(), st), one=True)["c"] for st in STATUSES}
    return render_template("advisor/issues.html", rows=rows, status=status, statuses=STATUSES, counts=counts)


@bp.route("/availability", methods=["GET", "POST"])
@login_required("advisor")
def availability():
    aid = _aid()
    if request.method == "POST":
        sid = request.form.get("slot", type=int)
        slot = query("SELECT * FROM availability WHERE availability_id=? AND advisor_id=?", (sid, aid), one=True)
        if slot and slot["status"] in ("available", "blocked"):
            new = "blocked" if slot["status"] == "available" else "available"
            execute("UPDATE availability SET status=? WHERE availability_id=?", (new, sid))
            log_action(g.user["user_id"], "Availability changed", f"{slot['date']} {slot['start_time']} -> {new}")
            flash(f"Slot {helpers.fmt_time(slot['start_time'])} is now {'unavailable' if new == 'blocked' else 'open for booking'}.", "success")
        return redirect(url_for("advisor.availability", date=request.form.get("date")))
    days = helpers.upcoming_work_days(10)
    counts = helpers.free_slot_counts(aid, days)
    selected = request.args.get("date") or days[0].isoformat()
    slots = query("""SELECT av.*, u.first_name, u.last_name FROM availability av
                     LEFT JOIN appointment ap ON ap.availability_id=av.availability_id AND ap.status='scheduled'
                     LEFT JOIN student s ON s.student_id=ap.student_id LEFT JOIN user u ON u.user_id=s.user_id
                     WHERE av.advisor_id=? AND av.date=? ORDER BY av.start_time""", (aid, selected))
    return render_template("advisor/availability.html", days=days, counts=counts, selected=selected, slots=slots)


@bp.route("/feedback")
@login_required("advisor")
def feedback():
    rows = query("""SELECT f.*, d.category, d.date AS session_date, u.first_name, u.last_name FROM feedback f
                    JOIN advising_detail d ON d.detail_id=f.detail_id JOIN student s ON s.student_id=d.student_id
                    JOIN user u ON u.user_id=s.user_id WHERE d.advisor_id=? ORDER BY f.date DESC""", (_aid(),))
    dist = {i: sum(1 for r in rows if r["rating"] == i) for i in range(5, 0, -1)}
    avg = round(sum(r["rating"] for r in rows) / len(rows), 1) if rows else 0
    return render_template("advisor/feedback.html", rows=rows, dist=dist, avg=avg)


# --------------------------------------------------------------------------- #
# UC2 - Special case requests: review, approve or reject
# --------------------------------------------------------------------------- #
@bp.route("/requests")
@login_required("advisor")
def requests():
    status = request.args.get("status", "Pending")
    sql = """SELECT r.*, u.first_name, u.last_name, s.major FROM special_request r
             JOIN student s ON s.student_id=r.student_id JOIN user u ON u.user_id=s.user_id WHERE r.advisor_id=?"""
    args = [_aid()]
    if status in ("Pending", "Approved", "Rejected"):
        sql += " AND r.status=?"
        args.append(status)
    rows = query(sql + " ORDER BY CASE r.status WHEN 'Pending' THEN 0 ELSE 1 END, r.request_id DESC", args)
    counts = {st: query("SELECT COUNT(*) c FROM special_request WHERE advisor_id=? AND status=?", (_aid(), st), one=True)["c"]
              for st in ("Pending", "Approved", "Rejected")}
    return render_template("advisor/requests.html", rows=rows, status=status, counts=counts,
                           highlight=request.args.get("highlight", type=int))


def _my_request(rid):
    r = query("""SELECT r.*, ap.date AS ap_date, ap.time AS ap_time, ap.reason AS ap_reason, ap.status AS ap_status
                 FROM special_request r LEFT JOIN appointment ap ON ap.appointment_id=r.appointment_id
                 WHERE r.request_id=? AND r.advisor_id=?""", (rid, _aid()), one=True)
    if not r:
        abort(404, "Request not found.")
    return r


@bp.route("/requests/<int:rid>", methods=["GET", "POST"])
@login_required("advisor")
def request_detail(rid):
    r = _my_request(rid)
    error = None
    if request.method == "POST":
        decision = request.form.get("decision")
        comment = request.form.get("comment", "").strip()
        if r["status"] != "Pending":
            error = "This request has already been decided."
        elif decision not in ("Approved", "Rejected"):
            error = "Please choose Approve or Reject."
        elif decision == "Rejected" and len(comment) < 10:
            error = "Please write the reason for rejection (at least 10 characters) so the student understands the decision."
        elif len(comment) > 500:
            error = "The comment must not exceed 500 characters."
        else:
            execute("UPDATE special_request SET status=?, advisor_comment=?, decided_at=datetime('now','localtime') WHERE request_id=?",
                    (decision, comment or None, rid))
            stu = helpers.student_full(r["student_id"])
            notify(stu["uid"], f"Your special case request “{r['request_type']}” was {decision.lower()} by Ms. {g.user['last_name']}."
                   + (f" Comment: {comment}" if comment else ""), "success" if decision == "Approved" else "alert", r["appointment_id"])
            log_action(g.user["user_id"], f"Special case request {decision.lower()}", f"Request #{rid} for {r['student_id']}")
            return redirect(url_for("advisor.request_detail", rid=rid, decided=1))
    ctx = _profile_ctx(r["student_id"], "overview")
    _support_ctx(ctx, r["student_id"])
    history = query("SELECT * FROM special_request WHERE student_id=? AND request_id!=? ORDER BY request_id DESC", (r["student_id"], rid))
    return render_template("advisor/request_detail.html", r=r, error=error, history=history,
                           decided=request.args.get("decided"), comment=request.form.get("comment", request.args.get("comment", "")),
                           decision_attempt=request.form.get("decision"), **ctx)


@bp.route("/requests/<int:rid>/attachment")
@login_required("advisor")
def request_attachment(rid):
    r = _my_request(rid)
    if not r["attachment"]:
        abort(404, "Attachment not found.")
    from routes_student import upload_dir
    log_action(g.user["user_id"], "Sensitive data accessed", f"Attachment of special case request #{rid}")
    return send_from_directory(upload_dir(), r["attachment"], download_name=r["attachment_name"])
