# Payments section — working plan (PAY-01, PAY-02)

Owner: Crosve Lucero. Working reference only; the roadmap (`docs/06_IMPLEMENTATION_ROADMAP.md`) stays the status list. Spec sources: docs/01 B7, docs/03 F5, docs/04 O5–O6.

**Locking decision (2026-12-12):** payments lock the trip row, then the group row, like every other reservation writer. The group lock alone would be enough for payment correctness; docs/04 O5 records this as the alternative.

Check items off as they are done. Stop at each checkpoint so the work can be reviewed and committed.

## Phase 1 — Payment procedure (database)

- [x] **Step 1. `GSC_SP_RECORD_PAYMENT`** in a new "Payments" section of `database/04_stored_procedures.sql`. Inputs: actor ID, trip ID, group number, amount, method, request key.
  1. Check the inputs: the request key is a well-formed UUID; the method is one of CREDIT_CARD, DEBIT_CARD, CASH, CHECK, WIRE.
  2. Lock the trip row, then the group row (`FOR UPDATE`). A missing reservation and someone else's reservation give the same "not found" error.
  3. Check who is paying:
     - Customer: active, verified email, owns the reservation, pays by credit or debit card.
     - Employee: active, in the Finance or Admin group; any of the five methods.
     - Anyone else (including Operations) is rejected.
  4. Repeat request (key already in `GSC_PAYMENT`): same reservation, amount and method returns the original receipt and inserts nothing; anything different is a conflict. Runs before the deadline check, because a repeat may return its receipt even after boarding (docs/01 B7).
  5. The reservation can still be paid: not cancelled, trip OPEN or CLOSED, boarding not started.
  6. Amount against the balance from `GSC_V_GROUP_BALANCE`:
     - Bill can't be calculated (bad data): reject.
     - Amount > 0, at most two decimal places, no more than the outstanding balance.
     - Catch: a `DECIMAL(10,2)` parameter silently rounds 10.005 to 10.01, so the parameter is `DECIMAL(65,30)` with an explicit two-decimals check.
     - Text parameters declare `utf8mb4_0900_as_cs` (the tables' collation); otherwise comparing with `REQUEST_KEY` fails with MySQL 1267.
  7. Insert the payment (auto-increment ID), then a `PAYMENT_RECORD` audit row with amount, method, and balance before and after.
  8. Return the receipt.
- [x] **Step 2. Migration `0008_payment_procedure.py`** (0004 pattern). Run `migrate`; the existing every-routine-is-`SQL SECURITY INVOKER` test must still pass.

## Phase 2 — Payment service and customer pages (PAY-01)

- [x] **Step 3.** `payments` app, URL namespace `payments`; add to `INSTALLED_APPS` and `config/urls.py`.
- [x] **Step 4.** `payments/services.py` `record_payment(...)`: calls the procedure inside `run_transaction`. Same key arriving at the same moment on different reservations: the unique index rejects one with a duplicate-key error; retry once in a new transaction so the procedure returns the receipt or a clean conflict. Move the payment method labels (duplicated in `bookings/views.py` and `bookings/reservation_views.py`) here and import them in both places.
- [x] **Step 5.** Pay form: amount (0.01 or more, two decimals), method (only that role's choices), hidden request key.
- [x] **Step 6.** Pay page `/my/reservations/<trip>/<group>/pay/` (`payments:pay`), verified owner only.
  - Page load: outstanding balance, note that no real money is charged, new UUID in the hidden field.
  - Submit success: redirect to the receipt (refresh can't pay again).
  - Submit rejected: show the error, keep the same request key in the form.
  - Submit button disabled after the first click. The reservation page's "Make payment" button appears automatically once this page exists.
- [x] **Step 7.** Receipt page `/my/payments/<payment_id>/`, owner only.
- [x] **Step 8.** Templates `payments/pay.html`, `payments/receipt.html`: customer layout, docs/07 CSS classes.

## Phase 3 — Tests (PAY-01)

- [x] **Step 8b. Request key held in the session** (`payments/views.py`). One pending key per reservation, so reloading the pay page keeps it: "Pay, connection drops, reload, Pay" stays a retry. If the pending key has already paid, the pay page redirects to that receipt ("your payment went through"). Viewing the receipt retires the key; the next payment gets a new one.
- [x] **Step 9. Rule tests** (`payments/test_procedure.py`, 17 tests).
  - Success writes the payment and its audit row.
  - Same key repeated: same payment ID, one row saved.
  - Same key with a different amount, method or reservation: rejected.
  - Refused: overpaying; zero or negative amount; three decimal places; a customer choosing cash; another customer's reservation; unverified or inactive customer; cancelled reservation; paying after boarding; a bill that can't be calculated.
  - A repeat after boarding still returns its receipt.
  - Finance can record a cash payment; Operations is refused.
- [x] **Step 10. Two-connection tests** (`payments/test_concurrency.py`, 6 tests; separate connections, like `bookings/test_booking.py`).
  - Overpayment race: two payments of 60% of the balance each; exactly one succeeds.
  - Cancel vs. pay, both orders: paying first makes the cancel fail; cancelling first makes the payment fail.
  - Same key at the same moment: one row saved, both requests get the same receipt.
  - A payment waits while another transaction holds the trip lock.
  - Same new key on a different reservation at the same moment: the unique index plus the service's one retry give a clean conflict.
- [x] **Step 11. Page tests** (`payments/test_pages.py`, 14 tests). Guests redirected to sign in, staff 403, another customer 404; CSRF token required; after paying you land on the receipt and refreshing doesn't pay again; reload keeps the key; lost response then reload shows the receipt.

Full suite after Phase 3: 368 tests OK on MySQL 8.4 (2026-12-12).

**→ Checkpoint: review and commit.**

## Phase 4 — Payment history (PAY-02)

- [x] **Step 12.** `/my/payments/` (`payments:history`): the signed-in customer's payments across all their reservations (date, reference, method, amount, payment ID; links to receipt and reservation), filter by reservation and date, totals. The query is always limited to the signed-in customer's reservations. The "Payment history" menu item and the dashboard's "All payments" link start working automatically.
- [x] **Step 13.** Tests (`payments/test_history.py`, 9 tests): own payments only, filters, empty state, pages of 25, guards.

Full suite after Phase 4: 377 tests OK on MySQL 8.4 (2026-12-12).

## Phase 5 — Docs

- [x] **Step 14.**
  - Roadmap PAY-01 and PAY-02 status lines with actual test counts.
  - README page table and assignment-requirements table (transactions, concurrency, stored procedures).
  - Two-terminal MySQL demo in the README: overpayment race, cancel vs. pay, repeated request.

**→ Checkpoint: commit.**

## After this

FIN-02 (offline payments): Finance and Admin call the same `record_payment` with cash, check or wire allowed. The rules and locking are already in the procedure; only the form and permission tests are new.
