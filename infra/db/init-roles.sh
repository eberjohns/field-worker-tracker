#!/bin/sh
# Runs once, when the database volume is created (docker-entrypoint-initdb.d; runbook 11 §1).
# Roles per docs/13-architecture.md section 9, with passwords from the environment:
#   fw_migrator  owns the schema; runs migrations (not a superuser)
#   fw_app       the API and worker: read and write data, no schema changes
#   fw_readonly  reports and checks: read only; only when FWT_DB_READONLY_PASSWORD is set
# PostGIS is created here by the superuser, so the migrator needs no superuser rights.
set -eu
: "${FWT_DB_MIGRATOR_PASSWORD:?}" "${FWT_DB_APP_PASSWORD:?}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v dbname="$POSTGRES_DB" -v migrator_pw="$FWT_DB_MIGRATOR_PASSWORD" -v app_pw="$FWT_DB_APP_PASSWORD" <<'SQL'
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE ROLE fw_migrator WITH LOGIN PASSWORD :'migrator_pw';
CREATE ROLE fw_app WITH LOGIN PASSWORD :'app_pw';

GRANT ALL PRIVILEGES ON DATABASE :"dbname" TO fw_migrator;
ALTER SCHEMA public OWNER TO fw_migrator;
GRANT CONNECT ON DATABASE :"dbname" TO fw_app;
GRANT USAGE ON SCHEMA public TO fw_app;
ALTER DEFAULT PRIVILEGES FOR ROLE fw_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO fw_app;
ALTER DEFAULT PRIVILEGES FOR ROLE fw_migrator IN SCHEMA public
  GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO fw_app;
SQL
echo "init-roles: fw_migrator and fw_app created"

if [ -n "${FWT_DB_READONLY_PASSWORD:-}" ]; then
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    -v dbname="$POSTGRES_DB" -v ro_pw="$FWT_DB_READONLY_PASSWORD" <<'SQL'
CREATE ROLE fw_readonly WITH LOGIN PASSWORD :'ro_pw';
GRANT CONNECT ON DATABASE :"dbname" TO fw_readonly;
GRANT USAGE ON SCHEMA public TO fw_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE fw_migrator IN SCHEMA public
  GRANT SELECT ON TABLES TO fw_readonly;
SQL
  echo "init-roles: fw_readonly created"
fi
