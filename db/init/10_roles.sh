#!/bin/sh
# Creates analyst_ro, the only role the MCP server uses. Runs once, when the data volume is created.
# The password reaches SQL as a psql variable (:'ro_password'), so the shell never pastes it into SQL.
set -e
: "${ANALYST_RO_PASSWORD:?ANALYST_RO_PASSWORD is not set}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
     -v ro_password="$ANALYST_RO_PASSWORD" <<'SQL'
CREATE ROLE analyst_ro LOGIN PASSWORD :'ro_password';

-- Defaults for every session of the role. A client can change them with SET,
-- so they are a first barrier only: the privileges below are what really protects the data.
ALTER ROLE analyst_ro SET default_transaction_read_only = on;
ALTER ROLE analyst_ro SET statement_timeout = '15s';

-- The agent's state database stays private.
REVOKE CONNECT ON DATABASE app FROM PUBLIC;

-- No temporary tables either, even if read-only mode is switched off.
REVOKE TEMPORARY ON DATABASE olist, bird FROM PUBLIC;
SQL
