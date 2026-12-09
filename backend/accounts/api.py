"""Auth JSON API (roadmap AUTH-03, docs/01 B3, docs/05 T4).

Session login (an HttpOnly cookie), never tokens. Every state-changing request, including
login and registration, must send the CSRF token: GET /api/auth/csrf/ first, then send
the ``csrftoken`` cookie value in the ``X-CSRFToken`` header. Checking CSRF on login too
prevents "login CSRF" (another site signing your browser into an attacker's account).
"""

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.db import IntegrityError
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

from core.audit import entity_key, write_audit
from core.errors import Conflict, ValidationFailed
from core.transactions import run_transaction

from .roles import ACCOUNT_CUSTOMER
from .serializers import LoginSerializer, RegisterSerializer, user_payload

User = get_user_model()

INVALID_CREDENTIALS = "Invalid username/email or password."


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

        def create():
            user = User.objects.create_user(
                username=data["username"],
                email=data["email"],
                password=data["password"],
                first_name=data["first_name"],
                last_name=data["last_name"],
                account_type=ACCOUNT_CUSTOMER,
                email_verified=False,
            )
            write_audit(
                actor_id=user.id,
                action_type="ACCOUNT_REGISTERED",
                entity_type="USER",
                entity_key=entity_key(user=user.id),
                new={"username": user.username, "account_type": user.account_type},
            )
            return user

        try:
            user = run_transaction(create)
        except IntegrityError as exc:
            # Lost a race with an identical registration between validation and insert.
            raise Conflict("That username or email was just registered.", code="duplicate") from exc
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
        # login() rotates the session key and the CSRF token (session fixation defence).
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
