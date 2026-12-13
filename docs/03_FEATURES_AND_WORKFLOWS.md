# 03 — Features and workflows

User interface and authorization contract. IDs F1–F8. Business invariants [01](01_PROJECT_SPECIFICATION.md); schema [02](02_DATABASE_DESIGN.md); SQL/transactions [04](04_DATABASE_OPERATIONS.md). Mockup is illustrative and may omit backend-only behavior.

## F1. Authentication, roles and navigation

One Django project; separate public, customer and employee layouts. Guest = unauthenticated. Staff login routes directly to assigned work dashboard. Customer login routes to dashboard or authorized intended customer page; no staff role selector in production. Customer public browsing allowed; employee sidebar contains only staff workspace and account/logout. No Public Website, Explore Cruises, customer wizard or personal traveler links for ANY employee including administrator. No Reservation Agent; no staff-assisted booking. Direct URLs and endpoints check role/ownership; unauthenticated redirect to login or 401 JSON, wrong role 403, inaccessible object 404 preferred to avoid enumeration. Admin powers do not bypass lifecycle constraints.

| Capability | Guest | Customer | Admin | Operations | Finance |
|---|:---:|:---:|:---:|:---:|:---:|
| Public website/cruise discovery | ✓ | ✓ | — | — | — |
| Self-register customer | ✓ | — | — | — | — |
| Account settings/reset | reset | own | own | own | own |
| Traveler profiles CRUD | — | own | — | — | — |
| Create/edit/cancel reservation | — | own, rules | — | — | — |
| View reservations | — | own | all | operational | payment-related |
| Buy eligible packages | — | own | — | — | — |
| Simulated customer payment | — | own | — | — | — |
| Offline payments | — | — | ✓ | — | ✓ |
| Payment ledger/balances | — | own | all | clearance only | all |
| Manifest | — | — | ✓ | ✓ | — |
| Manage employee accounts / roles | — | — | ✓ | — | — |
| Activate/deactivate customers | — | — | ✓ | — | — |
| Verified legacy ownership linking | — | — | ✓ | — | — |
| Standard rates view | — | — | ✓ | ✓ | — |
| Standard rates edit | — | — | ✓ | — | — |
| Draft trip/itinerary/rates CRUD, publish/status | — | — | ✓ | ✓ | — |
| Port/catalog permitted CRUD | — | — | ✓ | ✓ | — |
| Operational reports Q1–Q4 | — | — | ✓ | ✓ | — |
| Financial reports Q5–Q6 | — | — | ✓ | — | ✓ |
| Full audit history | — | — | ✓ | — | — |

Authorization: Django groups `Administrator`, `Operations Manager`, `Finance Employee`, permissions named by action (e.g. manage_standard_prices, publish_trip, view_manifest, record_offline_payment, view_financial_reports). Each employee exactly one group; customers none. Staff views of reservation details are data-minimized; Ops gets reference, trip, members/rooms/packages, payment clearance status only (not full dollar amounts or ledger); Finance sees group bill, paid/balance, method/date ledger, minimal traveler identity as needed, not full passport-like profile/manifest. Admin all authorized work data, not customer mutation. Bootstrap first admin securely, prevent disabling last active admin. Account updates, role assignment, ownership linking audited. Registration never accepts staff role via input.

## F2. Public pages

| Page / route (suggested) | Content / actions |
|---|---|
| `/` Home | CARE intro, featured open future sailings, links to discovery and sign-in/register. |
| `/cruises/` | Search/filter by B4 fields, sort departure/price, available room count and minimum matching fare. |
| `/cruises/<trip_id>/` | Trip name, nights, first/last ports, cruise photo when set, itinerary with arrival/departure, available types/sides/prices, Book CTA. Sold out/closed not bookable. |
| `/ports/` | Port, city/state/country/address, airport, parking. |
| `/staterooms/` | Types with their photo when set, size/beds/baths/balconies, floor and side, price ranking. |
| `/onboard/dining/` | Restaurants, floors, hours, meals and specialty package coverage. |
| `/onboard/activities/` | Activity types and floor units, minimum ages, included/informational. |
| `/onboard/packages/` | Fixed prices/basis/minimum ages; full-trip rule; specialty restaurants. |
| `/onboard/decks/` | Deck 1–11, combined room/activity/restaurant directory. |
| `/accounts/register/` | Username (no `@`), name, email, password + confirmation, server forces CUSTOMER; duplicate email/username errors. |
| `/accounts/login/` | Username or email plus password (one backend, 02 D4), generic invalid error, safe next URL. |
| `/accounts/password-reset/` | Generic acknowledgment, expiring one-time reset link, confirm and login. Email verification via dev mail backend/local testing. |

Guest Book redirects to login with safe intended cruise; no guest booking. Never expose staff/draft data in public search or detail. Show actual source data, not hardcoded marketing rates. Use filter state in URL, pagination and clear/reset. Empty states and field errors. Date labels differentiate boarding/sail/dock/disembark.

