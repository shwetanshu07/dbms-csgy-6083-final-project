"""Administrator forms (ADM-01). The services in accounts/services.py re-check everything
inside the transaction; these give friendly field errors first."""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.validators import UnicodeUsernameValidator

from accounts.managers import normalize_login_email
from accounts.roles import EMPLOYEE_GROUPS
from accounts.validators import validate_no_at_sign

ROLE_CHOICES = [(name, name) for name in EMPLOYEE_GROUPS]


class StaffForm(forms.Form):
    """A new staff account: no password field (the employee sets it from an emailed link),
    no account-type field (always EMPLOYEE), and exactly one of the three roles."""

    username = forms.CharField(
        max_length=150,
        validators=[UnicodeUsernameValidator(), validate_no_at_sign],
        help_text="Letters, digits and . + - _ only; no @.",
    )
    email = forms.EmailField(max_length=254, help_text="The setup link is sent here.")
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    role = forms.ChoiceField(choices=ROLE_CHOICES)

    def clean_username(self) -> str:
        username = self.cleaned_data["username"].strip()
        if get_user_model().objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("A user with that username already exists.")
        return username

    def clean_email(self) -> str:
        email = normalize_login_email(self.cleaned_data["email"])
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class RoleForm(forms.Form):
    role = forms.ChoiceField(label="New role", choices=ROLE_CHOICES)
