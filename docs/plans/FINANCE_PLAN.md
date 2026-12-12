# Finance workspace and financial analytics — working plan (FIN-01, FIN-02, Q5–Q6, ANA-02 financial part)

Owner: Crosve Lucero. Working reference only; the roadmap (`docs/06_IMPLEMENTATION_ROADMAP.md`) stays the status list. Spec sources: docs/01 B7–B8, docs/03 F1, F5, F7, F8, docs/04 O1–O2 (Q5, Q6), O8.

**Design decisions**
- No new tables. The ledger is `GSC_PAYMENT` (append-only for `care_app`); balances come from `GSC_V_GROUP_BALANCE`. "Recorded by" and "Online/Offline" come from each payment's `PAYMENT_RECORD` audit row (`NEW_VALUES->'$.payment_id'`); seed payments have none and show "—".
- Pages live in the `payments` app (`payments/finance_*.py`), mounted at `/staff/finance/`, URL namespace `finance` (the names `core/navigation.py` already uses).
- Guards: every finance page needs `view_payments` (Finance Employee, Administrator); reservation pages also `view_reservations`; analytics `view_financial_reports`; offline payment `record_offline_payment`. Operations and customers get 403.
- Data minimization (docs/03 F1): finance sees the bill, paid/balance, the ledger, the account owner's name and email, and travelers' names and rooms. No date of birth, address, phone, nationality or passport-like data.
- Cash collected is receipts, not profit or recognized revenue (docs/03 F5, F8).

Check items off as they are done. Stop at each checkpoint so the work can be reviewed and committed.

## Phase F1 — Finance dashboard, reservations, outstanding balances (FIN-01 part 1)

- [x] **Step 1.** `payments/finance_queries.py`: dashboard figures (cash collected, this month, payment count, upcoming outstanding, unpaid/partial/fully paid/invalid counts, historical unpaid), recent payments, reservation search (reference, cruise, owner name/email/username, payment status or canceled), one reservation's bill, travelers and payments with "recorded by", outstanding balances (upcoming, plus balances left after boarding, flagged).
- [x] **Step 2.** `payments/finance_views.py` + `payments/finance_urls.py` (`/staff/finance/`): dashboard, reservations list, reservation detail, outstanding balances. Register in `config/urls.py`. Navigation: finance sub-pages keep their menu item highlighted; the admin's "Finance" item stays highlighted on every finance page.
- [x] **Step 3.** Templates `templates/finance/*.html` (staff layout, docs/07 classes).
- [x] **Step 4.** Tests `payments/test_finance_pages.py` (15 tests; full suite 392 OK on MySQL 8.4, 2026-12-12): figures on the seed and after new bookings/payments, search and filters, detail shows the bill and ledger without personal data, after-boarding balances flagged, guards (finance and admin 200, operations and customers 403, guests to sign in), finance lands on its dashboard after login.

**→ Checkpoint: review and commit.**

## Phase F2 — Payment ledger (FIN-01 part 2)

- [x] **Step 5.** `/staff/finance/payments/` (`finance:payments`): every payment, newest first; filters date range (UTC, inclusive), method, cruise, reference, channel; count and total over all matches; pages of 25; recorded by / online-offline column.
- [x] **Step 6.** CSV export of the filtered ledger (same query, same guard; no request keys or personal data beyond the owner's name).
- [x] **Step 7.** Tests `payments/test_finance_ledger.py` (11 tests): filters, totals over all pages, CSV content and headers, CSV formula injection neutralized, guards.

**→ Checkpoint: review and commit.**

## Phase F3 — Offline payment recording (FIN-02)

- [x] **Step 8.** Move the session request-key helpers out of `payments/views.py` into a shared module so customer and staff forms use the same lifecycle.
- [x] **Step 9.** `/staff/finance/reservations/<trip>/<group>/record-payment/` (`record_offline_payment`): any of the five methods, same `record_payment` service and procedure, request key in session and form, Post/Redirect/Get back to the reservation with the new payment highlighted. "Record payment" button on the finance reservation detail when a balance is due.
- [x] **Step 10.** Tests `payments/test_finance_record.py` (13 tests): cash/check/wire recorded with OFFLINE audit and "recorded by", replay and conflict, overpay refused, after boarding refused, operations and customers 403, no edit/delete/refund paths exist.

**→ Checkpoint: review and commit.**

## Phase F4 — Financial analytics: Q5, Q6 and charts (ANA-01 Q5–Q6, ANA-02 financial part)

- [x] **Step 11.** `database/05_analytics_queries.sql` (shared file; Q1–Q4 sections left for teammates): Q5 (WITH/CTE group billing and balance, docs/04 O2, with an optional cruise filter), Q6 (top five cruises by cash collected), monthly cash collected, payment status distribution. Each block named so the page runs exactly the SQL it shows.
- [x] **Step 12.** `/staff/finance/analytics/` (`finance:analytics`, `view_financial_reports`): business question, inputs, actual result table with readable aliases, the SQL text in a `.code` panel, and bar charts (`.barrow` / `.bar`): monthly cash, payment status, Q6 cash by cruise. Note that cash collected is not profit.
- [x] **Step 13.** Tests `payments/test_finance_analytics.py` (14 tests; full suite 430 OK on MySQL 8.4, 2026-12-12): Q5 equals `GSC_V_GROUP_BALANCE` row for row, Q6 includes zero-payment published cruises and breaks ties by trip id, chart totals match the ledger, SQL shown equals SQL run, guards.
- [ ] **Open question:** the seed has one cruise and one reservation, so Q6 and the monthly chart are nearly empty. Agree with the team on one shared, clearly labelled analytics fixture (Q2 also needs completed cruises) rather than each member adding their own.

**→ Checkpoint: review and commit.**

## Phase F5 — Docs

- [ ] **Step 14.** Roadmap FIN-01, FIN-02 status lines (and the Q5–Q6 part of ANA-01/ANA-02) with actual test counts; README page table, requirements table and code map.

**→ Checkpoint: commit.**
