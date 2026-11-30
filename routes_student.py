"""Student routes - Use Case 1: Book an advising appointment (+ manage, feedback, chatbot)."""
from datetime import date

import os
import uuid

from flask import (Blueprint, g, render_template, request, redirect, url_for, flash, abort, jsonify, current_app,
                   send_from_directory)
from werkzeug.utils import secure_filename

from database import query, execute, log_action, notify
import helpers
from helpers import login_required
import chatbot

bp = Blueprint("student", __name__, url_prefix="/student")

TOPICS = [
    ("Course Registration", "Choosing courses, add / drop, schedule conflicts", "book"),
    ("Academic Warning", "GPA concerns, recovery plan, probation", "alert"),
    ("Degree Plan Review", "Progress, remaining requirements, prerequisites", "plan"),
    ("Cooperative Training", "COOP eligibility, companies, applications", "briefcase"),
    ("Graduation Check", "Graduation eligibility and final semester", "grad"),
    ("Other", "Personal, change of major, letters, anything else", "chat"),
]


def _my_appointment(ap_id):
    ap = helpers.appointment_full(ap_id)
    if not ap or ap["student_id"] != g.student["student_id"]:
        abort(404, "Appointment not found.")
    return ap


def _advisor():
    return query("""SELECT a.*, u.first_name, u.last_name FROM advisor a JOIN user u ON u.user_id=a.user_id
                    WHERE a.advisor_id=?""", (g.student["advisor_id"],), one=True)


# --------------------------------------------------------------------------- #
# Dashboard
# --------------------------------------------------------------------------- #
@bp.route("/")
@login_required("student")
def dashboard():
    sid = g.student["student_id"]
    upcoming = query("""SELECT * FROM appointment WHERE student_id=? AND status='scheduled'
                        AND (date > date('now','localtime') OR (date = date('now','localtime') AND time >= time('now','localtime','-30 minutes')))
                        ORDER BY date, time""", (sid,))
    pending_fb = query("""SELECT d.*, ap.reason, ap.time FROM advising_detail d
                          JOIN appointment ap ON ap.appointment_id=d.appointment_id
                          LEFT JOIN feedback f ON f.detail_id=d.detail_id
                          WHERE d.student_id=? AND d.kind='session' AND f.feedback_id IS NULL
                          ORDER BY d.date DESC""", (sid,))
    sessions_count = query("SELECT COUNT(*) c FROM advising_detail WHERE student_id=? AND kind='session'", (sid,), one=True)["c"]
    progress = helpers.degree_progress(sid)
    return render_template("student/dashboard.html", upcoming=upcoming, pending_fb=pending_fb,
                           advisor=_advisor(), progress=progress, sessions_count=sessions_count)


# --------------------------------------------------------------------------- #
# UC1 - Book appointment (3 steps + confirmation)
# --------------------------------------------------------------------------- #
@bp.route("/book")
@login_required("student")
def book_topic():
    return render_template("student/book_topic.html", topics=TOPICS, advisor=_advisor(),
                           reason=request.args.get("reason", ""), notes=request.args.get("notes", ""),
                           mode=request.args.get("mode", "In person"), error=request.args.get("error"))


@bp.route("/book/slot")
@login_required("student")
def book_slot():
    reason = request.args.get("reason", "").strip()
    notes = request.args.get("notes", "").strip()
    mode = request.args.get("mode", "In person")
    if not reason:
        return redirect(url_for("student.book_topic", error="Please choose a topic for your appointment.",
                                notes=notes, mode=mode))
    advisor = _advisor()
    days = helpers.upcoming_work_days(10)
    counts = helpers.free_slot_counts(advisor["advisor_id"], days)
    selected = request.args.get("date") or next((d.isoformat() for d in days if counts[d.isoformat()]), days[0].isoformat())
    slots = helpers.open_slots(advisor["advisor_id"], selected)
    return render_template("student/book_slot.html", reason=reason, notes=notes, mode=mode, advisor=advisor,
                           days=days, counts=counts, selected=selected, slots=slots,
                           chosen=request.args.get("slot", type=int), error=request.args.get("error"))


@bp.route("/book/review")
@login_required("student")
def book_review():
    reason, notes, mode = request.args.get("reason", ""), request.args.get("notes", ""), request.args.get("mode", "In person")
    slot_id = request.args.get("slot", type=int)
    slot = query("SELECT * FROM availability WHERE availability_id=?", (slot_id,), one=True) if slot_id else None
    if not slot:
        return redirect(url_for("student.book_slot", reason=reason, notes=notes, mode=mode,
                                date=request.args.get("date"), error="Please select a time slot to continue."))
    return render_template("student/book_review.html", reason=reason, notes=notes, mode=mode,
                           slot=slot, advisor=_advisor())