## F3. Customer dashboard and traveler directory

Sidebar: Dashboard, Explore Cruises, My Travelers, My Reservations, Payment History, Account Settings, Logout. Public catalogs may appear under Explore. Dashboard: greeting, upcoming reservations, status and balance, next sailing, quick links, saved traveler count, recent payments; current user's records only. No bookings: CTA to explore. Reservation list includes upcoming/historical/canceled with filter/search; group reference derived from composite key, dates, status, clearance, total/paid/balance. Payment History aggregates user's owned groups only (not other customers). Account settings name/email/password, verification if changed; never allow changing account type or role.

Traveler directory: list own passenger profiles with name, DOB/derived age, contact; add, edit, delete unreferenced. Form original required fields FIRST_NAME, LAST_NAME, DOB, GENDER, NATIONALITY, STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY_CODE; middle name/email/phone optional. ISO two-letter uppercase, DOB valid <= today and original bounds, phone/email conditional checks. Saved traveler may be reused on future trips. Owner may be nontraveler. DOB immutable with retained membership, no delete referenced rows. Do not use email as profile uniqueness. Inline Add Traveler in wizard returns to same step. Data validation on both backend and UI.

## F4. Booking wizard, reservation detail and cancellation

| Step | UI / behavior | Validation and persistence |
|---|---|---|
| 1 Travelers | Select own profiles, add profile, show age at departure. | At least one adult 18+, no duplicate IDs, not already in group on trip. Wizard state session only. |
| 2 Staterooms | List actual available offered rooms; assign each traveler, show capacity and per-person nightly fare. | Each member one room; group can share; age >=5 beds <= NUM_BED; no other groups in room. |
| 3 Packages | Per-person checkboxes, show fixed rate and trip total, disable ineligible. | Full trip, age, unique passenger/trip/package; distinct packages allowed. |
| 4 Review | Route, nights, itemized per traveler room/package charges and group total; clarify confirmation reserves rooms, no real payment. | Recalculate on server from IDs; ignore client amount. |
| 5 Confirm | Show reference, total and balance, pay now/later. | Atomic procedure 04 O3/O6; recheck all, lock trip, allocate group no, audit; conflict returns review/room selection. |

Wizard back/next preserves valid selections; if traveler/room changes, revalidate dependent choices; session expires safely, no holds. Never hold DB transaction across pages. Confirmation validates stale availability under lock; on error rollback all. Show meaningful error and no partially created group. Double submit disabled in UI; backend membership + room constraints prevent duplicate confirmed identical booking. A retry may return conflict/existing authorized reference, not create new group.

Reservation detail: trip itinerary, reference, traveler ages at sailing, assignments, package entitlements, itemized charges, payment history, total/paid/balance, status and cutoff. Only owner may change. Before boarding, unpaid group can edit complete selection or cancel, keeping same group number on edit; paid group can only add packages. Cancellation requires confirmation; no refunds; retain header and audit snapshot, remove children and free rooms. No changes after cutoff, canceled or completed. If CLOSED, existing owner may still edit/pay before boarding; new bookings forbidden. Recalculate on every mutation using shared logic. Staff use dedicated read-only view with role-specific data minimization; no employee edit booking buttons.

## F5. Payments and finance

Customer chooses Make Payment on eligible own group, sees current outstanding and amount field, method credit/debit, explicit simulated disclaimer, confirm. Generate one UUID before submission, reuse on retry, disable duplicate clicks, show receipt/payment ID. Multiple installments allowed; server recomputes balance under lock, positive <= balance, precision cents. Same request key same authorized payload returns original receipt; different payload conflict. Intentional second payment uses different UUID. No financial credentials or real transfer. Paid/partial/unpaid status derived. Customer can view history across own groups, cannot edit/delete ledger.

Finance sidebar: Dashboard, Reservations, Payments/Record Payment, Outstanding Balances, Financial Analytics, Account Settings, Logout. Dashboard metrics: cash collected, upcoming outstanding, payment count, partial/unpaid counts. Search groups by trip/reference/owner/status, drill into bill, record offline payment for eligible group (cash/check/wire/card/debit already-received simulation), same request key and transaction validation. Ledger date/method/trip/group filters, totals and optional CSV export respecting role. Outstanding balance list upcoming groups, no collection after boarding, historical unpaid flagged. Financial reports Q5/Q6; cash collected is not profit/recognized revenue. No trip edits, passenger profile edits or manifest. Admin has same finance capabilities. No refund/void/payment deletion.

## F6. Operations workspace

