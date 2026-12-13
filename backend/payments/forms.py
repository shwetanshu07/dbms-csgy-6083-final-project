"""Payment forms (docs/03 F5). The server checks everything again under lock."""

import re
from decimal import Decimal

from django import forms

from core.errors import ValidationFailed

from .methods import CUSTOMER_METHODS, OFFLINE_METHODS, choices
from .services import canonical_request_key


class PaymentForm(forms.Form):
    """Amount, method and the hidden request key of one intentional payment.

    The form checks shape only (positive, whole cents, an allowed method, a well-formed
    key). It deliberately does NOT compare the amount with the balance: a retry of a
    payment that already succeeded must still reach GSC_SP_RECORD_PAYMENT, which returns
    the original receipt even though the balance has since dropped. The procedure checks
    the balance under the row lock for new payments.
    """

    amount = forms.DecimalField(
        label="Amount (USD)",
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    method = forms.ChoiceField(label="Payment method", choices=choices(CUSTOMER_METHODS))
    request_key = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, balance: Decimal | None = None, methods=CUSTOMER_METHODS, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["method"].choices = choices(methods)
        if balance is not None:
            self.fields["amount"].help_text = f"Balance due: ${balance:,.2f}."

    def clean_request_key(self) -> str:
        try:
            return canonical_request_key(self.cleaned_data["request_key"])
        except ValidationFailed as exc:
            raise forms.ValidationError(exc.message) from None


class PaymentHistoryFilterForm(forms.Form):
    """GET filters for a customer's payment history (PAY-02).

    ``reservations`` are the customer's own paid reservations, so the reservation choice
    can only ever name one of theirs; anything else is "not a valid choice".
    """

    reservation = forms.ChoiceField(label="Reservation", required=False)
    date_from = forms.DateField(
        label="From (UTC)", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        label="To (UTC)", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    def __init__(self, *args, reservations=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reservation"].choices = [("", "All reservations")] + [
            (f"{r['TRIP_ID']}-{r['GROUP_NO']}", f"{r['REFERENCE']} · {r['TRIP_NAME']}")
            for r in reservations
        ]

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and start > end:
            raise forms.ValidationError("The start date must be on or before the end date.")
        return cleaned

    def filters(self) -> dict:
        """Keyword arguments for queries.list_customer_payments (call after is_valid())."""
        result = {"date_from": self.cleaned_data.get("date_from"), "date_to": self.cleaned_data.get("date_to")}
        if self.cleaned_data.get("reservation"):
            trip_id, group_no = self.cleaned_data["reservation"].split("-")
            result.update(trip_id=int(trip_id), group_no=int(group_no))
        return result


# A reservation reference as typed by staff: CARE-0101-0001, 101-1, or just the cruise 101.
REFERENCE = re.compile(r"(?:CARE-)?0*(\d{1,6})(?:-0*(\d{1,6}))?", re.IGNORECASE)


class LedgerFilterForm(forms.Form):
    """GET filters for the finance payment ledger (FIN-01) and its CSV export."""

    date_from = forms.DateField(
        label="From (UTC)", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        label="To (UTC)", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    method = forms.ChoiceField(label="Method", required=False)
    trip = forms.TypedChoiceField(label="Cruise", required=False, coerce=int, empty_value=None)
    ref = forms.CharField(label="Reference", required=False, max_length=20)
    channel = forms.ChoiceField(label="Channel", required=False)

    def __init__(self, *args, cruises=(), channels=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["method"].choices = [("", "Any method")] + choices(OFFLINE_METHODS)
        self.fields["trip"].choices = [("", "All cruises")] + [
            (str(c["TRIP_ID"]), f"{c['TRIP_ID']} · {c['TRIP_NAME']}") for c in cruises
        ]
        self.fields["channel"].choices = [("", "Online and offline")] + list(channels)
        self.fields["ref"].widget.attrs["placeholder"] = "CARE-0101-0001"

    def clean_ref(self) -> tuple[int, int | None] | None:
        text = self.cleaned_data["ref"].strip()
        if not text:
            return None
        match = REFERENCE.fullmatch(text)
        if not match:
            raise forms.ValidationError("Enter a reference like CARE-0101-0001 (or just the cruise number).")
        return int(match.group(1)), int(match.group(2)) if match.group(2) else None

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and start > end:
            raise forms.ValidationError("The start date must be on or before the end date.")
        return cleaned

    def filters(self) -> dict:
        """Keyword arguments for finance_queries.list_payments (call after is_valid())."""
        data = self.cleaned_data
        result = {
            "date_from": data.get("date_from"),
            "date_to": data.get("date_to"),
            "method": data.get("method") or "",
            "trip_id": data.get("trip"),
            "group_no": None,
            "channel": data.get("channel") or "",
        }
        if data.get("ref"):
            result["trip_id"], result["group_no"] = data["ref"]
        return result


class OfflinePaymentForm(PaymentForm):
    """Finance/Admin record money already received (FIN-02; docs/01 B7): cash, check, wire,
    or a card charged outside this system. Method only, never card or bank details."""

    received = forms.BooleanField(
        label="I confirm this money has already been received",
        error_messages={"required": "Confirm that the money has been received before recording it."},
    )

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("methods", OFFLINE_METHODS)
        super().__init__(*args, **kwargs)
        self.fields["method"].initial = "CASH"


class AnalyticsFilterForm(forms.Form):
    """Filters on the financial analytics page (docs/03 F8), all optional. The page shows them
    in two places: the dates beside the payments section (monthly chart, Q6), the cruise
    beside the balances section (status chart, Q5)."""

    trip = forms.TypedChoiceField(label="Cruise", required=False, coerce=int, empty_value=None)
    date_from = forms.DateField(label="From", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(label="To", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, cruises=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trip"].choices = [("", "All cruises")] + [
            (str(c["TRIP_ID"]),
             f"{c['TRIP_NAME']} · {c['SAIL_DT'].day} {c['SAIL_DT']:%b %Y}" if c.get("SAIL_DT") else c["TRIP_NAME"])
            for c in cruises
        ]

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and start > end:
            raise forms.ValidationError("The start date must be on or before the end date.")
        return cleaned
