"""User management: provision staff, activate/deactivate, change role, last-admin rule
(roadmap ADM-01, AUTH-02; docs/01 B3, B8; docs/03 F7; docs/05 T4).

Seed accounts: maya (customer), ops, finance, admin (one per employee group).
"""

import re
import threading

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import transaction
from django.test import Client

from accounts import services
from accounts.roles import ADMINISTRATOR, FINANCE_EMPLOYEE, OPERATIONS_MANAGER
from core.db import fetch_all, fetch_value
from core.errors import BusinessRuleViolation
from core.test_transactions import in_thread

from .test_dashboard_users import AdminTestCase

User = get_user_model()
NEW_PASSWORD = "Harbor-Lights-2027!"


def roles_of(user) -> list[str]:
    return sorted(user.groups.values_list("name", flat=True))


def audits(action: str) -> list[dict]:
    return fetch_all(
        "SELECT ACTOR_USER_ID, ENTITY_KEY, OLD_VALUES, NEW_VALUES FROM GSC_AUDIT_LOG "
        "WHERE ACTION_TYPE = %s ORDER BY AUDIT_ID",
        [action],
    )


class UserManagementTestCase(AdminTestCase):
    def provision(self, username="dana", role=OPERATIONS_MANAGER, actor=None):
        return services.provision_staff(
            (actor or self.admin).id, username=username, email=f"{username}@example.test",
            first_name="Dana", last_name="Reyes", role=role,
        )

    def assert_refused(self, code, call):
        with self.assertRaises(BusinessRuleViolation) as ctx:
            call()
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)


class ProvisionTests(UserManagementTestCase):
    def test_new_staff_member_sets_their_own_password_from_the_emailed_link(self):
        dana = self.provision()
        dana.refresh_from_db()
        self.assertTrue(dana.is_employee)
        self.assertEqual(roles_of(dana), [OPERATIONS_MANAGER])
        self.assertFalse(dana.has_usable_password())
        self.assertFalse(dana.is_staff)
        self.assertEqual(audits("STAFF_CREATE")[-1]["ACTOR_USER_ID"], self.admin.id)

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["dana@example.test"])
        self.assertIn("Your username is: dana", mail.outbox[0].body)
        link = re.search(r"http://[^/]+(/accounts/reset/[^/]+/[^/]+/)", mail.outbox[0].body).group(1)

        browser = Client()
        self.assertEqual(browser.get(link).status_code, 200)
        done = browser.post(link, {"new_password": NEW_PASSWORD, "new_password_confirm": NEW_PASSWORD})
        self.assertRedirects(done, "/accounts/login/", fetch_redirect_response=False)
        signed_in = browser.post("/accounts/login/", {"login": "dana", "password": NEW_PASSWORD})
        self.assertRedirects(signed_in, "/staff/operations/", fetch_redirect_response=False)
        dana.refresh_from_db()
        self.assertTrue(dana.email_verified)
        self.assertEqual(browser.post(link, {"new_password": NEW_PASSWORD, "new_password_confirm": NEW_PASSWORD})
                         .status_code, 400)  # the link works once

    def test_administrators_get_is_staff_and_exactly_one_group(self):
        boss = self.provision("boss", ADMINISTRATOR)
        boss.refresh_from_db()
        self.assertTrue(boss.is_staff)
        self.assertEqual(roles_of(boss), [ADMINISTRATOR])

    def test_only_active_administrators_can_provision(self):
        self.assert_refused("not_allowed", lambda: self.provision(actor=self.ops))
        self.assertFalse(User.objects.filter(username="dana").exists())

    def test_resend_setup_link_until_a_password_is_set(self):
        dana = self.provision()
        services.resend_setup_link(self.admin.id, dana.id)
        self.assertEqual(len(mail.outbox), 2)
        dana.set_password(NEW_PASSWORD)
        dana.save()
        self.assert_refused("no_setup", lambda: services.resend_setup_link(self.admin.id, dana.id))
        self.assert_refused("no_setup", lambda: services.resend_setup_link(self.admin.id, self.maya.id))


