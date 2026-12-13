-- CARE Cruise Line | Part 2 | 05_analytics_queries.sql
-- The six assessed business SQLs (docs/04 O2, docs/01 B9) and the queries behind the
-- analytics charts (docs/03 F8). Target: MySQL 8.4. Read-only: SELECT statements only.
--
-- Shared file: each owner keeps to their own section.
--   Q1-Q4  operational reports and package chart (Ops / Admin)     -- ANA-01/ANA-02, Shwetanshu
--   Q5-Q6  financial reports and finance charts (Finance / Admin)  -- ANA-01/ANA-02, Crosve
--
-- How the website runs these (payments/analytics.py):
-- - Each query starts with a line "-- name: <NAME>" and ends with ";". The page runs the
--   text between them exactly as written, so the SQL in the report and in the mysql
--   client is the SQL behind the page. The page shows results only, not the SQL.
-- - Inputs are MySQL user variables (@trip_id, @date_from, ...). The website sets them
--   first with ONE bound statement, e.g. SET @trip_id = %s, so user input never becomes
--   SQL text. NULL means "no filter".
-- - Comment lines inside a block are not part of the query. Do not use the % character in
--   a query (the driver would treat it as a placeholder); write DATE_FORMAT-style output
--   with YEAR()/MONTH()/LPAD() instead.
--
-- To run one by hand (as care_app or care_migrator), set its variables, then paste it:
--   SET @trip_id = 101, @min_beds = 2;            -- Q1 (@trip_id alone: Q3)
--   SET @trip_id = NULL;                          -- Q5, FIN_PAYMENT_STATUS
--   SET @date_from = NULL, @date_to = NULL;       -- Q6, FIN_MONTHLY_CASH ('2026-12-01' etc.)


-- =======================================================================================
-- Q1 - Multi-table join: available offered staterooms (docs/04 O2 Q1)
-- Business question: which rooms on an open future cruise can sleep the requested number
-- of paying-age travelers (5+), and what is their nightly and whole-trip per-guest rate?
-- Supports availability search and booking; it does not reserve anything.
-- Inputs: @trip_id, @min_beds (beds needed, 1-6).
-- =======================================================================================
-- name: Q1_AVAILABLE_ROOMS
SELECT r.STATEROOM_NO AS Room_No, rt.TYPE_NAME AS Room_Type,
       ss.SIDE_NAME AS Ship_Side, r.FLOOR_NO AS Deck,
       rt.NUM_BED AS Beds, tp.PRICE AS Nightly_Per_Guest,
       ts.NIGHTS AS Nights, ROUND(tp.PRICE * ts.NIGHTS, 2) AS Trip_Per_Guest
FROM GSC_STATEROOM r
JOIN GSC_STATEROOM_TYPE rt ON rt.STATEROOM_TYPE_ID = r.TYPE_ID
JOIN GSC_SHIP_SIDE ss ON ss.SIDE_CODE = r.SIDE_CODE
JOIN GSC_TRIP_STATEROOM_PRICE tp ON tp.TYPE_ID = r.TYPE_ID AND tp.SIDE_CODE = r.SIDE_CODE
JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = tp.TRIP_ID
WHERE ts.TRIP_ID = @trip_id AND ts.TRIP_STATUS = 'OPEN'
  AND ts.BOARDING_START > UTC_TIMESTAMP() AND rt.NUM_BED >= @min_beds
  AND NOT EXISTS (
    SELECT 1 FROM GSC_ROOM_ASSIGNMENT ra
    WHERE ra.TRIP_ID = ts.TRIP_ID AND ra.STATEROOM_NO = r.STATEROOM_NO
  )
ORDER BY tp.PRICE, rt.NUM_BED, ss.PRICE_ORDER, r.STATEROOM_NO;


