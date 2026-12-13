-- CARE Cruise Line | Part 2 | 02_seed_data.sql
-- Target: MySQL 8.4 LTS. Run ONCE on a fresh database after 01_schema.sql.
-- Small transactional sample: one OPEN seven-night trip, one customer reservation,
-- two adults + one child under five, one assigned room, three package purchases,
-- two partial payments. All fixed ship/dining/activity/package catalogs are retained.
-- The report contains counts and DDL, not the original INSERT statements. These are
-- reconstructed fictional rows, NOT the actual Part 1 data export. Room numbering
-- follows the prototype's 28-room layout; port names are illustrative and all port
-- address/postal/parking details are representative, not verified travel data.
-- No real personal data or card/bank information. Do not load into production.
-- Do not use mysql --force: if an INSERT fails, stop and ROLLBACK or close connection.
-- All domain inserts are one transaction. Django-owned users/groups are NOT written here.
--
-- STEP 1 (after Django migrations, before running this file): provision exactly four
-- starter accounts through Django. Use the following in `python manage.py shell`.
-- Strip the leading SQL comment markers. Prompts avoid committing plaintext passwords.
-- Assumes AbstractUser custom model with account_type and email_verified field names;
-- adapt Python field names if the model uses another spelling, not the physical SQL names.
-- This creates groups but does not grant business permissions: the application's group/
-- permission initialization command must configure the agreed permission matrix later.
--
-- from django.contrib.auth import get_user_model
-- from django.contrib.auth.models import Group
-- from django.db import transaction
-- from django.contrib.auth.password_validation import validate_password
-- from getpass import getpass
-- User = get_user_model()
-- rows = [
--     ('maya', 'maya.chen@gmail.com', 'Maya', 'Chen', 'CUSTOMER', None),
--     ('ops', 'sam.patel@carecruiseline.com', 'Sam', 'Patel', 'EMPLOYEE', 'Operations Manager'),
--     ('finance', 'taylor.brooks@carecruiseline.com', 'Taylor', 'Brooks', 'EMPLOYEE', 'Finance Employee'),
--     ('admin', 'morgan.lee@carecruiseline.com', 'Morgan', 'Lee', 'EMPLOYEE', 'Administrator'),
-- ]
-- def provision_accounts():
--     passwords = {}
--     for username, email, first, last, kind, role in rows:
--         candidate = User(username=username, email=email, first_name=first, last_name=last)
--         password = getpass(f'Choose a password for {username}: ')
--         validate_password(password, candidate)
--         passwords[username] = password
--     with transaction.atomic():
--         if User.objects.exists():
--             raise RuntimeError('Use a fresh database; do not create a second admin.')
--         for username, email, first, last, kind, role in rows:
--             u = User.objects.create_user(username=username, email=email,
--                 first_name=first, last_name=last, password=passwords[username],
--                 account_type=kind, email_verified=True, is_active=True,
--                 is_staff=(role == 'Administrator'), is_superuser=False)
--             if role:
--                 group, _ = Group.objects.get_or_create(name=role)
--                 u.groups.set([group])
--
-- provision_accounts()
--
-- STEP 2: run this file via MySQL client on the same database. It looks up account
-- IDs by username (no assumed Django PK values) and verifies exact group membership.
-- If any account is absent/incorrect, the first standard-price INSERT fails its FK.
-- Dates are relative to seed execution (UTC); boarding is in 30 days.

SET NAMES utf8mb4;
SET SESSION time_zone = '+00:00';
SET SESSION sql_mode = 'STRICT_TRANS_TABLES,ONLY_FULL_GROUP_BY,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION';
SET SESSION foreign_key_checks = 1;
START TRANSACTION;

