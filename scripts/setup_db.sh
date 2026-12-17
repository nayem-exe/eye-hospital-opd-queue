#!/usr/bin/env bash
set -euo pipefail

# Initialize MySQL 8.x database, schema, and seed data in one command.
# Usage:
#   ./scripts/setup_db.sh
#   MYSQL_USER=root MYSQL_PWD=secret ./scripts/setup_db.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
SQL_DIR="${ROOT_DIR}/backend/sql"

MYSQL_HOST="${MYSQL_HOST:-127.0.0.1}"
MYSQL_PORT="${MYSQL_PORT:-3306}"
MYSQL_USER="${MYSQL_USER:-root}"

echo "==> Checking MySQL connection on ${MYSQL_HOST}:${MYSQL_PORT} as '${MYSQL_USER}'..."
run_mysql() {
  if [ "${USE_SUDO_MYSQL:-0}" = "1" ]; then
    sudo mysql "$@"
  else
    mysql -h "${MYSQL_HOST}" -P "${MYSQL_PORT}" -u "${MYSQL_USER}" "$@"
  fi
}

if ! mysql -h "${MYSQL_HOST}" -P "${MYSQL_PORT}" -u "${MYSQL_USER}" -e "SELECT 1" >/dev/null 2>&1; then
  if [ "${MYSQL_PORT}" = "3306" ] && [ "${MYSQL_USER}" = "root" ] && [ -z "${MYSQL_PWD:-}" ] && command -v sudo >/dev/null 2>&1; then
    echo "==> TCP root login failed (Ubuntu auth_socket detected). Retrying via 'sudo mysql'..."
    USE_SUDO_MYSQL=1
  else
    echo "Error: Could not connect to MySQL at ${MYSQL_HOST}:${MYSQL_PORT} as '${MYSQL_USER}'."
    echo "If root has a password, run: MYSQL_PWD=your_password ./setup_db.sh"
    exit 1
  fi
fi

echo "==> Loading schema.sql and seed.sql..."
run_mysql < "${SQL_DIR}/schema.sql"
run_mysql < "${SQL_DIR}/seed.sql"

OPD_DB_PASSWORD="${OPD_DB_PASSWORD:-CareQueue#2026!}"

echo "==> Creating/updating application user 'opd_user'..."
run_mysql <<SQL
CREATE USER IF NOT EXISTS 'opd_user'@'localhost' IDENTIFIED BY '${OPD_DB_PASSWORD}';
ALTER USER 'opd_user'@'localhost' IDENTIFIED BY '${OPD_DB_PASSWORD}';
CREATE USER IF NOT EXISTS 'opd_user'@'127.0.0.1' IDENTIFIED BY '${OPD_DB_PASSWORD}';
ALTER USER 'opd_user'@'127.0.0.1' IDENTIFIED BY '${OPD_DB_PASSWORD}';
GRANT ALL PRIVILEGES ON hospital_opd.* TO 'opd_user'@'localhost';
GRANT ALL PRIVILEGES ON hospital_opd.* TO 'opd_user'@'127.0.0.1';
CREATE DATABASE IF NOT EXISTS hospital_opd_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
GRANT ALL PRIVILEGES ON hospital_opd_test.* TO 'opd_user'@'localhost';
GRANT ALL PRIVILEGES ON hospital_opd_test.* TO 'opd_user'@'127.0.0.1';
FLUSH PRIVILEGES;
SQL

echo "==> Done! Database 'hospital_opd' is seeded and 'opd_user' is ready."
