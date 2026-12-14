# 04 — Database operations

MySQL 8.4 InnoDB. Canonical SQL design, transactional contracts and analysis. IDs O1–O8. All SQL in this specification is proposed, not executed against the team's database; implement and verify on actual MySQL. `:trip_id`, `:min_beds` etc. denote bind variables, not literal MySQL syntax; replace with Django cursor `%s` parameters or routine variables. Never concatenate user input. All case-sensitive table names must match actual DDL. See [02](02_DATABASE_DESIGN.md) D1 and the supplied [01_schema.sql](../database/01_schema.sql) for exact columns and key order. The initial schema and seed files already exist. Implement the operations specified here incrementally in `database/03_views_and_functions.sql` (when needed by features), `database/04_stored_procedures.sql` (as corresponding business operations are implemented) and `database/05_analytics_queries.sql` (reports, performance experiments and integrity queries). These three files are not supplied yet; execute dependent definitions before their callers and verify each on MySQL. See 05 T2 and the roadmap.

## O1. Shared derived views and functions

`GSC_V_TRIP_SUMMARY` derives endpoints from MIN/MAX STOP_SEQ, not row insertion order. Incomplete drafts may have NULL summary fields; require two stops in published reports. DATEDIFF counts calendar dates. All timestamps use agreed UTC convention.

```sql
CREATE VIEW GSC_V_TRIP_SUMMARY AS
WITH bounds AS (
  SELECT TRIP_ID, MIN(STOP_SEQ) AS first_seq, MAX(STOP_SEQ) AS last_seq,
         COUNT(*) AS stop_count
  FROM GSC_TRIP_PORT_STOP GROUP BY TRIP_ID
)
SELECT t.TRIP_ID, t.TRIP_NAME, t.TRIP_STATUS,
       f.PORT_ID AS START_PORT_ID, p.PORT_NAME AS START_PORT,
       l.PORT_ID AS END_PORT_ID, q.PORT_NAME AS END_PORT,
       f.ARRIVAL_DT AS BOARDING_START, f.DEPARTURE_DT AS SAIL_DT,
       l.ARRIVAL_DT AS DOCK_DT, l.DEPARTURE_DT AS DISEMBARK_END,
       CASE WHEN b.stop_count >= 2 THEN DATEDIFF(l.ARRIVAL_DT,f.DEPARTURE_DT) END AS NIGHTS
FROM GSC_TRIP t
LEFT JOIN bounds b ON b.TRIP_ID=t.TRIP_ID
LEFT JOIN GSC_TRIP_PORT_STOP f ON f.TRIP_ID=t.TRIP_ID AND f.STOP_SEQ=b.first_seq
LEFT JOIN GSC_TRIP_PORT_STOP l ON l.TRIP_ID=t.TRIP_ID AND l.STOP_SEQ=b.last_seq
LEFT JOIN GSC_PORT p ON p.PORT_ID=f.PORT_ID
LEFT JOIN GSC_PORT q ON q.PORT_ID=l.PORT_ID;
```

`GSC_V_GROUP_BALANCE`: use Q5 CTE below, without ORDER BY, prefix with CREATE VIEW. Single source of truth for review/receipt, balance, financial reports, clearance; for unconfirmed draft use same formula on validated selections in shared service (no persisted fake group). Group-specific payment path may push trip/group predicates into each CTE for performance, with equality tests. Optional views `GSC_V_ROOM_OCCUPANCY` (Q3 preaggregated), `GSC_V_PASSENGER_MANIFEST` and `GSC_V_PACKAGE_ENTITLEMENT`. Manifest join group/member/passenger/room + trip summary, package aggregation by passenger/trip and balance status by group; no fan-out. Restrict role projections in service.

Proposed deterministic scalar UDFs (implement with MySQL CREATE FUNCTION, `DETERMINISTIC NO SQL`, returns types as appropriate):

```sql
CREATE FUNCTION GSC_FN_AGE_AT_DATE(p_dob DATE, p_date DATE)
RETURNS INT DETERMINISTIC NO SQL
RETURN TIMESTAMPDIFF(YEAR,p_dob,p_date);

CREATE FUNCTION GSC_FN_PACKAGE_CHARGE(p_price DECIMAL(8,2),
                                     p_basis VARCHAR(10), p_nights INT)
RETURNS DECIMAL(14,2) DETERMINISTIC NO SQL
RETURN CASE WHEN p_price > 0 AND p_nights >= 1 THEN
  CASE p_basis WHEN 'PER_NIGHT' THEN p_price*p_nights
               WHEN 'PER_TRIP' THEN p_price ELSE NULL END
END;
```

Functions do not authorize writes. Use `DATEDIFF`, `TIMESTAMPDIFF`, `DATE`, `UTC_TIMESTAMP`, `SUM`, `COUNT`, `AVG`, `MIN/MAX`, `ROUND`, `COALESCE`, `NULLIF`, `CONCAT_WS`, `LPAD`, `DATE_FORMAT`, `GROUP_CONCAT`, `ROW_NUMBER`, `LAG`, `JSON_TABLE`, `REGEXP_LIKE`, `UUID` where useful. Demonstrate UDFs on actual report/demo data. Use native arithmetic in benchmark when measuring index access; functions on filtered indexed columns may inhibit access.

