"""
JIC Advising Portal - Chatbot Assistance (OpenAI LLM)
The student clicks one of the ready-made questions and gets its answer (no free-text conversation).
With OPENAI_API_KEY the answer is written by OpenAI; otherwise the approved answer below is shown.
"""
import os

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
- Reply in English.
- Never invent specific dates, fees or regulations. If unsure, say so and suggest the advisor.
- Never ask for passwords or share other students' information.

Student context:
{context}
"""

# Ready-made questions shown to the student as buttons.
# The student clicks a question and receives its answer only (no free-text chat).
# (id, category, question, answer, suggest_booking)
QUESTIONS = [
    ("book", "Appointments", "How do I book an appointment?",
     "To book an advising appointment:\n• Open **Book Appointment** from the menu\n• Choose the topic\n"
     "• Pick an available date and time slot\n• Review and confirm\n\nYou will get a confirmation notification right away.", True),
    ("reschedule", "Appointments", "How do I reschedule or cancel an appointment?",
     "Go to **My Appointments**, find the appointment and choose **Reschedule** to pick a new time, "
     "or **Cancel** to release the slot. Your advisor is notified automatically.", False),
    ("special", "Appointments", "How do I submit a special case request?",
     "First book an appointment. Then open **My Appointments**, click **Special case request** on that appointment, "
     "choose the request type (for example a midterm exam retake), explain your case and attach a supporting document "
     "such as a medical report. Your advisor will approve or reject it and you will be notified.", False),
    ("warning", "Academic status", "What happens if I get an academic warning?",
     "An academic warning is issued when your cumulative GPA falls below the minimum required. To recover:\n"
     "• Reduce your course load\n• Repeat courses with low grades\n• Use the tutoring center\n\n"
     "Your advisor can build a personal recovery plan with you.", True),
    ("register", "Academic status", "How do I choose my courses for next semester?",
     "Check your degree plan for the remaining courses and their prerequisites, then register during the official "
     "registration period. If you are unsure which courses to take, book a session with your advisor.", True),
    ("withdraw", "Academic status", "Can I withdraw from a course?",
     "Yes, you can withdraw from a course before the withdrawal deadline in the academic calendar. Withdrawing may affect "
     "your study plan and graduation date, so please discuss it with your advisor first.", True),
    ("coop", "Training & graduation", "How does COOP training work?",
     "Cooperative training (COOP) is required before graduation:\n• Make sure you completed the required credits\n"
     "• Choose a company from the approved list\n• Submit the COOP application to the department\n\n"
     "Your advisor can review your eligibility.", True),
    ("graduate", "Training & graduation", "What do I need to graduate?",
     "You must complete all courses in your degree plan, finish COOP training and keep the minimum GPA. "
     "Your advisor can run a graduation check with you.", True),
    ("advisor", "Training & graduation", "How do I contact my advisor?",
     "Your advisor's name, office, email and phone number are shown on your **Dashboard** under **My advisor**. "
     "You can also book an appointment with them at any time.", True),
]
QUESTION_MAP = {q[0]: q for q in QUESTIONS}


def answer(question_id, context):
    """
    Returns (question, answer_text, suggest_booking, source) for one ready-made question.
    With an OPENAI_API_KEY the answer is written by the OpenAI model (personalised with the student's
    context and based on the approved answer). Without a key, or if OpenAI fails, the approved answer is used.
    """
    qid, _cat, question, base, suggest = QUESTION_MAP[question_id]
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT.format(context=context)},
                    {"role": "user", "content": f"Question: {question}\n\nApproved answer to base your reply on:\n{base}\n\n"
                                                "Answer the question only, in under 100 words. Do not ask follow-up questions."},
                ],
                temperature=0.2,
                max_tokens=300,
            )
            text = (resp.choices[0].message.content or "").replace("[BOOK]", "").strip()
            if text:
                return question, text, suggest, "openai"
        except Exception as exc:  # network / key / quota problems -> approved answer
            print(f"[chatbot] OpenAI error, using the approved answer: {exc}")
    return question, base, suggest, "faq"
