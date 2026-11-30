"""
Export the UI prototype as standalone HTML screens (+ PNG previews) for Figma.

    python export_figma.py      ->  figma_export/*.html   (+ figma_export/png/*.png if Playwright is installed)

* Landing page, sign up (with OTP), sign in
* Use Case 1 - Create appointment (student) + booking notification
* Use Case 2 - Special case request: student submits after booking (e.g. midterm retake after hospitalization), advisor approves / rejects
* Search student (advisor): ID search -> student contact info + support needs

Every button and link on every screen points to another exported screen (checked automatically - the script
stops if anything is left unlinked). Files are self-contained (CSS + Inter font embedded, no JavaScript), so they
import cleanly with the Figma plugin "html.to.design". A temporary database is used; real data is never changed.
"""
import base64
import html as html_lib
import os
import re
import shutil
import sys
import tempfile
from datetime import date, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "figma_export")
sys.path.insert(0, BASE)
for k in ("OPENAI_API_KEY", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM"):
    os.environ.pop(k, None)

from app import create_app  # noqa: E402
from database import WORK_DAYS  # noqa: E402
import database  # noqa: E402

DB = os.path.join(tempfile.mkdtemp(), "export.db")
app = create_app(DB)
app.config.update(PROTOTYPE=True, SHOW_DEMO_OTP=False)

# ----------------------------------------------------------------------------- CSS with embedded fonts
css = open(os.path.join(BASE, "static", "css", "style.css"), encoding="utf-8").read()
css = re.sub(r'url\("\.\./fonts/([^"]+)"\)',
             lambda m: 'url("data:font/woff2;base64,%s")' % base64.b64encode(
                 open(os.path.join(BASE, "static", "fonts", m.group(1)), "rb").read()).decode(), css)
css += ("\n.sidebar-inner,.topbar,.sticky,.pub-nav{position:relative!important;top:auto!important}\n.sidebar-inner{height:auto;min-height:100vh}\n"
        "body{position:relative}.modal-backdrop.open{position:absolute;align-items:flex-start;padding-top:300px}\n")

# ----------------------------------------------------------------------------- screen registry
SCREENS = []   # dict(file, title, group, role, html, buttons, links)


def add(file, title, group, role, response, buttons=None, links=None, modal=None):
    assert response.status_code == 200, f"{file}: HTTP {response.status_code}"
    SCREENS.append(dict(file=file, title=title, group=group, role=role, html=response.get_data(as_text=True),
                        buttons=buttons or {}, links=links or {}, modal=modal))


def csrf(c):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)).group(1)


def login(c, email, pw):
    tok = csrf(c)
    c.post("/login", data={"email": email, "password": pw, "csrf_token": tok})
    return tok


def next_work_day(n=1):
    d, k = date.today(), 0
    while True:
        d += timedelta(days=1)
        if d.weekday() in WORK_DAYS:
            k += 1
            if k == n:
                return d.isoformat()


# Keep the demo focused: only the special case request created in this walkthrough is pending
with app.app_context():
    import sqlite3
    con = sqlite3.connect(DB)
    con.execute("DELETE FROM special_request WHERE status='Pending'")
    con.execute("DELETE FROM notification WHERE type='request'")
    con.commit()
    con.close()

G0, G1, G2, G3 = ("Landing, Sign up & Sign in", "Use Case 1 - Create Appointment (Student)",
                  "Use Case 2 - Special Case Request (Student -> Advisor approval)", "Search Student (Advisor)")

# ============================================================================= Landing / sign up / sign in
pub = app.test_client()
add("00_Landing_Page.html", "Landing page", G0, None, pub.get("/"))
add("01_Sign_In.html", "Sign in", G0, None, pub.get("/login"), buttons={"Sign in": "UC1_01_Student_Dashboard.html"})
add("02_Sign_Up.html", "Sign up - student details", G0, None, pub.get("/signup"),
    buttons={"send verification code": "03_Verify_OTP.html"})
