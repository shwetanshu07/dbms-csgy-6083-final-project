"""AUTH-04: route guards, role menus and layouts, tested by hitting URLs directly.

Uses a test-only URLconf (below) so the guards can be checked before the real pages
exist. Each later page task adds its own direct-URL tests for its real views.
"""

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.shortcuts import render
from django.test import TestCase, override_settings
from django.urls import include, path
from django.views import View
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from core.navigation import EXPLORE, raw_sections_for

from .guards import (
    CustomerRequiredMixin,
    IsCustomer,
    StaffRequiredMixin,
    customer_required,
    employee_group,
    guest_only,
    home_url_for,
    public_page,
    staff_permission_required,
    staff_required,
    verified_customer_required,
)
from .roles import (
    ACCOUNT_EMPLOYEE,
    ADMINISTRATOR,
    FINANCE_EMPLOYEE,
    OPERATIONS_MANAGER,
)
from .services import ensure_employee_groups

User = get_user_model()
PASSWORD = "Sea-Breeze-2026!"


# --------------------------------------------------------------------------- test views


def ok(request, *args, **kwargs):
    return HttpResponse("ok")


def page(request, *args, **kwargs):
    return render(request, "layouts/customer.html", {})


class CustomerCbv(CustomerRequiredMixin, View):
    def get(self, request):
        return HttpResponse("ok")


class OpsCbv(StaffRequiredMixin, View):
    staff_groups = (OPERATIONS_MANAGER, ADMINISTRATOR)

    def get(self, request):
        return HttpResponse("ok")


@api_view(["GET", "POST"])
@permission_classes([IsCustomer])
def customer_api(request):
    return Response({"ok": True})


cruises_patterns = (
    [
        path("", public_page(ok), name="home"),
        path("cruises/", public_page(ok), name="search"),
    ],
    "cruises",
)
accounts_patterns = (
    [
        path("login/", guest_only(ok), name="login"),
        path("logout/", ok, name="logout"),
    ],
    "accounts",
)
bookings_patterns = (
    [
        path("dashboard/", customer_required(page), name="dashboard"),
        path("confirm/", verified_customer_required(ok), name="confirm"),
        path("cbv/", CustomerCbv.as_view(), name="cbv"),
    ],
    "bookings",
)
operations_patterns = (
    [
        path("dashboard/", staff_required(OPERATIONS_MANAGER, ADMINISTRATOR)(page), name="dashboard"),
        path("publish/", staff_permission_required("publish_trip")(ok), name="publish"),
        path("cbv/", OpsCbv.as_view(), name="cbv"),
    ],
    "operations",
)
finance_patterns = (
    [path("dashboard/", staff_required(FINANCE_EMPLOYEE, ADMINISTRATOR)(ok), name="dashboard")],
    "finance",
)
administration_patterns = (
    [path("dashboard/", staff_required(ADMINISTRATOR)(ok), name="dashboard")],
    "administration",
)

urlpatterns = [
    path("", include(cruises_patterns)),
    path("accounts/", include(accounts_patterns)),
    path("my/", include(bookings_patterns)),
    path("ops/", include(operations_patterns)),
    path("finance/", include(finance_patterns)),
    path("admin-portal/", include(administration_patterns)),
    path("api/customer/", customer_api),
]


# --------------------------------------------------------------------------- fixtures


class GuardTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        groups = ensure_employee_groups()
        cls.customer = User.objects.create_user(
            "maya", "maya@example.test", PASSWORD, email_verified=True
        )
        cls.unverified = User.objects.create_user("jordan", "jordan@example.test", PASSWORD)

        def employee(username, group):
            user = User.objects.create_user(
                username, f"{username}@example.test", PASSWORD, account_type=ACCOUNT_EMPLOYEE
            )
            user.groups.set([groups[group]])
            return user

        cls.ops = employee("ops", OPERATIONS_MANAGER)
        cls.finance = employee("finance", FINANCE_EMPLOYEE)
        cls.admin = employee("admin", ADMINISTRATOR)
        cls.groupless = User.objects.create_user(
            "nogroup", "nogroup@example.test", PASSWORD, account_type=ACCOUNT_EMPLOYEE
        )

    def as_user(self, user):
        self.client.force_login(user)


