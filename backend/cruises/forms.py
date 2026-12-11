"""Cruise search filters (PUB-02, docs/01 B4). Values are validated and typed here and then
passed to ``queries.list_open_future_trips`` as bound SQL parameters."""

from django import forms

from . import queries

SORT_CHOICES = [
    ("departure", "Departure (soonest)"),
    ("price", "Lowest nightly fare"),
    ("-price", "Highest nightly fare"),
    ("nights", "Shortest"),
    ("-nights", "Longest"),
]
TRIP_TYPE_CHOICES = [("", "Any"), ("round", "Round trip"), ("oneway", "One way")]


class CruiseSearchForm(forms.Form):
    from_port = forms.TypedChoiceField(label="Departs from", required=False, coerce=int, empty_value=None)
    to_port = forms.TypedChoiceField(label="Ends at", required=False, coerce=int, empty_value=None)
    visits = forms.TypedChoiceField(label="Visits port", required=False, coerce=int, empty_value=None)
    sail_from = forms.DateField(
        label="Sails on or after", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    sail_to = forms.DateField(
        label="Sails on or before", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    min_nights = forms.IntegerField(label="Min nights", required=False, min_value=1, max_value=60)
    max_nights = forms.IntegerField(label="Max nights", required=False, min_value=1, max_value=60)
    trip_type = forms.ChoiceField(label="Trip type", required=False, choices=TRIP_TYPE_CHOICES)
    room_type = forms.TypedChoiceField(label="Room type", required=False, coerce=int, empty_value=None)
    beds = forms.IntegerField(
        label="Guests aged 5+ per room",
        required=False,
        min_value=1,
        max_value=6,
        help_text="Children under 5 stay free and don't need a bed.",
    )
    max_fare = forms.DecimalField(
        label="Max nightly fare per guest ($)", required=False, min_value=1, max_digits=8, decimal_places=2
    )
    sort = forms.ChoiceField(label="Sort by", required=False, choices=SORT_CHOICES)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ports = [("", "Any port")] + [
            (p["PORT_ID"], f"{p['PORT_NAME']} ({p['COUNTRY']})") for p in queries.list_public_ports()
        ]
        for name in ("from_port", "to_port", "visits"):
            self.fields[name].choices = ports
        self.fields["room_type"].choices = [("", "Any room")] + [
            (t["STATEROOM_TYPE_ID"], t["TYPE_NAME"]) for t in queries.list_stateroom_types()
        ]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("sail_from") and cleaned.get("sail_to") and cleaned["sail_from"] > cleaned["sail_to"]:
            self.add_error("sail_to", "Must be on or after the first date.")
        if cleaned.get("min_nights") and cleaned.get("max_nights") and cleaned["min_nights"] > cleaned["max_nights"]:
            self.add_error("max_nights", "Must be at least the minimum.")
        return cleaned

    def filters(self) -> dict:
        """Valid filter values only (fields with errors are left out)."""
        if not self.is_bound:
            return {}
        self.is_valid()
        data = getattr(self, "cleaned_data", {})
        return {k: v for k, v in data.items() if k != "sort" and v not in (None, "")}

    def active(self) -> bool:
        return bool(self.filters())
