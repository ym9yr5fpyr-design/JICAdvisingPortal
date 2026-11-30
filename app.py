"""
JIC Advising Portal
Jubail Industrial College - Business Administration Department (MIS 451 Capstone)

Run:   python app.py      ->  http://127.0.0.1:5000
"""
import hashlib
import os
import re
import secrets
import time
from datetime import date

from dotenv import load_dotenv
from flask import Flask, g, render_template, request, redirect, url_for, session, flash, abort, jsonify
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()

import database
from database import query, execute, log_action
import helpers
import sms
from helpers import login_required

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def create_app(db_path=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY", "dev-change-me-" + "jic-advising"),
        DATABASE=db_path or os.getenv("DATABASE_PATH", os.path.join(BASE_DIR, "instance", "jic_advising.db")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    database.init_db(app)
    app.teardown_appcontext(database.close_db)

    # ---- Jinja filters
    app.jinja_env.filters.update(
        date=helpers.fmt_date, time=helpers.fmt_time, dt=helpers.fmt_dt, rel=helpers.rel_day,
    )
    app.jinja_env.globals.update(initials=helpers.initials)

    # ---- Request hooks
    @app.before_request
    def before():
        helpers.load_user()
        if request.method == "POST" and not app.config.get("TESTING_NO_CSRF"):
            sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
            if not sent or sent != session.get("csrf_token"):
                abort(400, "Invalid or missing form token. Please refresh the page and try again.")

    @app.context_processor
    def inject():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)
        unread, recent = 0, []
        if g.get("user"):
            unread = query("SELECT COUNT(*) c FROM notification WHERE user_id=? AND is_read=0",
                           (g.user["user_id"],), one=True)["c"]
            recent = query("SELECT * FROM notification WHERE user_id=? ORDER BY date_time DESC, notification_id DESC LIMIT 5",
                           (g.user["user_id"],))
        pending_requests = 0
        if g.get("advisor"):
            pending_requests = query("SELECT COUNT(*) c FROM special_request WHERE advisor_id=? AND status='Pending'",
                                     (g.advisor["advisor_id"],), one=True)["c"]
        return dict(csrf_token=session["csrf_token"], today=date.today(), unread_count=unread, recent_notifications=recent,
                    pending_requests=pending_requests, prototype=app.config.get("PROTOTYPE", False),
                    current_user=g.get("user"), current_student=g.get("student"), current_advisor=g.get("advisor"))

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def error_page(err):
        return render_template("error.html", code=err.code,
                               message=getattr(err, "description", "Something went wrong.")), err.code

    # ------------------------------------------------------------------ #
    # Public
    # ------------------------------------------------------------------ #
    @app.route("/")
    def landing():
        stats = {
            "students": query("SELECT COUNT(*) c FROM student", one=True)["c"],
            "advisors": query("SELECT COUNT(*) c FROM advisor", one=True)["c"],
            "sessions": query("SELECT COUNT(*) c FROM advising_detail", one=True)["c"],
            "rating": query("SELECT ROUND(AVG(rating),1) r FROM feedback", one=True)["r"] or 0,
        }
        return render_template("landing.html", stats=stats)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("home_for_role"))
        error, email = None, request.args.get("email", "")
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = query("SELECT * FROM user WHERE lower(email)=?", (email,), one=True)
            if not email or not password:
                error = "Please enter your institutional email and password."
            elif not user or not check_password_hash(user["password"], password):
                error = "Incorrect email or password. Please try again."
            elif user["status"] != "active":
                error = "Your account is inactive. Please contact the system administrator."
            else:
                token = session.get("csrf_token")
                session.clear()
                session["user_id"] = user["user_id"]
                session["csrf_token"] = token or secrets.token_hex(16)
                log_action(user["user_id"], "Login", f"{user['role'].title()} signed in")
                nxt = request.args.get("next")
                if nxt and nxt.startswith("/") and not nxt.startswith("//"):
                    return redirect(nxt)
                return redirect(url_for("home_for_role"))
        return render_template("login.html", error=error, email=email)

    MAJORS = ["Management Information Systems", "Accounting", "Marketing", "Human Resources"]
    OTP_TTL, OTP_MAX_ATTEMPTS, OTP_RESEND_WAIT = 300, 3, 30   # seconds, tries, seconds

    def _otp_hash(code):
        return hashlib.sha256((code + app.config["SECRET_KEY"]).encode()).hexdigest()

    def _send_otp(pending):
        code = f"{secrets.randbelow(10**6):06d}"
        pending.update(otp=_otp_hash(code), expires=time.time() + OTP_TTL, sent_at=time.time(), attempts=0)
        sms.send(pending["phone"], f"JIC Advising Portal: your verification code is {code}. It expires in 5 minutes.")
        session["pending_signup"] = pending
        if not sms.configured():
            session["demo_otp"] = code      # demo mode only (no SMS gateway): shown on the verification page
        return code

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        """Student self-registration -> phone verification with a one-time password (OTP)."""
        if g.user:
            return redirect(url_for("home_for_role"))
        f, errors = request.form, {}
        if request.method == "POST":
            first, last = f.get("first_name", "").strip(), f.get("last_name", "").strip()
            sid, email = f.get("student_id", "").strip(), f.get("email", "").strip().lower()
            phone, major = f.get("phone", "").strip(), f.get("major", "")
            pw, pw2 = f.get("password", ""), f.get("confirm_password", "")
            if not first:
                errors["first_name"] = "First name is required."
            elif len(first) > 30:
                errors["first_name"] = "First name must not exceed 30 characters."
            if not last:
                errors["last_name"] = "Last name is required."
            elif len(last) > 30:
                errors["last_name"] = "Last name must not exceed 30 characters."
            if not (sid.isdigit() and len(sid) == 9):
                errors["student_id"] = "Student ID must be exactly 9 digits."
            elif query("SELECT 1 FROM student WHERE student_id=?", (sid,), one=True):
                errors["student_id"] = "An account with this Student ID already exists."
            if not re.fullmatch(r"[a-z0-9._%+-]+@jic\.edu\.sa", email):
                errors["email"] = "Use your institutional email ending with @jic.edu.sa."
            elif query("SELECT 1 FROM user WHERE lower(email)=?", (email,), one=True):
                errors["email"] = "This email is already registered. Try signing in."
            if not (phone.isdigit() and len(phone) == 10 and phone.startswith("05")):
                errors["phone"] = "Enter a valid Saudi mobile number: 10 digits starting with 05."
            if major not in MAJORS:
                errors["major"] = "Please choose your major."
            level = f.get("level", type=int)
            if not level or not 1 <= level <= 8:
                errors["level"] = "Please choose your current level."
            try:
                gpa = float(f.get("gpa") or "")
                if not 0 <= gpa <= 4:
                    raise ValueError
            except ValueError:
                gpa = None
                errors["gpa"] = "GPA must be a number between 0.00 and 4.00."
            if len(pw) < 8:
                errors["password"] = "Password is too short: use at least 8 characters."
            elif len(pw) > 16:
                errors["password"] = "Password is too long: use a maximum of 16 characters."
            elif not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
                errors["password"] = "Password must contain both letters and numbers."
            elif pw != pw2:
                errors["confirm_password"] = "Passwords do not match."
            if not f.get("terms"):
                errors["terms"] = "You must confirm your information to continue."
            if not errors:
                pending = dict(first=first, last=last, sid=sid, email=email, phone=phone, major=major, level=level,
                               gpa=gpa, pw=generate_password_hash(pw))
                _send_otp(pending)
                return redirect(url_for("signup_verify"))
        return render_template("signup.html", form=f, errors=errors, majors=MAJORS)

    @app.route("/signup/verify", methods=["GET", "POST"])
    def signup_verify():
        pending = session.get("pending_signup")
        if not pending:
            flash("Your verification session has expired. Please fill in the sign-up form again.", "warning")
            return redirect(url_for("signup"))
        error, info = None, None
        if request.method == "POST":
            if request.form.get("action") == "resend":
                wait = int(OTP_RESEND_WAIT - (time.time() - pending["sent_at"]))
                if wait > 0:
                    error = f"Please wait {wait} seconds before requesting a new code."
                else:
                    _send_otp(pending)
                    info = "A new verification code was sent to your mobile number."
            else:
                code = re.sub(r"\D", "", "".join(request.form.getlist("code")))
                if len(code) != 6:
                    error = "Enter the 6-digit code sent to your mobile number."
                elif time.time() > pending["expires"]:
                    error = "This code has expired. Tap “Resend code” to get a new one."
                elif _otp_hash(code) != pending["otp"]:
                    pending["attempts"] += 1
                    left = OTP_MAX_ATTEMPTS - pending["attempts"]
                    if left <= 0:
                        session.pop("pending_signup", None)
                        session.pop("demo_otp", None)
                        flash("Too many incorrect codes. For your security, please sign up again.", "error")
                        return redirect(url_for("signup"))
                    session["pending_signup"] = pending
                    error = f"Incorrect code. You have {left} attempt{'s' if left > 1 else ''} left."
                else:
                    _create_student(pending)
                    session.pop("pending_signup", None)
                    session.pop("demo_otp", None)
                    flash("Your mobile number was verified and your account was created. Please sign in.", "success")
                    return redirect(url_for("login", email=pending["email"]))
        masked = pending["phone"][:3] + "••••" + pending["phone"][-3:]
        return render_template("signup_verify.html", masked=masked, error=error, info=info,
                               remaining=max(0, int(pending["expires"] - time.time())),
                               demo_code=session.get("demo_otp") if app.config.get("SHOW_DEMO_OTP", True) and not sms.configured() else None)

    def _create_student(p):
        uid = execute("INSERT INTO user (first_name,last_name,email,password,role) VALUES (?,?,?,?, 'student')",
                      (p["first"], p["last"], p["email"], p["pw"]))
        adv = query("""SELECT a.advisor_id FROM advisor a JOIN user u ON u.user_id=a.user_id WHERE u.status='active'
                       ORDER BY (SELECT COUNT(*) FROM student s WHERE s.advisor_id=a.advisor_id) LIMIT 1""", one=True)
        level = p["level"]
        execute("INSERT INTO student (student_id,user_id,advisor_id,phone,major,gpa,department,admission_year,level) "
                "VALUES (?,?,?,?,?,?, 'Business Administration', ?, ?)",
                (p["sid"], uid, adv["advisor_id"] if adv else None, p["phone"], p["major"], p["gpa"],
                 date.today().year - (level - 1) // 2, level))
        for code, name, cr, sem in database.COURSES:
            status = "Completed" if sem < level else ("In Progress" if sem == level else "Remaining")
            execute("INSERT INTO degree_plan (student_id,course_code,course,credits,semester,completion_status) VALUES (?,?,?,?,?,?)",
                    (p["sid"], code, name, cr, sem, status))
        if adv:
            adv_uid = query("SELECT user_id FROM advisor WHERE advisor_id=?", (adv["advisor_id"],), one=True)["user_id"]
            database.notify(adv_uid, f"New advisee registered: {p['first']} {p['last']} ({p['sid']}).", "info")
        database.notify(uid, "Welcome to JIC Advising Portal! Your mobile number is verified and your advisor has been assigned.", "success")
        log_action(uid, "Student registered", f"{p['sid']} - {p['email']} (phone verified by OTP)")

    @app.route("/logout")
    def logout():
        if g.user:
            log_action(g.user["user_id"], "Logout", "Session terminated")
        session.clear()
        flash("You have been signed out securely.", "success")
        return redirect(url_for("login"))

    @app.route("/home")
    @login_required()
    def home_for_role():
        return redirect(url_for({"student": "student.dashboard", "advisor": "advisor.dashboard",
                                 "admin": "admin.dashboard"}[g.user["role"]]))

    @app.route("/notifications")
    @login_required()
    def notifications():
        rows = query("SELECT * FROM notification WHERE user_id=? ORDER BY date_time DESC, notification_id DESC",
                     (g.user["user_id"],))
        return render_template("notifications.html", rows=rows)

    @app.route("/notifications/read", methods=["POST"])
    @login_required()
    def notifications_read():
        execute("UPDATE notification SET is_read=1 WHERE user_id=?", (g.user["user_id"],))
        flash("All notifications marked as read.", "success")
        return redirect(request.referrer or url_for("notifications"))

    @app.cli.command("reset-db")
    def reset_db():
        """Delete the database and re-create fresh demo data (dates relative to today)."""
        if os.path.exists(app.config["DATABASE"]):
            os.remove(app.config["DATABASE"])
        database.init_db(app)
        print("Database reset with fresh demo data.")

    # ---- Blueprints
    from routes_student import bp as student_bp
    from routes_advisor import bp as advisor_bp
    from routes_admin import bp as admin_bp
    app.register_blueprint(student_bp)
    app.register_blueprint(advisor_bp)
    app.register_blueprint(admin_bp)
    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=int(os.getenv("PORT", 5000)))
