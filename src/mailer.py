"""Sending email over SMTP. Settings come from .env:

    SMTP_HOST, SMTP_PORT (587 for STARTTLS, 465 for SSL), SMTP_USER,
    SMTP_PASSWORD, SMTP_FROM

With Gmail, use smtp.gmail.com, port 587, and an app password
(https://myaccount.google.com/apppasswords), not the account password.
"""

import os
import smtplib
from email.message import EmailMessage


class MailError(Exception):
    pass


def configured() -> bool:
    return bool(os.getenv("SMTP_HOST") and (os.getenv("SMTP_FROM") or os.getenv("SMTP_USER")))


def send(to: str, subject: str, text: str) -> None:
    """Send one plain-text email. Raises MailError with a reason to show the user."""
    if not configured():
        raise MailError("Email is not set up on this server: fill in the SMTP settings in .env.")
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT") or 587)
    user, password = os.getenv("SMTP_USER", ""), os.getenv("SMTP_PASSWORD", "")
    message = EmailMessage()
    message["From"] = os.getenv("SMTP_FROM") or user
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
            server.starttls()
        with server:
            if user:
                server.login(user, password)
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as error:
        raise MailError(f"The email could not be sent: {error}") from error
