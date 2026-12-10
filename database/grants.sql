-- CARE Cruise Line | Part 2 | grants.sql
-- Table privileges for the website account (docs/02 D5 item 6, docs/04 O7).
-- Run as root AFTER migrations (`make grants`, also part of `make reset-db`): MySQL
-- cannot grant on tables that do not exist yet. GRANT is idempotent; rerun freely.
-- __APP_USER__ is replaced with DB_APP_USER from backend/.env by the Makefile, and the
-- script runs against the project database, so unqualified table names refer to it.
--
-- MySQL privileges only add up: a database-wide UPDATE could not be taken away from a
-- single table. So every table is listed. Add a line here for every new table or view.
-- care_app has no DDL privileges at all (no CREATE/ALTER/DROP/INDEX/REFERENCES).

-- Append-only: payments and the audit log can never be edited or deleted.
GRANT SELECT, INSERT ON GSC_PAYMENT TO '__APP_USER__'@'%';
GRANT SELECT, INSERT ON GSC_AUDIT_LOG TO '__APP_USER__'@'%';

-- Domain tables: row-level data access only.
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_ACTIVITY_TYPE TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_ACTIVITY_UNIT TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_GROUP_MEMBER TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_MEAL_TYPE TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_PASSENGER TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_PASSENGER_PKG TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_PKG TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_PKG_RESTAURANT TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_PORT TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_RESTAURANT TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_RESTAURANT_MEAL TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_ROOM_ASSIGNMENT TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_SHIP_SIDE TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_STANDARD_STATEROOM_PRICE TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_STATEROOM TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_STATEROOM_TYPE TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_TRIP TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_TRIP_GROUP TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_TRIP_PORT_STOP TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_TRIP_STATEROOM_PRICE TO '__APP_USER__'@'%';

-- Views (03_views_and_functions.sql). They are SQL SECURITY INVOKER, so the base-table
-- grants above still apply. Functions are covered by the database-level EXECUTE grant.
GRANT SELECT ON GSC_V_TRIP_SUMMARY TO '__APP_USER__'@'%';
GRANT SELECT ON GSC_V_GROUP_BALANCE TO '__APP_USER__'@'%';

-- Django-owned tables: accounts, groups, sessions and the admin log.
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_USER TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_USER_groups TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON GSC_USER_user_permissions TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON auth_group TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON auth_group_permissions TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON django_session TO '__APP_USER__'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON django_admin_log TO '__APP_USER__'@'%';
-- Created by migrations; the website only reads them (Django may add a missing content type).
GRANT SELECT, INSERT ON auth_permission TO '__APP_USER__'@'%';
GRANT SELECT, INSERT ON django_content_type TO '__APP_USER__'@'%';
-- runserver reads the migration ledger to warn about unapplied migrations.
GRANT SELECT ON django_migrations TO '__APP_USER__'@'%';
