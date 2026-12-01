"""Admin routes - user accounts, authorization levels, reports, audit log."""
import csv
import re
import io
from datetime import date

from flask import Blueprint, g, render_template, request, redirect, url_for, flash, abort, Response
from werkzeug.security import generate_password_hash

from database import query, execute, log_action, get_db
import helpers
from helpers import login_required

bp = Blueprint("admin", __name__, url_prefix="/admin")

MAJORS = ["Management Information Systems", "Accounting", "Marketing", "Human Resources"]


def _advisors():
    return query("""SELECT a.*, u.first_name, u.last_name, u.email AS uemail, u.status,
                           (SELECT COUNT(*) FROM student s WHERE s.advisor_id=a.advisor_id) AS advisees
                    FROM advisor a JOIN user u ON u.user_id=a.user_id ORDER BY u.first_name""")


@bp.route("/")
@login_required("admin")
def dashboard():
    stats = {
        "students": query("SELECT COUNT(*) c FROM student", one=True)["c"],
        "advisors": query("SELECT COUNT(*) c FROM advisor", one=True)["c"],
        "appointments": query("SELECT COUNT(*) c FROM appointment WHERE status!='cancelled'", one=True)["c"],
        "attendance": query("""SELECT ROUND(100.0*SUM(attendance_status='attended')/NULLIF(SUM(attendance_status IN ('attended','absent')),0)) r
                               FROM appointment""", one=True)["r"] or 0,
        "issues": query("SELECT COUNT(*) c FROM academic_issue WHERE status!='Resolved'", one=True)["c"],
        "rating": query("SELECT ROUND(AVG(rating),1) r FROM feedback", one=True)["r"] or 0,
    }
    issues_by_type = query("SELECT issue_type k, COUNT(*) v FROM academic_issue GROUP BY issue_type ORDER BY v DESC")
    audit = query("""SELECT l.*, u.first_name, u.last_name, u.role FROM audit_log l LEFT JOIN user u ON u.user_id=l.user_id
                     ORDER BY l.log_id DESC LIMIT 8""")
    return render_template("admin/dashboard.html", stats=stats, issues_by_type=issues_by_type, audit=audit,
                           advisors=_advisors())


# --------------------------------------------------------------------------- #
# User accounts CRUD
# --------------------------------------------------------------------------- #
@bp.route("/users")
@login_required("admin")
def users():
    role, q = request.args.get("role", ""), request.args.get("q", "").strip()
    sql = """SELECT u.*, s.student_id, a.department AS adv_dept FROM user u
             LEFT JOIN student s ON s.user_id=u.user_id LEFT JOIN advisor a ON a.user_id=u.user_id WHERE 1=1"""
    args = []
    if role in ("student", "advisor", "admin"):
        sql += " AND u.role=?"
        args.append(role)
    if q:
        sql += " AND (u.first_name LIKE ? OR u.last_name LIKE ? OR u.email LIKE ? OR s.student_id LIKE ?)"
        args += [f"%{q}%"] * 4
    counts = {r: query("SELECT COUNT(*) c FROM user WHERE role=?", (r,), one=True)["c"] for r in ("student", "advisor", "admin")}
    return render_template("admin/users.html", rows=query(sql + " ORDER BY u.role, u.first_name", args),
                           role=role, q=q, counts=counts)


def _user_form_ctx(user=None, extra=None, form=None, errors=None):
    return dict(user=user, extra=extra or {}, form=form or {}, errors=errors or {},
                advisors=_advisors(), majors=MAJORS)