su = app.test_client()
tok = csrf(su)
signup = {"csrf_token": tok, "first_name": "Sara", "last_name": "Alqahtani", "student_id": "441200777",
          "email": "s.alqahtani@jic.edu.sa", "phone": "0551112233", "major": "Accounting", "level": "3", "gpa": "3.40",
          "password": "Passw0rd1", "confirm_password": "Passw0rd1", "terms": "1"}
add("02b_Sign_Up_Errors.html", "Sign up - error messages (e.g. password longer than 16 characters)", G0, None,
    su.post("/signup", data=dict(signup, student_id="44120", email="sara@gmail.com", phone="055111",
                                 password="Password12345678901", confirm_password="Password12345678901", terms="")),
    buttons={"send verification code": "03_Verify_OTP.html"})
su.post("/signup", data=signup)
add("03_Verify_OTP.html", "Verify mobile number - one-time password (SMS)", G0, None, su.get("/signup/verify"),
    buttons={"Verify and create account": "04_Sign_In_Account_Created.html", "Resend code": "03c_OTP_Code_Resent.html"})
with su.session_transaction() as s:
    code = s["demo_otp"]
wrong = "000000" if code != "000000" else "111111"
add("03b_OTP_Incorrect_Code.html", "OTP - incorrect code (error message)", G0, None,
    su.post("/signup/verify", data={"csrf_token": tok, "action": "verify", "code": list(wrong)}),
    buttons={"Verify and create account": "04_Sign_In_Account_Created.html", "Resend code": "03c_OTP_Code_Resent.html"})
with su.session_transaction() as s:      # allow an immediate resend for the screenshot
    p = s["pending_signup"]
    p["sent_at"] -= 60
    s["pending_signup"] = p
add("03c_OTP_Code_Resent.html", "OTP - new code sent (confirmation message)", G0, None,
    su.post("/signup/verify", data={"csrf_token": tok, "action": "resend"}),
    buttons={"Verify and create account": "04_Sign_In_Account_Created.html", "Resend code": "03c_OTP_Code_Resent.html"})
with su.session_transaction() as s:
    code = s["demo_otp"]
r = su.post("/signup/verify", data={"csrf_token": tok, "action": "verify", "code": list(code)})
add("04_Sign_In_Account_Created.html", "Sign in - account created (confirmation message)", G0, None, su.get(r.location),
    buttons={"Sign in": "UC1_01_Student_Dashboard.html"})

# ============================================================================= UC1 - create appointment
st = app.test_client()
tok = login(st, "student@jic.edu.sa", "Student@123")
reason, notes, mode = "Course Registration", "I want to confirm which electives I can take together with COOP training next semester.", "In person"
add("UC1_01_Student_Dashboard.html", "Student dashboard", G1, "student", st.get("/student/"))
add("UC1_02_Choose_Topic.html", "Step 1 - choose topic", G1, "student",
    st.get("/student/book", query_string={"reason": reason, "notes": notes, "mode": mode}),
    buttons={"Continue to date": "UC1_03_Choose_Date_Time.html"})
day = next_work_day(1)
page = st.get("/student/book/slot", query_string={"reason": reason, "notes": notes, "mode": mode, "date": day}).get_data(as_text=True)
free = re.findall(r'name="slot" value="(\d+)" (?!disabled)', page)
slot = free[2] if len(free) > 2 else free[0]
add("UC1_03_Choose_Date_Time.html", "Step 2 - choose date & time", G1, "student",
    st.get("/student/book/slot", query_string={"reason": reason, "notes": notes, "mode": mode, "date": day, "slot": slot}),
    buttons={"Review booking": "UC1_04_Review_Booking.html"})
add("UC1_03b_Error_No_Slot.html", "Step 2 - error: no time slot selected", G1, "student",
    st.get("/student/book/slot", query_string={"reason": reason, "notes": notes, "mode": mode, "date": day,
                                               "error": "Please select a time slot to continue."}),
    buttons={"Review booking": "UC1_04_Review_Booking.html"})
add("UC1_04_Review_Booking.html", "Step 3 - review & confirm", G1, "student",
    st.get("/student/book/review", query_string={"reason": reason, "notes": notes, "mode": mode, "slot": slot}),
    buttons={"Confirm booking": "UC1_05_Booking_Confirmed.html"})
