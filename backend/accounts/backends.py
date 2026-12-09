from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class UsernameOrEmailBackend(ModelBackend):
    """Authenticate with a username or an email address (docs/02 D4).

    Input containing '@' is matched case-insensitively against the stored (lowercased)
    email; anything else against the username. Usernames cannot contain '@', so the two
    lookups never match different accounts. Every failure returns None, so callers show
    one generic "invalid credentials" message.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        user_model = get_user_model()
        if username is None:
            username = kwargs.get(user_model.USERNAME_FIELD)
        if not username or password is None:
            return None

        identifier = username.strip()
        if "@" in identifier:
            lookup = {"email__iexact": identifier}
        else:
            lookup = {user_model.USERNAME_FIELD: identifier}

        try:
            user = user_model._default_manager.get(**lookup)
        except (user_model.DoesNotExist, user_model.MultipleObjectsReturned):
            # Hash anyway so the response time does not reveal whether the account exists.
            user_model().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
