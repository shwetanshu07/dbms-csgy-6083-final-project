#!/bin/bash
# Runs once, on first container start. Lets the app user create/drop the
# test_<db> database that `manage.py test` uses.
set -e
mysql -uroot -p"${MYSQL_ROOT_PASSWORD}" <<SQL
GRANT ALL PRIVILEGES ON \`test_${MYSQL_DATABASE}\`.* TO '${MYSQL_USER}'@'%';
FLUSH PRIVILEGES;
SQL
