"""Account types, employee groups and the group -> permission matrix.

Single source of truth for roles (docs/01 B3, B8; docs/03 F1). Used by the user model,
the demo-account command and, later, the route guards (AUTH-04). Never infer a role from
``is_staff``; check group membership or these permissions.
"""

ACCOUNT_CUSTOMER = "CUSTOMER"
ACCOUNT_EMPLOYEE = "EMPLOYEE"

ADMINISTRATOR = "Administrator"
OPERATIONS_MANAGER = "Operations Manager"
FINANCE_EMPLOYEE = "Finance Employee"

# Exactly these three groups exist. Each employee has exactly one; customers have none.
EMPLOYEE_GROUPS = (ADMINISTRATOR, OPERATIONS_MANAGER, FINANCE_EMPLOYEE)

# Action permissions, declared on the user model's Meta so Django migrations create them.
CUSTOM_PERMISSIONS = (
    ("manage_users", "Can provision staff and manage account status and roles"),
    ("manage_standard_prices", "Can edit the standard stateroom rate matrix"),
    ("view_standard_prices", "Can view the standard stateroom rate matrix"),
    ("manage_trips", "Can create and edit draft trips, itineraries and fares"),
    ("publish_trip", "Can publish, close, complete or cancel trips"),
    ("manage_ports_catalog", "Can manage ports and permitted catalog metadata"),
    ("view_reservations", "Can view reservations for work purposes"),
    ("view_manifest", "Can view passenger manifests"),
    ("record_offline_payment", "Can record offline payments"),
    ("view_payments", "Can view the payment ledger and balances"),
    ("view_financial_reports", "Can view financial reports (Q5-Q6)"),
    ("view_operational_reports", "Can view operational reports (Q1-Q4)"),
    ("view_audit_log", "Can view the audit log"),
)

ALL_PERMISSION_CODENAMES = tuple(codename for codename, _ in CUSTOM_PERMISSIONS)

# docs/03 F1 capability matrix. Administrator gets every work function, but still cannot
# bypass domain rules; customers get no permissions (ownership checks cover their data).
GROUP_PERMISSIONS = {
    ADMINISTRATOR: ALL_PERMISSION_CODENAMES,
    OPERATIONS_MANAGER: (
        "view_standard_prices",
        "manage_trips",
        "publish_trip",
        "manage_ports_catalog",
        "view_reservations",
        "view_manifest",
        "view_operational_reports",
    ),
    FINANCE_EMPLOYEE: (
        "view_reservations",
        "record_offline_payment",
        "view_payments",
        "view_financial_reports",
    ),
}
