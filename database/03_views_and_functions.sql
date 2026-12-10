-- CARE Cruise Line | Part 2 | 03_views_and_functions.sql
-- Shared derived views and scalar functions (docs/04 O1, Q5). Target: MySQL 8.4.
--
-- Applied by Django migrations in backend/schema/ (schema.sqlfile.definitions parses this
-- file and each migration applies the named objects it lists). The DELIMITER lines keep
-- the file runnable in the mysql CLI too.
--
-- Rules:
-- - One CREATE per object. Views use CREATE OR REPLACE; to change a function, edit it
--   here AND add a new migration that drops and re-creates it.
-- - Views and functions are SQL SECURITY INVOKER: they run with the caller's privileges
--   (care_app), never the creator's (docs/04 O6). Grant SELECT on new views in grants.sql.
-- - Functions declare accurate characteristics (DETERMINISTIC / NO SQL / READS SQL DATA).
-- - No ORDER BY in views; callers sort.

DELIMITER $$

-- Trip endpoints and nights derived from the itinerary (first/last STOP_SEQ, not insertion
-- order). Incomplete drafts may have NULL summary fields; NIGHTS needs at least 2 stops.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW GSC_V_TRIP_SUMMARY AS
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
       COALESCE(b.stop_count, 0) AS STOP_COUNT,
       CASE WHEN b.stop_count >= 2 THEN DATEDIFF(l.ARRIVAL_DT, f.DEPARTURE_DT) END AS NIGHTS
FROM GSC_TRIP t
LEFT JOIN bounds b ON b.TRIP_ID = t.TRIP_ID
LEFT JOIN GSC_TRIP_PORT_STOP f ON f.TRIP_ID = t.TRIP_ID AND f.STOP_SEQ = b.first_seq
LEFT JOIN GSC_TRIP_PORT_STOP l ON l.TRIP_ID = t.TRIP_ID AND l.STOP_SEQ = b.last_seq
LEFT JOIN GSC_PORT p ON p.PORT_ID = f.PORT_ID
LEFT JOIN GSC_PORT q ON q.PORT_ID = l.PORT_ID
$$

-- Billing for every RESERVED group: the single source of truth for totals, paid and
-- balance (docs/01 B7, docs/04 Q5). Room charges, package charges and payments are
-- aggregated SEPARATELY and then joined, so one-to-many rows never multiply (fan-out).
-- All group joins use BOTH TRIP_ID and GROUP_NO. Total_Due is NULL (status INVALID) when
-- a room, fare, age or nights value is missing, instead of silently billing zero.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW GSC_V_GROUP_BALANCE AS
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
 SELECT g.TRIP_ID, g.GROUP_NO, g.BOOKED_BY_USER_ID, t.TRIP_NAME,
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
 LEFT JOIN room_charges r ON r.TRIP_ID = g.TRIP_ID AND r.GROUP_NO = g.GROUP_NO
 LEFT JOIN package_charges k ON k.TRIP_ID = g.TRIP_ID AND k.GROUP_NO = g.GROUP_NO
 LEFT JOIN payment_totals p ON p.TRIP_ID = g.TRIP_ID AND p.GROUP_NO = g.GROUP_NO
 WHERE g.BOOKING_STATUS = 'RESERVED'
)
SELECT TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, TRIP_NAME, Member_Count,
       ROUND(Room_Total, 2) AS Room_Total, ROUND(Package_Total, 2) AS Package_Total,
       Total_Due, ROUND(Paid, 2) AS Paid, ROUND(Total_Due - Paid, 2) AS Outstanding_Balance,
       CASE WHEN Total_Due IS NULL THEN 'INVALID'
            WHEN Paid > Total_Due THEN 'OVERPAID' WHEN Paid = Total_Due THEN 'FULLY PAID'
            WHEN Paid = 0 THEN 'UNPAID' ELSE 'PARTIAL' END AS Payment_Status
FROM group_totals
$$

-- Completed years of age on a date (age is computed at the first sailing date, docs/01 B5).
CREATE FUNCTION GSC_FN_AGE_AT_DATE(p_dob DATE, p_date DATE)
RETURNS INT
DETERMINISTIC NO SQL SQL SECURITY INVOKER
RETURN TIMESTAMPDIFF(YEAR, p_dob, p_date)
$$

-- Package charge for one passenger: price x nights (PER_NIGHT) or price once (PER_TRIP).
-- NULL for invalid input so callers can flag the bill instead of charging zero.
CREATE FUNCTION GSC_FN_PACKAGE_CHARGE(p_price DECIMAL(8,2), p_basis VARCHAR(10), p_nights INT)
RETURNS DECIMAL(14,2)
DETERMINISTIC NO SQL SQL SECURITY INVOKER
RETURN CASE WHEN p_price > 0 AND p_nights >= 1 THEN
  CASE p_basis WHEN 'PER_NIGHT' THEN p_price * p_nights
               WHEN 'PER_TRIP' THEN p_price ELSE NULL END
END
$$

DELIMITER ;