SET @seed_now = UTC_TIMESTAMP();
SET @board_day = DATE_ADD(DATE(@seed_now), INTERVAL 30 DAY);
SET @sail_at = TIMESTAMP(@board_day, '16:00:00');
SET @customer_id = (SELECT id FROM GSC_USER WHERE username='maya' AND ACCOUNT_TYPE='CUSTOMER' AND is_active=1);
SET @admin_id = (SELECT id FROM GSC_USER WHERE username='admin' AND ACCOUNT_TYPE='EMPLOYEE' AND is_active=1);
SET @seed_ready = (
    (SELECT COUNT(*) FROM GSC_USER) = 4
    AND @customer_id IS NOT NULL AND @admin_id IS NOT NULL
    AND (SELECT COUNT(*) FROM GSC_USER_groups WHERE user_id=@customer_id) = 0
    AND (SELECT COUNT(*) FROM GSC_USER u
         JOIN GSC_USER_groups ug ON ug.user_id=u.id
         JOIN auth_group g ON g.id=ug.group_id
         WHERE u.ACCOUNT_TYPE='EMPLOYEE' AND u.is_active=1
           AND ((u.username='admin' AND g.name='Administrator')
             OR (u.username='ops' AND g.name='Operations Manager')
             OR (u.username='finance' AND g.name='Finance Employee'))) = 3
    AND (SELECT COUNT(*) FROM GSC_USER_groups) = 3
);
-- On a fresh Django BigAutoField table, -1 cannot be a provisioned account ID.
-- This fail-closed sentinel makes the normal FK reject incorrect seed setup.
SET @seed_admin_id = IF(@seed_ready, @admin_id, -1);
SELECT @seed_ready AS accounts_ready; -- must be 1

-- Fixed catalog: four ship sides in ascending price order.
INSERT INTO GSC_SHIP_SIDE (SIDE_CODE, SIDE_NAME, PRICE_ORDER)
VALUES
    ('FWD', 'Forward', 1),
    ('AFT', 'Aft', 2),
    ('PORT', 'Port', 3),
    ('STBD', 'Starboard', 4);

-- Fixed catalog: all seven room types and assignment dimensions.
INSERT INTO GSC_STATEROOM_TYPE (STATEROOM_TYPE_ID, TYPE_NAME, SIZE_SQFT, NUM_BED, NUM_BATHROOM, NUM_BALCONY)
VALUES
    (1, 'Haven Suite', 1000, 6, 3, 2),
    (2, 'Club Balcony Suite', 800, 4, 2, 2),
    (3, 'Family Large Balcony', 600, 4, 2, 1),
    (4, 'Family Balcony', 400, 4, 1.5, 1),
    (5, 'Oceanview window', 300, 2, 1, 0),
    (6, 'Inside stateroom', 200, 2, 1, 0),
    (7, 'Studio stateroom', 150, 1, 1, 0);

-- Full 7 x 4 default rate matrix from the finalized specification; illustrative rates.
INSERT INTO GSC_STANDARD_STATEROOM_PRICE (TYPE_ID, SIDE_CODE, PRICE, UPDATED_BY_USER_ID, UPDATED_AT)
VALUES
    (1, 'FWD', 330, @seed_admin_id, @seed_now),
    (1, 'AFT', 345, @seed_admin_id, @seed_now),
    (1, 'PORT', 360, @seed_admin_id, @seed_now),
    (1, 'STBD', 375, @seed_admin_id, @seed_now),
    (2, 'FWD', 250, @seed_admin_id, @seed_now),
    (2, 'AFT', 265, @seed_admin_id, @seed_now),
    (2, 'PORT', 280, @seed_admin_id, @seed_now),
    (2, 'STBD', 295, @seed_admin_id, @seed_now),
    (3, 'FWD', 210, @seed_admin_id, @seed_now),
    (3, 'AFT', 225, @seed_admin_id, @seed_now),
    (3, 'PORT', 240, @seed_admin_id, @seed_now),
    (3, 'STBD', 255, @seed_admin_id, @seed_now),
    (4, 'FWD', 180, @seed_admin_id, @seed_now),
    (4, 'AFT', 195, @seed_admin_id, @seed_now),
    (4, 'PORT', 210, @seed_admin_id, @seed_now),
    (4, 'STBD', 225, @seed_admin_id, @seed_now),
    (5, 'FWD', 150, @seed_admin_id, @seed_now),
    (5, 'AFT', 165, @seed_admin_id, @seed_now),
    (5, 'PORT', 180, @seed_admin_id, @seed_now),
    (5, 'STBD', 195, @seed_admin_id, @seed_now),
    (6, 'FWD', 115, @seed_admin_id, @seed_now),
    (6, 'AFT', 130, @seed_admin_id, @seed_now),
    (6, 'PORT', 145, @seed_admin_id, @seed_now),
    (6, 'STBD', 160, @seed_admin_id, @seed_now),
    (7, 'FWD', 90, @seed_admin_id, @seed_now),
    (7, 'AFT', 105, @seed_admin_id, @seed_now),
    (7, 'PORT', 120, @seed_admin_id, @seed_now),
    (7, 'STBD', 135, @seed_admin_id, @seed_now);

