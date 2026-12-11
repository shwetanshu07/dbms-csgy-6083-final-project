"""Account pages under /accounts/ (AUTH-03). The JSON API stays under /api/auth/.

The emailed links built in ``accounts/emails.py`` point at ``reset/<uid>/<token>/`` and
``verify-email/<uid>/<token>/``; keep these paths in sync with that file.
"""

from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("register/", views.register_view, name="register"),
    path("password-reset/", views.password_reset_view, name="password-reset"),
    path("reset/<str:uidb64>/<str:token>/", views.password_reset_confirm_view, name="password-reset-confirm"),
    path("verify-email/resend/", views.resend_verification_view, name="verify-email-resend"),
    path("verify-email/<str:uidb64>/<str:token>/", views.verify_email_view, name="verify-email"),
    path("settings/", views.settings_view, name="settings"),
]