## O2. Six assessed business analysis SQLs

For each, include actual executed SQL, screenshot/table of actual results, question, aliases, functions, sort, input values, business interpretation. Q1–Q4 Ops/Admin; Q5–Q6 Finance/Admin. Data should yield meaningful rows; do not invent expected results as actual evidence.

### Q1 — Multi-table join: available offered staterooms

Business question: Which rooms on an open future cruise can accommodate the requested number of paying-age travelers, and what is their nightly and full-trip per-paying-guest rate? Supports availability search and booking. Does not reserve a room.

```sql
SELECT r.STATEROOM_NO AS Room_No, rt.TYPE_NAME AS Room_Type,
       ss.SIDE_NAME AS Ship_Side, r.FLOOR_NO AS Deck,
       rt.NUM_BED AS Beds, tp.PRICE AS Nightly_Per_Guest,
       ts.NIGHTS AS Nights, ROUND(tp.PRICE*ts.NIGHTS,2) AS Trip_Per_Guest
FROM GSC_STATEROOM r
JOIN GSC_STATEROOM_TYPE rt ON rt.STATEROOM_TYPE_ID=r.TYPE_ID
JOIN GSC_SHIP_SIDE ss ON ss.SIDE_CODE=r.SIDE_CODE
JOIN GSC_TRIP_STATEROOM_PRICE tp ON tp.TYPE_ID=r.TYPE_ID AND tp.SIDE_CODE=r.SIDE_CODE
JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID=tp.TRIP_ID
WHERE ts.TRIP_ID=:trip_id AND ts.TRIP_STATUS='OPEN'
  AND ts.BOARDING_START>UTC_TIMESTAMP() AND rt.NUM_BED>=:min_beds
  AND NOT EXISTS (
    SELECT 1 FROM GSC_ROOM_ASSIGNMENT ra
    WHERE ra.TRIP_ID=ts.TRIP_ID AND ra.STATEROOM_NO=r.STATEROOM_NO
  )
ORDER BY tp.PRICE,rt.NUM_BED,ss.PRICE_ORDER,r.STATEROOM_NO;
```

For unpaid edit, permit rooms assigned only to same group by joining membership in the exclusion; revalidate under lock. Public search room filters must apply to same room record, not different EXISTS conditions. Availability is provisional until confirm.

### Q2 — Multi-row subquery: repeat completed-reservation passengers

Business question: Which passengers have at least two completed cruise reservations? Proxy for repeat business, not verified boarding.

```sql
SELECT p.PASSENGER_ID AS Passenger_ID,
       CONCAT_WS(' ',p.FIRST_NAME,p.MIDDLE_NAME,p.LAST_NAME) AS Passenger,
       COUNT(DISTINCT gm.TRIP_ID) AS Completed_Trips
FROM GSC_PASSENGER p
JOIN GSC_GROUP_MEMBER gm ON gm.PASSENGER_ID=p.PASSENGER_ID
JOIN GSC_TRIP_GROUP g ON g.TRIP_ID=gm.TRIP_ID AND g.GROUP_NO=gm.GROUP_NO
JOIN GSC_TRIP t ON t.TRIP_ID=gm.TRIP_ID
WHERE g.BOOKING_STATUS='RESERVED' AND t.TRIP_STATUS='COMPLETED'
AND p.PASSENGER_ID IN (
  SELECT gm2.PASSENGER_ID
  FROM GSC_GROUP_MEMBER gm2
  JOIN GSC_TRIP_GROUP g2 ON g2.TRIP_ID=gm2.TRIP_ID AND g2.GROUP_NO=gm2.GROUP_NO
  JOIN GSC_TRIP t2 ON t2.TRIP_ID=gm2.TRIP_ID
  WHERE g2.BOOKING_STATUS='RESERVED' AND t2.TRIP_STATUS='COMPLETED'
  GROUP BY gm2.PASSENGER_ID HAVING COUNT(DISTINCT gm2.TRIP_ID)>=2
)
GROUP BY p.PASSENGER_ID,p.FIRST_NAME,p.MIDDLE_NAME,p.LAST_NAME
ORDER BY Completed_Trips DESC,Passenger,Passenger_ID;
```

### Q3 — Correlated subquery: bed utilization

Business question: For a selected published trip, how many paying-age beds are used per offered room, and what percentage? A room occupied by one group may have unused beds; this is not sellable space.