r = st.post("/student/book", data={"csrf_token": tok, "reason": reason, "notes": notes, "mode": mode, "slot": slot})
ap_id = int(r.location.rstrip("/").split("/")[-2])
add("UC1_05_Booking_Confirmed.html", "Appointment booked + notification", G1, "student", st.get(r.location))
add("UC1_06_Notifications.html", "Notifications - appointment booked", G1, "student", st.get("/notifications"))
add("UC1_07_My_Appointments.html", "My appointments", G1, "student", st.get("/student/appointments", query_string={"highlight": ap_id}))

# ============================================================================= UC2 - special case request
add("UC2_01_Special_Case_Request_Form.html", "Student - special case request form", G2, "student",
    st.get("/student/requests/new", query_string={"appointment": ap_id}),
    buttons={"Submit request": "UC2_02_Request_Submitted.html"})
add("UC2_01b_Form_Errors.html", "Student - form error messages (missing medical report, etc.)", G2, "student",
    st.post("/student/requests/new", data={"csrf_token": tok, "appointment_id": ap_id, "request_type": "Midterm Exam Retake",
                                           "details": "Hospital"}, content_type="multipart/form-data"),
    buttons={"Submit request": "UC2_02_Request_Submitted.html"})
import io
req = {"csrf_token": tok, "appointment_id": ap_id, "request_type": "Midterm Exam Retake", "course": "MIS 431",
       "details": "I was admitted to King Fahad Hospital on the day of the MIS 431 midterm exam (two nights). "
                  "I kindly request to retake the midterm. My medical report from the hospital is attached.",
       "confirm": "1", "attachment": (io.BytesIO(b"%PDF-1.4 medical report"), "medical_report.pdf")}
r = st.post("/student/requests/new", data=req, content_type="multipart/form-data")
rid = int(re.search(r"/requests/(\d+)", r.location).group(1))
add("UC2_02_Request_Submitted.html", "Student - request submitted (pending)", G2, "student", st.get(r.location))
add("UC2_03_My_Requests.html", "Student - my requests (pending)", G2, "student",
    st.get("/student/requests", query_string={"highlight": rid}))

ad = app.test_client()
atok = login(ad, "advisor@jic.edu.sa", "Advisor@123")
add("UC2_04_Advisor_Dashboard.html", "Advisor dashboard - new request waiting", G2, "advisor", ad.get("/advisor/"),
    buttons={"Search": "S_03_Search_Results.html"})
add("UC2_05_Advisor_Notifications.html", "Advisor notifications - new special case request", G2, "advisor", ad.get("/notifications"))
add("UC2_06_Requests_List.html", "Advisor - special case requests list", G2, "advisor", ad.get("/advisor/requests"))
detail_buttons = {"Reject": "UC2_07b_Reject_Without_Reason.html", "Approve": "UC2_08_Confirm_Approve.html"}
add("UC2_07_Review_Request.html", "Advisor - review request (student info, contact, support needs)", G2, "advisor",
    ad.get(f"/advisor/requests/{rid}"), buttons=detail_buttons)
add("UC2_07b_Reject_Without_Reason.html", "Advisor - error: rejection needs a reason", G2, "advisor",
    ad.post(f"/advisor/requests/{rid}", data={"csrf_token": atok, "decision": "Rejected", "comment": ""}), buttons=detail_buttons)
comment = "Approved. The medical report was verified - the MIS 431 midterm retake will be scheduled; your instructor will contact you."
add("UC2_08_Confirm_Approve.html", "Advisor - confirmation message before approving", G2, "advisor",
    ad.get(f"/advisor/requests/{rid}", query_string={"comment": comment}),
    buttons=detail_buttons,
    modal=dict(title="Approve this request?", text="Noura will be notified that the request was approved.",
               cancel=("Go back", "UC2_07_Review_Request.html"), ok=("Yes, approve", "UC2_09_Request_Approved.html")))
r = ad.post(f"/advisor/requests/{rid}", data={"csrf_token": atok, "decision": "Approved", "comment": comment})
add("UC2_09_Request_Approved.html", "Advisor - request approved (confirmation)", G2, "advisor", ad.get(r.location),
    links={"/advisor/requests": "UC2_09b_Requests_After_Decision.html"})
