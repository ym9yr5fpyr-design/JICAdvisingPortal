"""
JIC Advising Portal - Chatbot Assistance (OpenAI LLM)
Answers students' common questions and guides them to their advisor / booking.
Falls back to a built-in FAQ matcher when OPENAI_API_KEY is not set.
"""
import os
import re

SYSTEM_PROMPT = """You are "JIC Advising Assistant", the virtual assistant of the JIC Advising Portal at
Jubail Industrial College (JIC), Business Administration Department, Saudi Arabia.

Your job:
- Answer students' common questions about academic advising, services and procedures
  (course registration, add/drop, withdrawal, academic warnings, GPA, cooperative training (COOP),
  graduation requirements, changing major, excuses, transcripts, the portal itself).
- Explain how to use the portal: booking, rescheduling and cancelling appointments,
  rating a session, viewing notifications.
- When a question needs a personal decision, an exception, medical/private matters, or
  anything you are not sure about, guide the student to book an appointment with their advisor.
- Be friendly, short and clear (max ~120 words). Use bullet points for steps.
- Reply in the same language the student uses (English or Arabic).
- Never invent specific dates, fees or regulations. If unsure, say so and suggest the advisor.
- Never ask for passwords or share other students' information.

If booking an appointment is the best next step, end your reply with the exact tag [BOOK].

Student context:
{context}
"""

FAQ = [
    (r"book|appointment|schedule|meet|موعد|حجز",
     "To book an advising appointment:\n• Open **Book Appointment** from the menu\n• Choose the topic\n"
     "• Pick an available date and time slot\n• Review and confirm\n\nYou will get a confirmation notification right away. [BOOK]"),
    (r"resched|change.*(time|date)|cancel|الغاء|تأجيل",
     "Go to **My Appointments**, open the appointment and choose **Reschedule** to pick a new slot, "
     "or **Cancel** to free the slot. Your advisor is notified automatically."),
    (r"warning|probation|gpa|معدل|إنذار|انذار",
     "An academic warning is issued when your cumulative GPA falls below the minimum (usually 2.0 out of 4). "
     "To recover:\n• Reduce your course load\n• Repeat courses with low grades\n• Use the tutoring center\n\n"
     "Your advisor can build a personal recovery plan with you. [BOOK]"),
    (r"regist|add|drop|elective|تسجيل|حذف|إضافة",
     "Course registration and add/drop are done through the college registration system during the official period. "
     "Check your degree plan for remaining courses and prerequisites first. If you are unsure which courses to take, "
     "book a session with your advisor. [BOOK]"),
    (r"withdraw|انسحاب|اعتذار",
     "You can withdraw from a course before the withdrawal deadline in the academic calendar. "
     "Withdrawing may affect your study plan and graduation date, so please discuss it with your advisor first. [BOOK]"),
    (r"coop|training|internship|تدريب",
     "Cooperative training (COOP) is required before graduation. Steps:\n• Make sure you completed the required credits\n"
     "• Choose a company from the approved list\n• Submit the COOP application to the department\n\n"
     "Your advisor can review your eligibility. [BOOK]"),
    (r"graduat|تخرج",
     "To graduate you must complete all courses in your degree plan, COOP training, and keep the minimum GPA. "
     "Your advisor can run a graduation check with you. [BOOK]"),
    (r"major|transfer|تخصص|تحويل",
     "Changing major depends on your GPA, available seats and credit equivalency. Please book a session with your "
     "advisor to review your case. [BOOK]"),
    (r"feedback|rate|تقييم",
     "After each completed session you will see it under **Rate your sessions** on your dashboard. "
     "Choose 1–5 stars and add a comment – it helps us improve the advising service."),
    (r"advisor|مرشد",
     "Your assigned advisor's name, office and contact details are shown on your dashboard. "
     "You can book an appointment with them anytime from **Book Appointment**. [BOOK]"),
    (r"hello|hi\b|hey|salam|السلام|مرحبا|اهلا",
     "Hello! I'm the JIC Advising Assistant. I can help with registration, academic warnings, COOP training, "
     "graduation and booking an appointment with your advisor. What would you like to know?"),
]

FALLBACK = ("I'm not completely sure about that one. Your academic advisor is the best person to help – "
            "you can book an appointment in a few clicks. [BOOK]")


def _faq_answer(message):
    text = message.lower()
    for pattern, answer in FAQ:
        if re.search(pattern, text):
            return answer
    return FALLBACK


def ask(message, history, context):
    """
    message : str  - latest student question
    history : list of {"role": "user"|"assistant", "content": str}  (last few turns)
    context : str  - student info (name, major, advisor, next appointment...)
    returns (reply_text, suggest_booking: bool, source: 'openai'|'faq')
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    reply, source = None, "faq"
    if api_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            messages = [{"role": "system", "content": SYSTEM_PROMPT.format(context=context)}]
            messages += history[-8:]
            messages.append({"role": "user", "content": message})
            resp = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                messages=messages,
                temperature=0.3,
                max_tokens=350,
            )
            reply = (resp.choices[0].message.content or "").strip()
            source = "openai"
        except Exception as exc:  # network / key / quota problems -> graceful fallback
            print(f"[chatbot] OpenAI error, using FAQ fallback: {exc}")
            reply = None
    if not reply:
        reply = _faq_answer(message)
    suggest = "[BOOK]" in reply
    reply = reply.replace("[BOOK]", "").strip()
    return reply, suggest, source