```sql
WITH utilization AS (
 SELECT r.STATEROOM_NO AS Room_No, rt.TYPE_NAME AS Room_Type,
        rt.NUM_BED AS Beds,
        (SELECT COUNT(*) FROM GSC_ROOM_ASSIGNMENT ra
         JOIN GSC_PASSENGER p ON p.PASSENGER_ID=ra.PASSENGER_ID
         WHERE ra.TRIP_ID=ts.TRIP_ID AND ra.STATEROOM_NO=r.STATEROOM_NO
           AND TIMESTAMPDIFF(YEAR,p.DOB,DATE(ts.SAIL_DT))>=5) AS Used_Beds
 FROM GSC_STATEROOM r
 JOIN GSC_STATEROOM_TYPE rt ON rt.STATEROOM_TYPE_ID=r.TYPE_ID
 JOIN GSC_TRIP_STATEROOM_PRICE tp ON tp.TYPE_ID=r.TYPE_ID AND tp.SIDE_CODE=r.SIDE_CODE
 JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID=tp.TRIP_ID
 WHERE ts.TRIP_ID=:trip_id AND ts.TRIP_STATUS IN ('OPEN','CLOSED','COMPLETED')
)
SELECT Room_No,Room_Type,Beds,Used_Beds,
       ROUND(100.0*Used_Beds/NULLIF(Beds,0),2) AS Utilization_Pct
FROM utilization ORDER BY Utilization_Pct DESC,Room_No;
```

### Q4 — Set operator: package cross-selling

Business question: Which passengers purchased both a per-night and a per-trip package on the SAME cruise? Use MySQL 8.4 INTERSECT, not two independent passenger lists (would mix trips).

```sql
WITH both_basis AS (
 SELECT pp.PASSENGER_ID,pp.TRIP_ID FROM GSC_PASSENGER_PKG pp
 JOIN GSC_PKG k ON k.PACKAGE_ID=pp.PACKAGE_ID
 WHERE k.CHARGE_BASIS='PER_NIGHT'
 INTERSECT
 SELECT pp.PASSENGER_ID,pp.TRIP_ID FROM GSC_PASSENGER_PKG pp
 JOIN GSC_PKG k ON k.PACKAGE_ID=pp.PACKAGE_ID
 WHERE k.CHARGE_BASIS='PER_TRIP'
)
SELECT b.PASSENGER_ID AS Passenger_ID,
       CONCAT_WS(' ',p.FIRST_NAME,p.LAST_NAME) AS Passenger,
       b.TRIP_ID AS Trip_ID,t.TRIP_NAME AS Cruise
FROM both_basis b JOIN GSC_PASSENGER p ON p.PASSENGER_ID=b.PASSENGER_ID
JOIN GSC_TRIP t ON t.TRIP_ID=b.TRIP_ID
ORDER BY Trip_ID,Passenger,Passenger_ID;
```

### Q5 — WITH/CTE: group billing and outstanding balance

Business question: How much is due, paid and outstanding for each active reservation? Identify collection priorities and invalid records. Aggregate three sources separately; joining raw membership, packages and payments would multiply rows. All group joins use BOTH trip and group keys. Reuse as `GSC_V_GROUP_BALANCE` without ORDER BY.

