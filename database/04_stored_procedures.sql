-- CARE Cruise Line | Part 2 | 04_stored_procedures.sql
-- Business stored procedures (docs/04 O3-O6). Target: MySQL 8.4.
--
-- Shared file: booking procedures (CUS-04, CUS-05) and payment procedures (PAY-01) both
-- live here. Each owner adds procedures in their own section below and ships them with
-- their own migration in backend/schema/migrations/.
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
-- GSC_SP_CREATE_BOOKING, GSC_SP_CANCEL_BOOKING, optional GSC_SP_EDIT_BOOKING,
-- GSC_SP_ADD_PACKAGES
-- ---------------------------------------------------------------------------------------


-- ---------------------------------------------------------------------------------------
-- Payments (owner: Payments, Finance and Admin; roadmap PAY-01, FIN-02)
-- GSC_SP_RECORD_PAYMENT
-- ---------------------------------------------------------------------------------------


-- ---------------------------------------------------------------------------------------
-- Trips (owner: Trips and Operations; roadmap OPS-03, OPS-04)
-- GSC_SP_PUBLISH_TRIP, GSC_SP_LOAD_STANDARD_PRICES
-- ---------------------------------------------------------------------------------------


DELIMITER ;