-- All 28 rooms: one room per type and side; prototype numbering/floors.
INSERT INTO GSC_STATEROOM (STATEROOM_NO, TYPE_ID, SIDE_CODE, FLOOR_NO)
VALUES
    (401, 1, 'FWD', 4),
    (402, 1, 'AFT', 4),
    (403, 1, 'PORT', 4),
    (404, 1, 'STBD', 4),
    (501, 2, 'FWD', 5),
    (502, 2, 'AFT', 5),
    (503, 2, 'PORT', 5),
    (504, 2, 'STBD', 5),
    (601, 3, 'FWD', 6),
    (602, 3, 'AFT', 6),
    (603, 3, 'PORT', 6),
    (604, 3, 'STBD', 6),
    (701, 4, 'FWD', 7),
    (702, 4, 'AFT', 7),
    (703, 4, 'PORT', 7),
    (704, 4, 'STBD', 7),
    (801, 5, 'FWD', 8),
    (802, 5, 'AFT', 8),
    (803, 5, 'PORT', 8),
    (804, 5, 'STBD', 8),
    (901, 6, 'FWD', 9),
    (902, 6, 'AFT', 9),
    (903, 6, 'PORT', 9),
    (904, 6, 'STBD', 9),
    (1001, 7, 'FWD', 10),
    (1002, 7, 'AFT', 10),
    (1003, 7, 'PORT', 10),
    (1004, 7, 'STBD', 10);

-- Fixed 13 activity types. NULL means no minimum age.
INSERT INTO GSC_ACTIVITY_TYPE (ACTIVITY_TYPE_ID, ACTIVITY_NAME, MIN_AGE)
VALUES
    (1, 'Theaters', NULL),
    (2, 'Casino', 21),
    (3, 'Library', NULL),
    (4, 'Children play', NULL),
    (5, 'Gym', NULL),
    (6, 'Outdoor pool', NULL),
    (7, 'Indoor pool', NULL),
    (8, 'Whirlpool', NULL),
    (9, 'Steam room', NULL),
    (10, 'Sauna room', NULL),
    (11, 'Yoga room', NULL),
    (12, 'Night Club', 21),
    (13, 'Tennis court', NULL);

-- Fixed 17 units on assignment-specified floors.
INSERT INTO GSC_ACTIVITY_UNIT (ACTIVITY_TYPE_ID, FLOOR_NO)
VALUES
    (1, 8),
    (1, 10),
    (2, 7),
    (3, 3),
    (3, 4),
    (4, 3),
    (5, 5),
    (6, 11),
    (7, 9),
    (8, 11),
    (8, 9),
    (9, 9),
    (10, 9),
    (11, 5),
    (12, 8),
    (12, 11),
    (13, 11);

INSERT INTO GSC_MEAL_TYPE (MEAL_TYPE_ID, MEAL_NAME)
VALUES
    (1, 'Breakfast'),
    (2, 'Lunch'),
    (3, 'Dinner'),
    (4, 'Beverage and light food'),
    (5, 'Alcoholic beverage');

