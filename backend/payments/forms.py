"""Payment forms (docs/03 F5). The server checks everything again under lock."""

from decimal import Decimal

from django import forms

from core.errors import ValidationFailed

from .methods import CUSTOMER_METHODS, choices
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
            self.fields["amount"].help_text = f"Up to ${balance:,.2f}, the outstanding balance."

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
