# JIC Advising Portal

MIS 451 Capstone · Jubail Industrial College, Business Administration Department.

**Stack:** HTML + CSS + JavaScript · Python + Flask · SQLite · OpenAI LLM (chatbot)

---

## 1. Run the website

```bash
pip install -r requirements.txt
cp .env.example .env          # optional: put your OPENAI_API_KEY in .env
python app.py
```

Open **http://127.0.0.1:5000**. The database (`instance/jic_advising.db`) is created and filled with demo data on first run.

| Role    | Email                | Password      |
|---------|----------------------|---------------|
| Student | student@jic.edu.sa   | Student@123   |
| Advisor | advisor@jic.edu.sa   | Advisor@123   |
| Admin   | admin@jic.edu.sa     | Admin@123     |

The demo accounts are also listed on the sign-in page (click one to fill it in).

**Reset demo data** (appointments are dated relative to today, so run this on presentation day):
```bash
flask --app app reset-db
```

**Chatbot:** if `OPENAI_API_KEY` is set, the assistant uses OpenAI (`OPENAI_MODEL`, default `gpt-4o-mini`). If it isn't set, a built-in FAQ answers instead, so the demo still works offline.

**Tests:** `python -m tests.test_flows` runs every page and both use cases against a temporary database.

---

## 2. Prototype for Figma

Ready-made screens are in **`figma_export/`** (34 standalone 1440 px HTML files, CSS + Inter font embedded, no JavaScript) with PNG copies in `figma_export/png/`. **Every button and link points to another screen** — the export script checks this and stops if anything is left unlinked.

Regenerate after changes: `python export_figma.py`

| Group | Screens |
|---|---|
| Landing, sign up & sign in | 00 Landing (nav: Chatbot Assistance) · 01 Sign in · 02 Sign up · 02b Sign-up errors (e.g. password longer than 16 characters) · 03 Verify OTP (SMS code) · 03b Incorrect code · 03c New code sent · 04 Account created |
| **UC1 – Create Appointment** | UC1_01 Dashboard → 02 Topic → 03 Date & time (03b error) → 04 Review → 05 Booked + notification → 06 Notifications → 07 My appointments |
| **UC2 – Special Case Request** (e.g. midterm retake after hospitalization, with medical report) | Student: UC2_01 Special case request form (01b errors) → 02 Submitted (Pending) → 03 My requests · Advisor: 04 Dashboard → 05 Notifications → 06 Requests list → 07 Review request with student info, contact & support needs (07b reject-without-reason error) → 08 Approve confirmation → 09 Approved → 09b List updated · Student: 10 Notified → 11 Request approved |
| Search student (advisor) | S_01 Search by ID → S_02 Not found (error) → S_03 Results → S_04 Student information (contact + support needs) |

**Importing into Figma:** Plugins → *html.to.design* → import each HTML file (width 1440). Then in **Prototype** mode connect each button to the screen named in the HTML link (open the file in a browser to click through the exact flow first — every button works there).

## 3. Features (from the System Vision Document)

- **Sign up:** student registration with validation, password rules (8–16 characters, letters + numbers) and phone verification by one-time password (SMS via Twilio if configured; otherwise the code is printed in the terminal where `python app.py` runs).
- **Student:** book, reschedule and cancel appointments with booking notifications; submit a special case request after booking (with a supporting document such as a medical report) and follow its status; Chatbot Assistance (OpenAI); rate sessions.
- **Special case requests:** advisor reviews the request with the student's contact info and support needs, then approves or rejects (reason required) — the student is notified.
- **Search:** advisor searches by full or partial Student ID and opens the student's contact information and support needs.
- **Advisor:** search student by ID; profile with contact info; degree plan and progress %; support/medical needs (authorized advisor only, every access logged); appointments with attendance; follow up absent students; visit report; session history with search; record and update academic issues; manage availability; review feedback.
- **Admin:** user accounts CRUD; advisor authorization levels; 4 reports (advisor, student status, appointments, academic issues) with filters and CSV export; audit log.
- **Security:** hashed passwords, role-based access, CSRF protection on every form, audit trail.

## 4. Project structure

```
app.py              Flask app, auth, notifications
routes_student.py   UC1 booking, appointments, feedback, chatbot API
routes_advisor.py   UC2 search, profile tabs, visit report, issues, availability
routes_admin.py     users, authorization, reports, audit
database.py         SQLite schema (from the ERD) + demo seed data
chatbot.py          OpenAI integration + offline FAQ fallback
helpers.py          shared logic (slots, booking, formatting)
templates/          Jinja HTML pages (student/, advisor/, admin/, partials/)
static/             css/style.css (design system), js/main.js, fonts/, img/
export_figma.py     builds figma_export/
tests/              end-to-end flow tests
```