```sql
WITH room_charges AS (
 SELECT gm.TRIP_ID,gm.GROUP_NO,COUNT(*) AS Member_Count,
        SUM(CASE WHEN TIMESTAMPDIFF(YEAR,p.DOB,DATE(ts.SAIL_DT))>=5
                 THEN tp.PRICE*ts.NIGHTS ELSE 0 END) AS Room_Total,
        SUM(CASE WHEN ra.STATEROOM_NO IS NULL OR tp.PRICE IS NULL
                   OR ts.NIGHTS IS NULL OR ts.NIGHTS<1 OR ts.SAIL_DT IS NULL
                   OR p.DOB>DATE(ts.SAIL_DT) THEN 1 ELSE 0 END) AS Invalid_Rooms
 FROM GSC_GROUP_MEMBER gm
 JOIN GSC_PASSENGER p ON p.PASSENGER_ID=gm.PASSENGER_ID
 JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID=gm.TRIP_ID
 LEFT JOIN GSC_ROOM_ASSIGNMENT ra ON ra.TRIP_ID=gm.TRIP_ID AND ra.PASSENGER_ID=gm.PASSENGER_ID
 LEFT JOIN GSC_STATEROOM r ON r.STATEROOM_NO=ra.STATEROOM_NO
 LEFT JOIN GSC_TRIP_STATEROOM_PRICE tp ON tp.TRIP_ID=gm.TRIP_ID
          AND tp.TYPE_ID=r.TYPE_ID AND tp.SIDE_CODE=r.SIDE_CODE
 GROUP BY gm.TRIP_ID,gm.GROUP_NO
), package_charges AS (
 SELECT gm.TRIP_ID,gm.GROUP_NO,
        SUM(CASE k.CHARGE_BASIS WHEN 'PER_NIGHT' THEN k.PRICE*ts.NIGHTS
                                WHEN 'PER_TRIP' THEN k.PRICE END) AS Package_Total,
        SUM(CASE WHEN ts.NIGHTS IS NULL OR ts.NIGHTS<1 OR ts.SAIL_DT IS NULL
                  OR TIMESTAMPDIFF(YEAR,p.DOB,DATE(ts.SAIL_DT))<k.MIN_AGE
                  OR k.CHARGE_BASIS NOT IN ('PER_NIGHT','PER_TRIP') THEN 1 ELSE 0 END) AS Invalid_Packages
 FROM GSC_PASSENGER_PKG pp
 JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID=pp.TRIP_ID AND gm.PASSENGER_ID=pp.PASSENGER_ID
 JOIN GSC_PKG k ON k.PACKAGE_ID=pp.PACKAGE_ID
 JOIN GSC_PASSENGER p ON p.PASSENGER_ID=pp.PASSENGER_ID
 JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID=gm.TRIP_ID
 GROUP BY gm.TRIP_ID,gm.GROUP_NO
), payment_totals AS (
 SELECT TRIP_ID,GROUP_NO,SUM(PAYMENT_AMOUNT) AS Paid
 FROM GSC_PAYMENT GROUP BY TRIP_ID,GROUP_NO
), group_totals AS (
 SELECT g.TRIP_ID,g.GROUP_NO,g.BOOKED_BY_USER_ID,t.TRIP_NAME,
        COALESCE(r.Member_Count,0) AS Member_Count,
        COALESCE(r.Room_Total,0) AS Room_Total,
        COALESCE(k.Package_Total,0) AS Package_Total,
        COALESCE(p.Paid,0) AS Paid,
        CASE WHEN r.Member_Count IS NULL OR r.Invalid_Rooms>0
                  OR COALESCE(k.Invalid_Packages,0)>0
                  OR t.TRIP_STATUS NOT IN ('OPEN','CLOSED','COMPLETED') THEN NULL
             ELSE ROUND(r.Room_Total+COALESCE(k.Package_Total,0),2) END AS Total_Due
 FROM GSC_TRIP_GROUP g
 JOIN GSC_TRIP t ON t.TRIP_ID=g.TRIP_ID
 LEFT JOIN room_charges r ON r.TRIP_ID=g.TRIP_ID AND r.GROUP_NO=g.GROUP_NO
 LEFT JOIN package_charges k ON k.TRIP_ID=g.TRIP_ID AND k.GROUP_NO=g.GROUP_NO
 LEFT JOIN payment_totals p ON p.TRIP_ID=g.TRIP_ID AND p.GROUP_NO=g.GROUP_NO
 WHERE g.BOOKING_STATUS='RESERVED'
)
SELECT TRIP_ID,GROUP_NO,BOOKED_BY_USER_ID,TRIP_NAME,Member_Count,
       ROUND(Room_Total,2) AS Room_Total,ROUND(Package_Total,2) AS Package_Total,
       Total_Due,ROUND(Paid,2) AS Paid,ROUND(Total_Due-Paid,2) AS Outstanding_Balance,
       CASE WHEN Total_Due IS NULL THEN 'INVALID'
            WHEN Paid>Total_Due THEN 'OVERPAID' WHEN Paid=Total_Due THEN 'FULLY PAID'
            WHEN Paid=0 THEN 'UNPAID' ELSE 'PARTIAL' END AS Payment_Status
FROM group_totals
ORDER BY Outstanding_Balance DESC,TRIP_ID,GROUP_NO;
```

For invalid data, display INVALID and reject payment even if subtotal display contains zero placeholders. Cross-row capacity/adult/exclusivity checked separately and on mutations. Report groups with no payments as zero paid, zero total as fully paid. Do not count canceled headers as active charges. Customer filter `BOOKED_BY_USER_ID = request.user.id`, authorized staff only broader query. Operations receives clearance boolean, not ledger amounts.

### Q6 — Top N: top five trips by cash collections

Business question: Which five cruises have collected the most USD from group payment transactions? Not profit or recognized revenue. Include zero-payment published trips and tie-break by trip id.

```sql
SELECT ts.TRIP_ID AS Trip_ID,ts.TRIP_NAME AS Cruise,
       ts.START_PORT AS Departure_Port,ts.NIGHTS AS Nights,
       COUNT(DISTINCT g.GROUP_NO) AS Reservations,
       COUNT(p.PAYMENT_ID) AS Payment_Transactions,
       ROUND(COALESCE(SUM(p.PAYMENT_AMOUNT),0),2) AS Cash_Collected
FROM GSC_V_TRIP_SUMMARY ts
LEFT JOIN GSC_TRIP_GROUP g ON g.TRIP_ID=ts.TRIP_ID AND g.BOOKING_STATUS='RESERVED'
LEFT JOIN GSC_PAYMENT p ON p.TRIP_ID=g.TRIP_ID AND p.GROUP_NO=g.GROUP_NO
WHERE ts.TRIP_STATUS IN ('OPEN','CLOSED','COMPLETED')
GROUP BY ts.TRIP_ID,ts.TRIP_NAME,ts.START_PORT,ts.NIGHTS
ORDER BY Cash_Collected DESC,Trip_ID LIMIT 5;
```