Sidebar: Dashboard, Trip Management, Port Management, Room Inventory/Staterooms, Onboard Catalogs (Dining, Activities, Packages), Reservations, Passenger Manifest, Operational Analytics, Account Settings, Logout. Standard rates visible within trip editor, optional read-only matrix link; no edit rights. Dashboard upcoming sailings, reservations, rooms occupied/utilization, quick links (no detailed finance aggregates). Reservation list read-only, trip/reference/status filters, clearance and passenger names/rooms/packages. Manifest one row per traveler, group reference, age, room and packages, financial clearance (balance zero), no check-in claim. Room inventory by trip (offered/occupied/available, beds/used capacity); occupancy vs bed utilization separate.

Trip management list with DRAFT/OPEN/CLOSED/COMPLETED/CANCELLED filter. Draft create name, with `TRIP_ID` generated by the database (`AUTO_INCREMENT`, 02 D3), edit name; add/remove/reorder stops, choose valid port, date/time; show derived nights/start/end. Validate stop chronology and continuous sequence. Draft may overlap. Fare editor: view/load standard rates; bulk % + fixed amount, manual override, blank = not offered, reset to defaults, save draft. Validate positive and strict increasing side prices after rounding, confirmation before overwrite. Publish validates all B4 constraints under schedule lock; show success or actionable conflict, no changes if invalid. Published name/itinerary/prices immutable. Cruise photo (PNG/JPEG, up to 2 MB; shown on the public cruise card and page) can be uploaded, replaced or removed on drafts and published cruises, not on completed or canceled ones; room type photos likewise on the Onboard Catalogs rooms tab. Audited (`TRIP_IMAGE_UPDATE`, `STATEROOM_TYPE_IMAGE_UPDATE`). Close sales, cancel only if no active reservation, complete after disembarkation. Draft delete only unreferenced and remove prices/stops in transaction; audit all. No direct customer-facing booking.

Ports: list/search, create/edit address/airport/parking; delete only unreferenced (FK restrict). Catalog management: view rooms/types/sides, packages (fixed prices/basis/age, links), dining/meal mappings and activity/floor units. Allow safe descriptive edits (restaurant names/hours/meal links, activity names/floor units) with valid floor/age/hours; preserve fixed business catalog values and historical billing. Safe CRUD of new unreferenced port/metadata where it does not conflict with fixed case; physical room configuration and package prices not editable in baseline to preserve historical bills. No individual activity/restaurant booking. Use real data and referential checks.

## F7. Administrator workspace

Sidebar: Dashboard, User Management, Standard Pricing, Trip Management, Ports, Ship/Facilities, Reservations, Passenger Manifest, Finance, Business Analytics, Audit Logs, Account Settings, Logout. Group related menus; no public navigation. Dashboard consolidated operational/finance metrics. Admin all work functions F5/F6 subject to domain constraints, not personal customer functions.

User management: list/search role/account type/status, provision staff with username/email/name and exactly one allowed group, send password setup link or controlled local demo credentials, activate/deactivate, edit role for staff only, protect last active admin. No deletion of referenced users. Customer accounts self-register; admin may deactivate/reactivate and controlled legacy ownership linking (verify evidence, no automatic matching, audit, no transferring existing owned profiles in baseline). Never expose password hash. Employee groups fixed; no arbitrary user-granted permissions. Standard Pricing page: complete matrix type × side, audit actor/time, save all atomically; positive, strictly ascending per type; no retroactive effect. Admin can copy rates into draft through F6. Audit Logs search actor/action/entity/date; read-only, safe details, cancellation snapshot; paginate.

## F8. Analytics and UI behavior

Operational Q1–Q4: available rooms, repeat completed-reservation passengers, bed utilization, package cross-selling. Financial Q5–Q6: group balances and top 5 cash collections. Admin sees all. Pages read like a business dashboard: filters placed beside the section they affect, readable headers, formatted and sorted actual results, and charts (room occupancy, package popularity, monthly cash, payment status). They do not show SQL, query names or business-question text; the SQL, actual results and business question of Q1–Q6 go in the report (01 B9), and the demo shows the SQL from `database/05_analytics_queries.sql`. Q2 counts completed reservations as proxy, not proof of travel. Q1 only open future trips. Q3 excludes under-5 from used beds. Q4 intersection on passenger AND trip. Q5 group-level independent aggregates; invalid billing flagged. Q6 cash receipts not profit. See 04 O2 exact queries and O8 plan. No sensitive data in public analytics.

UI simple responsive Django templates, shared header/sidebar (layouts, classes, tokens and formatting rules in [07 UI style guide](07_UI_STYLE_GUIDE.md); menus in `backend/core/navigation.py`, guards in `backend/accounts/guards.py`); active page, clear form labels/errors, confirmation for destructive actions, loading/submission state, empty results, pagination, sort, search. Accessibility labels, keyboard controls, sufficient contrast. Desktop-first but usable on mobile. Use mockup as flow/layout reference, not authoritative implementation or production authentication. Mockup intentionally simulates data and does not run SQL, actual locks, email or security. Ensure actual backend permissions even for direct POST/GET, not just hidden controls. All pages should be usable via browser; no need to expose SQL consoles to normal customers.