def _validate(f, editing_uid=None):
    errors = {}
    for k, label in [("first_name", "First name"), ("last_name", "Last name"), ("email", "Email")]:
        if not f.get(k, "").strip():
            errors[k] = f"{label} is required."
    email = f.get("email", "").strip().lower()
    if email and not email.endswith("@jic.edu.sa"):
        errors["email"] = "Use an institutional email ending with @jic.edu.sa."
    dup = query("SELECT user_id FROM user WHERE lower(email)=?", (email,), one=True)
    if dup and dup["user_id"] != editing_uid:
        errors["email"] = "This email is already registered."
    pw = f.get("password", "")
    if pw or not editing_uid:
        if len(pw) < 8:
            errors["password"] = "Password is too short: use at least 8 characters."
        elif len(pw) > 16:
            errors["password"] = "Password is too long: use a maximum of 16 characters."
        elif not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
            errors["password"] = "Password must contain both letters and numbers."
    phone = f.get("phone", "").strip()
    if not phone:
        errors["phone"] = "Mobile number is required (the sign-in code is sent to it by SMS)."
    elif not (phone.isdigit() and len(phone) == 10 and phone.startswith("05")):
        errors["phone"] = "Enter a valid Saudi mobile number: 10 digits starting with 05."
    if f.get("role") == "student":
        sid = f.get("student_id", "").strip()
        if not editing_uid:
            if not (sid.isdigit() and len(sid) == 9):
                errors["student_id"] = "Student ID must be 9 digits."
            elif query("SELECT 1 FROM student WHERE student_id=?", (sid,), one=True):
                errors["student_id"] = "This Student ID already exists."
        try:
            gpa = float(f.get("gpa") or 0)
            if not 0 <= gpa <= 4:
                raise ValueError
        except ValueError:
            errors["gpa"] = "GPA must be between 0 and 4."
    return errors


@bp.route("/users/new", methods=["GET", "POST"])
@login_required("admin")
def user_new():
    f = request.form
    if request.method == "POST":
        errors = _validate(f)
        if errors:
            return render_template("admin/user_form.html", **_user_form_ctx(form=f, errors=errors))
        role = f["role"]
        uid = execute("INSERT INTO user (first_name,last_name,email,password,phone,role,status) VALUES (?,?,?,?,?,?,?)",
                      (f["first_name"].strip(), f["last_name"].strip(), f["email"].strip().lower(),
                       generate_password_hash(f["password"]), f["phone"].strip(), role, f.get("status", "active")))
        if role == "student":
            execute("INSERT INTO student (student_id,user_id,advisor_id,phone,major,gpa,department,admission_year,level) VALUES (?,?,?,?,?,?,?,?,?)",
                    (f["student_id"].strip(), uid, f.get("advisor_id") or None, f.get("phone"), f.get("major"),
                     float(f.get("gpa") or 0), "Business Administration", f.get("admission_year") or date.today().year, f.get("level") or 1))
        elif role == "advisor":
            execute("INSERT INTO advisor (user_id,email,phone,department,office,auth_level) VALUES (?,?,?,?,?,?)",
                    (uid, f["email"].strip().lower(), f.get("phone"), f.get("department") or "Business Administration",
                     f.get("office"), f.get("auth_level", "standard")))
        log_action(g.user["user_id"], "User created", f"{role.title()} {f['email']}")
        flash(f"{role.title()} account for {f['first_name']} {f['last_name']} created successfully.", "success")
        return redirect(url_for("admin.users", role=role))
    return render_template("admin/user_form.html", **_user_form_ctx(form={"role": request.args.get("role", "student"), "status": "active"}))


@bp.route("/users/<int:uid>/edit", methods=["GET", "POST"])
@login_required("admin")
def user_edit(uid):
    user = query("SELECT * FROM user WHERE user_id=?", (uid,), one=True)
    if not user:
        abort(404, "User not found.")
    extra = query(f"SELECT * FROM {user['role']} WHERE user_id=?", (uid,), one=True) if user["role"] != "admin" else None
    if request.method == "POST":
        f = request.form.to_dict()
        f["role"] = user["role"]
        errors = _validate(f, editing_uid=uid)
        if errors:
            return render_template("admin/user_form.html", **_user_form_ctx(user, extra, f, errors))
        if uid == g.user["user_id"] and f.get("status") == "inactive":
            flash("You cannot deactivate your own account.", "error")
            return redirect(url_for("admin.user_edit", uid=uid))
        execute("UPDATE user SET first_name=?, last_name=?, email=?, phone=?, status=? WHERE user_id=?",
                (f["first_name"].strip(), f["last_name"].strip(), f["email"].strip().lower(), f["phone"].strip(),
                 f.get("status", "active"), uid))
        if f.get("password"):
            execute("UPDATE user SET password=? WHERE user_id=?", (generate_password_hash(f["password"]), uid))
        if user["role"] == "student":
            execute("UPDATE student SET advisor_id=?, phone=?, major=?, gpa=?, level=? WHERE user_id=?",
                    (f.get("advisor_id") or None, f.get("phone"), f.get("major"), float(f.get("gpa") or 0), f.get("level") or 1, uid))
        elif user["role"] == "advisor":
            execute("UPDATE advisor SET email=?, phone=?, department=?, office=?, auth_level=? WHERE user_id=?",
                    (f["email"].strip().lower(), f.get("phone"), f.get("department"), f.get("office"), f.get("auth_level", "standard"), uid))
        log_action(g.user["user_id"], "User updated", f"{user['role'].title()} {f['email']}")
        flash("Account updated successfully.", "success")
        return redirect(url_for("admin.users", role=user["role"]))
    form = dict(user)
    if extra:
        form.update({k: extra[k] for k in extra.keys() if k != "email"})
    return render_template("admin/user_form.html", **_user_form_ctx(user, extra, form))


