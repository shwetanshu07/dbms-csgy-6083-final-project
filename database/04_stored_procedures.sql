-- CARE Cruise Line | Part 2 | 04_stored_procedures.sql
-- Business stored procedures (docs/04 O3-O6). Target: MySQL 8.4.
--
-- Shared file: booking (CUS-04, CUS-05), trip (OPS-02 to OPS-04), payment (PAY-01) and
-- standard pricing (ADM-02) procedures all live here. Each owner adds procedures in their
-- own section below and ships them with their own migration in backend/schema/migrations/.
--
-- Applied by Django migrations, not run by hand: schema.sqlfile.definitions() parses this
-- file and each migration applies only the procedures it lists by name (see
-- 0002_views_and_functions.py for the pattern). The DELIMITER lines keep the file runnable
-- in the mysql CLI too.
--
-- Migration numbering (avoids "Conflicting migrations detected" after merges):
-- - Name the migration after its task, e.g. 0003_booking_procedures.py.
-- - Before opening a PR into dev, pull dev and check the latest file in
--   backend/schema/migrations/. Use the next number and depend on that latest migration.
-- - If someone merges a migration with the same number first, rename yours to the next
--   number and change its dependency before merging. Never edit a migration that is
--   already on dev: to change a procedure, add a new migration that drops and re-creates it.
--
-- Rules for every procedure (docs/04 O6, AGENTS.md):
-- - CREATE PROCEDURE GSC_SP_<NAME> ... SQL SECURITY INVOKER. It runs with care_app's table
--   grants. care_app already has database-wide EXECUTE (docker/mysql-init), so no
--   grants.sql change is needed to call a new procedure.
-- - Never COMMIT or ROLLBACK. The Django service owns the transaction: call through
--   core.db.call_procedure inside core.transactions.run_transaction.
-- - Reject with SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '<stable_code>: <safe message>'.
--   core.db.translate_db_error turns it into BusinessRuleViolation (HTTP 409).
-- - actor_id is always the logged-in user's id passed by the server, never client input.
-- - Lock order: trip row(s) ascending -> group -> passengers (docs/04 O5).
-- - Bound parameters only; no dynamic SQL built from input.

DELIMITER $$

-- ---------------------------------------------------------------------------------------
-- Booking (owner: Booking and Customer; roadmap CUS-04, CUS-05)
--
-- Called by the website (bookings/booking.py), each inside run_transaction:
--   GSC_SP_CREATE_BOOKING   confirm a new reservation (CUS-04)
--   GSC_SP_CANCEL_BOOKING   cancel an unpaid reservation (CUS-05)
--   GSC_SP_ADD_PACKAGES     add packages to a reservation, paid or not (CUS-05)
--   GSC_SP_EDIT_BOOKING     replace an unpaid reservation's travelers, rooms, packages (CUS-05)
-- Shared steps, called only by the procedures above, so each rule exists once:
--   GSC_SP_LOCK_OWN_GROUP   lock trip then group; owner, active, before boarding
--   GSC_SP_CHECK_MEMBERS    travelers and rooms (ownership, adult, rooms free, beds)
--   GSC_SP_CHECK_PACKAGES   package list (well formed, members only, age)
--   GSC_FN_GROUP_SNAPSHOT   a group's members, rooms, packages and total as JSON (audit)
--
-- JSON inputs, as built by bookings/booking.py:
--   members   [{"passenger_id": 3, "room_no": 902}, ...]
--   packages  [{"passenger_id": 3, "package_id": 1}, ...]
-- ---------------------------------------------------------------------------------------

-- A group's current contents, for audit "before" snapshots (docs/01 B8: a cancellation
-- snapshot must keep room, member and package details). Same JSON shape as the inputs.
CREATE FUNCTION GSC_FN_GROUP_SNAPSHOT(p_trip_id INT, p_group_no INT)
RETURNS JSON
READS SQL DATA
SQL SECURITY INVOKER
COMMENT 'CUS-05: members, rooms, packages and total of one group as JSON'
BEGIN
    RETURN JSON_OBJECT(
        'members', (
            SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('passenger_id', gm.PASSENGER_ID,
                                                      'room_no', ra.STATEROOM_NO)), JSON_ARRAY())
              FROM GSC_GROUP_MEMBER gm
              LEFT JOIN GSC_ROOM_ASSIGNMENT ra
                     ON ra.TRIP_ID = gm.TRIP_ID AND ra.PASSENGER_ID = gm.PASSENGER_ID
             WHERE gm.TRIP_ID = p_trip_id AND gm.GROUP_NO = p_group_no),
        'packages', (
            SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('passenger_id', pp.PASSENGER_ID,
                                                      'package_id', pp.PACKAGE_ID)), JSON_ARRAY())
              FROM GSC_PASSENGER_PKG pp
              JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = pp.TRIP_ID AND gm.PASSENGER_ID = pp.PASSENGER_ID
             WHERE gm.TRIP_ID = p_trip_id AND gm.GROUP_NO = p_group_no),
        'total_due', (
            SELECT Total_Due FROM GSC_V_GROUP_BALANCE
             WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no)
    );
END
$$

