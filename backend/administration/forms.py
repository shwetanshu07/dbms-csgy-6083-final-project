"""Administrator forms (ADM-01, ADM-02). The services (accounts/services.py,
administration/pricing.py) re-check everything inside the transaction; these give friendly
field errors first."""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.validators import UnicodeUsernameValidator

from accounts.managers import normalize_login_email
from accounts.roles import EMPLOYEE_GROUPS
from accounts.validators import validate_no_at_sign
from cruises.staff_forms import FareMatrixForm

from .audit_display import action_label, entity_label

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


class AuditFilterForm(forms.Form):
    """GET filters for the audit log (ADM-03). Choices come from values present in the log."""

    actor = forms.CharField(label="Who", required=False, max_length=150,
                            help_text='A username, or "system".')
    action = forms.ChoiceField(label="Action", required=False)
    entity_type = forms.ChoiceField(label="Record type", required=False)
    entity_key = forms.RegexField(
        label="Record", required=False, max_length=120, regex=r"^[A-Za-z0-9_]+=[A-Za-z0-9_]+(;[A-Za-z0-9_]+=[A-Za-z0-9_]+)*$",
        error_messages={"invalid": "Enter a record key like trip=101, trip=101;group=3 or user=5."},
        help_text="Searching a trip also shows its reservations.",
    )
    date_from = forms.DateField(label="From (UTC)", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(label="To (UTC)", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, actions=(), entity_types=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["action"].choices = [("", "Any action")] + sorted(
            ((a, action_label(a)) for a in actions), key=lambda choice: choice[1]
        )
        self.fields["entity_type"].choices = [("", "Any record type")] + sorted(
            ((e, entity_label(e)) for e in entity_types), key=lambda choice: choice[1]
        )
        self.fields["entity_key"].widget.attrs["placeholder"] = "trip=101"

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and start > end:
            raise forms.ValidationError("The start date must be on or before the end date.")
        return cleaned

    def filters(self) -> dict:
        """Keyword arguments for queries.AuditRows (call after is_valid())."""
        data = self.cleaned_data
        return {
            "actor": (data.get("actor") or "").strip(),
            "action": data.get("action") or "",
            "entity_type": data.get("entity_type") or "",
            "entity_key": data.get("entity_key") or "",
            "date_from": data.get("date_from"),
            "date_to": data.get("date_to"),
        }


class StandardPriceForm(FareMatrixForm):
    """The standard rate matrix (ADM-02): every room type and side needs a rate.

    ``version`` carries the matrix fingerprint the page was built from, so a save made
    after another administrator's change is refused instead of overwriting it.
    """

    version = forms.CharField(widget=forms.HiddenInput, required=False, max_length=64)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, required=True, **kwargs)


GUEST_CHOICES = [(n, f"{n} guest{'' if n == 1 else 's'}") for n in range(1, 7)]  # GSC_CK_TYPE_BEDS: 1 to 6


class BusinessAnalyticsForm(forms.Form):
    """Filters on the business analytics page, both optional: the cruise beside the Cruise
    section (bed use, rooms still available) and the guests a room must sleep in the
    available rooms card. Same pattern as payments.forms.AnalyticsFilterForm."""

    trip = forms.TypedChoiceField(label="Cruise", required=False, coerce=int, empty_value=None)
    guests = forms.TypedChoiceField(
        label="Guests", required=False, coerce=int, empty_value=None, choices=GUEST_CHOICES
    )

    def __init__(self, *args, sailings=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trip"].choices = [
            (str(s["TRIP_ID"]), f"{s['TRIP_NAME']} · {s['SAIL_DT'].day} {s['SAIL_DT']:%b %Y}" if s.get("SAIL_DT") else s["TRIP_NAME"])
            for s in sailings
        ]