-- All nine dining venues with exact hours and floors from the business case.
INSERT INTO GSC_RESTAURANT (RESTAURANT_ID, RESTAURANT_NAME, FLOOR_NO, OPEN_TIME, CLOSE_TIME)
VALUES
    (1, 'Common Buffet', 6, '07:00:00', '21:00:00'),
    (2, 'Italian Specialty', 8, '18:00:00', '22:00:00'),
    (3, 'Mexican Specialty', 7, '18:00:00', '22:00:00'),
    (4, 'La-carte continental', 6, '12:00:00', '20:00:00'),
    (5, 'Tokyo Ramen Japanese', 5, '12:00:00', '20:00:00'),
    (6, 'Ming Wok Chinese', 5, '12:00:00', '20:00:00'),
    (7, 'Round Clock Café', 10, '00:00:00', '23:59:59'),
    (8, 'Pool Bar', 10, '10:00:00', '22:00:00'),
    (9, 'Stout Bar', 7, '10:00:00', '22:00:00');

-- All 14 fixed meal mappings.
INSERT INTO GSC_RESTAURANT_MEAL (RESTAURANT_ID, MEAL_TYPE_ID)
VALUES
    (1, 1),
    (1, 2),
    (1, 3),
    (2, 3),
    (3, 3),
    (4, 2),
    (4, 3),
    (5, 2),
    (5, 3),
    (6, 2),
    (6, 3),
    (7, 4),
    (8, 5),
    (9, 5);

-- All five packages with assignment rates and Part 1 age assumptions.
INSERT INTO GSC_PKG (PACKAGE_ID, PACKAGE_NAME, PRICE, CHARGE_BASIS, MIN_AGE)
VALUES
    (1, 'Water and Non-Alcoholic', 40, 'PER_NIGHT', 5),
    (2, 'Unlimited Bar', 80, 'PER_NIGHT', 21),
    (3, 'Internet 200 minutes / 100 GB', 150, 'PER_TRIP', 5),
    (4, 'Unlimited Internet', 250, 'PER_TRIP', 5),
    (5, 'Specialty Dining', 60, 'PER_NIGHT', 5);

-- Only specialty dining covers these five restaurants.
INSERT INTO GSC_PKG_RESTAURANT (PACKAGE_ID, RESTAURANT_ID)
VALUES
    (5, 2),
    (5, 3),
    (5, 4),
    (5, 5),
    (5, 6);