-- =======================================================================================
-- Q2 - Multi-row subquery: repeat completed-reservation passengers (docs/04 O2 Q2)
-- Business question: which passengers have at least two completed cruise reservations?
-- A proxy for repeat business, not proof that they boarded. Canceled reservations and
-- cruises that are not COMPLETED do not count.
-- =======================================================================================
-- name: Q2_REPEAT_GUESTS
SELECT p.PASSENGER_ID AS Passenger_ID,
       CONCAT_WS(' ', p.FIRST_NAME, p.MIDDLE_NAME, p.LAST_NAME) AS Passenger,
       COUNT(DISTINCT gm.TRIP_ID) AS Completed_Trips
FROM GSC_PASSENGER p
JOIN GSC_GROUP_MEMBER gm ON gm.PASSENGER_ID = p.PASSENGER_ID
JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = gm.TRIP_ID AND g.GROUP_NO = gm.GROUP_NO
JOIN GSC_TRIP t ON t.TRIP_ID = gm.TRIP_ID
WHERE g.BOOKING_STATUS = 'RESERVED' AND t.TRIP_STATUS = 'COMPLETED'
  AND p.PASSENGER_ID IN (
    SELECT gm2.PASSENGER_ID
    FROM GSC_GROUP_MEMBER gm2
    JOIN GSC_TRIP_GROUP g2 ON g2.TRIP_ID = gm2.TRIP_ID AND g2.GROUP_NO = gm2.GROUP_NO
    JOIN GSC_TRIP t2 ON t2.TRIP_ID = gm2.TRIP_ID
    WHERE g2.BOOKING_STATUS = 'RESERVED' AND t2.TRIP_STATUS = 'COMPLETED'
    GROUP BY gm2.PASSENGER_ID
    HAVING COUNT(DISTINCT gm2.TRIP_ID) >= 2
  )
GROUP BY p.PASSENGER_ID, p.FIRST_NAME, p.MIDDLE_NAME, p.LAST_NAME
ORDER BY Completed_Trips DESC, Passenger, Passenger_ID;


-- =======================================================================================
-- Q3 - Correlated subquery: bed utilization (docs/04 O2 Q3)
-- Business question: on a published cruise, how many paying-age beds are used in each
-- offered room, and what percentage? A room taken by one group may still have empty beds,
-- which are not sellable. Guests under 5 do not use a bed.
-- Input: @trip_id.
-- =======================================================================================
-- name: Q3_BED_UTILIZATION
WITH utilization AS (
  SELECT r.STATEROOM_NO AS Room_No, rt.TYPE_NAME AS Room_Type, rt.NUM_BED AS Beds,
         (SELECT COUNT(*) FROM GSC_ROOM_ASSIGNMENT ra
          JOIN GSC_PASSENGER p ON p.PASSENGER_ID = ra.PASSENGER_ID
          WHERE ra.TRIP_ID = ts.TRIP_ID AND ra.STATEROOM_NO = r.STATEROOM_NO
            AND TIMESTAMPDIFF(YEAR, p.DOB, DATE(ts.SAIL_DT)) >= 5) AS Used_Beds
  FROM GSC_STATEROOM r
  JOIN GSC_STATEROOM_TYPE rt ON rt.STATEROOM_TYPE_ID = r.TYPE_ID
  JOIN GSC_TRIP_STATEROOM_PRICE tp ON tp.TYPE_ID = r.TYPE_ID AND tp.SIDE_CODE = r.SIDE_CODE
  JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = tp.TRIP_ID
  WHERE ts.TRIP_ID = @trip_id AND ts.TRIP_STATUS IN ('OPEN', 'CLOSED', 'COMPLETED')
)
SELECT Room_No, Room_Type, Beds, Used_Beds,
       ROUND(100.0 * Used_Beds / NULLIF(Beds, 0), 2) AS Utilization_Pct
FROM utilization
ORDER BY Utilization_Pct DESC, Room_No;


