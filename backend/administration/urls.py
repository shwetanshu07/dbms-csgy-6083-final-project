"""Administrator workspace pages (ADM-01, ADM-03), mounted under /staff/admin/.

The namespace and URL names are what ``core/navigation.py`` links to; keep them in sync.
"""

from django.urls import path

from . import views

app_name = "administration"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("users/", views.user_list, name="users"),
]