-- 35 ports for the business case. Terminal addresses and postal codes are representative,
-- not verified travel data; airport names are illustrative. ISO territory codes PR and VI used.
INSERT INTO GSC_PORT (PORT_ID, PORT_NAME, STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY, NEAREST_AIRPORT, PARKING_SPOTS)
VALUES
    (1, 'Miami', '1015 North America Way', 'Miami', 'Florida', '33132', 'US', 'Miami International', 500),
    (2, 'Nassau', 'Prince George Wharf, Bay Street', 'Nassau', 'New Providence', 'N-3701', 'BS', 'Lynden Pindling International', 100),
    (3, 'San Juan', 'Pier 4, Calle Marina', 'San Juan', 'Puerto Rico', '00901', 'PR', 'Luis Munoz Marin International', 100),
    (4, 'Cozumel', 'Carretera Costera Sur Km 4.5', 'Cozumel', 'Quintana Roo', '77600', 'MX', 'Cozumel International', 100),
    (5, 'New York', '711 12th Avenue', 'New York', 'New York', '10019', 'US', 'LaGuardia', 100),
    (6, 'Halifax', '1055 Marginal Road', 'Halifax', 'Nova Scotia', 'B3H 4P7', 'CA', 'Halifax Stanfield International', 100),
    (7, 'Boston', '1 Black Falcon Avenue', 'Boston', 'Massachusetts', '02210', 'US', 'Logan International', 100),
    (8, 'Key West', '400 Wall Street, Mallory Square', 'Key West', 'Florida', '33040', 'US', 'Key West International', 100),
    (9, 'Port Canaveral', '9150 Christopher Columbus Drive', 'Cape Canaveral', 'Florida', '32920', 'US', 'Melbourne Orlando International', 100),
    (10, 'Port Everglades', '1850 Eller Drive', 'Fort Lauderdale', 'Florida', '33316', 'US', 'Fort Lauderdale-Hollywood International', 100),
    (11, 'Tampa', '651 Channelside Drive', 'Tampa', 'Florida', '33602', 'US', 'Tampa International', 100),
    (12, 'Jacksonville', '9810 August Drive', 'Jacksonville', 'Florida', '32226', 'US', 'Jacksonville International', 100),
    (13, 'Charleston', '196 Concord Street', 'Charleston', 'South Carolina', '29401', 'US', 'Charleston International', 100),
    (14, 'Norfolk', '1 Waterside Drive', 'Norfolk', 'Virginia', '23510', 'US', 'Norfolk International', 100),
    (15, 'Baltimore', '2001 East McComas Street', 'Baltimore', 'Maryland', '21230', 'US', 'Baltimore/Washington International', 100),
    (16, 'New Orleans', '1 Erato Street', 'New Orleans', 'Louisiana', '70130', 'US', 'Louis Armstrong New Orleans International', 100),
    (17, 'Galveston', '2502 Harborside Drive', 'Galveston', 'Texas', '77550', 'US', 'William P. Hobby', 100),
    (18, 'Mobile', '201 South Water Street', 'Mobile', 'Alabama', '36602', 'US', 'Mobile Regional', 100),
    (19, 'Los Angeles', '100 Swinford Street', 'San Pedro', 'California', '90731', 'US', 'Los Angeles International', 100),
    (20, 'Long Beach', '231 Windsor Way', 'Long Beach', 'California', '90802', 'US', 'Long Beach Airport', 100),
    (21, 'San Diego', '1140 North Harbor Drive', 'San Diego', 'California', '92101', 'US', 'San Diego International', 100),
    (22, 'San Francisco', 'Pier 27, The Embarcadero', 'San Francisco', 'California', '94111', 'US', 'San Francisco International', 100),
    (23, 'Seattle', '2225 Alaskan Way', 'Seattle', 'Washington', '98121', 'US', 'Seattle-Tacoma International', 100),
    (24, 'Vancouver', '999 Canada Place', 'Vancouver', 'British Columbia', 'V6C 3T4', 'CA', 'Vancouver International', 100),
    (25, 'Victoria', '185 Dallas Road', 'Victoria', 'British Columbia', 'V8V 1A1', 'CA', 'Victoria International', 100),
    (26, 'Quebec City', '84 Rue Dalhousie', 'Quebec City', 'Quebec', 'G1K 4C4', 'CA', 'Quebec City Jean Lesage International', 100),
    (27, 'Montreal', '200 Rue de la Commune Ouest', 'Montreal', 'Quebec', 'H2Y 4B2', 'CA', 'Montreal-Trudeau International', 100),
    (28, 'Saint John', '111 Water Street', 'Saint John', 'New Brunswick', 'E2L 0B1', 'CA', 'Saint John Airport', 100),
    (29, 'Ensenada', 'Boulevard Lazaro Cardenas 1', 'Ensenada', 'Baja California', '22800', 'MX', 'Tijuana International', 100),
    (30, 'Cabo San Lucas', 'Boulevard Marina, Muelle Fiscal', 'Cabo San Lucas', 'Baja California Sur', '23450', 'MX', 'Los Cabos International', 100),
    (31, 'Puerto Vallarta', 'Boulevard Francisco Medina Ascencio 1951', 'Puerto Vallarta', 'Jalisco', '48333', 'MX', 'Licenciado Gustavo Diaz Ordaz International', 100),
    (32, 'Costa Maya', 'Carretera Costa Maya Km 1', 'Mahahual', 'Quintana Roo', '77976', 'MX', 'Chetumal International', 100),
    (33, 'St. Thomas', '9100 Havensight Dock', 'Charlotte Amalie', 'US Virgin Islands', '00802', 'VI', 'Cyril E. King', 100),
    (34, 'Philipsburg', 'Dr. A. C. Wathey Cruise Facility, Pointe Blanche', 'Philipsburg', 'Sint Maarten', 'SX-1000', 'SX', 'Princess Juliana International', 100),
    (35, 'Bridgetown', 'Princess Alice Highway, Deep Water Harbour', 'Bridgetown', 'Saint Michael', 'BB11000', 'BB', 'Grantley Adams International', 100);