-- =======================================================================================
-- Q4 - Set operator: package cross-selling (docs/04 O2 Q4)
-- Business question: which passengers bought both a per-night and a per-trip package on
-- the SAME cruise? INTERSECT on (passenger, trip) pairs, so a per-night package on one
-- cruise and a per-trip package on another do not count.
-- =======================================================================================
-- name: Q4_PACKAGE_CROSS_SELL
WITH both_basis AS (
  SELECT pp.PASSENGER_ID, pp.TRIP_ID FROM GSC_PASSENGER_PKG pp
  JOIN GSC_PKG k ON k.PACKAGE_ID = pp.PACKAGE_ID
  WHERE k.CHARGE_BASIS = 'PER_NIGHT'
  INTERSECT
  SELECT pp.PASSENGER_ID, pp.TRIP_ID FROM GSC_PASSENGER_PKG pp
  JOIN GSC_PKG k ON k.PACKAGE_ID = pp.PACKAGE_ID
  WHERE k.CHARGE_BASIS = 'PER_TRIP'
)
SELECT b.PASSENGER_ID AS Passenger_ID,
       CONCAT_WS(' ', p.FIRST_NAME, p.LAST_NAME) AS Passenger,
       b.TRIP_ID AS Trip_ID, t.TRIP_NAME AS Cruise
FROM both_basis b
JOIN GSC_PASSENGER p ON p.PASSENGER_ID = b.PASSENGER_ID
JOIN GSC_TRIP t ON t.TRIP_ID = b.TRIP_ID
ORDER BY Trip_ID, Passenger, Passenger_ID;


-- =======================================================================================
-- Operational chart (ANA-02; docs/03 F8 "package popularity")
-- =======================================================================================

-- Packages sold on active reservations, every package listed (zero when none sold).
-- Canceling a reservation deletes its package rows, so only active ones remain.
-- name: OPS_PACKAGE_SALES
SELECT k.PACKAGE_ID AS Package_ID, k.PACKAGE_NAME AS Package,
       k.CHARGE_BASIS AS Charge_Basis, COUNT(pp.PASSENGER_ID) AS Sold
FROM GSC_PKG k
LEFT JOIN GSC_PASSENGER_PKG pp ON pp.PACKAGE_ID = k.PACKAGE_ID
GROUP BY k.PACKAGE_ID, k.PACKAGE_NAME, k.CHARGE_BASIS
ORDER BY Sold DESC, Package_ID;