-- Travelers and rooms for a new booking (p_group_no NULL) or an edit of p_group_no.
-- The caller must already hold the trip row lock. Locks the travelers (docs/04 O5 order:
-- trip, group, passengers). The group being edited does not count against itself:
-- its own travelers and rooms stay allowed.
CREATE PROCEDURE GSC_SP_CHECK_MEMBERS(
    IN p_actor_id BIGINT,
    IN p_trip_id INT,
    IN p_sail_date DATE,
    IN p_members JSON,
    IN p_group_no INT
)
READS SQL DATA
SQL SECURITY INVOKER
COMMENT 'CUS-04/05: traveler and room rules shared by create and edit'
BEGIN
    DECLARE v_members INT;
    DECLARE v_n INT;
    DECLARE v_bad INT;
    DECLARE v_room INT;
    DECLARE v_name VARCHAR(81);
    DECLARE v_msg VARCHAR(128);

    -- Shape: a non-empty list, no missing ids, nobody twice. Malformed input is rejected,
    -- never silently cleaned up (docs/04 O6).
    IF p_members IS NULL OR JSON_TYPE(p_members) <> 'ARRAY' OR JSON_LENGTH(p_members) = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'no_members: Choose at least one traveler.';
    END IF;
    SELECT COUNT(*), COUNT(DISTINCT m.passenger_id), SUM(m.passenger_id IS NULL OR m.room_no IS NULL)
      INTO v_members, v_n, v_bad
      FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m;
    IF v_bad > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'bad_request: The booking request is malformed.';
    END IF;
    IF v_n <> v_members THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'duplicate_member: A traveler is listed twice.';
    END IF;

    -- Own travelers only; lock them so a profile edit or delete cannot run in between.
    SELECT COUNT(*) INTO v_n FROM GSC_PASSENGER p
     WHERE p.MANAGED_BY_USER_ID = p_actor_id
       AND p.PASSENGER_ID IN (SELECT m.passenger_id FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m)
     FOR UPDATE;
    IF v_n <> v_members THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'not_your_traveler: You can only book your own travelers.';
    END IF;

    SELECT SUM(p.DOB > p_sail_date), SUM(GSC_FN_AGE_AT_DATE(p.DOB, p_sail_date) >= 18)
      INTO v_bad, v_n
      FROM GSC_PASSENGER p JOIN JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m ON m.passenger_id = p.PASSENGER_ID;
    IF v_bad > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'born_after_sailing: A traveler is born after this cruise sails.';
    END IF;
    IF v_n = 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'no_adult: Each reservation needs a traveler aged 18 or over at sailing.';
    END IF;

    -- Nobody may be in two groups on one trip. Canceled groups have no members left.
    SELECT CONCAT(p.FIRST_NAME, ' ', p.LAST_NAME) INTO v_name
      FROM GSC_GROUP_MEMBER gm
      JOIN JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m ON m.passenger_id = gm.PASSENGER_ID
      JOIN GSC_PASSENGER p ON p.PASSENGER_ID = gm.PASSENGER_ID
     WHERE gm.TRIP_ID = p_trip_id AND (p_group_no IS NULL OR gm.GROUP_NO <> p_group_no)
     ORDER BY gm.PASSENGER_ID LIMIT 1;
    IF v_name IS NOT NULL THEN
        SET v_msg = LEFT(CONCAT('already_on_trip: ', v_name, ' is already booked on this cruise.'), 128);
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;

    -- Rooms: offered on this trip (has a fare), not used by another active group, and no
    -- more guests aged 5+ than beds. Under-5s need a room but no bed.
    SELECT MIN(m.room_no) INTO v_room
      FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m
      LEFT JOIN GSC_STATEROOM r ON r.STATEROOM_NO = m.room_no
      LEFT JOIN GSC_TRIP_STATEROOM_PRICE tp
             ON tp.TRIP_ID = p_trip_id AND tp.TYPE_ID = r.TYPE_ID AND tp.SIDE_CODE = r.SIDE_CODE
     WHERE tp.PRICE IS NULL;
    IF v_room IS NOT NULL THEN
        SET v_msg = CONCAT('room_not_offered: Room ', v_room, ' is not offered on this cruise.');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;

    SELECT MIN(ra.STATEROOM_NO) INTO v_room
      FROM GSC_ROOM_ASSIGNMENT ra
      JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = ra.TRIP_ID AND gm.PASSENGER_ID = ra.PASSENGER_ID
      JOIN GSC_TRIP_GROUP g ON g.GROUP_NO = gm.GROUP_NO AND g.TRIP_ID = gm.TRIP_ID
     WHERE ra.TRIP_ID = p_trip_id AND g.BOOKING_STATUS = 'RESERVED'
       AND (p_group_no IS NULL OR g.GROUP_NO <> p_group_no)
       AND ra.STATEROOM_NO IN (SELECT m.room_no FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m);
    IF v_room IS NOT NULL THEN
        SET v_msg = CONCAT('room_taken: Room ', v_room, ' was just booked by someone else. Choose another room.');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;

    SELECT MIN(x.room_no) INTO v_room
      FROM (SELECT m.room_no,
                   SUM(GSC_FN_AGE_AT_DATE(p.DOB, p_sail_date) >= 5) AS paying_guests,
                   MAX(t.NUM_BED) AS beds
              FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m
              JOIN GSC_PASSENGER p ON p.PASSENGER_ID = m.passenger_id
              JOIN GSC_STATEROOM r ON r.STATEROOM_NO = m.room_no
              JOIN GSC_STATEROOM_TYPE t ON t.STATEROOM_TYPE_ID = r.TYPE_ID
             GROUP BY m.room_no) AS x
     WHERE x.paying_guests > x.beds;
    IF v_room IS NOT NULL THEN
        SET v_msg = CONCAT('room_capacity: Room ', v_room, ' does not have enough beds for guests aged 5 or over.');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END
$$