-- One future published seven-night trip.
INSERT INTO GSC_TRIP (TRIP_ID, TRIP_NAME, TRIP_STATUS)
VALUES
    (101, 'Eastern Caribbean Escape', 'OPEN');

-- Boarding -> Nassau -> San Juan -> disembark in Miami; 7 calendar nights.
INSERT INTO GSC_TRIP_PORT_STOP (TRIP_ID, STOP_SEQ, PORT_ID, ARRIVAL_DT, DEPARTURE_DT)
VALUES
    (101, 1, 1, TIMESTAMP(@board_day, '10:00:00'), @sail_at),
    (101, 2, 2, TIMESTAMP(DATE_ADD(@board_day, INTERVAL 1 DAY), '08:00:00'), TIMESTAMP(DATE_ADD(@board_day, INTERVAL 1 DAY), '17:00:00')),
    (101, 3, 3, TIMESTAMP(DATE_ADD(@board_day, INTERVAL 3 DAY), '08:00:00'), TIMESTAMP(DATE_ADD(@board_day, INTERVAL 3 DAY), '17:00:00')),
    (101, 4, 1, TIMESTAMP(DATE_ADD(@board_day, INTERVAL 7 DAY), '08:00:00'), TIMESTAMP(DATE_ADD(@board_day, INTERVAL 7 DAY), '11:00:00'));

-- Copy rates into an independent trip-specific pricing matrix (28 offered combinations).
INSERT INTO GSC_TRIP_STATEROOM_PRICE (TRIP_ID, TYPE_ID, SIDE_CODE, PRICE)
SELECT 101, TYPE_ID, SIDE_CODE, PRICE
FROM GSC_STANDARD_STATEROOM_PRICE;

-- Three passenger profiles, all owned by Maya; two adults and one child age 3 at sailing.
INSERT INTO GSC_PASSENGER (PASSENGER_ID, FIRST_NAME, MIDDLE_NAME, LAST_NAME, DOB, GENDER, NATIONALITY, STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY_CODE, EMAIL, PHONE, MANAGED_BY_USER_ID)
VALUES
    (1, 'Maya', NULL, 'Chen', '1990-03-20', 'F', 'US', '245 West 52nd Street, Apt 8C', 'New York', 'NY', '10019', 'US', 'maya.chen@gmail.com', '+1 212 555 0101', @customer_id),
    (2, 'Daniel', NULL, 'Chen', '1988-09-14', 'M', 'US', '245 West 52nd Street, Apt 8C', 'New York', 'NY', '10019', 'US', 'maya.chen@gmail.com', NULL, @customer_id),
    (3, 'Lily', NULL, 'Chen', DATE_SUB(DATE(@sail_at), INTERVAL 3 YEAR), 'F', 'US', '245 West 52nd Street, Apt 8C', 'New York', 'NY', '10019', 'US', NULL, NULL, @customer_id);

-- One reservation with the original trip-scoped composite primary key.
INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, BOOKING_STATUS, CREATED_AT, CANCELLED_AT)
VALUES
    (101, 1, @customer_id, 'RESERVED', @seed_now, NULL);

