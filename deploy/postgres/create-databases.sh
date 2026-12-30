#!/bin/sh
# One database and one login per service. A service can't open another service's database.
set -eu

for service in identity ordering payments notifications; do
  psql -v ON_ERROR_STOP=1 -v service="$service" -v password="$SERVICE_DB_PASSWORD" <<'SQL'
CREATE ROLE :"service" LOGIN PASSWORD :'password';
CREATE DATABASE :"service" OWNER :"service";
REVOKE CONNECT ON DATABASE :"service" FROM PUBLIC;
SQL
done
