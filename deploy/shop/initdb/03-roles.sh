#!/usr/bin/env bash
# Runs once, on first start of an empty data directory, after 01-init.sql and 02-seed.sql
# (both come from apps/shoplite/sql). Sets the service role passwords from the environment.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v catalog_pw="$SHOPLITE_CATALOG_PASSWORD" \
  -v inventory_pw="$SHOPLITE_INVENTORY_PASSWORD" \
  -v order_pw="$SHOPLITE_ORDER_PASSWORD" <<'SQL'
ALTER ROLE shoplite_catalog   PASSWORD :'catalog_pw';
ALTER ROLE shoplite_inventory PASSWORD :'inventory_pw';
ALTER ROLE shoplite_order     PASSWORD :'order_pw';
SQL