Additional integrity/analysis queries:

```sql
-- No rows expected: room shared by distinct groups on same trip.
SELECT ra.TRIP_ID,ra.STATEROOM_NO,COUNT(DISTINCT gm.GROUP_NO) AS Groups_In_Room
FROM GSC_ROOM_ASSIGNMENT ra JOIN GSC_GROUP_MEMBER gm
 ON gm.TRIP_ID=ra.TRIP_ID AND gm.PASSENGER_ID=ra.PASSENGER_ID
GROUP BY ra.TRIP_ID,ra.STATEROOM_NO HAVING COUNT(DISTINCT gm.GROUP_NO)>1;
-- No rows expected: out-of-order stops or noncontiguous sequence.
WITH stops AS (
 SELECT TRIP_ID,STOP_SEQ,ARRIVAL_DT,DEPARTURE_DT,
        LAG(DEPARTURE_DT) OVER(PARTITION BY TRIP_ID ORDER BY STOP_SEQ) AS Prev_Dep,
        ROW_NUMBER() OVER(PARTITION BY TRIP_ID ORDER BY STOP_SEQ) AS Expected_Seq
 FROM GSC_TRIP_PORT_STOP
)
SELECT * FROM stops WHERE STOP_SEQ<>Expected_Seq OR ARRIVAL_DT<=Prev_Dep OR DEPARTURE_DT<=ARRIVAL_DT;
-- Deck directory: union compatible projections.
SELECT FLOOR_NO, 'Activity' AS Kind,a.ACTIVITY_NAME AS Name
FROM GSC_ACTIVITY_UNIT u JOIN GSC_ACTIVITY_TYPE a ON a.ACTIVITY_TYPE_ID=u.ACTIVITY_TYPE_ID
UNION ALL
SELECT FLOOR_NO,'Restaurant',RESTAURANT_NAME FROM GSC_RESTAURANT
ORDER BY FLOOR_NO,Kind,Name;
```

Also check overcapacity (Q3 Used_Beds > Beds), every active membership has room and offered fare, age eligibility, group adult, owner account type, published overlaps (O4), payment overpaid and no canceled children. Use these checks at migration and integration.

## O3. Booking transaction, row locks and group number allocation

Use READ COMMITTED for domain transaction sessions (explicit config). Django owns `transaction.atomic()`; stored procedures do not independently COMMIT/ROLLBACK; `SIGNAL SQLSTATE '45000'` for validation failures; Django exception escapes atomic block to rollback. No external waits or user input inside transactions. All reservation writers use the same lock protocol; read-only discovery is provisional.

```sql
-- Illustrative standalone session; Django configures timeout and owns transaction.
SET SESSION innodb_lock_wait_timeout=10;
START TRANSACTION;
SELECT TRIP_ID,TRIP_STATUS FROM GSC_TRIP WHERE TRIP_ID=:trip_id FOR UPDATE;
-- Check trip exists, status, cutoff, then lock relevant user/passenger rows as needed.
SELECT COALESCE(MAX(GROUP_NO),0)+1 AS Next_Group_No
FROM GSC_TRIP_GROUP WHERE TRIP_ID=:trip_id;
-- Validate member ownership/age/duplicates, offered rooms, availability and bed counts,
-- packages and billing, insert group/member/room/package/audit records.
COMMIT;
```

PK `(GROUP_NO,TRIP_ID)` permits same group number across trips. No AUTO_INCREMENT for GROUP_NO, no counter table, no booking REQUEST_KEY. Serialize same-trip writers with always-existing parent row (locking empty room results is insufficient under READ COMMITTED); different trips proceed independently except shared passenger/account constraints. After lock, reread current state and validate. Keep canceled headers so MAX never reuses numbers. If >9999 fail clearly (D5). Atomic rollback if any validation or INSERT fails. Identical retry hits member uniqueness/room validation, no duplicate active booking. Show conflict or authorized existing reference. Transaction covers group and children, billing validation and audit; payment separate. UI wizard never holds transaction.

Lock wait: `SET SESSION innodb_lock_wait_timeout=10` + `FOR UPDATE` is MySQL equivalent of Oracle `FOR UPDATE WAIT 10` for InnoDB row locks, not identical syntax. MySQL `FOR UPDATE NOWAIT` optional immediate failure. Set and restore session setting if changed dynamically, or configure consistently on connect. Normal waiting ≠ deadlock; deadlock is cyclic wait; InnoDB detects and aborts one transaction. On lock timeout (1205) explicitly roll back whole transaction (MySQL may only roll back statement by default); on deadlock (1213) restart whole unit after bounded backoff, at most two retries, revalidate. Payment retries reuse original key; booking retries recheck ownership/membership. Lock wait is bounded per lock wait, not total transaction duration. Explain and demonstrate in two MySQL sessions; record real output. No blanket promise that deadlocks never occur.

