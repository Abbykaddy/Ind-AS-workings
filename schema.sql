-- Ind AS Workings: Postgres / Supabase schema.
-- Paste into Supabase: SQL Editor -> New query -> Run. Safe to run more than once.
-- The API (main.py) also creates these tables on start-up, so this file mainly adds the security settings.

CREATE TABLE IF NOT EXISTS leases(id SERIAL PRIMARY KEY, entity TEXT, name TEXT, start TEXT,
  term INTEGER, pay DOUBLE PRECISION, esc DOUBLE PRECISION, ibr DOUBLE PRECISION, timing TEXT, mod_month INTEGER,
  new_pay DOUBLE PRECISION, ext INTEGER, new_ibr DOUBLE PRECISION, term_month INTEGER, term_type TEXT,
  scope DOUBLE PRECISION, term_pay DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS deposits(id SERIAL PRIMARY KEY, entity TEXT, name TEXT,
  amount DOUBLE PRECISION, years INTEGER, market_rate DOUBLE PRECISION, start TEXT);
CREATE TABLE IF NOT EXISTS holdings(id SERIAL PRIMARY KEY, entity TEXT, symbol TEXT,
  qty DOUBLE PRECISION, avg_cost DOUBLE PRECISION, category TEXT);
CREATE TABLE IF NOT EXISTS prices(price_date TEXT, symbol TEXT, close DOUBLE PRECISION, PRIMARY KEY(price_date, symbol));
CREATE TABLE IF NOT EXISTS audit_log(id SERIAL PRIMARY KEY, ts TEXT, "user" TEXT, action TEXT, detail TEXT);

CREATE INDEX IF NOT EXISTS leases_entity_idx ON leases(entity);
CREATE INDEX IF NOT EXISTS holdings_entity_idx ON holdings(entity);
CREATE INDEX IF NOT EXISTS prices_symbol_date_idx ON prices(symbol, price_date DESC);

-- Security: only the API (which connects with the database owner role and its own viewer/preparer/admin keys) may touch the data.
-- Row level security with no policies blocks Supabase's public REST endpoint (anon / authenticated keys) completely.
ALTER TABLE leases    ENABLE ROW LEVEL SECURITY;
ALTER TABLE deposits  ENABLE ROW LEVEL SECURITY;
ALTER TABLE holdings  ENABLE ROW LEVEL SECURITY;
ALTER TABLE prices    ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    EXECUTE 'REVOKE ALL ON leases, deposits, holdings, prices, audit_log FROM anon';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
    EXECUTE 'REVOKE ALL ON leases, deposits, holdings, prices, audit_log FROM authenticated';
  END IF;
END $$;

-- Audit trail cannot be edited or deleted through SQL by ordinary roles: append only.
CREATE OR REPLACE FUNCTION audit_no_change() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS audit_append_only ON audit_log;
CREATE TRIGGER audit_append_only BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_no_change();