-- =======================================================================================
-- Q5 - WITH / CTE: reservation billing and outstanding balance (docs/04 O2 Q5)
-- Business question: how much is due, paid and outstanding for each active reservation,
-- and which bills are invalid? Collection priorities: largest balance first.
-- Room charges, package charges and payments are aggregated SEPARATELY in their own CTEs
-- and then joined on BOTH key parts, so one-to-many rows never multiply each other
-- (fan-out). A missing room, fare, age or nights value makes Total_Due NULL and the
-- status INVALID rather than silently billing zero. Same formula as GSC_V_GROUP_BALANCE.
-- Input: @trip_id (NULL = every cruise).
-- =======================================================================================
-- name: Q5_RESERVATION_BALANCES
WITH room_charges AS (
  SELECT gm.TRIP_ID, gm.GROUP_NO, COUNT(*) AS Member_Count,
         SUM(CASE WHEN TIMESTAMPDIFF(YEAR, p.DOB, DATE(ts.SAIL_DT)) >= 5
                  THEN tp.PRICE * ts.NIGHTS ELSE 0 END) AS Room_Total,
         SUM(CASE WHEN ra.STATEROOM_NO IS NULL OR tp.PRICE IS NULL
                    OR ts.NIGHTS IS NULL OR ts.NIGHTS < 1 OR ts.SAIL_DT IS NULL
                    OR p.DOB > DATE(ts.SAIL_DT) THEN 1 ELSE 0 END) AS Invalid_Rooms
  FROM GSC_GROUP_MEMBER gm
  JOIN GSC_PASSENGER p ON p.PASSENGER_ID = gm.PASSENGER_ID
  JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = gm.TRIP_ID
  LEFT JOIN GSC_ROOM_ASSIGNMENT ra ON ra.TRIP_ID = gm.TRIP_ID AND ra.PASSENGER_ID = gm.PASSENGER_ID
  LEFT JOIN GSC_STATEROOM r ON r.STATEROOM_NO = ra.STATEROOM_NO
  LEFT JOIN GSC_TRIP_STATEROOM_PRICE tp ON tp.TRIP_ID = gm.TRIP_ID
         AND tp.TYPE_ID = r.TYPE_ID AND tp.SIDE_CODE = r.SIDE_CODE
  GROUP BY gm.TRIP_ID, gm.GROUP_NO
), package_charges AS (
  SELECT gm.TRIP_ID, gm.GROUP_NO,
         SUM(CASE k.CHARGE_BASIS WHEN 'PER_NIGHT' THEN k.PRICE * ts.NIGHTS
                                 WHEN 'PER_TRIP' THEN k.PRICE END) AS Package_Total,
         SUM(CASE WHEN ts.NIGHTS IS NULL OR ts.NIGHTS < 1 OR ts.SAIL_DT IS NULL
                   OR TIMESTAMPDIFF(YEAR, p.DOB, DATE(ts.SAIL_DT)) < k.MIN_AGE
                   OR k.CHARGE_BASIS NOT IN ('PER_NIGHT', 'PER_TRIP') THEN 1 ELSE 0 END) AS Invalid_Packages
  FROM GSC_PASSENGER_PKG pp
  JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = pp.TRIP_ID AND gm.PASSENGER_ID = pp.PASSENGER_ID
  JOIN GSC_PKG k ON k.PACKAGE_ID = pp.PACKAGE_ID
  JOIN GSC_PASSENGER p ON p.PASSENGER_ID = pp.PASSENGER_ID
  JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = gm.TRIP_ID
  GROUP BY gm.TRIP_ID, gm.GROUP_NO
), payment_totals AS (
  SELECT TRIP_ID, GROUP_NO, SUM(PAYMENT_AMOUNT) AS Paid
  FROM GSC_PAYMENT GROUP BY TRIP_ID, GROUP_NO
), group_totals AS (
  SELECT g.TRIP_ID, g.GROUP_NO, t.TRIP_NAME, u.username AS Customer,
         COALESCE(r.Member_Count, 0) AS Member_Count,
         COALESCE(r.Room_Total, 0) AS Room_Total,
         COALESCE(k.Package_Total, 0) AS Package_Total,
         COALESCE(p.Paid, 0) AS Paid,
         CASE WHEN r.Member_Count IS NULL OR r.Invalid_Rooms > 0
                   OR COALESCE(k.Invalid_Packages, 0) > 0
                   OR t.TRIP_STATUS NOT IN ('OPEN', 'CLOSED', 'COMPLETED') THEN NULL
              ELSE ROUND(r.Room_Total + COALESCE(k.Package_Total, 0), 2) END AS Total_Due
  FROM GSC_TRIP_GROUP g
  JOIN GSC_TRIP t ON t.TRIP_ID = g.TRIP_ID
  LEFT JOIN GSC_USER u ON u.id = g.BOOKED_BY_USER_ID
  LEFT JOIN room_charges r ON r.TRIP_ID = g.TRIP_ID AND r.GROUP_NO = g.GROUP_NO
  LEFT JOIN package_charges k ON k.TRIP_ID = g.TRIP_ID AND k.GROUP_NO = g.GROUP_NO
  LEFT JOIN payment_totals p ON p.TRIP_ID = g.TRIP_ID AND p.GROUP_NO = g.GROUP_NO
  WHERE g.BOOKING_STATUS = 'RESERVED'
    AND (@trip_id IS NULL OR g.TRIP_ID = @trip_id)
)
SELECT CONCAT('CARE-', LPAD(TRIP_ID, 4, '0'), '-', LPAD(GROUP_NO, 4, '0')) AS Reservation,
       TRIP_ID AS Trip_ID, GROUP_NO AS Group_No, TRIP_NAME AS Cruise, Customer,
       Member_Count AS Travelers,
       ROUND(Room_Total, 2) AS Room_Total, ROUND(Package_Total, 2) AS Package_Total,
       Total_Due, ROUND(Paid, 2) AS Paid,
       ROUND(Total_Due - Paid, 2) AS Outstanding_Balance,
       CASE WHEN Total_Due IS NULL THEN 'INVALID'
            WHEN Paid > Total_Due THEN 'OVERPAID'
            WHEN Paid = Total_Due THEN 'FULLY PAID'
            WHEN Paid = 0 THEN 'UNPAID'
            ELSE 'PARTIAL' END AS Payment_Status