## O4. Published schedule — named locks (no schedule table)

All published schedule changes (publish, cancel; lifecycle changes that affect schedule state) must acquire a single named lock on the SAME MySQL connection BEFORE starting outer transaction. Draft creation/edits do not acquire schedule lock. The name is `CARE_SHIP_SCHEDULE` and wait 10 seconds configurable. This is connection-level advisory lock; not transaction-level and not automatically released on commit/rollback. One MySQL server assumed; no cross-server coordination. All schedule writers must cooperate. Avoid acquiring recursively or releasing on a different connection. If more than one independent database on server, use documented namespaced name; baseline one project DB/server. Use no `GSC_SCHEDULE_LOCK` table.

```sql
SELECT GET_LOCK('CARE_SHIP_SCHEDULE',10); -- 1 acquired; 0 timeout; NULL error
-- Only on 1, begin transaction, lock target trip row FOR UPDATE.
-- Validate itinerary, fares, chronology, future boarding and actual offered rooms.
-- Check overlap with other OPEN/CLOSED/COMPLETED trips (exclude self).
SELECT TRIP_ID,TRIP_NAME FROM GSC_V_TRIP_SUMMARY
WHERE TRIP_ID<>:trip_id AND TRIP_STATUS IN ('OPEN','CLOSED','COMPLETED')
 AND BOARDING_START<:candidate_disembark_end
 AND DISEMBARK_END>:candidate_boarding_start;
-- If any rows, reject/rollback; else UPDATE status and audit, COMMIT.
SELECT RELEASE_LOCK('CARE_SHIP_SCHEDULE'); -- finally, after commit/rollback
```

Django service outline: outside any `atomic`/ATOMIC_REQUESTS, ensure same physical DB connection; cursor GET_LOCK, check 1; try `with transaction.atomic(durable=True):` call routine/validate/update; finally release on same connection AFTER outermost atomic exits. On release failure close affected connection/report error; do not return it with held lock. Named lock acquisition is not proof of row-level lock; also lock target trip to serialize with draft edit/booking/cancellation. Close sales/complete under target lock (can use named lock for all published lifecycle transitions for uniformity). Published cancel checks no active groups, preserves history; all changes audit. No publish with malformed stop times or overlapping interval. Concurrency demo two sessions publish overlapping drafts: only one succeeds. Do not lock unrelated trips or public browsing.

## O5. Payment transaction and lock ordering

Start atomic, lock trip then group using `FOR UPDATE` and full composite key. Verify actor active and authorized (customer owner or Finance/Admin); check same key already present first, validate stored target/amount/method and permitted access, return original receipt if exact match even after cutoff. Reject key reused with different payload, no leaking other owners. If new, validate active group and cutoff/status, compute balance from O1/Q5, validate cents/positive <= outstanding; INSERT PAYMENT with auto ID and canonical UUID, audit and commit. The same UUID is generated before submit and persisted for retry, not regenerated on transport retry. `UNIQUE REQUEST_KEY` resolves concurrent attempts across distinct groups; on duplicate-key rollback whole unit, then authorized lookup in fresh transaction, return matching receipt or conflict. No real payment gateway, no refunds. A second intentional equal-amount payment must succeed if enough balance. Legacy NULL keys allowed, new nonnull via service/procedure. Never use amount/date/method as uniqueness key.

Consistent global lock order: named schedule lock (if needed) → trip row(s) ascending → group row(s) ordered by trip/group → user/passenger rows as needed in stable ascending ID order → dependent records. Auth/user-only operations may lock user rows without subsequently taking trip/group locks; avoid reverse dependency. For profile edit/DOB/delete, lock profile and check referenced membership with current reads; booking locks selected profiles before insert; no code path holding profile waits for trip. Standard matrix admin update locks full matrix in stable `(TYPE_ID,SIDE_CODE)` order; copy reads consistent snapshot after trip lock, no reverse matrix→trip dependency. All catalog mutations affecting availability/historic pricing follow compatible locks or are disallowed. Keep lock scope short. Lock trip before group for edit/add/cancel/payment; prevents cancellation/payment race and overpayment. Design note (team decision 2026-12-12): for payment the trip lock is kept only so every reservation writer follows one lock order; it is not required for correctness. The bill, paid amount and balance are per group, and every writer that changes them (payment, cancel, add packages, edit) locks the same group row by its full `(TRIP_ID,GROUP_NO)` key, so the group lock alone would prevent overpayment and the cancel/pay race. Booking does need the trip lock, because it allocates a new `GROUP_NO` with `MAX()+1` and has no group row to lock yet. Locking only the group for payments would let different groups on the same trip pay concurrently without breaking the lock order (it skips the trip tier and never reverses the order); that is the documented option if payment throughput on one sailing ever matters. Cancellation snapshot before child deletion; check no payments under lock. Add packages recalculates group balance, paid groups cannot remove. All successful writes audit in same transaction, errors roll back. Use two sessions/threads with distinct connections to test concurrency.