@bp.route("/book", methods=["POST"])
@login_required("student")
def book_submit():
    f = request.form
    ap_id, err = helpers.book_slot(g.student["student_id"], f.get("slot", type=int), f.get("reason", ""),
                                   f.get("notes", ""), f.get("mode", "In person"), "student", g.user["user_id"])
    if err:
        return redirect(url_for("student.book_slot", reason=f.get("reason"), notes=f.get("notes"),
                                mode=f.get("mode"), error=err))
    return redirect(url_for("student.booking_confirmed", ap_id=ap_id))


@bp.route("/appointments/<int:ap_id>/confirmed")
@login_required("student")
def booking_confirmed(ap_id):
    return render_template("student/book_confirmed.html", ap=_my_appointment(ap_id))


# --------------------------------------------------------------------------- #
# Manage appointments
# --------------------------------------------------------------------------- #
@bp.route("/appointments")
@login_required("student")
def appointments():
    tab = request.args.get("tab", "upcoming")
    sid = g.student["student_id"]
    base = """SELECT ap.*, d.detail_id, f.rating FROM appointment ap
              LEFT JOIN advising_detail d ON d.appointment_id = ap.appointment_id
              LEFT JOIN feedback f ON f.detail_id = d.detail_id WHERE ap.student_id=? """
    if tab == "past":
        rows = query(base + "AND (ap.status!='scheduled' OR ap.date < date('now','localtime')) ORDER BY ap.date DESC, ap.time DESC", (sid,))
    else:
        rows = query(base + "AND ap.status='scheduled' AND ap.date >= date('now','localtime') ORDER BY ap.date, ap.time", (sid,))
    counts = {
        "upcoming": query("SELECT COUNT(*) c FROM appointment WHERE student_id=? AND status='scheduled' AND date >= date('now','localtime')", (sid,), one=True)["c"],
        "past": query("SELECT COUNT(*) c FROM appointment WHERE student_id=? AND (status!='scheduled' OR date < date('now','localtime'))", (sid,), one=True)["c"],
    }
    return render_template("student/appointments.html", rows=rows, tab=tab, counts=counts, advisor=_advisor(),
                           highlight=request.args.get("highlight", type=int))


@bp.route("/appointments/<int:ap_id>/reschedule", methods=["GET", "POST"])
@login_required("student")
def reschedule(ap_id):
    ap = _my_appointment(ap_id)
    if ap["status"] != "scheduled":
        flash("Only scheduled appointments can be rescheduled.", "error")
        return redirect(url_for("student.appointments"))
    if request.method == "POST":
        err = helpers.reschedule(ap, request.form.get("slot", type=int), g.user["user_id"])
        if err:
            flash(err, "error")
        else:
            flash("Your appointment was rescheduled. Your advisor has been notified.", "success")
            return redirect(url_for("student.appointments", highlight=ap_id))
    days = helpers.upcoming_work_days(10)
    counts = helpers.free_slot_counts(ap["advisor_id"], days)
    selected = request.args.get("date") or next((d.isoformat() for d in days if counts[d.isoformat()]), days[0].isoformat())
    return render_template("shared/reschedule.html", ap=ap, days=days, counts=counts, selected=selected,
                           slots=helpers.open_slots(ap["advisor_id"], selected),
                           back=url_for("student.appointments"), self_endpoint="student.reschedule")


@bp.route("/appointments/<int:ap_id>/cancel", methods=["POST"])
@login_required("student")
def cancel(ap_id):
    ap = _my_appointment(ap_id)
    if ap["status"] == "scheduled":
        helpers.cancel(ap, g.user["user_id"])
        flash("Your appointment was cancelled and the time slot has been released.", "success")
    return redirect(url_for("student.appointments"))


# --------------------------------------------------------------------------- #
# Feedback
# --------------------------------------------------------------------------- #
@bp.route("/feedback/<int:detail_id>", methods=["GET", "POST"])
@login_required("student")
def feedback(detail_id):
    d = query("""SELECT d.*, ap.reason, ap.time, u.first_name AS adv_first, u.last_name AS adv_last
                 FROM advising_detail d JOIN appointment ap ON ap.appointment_id=d.appointment_id
                 JOIN advisor a ON a.advisor_id=d.advisor_id JOIN user u ON u.user_id=a.user_id
                 WHERE d.detail_id=? AND d.student_id=?""", (detail_id, g.student["student_id"]), one=True)
    if not d:
        abort(404, "Session not found.")
    if query("SELECT 1 FROM feedback WHERE detail_id=?", (detail_id,), one=True):
        flash("You have already rated this session. Thank you!", "info")
        return redirect(url_for("student.dashboard"))
    error = None
    if request.method == "POST":
        rating = request.form.get("rating", type=int)
        if not rating or not 1 <= rating <= 5:
            error = "Please choose a rating from 1 to 5 stars."
        else:
            execute("INSERT INTO feedback (detail_id, rating, comments, date) VALUES (?,?,?,date('now','localtime'))",
                    (detail_id, rating, request.form.get("comments", "").strip()))
            adv_uid = query("SELECT user_id FROM advisor WHERE advisor_id=?", (d["advisor_id"],), one=True)["user_id"]
            notify(adv_uid, f"New {rating}-star feedback received from {g.user['first_name']} {g.user['last_name']}.", "info")
            log_action(g.user["user_id"], "Feedback submitted", f"Session #{detail_id}, rating {rating}")
            flash("Thank you! Your feedback was submitted.", "success")
            return redirect(url_for("student.dashboard"))
    return render_template("student/feedback.html", d=d, error=error)


