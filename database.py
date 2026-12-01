"""
JIC Advising Portal - Database layer (SQLite)
Schema follows the project ERD: User, Advisor, Student, Availability, Appointment,
AdvisingDetail, Feedback, DegreePlan, StudentSupportNeeds, ChatbotAssistance,
Notification  + AcademicIssue and AuditLog (required by use cases / NFRs).
"""
import os
import sqlite3
import random
from datetime import date, datetime, timedelta

from flask import g, current_app
from werkzeug.security import generate_password_hash

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS user (
    user_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    first_name  TEXT NOT NULL,
    last_name   TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    password    TEXT NOT NULL,
    phone       TEXT,                 -- mobile number that receives the sign-in OTP (SMS)
    role        TEXT NOT NULL CHECK (role IN ('student','advisor','admin')),
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','inactive')),
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS advisor (
    advisor_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL UNIQUE REFERENCES user(user_id) ON DELETE CASCADE,
    email       TEXT,
    phone       TEXT,
    department  TEXT,
    office      TEXT,
    auth_level  TEXT NOT NULL DEFAULT 'standard' CHECK (auth_level IN ('standard','full'))
);

CREATE TABLE IF NOT EXISTS student (
    student_id      TEXT PRIMARY KEY,
    user_id         INTEGER NOT NULL UNIQUE REFERENCES user(user_id) ON DELETE CASCADE,
    advisor_id      INTEGER REFERENCES advisor(advisor_id) ON DELETE SET NULL,
    phone           TEXT,
    major           TEXT,
    gpa             REAL,
    department      TEXT,
    admission_year  INTEGER,
    level           INTEGER
);

CREATE TABLE IF NOT EXISTS availability (
    availability_id INTEGER PRIMARY KEY AUTOINCREMENT,
    advisor_id      INTEGER NOT NULL REFERENCES advisor(advisor_id) ON DELETE CASCADE,
    date            TEXT NOT NULL,
    start_time      TEXT NOT NULL,
    end_time        TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'available' CHECK (status IN ('available','booked','blocked')),
    UNIQUE (advisor_id, date, start_time)
);

CREATE TABLE IF NOT EXISTS appointment (
    appointment_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id        TEXT NOT NULL REFERENCES student(student_id) ON DELETE CASCADE,
    advisor_id        INTEGER NOT NULL REFERENCES advisor(advisor_id) ON DELETE CASCADE,
    availability_id   INTEGER REFERENCES availability(availability_id) ON DELETE SET NULL,
    date              TEXT NOT NULL,
    time              TEXT NOT NULL,
    end_time          TEXT,
    location          TEXT,
    mode              TEXT DEFAULT 'In person',
    reason            TEXT,
    notes             TEXT,
    status            TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','completed','cancelled')),
    attendance_status TEXT NOT NULL DEFAULT 'pending' CHECK (attendance_status IN ('pending','attended','absent')),
    created_by        TEXT,
    created_at        TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS advising_detail (
    detail_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_id  INTEGER UNIQUE REFERENCES appointment(appointment_id) ON DELETE CASCADE,
    student_id      TEXT NOT NULL REFERENCES student(student_id) ON DELETE CASCADE,
    advisor_id      INTEGER NOT NULL REFERENCES advisor(advisor_id) ON DELETE CASCADE,
    category        TEXT,
    issue           TEXT NOT NULL,
    actions_taken   TEXT NOT NULL,
    solution        TEXT,
    notes           TEXT,
    date            TEXT NOT NULL,
    issue_status    TEXT NOT NULL DEFAULT 'Open' CHECK (issue_status IN ('Open','In Progress','Resolved')),
    follow_up_date  TEXT,
    kind            TEXT NOT NULL DEFAULT 'session' CHECK (kind IN ('session','follow_up'))
);

CREATE TABLE IF NOT EXISTS feedback (
    feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
    detail_id   INTEGER NOT NULL UNIQUE REFERENCES advising_detail(detail_id) ON DELETE CASCADE,
    rating      INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comments    TEXT,
    date        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS degree_plan (
    degree_plan_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id        TEXT NOT NULL REFERENCES student(student_id) ON DELETE CASCADE,
    course_code       TEXT NOT NULL,
    course            TEXT NOT NULL,
    credits           INTEGER NOT NULL DEFAULT 3,
    semester          INTEGER NOT NULL,
    completion_status TEXT NOT NULL CHECK (completion_status IN ('Completed','In Progress','Remaining')),
    grade             TEXT
);

CREATE TABLE IF NOT EXISTS student_support_needs (
    support_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id          TEXT NOT NULL UNIQUE REFERENCES student(student_id) ON DELETE CASCADE,
    support_details     TEXT NOT NULL,
    recommended_action  TEXT,
    last_updated        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chatbot_assistance (
    assistance_id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id    TEXT NOT NULL REFERENCES student(student_id) ON DELETE CASCADE,
    message       TEXT NOT NULL,
    response      TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS notification (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES user(user_id) ON DELETE CASCADE,
    appointment_id  INTEGER REFERENCES appointment(appointment_id) ON DELETE CASCADE,
    message         TEXT NOT NULL,
    type            TEXT NOT NULL DEFAULT 'info',
    date_time       TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    is_read         INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS academic_issue (
    issue_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id  TEXT NOT NULL REFERENCES student(student_id) ON DELETE CASCADE,
    advisor_id  INTEGER NOT NULL REFERENCES advisor(advisor_id) ON DELETE CASCADE,
    issue_type  TEXT NOT NULL CHECK (issue_type IN ('Academic Warning','Low GPA','Missing Requirement','Attendance','Other')),
    description TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','In Progress','Resolved')),
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS special_request (
    request_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id      TEXT NOT NULL REFERENCES student(student_id) ON DELETE CASCADE,
    advisor_id      INTEGER NOT NULL REFERENCES advisor(advisor_id) ON DELETE CASCADE,
    appointment_id  INTEGER REFERENCES appointment(appointment_id) ON DELETE SET NULL,
    request_type    TEXT NOT NULL,
    course          TEXT,
    details         TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending','Approved','Rejected')),
    attachment      TEXT,
    attachment_name TEXT,
    advisor_comment TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    decided_at      TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER REFERENCES user(user_id) ON DELETE SET NULL,
    action      TEXT NOT NULL,
    details     TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""


# --------------------------------------------------------------------------- #
# Connection helpers
# --------------------------------------------------------------------------- #
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def log_action(user_id, action, details=""):
    execute("INSERT INTO audit_log (user_id, action, details) VALUES (?,?,?)",
            (user_id, action, details))


def notify(user_id, message, type_="info", appointment_id=None):
    execute("INSERT INTO notification (user_id, appointment_id, message, type) VALUES (?,?,?,?)",
            (user_id, appointment_id, message, type_))


# --------------------------------------------------------------------------- #
# Init + seed
# --------------------------------------------------------------------------- #
WORK_DAYS = {6, 0, 1, 2, 3}           # Sun..Thu  (Python: Mon=0 ... Sun=6)
SLOT_TIMES = ["08:30", "09:00", "09:30", "10:00", "10:30", "11:00", "12:30", "13:00", "13:30"]


def _plus30(t):
    h, m = map(int, t.split(":"))
    m += 30
    return f"{h + m // 60:02d}:{m % 60:02d}"


def _work_days(start, count, forward=True):
    days, d = [], start
    while len(days) < count:
        if d.weekday() in WORK_DAYS:
            days.append(d)
        d = d + timedelta(days=1 if forward else -1)
    return days


def init_db(app):
    path = app.config["DATABASE"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = [r[1] for r in con.execute("PRAGMA table_info(special_request)")]
    for col in ("attachment", "attachment_name"):
        if col not in cols:
            con.execute(f"ALTER TABLE special_request ADD COLUMN {col} TEXT")
    if "phone" not in [r[1] for r in con.execute("PRAGMA table_info(user)")]:
        con.execute("ALTER TABLE user ADD COLUMN phone TEXT")
        con.execute("UPDATE user SET phone='0500000001' WHERE role='admin' AND email='admin@jic.edu.sa'")
    if con.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 0:
        seed(con)
    ensure_future_slots(con)
    con.commit()
    con.close()


def ensure_future_slots(con, days_ahead=15):
    """Keep the demo alive: every advisor always has open slots for the next 3 weeks."""
    today = date.today()
    advisors = [r[0] for r in con.execute("SELECT advisor_id FROM advisor")]
    for d in _work_days(today, days_ahead):
        for adv in advisors:
            for t in SLOT_TIMES:
                con.execute("INSERT OR IGNORE INTO availability (advisor_id, date, start_time, end_time, status) "
                            "VALUES (?,?,?,?, 'available')", (adv, d.isoformat(), t, _plus30(t)))


COURSES = [
    # (code, name, credits, semester)
    ("ENGL 101", "English Language I", 3, 1), ("MATH 101", "Business Mathematics", 3, 1),
    ("MGT 101", "Principles of Management", 3, 1), ("ISLM 101", "Islamic Culture I", 2, 1),
    ("IT 101", "Computer Applications", 3, 1),
    ("ENGL 102", "English Language II", 3, 2), ("ACC 101", "Principles of Accounting I", 3, 2),
    ("ECON 101", "Microeconomics", 3, 2), ("STAT 101", "Business Statistics", 3, 2),
    ("ARAB 101", "Arabic Writing Skills", 2, 2),
    ("MIS 201", "Introduction to MIS", 3, 3), ("ACC 102", "Principles of Accounting II", 3, 3),
    ("MKT 201", "Principles of Marketing", 3, 3), ("FIN 201", "Financial Management", 3, 3),
    ("MIS 221", "Database Fundamentals", 3, 4), ("MIS 241", "Programming for Business", 3, 4),
    ("HRM 201", "Human Resource Management", 3, 4), ("BUS 210", "Business Communication", 3, 4),
    ("MIS 311", "Systems Analysis and Design", 3, 5), ("MIS 321", "Database Management Systems", 3, 5),
    ("MIS 331", "Business Networks", 3, 5), ("OPM 301", "Operations Management", 3, 5),
    ("MIS 341", "Web Application Development", 3, 6), ("MIS 351", "IT Project Management", 3, 6),
    ("MIS 361", "E-Business", 3, 6), ("BUS 320", "Business Ethics", 2, 6),
    ("MIS 411", "Information Security", 3, 7), ("MIS 421", "Enterprise Systems (ERP)", 3, 7),
    ("MIS 431", "Business Intelligence", 3, 7), ("COOP 400", "Cooperative Training", 6, 7),
    ("MIS 451", "Capstone Project", 3, 8), ("MIS 461", "IT Strategy & Governance", 3, 8),
    ("MIS 471", "Data Analytics for Business", 3, 8),
]
GRADES = ["A+", "A", "A", "B+", "B+", "B", "B", "C+", "C"]


def seed(con):
    pw = lambda p: generate_password_hash(p)
    c = con.cursor()

    def add_user(fn, ln, email, password, role, status="active", phone=None):
        c.execute("INSERT INTO user (first_name,last_name,email,password,phone,role,status) VALUES (?,?,?,?,?,?,?)",
                  (fn, ln, email, pw(password), phone, role, status))
        return c.lastrowid

    # ---- Admin
    add_user("System", "Admin", "admin@jic.edu.sa", "Admin@123", "admin", phone="0500000001")

    # ---- Advisors
    advisors = [
        ("Aeshah", "Alharbi", "advisor@jic.edu.sa", "0541122334", "Business Administration", "Building B, Office 214", "full"),
        ("Mona", "Alzahrani", "m.alzahrani@jic.edu.sa", "0541133545", "Business Administration", "Building B, Office 219", "standard"),
        ("Reem", "Aldossary", "r.aldossary@jic.edu.sa", "0541144756", "Business Administration", "Building B, Office 222", "full"),
    ]
    adv_ids = []
    for fn, ln, em, ph, dep, off, lvl in advisors:
        uid = add_user(fn, ln, em, "Advisor@123", "advisor", phone=ph)
        c.execute("INSERT INTO advisor (user_id,email,phone,department,office,auth_level) VALUES (?,?,?,?,?,?)",
                  (uid, em, ph, dep, off, lvl))
        adv_ids.append(c.lastrowid)

    # ---- Students (first one = demo login)
    students = [
        ("441200301", "Sadeem", "Alharbi", "student@jic.edu.sa", "0551234567", "Management Information Systems", 3.62, 2022, 7, 0),
        ("441200318", "Lama", "Alshehri", "l.alshehri@jic.edu.sa", "0552345678", "Management Information Systems", 2.14, 2022, 6, 0),
        ("441200325", "Shahad", "Alharthi", "s.alharthi@jic.edu.sa", "0553456789", "Accounting", 3.05, 2023, 5, 0),
        ("441200337", "Joud", "Alghamdi", "j.alghamdi@jic.edu.sa", "0554567890", "Marketing", 1.88, 2023, 4, 0),
        ("441200342", "Raghad", "Alanazi", "r.alanazi@jic.edu.sa", "0555678901", "Management Information Systems", 3.91, 2021, 8, 0),
        ("441200356", "Dana", "Almalki", "d.almalki@jic.edu.sa", "0556789012", "Human Resources", 2.77, 2023, 5, 0),
        ("441200363", "Maha", "Alotaibi", "m.alotaibi@jic.edu.sa", "0557890123", "Accounting", 3.34, 2022, 6, 1),
        ("441200371", "Wejdan", "Alsubaie", "w.alsubaie@jic.edu.sa", "0558901234", "Marketing", 2.45, 2024, 3, 1),
        ("441200384", "Atheer", "Alrashidi", "a.alrashidi@jic.edu.sa", "0559012345", "Management Information Systems", 3.18, 2022, 7, 2),
        ("441200392", "Ghada", "Alyami", "g.alyami@jic.edu.sa", "0550123456", "Human Resources", 2.96, 2023, 4, 2),
    ]
    rnd = random.Random(42)
    for sid, fn, ln, em, ph, major, gpa, year, level, adv_idx in students:
        uid = add_user(fn, ln, em, "Student@123", "student", phone=ph)
        c.execute("INSERT INTO student (student_id,user_id,advisor_id,phone,major,gpa,department,admission_year,level) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (sid, uid, adv_ids[adv_idx], ph, major, gpa, "Business Administration", year, level))
        # Degree plan
        for code, name, cr, sem in COURSES:
            if sem < level:
                status, grade = "Completed", rnd.choice(GRADES if gpa > 2.5 else GRADES[4:] + ["D+", "D"])
            elif sem == level:
                status, grade = "In Progress", None
            else:
                status, grade = "Remaining", None
            c.execute("INSERT INTO degree_plan (student_id,course_code,course,credits,semester,completion_status,grade) "
                      "VALUES (?,?,?,?,?,?,?)", (sid, code, name, cr, sem, status, grade))
        # one failed / missing requirement for low GPA students
        if gpa < 2.3:
            c.execute("UPDATE degree_plan SET completion_status='Remaining', grade='F' WHERE student_id=? AND course_code='STAT 101'", (sid,))

    # ---- Support needs (sensitive)
    today = date.today()
    c.executemany("INSERT INTO student_support_needs (student_id,support_details,recommended_action,last_updated) VALUES (?,?,?,?)", [
        ("441200301", "Mild asthma - may need short breaks during long sessions and exams.",
         "Allow seating near the exit; inform exam proctors when needed.", today.isoformat()),
        ("441200318", "Diagnosed dyslexia (documented by college clinic).",
         "Extra 25% exam time; provide lecture slides in advance.", today.isoformat()),
        ("441200337", "Recovering from surgery - limited mobility this semester.",
         "Prefer ground-floor classrooms; flexible attendance for medical appointments.", today.isoformat()),
    ])

    # ---- Past / today / future appointments for advisor 1
    a1 = adv_ids[0]
    past_days = _work_days(today - timedelta(days=1), 12, forward=False)
    location = "Building B, Office 214"
    history = [
        # (student, day_idx, time, reason, attendance, category, issue, actions, solution, status, rating)
        ("441200301", 10, "09:00", "Course registration", "attended", "Course Registration",
         "Student unsure which electives to register for in level 7.",
         "Reviewed degree plan and remaining requirements together; compared MIS electives.",
         "Registered MIS 411 and MIS 431; COOP 400 planned for summer.", "Resolved", 5),
        ("441200301", 4, "10:30", "Cooperative training", "attended", "Cooperative Training",
         "Needs guidance on finding a COOP training company.",
         "Shared the approved companies list and explained the COOP application steps.",
         "Student will apply to 3 companies before the deadline.", "In Progress", None),
        ("441200318", 9, "11:00", "Academic warning", "attended", "Academic Warning",
         "GPA dropped below 2.25 - first academic warning.",
         "Discussed study plan, reduced load to 12 credits, referred to tutoring center.",
         "Weekly check-in agreed for the rest of the semester.", "In Progress", 5),
        ("441200318", 2, "09:30", "Follow-up on study plan", "absent", None, None, None, None, None, None),
        ("441200325", 7, "13:00", "Change of major", "attended", "Major / Program",
         "Considering a switch from Accounting to MIS.",
         "Explained transfer conditions and credit equivalency.",
         "Student will decide after the midterm results.", "Open", 4),
        ("441200337", 6, "10:00", "Missing prerequisite", "attended", "Missing Requirement",
         "Registered for STAT 201 without passing STAT 101.",
         "Dropped STAT 201 and re-registered STAT 101.", "Schedule corrected in the registration system.", "Resolved", 3),
        ("441200342", 5, "08:30", "Graduation check", "attended", "Graduation",
         "Verifying graduation eligibility for this term.",
         "Audited degree plan - 3 courses remaining, all in progress.",
         "Eligible to graduate if current courses are passed.", "Resolved", 5),
        ("441200356", 3, "12:30", "Course withdrawal", "absent", None, None, None, None, None, None),
        ("441200342", 1, "11:00", "Recommendation letter", "attended", "Other",
         "Requested a recommendation letter for a master's program.",
         "Collected CV and transcript.", "Letter to be issued within one week.", "In Progress", None),
    ]
    for sid, idx, t, reason, att, cat, issue, actions, sol, ist, rating in history:
        d = past_days[idx].isoformat()
        c.execute("INSERT OR IGNORE INTO availability (advisor_id,date,start_time,end_time,status) VALUES (?,?,?,?, 'booked')",
                  (a1, d, t, _plus30(t)))
        av = c.execute("SELECT availability_id FROM availability WHERE advisor_id=? AND date=? AND start_time=?", (a1, d, t)).fetchone()[0]
        c.execute("INSERT INTO appointment (student_id,advisor_id,availability_id,date,time,end_time,location,reason,status,attendance_status,created_by,created_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?, 'student', ?)",
                  (sid, a1, av, d, t, _plus30(t), location, reason, "completed", att, d + " 08:00:00"))
        ap = c.lastrowid
        if att == "attended":
            c.execute("INSERT INTO advising_detail (appointment_id,student_id,advisor_id,category,issue,actions_taken,solution,notes,date,issue_status) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?)", (ap, sid, a1, cat, issue, actions, sol, "", d, ist))
            det = c.lastrowid
            if rating:
                comments = {5: "Very helpful and clear, thank you!", 4: "Good session, solved my problem.",
                            3: "Helpful but the session felt rushed."}[rating]
                c.execute("INSERT INTO feedback (detail_id,rating,comments,date) VALUES (?,?,?,?)", (det, rating, comments, d))

    # Today / upcoming
    upcoming_days = _work_days(today, 6)
    t0 = upcoming_days[0].isoformat()
    upcoming = [
        ("441200301", t0, "10:00", "Graduation plan review", "student"),
        ("441200325", t0, "11:00", "Midterm results discussion", "advisor"),
        ("441200356", t0, "13:00", "Course withdrawal (rescheduled)", "student"),
        ("441200337", upcoming_days[1].isoformat(), "09:30", "Academic warning follow-up", "advisor"),
        ("441200342", upcoming_days[2].isoformat(), "10:30", "Final semester check", "student"),
    ]
    for sid, d, t, reason, by in upcoming:
        c.execute("INSERT OR IGNORE INTO availability (advisor_id,date,start_time,end_time,status) VALUES (?,?,?,?, 'booked')",
                  (a1, d, t, _plus30(t)))
        c.execute("UPDATE availability SET status='booked' WHERE advisor_id=? AND date=? AND start_time=?", (a1, d, t))
        av = c.execute("SELECT availability_id FROM availability WHERE advisor_id=? AND date=? AND start_time=?", (a1, d, t)).fetchone()[0]
        c.execute("INSERT INTO appointment (student_id,advisor_id,availability_id,date,time,end_time,location,reason,status,attendance_status,created_by) "
                  "VALUES (?,?,?,?,?,?,?,?, 'scheduled','pending',?)", (sid, a1, av, d, t, _plus30(t), location, reason, by))

    # ---- Academic issues
    c.executemany("INSERT INTO academic_issue (student_id,advisor_id,issue_type,description,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", [
        ("441200318", a1, "Academic Warning", "First academic warning - cumulative GPA 2.14.", "In Progress", past_days[9].isoformat(), past_days[2].isoformat()),
        ("441200318", a1, "Missing Requirement", "Failed STAT 101 - must repeat next semester.", "Open", past_days[9].isoformat(), past_days[9].isoformat()),
        ("441200337", a1, "Low GPA", "GPA 1.88 - at risk of second warning.", "Open", past_days[6].isoformat(), past_days[6].isoformat()),
        ("441200337", a1, "Missing Requirement", "Registered STAT 201 without prerequisite.", "Resolved", past_days[6].isoformat(), past_days[6].isoformat()),
        ("441200356", a1, "Attendance", "Missed two advising appointments.", "Open", past_days[3].isoformat(), past_days[3].isoformat()),
        ("441200371", adv_ids[1], "Low GPA", "GPA 2.45 after level 2.", "Open", past_days[5].isoformat(), past_days[5].isoformat()),
    ])

    # ---- Special case requests (other students) so the advisor list is not empty
    def _ap(sid):
        r = c.execute("SELECT appointment_id FROM appointment WHERE student_id=? ORDER BY date DESC LIMIT 1", (sid,)).fetchone()
        return r[0] if r else None
    c.executemany("""INSERT INTO special_request (student_id, advisor_id, appointment_id, request_type, course, details, status,
                     advisor_comment, created_at, decided_at) VALUES (?,?,?,?,?,?,?,?,?,?)""", [
        ("441200337", a1, _ap("441200337"), "Late Course Withdrawal", "STAT 201",
         "I registered STAT 201 by mistake without the prerequisite and the withdrawal deadline has passed. I request a late withdrawal so it does not affect my GPA.",
         "Pending", None, past_days[1].isoformat() + " 09:12:00", None),
        ("441200342", a1, _ap("441200342"), "Graduation Requirement Exception", "BUS 320",
         "BUS 320 is not offered in my final semester. I request to replace it with an equivalent 2-credit elective so I can graduate on time.",
         "Approved", "Approved. Register HRM 310 as the equivalent elective; the department has been informed.",
         past_days[4].isoformat() + " 11:40:00", past_days[3].isoformat() + " 10:05:00"),
        ("441200356", a1, _ap("441200356"), "Course Overload", None,
         "I would like to register 21 credit hours next semester to graduate earlier.",
         "Rejected", "Rejected: overload requires a cumulative GPA of 3.00 or higher (current GPA 2.77). Let's plan a summer course instead.",
         past_days[6].isoformat() + " 13:20:00", past_days[5].isoformat() + " 09:00:00"),
    ])

    # ---- Notifications for demo student/advisor
    stu_uid = c.execute("SELECT user_id FROM student WHERE student_id='441200301'").fetchone()[0]
    adv_uid = c.execute("SELECT user_id FROM advisor WHERE advisor_id=?", (a1,)).fetchone()[0]
    c.executemany("INSERT INTO notification (user_id,message,type,is_read) VALUES (?,?,?,?)", [
        (stu_uid, "Reminder: you have an advising appointment today at 10:00.", "reminder", 0),
        (stu_uid, "Course registration for next semester opens next week.", "info", 1),
        (adv_uid, "You have 3 advising appointments today.", "reminder", 0),
        (adv_uid, "Lama Alshehri missed her last appointment - follow-up needed.", "alert", 0),
        (adv_uid, "New special case request from Joud Alghamdi (Late Course Withdrawal) is waiting for your decision.", "request", 0),
    ])

    c.execute("INSERT INTO audit_log (user_id,action,details) VALUES (1,'System seeded','Demo data created')")
    con.commit()
