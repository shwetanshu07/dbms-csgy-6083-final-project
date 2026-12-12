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