## O6. Stored procedure contracts and mutation boundaries

Implement meaningful DB routines and call from Django service (parameterized CALL, consume all result sets). DB routines perform business validation and locks; Django handles authentication, user-friendly errors, parameterization and session/draft state. Actor IDs passed only from authenticated server, never trusted from client. DB routines can validate account type/group membership using actual Django tables; caller must also enforce authorization. Every routine declares `SQL SECURITY INVOKER`, so it runs with the calling `care_app` connection's privileges and the append-only grants still apply (O7). No root or migrator definer privileges. Procedures do not COMMIT or manage named locks themselves (outer service owns transaction/release). Use `SIGNAL SQLSTATE '45000'` with safe stable error codes/messages. Rollback on all errors. No duplicate ORM mutations outside these paths.

| Routine | Inputs (conceptual) | Behavior / output |
|---|---|---|
| GSC_SP_CREATE_BOOKING | actor_id, trip_id, members_json [{passenger_id,room_no}], packages_json [{passenger_id,package_id}] | Lock trip; verify active CUSTOMER, owns all profiles, open/cutoff, nonempty distinct members + adult, unique trip membership, rooms offered/exclusive/capacity, eligible packages unique. JSON_TABLE parse and validate; allocate MAX+1; insert header, membership, room and packages, calculate valid bill, audit; return trip/group and total. No booking request key. |
| GSC_SP_RECORD_PAYMENT | actor_id, trip_id, group_no, amount DECIMAL(10,2), method, request_key | O5; validate role/ownership, matching retry, current balance; insert auto ID, audit; return receipt. |
| GSC_SP_PUBLISH_TRIP | actor_id, trip_id | Service holds named lock; procedure locks trip, checks DRAFT, sequence/chronology, nights, no overlap, side order, valid actual offer, future cutoff; UPDATE OPEN; audit. |
| GSC_SP_LOAD_STANDARD_PRICES | actor_id, trip_id, pct DECIMAL, fixed DECIMAL, replace flag | Admin/Ops only; lock draft trip, snapshot complete standard matrix, validate adjusted positive and increasing prices; replace/insert draft rates atomically after confirmation, audit old/new. |
| GSC_SP_CANCEL_BOOKING | actor_id, trip_id, group_no | Owner only; trip/group locks; active, eligible, zero payments; audit snapshot then DELETE purchases, room assignments, group members; UPDATE CANCELLED/time; no header delete. |
| GSC_SP_EDIT_BOOKING | actor_id, trip/group, member/package JSON | Owner, unpaid, before cutoff; same group no; validate complete replacement with own-room exception; replace children in FK order atomically, audit. |
| GSC_SP_ADD_PACKAGES | actor_id, trip/group, packages_json | Owner, active before cutoff, age and membership/uniqueness; append; audit and updated bill. |
| GSC_SP_GET_MANIFEST (optional read routine) | actor_id, trip_id | Admin/Ops only, one row per passenger with group, room, age, package list, clearance; no duplicate joins or detailed ledger. |

Example standard copy core after permissions, DRAFT, validation and explicit replace decision:

```sql
INSERT INTO GSC_TRIP_STATEROOM_PRICE (TRIP_ID,TYPE_ID,SIDE_CODE,PRICE)
SELECT p_trip_id,TYPE_ID,SIDE_CODE,
       ROUND(PRICE*(1+p_pct/100)+p_fixed,2)
FROM GSC_STANDARD_STATEROOM_PRICE;
```

If replacing, delete existing draft matrix within same transaction first; prevalidate rounded amounts/order/precision and complete defaults; rollback on any issue. Save individual draft overrides via same trip lock and validation. Admin standard edit full matrix atomic with before/after audit. Do not overwrite published prices. `GSC_SP_CREATE_BOOKING` uses nested JSON_TABLE or two separate arrays with explicit duplicate checks; do not deduplicate malformed input silently. Confirm age as departure date. Payment receipt lookup must validate actor and input before returning. Use SQL DECIMAL rather than float. Implement mandatory routines create booking, payment, publish, load standard prices; other operations can use equally atomic parameterized SQL services if time limited, but retain behavior and tests. User management through Django auth migrations/services, not raw password SQL. `TRIP_ID`, `PASSENGER_ID` and `PORT_ID` are database-generated `AUTO_INCREMENT` keys (02 D3). Read the new ID with `LAST_INSERT_ID()` or the ORM's returned primary key, never with `MAX()+1`, and use no named ID locks. Only `GROUP_NO` uses `MAX()+1`, under the trip row lock (O3). Payment/user/audit are also auto increment. No new sequence table.

## O7. Index candidates and security at database layer

Original composite keys/FKs and required ownership/payment/audit indexes are included in 01_schema.sql. The remaining indexes below are candidates for later evaluation, not mandatory initial setup. `SHOW INDEX` before adding; MySQL creates supporting FK indexes automatically, so avoid duplicate left-prefix indexes. Candidate indexes (evaluate not blindly apply):

