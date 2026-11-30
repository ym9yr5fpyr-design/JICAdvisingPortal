"""
SMS sender for one-time passwords (OTP).

If Twilio credentials are set in .env (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM) the code is sent as a
real SMS. Otherwise the message (with the code) is printed in the server console, so the flow can be demonstrated
without an SMS gateway.
"""
import base64
import os
import urllib.parse
import urllib.request


def configured():
    return all(os.getenv(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM"))


def to_e164(phone):
    """05XXXXXXXX -> +9665XXXXXXXX"""
    return "+966" + phone[1:] if phone.startswith("0") else phone


def send(phone, message):
    if not configured():
        print(f"[SMS demo] to {phone}: {message}")
        return False
    sid, token = os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN")
    data = urllib.parse.urlencode({"To": to_e164(phone), "From": os.getenv("TWILIO_FROM"), "Body": message}).encode()
    req = urllib.request.Request(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", data=data)
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{sid}:{token}".encode()).decode())
    try:
        urllib.request.urlopen(req, timeout=10)
        return True
    except Exception as exc:  # never block sign-up because of the SMS provider
        print(f"[SMS] sending failed: {exc}")
        return False
