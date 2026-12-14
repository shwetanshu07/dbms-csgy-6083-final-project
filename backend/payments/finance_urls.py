"""Finance workspace pages (FIN-01, FIN-02), mounted under /staff/finance/.

The namespace and URL names are what ``core/navigation.py`` links to; keep them in sync.
Administrators use the same pages (docs/03 F7) through their sidebar's "Finance" item.
"""

from django.urls import path

from . import finance_views

app_name = "finance"

urlpatterns = [
    path("", finance_views.dashboard, name="dashboard"),
    path("reservations/", finance_views.reservation_list, name="reservations"),
    path(
        "reservations/<int:trip_id>/<int:group_no>/",
        finance_views.reservation_detail,
        name="reservation-detail",
    ),
    path(
        "reservations/<int:trip_id>/<int:group_no>/record-payment/",
        finance_views.record_payment,
        name="record-payment",
    ),
    path("balances/", finance_views.balances, name="balances"),
    path("payments/", finance_views.ledger, name="payments"),
    path("analytics/", finance_views.analytics_page, name="analytics"),
    path("payments.csv", finance_views.ledger_csv, name="payments-csv"),
]
