"""Admin dashboard and user list (roadmap ADM-01 part 1; docs/03 F7).

Seed accounts: maya (customer), ops, finance, admin (one per employee group).
"""

from django.contrib.auth import get_user_model

from accounts.guards import home_url_for
from accounts.roles import ACCOUNT_CUSTOMER
from cruises.tests import SeededTestCase

from .queries import USER_PAGE_SIZE

User = get_user_model()
DASHBOARD = "/staff/admin/"
USERS = "/staff/admin/users/"


class AdminTestCase(SeededTestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.get(username="admin")
        self.ops = User.objects.get(username="ops")
        self.finance = User.objects.get(username="finance")
        self.maya = User.objects.get(username="maya")
        self.client.force_login(self.admin)


class DashboardTests(AdminTestCase):
    def test_admins_land_on_their_dashboard(self):
        self.assertEqual(home_url_for(self.admin), DASHBOARD)

    def test_accounts_operations_and_finance_figures(self):
        page = self.client.get(DASHBOARD)
        self.assertContains(page, "Admin dashboard")
        accounts = page.context["accounts"]
        self.assertEqual((accounts["customers"], accounts["staff"], accounts["inactive"]), (1, 3, 0))
        self.assertEqual(accounts["roles"], {"Administrator": 1, "Operations Manager": 1, "Finance Employee": 1})
        self.assertEqual(page.context["sailings"], 1)
        self.assertEqual(page.context["reservations"], 1)
        self.assertContains(page, "$500.00")  # cash collected
        self.assertContains(page, "$1,960.00")  # outstanding
        self.assertContains(page, "Initial data loaded")  # recent activity, in plain words
        self.assertContains(page, "system")

        User.objects.filter(pk=self.maya.pk).update(is_active=False)
        accounts = self.client.get(DASHBOARD).context["accounts"]
        self.assertEqual((accounts["customers"], accounts["inactive"]), (0, 1))

    def test_quick_links_and_menu(self):
        page = self.client.get(DASHBOARD)
        self.assertContains(page, f'href="{USERS}"')
        self.assertContains(page, 'href="/staff/finance/"')
        self.assertNotContains(page, 'href="/cruises/"')  # no public links for staff

    def test_ship_and_facilities_opens_the_catalog_pages(self):
        menu = '<a class="nav active" href="/staff/catalogs/" aria-current="page">Ship / facilities</a>'
        self.assertContains(self.client.get(DASHBOARD), 'href="/staff/catalogs/">Ship / facilities</a>')
        for url in ("/staff/catalogs/", "/staff/catalogs/?tab=dining", "/staff/catalogs/activities/1/edit/"):
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200, url)
            self.assertContains(page, menu, html=True)


class UserListTests(AdminTestCase):
    def usernames(self, params=None) -> list[str]:
        return [u["USERNAME"] for u in self.client.get(USERS, params or {}).context["page"]]

    def test_lists_every_account_employees_first_without_password_hashes(self):
        page = self.client.get(USERS)
        self.assertEqual([u["USERNAME"] for u in page.context["page"]], ["admin", "finance", "ops", "maya"])
        roles = {u["USERNAME"]: u["ROLE"] for u in page.context["page"]}
        self.assertEqual(roles, {"admin": "Administrator", "finance": "Finance Employee",
                                 "ops": "Operations Manager", "maya": None})
        self.assertContains(page, "maya.chen@gmail.com")
        self.assertNotContains(page, "pbkdf2")
        self.assertNotIn("password", {k.lower() for k in page.context["page"][0]})

    def test_search_and_filters(self):
        self.assertEqual(self.usernames({"q": "fin"}), ["finance"])
        self.assertEqual(self.usernames({"q": "maya.chen@gmail"}), ["maya"])
        self.assertEqual(self.usernames({"q": "Taylor Brooks"}), ["finance"])  # first + last name
        self.assertEqual(self.usernames({"q": "%"}), [])  # LIKE wildcards are literal
        self.assertEqual(self.usernames({"type": "CUSTOMER"}), ["maya"])
        self.assertEqual(self.usernames({"role": "Operations Manager"}), ["ops"])
        User.objects.filter(pk=self.maya.pk).update(is_active=False)
        self.assertEqual(self.usernames({"status": "inactive"}), ["maya"])
        self.assertNotIn("maya", self.usernames({"status": "active"}))
        self.assertEqual(len(self.usernames({"role": "Nonsense"})), 4)  # unknown filter ignored

    def test_pages_of_25(self):
        for n in range(USER_PAGE_SIZE):
            User.objects.create_user(f"guest{n:02d}", f"guest{n:02d}@example.test", None,
                                     account_type=ACCOUNT_CUSTOMER)
        first = self.client.get(USERS)
        self.assertEqual(len(first.context["page"]), USER_PAGE_SIZE)
        self.assertContains(first, "Page 1 of 2")
        self.assertEqual(len(self.usernames({"page": 2})), 4)

    def test_names_are_escaped(self):
        User.objects.filter(pk=self.maya.pk).update(first_name="<script>alert(1)</script>")
        page = self.client.get(USERS)
        self.assertNotContains(page, "<script>alert(1)</script>")
        self.assertContains(page, "&lt;script&gt;alert(1)&lt;/script&gt;")


class AccessTests(AdminTestCase):
    def test_only_administrators(self):
        for user in (self.ops, self.finance, self.maya):
            self.client.force_login(user)
            for url in (DASHBOARD, USERS):
                self.assertEqual(self.client.get(url).status_code, 403, (user.username, url))
        self.client.logout()
        for url in (DASHBOARD, USERS):
            self.assertIn("/accounts/login/?next=", self.client.get(url)["Location"])

    def test_inactive_admin_is_signed_out(self):
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        response = self.client.get(DASHBOARD)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])