| Table | Index columns | Workload |
|---|---|---|
| GSC_ROOM_ASSIGNMENT | (TRIP_ID,STATEROOM_NO) | Q1 anti-join, availability, Q3 |
| GSC_GROUP_MEMBER | (TRIP_ID,GROUP_NO,PASSENGER_ID) | Group lookups, manifest, balance |
| GSC_PAYMENT | (TRIP_ID,GROUP_NO,PAYMENT_DATE) | Group balance/ledger |
| GSC_TRIP_PORT_STOP | (TRIP_ID,STOP_SEQ) | First/last stops, itinerary |
| GSC_TRIP_PORT_STOP | (PORT_ID,ARRIVAL_DT,TRIP_ID) | Visited-port/date search |
| GSC_TRIP_GROUP | (TRIP_ID,GROUP_NO) | MAX per trip if existing index not enough |
| GSC_TRIP_GROUP | (BOOKED_BY_USER_ID,BOOKING_STATUS,TRIP_ID) | Customer dashboard |
| GSC_PASSENGER | (MANAGED_BY_USER_ID) | Traveler directory |
| GSC_PASSENGER_PKG | (PASSENGER_ID,TRIP_ID,PACKAGE_ID) | Package entitlement/billing |
| GSC_PAYMENT | (PAYMENT_DATE,TRIP_ID) | Date ledger/collection trends |

Unique payment request index mandatory, audit entity/time index as D4. Avoid unnecessary indexes on tiny fixed catalogs. Use two least-privilege accounts (setup in 02 D5 item 6):
- `care_migrator` handles DDL, routines, seed and tests.
- `care_app` is the website. It has row-level DML on ordinary tables, only SELECT/INSERT on `GSC_PAYMENT` and `GSC_AUDIT_LOG`, and EXECUTE.

The optional `care_reporting` account is deferred. Avoid root and grant only necessary privileges. Django permissions enforce actor-specific data access; MySQL grants are service-level, not per website customer. Routines are `SQL SECURITY INVOKER` (O6), so the restricted grants also bind procedure code. Ensure every path uses the same protocol.

MySQL 8.4 enables binary logging by default, which blocks non-SUPER accounts from creating stored functions and triggers (error 1419). The Docker deployment is a single server with no replicas, so Compose starts MySQL with `--log-bin-trust-function-creators=1`. Every function still declares accurate characteristics (`DETERMINISTIC`, `NO SQL` or `READS SQL DATA`). Avoid trigger duplication; optional append-only audit/payment guards if needed.

## O8. Execution plans, benchmarks, demo evidence

Extra-credit experiment must show why index selected and actual improvement or lack of improvement. Use the supplied minimal development seed (219 SQL-managed rows, plus four Django user accounts and framework data) as the initial baseline; the report’s 424 original rows are a historical reference, not the current seed. Add targeted fixtures for meaningful Q1–Q6 results (e.g. Q2 needs repeat passengers on completed trips); keep larger synthetic benchmark data in a separate database. Example target: 500 sequential nonoverlapping trips over years, 300–500 rooms (benchmark only), 50k passengers, 30–50k groups, 100k memberships/assignments, 100–200k eligible package purchases, 60–150k payments; adapt sizes/time and ensure 9999 group limit per trip, original ID range, occupancy, age, no overlapping schedule. Preserve catalog semantics; no production data. Seed deterministic RNG, document distribution and dates; enough completed and future trips, selective queries, valid balances. Original actual counts and synthetic counts reported separately.

Experiments:
- Q1 compare trip-room index absent/present, same eligible trip and inputs, verify identical sorted result. `EXPLAIN FORMAT=JSON`, `EXPLAIN ANALYZE` (executes SELECT), inspect index access and actual rows/loops. Do not drop PK/FK-required indexes; choose removable candidate or separate benchmark copy.
- Q3 correlated subquery vs preaggregated `(TRIP_ID,STATEROOM_NO)` counts joined to offered rooms, same result including zero occupied. Compare loops, rows, timings.
- Q5 group-specific aggregate query before/after useful index and pushed predicates; compare correct balances including multiple payments and packages.
- Optional Q2 IN subquery vs simple grouped HAVING, equality check; no claim one necessarily faster.

Run ANALYZE TABLE after load/index changes; record server version, hardware, data size, session variables, query params, warm-up, at least 30 warm repeated executions per condition (same setup), median and p95 latency, actual/estimated rows, loops, scan/seek, join order, sort/temp tables, storage/write overhead. Record raw timings and plans; explain changes even if no improvement. Do not invent results. Show actual chart from measurements in report. Keep benchmark scripts separate from application and original seed. Demo six Qs actual SQL/results/business purpose plus transaction races, named lock and payment idempotency. Evidence of SQL injection protection, XSS/CSRF, permissions, deadlock/timeout and rollback. See roadmap DB/ANA/QA tasks.
