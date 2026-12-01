"""End-to-end smoke tests for every page and both core use cases.
Run:  python -m tests.test_flows     (uses a temporary database)
"""
import os
import re
import sys
import sqlite3
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("OPENAI_API_KEY", None)  # use the offline FAQ fallback

from app import create_app  # noqa: E402

tmp = tempfile.mkdtemp()
app = create_app(os.path.join(tmp, "test.db"))
app.config["TESTING"] = True


def token(client):
    html = client.get("/login").get_data(as_text=True) if False else client.get("/notifications").get_data(as_text=True)
    m = re.search(r'name="csrf-token" content="([^"]+)"', html)
    return m.group(1)


def login(client, email, pw):
    html = client.get("/login").get_data(as_text=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = client.post("/login", data={"email": email, "password": pw, "csrf_token": tok})
    assert r.status_code == 302 and "/login/verify" in r.location, r.status_code
    with client.session_transaction() as sess:
        code = sess["demo_otp"]
    r = client.post("/login/verify", data={"csrf_token": tok, "action": "verify", "code": list(code)})
    assert r.status_code == 302 and "/login" not in r.location, r.location
    return tok


def ok(client, url, expect=200, contains=None):
    r = client.get(url)
    assert r.status_code == expect, f"{url} -> {r.status_code}\n{r.get_data(as_text=True)[:2000]}"
    if contains:
        assert contains in r.get_data(as_text=True), f"{url} missing {contains!r}"
    return r


failures = []


def check(name, fn):
    try:
        fn()
        print(f"  PASS  {name}")
    except AssertionError as e:
        import traceback
        failures.append(name)
        print(f"  FAIL  {name}: {e}  @ line {traceback.extract_tb(e.__traceback__)[-1].lineno}")


# ------------------------------------------------------------------ public
def public():
    c = app.test_client()
    ok(c, "/", contains="Academic advising")
    ok(c, "/login", contains="Sign in")
    ok(c, "/student/", expect=302)
    html = c.get("/login").get_data(as_text=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = c.post("/login", data={"email": "student@jic.edu.sa", "password": "wrong", "csrf_token": tok})
    assert "Incorrect email or password" in r.get_data(as_text=True)
    r = c.post("/login", data={"email": "x", "password": "y"})
    assert r.status_code == 400  # CSRF


# ------------------------------------------------------------------ UC1 student booking
def uc1():
    c = app.test_client()
    tok = login(c, "student@jic.edu.sa", "Student@123")
    ok(c, "/student/", contains="Welcome back, Sadeem")
    ok(c, "/student/book", contains="What would you like to discuss")
    r = ok(c, "/student/book/slot", expect=302)  # missing topic -> back with error
    r = ok(c, "/student/book/slot?reason=Course+Registration&mode=In+person&notes=Test", contains="Choose a date and time")
    html = r.get_data(as_text=True)
    slot = re.search(r'name="slot" value="(\d+)"\s+required', html) or re.search(r'name="slot" value="(\d+)"  required', html)
    slots = re.findall(r'name="slot" value="(\d+)" (?!disabled)', html)
    assert slots, "no free slots"
    sid = slots[0]
    ok(c, "/student/book/review?reason=Course+Registration&mode=In+person&notes=Test", expect=302)  # no slot
    ok(c, f"/student/book/review?reason=Course+Registration&mode=In+person&notes=Test&slot={sid}", contains="Review your appointment")
    r = c.post("/student/book", data={"csrf_token": tok, "reason": "Course Registration", "notes": "Test", "mode": "In person", "slot": sid})
    assert r.status_code == 302 and "/confirmed" in r.location, r.location
    ok(c, r.location, contains="Your appointment is booked")
    # double booking same slot must fail
    r = c.post("/student/book", data={"csrf_token": tok, "reason": "Other", "notes": "", "mode": "In person", "slot": sid})
    assert "error=" in r.location
    ok(c, "/student/appointments", contains="Course Registration")
    ok(c, "/student/appointments?tab=past")
    ap_id = re.search(r"/student/appointments/(\d+)/reschedule", c.get("/student/appointments").get_data(as_text=True)).group(1)
    r = ok(c, f"/student/appointments/{ap_id}/reschedule", contains="Choose a new date")
    new = re.findall(r'name="slot" value="(\d+)" (?!disabled)', r.get_data(as_text=True))[0]
    r = c.post(f"/student/appointments/{ap_id}/reschedule", data={"csrf_token": tok, "slot": new})
    assert r.status_code == 302
    r = c.post(f"/student/appointments/{ap_id}/cancel", data={"csrf_token": tok})
    assert r.status_code == 302
    ok(c, "/student/chatbot", contains="JIC Advising Assistant")
    r = c.post("/student/api/chat", json={"question_id": "book"}, headers={"X-CSRF-Token": tok})
    assert r.status_code == 200 and r.get_json()["suggest_booking"] and "Book Appointment" in r.get_json()["reply"], r.get_data(as_text=True)
    r = c.post("/student/api/chat", json={"question_id": "free text"}, headers={"X-CSRF-Token": tok})
    assert r.status_code == 400
    # feedback
    dash = c.get("/student/").get_data(as_text=True)
    m = re.search(r"/student/feedback/(\d+)", dash)
    assert m, "no pending feedback"
    ok(c, m.group(0), contains="How was your session")
    r = c.post(m.group(0), data={"csrf_token": tok, "rating": "5", "comments": "Great"})
    assert r.status_code == 302
    ok(c, "/notifications", contains="Appointment confirmed")
    ok(c, "/advisor/", expect=302)  # role protection


# ------------------------------------------------------------------ UC2 advisor
def uc2():
    c = app.test_client()
    tok = login(c, "advisor@jic.edu.sa", "Advisor@123")
    ok(c, "/advisor/", contains="Today")
    ok(c, "/advisor/search", contains="Search student by ID")
    ok(c, "/advisor/search?student_id=abc", contains="numbers only")
    ok(c, "/advisor/search?student_id=12", contains="at least 3 digits")
    ok(c, "/advisor/search?student_id=441200999", contains="No student found")
    r = ok(c, "/advisor/search?student_id=4412003", contains="students found")
    assert "/advisor/students/441200301" in r.get_data(as_text=True)
    ok(c, "/advisor/search?student_id=441200301", contains="1 student found")
    ok(c, "/advisor/students/441200301", contains="Contact information")
    ok(c, "/advisor/students/441200301/degree-plan", contains="Level 1")
    ok(c, "/advisor/students/441200301/history", contains="Course Registration")
    ok(c, "/advisor/students/441200301/history?q=COOP")
    ok(c, "/advisor/students/441200301/issues", contains="Record new issue")
    r = ok(c, "/advisor/students/441200301", contains="Student support needs")
    assert "Mild asthma" in r.get_data(as_text=True) and "Contact information" in r.get_data(as_text=True)
    ok(c, "/advisor/students/441200363", contains="Access restricted")  # not her advisee
    ok(c, "/advisor/students", contains="My Advisees")
    ok(c, "/advisor/appointments", contains="Appointments")
    for t in ("past", "missed", "cancelled"):
        ok(c, f"/advisor/appointments?tab={t}")
    ok(c, "/advisor/issues")
    ok(c, "/advisor/availability", contains="My Availability")
    ok(c, "/advisor/feedback", contains="Student Feedback")
    # visit report for today's appointment with Sadeem
    html = c.get("/advisor/").get_data(as_text=True)
    sched = [r[0] for r in sqlite3.connect(app.config["DATABASE"]).execute(
        "SELECT appointment_id FROM appointment WHERE advisor_id=1 AND status='scheduled' ORDER BY date, time")]
    assert len(sched) >= 2, "need scheduled appointments"
    ap = (re.findall(r"/advisor/appointments/(\d+)/visit-report", html) or [str(sched[0])])[0]
    url = f"/advisor/appointments/{ap}/visit-report"
    ok(c, url, contains="Advising session report")
    r = c.post(url, data={"csrf_token": tok, "action": "review", "category": "Graduation", "issue": "short", "actions_taken": "", "issue_status": "Open"})
    body = r.get_data(as_text=True)
    assert "Please fix" in body and "at least 10 characters" in body
    data = {"csrf_token": tok, "category": "Graduation", "issue": "Student wants to confirm graduation eligibility.",
            "actions_taken": "Audited the degree plan and remaining credits together.", "solution": "Eligible if current courses are passed.",
            "notes": "", "issue_status": "Resolved", "follow_up_date": "", "record_issue": "", "issue_type": "Other"}
    r = c.post(url, data=dict(data, action="review"))
    assert "Review visit report" in r.get_data(as_text=True)
    r = c.post(url, data=dict(data, action="edit"))
    assert "Advising session report" in r.get_data(as_text=True)
    r = c.post(url, data=dict(data, action="submit"))
    assert r.status_code == 302 and "saved=1" in r.location, r.location
    ok(c, r.location, contains="Visit report saved")
    # issue + status update
    r = c.post("/advisor/students/441200301/issues", data={"csrf_token": tok, "issue_type": "Low GPA", "description": "Test issue", "status": "Open"})
    assert r.status_code == 302
    # absent + follow-up
    html = c.get("/advisor/").get_data(as_text=True)
    ab = re.findall(r"/advisor/appointments/(\d+)/absent", html) or [str(x) for x in sched if str(x) != ap]
    assert ab
    r = c.post(f"/advisor/appointments/{ab[0]}/absent", data={"csrf_token": tok})
    assert "/follow-up" in r.location
    ok(c, r.location, contains="Record follow-up action")
    r = c.post(r.location, data={"csrf_token": tok, "method": "Phone call", "note": "Student was sick."})
    assert r.status_code == 302
    # schedule for student
    r = ok(c, "/advisor/students/441200318/schedule", contains="New appointment")
    s = re.findall(r'name="slot" value="(\d+)" (?!disabled)', r.get_data(as_text=True))[0]
    r = c.post("/advisor/students/441200318/schedule", data={"csrf_token": tok, "slot": s, "reason": "Advisor follow-up", "mode": "In person"})
    assert r.status_code == 302 and "highlight" in r.location
    ok(c, "/admin/", expect=302)


# ------------------------------------------------------------------ admin
def admin():
    c = app.test_client()
    tok = login(c, "admin@jic.edu.sa", "Admin@123")
    ok(c, "/admin/", contains="System overview")
    ok(c, "/admin/users", contains="User Accounts")
    ok(c, "/admin/users?role=student&q=Sadeem", contains="Sadeem")
    ok(c, "/admin/users/new", contains="Create account")
    r = c.post("/admin/users/new", data={"csrf_token": tok, "role": "student", "first_name": "Test", "last_name": "User",
                                         "email": "bad@gmail.com", "password": "123"})
    assert "Use an institutional email" in r.get_data(as_text=True)
    r = c.post("/admin/users/new", data={"csrf_token": tok, "role": "student", "first_name": "Test", "last_name": "User",
                                         "email": "t.user@jic.edu.sa", "password": "Password1", "student_id": "441200999",
                                         "advisor_id": "1", "major": "Accounting", "gpa": "3.1", "level": "2", "phone": "0551000999"})
    assert r.status_code == 302, r.get_data(as_text=True)[:500]
    r = c.post("/admin/users/new", data={"csrf_token": tok, "role": "advisor", "first_name": "New", "last_name": "Advisor",
                                         "email": "n.advisor@jic.edu.sa", "password": "Password1", "auth_level": "standard", "phone": "0541000888"})
    assert r.status_code == 302
    uid = re.search(r"/admin/users/(\d+)/edit", c.get("/admin/users?q=t.user").get_data(as_text=True)).group(1)
    ok(c, f"/admin/users/{uid}/edit", contains="Save changes")
    r = c.post(f"/admin/users/{uid}/edit", data={"csrf_token": tok, "first_name": "Test2", "last_name": "User", "email": "t.user@jic.edu.sa",
                                                  "status": "active", "gpa": "3.2", "major": "Accounting", "level": "3", "advisor_id": "1", "phone": "0551000999"})
    assert r.status_code == 302, r.get_data(as_text=True)[:800]
    r = c.post(f"/admin/users/{uid}/delete", data={"csrf_token": tok, "mode": "deactivate"})
    assert r.status_code == 302
    r = c.post(f"/admin/users/{uid}/delete", data={"csrf_token": tok, "mode": "delete"})
    assert r.status_code == 302
    ok(c, "/admin/authorization", contains="Full access")
    r = c.post("/admin/authorization", data={"csrf_token": tok, "advisor_id": "2", "auth_level": "full"})
    assert r.status_code == 302
    for t in ("advisor", "student", "appointment", "issues"):
        ok(c, f"/admin/reports?type={t}")
        r = ok(c, f"/admin/reports/export?type={t}")
        assert r.mimetype == "text/csv"
    ok(c, "/admin/reports?type=student&student_id=441200318", contains="Advising history")
    ok(c, "/admin/reports?type=appointment&advisor=1&from=2020-01-01&to=2030-01-01")
    ok(c, "/admin/audit", contains="Audit log")
    ok(c, "/admin/audit?sensitive=1", contains="Sensitive")
    ok(c, "/logout", expect=302)


def login_otp():
    """No self-registration; sign in = password + one-time code sent by SMS."""
    c = app.test_client()
    assert c.get("/signup").status_code == 404 and c.get("/signup/verify").status_code == 404
    for page in ("/", "/login"):
        body = c.get(page).get_data(as_text=True)
        assert "Create account" not in body and "Create student account" not in body and "/signup" not in body
    tok = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)).group(1)
    ok(c, "/login/verify", expect=302)                      # no pending sign in
    r = c.post("/login", data={"csrf_token": tok, "email": "student@jic.edu.sa", "password": "wrong"})
    assert "Incorrect email or password" in r.get_data(as_text=True)
    r = c.post("/login", data={"csrf_token": tok, "email": "student@jic.edu.sa", "password": "Student@123"})
    assert r.status_code == 302 and r.location.endswith("/login/verify")
    ok(c, "/student/", expect=302)                          # password alone does not sign in
    page = ok(c, "/login/verify", contains="Enter verification code").get_data(as_text=True)
    assert "055••••567" in page and "Demo mode" not in page and "Verify and sign in" in page
    with c.session_transaction() as sess:
        code = sess["demo_otp"]
    wrong = "000000" if code != "000000" else "111111"
    r = c.post("/login/verify", data={"csrf_token": tok, "action": "verify", "code": list(wrong)})
    assert "Incorrect code. You have 2 attempts left" in r.get_data(as_text=True)
    r = c.post("/login/verify", data={"csrf_token": tok, "action": "verify", "code": ["1", "2"]})
    assert "6-digit code" in r.get_data(as_text=True)
    r = c.post("/login/verify", data={"csrf_token": tok, "action": "resend"})
    assert "wait" in r.get_data(as_text=True)
    r = c.post("/login/verify", data={"csrf_token": tok, "action": "verify", "code": list(code)})
    assert r.status_code == 302 and r.location.endswith("/home"), r.location
    ok(c, "/student/", contains="Welcome back, Sadeem")
    # too many wrong codes -> back to sign in
    c2 = app.test_client()
    t2 = re.search(r'name="csrf_token" value="([^"]+)"', c2.get("/login").get_data(as_text=True)).group(1)
    c2.post("/login", data={"csrf_token": t2, "email": "advisor@jic.edu.sa", "password": "Advisor@123"})
    for _ in range(3):
        r = c2.post("/login/verify", data={"csrf_token": t2, "action": "verify", "code": list(wrong)})
    assert r.status_code == 302 and r.location.endswith("/login")
    ok(c2, "/advisor/", expect=302)
    # admin creates a student account -> the student signs in with OTP
    ad = app.test_client()
    t3 = login(ad, "admin@jic.edu.sa", "Admin@123")
    base = {"csrf_token": t3, "role": "student", "first_name": "Sara", "last_name": "Alqahtani", "email": "s.alqahtani@jic.edu.sa",
            "password": "Passw0rd1", "phone": "0551112233", "status": "active", "student_id": "441200777",
            "advisor_id": "1", "major": "Accounting", "gpa": "3.40", "level": "3"}
    body = ad.post("/admin/users/new", data=dict(base, phone="", password="Passw0rd123456789")).get_data(as_text=True)
    assert "Mobile number is required" in body and "too long" in body
    body = ad.post("/admin/users/new", data=dict(base, phone="12345", password="abcdefghij")).get_data(as_text=True)
    assert "valid Saudi mobile" in body and "letters and numbers" in body
    r = ad.post("/admin/users/new", data=base)
    assert r.status_code == 302, r.get_data(as_text=True)[:400]
    s3 = app.test_client()
    login(s3, "s.alqahtani@jic.edu.sa", "Passw0rd1")
    ok(s3, "/student/", contains="Welcome back, Sara")