FROM group_totals
ORDER BY Outstanding_Balance DESC, Trip_ID, Group_No;


-- =======================================================================================
-- Q6 - Top N: top five cruises by cash collected (docs/04 O2 Q6)
-- Business question: which five published cruises have collected the most USD from
-- reservation payments? Cash receipts, NOT profit or recognized revenue. Cruises with no
-- payments are included (LEFT JOINs) and ties are broken by trip id.
-- Inputs: @date_from, @date_to (payment date window in UTC, both days included; NULL =
-- no limit). The window is in the payment JOIN condition, so a cruise with no payments in
-- the window still appears with zero.
-- =======================================================================================
-- name: Q6_TOP_CRUISES_BY_CASH
SELECT ts.TRIP_ID AS Trip_ID, ts.TRIP_NAME AS Cruise,
       ts.START_PORT AS Departure_Port, ts.NIGHTS AS Nights,
       COUNT(DISTINCT g.GROUP_NO) AS Reservations,
       COUNT(p.PAYMENT_ID) AS Payment_Transactions,
       ROUND(COALESCE(SUM(p.PAYMENT_AMOUNT), 0), 2) AS Cash_Collected
FROM GSC_V_TRIP_SUMMARY ts
LEFT JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = ts.TRIP_ID AND g.BOOKING_STATUS = 'RESERVED'
LEFT JOIN GSC_PAYMENT p ON p.TRIP_ID = g.TRIP_ID AND p.GROUP_NO = g.GROUP_NO
      AND (@date_from IS NULL OR p.PAYMENT_DATE >= @date_from)
      AND (@date_to IS NULL OR p.PAYMENT_DATE < @date_to + INTERVAL 1 DAY)
WHERE ts.TRIP_STATUS IN ('OPEN', 'CLOSED', 'COMPLETED')
GROUP BY ts.TRIP_ID, ts.TRIP_NAME, ts.START_PORT, ts.NIGHTS
ORDER BY Cash_Collected DESC, Trip_ID
LIMIT 5;


-- =======================================================================================
-- Finance charts (ANA-02; docs/03 F8 "monthly cash, payment status")
-- =======================================================================================

-- Cash collected per calendar month (UTC). Receipts, not revenue.
-- Inputs: @date_from, @date_to (NULL = no limit).
-- name: FIN_MONTHLY_CASH
SELECT CONCAT(YEAR(PAYMENT_DATE), '-', LPAD(MONTH(PAYMENT_DATE), 2, '0')) AS Month,
       COUNT(*) AS Payments,
       ROUND(SUM(PAYMENT_AMOUNT), 2) AS Cash_Collected
FROM GSC_PAYMENT
WHERE (@date_from IS NULL OR PAYMENT_DATE >= @date_from)
  AND (@date_to IS NULL OR PAYMENT_DATE < @date_to + INTERVAL 1 DAY)
GROUP BY Month
ORDER BY Month;

-- Active reservations by payment status, from the shared billing view.
-- Input: @trip_id (NULL = every cruise).
-- name: FIN_PAYMENT_STATUS
SELECT b.Payment_Status AS Payment_Status,
       COUNT(*) AS Reservations,
       ROUND(COALESCE(SUM(b.Total_Due), 0), 2) AS Total_Due,
       ROUND(SUM(b.Paid), 2) AS Paid,
       ROUND(SUM(CASE WHEN b.Outstanding_Balance > 0 THEN b.Outstanding_Balance ELSE 0 END), 2) AS Outstanding
FROM GSC_V_GROUP_BALANCE b
WHERE (@trip_id IS NULL OR b.TRIP_ID = @trip_id)
GROUP BY b.Payment_Status
ORDER BY FIELD(b.Payment_Status, 'UNPAID', 'PARTIAL', 'FULLY PAID', 'OVERPAID', 'INVALID');