INSERT INTO GSC_GROUP_MEMBER (TRIP_ID, PASSENGER_ID, GROUP_NO)
VALUES
    (101, 1, 1),
    (101, 2, 1),
    (101, 3, 1);

-- Inside stateroom 901 (Forward), two paying beds and one child under five; all same group.
INSERT INTO GSC_ROOM_ASSIGNMENT (TRIP_ID, PASSENGER_ID, STATEROOM_NO)
VALUES
    (101, 1, 901),
    (101, 2, 901),
    (101, 3, 901);

-- Two eligible adults; no packages for under-five child. Includes per-night and per-trip categories.
INSERT INTO GSC_PASSENGER_PKG (TRIP_ID, PASSENGER_ID, PACKAGE_ID)
VALUES
    (101, 1, 1),
    (101, 1, 3),
    (101, 2, 5);

-- Two legitimate instalments; unique UUIDs, auto-increment IDs. Total $500; no real card data.
INSERT INTO GSC_PAYMENT (TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, PAYMENT_METHOD, REQUEST_KEY)
VALUES
    (101, 1, @seed_now, 300, 'CREDIT_CARD', UUID()),
    (101, 1, @seed_now, 200, 'DEBIT_CARD', UUID());

-- Record one system audit event, not fabricated employee actions.
INSERT INTO GSC_AUDIT_LOG (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, OLD_VALUES, NEW_VALUES, CREATED_AT)
VALUES
    (NULL, 'DATA_LOAD', 'DATASET', 'dataset=initial', NULL, JSON_OBJECT('trip_id',101,'group_no',1,'passenger_count',3,'payments_recorded',2), @seed_now);

COMMIT;

-- Expected example: 2 paying adults x $115 x 7 nights = $1,610 room charges.
-- Packages: $40 x 7 + $150 + $60 x 7 = $850; total due $2,460.
-- Paid $500; outstanding $1,960. The child is not charged for room or packages.
-- These checks are informational, not the six analytics queries or stored procedures.
-- Q2 repeat completed trips and other history-dependent reports can legitimately be empty
-- with this minimal seed; add separate benchmark data later as required for assessment.
SELECT COUNT(*) AS customer_accounts FROM GSC_USER WHERE ACCOUNT_TYPE='CUSTOMER';
SELECT g.name AS employee_role, COUNT(*) AS account_count
FROM GSC_USER u JOIN GSC_USER_groups ug ON u.id=ug.user_id
JOIN auth_group g ON g.id=ug.group_id
WHERE u.ACCOUNT_TYPE='EMPLOYEE' GROUP BY g.name ORDER BY g.name;

