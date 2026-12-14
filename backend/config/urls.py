from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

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
    # Uploaded photos, served by Django on a local machine only (`make run`, `make demo`,
    # Docker). A real deployment would serve MEDIA_ROOT from the web server or S3.
    *(
        [re_path(r"^media/(?P<path>.+)$", serve, {"document_root": settings.MEDIA_ROOT})]
        if settings.DEBUG or settings.LOCAL_HTTP
        else []
    ),
    # Public website last: its "" pattern is the home page.
    path("", include("cruises.page_urls")),
]