add("UC2_09b_Requests_After_Decision.html", "Advisor - requests list after decision", G2, "advisor", ad.get("/advisor/requests"))
add("UC2_10_Student_Notified.html", "Student - notification: request approved", G2, "student", st.get("/notifications"))
add("UC2_11_Student_Request_Approved.html", "Student - request status: approved", G2, "student", st.get(f"/student/requests/{rid}"))

# ============================================================================= Search student
add("S_01_Search_Student.html", "Search student by ID", G3, "advisor", ad.get("/advisor/search"),
    buttons={"Search": "S_03_Search_Results.html"})
add("S_02_Search_Not_Found.html", "Search - error: student not found", G3, "advisor",
    ad.get("/advisor/search", query_string={"student_id": "441200999"}), buttons={"Search": "S_03_Search_Results.html"})
add("S_03_Search_Results.html", "Search results - select the student", G3, "advisor",
    ad.get("/advisor/search", query_string={"student_id": "441200301"}), buttons={"Search": "S_03_Search_Results.html"})
add("S_04_Student_Information.html", "Student information - contact & support needs", G3, "advisor",
    ad.get("/advisor/students/441200301"))

# ============================================================================= link resolution
COMMON = {"/": "00_Landing_Page.html", "/login": "01_Sign_In.html", "/signup": "02_Sign_Up.html",
          "/signup/verify": "03_Verify_OTP.html", "/logout": "00_Landing_Page.html"}
ROLE = {
    "student": {"/home": "UC1_01_Student_Dashboard.html", "/student/": "UC1_01_Student_Dashboard.html",
                "/student/book": "UC1_02_Choose_Topic.html", "/student/book/slot": "UC1_03_Choose_Date_Time.html",
                "/student/book/review": "UC1_04_Review_Booking.html", "/student/appointments": "UC1_07_My_Appointments.html",
                "/notifications": "UC1_06_Notifications.html", "/student/requests": "UC2_03_My_Requests.html",
                "/student/requests/new": "UC2_01_Special_Case_Request_Form.html",
                f"/student/requests/{rid}": "UC2_02_Request_Submitted.html"},
    "advisor": {"/home": "UC2_04_Advisor_Dashboard.html", "/advisor/": "UC2_04_Advisor_Dashboard.html",
                "/notifications": "UC2_05_Advisor_Notifications.html", "/advisor/requests": "UC2_06_Requests_List.html",
                f"/advisor/requests/{rid}": "UC2_07_Review_Request.html", "/advisor/search": "S_01_Search_Student.html",
                "/advisor/students/441200301": "S_04_Student_Information.html"},
}
problems = []


def resolve(sc, href):
    if href.startswith("#") or href.startswith("data:"):
        return href
    path = html_lib.unescape(href).split("?")[0].split("#")[0]
    for table in (sc["links"], ROLE.get(sc["role"], {}), COMMON):
        if path in table:
            return table[path]
    problems.append(f"{sc['file']}: link {href} has no target screen")
    return "#"


def text_of(fragment):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).strip()


