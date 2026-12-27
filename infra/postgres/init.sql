-- Extensions required by the Tremor schema: pgvector for embeddings, PostGIS for
-- geography columns, pg_trgm for fuzzy gazetteer name matching.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Two roles, least privilege: tremor_owner runs Alembic migrations (DDL), tremor_app
-- is what the API and worker connect as at runtime (DML only, no DDL).
-- These are fixed, non-secret local-dev passwords for the docker-compose network
-- only; see docs/DECISIONS.md P0-003. A real deployment must replace them.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tremor_owner') THEN
        CREATE ROLE tremor_owner LOGIN PASSWORD 'tremor_owner_dev_pw';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tremor_app') THEN
        CREATE ROLE tremor_app LOGIN PASSWORD 'tremor_app_dev_pw';
    END IF;
END
$$;

ALTER DATABASE tremor OWNER TO tremor_owner;
GRANT ALL PRIVILEGES ON DATABASE tremor TO tremor_owner;

GRANT CONNECT ON DATABASE tremor TO tremor_app;
GRANT USAGE ON SCHEMA public TO tremor_app;

-- Applies to tables/sequences tremor_owner creates from here on (i.e. every
-- Alembic migration), so tremor_app never needs a manual re-grant after `make migrate`.
ALTER DEFAULT PRIVILEGES FOR ROLE tremor_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO tremor_app;
ALTER DEFAULT PRIVILEGES FOR ROLE tremor_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO tremor_app;
