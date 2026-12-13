"""Account emails. In development they are printed to the server console.

Links are built from settings.APP_BASE_URL, never from the request's Host header:
otherwise an attacker could request a reset for a victim with a forged Host and receive
a link to their own site carrying the victim's valid token (host header poisoning).
The links open the HTML pages in accounts/page_urls.py (docs/03 F2). The API line at the
end of each email is for testing the JSON endpoints by hand.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail

from .tokens import email_verification_token, encode_uid, password_reset_token

logger = logging.getLogger(__name__)


def _greeting(user) -> str:
    return f"Hello {user.first_name or user.username},"


def _send(user, subject: str, body: str) -> None:
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email])
    except Exception:  # noqa: BLE001 - never reveal mail failures to the requester
        logger.exception("Could not send %r to user %s", subject, user.pk)


def send_verification_email(user) -> None:
    uid, token = encode_uid(user), email_verification_token.make_token(user)
    minutes = settings.PASSWORD_RESET_TIMEOUT // 60
    body = (
        f"{_greeting(user)}\n\n"
        "Please confirm the email address for your CARE Cruise Line account.\n"
        f"Open this link within {minutes} minutes:\n\n"
        f"{settings.APP_BASE_URL}/accounts/verify-email/{uid}/{token}/\n\n"
        "If you did not create this account, you can ignore this email.\n\n"
        f"API: POST /api/auth/verify-email/ with uid={uid} token={token}\n"
    )
    _send(user, "Confirm your CARE Cruise Line email", body)


def send_password_reset_email(user) -> None:
    uid, token = encode_uid(user), password_reset_token.make_token(user)
    minutes = settings.PASSWORD_RESET_TIMEOUT // 60
    body = (
        f"{_greeting(user)}\n\n"
        "We received a request to reset the password for your CARE Cruise Line account.\n"
        f"Open this link within {minutes} minutes to choose a new password:\n\n"
        f"{settings.APP_BASE_URL}/accounts/reset/{uid}/{token}/\n\n"
        "If you did not ask for this, ignore this email; your password has not changed.\n\n"
        f"API: POST /api/auth/password-reset/confirm/ with uid={uid} token={token}\n"
    )
    _send(user, "Reset your CARE Cruise Line password", body)


def send_account_setup_email(user) -> None:
    """First-password link for a staff account an administrator just created (ADM-01).

    Same one-time token and page as a password reset (accounts/reset/<uid>/<token>/): the
    account has an unusable password until this link is used, so the administrator never
    knows the password. Using it also marks the email verified (services.reset_password).
    """
    uid, token = encode_uid(user), password_reset_token.make_token(user)
    minutes = settings.PASSWORD_RESET_TIMEOUT // 60
    body = (
        f"{_greeting(user)}\n\n"
        "An administrator created a CARE Cruise Line staff account for you.\n"
        f"Your username is: {user.username}\n\n"
        f"Open this link within {minutes} minutes to choose your password:\n\n"
        f"{settings.APP_BASE_URL}/accounts/reset/{uid}/{token}/\n\n"
        "If the link has expired, ask an administrator to send a new one.\n\n"
        f"API: POST /api/auth/password-reset/confirm/ with uid={uid} token={token}\n"
    )
    _send(user, "Set up your CARE Cruise Line staff account", body)