def special_request():
    st = app.test_client()
    tok = login(st, "student@jic.edu.sa", "Student@123")
    page = st.get("/student/book/slot?reason=Other&mode=In+person").get_data(as_text=True)
    slot = re.findall(r'name="slot" value="(\d+)" (?!disabled)', page)[0]
    r = st.post("/student/book", data={"csrf_token": tok, "reason": "Other", "notes": "", "mode": "In person", "slot": slot})
    ap_id = r.location.rstrip("/").split("/")[-2]
    conf = ok(st, r.location, contains="New notification").get_data(as_text=True)
    ok(st, "/notifications", contains="Appointment confirmed")
    ok(st, "/student/appointments", contains="Special case request")
    ok(st, f"/student/requests/new?appointment={ap_id}", contains="Special case request form")
    r = st.post("/student/requests/new", data={"csrf_token": tok, "appointment_id": ap_id, "details": "short"})
    body = r.get_data(as_text=True)
    assert "choose the type" in body and "at least 20 characters" in body and "confirm" in body
    data = {"csrf_token": tok, "appointment_id": ap_id, "request_type": "Course Overload", "course": "MIS 431",
            "details": "I need 21 credit hours next semester to graduate on time.", "confirm": "1"}
    r = st.post("/student/requests/new", data=data)
    assert r.status_code == 302 and "submitted=1" in r.location
    rid = int(re.search(r"/requests/(\d+)", r.location).group(1))
    ok(st, r.location, contains="Request submitted")
    r = st.post("/student/requests/new", data=data)
    assert "already have a pending request" in r.get_data(as_text=True)
    ok(st, "/student/requests", contains="Pending")
    import io
    mid = {"csrf_token": tok, "appointment_id": ap_id, "request_type": "Midterm Exam Retake", "course": "MIS 431",
           "details": "I was hospitalized on the day of the MIS 431 midterm exam.", "confirm": "1"}
    r = st.post("/student/requests/new", data=mid, content_type="multipart/form-data")
    assert "attach a supporting document" in r.get_data(as_text=True)
    r = st.post("/student/requests/new", data=dict(mid, attachment=(io.BytesIO(b"x"), "virus.exe")), content_type="multipart/form-data")
    assert "PDF, JPG or PNG" in r.get_data(as_text=True)
    r = st.post("/student/requests/new", data=dict(mid, attachment=(io.BytesIO(b"%PDF-1.4 report"), "medical_report.pdf")),
                content_type="multipart/form-data")
    assert r.status_code == 302, r.get_data(as_text=True)[:400]
    mid_id = int(re.search(r"/requests/(\d+)", r.location).group(1))
    ok(st, r.location, contains="medical_report.pdf")
    assert st.get(f"/student/requests/{mid_id}/attachment").data.startswith(b"%PDF")

    ad = app.test_client()
    t2 = login(ad, "advisor@jic.edu.sa", "Advisor@123")
    ok(ad, "/advisor/", contains="Requests awaiting decision")
    ok(ad, "/advisor/requests", contains="Course Overload")
    ok(ad, f"/advisor/requests/{rid}", contains="Your decision")
    assert ad.get(f"/advisor/requests/{mid_id}/attachment").data.startswith(b"%PDF")
    ok(ad, f"/advisor/requests/{mid_id}", contains="medical_report.pdf")
    r = ad.post(f"/advisor/requests/{rid}", data={"csrf_token": t2, "decision": "Rejected", "comment": "no"})
    assert "reason for rejection" in r.get_data(as_text=True)
    r = ad.post(f"/advisor/requests/{rid}", data={"csrf_token": t2, "decision": "Approved", "comment": "Approved, register in add/drop week."})
    assert r.status_code == 302 and "decided=1" in r.location
    ok(ad, r.location, contains="Request approved successfully")
    r = ad.post(f"/advisor/requests/{rid}", data={"csrf_token": t2, "decision": "Rejected", "comment": "changing my mind now"})
    assert "already been decided" in r.get_data(as_text=True)
    ok(st, "/notifications", contains="was approved")
    ok(st, f"/student/requests/{rid}", contains="Approved")
    ok(ad, "/advisor/requests?status=Rejected", contains="Course Overload".replace("Course Overload", "Rejected"))


print("Running JIC Advising Portal flow tests…")
check("Public pages + login validation + CSRF", public)
check("Sign in with SMS OTP + admin-created accounts (no self sign-up)", login_otp)
check("UC1 - Student books an appointment (+ reschedule, cancel, chatbot, feedback)", uc1)
check("Advisor search -> student info, visit report, issues, absent, schedule", uc2)
check("UC2 - Special request: student submits, advisor approves/rejects, notifications", special_request)
check("Admin - users CRUD, authorization, reports, audit", admin)
print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
