#!/bin/bash
# Runs once, on the first start of a fresh data volume (docker-entrypoint-initdb.d).
# Creates the two least-privilege accounts (docs/02 D5 item 6, docs/04 O7):
#   care_migrator - DDL, routines, seed and tests; all privileges on the project and
#                   test databases (ALL does not include GRANT OPTION).
#   care_app      - the website; EXECUTE here, per-table data grants are applied after
#                   migrations by database/grants.sql (MySQL cannot grant on tables that
#                   do not exist yet).
# Dev passwords come from backend/.env and must not contain single quotes.
set -euo pipefail

: "${MYSQL_DATABASE:?MYSQL_DATABASE is required}"
: "${DB_MIGRATOR_USER:?DB_MIGRATOR_USER is required}"
: "${DB_MIGRATOR_PASSWORD:?DB_MIGRATOR_PASSWORD is required}"
: "${DB_APP_USER:?DB_APP_USER is required}"
: "${DB_APP_PASSWORD:?DB_APP_PASSWORD is required}"

mysql -uroot -p"${MYSQL_ROOT_PASSWORD}" <<SQL
CREATE USER IF NOT EXISTS '${DB_MIGRATOR_USER}'@'%' IDENTIFIED BY '${DB_MIGRATOR_PASSWORD}';
CREATE USER IF NOT EXISTS '${DB_APP_USER}'@'%' IDENTIFIED BY '${DB_APP_PASSWORD}';
GRANT ALL PRIVILEGES ON \`${MYSQL_DATABASE}\`.* TO '${DB_MIGRATOR_USER}'@'%';
GRANT ALL PRIVILEGES ON \`test_${MYSQL_DATABASE}\`.* TO '${DB_MIGRATOR_USER}'@'%';
GRANT EXECUTE ON \`${MYSQL_DATABASE}\`.* TO '${DB_APP_USER}'@'%';
FLUSH PRIVILEGES;
SQL