@bp.route("/users/<int:uid>/delete", methods=["POST"])
@login_required("admin")
def user_delete(uid):
    user = query("SELECT * FROM user WHERE user_id=?", (uid,), one=True)
    if not user or uid == g.user["user_id"]:
        flash("This account cannot be deleted.", "error")
        return redirect(url_for("admin.users"))
    if request.form.get("mode") == "deactivate":
        execute("UPDATE user SET status='inactive' WHERE user_id=?", (uid,))
        log_action(g.user["user_id"], "User deactivated", user["email"])
        flash(f"{user['first_name']} {user['last_name']}'s account was deactivated.", "success")
    else:
        execute("DELETE FROM user WHERE user_id=?", (uid,))
        log_action(g.user["user_id"], "User deleted", user["email"])
        flash(f"{user['first_name']} {user['last_name']}'s account was permanently deleted.", "success")
    return redirect(url_for("admin.users", role=user["role"]))


# --------------------------------------------------------------------------- #
# Authorization levels
# --------------------------------------------------------------------------- #
@bp.route("/authorization", methods=["GET", "POST"])
@login_required("admin")
def authorization():
    if request.method == "POST":
        aid, level = request.form.get("advisor_id", type=int), request.form.get("auth_level")
        if level in ("standard", "full"):
            execute("UPDATE advisor SET auth_level=? WHERE advisor_id=?", (level, aid))
            name = query("SELECT u.first_name||' '||u.last_name n FROM advisor a JOIN user u ON u.user_id=a.user_id WHERE advisor_id=?", (aid,), one=True)["n"]
            log_action(g.user["user_id"], "Authorization level changed", f"{name} -> {level}")
            flash(f"Authorization level for Ms. {name} set to “{'Full access' if level == 'full' else 'Standard'}”.", "success")
        return redirect(url_for("admin.authorization"))
    return render_template("admin/authorization.html", advisors=_advisors())


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def _report_data(rtype, f):
    dfrom, dto = f.get("from") or "2000-01-01", f.get("to") or "2100-01-01"
    adv = f.get("advisor", type=int) if hasattr(f, "get") else None
    data = {}
    if rtype == "advisor":
        rows = []
        for a in _advisors():
            if adv and a["advisor_id"] != adv:
                continue
            aid = a["advisor_id"]
            q1 = lambda sql: query(sql, (aid, dfrom, dto), one=True)[0] or 0
            rows.append(dict(
                name=f"Ms. {a['first_name']} {a['last_name']}", advisees=a["advisees"],
                appointments=q1("SELECT COUNT(*) FROM appointment WHERE advisor_id=? AND status!='cancelled' AND date BETWEEN ? AND ?"),
                attended=q1("SELECT COUNT(*) FROM appointment WHERE advisor_id=? AND attendance_status='attended' AND date BETWEEN ? AND ?"),
                absent=q1("SELECT COUNT(*) FROM appointment WHERE advisor_id=? AND attendance_status='absent' AND date BETWEEN ? AND ?"),
                sessions=q1("SELECT COUNT(*) FROM advising_detail WHERE advisor_id=? AND kind='session' AND date BETWEEN ? AND ?"),
                issues=q1("SELECT COUNT(*) FROM academic_issue WHERE advisor_id=? AND status!='Resolved' AND date(created_at) BETWEEN ? AND ?"),
                rating=q1("SELECT ROUND(AVG(f.rating),1) FROM feedback f JOIN advising_detail d ON d.detail_id=f.detail_id WHERE d.advisor_id=? AND f.date BETWEEN ? AND ?"),
            ))
        data["rows"] = rows
        data["columns"] = [("name", "Advisor"), ("advisees", "Advisees"), ("appointments", "Appointments"), ("attended", "Attended"),
                           ("absent", "Missed"), ("sessions", "Sessions documented"), ("issues", "Open cases"), ("rating", "Avg rating")]
        data["categories"] = query("SELECT category k, COUNT(*) v FROM advising_detail WHERE kind='session' AND date BETWEEN ? AND ? GROUP BY category ORDER BY v DESC", (dfrom, dto))
    elif rtype == "student":
        rows = query("""SELECT s.student_id, u.first_name||' '||u.last_name AS name, s.major, s.level, s.gpa,
                               (SELECT COUNT(*) FROM advising_detail d WHERE d.student_id=s.student_id AND d.date BETWEEN ? AND ?) AS sessions,
                               (SELECT COUNT(*) FROM appointment ap WHERE ap.student_id=s.student_id AND ap.attendance_status='absent' AND ap.date BETWEEN ? AND ?) AS missed,
                               (SELECT COUNT(*) FROM academic_issue i WHERE i.student_id=s.student_id AND i.status!='Resolved') AS open_issues,
                               (SELECT ROUND(100.0*SUM(CASE WHEN completion_status='Completed' THEN credits ELSE 0 END)/SUM(credits)) FROM degree_plan dp WHERE dp.student_id=s.student_id) AS progress
                        FROM student s JOIN user u ON u.user_id=s.user_id
                        WHERE (? = 0 OR s.advisor_id = ?) ORDER BY u.first_name""",
                     (dfrom, dto, dfrom, dto, adv or 0, adv or 0))
        data["rows"] = [dict(r) for r in rows]
        data["columns"] = [("student_id", "Student ID"), ("name", "Name"), ("major", "Major"), ("level", "Level"), ("gpa", "GPA"),
                           ("progress", "Progress %"), ("sessions", "Sessions"), ("missed", "Missed"), ("open_issues", "Open issues")]
        sid = f.get("student_id")
        if sid:
            data["student"] = helpers.student_full(sid)
            if data["student"]:
                data["progress"] = helpers.degree_progress(sid)
                data["sessions"] = query("SELECT * FROM advising_detail WHERE student_id=? ORDER BY date DESC", (sid,))
                data["issues"] = query("SELECT * FROM academic_issue WHERE student_id=? ORDER BY created_at DESC", (sid,))
    elif rtype == "appointment":
        where, args = "WHERE date BETWEEN ? AND ?", [dfrom, dto]
        if adv:
            where += " AND advisor_id=?"
            args.append(adv)
        tot = query(f"""SELECT COUNT(*) total, SUM(status='scheduled') scheduled, SUM(status='cancelled') cancelled,
                               SUM(attendance_status='attended') attended, SUM(attendance_status='absent') absent
                        FROM appointment {where}""", args, one=True)
        data["totals"] = dict(tot)
        done = (tot["attended"] or 0) + (tot["absent"] or 0)
        data["attendance_rate"] = round(100 * (tot["attended"] or 0) / done) if done else 0
        data["by_weekday"] = query(f"""SELECT CASE strftime('%w',date) WHEN '0' THEN 'Sun' WHEN '1' THEN 'Mon' WHEN '2' THEN 'Tue'
                                       WHEN '3' THEN 'Wed' WHEN '4' THEN 'Thu' WHEN '5' THEN 'Fri' ELSE 'Sat' END k,
                                       COUNT(*) v, strftime('%w',date) o FROM appointment {where} AND status!='cancelled' GROUP BY o ORDER BY o""", args)
        data["by_time"] = query(f"SELECT time k, COUNT(*) v FROM appointment {where} AND status!='cancelled' GROUP BY time ORDER BY time", args)
        data["rows"] = [dict(r) for r in query(f"""SELECT ap.date, ap.time, u.first_name||' '||u.last_name AS student, ap.student_id,
                                    au.first_name||' '||au.last_name AS advisor, ap.reason, ap.status, ap.attendance_status
                                    FROM appointment ap JOIN student s ON s.student_id=ap.student_id JOIN user u ON u.user_id=s.user_id
                                    JOIN advisor a ON a.advisor_id=ap.advisor_id JOIN user au ON au.user_id=a.user_id
                                    WHERE ap.date BETWEEN ? AND ? {"AND ap.advisor_id=?" if adv else ""} ORDER BY ap.date DESC, ap.time""", args)]
        data["columns"] = [("date", "Date"), ("time", "Time"), ("student", "Student"), ("student_id", "ID"), ("advisor", "Advisor"),
                           ("reason", "Reason"), ("status", "Status"), ("attendance_status", "Attendance")]
    elif rtype == "issues":
        where, args = "WHERE date(i.created_at) BETWEEN ? AND ?", [dfrom, dto]
        if adv:
            where += " AND i.advisor_id=?"
            args.append(adv)
        base = f"FROM academic_issue i JOIN student s ON s.student_id=i.student_id JOIN user u ON u.user_id=s.user_id {where}"
        data["by_type"] = query(f"SELECT i.issue_type k, COUNT(*) v {base} GROUP BY i.issue_type ORDER BY v DESC", args)
        data["by_status"] = query(f"SELECT i.status k, COUNT(*) v {base} GROUP BY i.status", args)
        data["by_major"] = query(f"SELECT s.major k, COUNT(*) v {base} GROUP BY s.major ORDER BY v DESC", args)
        data["rows"] = [dict(r) for r in query(f"""SELECT date(i.created_at) AS created, i.student_id, u.first_name||' '||u.last_name AS student,
                                                   s.major, i.issue_type, i.description, i.status {base} ORDER BY i.created_at DESC""", args)]
        data["columns"] = [("created", "Date"), ("student_id", "Student ID"), ("student", "Student"), ("major", "Major"),
                           ("issue_type", "Type"), ("description", "Description"), ("status", "Status")]
    return data