class StatusTests(UserManagementTestCase):
    def test_deactivated_customer_is_signed_out_and_cannot_sign_in(self):
        customer = Client()
        customer.force_login(self.maya)
        self.assertEqual(customer.get("/my/dashboard/").status_code, 200)

        self.assertTrue(services.set_active(self.admin.id, self.maya.id, False))
        response = customer.get("/my/dashboard/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])
        self.assertIsNone(services.get_user_model().objects.get(pk=self.maya.pk).last_login and None)
        self.assertEqual(audits("USER_DEACTIVATE")[-1]["ENTITY_KEY"], f"user={self.maya.id}")

        self.assertFalse(services.set_active(self.admin.id, self.maya.id, False))  # no change, no audit
        self.assertEqual(len(audits("USER_DEACTIVATE")), 1)
        self.assertTrue(services.set_active(self.admin.id, self.maya.id, True))
        self.assertEqual(len(audits("USER_ACTIVATE")), 1)
        customer.force_login(User.objects.get(pk=self.maya.pk))
        self.assertEqual(customer.get("/my/dashboard/").status_code, 200)

    def test_staff_can_be_deactivated(self):
        services.set_active(self.admin.id, self.finance.id, False)
        staff = Client()
        self.assertFalse(staff.login(username="finance", password="whatever"))
        self.assertFalse(User.objects.get(pk=self.finance.pk).is_active)


class RoleTests(UserManagementTestCase):
    def test_role_change_takes_effect_on_the_next_request(self):
        employee = Client()
        employee.force_login(self.ops)
        self.assertEqual(employee.get("/staff/operations/").status_code, 200)
        self.assertEqual(employee.get("/staff/finance/").status_code, 403)

        self.assertTrue(services.change_role(self.admin.id, self.ops.id, FINANCE_EMPLOYEE))
        self.assertEqual(employee.get("/staff/operations/").status_code, 403)
        self.assertEqual(employee.get("/staff/finance/").status_code, 200)
        self.assertEqual(roles_of(self.ops), [FINANCE_EMPLOYEE])
        audit = audits("ROLE_CHANGE")[-1]
        self.assertIn(OPERATIONS_MANAGER, audit["OLD_VALUES"])
        self.assertIn(FINANCE_EMPLOYEE, audit["NEW_VALUES"])
        self.assertFalse(services.change_role(self.admin.id, self.ops.id, FINANCE_EMPLOYEE))  # unchanged

    def test_promotion_and_demotion_keep_is_staff_in_step(self):
        services.change_role(self.admin.id, self.ops.id, ADMINISTRATOR)
        self.assertTrue(User.objects.get(pk=self.ops.pk).is_staff)
        services.change_role(self.admin.id, self.ops.id, OPERATIONS_MANAGER)
        self.assertFalse(User.objects.get(pk=self.ops.pk).is_staff)

    def test_customers_have_no_role_and_roles_are_only_the_three_groups(self):
        self.assert_refused("not_employee", lambda: services.change_role(self.admin.id, self.maya.id, FINANCE_EMPLOYEE))
        self.assertEqual(roles_of(self.maya), [])
        with self.assertRaises(services.ValidationFailed):
            services.change_role(self.admin.id, self.ops.id, "Reservation Agent")


class LastAdminTests(UserManagementTestCase):
    def test_the_only_administrator_cannot_deactivate_or_demote_themselves(self):
        self.assert_refused("last_admin", lambda: services.set_active(self.admin.id, self.admin.id, False))
        self.assert_refused("last_admin", lambda: services.change_role(self.admin.id, self.admin.id, FINANCE_EMPLOYEE))
        self.assertTrue(User.objects.get(pk=self.admin.pk).is_active)
        self.assertEqual(roles_of(self.admin), [ADMINISTRATOR])

    def test_with_two_administrators_one_can_be_removed_but_not_by_themselves(self):
        boss = self.provision("boss", ADMINISTRATOR)
        self.assert_refused("self_change", lambda: services.set_active(self.admin.id, self.admin.id, False))
        self.assertTrue(services.set_active(boss.id, self.admin.id, False))
        # The deactivated administrator can no longer manage accounts.
        self.assert_refused("not_allowed", lambda: services.set_active(self.admin.id, boss.id, False))
        self.assertEqual(fetch_value(
            "SELECT COUNT(*) FROM GSC_USER u JOIN GSC_USER_groups ug ON ug.user_id = u.id "
            "JOIN auth_group g ON g.id = ug.group_id WHERE g.name = 'Administrator' AND u.is_active = 1"), 1)


class LastAdminConcurrencyTests(UserManagementTestCase):
    """Two administrators acting on independent MySQL connections (docs/04 O5, docs/05 T5)."""

    def setUp(self):
        super().setUp()
        self.boss = self.provision("boss", ADMINISTRATOR)

    def active_admins(self) -> int:
        return User.objects.filter(groups__name=ADMINISTRATOR, is_active=True).count()

    def test_a_change_waits_for_the_admin_row_locks_then_rechecks(self):
        """Transaction A holds the administrators' rows (as set_active does) and deactivates
        boss. Boss's own attempt to deactivate admin waits, then finds boss inactive."""
        inside, release = threading.Event(), threading.Event()

        def holder():
            with transaction.atomic():
                list(User.objects.select_for_update().filter(id__in=[self.admin.id, self.boss.id]).order_by("id"))
                inside.set()
                release.wait(5)
                User.objects.filter(pk=self.boss.pk).update(is_active=False)

        outcome = []

        def boss_acts():
            try:
                services.set_active(self.boss.id, self.admin.id, False)
                outcome.append("changed")
            except BusinessRuleViolation as exc:
                outcome.append(exc.code)

        a = in_thread(holder)
        self.assertTrue(inside.wait(5))
        b = in_thread(boss_acts)
        b[0].join(0.5)
        self.assertTrue(b[0].is_alive(), "the second change should wait for the administrators' row locks")
        release.set()
        for thread, _ in (a, b):
            thread.join(15)
        self.assertEqual(a[1] + b[1], [])
        self.assertEqual(outcome, ["not_allowed"])
        self.assertEqual(self.active_admins(), 1)

    def test_two_administrators_deactivate_each_other_at_once_exactly_one_succeeds(self):
        start = threading.Barrier(2, timeout=5)
        outcomes = []

        def attempt(actor, target):
            def run():
                start.wait()
                try:
                    services.set_active(actor.id, target.id, False)
                    outcomes.append("changed")
                except BusinessRuleViolation as exc:
                    outcomes.append(exc.code)
            return run

        threads = [in_thread(attempt(self.admin, self.boss)), in_thread(attempt(self.boss, self.admin))]
        for thread, _ in threads:
            thread.join(20)
        self.assertEqual([e for _, errors in threads for e in errors], [])
        self.assertEqual(sorted(outcomes), ["changed", "not_allowed"])
        self.assertEqual(self.active_admins(), 1)


class PageTests(UserManagementTestCase):
    ADD = "/staff/admin/users/add/"

    def detail(self, user):
        return f"/staff/admin/users/{user.id}/"

    def test_add_staff_member(self):
        self.assertContains(self.client.get(self.ADD), "Add staff member")
        response = self.client.post(self.ADD, {"username": "dana", "email": "Dana@Example.test",
                                               "first_name": "Dana", "last_name": "Reyes", "role": FINANCE_EMPLOYEE})
        dana = User.objects.get(username="dana")
        self.assertRedirects(response, self.detail(dana), fetch_redirect_response=False)
        page = self.client.get(self.detail(dana))
        self.assertContains(page, "A setup link was emailed to dana@example.test.")
        self.assertContains(page, "Setup pending")
        self.assertContains(page, "STAFF_CREATE")
        self.assertEqual(dana.email, "dana@example.test")

    def test_add_form_errors(self):
        base = {"email": "new@example.test", "first_name": "N", "last_name": "N", "role": FINANCE_EMPLOYEE}
        self.assertContains(self.client.post(self.ADD, {**base, "username": "dana@x"}), "cannot contain")
        self.assertContains(self.client.post(self.ADD, {**base, "username": "OPS"}), "already exists")
        self.assertContains(self.client.post(self.ADD, {**base, "username": "dana", "email": "OPS@example.test"}),
                            "already exists")
        self.assertContains(self.client.post(self.ADD, {**base, "username": "dana", "role": "Reservation Agent"}),
                            "Select a valid choice")
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(len(mail.outbox), 0)

    def test_manage_buttons(self):
        ops_page = self.client.get(self.detail(self.ops))
        self.assertContains(ops_page, "Deactivate account")
        self.assertContains(ops_page, "Change role")
        maya_page = self.client.get(self.detail(self.maya))
        self.assertContains(maya_page, "Deactivate account")
        self.assertNotContains(maya_page, "Change role")
        own = self.client.get(self.detail(self.admin))
        self.assertContains(own, "This is your own account")
        self.assertNotContains(own, "Deactivate account")
        self.assertNotContains(own, "pbkdf2")
        self.assertEqual(self.client.get("/staff/admin/users/99999/").status_code, 404)

    def test_actions_by_post(self):
        status, role = f"{self.detail(self.ops)}status/", f"{self.detail(self.ops)}role/"
        self.assertEqual(self.client.get(status).status_code, 405)  # POST only
        self.client.post(role, {"role": FINANCE_EMPLOYEE})
        self.assertEqual(roles_of(self.ops), [FINANCE_EMPLOYEE])
        response = self.client.post(status, {"active": "0"})
        self.assertRedirects(response, self.detail(self.ops), fetch_redirect_response=False)
        self.assertFalse(User.objects.get(pk=self.ops.pk).is_active)
        self.client.post(status, {"active": "1"})
        self.assertTrue(User.objects.get(pk=self.ops.pk).is_active)

        refused = self.client.post(f"{self.detail(self.admin)}status/", {"active": "0"}, follow=True)
        self.assertContains(refused, "last active administrator")
        self.assertTrue(User.objects.get(pk=self.admin.pk).is_active)
        refused = self.client.post(f"{self.detail(self.maya)}role/", {"role": FINANCE_EMPLOYEE}, follow=True)
        self.assertContains(refused, "Customers don&#x27;t have staff roles.")

    def test_non_administrators_and_guests_cannot_manage(self):
        urls = (self.ADD, self.detail(self.maya))
        posts = ((f"{self.detail(self.maya)}status/", {"active": "0"}),
                 (f"{self.detail(self.ops)}role/", {"role": ADMINISTRATOR}),
                 (self.ADD, {"username": "x", "email": "x@example.test", "first_name": "x", "last_name": "x",
                             "role": ADMINISTRATOR}))
        for user in (self.ops, self.finance, self.maya):
            self.client.force_login(user)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 403)
            for url, data in posts:
                self.assertEqual(self.client.post(url, data).status_code, 403)
        self.client.logout()
        for url, data in posts:
            self.assertIn("/accounts/login/", self.client.post(url, data)["Location"])
        self.assertTrue(User.objects.get(pk=self.maya.pk).is_active)
        self.assertEqual(roles_of(self.ops), [OPERATIONS_MANAGER])
        self.assertFalse(User.objects.filter(username="x").exists())

    def test_csrf_token_is_required(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.admin)
        self.assertEqual(browser.post(f"{self.detail(self.maya)}status/", {"active": "0"}).status_code, 403)
        self.assertTrue(User.objects.get(pk=self.maya.pk).is_active)