@override_settings(ROOT_URLCONF=__name__)
class PageGuardTests(GuardTestBase):
    def test_guest_is_sent_to_login_with_next(self):
        response = self.client.get("/my/dashboard/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/?next=/my/dashboard/", response["Location"])

    def test_guest_post_is_also_redirected(self):
        response = self.client.post("/ops/dashboard/")
        self.assertEqual(response.status_code, 302)

    def test_customer_pages(self):
        self.as_user(self.customer)
        self.assertEqual(self.client.get("/my/dashboard/").status_code, 200)
        self.assertEqual(self.client.get("/my/cbv/").status_code, 200)

    def test_staff_cannot_open_customer_pages(self):
        for staff in (self.ops, self.finance, self.admin):
            self.as_user(staff)
            self.assertEqual(self.client.get("/my/dashboard/").status_code, 403, staff.username)
            self.assertEqual(self.client.post("/my/confirm/").status_code, 403, staff.username)

    def test_customer_cannot_open_staff_pages(self):
        self.as_user(self.customer)
        for url in ("/ops/dashboard/", "/ops/publish/", "/ops/cbv/", "/finance/dashboard/",
                    "/admin-portal/dashboard/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
            self.assertEqual(self.client.post(url).status_code, 403, url)

    def test_staff_groups_are_separated(self):
        self.as_user(self.finance)
        self.assertEqual(self.client.get("/ops/dashboard/").status_code, 403)
        self.assertEqual(self.client.get("/finance/dashboard/").status_code, 200)
        self.as_user(self.ops)
        self.assertEqual(self.client.get("/finance/dashboard/").status_code, 403)
        self.assertEqual(self.client.get("/admin-portal/dashboard/").status_code, 403)
        self.assertEqual(self.client.get("/ops/cbv/").status_code, 200)

    def test_admin_reaches_all_staff_pages(self):
        self.as_user(self.admin)
        for url in ("/ops/dashboard/", "/ops/publish/", "/finance/dashboard/",
                    "/admin-portal/dashboard/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_permission_guard_follows_group_matrix(self):
        self.as_user(self.ops)
        self.assertEqual(self.client.get("/ops/publish/").status_code, 200)
        self.as_user(self.finance)
        self.assertEqual(self.client.get("/ops/publish/").status_code, 403)

    def test_employee_without_group_gets_nothing(self):
        self.as_user(self.groupless)
        self.assertIsNone(employee_group(self.groupless))
        self.assertEqual(self.client.get("/ops/dashboard/").status_code, 403)
        self.assertEqual(self.client.get("/my/dashboard/").status_code, 403)

    def test_unverified_customer_cannot_book(self):
        self.as_user(self.unverified)
        self.assertEqual(self.client.get("/my/dashboard/").status_code, 200)
        self.assertEqual(self.client.post("/my/confirm/").status_code, 403)
        self.as_user(self.customer)
        self.assertEqual(self.client.post("/my/confirm/").status_code, 200)

    def test_deactivated_session_loses_access(self):
        self.as_user(self.customer)
        self.customer.is_active = False
        self.customer.save(update_fields=["is_active"])
        self.assertEqual(self.client.get("/my/dashboard/").status_code, 302)

    def test_public_pages_send_staff_to_their_portal(self):
        self.assertEqual(self.client.get("/cruises/").status_code, 200)
        self.as_user(self.customer)
        self.assertEqual(self.client.get("/cruises/").status_code, 200)
        self.as_user(self.ops)
        response = self.client.get("/cruises/")
        self.assertRedirects(response, "/ops/dashboard/", fetch_redirect_response=False)

    def test_guest_only_pages_redirect_signed_in_users_home(self):
        self.as_user(self.customer)
        response = self.client.get("/accounts/login/")
        self.assertRedirects(response, "/my/dashboard/", fetch_redirect_response=False)
        self.as_user(self.finance)
        response = self.client.get("/accounts/login/")
        self.assertRedirects(response, "/finance/dashboard/", fetch_redirect_response=False)

    def test_home_url_for_each_role(self):
        self.assertEqual(home_url_for(self.customer), "/my/dashboard/")
        self.assertEqual(home_url_for(self.ops), "/ops/dashboard/")
        self.assertEqual(home_url_for(self.finance), "/finance/dashboard/")
        self.assertEqual(home_url_for(self.admin), "/admin-portal/dashboard/")


@override_settings(ROOT_URLCONF=__name__)
class ApiGuardTests(GuardTestBase):
    def test_guest_gets_401(self):
        self.assertEqual(self.client.get("/api/customer/").status_code, 401)

    def test_staff_gets_403(self):
        self.as_user(self.admin)
        self.assertEqual(self.client.get("/api/customer/").status_code, 403)

    def test_customer_allowed(self):
        self.as_user(self.customer)
        self.assertEqual(self.client.get("/api/customer/").status_code, 200)


@override_settings(ROOT_URLCONF=__name__)
class NavigationTests(GuardTestBase):
    def labels(self, response):
        return [
            item["label"]
            for section in response.context["nav_sections"]
            for item in section["items"]
        ]

    def test_staff_menus_never_contain_public_or_customer_links(self):
        for staff in (self.ops, self.finance, self.admin):
            sections = raw_sections_for(staff)
            self.assertNotIn(EXPLORE, sections, staff.username)
            names = {item.url_name for section in sections for item in section.items}
            self.assertFalse(any(n.startswith(("cruises:", "bookings:")) for n in names), names)

    def test_customer_menu_has_account_then_explore(self):
        self.assertEqual(
            [s.label for s in raw_sections_for(self.customer)], ["My account", "Explore"]
        )

    def test_rendered_menu_skips_pages_that_do_not_exist_yet(self):
        self.as_user(self.customer)
        response = self.client.get("/my/dashboard/")
        labels = self.labels(response)
        self.assertIn("Dashboard", labels)
        self.assertIn("Explore cruises", labels)
        self.assertNotIn("My travellers", labels)  # no such URL in this test URLconf

    def test_active_item_and_sign_out_form(self):
        self.as_user(self.customer)
        response = self.client.get("/my/dashboard/")
        self.assertContains(response, 'class="nav active" href="/my/dashboard/"')
        self.assertContains(response, 'action="/accounts/logout/"')
        self.assertEqual(response.context["portal"], "customer")

    def test_staff_page_shows_group_and_no_explore(self):
        self.as_user(self.ops)
        response = self.client.get("/ops/dashboard/")
        self.assertEqual(response.context["portal"], "staff")
        self.assertContains(response, OPERATIONS_MANAGER)
        self.assertNotIn("Explore cruises", self.labels(response))
        self.assertContains(response, "css/care.css")

    def test_403_page_uses_layout(self):
        self.as_user(self.customer)
        response = self.client.get("/ops/dashboard/")
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "open this page", status_code=403)
        self.assertContains(response, "css/care.css", status_code=403)