# --------------------------------------------------------------------------- #
# Chatbot assistance (OpenAI)
# --------------------------------------------------------------------------- #
@bp.route("/chatbot")
@login_required("student")
def chat():
    history = query("SELECT * FROM chatbot_assistance WHERE student_id=? ORDER BY assistance_id DESC LIMIT 10",
                    (g.student["student_id"],))[::-1]
    return render_template("student/chatbot.html", history=history)


@bp.route("/api/chat", methods=["POST"])
@login_required("student")
def chat_api():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()[:1000]
    if not message:
        return jsonify(error="Please type a question."), 400
    sid = g.student["student_id"]
    adv = _advisor()
    nxt = query("SELECT * FROM appointment WHERE student_id=? AND status='scheduled' AND date>=date('now','localtime') "
                "ORDER BY date,time LIMIT 1", (sid,), one=True)
    prog = helpers.degree_progress(sid)
    context = (f"Name: {g.user['first_name']} {g.user['last_name']}; Student ID: {sid}; Major: {g.student['major']}; "
               f"Level: {g.student['level']}; GPA: {g.student['gpa']}; Degree progress: {prog['pct']}% "
               f"({prog['done']}/{prog['total']} credits). Advisor: Dr. {adv['first_name']} {adv['last_name']}, "
               f"office {adv['office']}, phone {adv['phone']}, email {adv['email']}. "
               f"Next appointment: {helpers.fmt_date(nxt['date']) + ' ' + helpers.fmt_time(nxt['time']) if nxt else 'none'}.")
    past = query("SELECT message, response FROM chatbot_assistance WHERE student_id=? ORDER BY assistance_id DESC LIMIT 4", (sid,))[::-1]
    history = []
    for r in past:
        history += [{"role": "user", "content": r["message"]}, {"role": "assistant", "content": r["response"]}]
    reply, suggest, source = chatbot.ask(message, history, context)
    execute("INSERT INTO chatbot_assistance (student_id, message, response) VALUES (?,?,?)", (sid, message, reply))
    return jsonify(reply=reply, suggest_booking=suggest, source=source, book_url=url_for("student.book_topic"))


# --------------------------------------------------------------------------- #
# UC2 - Special case request (submitted after booking an appointment)
# --------------------------------------------------------------------------- #
REQUEST_TYPES = [
    ("Midterm Exam Retake", "Missed a midterm for an accepted reason, e.g. hospitalization"),
    ("Exam Excuse / Postponement", "Excuse or postpone an exam for an accepted reason"),
    ("Late Course Withdrawal", "Withdraw from a course after the deadline"),
    ("Course Overload", "Register more than the maximum credit hours"),
    ("Section Change", "Move to a different section of a course"),
    ("Other", "Any other special case"),
]
NEEDS_ATTACHMENT = ("Midterm Exam Retake", "Exam Excuse / Postponement")   # supporting document required
ALLOWED_EXT = {"pdf", "jpg", "jpeg", "png"}
MAX_FILE = 5 * 1024 * 1024


def upload_dir():
    d = os.path.join(os.path.dirname(current_app.config["DATABASE"]), "uploads")
    os.makedirs(d, exist_ok=True)
    return d


def _upcoming_appointments():
    return query("""SELECT * FROM appointment WHERE student_id=? AND status='scheduled' AND date>=date('now','localtime')
                    ORDER BY date, time""", (g.student["student_id"],))


@bp.route("/requests")
@login_required("student")
def requests():
    rows = query("""SELECT r.*, ap.date AS ap_date, ap.time AS ap_time FROM special_request r
                    LEFT JOIN appointment ap ON ap.appointment_id=r.appointment_id
                    WHERE r.student_id=? ORDER BY r.request_id DESC""", (g.student["student_id"],))
    return render_template("student/requests.html", rows=rows, has_appointment=bool(_upcoming_appointments()),
                           highlight=request.args.get("highlight", type=int))