def convert(sc):
    h = sc["html"]
    h = re.sub(r'<link rel="stylesheet"[^>]*>', lambda m: f"<style>\n{css}\n</style>", h, count=1)
    h = re.sub(r'<link rel="icon"[^>]*>\s*', "", h)
    h = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", h, flags=re.S)
    h = re.sub(r'<div class="modal-backdrop".*?</div>\s*</div>\s*</div>\s*', "", h, flags=re.S)
    h = re.sub(r'<meta name="csrf-token"[^>]*>\s*', "", h)
    h = re.sub(r'<input type="hidden"[^>]*>', "", h)
    h = re.sub(r'(<form[^>]*?)\s(action|method)="[^"]*"', r"\1", h)
    h = re.sub(r'(<form[^>]*?)\s(action|method)="[^"]*"', r"\1", h)
    h = re.sub(r"\s(data-[a-z-]+)(=\"[^\"]*\")?", "", h)
    h = re.sub(r'href="([^"]*)"', lambda m: f'href="{resolve(sc, m.group(1))}"', h)

    def button(m):
        attrs, inner = m.group(1), m.group(2)
        label = text_of(inner)
        target = next((f for key, f in sc["buttons"].items() if key.lower() in label.lower()), None)
        if not target:
            problems.append(f"{sc['file']}: button “{label}” has no target screen")
            target = "#"
        cls = re.search(r'class="([^"]*)"', attrs)
        style = re.search(r'style="([^"]*)"', attrs)
        return f'<a href="{target}" class="{cls.group(1) if cls else "btn"}"{f" style={chr(34)}{style.group(1)}{chr(34)}" if style else ""}>{inner}</a>'
    h = re.sub(r"<button\b([^>]*)>(.*?)</button>", button, h, flags=re.S)

    if sc["modal"]:
        m = sc["modal"]
        h = h.replace("</body>", f'''<div class="modal-backdrop open"><div class="modal">
<div class="m-icon ok"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="m4.5 12.5 5 5 10-11"/></svg></div>
<h3>{m["title"]}</h3><p>{m["text"]}</p>
<div class="m-actions"><a class="btn btn-secondary" href="{m["cancel"][1]}">{m["cancel"][0]}</a><a class="btn btn-success" href="{m["ok"][1]}">{m["ok"][0]}</a></div>
</div></div>
</body>''')
    h = h.replace("<title>", f"<title>{sc['file'][:-5]} | ", 1)
    return h


if os.path.isdir(OUT):
    shutil.rmtree(OUT)
os.makedirs(OUT)
names = {sc["file"] for sc in SCREENS}
for sc in SCREENS:
    out = convert(sc)
    for t in re.findall(r'href="([^"#][^"]*)"', out):
        if t not in names and not t.startswith("data:"):
            problems.append(f"{sc['file']}: points to missing screen {t}")
    if re.search(r"<button\b", out):
        problems.append(f"{sc['file']}: still contains a <button>")
    open(os.path.join(OUT, sc["file"]), "w", encoding="utf-8").write(out)

# index
rows, last = [], None
for sc in SCREENS:
    if sc["group"] != last:
        rows.append(f"<h2>{sc['group']}</h2>")
        last = sc["group"]
    rows.append(f'<a class="item" href="{sc["file"]}"><span class="fn">{sc["file"][:-5].split("_")[0]}</span>{sc["title"]}</a>')
open(os.path.join(OUT, "index.html"), "w", encoding="utf-8").write(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>JIC Advising Portal - Prototype screens</title><style>{css}
.wrap{{max-width:860px;margin:40px auto;padding:0 20px}} h2{{margin:28px 0 12px;font-size:17px}}
.item{{display:flex;gap:14px;align-items:center;padding:12px 16px;background:#fff;border:1px solid var(--border);border-radius:10px;margin-bottom:8px;color:var(--text)}}
.fn{{font-family:monospace;font-size:12px;background:var(--primary-50);color:var(--primary);padding:3px 8px;border-radius:6px;min-width:64px;text-align:center}}</style></head>
<body><div class="wrap"><h1>JIC Advising Portal - UI Prototype</h1><p class="muted mt-2">{len(SCREENS)} screens. Every button links to another screen.</p>
{''.join(rows)}</div></body></html>""")

if problems:
    print("UNLINKED BUTTONS / LINKS FOUND:")
    for p in problems:
        print("  -", p)
    sys.exit(1)
print(f"Exported {len(SCREENS)} screens to {OUT} - every button and link is connected.")

try:
    from playwright.sync_api import sync_playwright
    os.makedirs(os.path.join(OUT, "png"), exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        for sc in SCREENS:
            pg.goto("file://" + os.path.join(OUT, sc["file"]))
            pg.wait_for_timeout(120)
            pg.screenshot(path=os.path.join(OUT, "png", sc["file"].replace(".html", ".png")), full_page=True)
        b.close()
    print("PNG previews saved to figma_export/png/")
except Exception as exc:
    print(f"(PNG previews skipped: {exc.__class__.__name__})")
