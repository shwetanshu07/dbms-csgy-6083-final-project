"""Administrator workspace pages (ADM-01, ADM-02, ADM-03), mounted under /staff/admin/.

The namespace and URL names are what ``core/navigation.py`` links to; keep them in sync.
"""

from django.urls import path

from . import views

app_name = "administration"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("users/", views.user_list, name="users"),
    path("users/add/", views.user_add, name="user-add"),
    path("users/<int:user_id>/", views.user_detail, name="user-detail"),
    path("users/<int:user_id>/status/", views.user_status, name="user-status"),
    path("users/<int:user_id>/role/", views.user_role, name="user-role"),
    path("users/<int:user_id>/setup-link/", views.user_resend, name="user-resend"),
    path("standard-prices/", views.standard_prices, name="standard-prices"),
    path("analytics/", views.analytics, name="analytics"),
    path("audit/", views.audit_list, name="audit"),
    path("audit/<int:audit_id>/", views.audit_detail, name="audit-detail"),
]
