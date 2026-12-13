# Admin workspace — working plan (ADM-01, ADM-03, AUTH-02 last-admin protection)

Owner: Crosve Lucero. Working reference only; the roadmap (`docs/06_IMPLEMENTATION_ROADMAP.md`) stays the status list. Spec sources: docs/01 B3, B8; docs/03 F1, F7; docs/02 D4; docs/05 T4; docs/04 O5.

**Decisions (agreed 2026-12-12)**
- Legacy ownership linking is left out and documented: the dataset has no unlinked legacy rows.
- New staff get an emailed one-time setup link (unusable password until then; reuses the password-reset token and page). The admin never sees a password.
- Admins can't deactivate or change the role of their own account here. The last-active-admin rule applies to everyone, including under concurrency.

**Fixed rules**
- Exactly three groups; each employee in exactly one; customers in none; account type never changes.
- Admin provisions staff, activates/deactivates any account, changes a staff member's role. No deletion (deactivate instead). No per-user permissions. Password hash never shown.
- Every change audited in the same transaction; role and status changes take effect on the user's next request.
- Audit log: Administrator only, read-only, searchable, paginated, values escaped.

Structure: app `administration` (no models) at `/staff/admin/`, namespace `administration` (names already in `core/navigation.py`). Reads in `administration/queries.py`; all account writes in `accounts/services.py`.

## Phase A1 — Admin dashboard and user list

- [x] **Step 1.** `administration` app (`apps.py`, `urls.py`, `views.py`, `queries.py`), registered in settings and `config/urls.py`.
- [x] **Step 2.** Dashboard `/staff/admin/`: account counts (customers, staff by role, inactive), consolidated operations figures (`cruises/staff_queries`) and finance figures (`payments/finance_queries`), latest audit entries, quick links. Admins land here after login.
- [x] **Step 3.** User list `/staff/admin/users/` (`manage_users`): search username/email/name (LIKE wildcards literal), filters account type, role, active; pages of 25; never selects the password column.
- [x] **Step 4.** Tests `administration/test_dashboard_users.py` (9 tests; full suite 439 OK on MySQL 8.4, 2026-12-12).

**→ Checkpoint: review and commit.**

## Phase A2 — Provision, activate/deactivate, change role (ADM-01, AUTH-02)

- [x] **Step 5.** Services in `accounts/services.py`: `provision_staff`, `set_active`, `change_role`; shared admin lock (active Administrator rows `FOR UPDATE` in id order) refusing a change that leaves no active admin; self-change refused; audit `STAFF_CREATE`, `USER_ACTIVATE`, `USER_DEACTIVATE`, `ROLE_CHANGE`. `send_account_setup_email` in `accounts/emails.py`.
- [x] **Step 6.** Pages: add staff form; user detail with Activate/Deactivate, Change role (staff only), Resend setup link; POST only; confirmation on deactivate.
- [x] **Step 7.** Tests `administration/test_user_management.py`, including two admins deactivating each other at the same moment (exactly one succeeds).

**→ Checkpoint: review and commit.**

## Phase A3 — Audit log (ADM-03)

- [x] **Step 8.** `/staff/admin/audit/` list (filters actor, action, entity type, entity key exact or prefix, UTC dates; newest first; pages of 25) and `/staff/admin/audit/<id>/` detail with old/new JSON escaped, linked entity pages. No write routes.
- [x] **Step 9.** Tests `administration/test_audit_log.py` (13 tests; full suite 471 OK on MySQL 8.4, 2026-12-12).

**→ Checkpoint: review and commit.**

## Phase A4 — Docs

- [ ] **Step 10.** Roadmap ADM-01, ADM-03, AUTH-02 with test counts; docs/03 F7 note on legacy linking; README pages, requirements and code map.

**→ Checkpoint: commit.**
