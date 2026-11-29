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
from werkzeug.security import check_password_hash

load_dotenv()

import database
from database import query, execute, log_action
import helpers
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
                phone = _login_phone(user)
                if not phone:
                    error = "No mobile number is registered for this account. Please contact the system administrator."
                else:
                    token = session.get("csrf_token")
                    session.clear()
                    session["csrf_token"] = token or secrets.token_hex(16)
                    nxt = request.args.get("next")
                    _send_otp(dict(uid=user["user_id"], phone=phone,
                                   next=nxt if nxt and nxt.startswith("/") and not nxt.startswith("//") else None))
                    log_action(user["user_id"], "Login - password verified", "OTP sent by SMS")
                    return redirect(url_for("login_verify"))
        return render_template("login.html", error=error, email=email)

    # ---- Two-step sign in: password + one-time password (OTP) sent by SMS
    OTP_TTL, OTP_MAX_ATTEMPTS, OTP_RESEND_WAIT = 300, 3, 30   # seconds, tries, seconds

    def _login_phone(user):
        """Mobile number that receives the OTP: from the student / advisor profile, or the user record (admin)."""
        phone = user["phone"]
        if user["role"] in ("student", "advisor"):
            row = query(f"SELECT phone FROM {user['role']} WHERE user_id=?", (user["user_id"],), one=True)
            phone = (row and row["phone"]) or phone
        return phone

    def _otp_hash(code):
        return hashlib.sha256((code + app.config["SECRET_KEY"]).encode()).hexdigest()

    def _send_otp(pending):
        code = f"{secrets.randbelow(10**6):06d}"
        pending.update(otp=_otp_hash(code), expires=time.time() + OTP_TTL, sent_at=time.time(), attempts=0)
        session["pending_login"] = pending
        session["demo_otp"] = code          # simulated SMS: the code is shown on the verification page
        return code

    @app.route("/login/verify", methods=["GET", "POST"])
    def login_verify():
        pending = session.get("pending_login")
        if not pending:
            flash("Your verification session has expired. Please sign in again.", "warning")
            return redirect(url_for("login"))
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
                        session.pop("pending_login", None)
                        session.pop("demo_otp", None)
                        log_action(pending["uid"], "Login blocked", "Too many incorrect OTP codes")
                        flash("Too many incorrect codes. For your security, please sign in again.", "error")
                        return redirect(url_for("login"))
                    session["pending_login"] = pending
                    error = f"Incorrect code. You have {left} attempt{'s' if left > 1 else ''} left."
                else:
                    user = query("SELECT * FROM user WHERE user_id=?", (pending["uid"],), one=True)
                    token = session.get("csrf_token")
                    session.clear()
                    session["user_id"] = user["user_id"]
                    session["csrf_token"] = token or secrets.token_hex(16)
                    log_action(user["user_id"], "Login", f"{user['role'].title()} signed in (OTP verified)")
                    return redirect(pending.get("next") or url_for("home_for_role"))
        masked = pending["phone"][:3] + "••••" + pending["phone"][-3:]
        return render_template("login_verify.html", masked=masked, error=error, info=info,
                               remaining=max(0, int(pending["expires"] - time.time())), sms_code=session.get("demo_otp"))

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
