"""Signed, expiring, single-use tokens for emailed links (docs/05 T4).

Nothing is stored in the database: a token is an HMAC (signed with SECRET_KEY) over a few
account fields plus a timestamp. When one of those fields changes, every older token
stops working, which is what makes them single-use:

- Password reset (Django's generator): signs the password hash and last login, so the
  token dies once the password is changed or the user logs in.
- Email verification (below): signs the email and the verified flag, so the token dies once
  the email is verified or changed.

Both expire after settings.PASSWORD_RESET_TIMEOUT seconds.
"""

from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

password_reset_token = default_token_generator


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    # A different salt means a password-reset token can never be used as a verification
    # token (and vice versa).
    key_salt = "care.accounts.EmailVerificationTokenGenerator"

    def _make_hash_value(self, user, timestamp):
        return f"{user.pk}{user.email}{user.email_verified}{timestamp}"


email_verification_token = EmailVerificationTokenGenerator()


def encode_uid(user) -> str:
    return urlsafe_base64_encode(force_bytes(user.pk))


def user_from_uid(uidb64: str):
    """Return the user for an encoded id, or None for anything malformed or unknown."""
    from django.contrib.auth import get_user_model

    user_model = get_user_model()
    try:
        pk = int(force_str(urlsafe_base64_decode(uidb64)))
        return user_model._default_manager.get(pk=pk)
    except (TypeError, ValueError, OverflowError, user_model.DoesNotExist):
        return None