@bp.route("/reports")
@login_required("admin")
def reports():
    rtype = request.args.get("type", "advisor")
    if rtype not in ("advisor", "student", "appointment", "issues"):
        rtype = "advisor"
    data = _report_data(rtype, request.args)
    log_action(g.user["user_id"], "Report generated", f"{rtype.title()} report")
    students = query("SELECT s.student_id, u.first_name, u.last_name FROM student s JOIN user u ON u.user_id=s.user_id ORDER BY u.first_name")
    export_args = {k: v for k, v in request.args.items() if v}
    export_args["type"] = rtype
    return render_template("admin/reports.html", rtype=rtype, data=data, advisors=_advisors(), students=students,
                           f=request.args, export_url=url_for("admin.reports_export", **export_args))


@bp.route("/reports/export")
@login_required("admin")
def reports_export():
    rtype = request.args.get("type", "advisor")
    data = _report_data(rtype, request.args)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([label for _, label in data["columns"]])
    for r in data["rows"]:
        w.writerow([r.get(k, "") if isinstance(r, dict) else r[k] for k, _ in data["columns"]])
    log_action(g.user["user_id"], "Report exported", f"{rtype.title()} report (CSV)")
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=jic_{rtype}_report_{date.today()}.csv"})


@bp.route("/audit")
@login_required("admin")
def audit():
    q = request.args.get("q", "").strip()
    sql = """SELECT l.*, u.first_name, u.last_name, u.role FROM audit_log l LEFT JOIN user u ON u.user_id=l.user_id WHERE 1=1"""
    args = []
    if q:
        sql += " AND (l.action LIKE ? OR l.details LIKE ? OR u.first_name LIKE ? OR u.last_name LIKE ?)"
        args += [f"%{q}%"] * 4
    if request.args.get("sensitive"):
        sql += " AND l.action LIKE 'Sensitive%'"
    return render_template("admin/audit.html", rows=query(sql + " ORDER BY l.log_id DESC LIMIT 300", args), q=q,
                           sensitive=request.args.get("sensitive"))
