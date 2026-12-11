"""Auth JSON API (roadmap AUTH-03, docs/01 B3, docs/05 T4).

Session login (an HttpOnly cookie), never tokens. Every state-changing request, including
login and registration, must send the CSRF token: GET /api/auth/csrf/ first, then send
the ``csrftoken`` cookie value in the ``X-CSRFToken`` header. Checking CSRF on login too
prevents "login CSRF" (another site signing your browser into an attacker's account).
"""

from django.contrib.auth import authenticate, login, logout
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie
from django.utils.decorators import method_decorator
from rest_framework import status
from rest_framework.authentication import CSRFCheck
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from core.errors import ValidationFailed

from . import services
from .serializers import (
    EmailSerializer,
    LoginSerializer,
    PasswordResetConfirmSerializer,
    RegisterSerializer,
    UidTokenSerializer,
    check_new_password,
    user_payload,
)
from .services import INVALID_CREDENTIALS, RESET_REQUESTED


class CsrfRequired(BasePermission):
    """Enforce CSRF even for anonymous requests.

    DRF's SessionAuthentication only checks CSRF once a user is logged in, so login and
    registration would otherwise be exempt. Safe methods (GET/HEAD/OPTIONS) always pass.
    """

    def has_permission(self, request, view):
        check = CSRFCheck(lambda req: None)
        check.process_request(request)
        reason = check.process_view(request, None, (), {})
        if reason:
            raise PermissionDenied(f"CSRF failed: {reason}")
        return True


@method_decorator(ensure_csrf_cookie, name="get")
class CsrfView(APIView):
    """Set the csrftoken cookie and return the token for the X-CSRFToken header."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"csrf_token": get_token(request)})


class RegisterView(APIView):
    """Create a CUSTOMER account. Staff accounts are only provisioned by an administrator."""

    permission_classes = [AllowAny, CsrfRequired]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_register"

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = services.register_customer(
            username=data["username"],
            email=data["email"],
            first_name=data["first_name"],
            last_name=data["last_name"],
            password=data["password"],
        )
        return Response(user_payload(user), status=status.HTTP_201_CREATED)


class LoginView(APIView):
    """Sign in with a username or email. Every failure gets the same generic message."""

    permission_classes = [AllowAny, CsrfRequired]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=serializer.validated_data["login"],
            password=serializer.validated_data["password"],
        )
        if user is None:  # unknown account, wrong password and disabled look identical
            raise ValidationFailed(INVALID_CREDENTIALS, code="invalid_credentials")
        # login() rotates the session key and the CSRF token (session fixation defense).
        login(request, user)
        return Response({"user": user_payload(user), "csrf_token": get_token(request)})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]  # SessionAuthentication enforces CSRF here

    def post(self, request):
        logout(request)  # deletes the session server-side
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    """The signed-in account, its role and whether its email is verified."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(user_payload(request.user))


# --------------------------------------------------------------------------- password reset


class PasswordResetRequestView(APIView):
    """Email a reset link. The response is identical whether or not the account exists."""

    permission_classes = [AllowAny, CsrfRequired]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_password_reset"

    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.request_password_reset(serializer.validated_data["email"])
        return Response({"detail": RESET_REQUESTED}, status=status.HTTP_202_ACCEPTED)


class PasswordResetConfirmView(APIView):
    """Set a new password from an emailed uid + token. The token works once."""

    permission_classes = [AllowAny, CsrfRequired]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_token"

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = services.user_for_reset_link(data["uid"], data["token"])
        check_new_password(data["new_password"], user)
        services.reset_password(user, data["token"], data["new_password"])
        # Changing the password invalidates every existing session for this account.
        return Response({"detail": "Your password has been reset. Please sign in."})


# --------------------------------------------------------------------------- email verification


class VerifyEmailView(APIView):
    """Mark the email as verified from an emailed uid + token (no login needed)."""

    permission_classes = [AllowAny, CsrfRequired]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_token"

    def post(self, request):
        serializer = UidTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        services.verify_email(data["uid"], data["token"])
        return Response({"email_verified": True})


class ResendVerificationView(APIView):
    """Send a fresh verification link to the signed-in account."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_verify_resend"

    def post(self, request):
        if not services.resend_verification(request.user):
            return Response({"email_verified": True})
        return Response(
            {"email_verified": False, "detail": "We sent a new verification link."},
            status=status.HTTP_202_ACCEPTED,
        )