-- Expected domain row counts (actual counts will be returned by MySQL):
-- GSC_ACTIVITY_TYPE: 13
-- GSC_MEAL_TYPE: 5
-- GSC_PKG: 5
-- GSC_PORT: 35
-- GSC_RESTAURANT: 9
-- GSC_SHIP_SIDE: 4
-- GSC_STATEROOM_TYPE: 7
-- GSC_TRIP: 1
-- GSC_PASSENGER: 3
-- GSC_ACTIVITY_UNIT: 17
-- GSC_PKG_RESTAURANT: 5
-- GSC_RESTAURANT_MEAL: 14
-- GSC_STATEROOM: 28
-- GSC_TRIP_GROUP: 1
-- GSC_TRIP_PORT_STOP: 4
-- GSC_TRIP_STATEROOM_PRICE: 28
-- GSC_GROUP_MEMBER: 3
-- GSC_PASSENGER_PKG: 3
-- GSC_ROOM_ASSIGNMENT: 3
-- GSC_PAYMENT: 2
-- GSC_STANDARD_STATEROOM_PRICE: 28
-- GSC_AUDIT_LOG: 1
SELECT 'GSC_ACTIVITY_TYPE' AS table_name, COUNT(*) AS actual_rows, 13 AS expected_rows FROM GSC_ACTIVITY_TYPE
UNION ALL
SELECT 'GSC_MEAL_TYPE' AS table_name, COUNT(*) AS actual_rows, 5 AS expected_rows FROM GSC_MEAL_TYPE
UNION ALL
SELECT 'GSC_PKG' AS table_name, COUNT(*) AS actual_rows, 5 AS expected_rows FROM GSC_PKG
UNION ALL
SELECT 'GSC_PORT' AS table_name, COUNT(*) AS actual_rows, 35 AS expected_rows FROM GSC_PORT
UNION ALL
SELECT 'GSC_RESTAURANT' AS table_name, COUNT(*) AS actual_rows, 9 AS expected_rows FROM GSC_RESTAURANT
UNION ALL
SELECT 'GSC_SHIP_SIDE' AS table_name, COUNT(*) AS actual_rows, 4 AS expected_rows FROM GSC_SHIP_SIDE
UNION ALL
SELECT 'GSC_STATEROOM_TYPE' AS table_name, COUNT(*) AS actual_rows, 7 AS expected_rows FROM GSC_STATEROOM_TYPE
UNION ALL
SELECT 'GSC_TRIP' AS table_name, COUNT(*) AS actual_rows, 1 AS expected_rows FROM GSC_TRIP
UNION ALL
SELECT 'GSC_PASSENGER' AS table_name, COUNT(*) AS actual_rows, 3 AS expected_rows FROM GSC_PASSENGER
UNION ALL
SELECT 'GSC_ACTIVITY_UNIT' AS table_name, COUNT(*) AS actual_rows, 17 AS expected_rows FROM GSC_ACTIVITY_UNIT
UNION ALL
SELECT 'GSC_PKG_RESTAURANT' AS table_name, COUNT(*) AS actual_rows, 5 AS expected_rows FROM GSC_PKG_RESTAURANT
UNION ALL
SELECT 'GSC_RESTAURANT_MEAL' AS table_name, COUNT(*) AS actual_rows, 14 AS expected_rows FROM GSC_RESTAURANT_MEAL
UNION ALL
SELECT 'GSC_STATEROOM' AS table_name, COUNT(*) AS actual_rows, 28 AS expected_rows FROM GSC_STATEROOM
UNION ALL
SELECT 'GSC_TRIP_GROUP' AS table_name, COUNT(*) AS actual_rows, 1 AS expected_rows FROM GSC_TRIP_GROUP
UNION ALL
SELECT 'GSC_TRIP_PORT_STOP' AS table_name, COUNT(*) AS actual_rows, 4 AS expected_rows FROM GSC_TRIP_PORT_STOP
UNION ALL
SELECT 'GSC_TRIP_STATEROOM_PRICE' AS table_name, COUNT(*) AS actual_rows, 28 AS expected_rows FROM GSC_TRIP_STATEROOM_PRICE
UNION ALL
SELECT 'GSC_GROUP_MEMBER' AS table_name, COUNT(*) AS actual_rows, 3 AS expected_rows FROM GSC_GROUP_MEMBER
UNION ALL
SELECT 'GSC_PASSENGER_PKG' AS table_name, COUNT(*) AS actual_rows, 3 AS expected_rows FROM GSC_PASSENGER_PKG
UNION ALL
SELECT 'GSC_ROOM_ASSIGNMENT' AS table_name, COUNT(*) AS actual_rows, 3 AS expected_rows FROM GSC_ROOM_ASSIGNMENT
UNION ALL
SELECT 'GSC_PAYMENT' AS table_name, COUNT(*) AS actual_rows, 2 AS expected_rows FROM GSC_PAYMENT
UNION ALL
SELECT 'GSC_STANDARD_STATEROOM_PRICE' AS table_name, COUNT(*) AS actual_rows, 28 AS expected_rows FROM GSC_STANDARD_STATEROOM_PRICE
UNION ALL
SELECT 'GSC_AUDIT_LOG' AS table_name, COUNT(*) AS actual_rows, 1 AS expected_rows FROM GSC_AUDIT_LOG;
