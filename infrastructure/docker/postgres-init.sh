#!/bin/sh
# Runs once, on an empty data volume.
# docuflow_owner owns the schema and runs migrations. docuflow_app is what the
# application connects as: not a superuser, no BYPASSRLS, owns nothing.
set -eu

psql -v ON_ERROR_STOP=1 -U postgres -d postgres \
  -v owner_pw="$DB_OWNER_PASSWORD" -v app_pw="$DB_APP_PASSWORD" -v supplier_pw="$DB_SUPPLIER_PASSWORD" <<'SQL'
CREATE ROLE docuflow_owner LOGIN PASSWORD :'owner_pw' NOSUPERUSER NOBYPASSRLS;
CREATE ROLE docuflow_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOBYPASSRLS;
-- What supplier portal requests connect as: granted only the RFQ tables addressed to the supplier.
CREATE ROLE docuflow_supplier LOGIN PASSWORD :'supplier_pw' NOSUPERUSER NOBYPASSRLS;
CREATE DATABASE docuflow OWNER docuflow_owner;
CREATE DATABASE docuflow_test OWNER docuflow_owner;
SQL

for db in docuflow docuflow_test; do
  psql -v ON_ERROR_STOP=1 -U postgres -d "$db" <<SQL
REVOKE CONNECT ON DATABASE $db FROM PUBLIC;
GRANT CONNECT ON DATABASE $db TO docuflow_owner, docuflow_app, docuflow_supplier;
ALTER SCHEMA public OWNER TO docuflow_owner;
GRANT USAGE ON SCHEMA public TO docuflow_app, docuflow_supplier;
SQL
done
