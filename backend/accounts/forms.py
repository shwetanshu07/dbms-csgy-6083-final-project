"""Forms for the account pages (AUTH-03).

Validation rules are shared with the JSON API: registration runs ``RegisterSerializer``,
passwords run Django's validators against the real account. Only declared fields are read,
so ``account_type``, ``is_staff`` or ``email_verified`` in a POST are ignored (docs/05 T4).
"""

from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import PasswordChangeForm as DjangoPasswordChangeForm

from .managers import normalize_login_email
from .serializers import RegisterSerializer


def _password(label: str, autocomplete: str = "new-password") -> forms.CharField:
    return forms.CharField(
        label=label,
        strip=False,
        max_length=128,
        widget=forms.PasswordInput(attrs={"autocomplete": autocomplete}),
    )


class LoginForm(forms.Form):
    login = forms.CharField(
        label="Username or email",
        max_length=254,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}),
    )
    password = _password("Password", autocomplete="current-password")


class RegisterForm(forms.Form):
    first_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "given-name"}))
    last_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autocomplete": "family-name"}))
    username = forms.CharField(
        max_length=150,
        help_text="Letters, digits and . + - _ only (no @).",
        widget=forms.TextInput(attrs={"autocomplete": "username"}),
    )
    email = forms.EmailField(max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    password = _password("Password")
    password_confirm = _password("Confirm password")

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        # Same rules as POST /api/auth/register/ (uniqueness, no "@", password strength).
        serializer = RegisterSerializer(data={name: cleaned.get(name) for name in self.fields})
        if serializer.is_valid():
            cleaned.update(serializer.validated_data)
            return cleaned
        for field, errors in serializer.errors.items():
            target = field if field in self.fields else None
            for error in errors if isinstance(errors, list) else [errors]:
                self.add_error(target, str(error))
        return cleaned


class EmailForm(forms.Form):
    email = forms.EmailField(
        max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True})
    )


class SetPasswordForm(forms.Form):
    """New password from an emailed reset link."""

    new_password = _password("New password")
    new_password_confirm = _password("Confirm new password")

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        password, confirm = cleaned.get("new_password"), cleaned.get("new_password_confirm")
        if password and confirm and password != confirm:
            self.add_error("new_password_confirm", "Passwords do not match.")
        elif password:
            try:
                password_validation.validate_password(password, self.user)
            except forms.ValidationError as exc:
                self.add_error("new_password", exc)
        return cleaned


class ProfileForm(forms.Form):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField(
        max_length=254,
        help_text="Changing it sends a new verification link.",
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        kwargs.setdefault(
            "initial",
            {"first_name": user.first_name, "last_name": user.last_name, "email": user.email},
        )
        super().__init__(*args, **kwargs)

    def clean_email(self):
        email = normalize_login_email(self.cleaned_data["email"])
        taken = (
            get_user_model().objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists()
        )
        if taken:
            raise forms.ValidationError("An account with this email already exists.")
        return email


class PasswordChangeForm(DjangoPasswordChangeForm):
    """Django's form (old password + two new, validators run against the user)."""

    def save(self, commit=True):  # pragma: no cover - views call services.change_password
        raise NotImplementedError("Use accounts.services.change_password")
