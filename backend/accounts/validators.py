from django.core.exceptions import ValidationError


def validate_no_at_sign(value: str) -> None:
    """Reject '@' in usernames.

    Login accepts a username or an email, and input containing '@' is treated as an email
    (docs/02 D4). Django's default username validator allows '@', so without this rule a
    username could equal another account's email and make login ambiguous.
    """
    if "@" in value:
        raise ValidationError(
            "Usernames cannot contain '@'; it is reserved for signing in with an email.",
            code="username_at_sign",
        )
