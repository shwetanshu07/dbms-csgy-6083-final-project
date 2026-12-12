from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.page_urls")),
    path("my/", include("bookings.page_urls")),
    path("my/", include("payments.page_urls")),
    path("staff/admin/", include("administration.urls")),
    path("staff/finance/", include("payments.finance_urls")),
    path("staff/", include("cruises.staff_urls")),
    path("api/auth/", include("accounts.urls")),
    path("api/", include("core.urls")),
    path("api/", include("cruises.urls")),
    # Public website last: its "" pattern is the home page.
    path("", include("cruises.page_urls")),
]
