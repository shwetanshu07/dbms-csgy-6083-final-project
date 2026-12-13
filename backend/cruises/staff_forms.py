"""Forms for the operations workspace (OPS-01 onwards; docs/03 F6).

Field rules mirror the columns and CHECK constraints in 01_schema.sql, so bad input gets
a message on the form instead of a database error. Only declared fields are read: ids,
statuses and owners that the server controls never come from the request
(docs/05 T4, mass assignment).
"""

from decimal import Decimal

from django import forms

from bookings.countries import COUNTRIES

DECKS = [(n, f"Deck {n}") for n in range(1, 12)]  # GSC_CK_*_FLOOR: 1 to 11


class PortForm(forms.Form):
    port_name = forms.CharField(label="Port name", max_length=100)
    street_address = forms.CharField(max_length=120)
    city = forms.CharField(max_length=60)
    state = forms.CharField(label="State or region", max_length=60)
    postal_code = forms.CharField(max_length=10)
    country = forms.ChoiceField(choices=[("", "Choose a country")] + COUNTRIES)
    nearest_airport = forms.CharField(max_length=100)
    # GSC_CK_PORT_PARKING (>= 0); the original NUMBER(6) domain caps it.
    parking_spots = forms.IntegerField(min_value=0, max_value=999_999)


class _TimeInput(forms.TimeInput):
    """Native time picker with seconds, so the 24-hour cafe's 23:59:59 is kept."""

    input_type = "time"

    def __init__(self):
        super().__init__(format="%H:%M:%S", attrs={"step": "1"})


class RestaurantForm(forms.Form):
    name = forms.CharField(label="Restaurant name", max_length=40)
    floor = forms.TypedChoiceField(label="Deck", choices=DECKS, coerce=int)
    open_time = forms.TimeField(label="Opens", widget=_TimeInput())
    close_time = forms.TimeField(
        label="Closes",
        widget=_TimeInput(),
        help_text="For a 24-hour venue, enter 00:00:00 to 23:59:59.",
    )
    meal_ids = forms.TypedMultipleChoiceField(
        label="Meals served", coerce=int, required=False, widget=forms.CheckboxSelectMultiple
    )

    def __init__(self, *args, meal_types=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["meal_ids"].choices = [(m["MEAL_TYPE_ID"], m["MEAL_NAME"]) for m in meal_types]

    def clean(self):
        cleaned = super().clean()
        opens, closes = cleaned.get("open_time"), cleaned.get("close_time")
        if opens and closes and closes <= opens:  # GSC_CK_REST_HOURS
            self.add_error("close_time", "Closing time must be after opening time.")
        return cleaned


class ActivityForm(forms.Form):
    name = forms.CharField(label="Activity name", max_length=30)
    floors = forms.TypedMultipleChoiceField(
        label="Decks", choices=DECKS, coerce=int, widget=forms.CheckboxSelectMultiple
    )


# --------------------------------------------------------------------------- trips (OPS-02)


class TripNameForm(forms.Form):
    name = forms.CharField(
        label="Cruise name",
        max_length=255,
        help_text="Customers see this name. It can't change once the cruise is published.",
    )


class _DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self):
        super().__init__(format="%Y-%m-%dT%H:%M")


class StopForm(forms.Form):
    port = forms.TypedChoiceField(label="Port", coerce=int)
    arrival = forms.DateTimeField(
        label="Arrives (UTC)", widget=_DateTimeInput(), help_text="For the first stop, this is when boarding starts."
    )
    departure = forms.DateTimeField(
        label="Departs (UTC)", widget=_DateTimeInput(), help_text="For the last stop, this is when disembarkation ends."
    )

    def __init__(self, *args, ports=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["port"].choices = [("", "Choose a port")] + list(ports)

    def clean(self):
        cleaned = super().clean()
        arrival, departure = cleaned.get("arrival"), cleaned.get("departure")
        if arrival and departure and departure <= arrival:  # GSC_CK_STOP_DEP_AFTER_ARR
            self.add_error("departure", "Departure must be after arrival.")
        return cleaned


# --------------------------------------------------------------------------- fares (OPS-03)

FARE_MIN, FARE_MAX = Decimal("0.01"), Decimal("999999.99")  # DECIMAL(8,2), CHECK (PRICE > 0)


class FareMatrixForm(forms.Form):
    """One optional price per room type and side; blank = not offered on this cruise.

    Fields are named fare_<TYPE_ID>_<SIDE_CODE> and built from the catalog, so a request
    can only set cells that exist. Side order is checked by the database on save.
    ``required=True`` makes every cell mandatory (the standard matrix, ADM-02).
    """

    def __init__(self, *args, types, sides, fares=None, required=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._grid = []
        for t in types:
            names = []
            for s in sides:
                name = f"fare_{t['STATEROOM_TYPE_ID']}_{s['SIDE_CODE']}"
                self.fields[name] = forms.DecimalField(
                    label=f"{t['TYPE_NAME']}, {s['SIDE_NAME']}",
                    required=required,
                    max_digits=8,
                    decimal_places=2,
                    min_value=FARE_MIN,
                    max_value=FARE_MAX,
                    initial=(fares or {}).get((t["STATEROOM_TYPE_ID"], s["SIDE_CODE"])),
                    widget=forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
                )
                names.append((name, t["STATEROOM_TYPE_ID"], s["SIDE_CODE"]))
            self._grid.append((t, names))

    def rows(self):
        """[(room type, [bound fields in side order])] for the template."""
        return [(t, [self[name] for name, _, _ in names]) for t, names in self._grid]

    def matrix(self) -> dict[tuple[int, str], Decimal]:
        return {
            (type_id, side): self.cleaned_data[name]
            for _, names in self._grid
            for name, type_id, side in names
            if self.cleaned_data.get(name) is not None
        }


class LoadStandardForm(forms.Form):
    pct = forms.DecimalField(
        label="Adjust by percent",
        max_digits=6,
        decimal_places=2,
        min_value=Decimal("-99.99"),
        max_value=Decimal("1000"),
        initial=Decimal("0"),
        help_text="For example, 10 for +10% or -5 for -5%.",
        widget=forms.NumberInput(attrs={"step": "0.01"}),
    )
    fixed = forms.DecimalField(
        label="Then add a fixed amount (USD)",
        max_digits=8,
        decimal_places=2,
        min_value=-FARE_MAX,
        max_value=FARE_MAX,
        initial=Decimal("0"),
        help_text="Added to each rate after the percentage. Can be negative.",
        widget=forms.NumberInput(attrs={"step": "0.01"}),
    )
    replace = forms.BooleanField(label="Replace this draft's current fares", required=False)


class PhotoForm(forms.Form):
    """A cruise or room type photo. core/images.py checks the file itself (PNG/JPEG, 2 MB)."""

    photo = forms.FileField(
        label="Photo",
        help_text="PNG or JPEG, up to 2 MB.",
        widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg"}),
    )
