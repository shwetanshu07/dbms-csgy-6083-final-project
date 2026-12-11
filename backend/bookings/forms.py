"""Forms for the customer area (CUS-02 onwards).

Field rules mirror the GSC_PASSENGER columns and CHECK constraints (01_schema.sql), so
bad input gets a clear message on the form instead of a database error (docs/03 F3).
Only declared fields are read: the owner (MANAGED_BY_USER_ID) and the id are never taken
from the request (docs/05 T4, mass assignment).
"""

import datetime

from django import forms
from django.core.validators import RegexValidator
from django.utils import timezone

GENDERS = [("F", "Female"), ("M", "Male"), ("O", "Other")]

# Same patterns as GSC_CK_PASS_EMAIL and GSC_CK_PASS_PHONE.
_email_shape = RegexValidator(r"^[^@ ]+@[^@ ]+[.][^@ ]+$", "Enter an email like name@example.com.")
_phone_shape = RegexValidator(
    r"^\+?[0-9() -]{7,20}$", "Use 7 to 20 digits, spaces, brackets or dashes, optionally starting with +."
)
_iso_code = RegexValidator(r"^[A-Z]{2}$", "Use the two-letter country code, e.g. US or GB.")

OLDEST_DOB = datetime.date(1900, 1, 1)  # GSC_CK_PASS_DOB lower bound


class CountryCodeField(forms.CharField):
    """Two-letter ISO code, upper-cased before validation (us -> US)."""

    def __init__(self, **kwargs):
        super().__init__(min_length=2, max_length=2, validators=[_iso_code], **kwargs)
        self.widget.attrs.update({"size": 2, "autocapitalize": "characters"})

    def to_python(self, value):
        return super().to_python(value).upper()


class TravellerForm(forms.Form):
    first_name = forms.CharField(max_length=40, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    middle_name = forms.CharField(max_length=40, required=False)
    last_name = forms.CharField(max_length=40)
    dob = forms.DateField(label="Date of birth", widget=forms.DateInput(attrs={"type": "date"}))
    gender = forms.ChoiceField(choices=[("", "Choose")] + GENDERS)
    nationality = CountryCodeField(help_text="Two-letter code, e.g. US")
    street_address = forms.CharField(max_length=120)
    city = forms.CharField(max_length=60)
    state = forms.CharField(label="State or region", max_length=60)
    postal_code = forms.CharField(max_length=10)
    country_code = CountryCodeField(label="Country", help_text="Two-letter code, e.g. US")
    email = forms.CharField(max_length=120, required=False, validators=[_email_shape])
    phone = forms.CharField(max_length=20, required=False, validators=[_phone_shape])

    def __init__(self, *args, dob_locked: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if dob_locked:
            # A posted value is ignored for a disabled field; the service also refuses the
            # change, in case a booking was made after this page was opened.
            self.fields["dob"].disabled = True
            self.fields["dob"].help_text = (
                "Locked because this traveller is on a reservation; fares depend on age."
            )

    def clean_dob(self):
        dob = self.cleaned_data["dob"]
        if dob > timezone.now().date():
            raise forms.ValidationError("Date of birth can't be in the future.")
        if dob < OLDEST_DOB:
            raise forms.ValidationError("Enter a date of birth after 1900.")
        return dob

    def clean(self):
        cleaned = super().clean()
        for name in ("middle_name", "email", "phone"):
            if name in cleaned and not cleaned[name]:
                cleaned[name] = None  # store NULL, not an empty string
        return cleaned
