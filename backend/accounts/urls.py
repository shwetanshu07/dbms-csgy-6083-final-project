from django.urls import path

from . import api

urlpatterns = [
    path("csrf/", api.CsrfView.as_view(), name="auth-csrf"),
    path("register/", api.RegisterView.as_view(), name="auth-register"),
    path("login/", api.LoginView.as_view(), name="auth-login"),
    path("logout/", api.LogoutView.as_view(), name="auth-logout"),
    path("me/", api.MeView.as_view(), name="auth-me"),
    path("password-reset/", api.PasswordResetRequestView.as_view(), name="auth-password-reset"),
    path(
        "password-reset/confirm/",
        api.PasswordResetConfirmView.as_view(),
        name="auth-password-reset-confirm",
    ),
    path("verify-email/", api.VerifyEmailView.as_view(), name="auth-verify-email"),
    path(
        "verify-email/resend/",
        api.ResendVerificationView.as_view(),
        name="auth-verify-email-resend",
    ),
]