-- Packages: well formed, each for one of p_members, at most once each, existing, and the
-- traveler is old enough at sailing (docs/01 B6). Does not check what is already owned.
CREATE PROCEDURE GSC_SP_CHECK_PACKAGES(
    IN p_sail_date DATE,
    IN p_members JSON,
    IN p_packages JSON
)
READS SQL DATA
SQL SECURITY INVOKER
COMMENT 'CUS-04/05: package rules shared by create, edit and add packages'
BEGIN
    DECLARE v_rows INT;
    DECLARE v_n INT;
    DECLARE v_bad INT;

    IF p_packages IS NULL OR JSON_TYPE(p_packages) <> 'ARRAY' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'bad_request: The booking request is malformed.';
    END IF;
    SELECT COUNT(*), COUNT(DISTINCT k.passenger_id, k.package_id), SUM(k.passenger_id IS NULL OR k.package_id IS NULL)
      INTO v_rows, v_n, v_bad
      FROM JSON_TABLE(p_packages, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', package_id INT PATH '$.package_id')) AS k;
    IF v_bad > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'bad_request: The booking request is malformed.';
    END IF;
    IF v_n <> v_rows THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'duplicate_package: A package is listed twice for one traveler.';
    END IF;
    SELECT COUNT(*) INTO v_bad
      FROM JSON_TABLE(p_packages, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', package_id INT PATH '$.package_id')) AS k
     WHERE k.passenger_id NOT IN (SELECT m.passenger_id FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m);
    IF v_bad > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'package_not_member: Packages can only be added for travelers on this booking.';
    END IF;
    SELECT SUM(pk.PACKAGE_ID IS NULL) INTO v_bad
      FROM JSON_TABLE(p_packages, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', package_id INT PATH '$.package_id')) AS k LEFT JOIN GSC_PKG pk ON pk.PACKAGE_ID = k.package_id;
    IF v_bad > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'package_not_found: A chosen package does not exist.';
    END IF;
    SELECT COUNT(*) INTO v_bad
      FROM JSON_TABLE(p_packages, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', package_id INT PATH '$.package_id')) AS k
      JOIN GSC_PKG pk ON pk.PACKAGE_ID = k.package_id
      JOIN GSC_PASSENGER p ON p.PASSENGER_ID = k.passenger_id
     WHERE GSC_FN_AGE_AT_DATE(p.DOB, p_sail_date) < pk.MIN_AGE;
    IF v_bad > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'package_age: A traveler is too young for a package they chose.';
    END IF;
END
$$

-- Lock an existing reservation for a change (docs/01 B5, docs/04 O5): trip row, then the
-- group row, both FOR UPDATE. Only the owner, an active customer, may change it; another
-- customer's group looks the same as a missing one. Changes stop once boarding starts or
-- the trip is no longer OPEN or CLOSED. Returns the sailing date and whether any payment
-- exists (paid groups may only add packages).
CREATE PROCEDURE GSC_SP_LOCK_OWN_GROUP(
    IN p_actor_id BIGINT,
    IN p_trip_id INT,
    IN p_group_no INT,
    OUT o_sail_date DATE,
    OUT o_paid BOOLEAN
)
MODIFIES SQL DATA
SQL SECURITY INVOKER
COMMENT 'CUS-05: lock trip then group; owner, active, before boarding'
BEGIN
    DECLARE v_trip_status VARCHAR(12);
    DECLARE v_owner BIGINT;
    DECLARE v_status VARCHAR(12);
    DECLARE v_boarding DATETIME;
    DECLARE v_n INT;

    SELECT TRIP_STATUS INTO v_trip_status FROM GSC_TRIP WHERE TRIP_ID = p_trip_id FOR UPDATE;
    SELECT BOOKED_BY_USER_ID, BOOKING_STATUS INTO v_owner, v_status
      FROM GSC_TRIP_GROUP WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no FOR UPDATE;
    IF v_trip_status IS NULL OR v_owner IS NULL OR v_owner <> p_actor_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'reservation_not_found: This reservation was not found.';
    END IF;

    SELECT COUNT(*) INTO v_n FROM GSC_USER
     WHERE id = p_actor_id AND is_active = 1 AND ACCOUNT_TYPE = 'CUSTOMER';
    IF v_n = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'not_allowed: Only the customer who booked can change this reservation.';
    END IF;
    IF v_status <> 'RESERVED' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'reservation_canceled: This reservation is canceled.';
    END IF;

    SELECT BOARDING_START, DATE(SAIL_DT) INTO v_boarding, o_sail_date
      FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = p_trip_id;
    IF v_trip_status NOT IN ('OPEN', 'CLOSED') OR v_boarding IS NULL OR v_boarding <= UTC_TIMESTAMP() THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'changes_closed: This reservation can no longer be changed: boarding has started.';
    END IF;

    SELECT EXISTS (SELECT 1 FROM GSC_PAYMENT WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no)
      INTO o_paid;
END
$$

-- Confirm a new reservation atomically (roadmap CUS-04; docs/01 B5, docs/04 O3, O6).
-- Returns one row: TRIP_ID, GROUP_NO, TOTAL_DUE.
--
-- Order matters:
--   1. Lock the trip row FOR UPDATE. Every booking on this trip waits here, so the checks
--      below and the MAX(GROUP_NO)+1 read see everything committed before us. (Locking
--      the empty "room is free" result would not be enough under READ COMMITTED.)
--   2. Re-check everything the wizard checked: trip open and before boarding, active
--      verified customer, then GSC_SP_CHECK_MEMBERS and GSC_SP_CHECK_PACKAGES.
--   3. Next group number for this trip, then insert header, members, rooms, packages.
--   4. Price it with GSC_V_GROUP_BALANCE (the one billing formula) and write the audit row.
-- Any failure SIGNALs; the caller's transaction (core.transactions.run_transaction) then
-- rolls back everything, including rows this procedure already inserted. No COMMIT here.
CREATE PROCEDURE GSC_SP_CREATE_BOOKING(
    IN p_actor_id BIGINT,
    IN p_trip_id INT,
    IN p_members JSON,
    IN p_packages JSON
)
MODIFIES SQL DATA
SQL SECURITY INVOKER
COMMENT 'CUS-04: lock trip, validate, allocate GROUP_NO, insert reservation, audit'
BEGIN
    DECLARE v_status VARCHAR(12);
    DECLARE v_boarding DATETIME;
    DECLARE v_sail_date DATE;
    DECLARE v_nights INT;
    DECLARE v_n INT;
    DECLARE v_group INT;
    DECLARE v_total DECIMAL(14,2);

    -- 1. Serialize all bookings on this trip.
    SELECT TRIP_STATUS INTO v_status FROM GSC_TRIP WHERE TRIP_ID = p_trip_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'trip_not_found: This cruise was not found.';
    END IF;
    SELECT BOARDING_START, DATE(SAIL_DT), NIGHTS INTO v_boarding, v_sail_date, v_nights
      FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = p_trip_id;
    IF v_status <> 'OPEN' OR v_boarding IS NULL OR v_boarding <= UTC_TIMESTAMP()
       OR v_nights IS NULL OR v_nights < 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'trip_not_open: This cruise is not open for booking.';
    END IF;

    -- 2. Who is booking, and for whom.
    SELECT COUNT(*) INTO v_n FROM GSC_USER
     WHERE id = p_actor_id AND is_active = 1 AND ACCOUNT_TYPE = 'CUSTOMER' AND EMAIL_VERIFIED = 1;
    IF v_n = 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'not_allowed: Only customers with a confirmed email can book.';
    END IF;
    CALL GSC_SP_CHECK_MEMBERS(p_actor_id, p_trip_id, v_sail_date, p_members, NULL);
    CALL GSC_SP_CHECK_PACKAGES(v_sail_date, p_members, p_packages);

    -- 3. Next group number on this trip. Canceled headers are kept, so numbers are never
    --    reused. The trip lock above makes this read safe.
    SELECT COALESCE(MAX(GROUP_NO), 0) + 1 INTO v_group FROM GSC_TRIP_GROUP WHERE TRIP_ID = p_trip_id;
    IF v_group > 9999 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'group_numbers_exhausted: This cruise cannot take more reservations.';
    END IF;

    INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, BOOKING_STATUS, CREATED_AT)
    VALUES (p_trip_id, v_group, p_actor_id, 'RESERVED', UTC_TIMESTAMP());
    INSERT INTO GSC_GROUP_MEMBER (TRIP_ID, PASSENGER_ID, GROUP_NO)
    SELECT p_trip_id, m.passenger_id, v_group FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m;
    INSERT INTO GSC_ROOM_ASSIGNMENT (TRIP_ID, PASSENGER_ID, STATEROOM_NO)
    SELECT p_trip_id, m.passenger_id, m.room_no FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m;
    INSERT INTO GSC_PASSENGER_PKG (TRIP_ID, PASSENGER_ID, PACKAGE_ID)
    SELECT p_trip_id, k.passenger_id, k.package_id FROM JSON_TABLE(p_packages, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', package_id INT PATH '$.package_id')) AS k;

    -- 4. Price with the shared view; a NULL total means missing fare/room data.
    SELECT Total_Due INTO v_total FROM GSC_V_GROUP_BALANCE
     WHERE TRIP_ID = p_trip_id AND GROUP_NO = v_group;
    IF v_total IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_bill: This booking could not be priced.';
    END IF;

    INSERT INTO GSC_AUDIT_LOG
        (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT)
    VALUES (p_actor_id, 'BOOKING_CREATE', 'TRIP_GROUP', CONCAT('trip=', p_trip_id, ';group=', v_group),
            NULL, JSON_OBJECT('members', p_members, 'packages', p_packages, 'total_due', v_total),
            UTC_TIMESTAMP(6));

    SELECT p_trip_id AS TRIP_ID, v_group AS GROUP_NO, v_total AS TOTAL_DUE;
END
$$

-- Cancel an unpaid reservation (roadmap CUS-05; docs/01 B5, docs/04 O5-O6).
-- No refunds exist, so any payment blocks cancellation. The header row stays (status
-- CANCELLED plus time) so its group number is never reused and payments keep their
-- parent; the children are deleted in FK order, which frees the rooms and lets the
-- same travelers book again. The audit row keeps a full snapshot of what was removed.
-- Returns one row: TRIP_ID, GROUP_NO.
CREATE PROCEDURE GSC_SP_CANCEL_BOOKING(
    IN p_actor_id BIGINT,
    IN p_trip_id INT,
    IN p_group_no INT
)
MODIFIES SQL DATA
SQL SECURITY INVOKER
COMMENT 'CUS-05: cancel unpaid group, keep header, audit snapshot'
BEGIN
    DECLARE v_sail_date DATE;
    DECLARE v_paid BOOLEAN;
    DECLARE v_before JSON;

    CALL GSC_SP_LOCK_OWN_GROUP(p_actor_id, p_trip_id, p_group_no, v_sail_date, v_paid);
    IF v_paid THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'paid_no_cancel: A reservation with a payment cannot be canceled; refunds are not offered.';
    END IF;

    SET v_before = GSC_FN_GROUP_SNAPSHOT(p_trip_id, p_group_no);

    DELETE pp FROM GSC_PASSENGER_PKG pp
      JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = pp.TRIP_ID AND gm.PASSENGER_ID = pp.PASSENGER_ID
     WHERE gm.TRIP_ID = p_trip_id AND gm.GROUP_NO = p_group_no;
    DELETE ra FROM GSC_ROOM_ASSIGNMENT ra
      JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = ra.TRIP_ID AND gm.PASSENGER_ID = ra.PASSENGER_ID
     WHERE gm.TRIP_ID = p_trip_id AND gm.GROUP_NO = p_group_no;
    DELETE FROM GSC_GROUP_MEMBER WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no;
    UPDATE GSC_TRIP_GROUP SET BOOKING_STATUS = 'CANCELLED', CANCELLED_AT = UTC_TIMESTAMP()
     WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no;

    INSERT INTO GSC_AUDIT_LOG
        (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT)
    VALUES (p_actor_id, 'BOOKING_CANCEL', 'TRIP_GROUP', CONCAT('trip=', p_trip_id, ';group=', p_group_no),
            v_before, JSON_OBJECT('status', 'CANCELLED'), UTC_TIMESTAMP(6));

    SELECT p_trip_id AS TRIP_ID, p_group_no AS GROUP_NO;
END
$$

-- Add packages to an active reservation (roadmap CUS-05; docs/01 B5-B7, docs/04 O5-O6).
-- Allowed whether or not the group has paid, until boarding. Packages can only be added
-- here, never removed (removal is part of editing an unpaid booking). Same package rules
-- as booking, plus: a traveler cannot buy a package they already have.
-- Returns one row: TRIP_ID, GROUP_NO, TOTAL_DUE (the new total).
CREATE PROCEDURE GSC_SP_ADD_PACKAGES(
    IN p_actor_id BIGINT,
    IN p_trip_id INT,
    IN p_group_no INT,
    IN p_packages JSON
)
MODIFIES SQL DATA
SQL SECURITY INVOKER
COMMENT 'CUS-05: add eligible packages to own active group, audit'
BEGIN
    DECLARE v_sail_date DATE;
    DECLARE v_paid BOOLEAN;
    DECLARE v_members JSON;
    DECLARE v_before JSON;
    DECLARE v_bad INT;
    DECLARE v_total DECIMAL(14,2);

    CALL GSC_SP_LOCK_OWN_GROUP(p_actor_id, p_trip_id, p_group_no, v_sail_date, v_paid);
    IF p_packages IS NULL OR JSON_TYPE(p_packages) <> 'ARRAY' OR JSON_LENGTH(p_packages) = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'no_packages: Choose at least one package to add.';
    END IF;

    SELECT JSON_ARRAYAGG(JSON_OBJECT('passenger_id', PASSENGER_ID)) INTO v_members
      FROM GSC_GROUP_MEMBER WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no;
    CALL GSC_SP_CHECK_PACKAGES(v_sail_date, v_members, p_packages);

    SELECT COUNT(*) INTO v_bad
      FROM JSON_TABLE(p_packages, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', package_id INT PATH '$.package_id')) AS k
      JOIN GSC_PASSENGER_PKG pp
        ON pp.TRIP_ID = p_trip_id AND pp.PASSENGER_ID = k.passenger_id AND pp.PACKAGE_ID = k.package_id;
    IF v_bad > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'package_owned: A traveler already has one of the chosen packages.';
    END IF;

    SET v_before = GSC_FN_GROUP_SNAPSHOT(p_trip_id, p_group_no);
    INSERT INTO GSC_PASSENGER_PKG (TRIP_ID, PASSENGER_ID, PACKAGE_ID)
    SELECT p_trip_id, k.passenger_id, k.package_id FROM JSON_TABLE(p_packages, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', package_id INT PATH '$.package_id')) AS k;

    SELECT Total_Due INTO v_total FROM GSC_V_GROUP_BALANCE
     WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no;
    IF v_total IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_bill: This booking could not be priced.';
    END IF;

    INSERT INTO GSC_AUDIT_LOG
        (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT)
    VALUES (p_actor_id, 'PACKAGE_ADD', 'TRIP_GROUP', CONCAT('trip=', p_trip_id, ';group=', p_group_no),
            JSON_OBJECT('packages', JSON_EXTRACT(v_before, '$.packages'),
                        'total_due', JSON_EXTRACT(v_before, '$.total_due')),
            JSON_OBJECT('added', p_packages, 'total_due', v_total),
            UTC_TIMESTAMP(6));

    SELECT p_trip_id AS TRIP_ID, p_group_no AS GROUP_NO, v_total AS TOTAL_DUE;
END
$$

-- Edit an unpaid reservation (roadmap CUS-05; docs/01 B5, docs/04 O5-O6): replace its
-- travelers, rooms and packages with a complete new selection. The group number, and so
-- the reference, stays the same. Same rules as a new booking, except the group's own
-- travelers and rooms don't block themselves. Once anything is paid, only packages can
-- be added (GSC_SP_ADD_PACKAGES). Children are replaced in FK order: packages, rooms,
-- members out; members, rooms, packages in. The audit row keeps before and after.
-- Returns one row: TRIP_ID, GROUP_NO, TOTAL_DUE (the new total).
CREATE PROCEDURE GSC_SP_EDIT_BOOKING(
    IN p_actor_id BIGINT,
    IN p_trip_id INT,
    IN p_group_no INT,
    IN p_members JSON,
    IN p_packages JSON
)
MODIFIES SQL DATA
SQL SECURITY INVOKER
COMMENT 'CUS-05: replace members, rooms and packages of own unpaid group, audit'
BEGIN
    DECLARE v_sail_date DATE;
    DECLARE v_paid BOOLEAN;
    DECLARE v_before JSON;
    DECLARE v_total DECIMAL(14,2);

    CALL GSC_SP_LOCK_OWN_GROUP(p_actor_id, p_trip_id, p_group_no, v_sail_date, v_paid);
    IF v_paid THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'paid_no_edit: A reservation with a payment can only have packages added.';
    END IF;
    CALL GSC_SP_CHECK_MEMBERS(p_actor_id, p_trip_id, v_sail_date, p_members, p_group_no);
    CALL GSC_SP_CHECK_PACKAGES(v_sail_date, p_members, p_packages);

    SET v_before = GSC_FN_GROUP_SNAPSHOT(p_trip_id, p_group_no);

    DELETE pp FROM GSC_PASSENGER_PKG pp
      JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = pp.TRIP_ID AND gm.PASSENGER_ID = pp.PASSENGER_ID
     WHERE gm.TRIP_ID = p_trip_id AND gm.GROUP_NO = p_group_no;
    DELETE ra FROM GSC_ROOM_ASSIGNMENT ra
      JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = ra.TRIP_ID AND gm.PASSENGER_ID = ra.PASSENGER_ID
     WHERE gm.TRIP_ID = p_trip_id AND gm.GROUP_NO = p_group_no;
    DELETE FROM GSC_GROUP_MEMBER WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no;

    INSERT INTO GSC_GROUP_MEMBER (TRIP_ID, PASSENGER_ID, GROUP_NO)
    SELECT p_trip_id, m.passenger_id, p_group_no FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m;
    INSERT INTO GSC_ROOM_ASSIGNMENT (TRIP_ID, PASSENGER_ID, STATEROOM_NO)
    SELECT p_trip_id, m.passenger_id, m.room_no FROM JSON_TABLE(p_members, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', room_no INT PATH '$.room_no')) AS m;
    INSERT INTO GSC_PASSENGER_PKG (TRIP_ID, PASSENGER_ID, PACKAGE_ID)
    SELECT p_trip_id, k.passenger_id, k.package_id FROM JSON_TABLE(p_packages, '$[*]' COLUMNS (passenger_id INT PATH '$.passenger_id', package_id INT PATH '$.package_id')) AS k;

    SELECT Total_Due INTO v_total FROM GSC_V_GROUP_BALANCE
     WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no;
    IF v_total IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_bill: This booking could not be priced.';
    END IF;

    INSERT INTO GSC_AUDIT_LOG
        (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT)
    VALUES (p_actor_id, 'BOOKING_EDIT', 'TRIP_GROUP', CONCAT('trip=', p_trip_id, ';group=', p_group_no),
            v_before, JSON_OBJECT('members', p_members, 'packages', p_packages, 'total_due', v_total),
            UTC_TIMESTAMP(6));

    SELECT p_trip_id AS TRIP_ID, p_group_no AS GROUP_NO, v_total AS TOTAL_DUE;
END
$$


-- ---------------------------------------------------------------------------------------
-- Payments (owner: Payments, Finance and Admin; roadmap PAY-01, FIN-02)
-- GSC_SP_RECORD_PAYMENT
-- ---------------------------------------------------------------------------------------


-- ---------------------------------------------------------------------------------------
-- Trips (owner: Trips and Operations; roadmap OPS-02 to OPS-04)
--
-- Called by the website (cruises/trips.py), each inside run_transaction after the trip
-- row is locked (draft edits) or by the procedure itself (publish, load):
--   GSC_SP_CHECK_ITINERARY       stop rules for a draft save and for publication (OPS-02)
--   GSC_SP_CHECK_TRIP_MANAGER    actor is an active Administrator or Operations Manager
--   GSC_SP_CHECK_TRIP_FARES      fare rules for a draft save, a load and publication (OPS-03)
--   GSC_SP_LOAD_STANDARD_PRICES  copy the standard matrix into a draft, adjusted (OPS-03)
--   GSC_SP_PUBLISH_TRIP          DRAFT -> OPEN after every publication rule (OPS-04); the
--                                caller holds GET_LOCK('CARE_SHIP_SCHEDULE') around it
-- Draft trip rows, stops and fares are otherwise written by cruises/trips.py with bound
-- parameters under the same trip row lock (docs/04 O6 allows atomic services for these).
-- ---------------------------------------------------------------------------------------

-- Itinerary rules (docs/01 B2 #5-#7, B4; docs/03 F6): stops numbered 1..n without gaps,
-- each stop departs after it arrives, and each arrival comes after the previous stop's
-- departure. Checks the rows already written in the caller's transaction, so a SIGNAL
-- rolls the whole change back. The caller holds the trip row lock. An empty itinerary
-- passes (a new draft); publication separately requires at least two stops.
CREATE PROCEDURE GSC_SP_CHECK_ITINERARY(IN p_trip_id INT)
READS SQL DATA
SQL SECURITY INVOKER
COMMENT 'OPS-02/04: stop sequence and chronology of one trip'
BEGIN
    DECLARE v_n INT;
    DECLARE v_min INT;
    DECLARE v_max INT;
    DECLARE v_bad INT;
    DECLARE v_msg VARCHAR(128);

    SELECT COUNT(*), MIN(STOP_SEQ), MAX(STOP_SEQ) INTO v_n, v_min, v_max
      FROM GSC_TRIP_PORT_STOP WHERE TRIP_ID = p_trip_id;
    IF v_n > 0 AND (v_min <> 1 OR v_max <> v_n) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'stop_sequence: Stops must be numbered 1 to N without gaps.';
    END IF;

    SELECT MIN(STOP_SEQ) INTO v_bad FROM GSC_TRIP_PORT_STOP
     WHERE TRIP_ID = p_trip_id AND DEPARTURE_DT <= ARRIVAL_DT;
    IF v_bad IS NOT NULL THEN
        SET v_msg = CONCAT('stop_times: Stop ', v_bad, ' must depart after it arrives.');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;

    SELECT MIN(s.STOP_SEQ) INTO v_bad
      FROM GSC_TRIP_PORT_STOP s
      JOIN GSC_TRIP_PORT_STOP prev ON prev.TRIP_ID = s.TRIP_ID AND prev.STOP_SEQ = s.STOP_SEQ - 1
     WHERE s.TRIP_ID = p_trip_id AND s.ARRIVAL_DT <= prev.DEPARTURE_DT;
    IF v_bad IS NOT NULL THEN
        SET v_msg = CONCAT('stop_order: Stop ', v_bad, ' must arrive after stop ', v_bad - 1, ' departs.');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END
$$

-- The actor must be an active employee in the Administrator or Operations Manager group
-- (docs/03 F1: draft fares and publication). Reads Django's group tables; the website
-- also checks the permission before calling (docs/04 O6).
CREATE PROCEDURE GSC_SP_CHECK_TRIP_MANAGER(IN p_actor_id BIGINT)
READS SQL DATA
SQL SECURITY INVOKER
COMMENT 'OPS-03/04: actor is an active Administrator or Operations Manager'
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM GSC_USER u
          JOIN GSC_USER_groups ug ON ug.user_id = u.id
          JOIN auth_group g ON g.id = ug.group_id
         WHERE u.id = p_actor_id AND u.is_active = 1 AND u.ACCOUNT_TYPE = 'EMPLOYEE'
           AND g.name IN ('Administrator', 'Operations Manager')
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'not_allowed: Only operations managers and administrators can do this.';
    END IF;
END
$$

-- Fare rules (docs/01 A#20, A#40, B4): within each room type, offered sides cost strictly
-- more in PRICE_ORDER (Forward < Aft < Port < Starboard); unoffered sides (no row) are
-- skipped. Prices are positive (GSC_CK_PRICE) and fit DECIMAL(8,2). Checks the rows already
-- written in the caller's transaction; the caller holds the trip row lock.
CREATE PROCEDURE GSC_SP_CHECK_TRIP_FARES(IN p_trip_id INT)
READS SQL DATA
SQL SECURITY INVOKER
COMMENT 'OPS-03/04: side order of the fares of one trip'
BEGIN
    DECLARE v_msg VARCHAR(160);

    -- First pair of offered sides out of order (pairwise check = strictly increasing).
    SET v_msg = (
        SELECT CONCAT('fare_order: ', t.TYPE_NAME, ': ', hs.SIDE_NAME, ' must cost more than ', ls.SIDE_NAME, '.')
          FROM GSC_TRIP_STATEROOM_PRICE lo
          JOIN GSC_SHIP_SIDE ls ON ls.SIDE_CODE = lo.SIDE_CODE
          JOIN GSC_TRIP_STATEROOM_PRICE hi ON hi.TRIP_ID = lo.TRIP_ID AND hi.TYPE_ID = lo.TYPE_ID
          JOIN GSC_SHIP_SIDE hs ON hs.SIDE_CODE = hi.SIDE_CODE
          JOIN GSC_STATEROOM_TYPE t ON t.STATEROOM_TYPE_ID = lo.TYPE_ID
         WHERE lo.TRIP_ID = p_trip_id AND ls.PRICE_ORDER < hs.PRICE_ORDER AND lo.PRICE >= hi.PRICE
         ORDER BY lo.TYPE_ID, ls.PRICE_ORDER, hs.PRICE_ORDER
         LIMIT 1);
    IF v_msg IS NOT NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END
$$

-- Copy the standard matrix into a draft (docs/01 B4, docs/04 O6), each rate adjusted as
-- ROUND(rate * (1 + pct/100) + fixed, 2). Also "reset to standard" (pct 0, fixed 0).
-- Replaces the draft's whole matrix, but only with p_replace = 1 when it already has
-- fares (the page asks first). The standard matrix is read after the trip lock, never the
-- other way round (docs/04 O5). Returns one row: FARE_COUNT.
CREATE PROCEDURE GSC_SP_LOAD_STANDARD_PRICES(
    IN p_actor_id BIGINT,
    IN p_trip_id INT,
    IN p_pct DECIMAL(7,2),
    IN p_fixed DECIMAL(10,2),
    IN p_replace TINYINT
)
MODIFIES SQL DATA
SQL SECURITY INVOKER
COMMENT 'OPS-03: lock draft, copy adjusted standard rates, check, audit'
BEGIN
    DECLARE v_status VARCHAR(12);
    DECLARE v_n INT;
    DECLARE v_old JSON;
    DECLARE v_new JSON;

    SELECT TRIP_STATUS INTO v_status FROM GSC_TRIP WHERE TRIP_ID = p_trip_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'trip_not_found: This cruise was not found.';
    END IF;

    CALL GSC_SP_CHECK_TRIP_MANAGER(p_actor_id);
    IF v_status <> 'DRAFT' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'not_draft: Only a draft cruise can be changed. A published itinerary and its fares are fixed.';
    END IF;
    IF p_pct IS NULL OR p_fixed IS NULL OR p_pct <= -100 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'bad_adjustment: Enter a percentage above -100 and a fixed amount.';
    END IF;

    -- The standard matrix must be complete: one rate per room type and side.
    SELECT COUNT(*) INTO v_n FROM GSC_STANDARD_STATEROOM_PRICE;
    IF v_n = 0 OR v_n <> (SELECT COUNT(*) FROM GSC_STATEROOM_TYPE) * (SELECT COUNT(*) FROM GSC_SHIP_SIDE) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'standard_incomplete: The standard rate matrix is incomplete. Ask an administrator to fix it.';
    END IF;
    -- Adjusted rates must stay positive and fit DECIMAL(8,2), checked after rounding.
    SELECT COUNT(*) INTO v_n FROM GSC_STANDARD_STATEROOM_PRICE
     WHERE ROUND(PRICE * (1 + p_pct / 100) + p_fixed, 2) NOT BETWEEN 0.01 AND 999999.99;
    IF v_n > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'fare_range: That adjustment makes some rates fall outside $0.01 to $999,999.99.';
    END IF;

    SELECT COUNT(*), JSON_OBJECTAGG(CONCAT(TYPE_ID, ':', SIDE_CODE), PRICE) INTO v_n, v_old
      FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = p_trip_id;
    IF v_n > 0 AND COALESCE(p_replace, 0) = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'confirm_replace: This draft already has fares. Confirm that they should be replaced.';
    END IF;

    DELETE FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = p_trip_id;
    INSERT INTO GSC_TRIP_STATEROOM_PRICE (TRIP_ID, TYPE_ID, SIDE_CODE, PRICE)
    SELECT p_trip_id, TYPE_ID, SIDE_CODE, ROUND(PRICE * (1 + p_pct / 100) + p_fixed, 2)
      FROM GSC_STANDARD_STATEROOM_PRICE;
    CALL GSC_SP_CHECK_TRIP_FARES(p_trip_id);

    SELECT COUNT(*), JSON_OBJECTAGG(CONCAT(TYPE_ID, ':', SIDE_CODE), PRICE) INTO v_n, v_new
      FROM GSC_TRIP_STATEROOM_PRICE WHERE TRIP_ID = p_trip_id;
    INSERT INTO GSC_AUDIT_LOG
        (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT)
    VALUES (p_actor_id, 'TRIP_FARES_LOAD', 'TRIP', CONCAT('trip=', p_trip_id),
            JSON_OBJECT('fares', v_old),
            JSON_OBJECT('pct', p_pct, 'fixed', p_fixed, 'fares', v_new),
            UTC_TIMESTAMP(6));

    SELECT v_n AS FARE_COUNT;
END
$$


-- Publish a draft (docs/01 B4, docs/04 O4, O6). The service (cruises/trips.py) holds the
-- CARE_SHIP_SCHEDULE named lock around the whole transaction, so two publications can
-- never both pass the overlap check. This procedure locks the trip row (serializing with
-- draft edits), re-checks every rule against current data, opens sales and audits.
-- Same boundary is allowed: one cruise may board where and when the previous one ends.
-- Returns one row: TRIP_ID.
CREATE PROCEDURE GSC_SP_PUBLISH_TRIP(IN p_actor_id BIGINT, IN p_trip_id INT)
MODIFIES SQL DATA
SQL SECURITY INVOKER
COMMENT 'OPS-04: lock draft, validate itinerary, fares and schedule, open sales, audit'
BEGIN
    DECLARE v_status VARCHAR(12);
    DECLARE v_n INT;
    DECLARE v_fares INT;
    DECLARE v_boarding DATETIME;
    DECLARE v_end DATETIME;
    DECLARE v_nights INT;
    DECLARE v_msg VARCHAR(255);

    SELECT TRIP_STATUS INTO v_status FROM GSC_TRIP WHERE TRIP_ID = p_trip_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'trip_not_found: This cruise was not found.';
    END IF;
    CALL GSC_SP_CHECK_TRIP_MANAGER(p_actor_id);
    IF v_status <> 'DRAFT' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'not_draft: Only a draft cruise can be published.';
    END IF;

    -- Itinerary: at least two stops, numbered and in time order, at least one night,
    -- boarding still in the future.
    SELECT COUNT(*) INTO v_n FROM GSC_TRIP_PORT_STOP WHERE TRIP_ID = p_trip_id;
    IF v_n < 2 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'too_few_stops: A cruise needs at least two stops: where boarding starts and where it ends.';
    END IF;
    CALL GSC_SP_CHECK_ITINERARY(p_trip_id);
    SELECT BOARDING_START, DISEMBARK_END, NIGHTS INTO v_boarding, v_end, v_nights
      FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = p_trip_id;
    IF v_nights IS NULL OR v_nights < 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'no_nights: A cruise must last at least one night.';
    END IF;
    IF v_boarding <= UTC_TIMESTAMP() THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'boarding_past: Boarding must start in the future.';
    END IF;

    -- Fares: at least one offered price for a room type and side that physically exists,
    -- and side order within each type.
    SELECT COUNT(*) INTO v_fares FROM GSC_TRIP_STATEROOM_PRICE tp
     WHERE tp.TRIP_ID = p_trip_id
       AND EXISTS (SELECT 1 FROM GSC_STATEROOM r WHERE r.TYPE_ID = tp.TYPE_ID AND r.SIDE_CODE = tp.SIDE_CODE);
    IF v_fares = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'no_fares: Offer at least one room type and side that the ship has.';
    END IF;
    CALL GSC_SP_CHECK_TRIP_FARES(p_trip_id);

    -- One ship: [boarding start, disembark end) must not overlap another published,
    -- closed or completed cruise. Drafts and canceled cruises do not count.
    SET v_msg = (
        SELECT CONCAT('schedule_overlap: The ship is already sailing then: cruise ', o.TRIP_ID, ' "',
                      LEFT(o.TRIP_NAME, 80), '" (', DATE_FORMAT(o.BOARDING_START, '%b %e, %Y'),
                      ' to ', DATE_FORMAT(o.DISEMBARK_END, '%b %e, %Y'), ').')
          FROM GSC_V_TRIP_SUMMARY o
         WHERE o.TRIP_ID <> p_trip_id AND o.TRIP_STATUS IN ('OPEN', 'CLOSED', 'COMPLETED')
           AND o.BOARDING_START < v_end AND o.DISEMBARK_END > v_boarding
         ORDER BY o.BOARDING_START, o.TRIP_ID
         LIMIT 1);
    IF v_msg IS NOT NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;

    UPDATE GSC_TRIP SET TRIP_STATUS = 'OPEN' WHERE TRIP_ID = p_trip_id;
    INSERT INTO GSC_AUDIT_LOG
        (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT)
    VALUES (p_actor_id, 'TRIP_PUBLISH', 'TRIP', CONCAT('trip=', p_trip_id),
            JSON_OBJECT('status', 'DRAFT'),
            JSON_OBJECT('status', 'OPEN', 'boarding_start', v_boarding, 'disembark_end', v_end,
                        'nights', v_nights, 'stops', v_n, 'fares', v_fares),
            UTC_TIMESTAMP(6));

    SELECT p_trip_id AS TRIP_ID;
END
$$

-- ---------------------------------------------------------------------------------------
-- Payments (owner: Payments, Finance and Admin; roadmap PAY-01, FIN-02)
--
-- Called by the website (payments/services.py) inside run_transaction:
--   GSC_SP_RECORD_PAYMENT   a customer's simulated card payment (PAY-01) or an offline
--                           payment recorded by Finance/Admin (FIN-02)
-- ---------------------------------------------------------------------------------------

-- Record one payment for a reservation (docs/01 B7, docs/04 O5-O6).
-- Returns one row: PAYMENT_ID, TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT,
-- PAYMENT_METHOD, REPLAYED (1 = the original receipt of an earlier identical request),
-- TOTAL_DUE, PAID, BALANCE (the reservation's bill after this payment).
--
-- Order matters:
--   1. Check the input shape: request key is a lowercase canonical UUID, method is known.
--   2. Lock the trip row, then the group row, FOR UPDATE (docs/04 O5). Every writer that
--      changes this reservation's bill (payment, cancel, add packages, edit) locks the same
--      group row, so the balance read below cannot change before we commit. The trip lock
--      is kept so all reservation writers share one lock order; see the docs/04 O5 note.
--   3. Who is paying: the owning customer (active, verified email, card methods only) or
--      an active Finance Employee / Administrator (any method). Another customer's
--      reservation looks the same as a missing one.
--   4. Request key already used: the same reservation, amount and method returns the
--      original receipt and inserts nothing (also after boarding); anything else is a
--      conflict. A retry therefore never pays twice.
--   5. New payment: reservation RESERVED, trip OPEN or CLOSED, boarding not started.
--   6. Amount: positive, whole cents, no more than the outstanding balance from
--      GSC_V_GROUP_BALANCE (the one billing formula). An invalid bill blocks payment.
--   7. Insert the payment and its audit row; return the receipt.
-- Two requests with the same new key on DIFFERENT reservations are not serialized by
-- these locks; the UNIQUE index on REQUEST_KEY rejects the second (MySQL 1062) and the
-- service retries once in a fresh transaction, which then lands in step 4.
--
-- p_amount is DECIMAL(65,30), not DECIMAL(10,2): a DECIMAL(10,2) parameter would silently
-- round 10.005 to 10.01 before any check ran. The wide type keeps what was sent so step 6
-- can reject fractions of a cent instead.
-- The text parameters state the GSC_ tables' collation (utf8mb4_0900_as_cs). Otherwise
-- they take the database default (utf8mb4_0900_ai_ci) and comparing them with
-- REQUEST_KEY fails with "Illegal mix of collations" (MySQL 1267).
CREATE PROCEDURE GSC_SP_RECORD_PAYMENT(
    IN p_actor_id BIGINT,
    IN p_trip_id INT,
    IN p_group_no INT,
    IN p_amount DECIMAL(65,30),
    IN p_method VARCHAR(20) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs,
    IN p_request_key VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs
)
MODIFIES SQL DATA
SQL SECURITY INVOKER
COMMENT 'PAY-01/FIN-02: lock trip then group, idempotent by request key, pay up to balance, audit'
BEGIN
    DECLARE v_trip_status VARCHAR(12);
    DECLARE v_owner BIGINT;
    DECLARE v_status VARCHAR(12);
    DECLARE v_account VARCHAR(10);
    DECLARE v_active BOOLEAN;
    DECLARE v_verified BOOLEAN;
    DECLARE v_is_staff BOOLEAN DEFAULT FALSE;
    DECLARE v_boarding DATETIME;
    DECLARE v_total DECIMAL(14,2);
    DECLARE v_paid DECIMAL(14,2);
    DECLARE v_balance DECIMAL(14,2);
    DECLARE v_amount DECIMAL(10,2);
    DECLARE v_payment_id BIGINT;
    DECLARE v_old_trip INT;
    DECLARE v_old_group INT;
    DECLARE v_old_amount DECIMAL(10,2);
    DECLARE v_old_method VARCHAR(12) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs;
    DECLARE v_msg VARCHAR(255);

    -- 1. Input shape (cheap checks, before any lock).
    IF p_request_key IS NULL
       OR NOT REGEXP_LIKE(p_request_key, '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', 'c') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_request_key: This payment request is malformed. Reload the page and try again.';
    END IF;
    IF p_method IS NULL OR p_method NOT IN ('CREDIT_CARD', 'DEBIT_CARD', 'CASH', 'CHECK', 'WIRE') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_method: Choose a payment method.';
    END IF;

    -- 2. Lock trip, then group (full composite key).
    SELECT TRIP_STATUS INTO v_trip_status FROM GSC_TRIP WHERE TRIP_ID = p_trip_id FOR UPDATE;
    SELECT BOOKED_BY_USER_ID, BOOKING_STATUS INTO v_owner, v_status
      FROM GSC_TRIP_GROUP WHERE GROUP_NO = p_group_no AND TRIP_ID = p_trip_id FOR UPDATE;

    -- 3. Who is paying.
    SELECT ACCOUNT_TYPE, is_active = 1, EMAIL_VERIFIED = 1 INTO v_account, v_active, v_verified
      FROM GSC_USER WHERE id = p_actor_id;
    IF v_account IS NULL OR NOT v_active THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'not_allowed: This account cannot record payments.';
    END IF;
    IF v_account = 'EMPLOYEE' THEN
        SELECT EXISTS (
            SELECT 1 FROM GSC_USER_groups ug JOIN auth_group g ON g.id = ug.group_id
             WHERE ug.user_id = p_actor_id AND g.name IN ('Finance Employee', 'Administrator')
        ) INTO v_is_staff;
        IF NOT v_is_staff THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'not_allowed: Only finance employees and administrators can record payments.';
        END IF;
    END IF;
    IF v_trip_status IS NULL OR v_status IS NULL
       OR (v_account = 'CUSTOMER' AND (v_owner IS NULL OR v_owner <> p_actor_id)) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'reservation_not_found: This reservation was not found.';
    END IF;
    IF v_account = 'CUSTOMER' THEN
        IF NOT v_verified THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'email_not_verified: Please verify your email address before paying.';
        END IF;
        IF p_method NOT IN ('CREDIT_CARD', 'DEBIT_CARD') THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'method_not_allowed: Online payments are by credit or debit card.';
        END IF;
    END IF;

    -- 4. Same request key seen before: replay the original receipt or refuse.
    SELECT PAYMENT_ID, TRIP_ID, GROUP_NO, PAYMENT_AMOUNT, PAYMENT_METHOD
      INTO v_payment_id, v_old_trip, v_old_group, v_old_amount, v_old_method
      FROM GSC_PAYMENT WHERE REQUEST_KEY = p_request_key;
    IF v_payment_id IS NOT NULL THEN
        IF v_old_trip <> p_trip_id OR v_old_group <> p_group_no
           OR v_old_amount <> p_amount OR v_old_method <> p_method THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'request_key_conflict: This payment request was already used with different details. Reload the page to start a new payment.';
        END IF;
        SELECT p.PAYMENT_ID, p.TRIP_ID, p.GROUP_NO, p.PAYMENT_DATE, p.PAYMENT_AMOUNT,
               p.PAYMENT_METHOD, 1 AS REPLAYED,
               b.Total_Due AS TOTAL_DUE, b.Paid AS PAID, b.Outstanding_Balance AS BALANCE
          FROM GSC_PAYMENT p
          LEFT JOIN GSC_V_GROUP_BALANCE b ON b.TRIP_ID = p.TRIP_ID AND b.GROUP_NO = p.GROUP_NO
         WHERE p.PAYMENT_ID = v_payment_id;
    ELSE
        -- 5. A new payment: the reservation must still be payable.
        IF v_status <> 'RESERVED' THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'reservation_canceled: This reservation is canceled.';
        END IF;
        SELECT BOARDING_START INTO v_boarding FROM GSC_V_TRIP_SUMMARY WHERE TRIP_ID = p_trip_id;
        IF v_trip_status NOT IN ('OPEN', 'CLOSED') OR v_boarding IS NULL OR v_boarding <= UTC_TIMESTAMP() THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'payments_closed: Payments are closed for this cruise: boarding has started.';
        END IF;

        -- 6. Amount against the current balance (read under the group lock).
        SELECT Total_Due, Paid, Outstanding_Balance INTO v_total, v_paid, v_balance
          FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = p_trip_id AND GROUP_NO = p_group_no;
        IF v_total IS NULL THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_bill: This reservation''s bill could not be calculated, so it cannot be paid. Please contact us.';
        END IF;
        IF p_amount IS NULL OR p_amount <= 0 OR p_amount <> ROUND(p_amount, 2) THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_amount: Enter an amount greater than zero in dollars and cents.';
        END IF;
        IF v_balance <= 0 THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'already_paid: This reservation is already fully paid.';
        END IF;
        IF p_amount > v_balance THEN
            SET v_msg = CONCAT('exceeds_balance: The amount is more than the outstanding balance of $',
                               FORMAT(v_balance, 2), '.');
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
        END IF;
        SET v_amount = p_amount;

        -- 7. Record it and audit in the same transaction.
        INSERT INTO GSC_PAYMENT (TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, PAYMENT_METHOD, REQUEST_KEY)
        VALUES (p_trip_id, p_group_no, UTC_TIMESTAMP(), v_amount, p_method, p_request_key);
        SET v_payment_id = LAST_INSERT_ID();

        INSERT INTO GSC_AUDIT_LOG
            (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT)
        VALUES (p_actor_id, 'PAYMENT_RECORD', 'TRIP_GROUP', CONCAT('trip=', p_trip_id, ';group=', p_group_no),
                JSON_OBJECT('paid', v_paid, 'balance', v_balance),
                JSON_OBJECT('payment_id', v_payment_id, 'amount', v_amount, 'method', p_method,
                            'channel', IF(v_account = 'CUSTOMER', 'ONLINE', 'OFFLINE'),
                            'paid', v_paid + v_amount, 'balance', v_balance - v_amount),
                UTC_TIMESTAMP(6));

        SELECT PAYMENT_ID, TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, PAYMENT_METHOD,
               0 AS REPLAYED, v_total AS TOTAL_DUE, v_paid + v_amount AS PAID,
               v_balance - v_amount AS BALANCE
          FROM GSC_PAYMENT WHERE PAYMENT_ID = v_payment_id;
    END IF;
END
$$

-- ---------------------------------------------------------------------------------------
-- Standard pricing (owner: Administrator workspace; roadmap ADM-02)
--
-- Called by the website (administration/pricing.py), inside run_transaction:
--   GSC_SP_CHECK_STANDARD_PRICES  re-check the whole standard matrix after an admin save
-- The rows themselves are written by administration/pricing.py with bound parameters,
-- after it locks the whole matrix in (TYPE_ID, SIDE_CODE) order (docs/04 O5, O6). Saving
-- the standard matrix never touches a trip's fares (docs/01 B4: no retroactive change).
-- ---------------------------------------------------------------------------------------

-- Standard matrix rules (docs/01 B4, docs/02 D4): exactly one rate for every room type and
-- side, and within each room type a side costs strictly more than every side before it in
-- PRICE_ORDER. PRICE > 0 is the table's CHECK. Checks the rows already written in the
-- caller's transaction, so a SIGNAL rolls the whole save back.
CREATE PROCEDURE GSC_SP_CHECK_STANDARD_PRICES()
READS SQL DATA
SQL SECURITY INVOKER
COMMENT 'ADM-02: completeness and side order of the standard rate matrix'
BEGIN
    DECLARE v_msg VARCHAR(160);

    IF (SELECT COUNT(*) FROM GSC_STATEROOM_TYPE t CROSS JOIN GSC_SHIP_SIDE s
         WHERE NOT EXISTS (SELECT 1 FROM GSC_STANDARD_STATEROOM_PRICE sp
                            WHERE sp.TYPE_ID = t.STATEROOM_TYPE_ID AND sp.SIDE_CODE = s.SIDE_CODE)) > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'standard_incomplete: Enter a standard rate for every room type and side.';
    END IF;

    -- First pair of sides out of order (pairwise check = strictly increasing).
    SET v_msg = (
        SELECT CONCAT('fare_order: ', t.TYPE_NAME, ': ', hs.SIDE_NAME, ' must cost more than ', ls.SIDE_NAME, '.')
          FROM GSC_STANDARD_STATEROOM_PRICE lo
          JOIN GSC_SHIP_SIDE ls ON ls.SIDE_CODE = lo.SIDE_CODE
          JOIN GSC_STANDARD_STATEROOM_PRICE hi ON hi.TYPE_ID = lo.TYPE_ID
          JOIN GSC_SHIP_SIDE hs ON hs.SIDE_CODE = hi.SIDE_CODE
          JOIN GSC_STATEROOM_TYPE t ON t.STATEROOM_TYPE_ID = lo.TYPE_ID
         WHERE ls.PRICE_ORDER < hs.PRICE_ORDER AND lo.PRICE >= hi.PRICE
         ORDER BY lo.TYPE_ID, ls.PRICE_ORDER, hs.PRICE_ORDER
         LIMIT 1);
    IF v_msg IS NOT NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
    END IF;
END
$$

DELIMITER ;