@bp.route("/requests/new", methods=["GET", "POST"])
@login_required("student")
def request_new():
    appts = _upcoming_appointments()
    form = request.form if request.method == "POST" else {"appointment_id": request.args.get("appointment", "")}
    errors = {}
    if request.method == "POST":
        ap_id = request.form.get("appointment_id", type=int)
        rtype = request.form.get("request_type", "")
        course = request.form.get("course", "").strip().upper()
        details = request.form.get("details", "").strip()
        if not ap_id or ap_id not in [a["appointment_id"] for a in appts]:
            errors["appointment_id"] = "Please choose the booked appointment this request is about."
        if rtype not in [t for t, _ in REQUEST_TYPES]:
            errors["request_type"] = "Please choose the type of special case request."
        if len(details) < 20:
            errors["details"] = "Please explain your case in at least 20 characters."
        elif len(details) > 1000:
            errors["details"] = "Details must not exceed 1000 characters."
        if course and not (3 <= len(course) <= 10):
            errors["course"] = "Enter a valid course code (e.g. MIS 431)."
        file = request.files.get("attachment")
        has_file = bool(file and file.filename)
        ext = file.filename.rsplit(".", 1)[-1].lower() if has_file and "." in file.filename else ""
        size = 0
        if has_file:
            file.stream.seek(0, os.SEEK_END)
            size = file.stream.tell()
            file.stream.seek(0)
        if has_file and ext not in ALLOWED_EXT:
            errors["attachment"] = "Attachment must be a PDF, JPG or PNG file."
        elif has_file and size > MAX_FILE:
            errors["attachment"] = "Attachment is too large. The maximum size is 5 MB."
        elif not has_file and rtype in NEEDS_ATTACHMENT:
            errors["attachment"] = "Please attach a supporting document (e.g. medical report) for this type of request."
        if not request.form.get("confirm"):
            errors["confirm"] = "Please confirm that the information you provided is accurate."
        if not errors and query("SELECT 1 FROM special_request WHERE appointment_id=? AND request_type=? AND status='Pending'",
                                (ap_id, rtype), one=True):
            errors["request_type"] = "You already have a pending request of this type for this appointment."
        if not errors:
            ap = helpers.appointment_full(ap_id)
            stored, original = None, None
            if has_file:
                original = secure_filename(file.filename) or f"attachment.{ext}"
                stored = f"{uuid.uuid4().hex}.{ext}"
                file.save(os.path.join(upload_dir(), stored))
            rid = execute("""INSERT INTO special_request (student_id, advisor_id, appointment_id, request_type, course, details,
                             attachment, attachment_name) VALUES (?,?,?,?,?,?,?,?)""",
                          (g.student["student_id"], ap["advisor_id"], ap_id, rtype, course or None, details, stored, original))
            notify(ap["advisor_uid"], f"New special case request from {g.user['first_name']} {g.user['last_name']} ({rtype}) is waiting for your decision.",
                   "request", ap_id)
            notify(g.user["user_id"], f"Your special case request “{rtype}” was sent to Dr. {ap['adv_first']} {ap['adv_last']}. Status: Pending.",
                   "info", ap_id)
            log_action(g.user["user_id"], "Special case request submitted", f"Request #{rid} ({rtype})")
            return redirect(url_for("student.request_detail", rid=rid, submitted=1))
    return render_template("student/request_form.html", appts=appts, types=REQUEST_TYPES, form=form, errors=errors,
                           advisor=_advisor())


@bp.route("/requests/<int:rid>")
@login_required("student")
def request_detail(rid):
    r = query("""SELECT r.*, ap.date AS ap_date, ap.time AS ap_time, ap.reason AS ap_reason, ap.location AS ap_location,
                        u.first_name AS adv_first, u.last_name AS adv_last
                 FROM special_request r LEFT JOIN appointment ap ON ap.appointment_id=r.appointment_id
                 JOIN advisor a ON a.advisor_id=r.advisor_id JOIN user u ON u.user_id=a.user_id
                 WHERE r.request_id=? AND r.student_id=?""", (rid, g.student["student_id"]), one=True)
    if not r:
        abort(404, "Request not found.")
    return render_template("student/request_detail.html", r=r, submitted=request.args.get("submitted"))


@bp.route("/requests/<int:rid>/attachment")
@login_required("student")
def request_attachment(rid):
    r = query("SELECT * FROM special_request WHERE request_id=? AND student_id=?", (rid, g.student["student_id"]), one=True)
    if not r or not r["attachment"]:
        abort(404, "Attachment not found.")
    return send_from_directory(upload_dir(), r["attachment"], download_name=r["attachment_name"])
