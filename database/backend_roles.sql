-- Least-privilege roles for the PharmaAssist backend (backend/).
-- Run as the migration owner after init.sql:  psql -X -f database/backend_roles.sql "$DATABASE_URL"
-- It creates two NOLOGIN roles. Grant them to the logins your deployment provisions, for example:
--   GRANT pharma_backend TO api_login;              -- DATABASE_URL of the API
--   GRANT pharma_backend_staff TO staff_api_login;  -- STAFF_DATABASE_URL of the API
-- Rerunning the file is safe.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pharma_backend') THEN
        CREATE ROLE pharma_backend NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'pharma_backend_staff') THEN
        CREATE ROLE pharma_backend_staff NOLOGIN;
    END IF;
END $$;

-- Public catalogue: approved labels only.
GRANT USAGE ON SCHEMA pharma_api TO pharma_backend;
GRANT SELECT ON pharma_api.medicines, pharma_api.alternatives, pharma_api.interactions,
    pharma_api.market_offers TO pharma_backend;
GRANT EXECUTE ON FUNCTION pharma_api.search_medicines(text, integer) TO pharma_backend;
GRANT SELECT ON pharma_api.name_aliases TO pharma_backend;

-- The few private columns the API reads: active staff roles, set existence, and a version count.
GRANT USAGE ON SCHEMA pharma TO pharma_backend;
GRANT SELECT (actor_id, staff_role, active) ON pharma.staff_members TO pharma_backend;
GRANT SELECT (set_id) ON pharma.label_sets TO pharma_backend;
GRANT SELECT (label_id) ON pharma.label_versions TO pharma_backend;

-- Accounts, conversations, search history, saved medicines, feedback, password resets, the shared
-- rate-limit store and the translation cache. Rerun this file after adding tables to `app`.
GRANT USAGE ON SCHEMA app TO pharma_backend;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO pharma_backend;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO pharma_backend;

-- Staff API: everything above, the review views, staff membership, and the workflow functions.
-- The functions are SECURITY DEFINER, so the staff role never writes catalogue tables directly.
GRANT pharma_backend TO pharma_backend_staff;
GRANT SELECT ON pharma.review_queue, pharma.label_details, pharma.label_reviews,
    pharma.label_publications, pharma.publication_events, pharma.label_attributes TO pharma_backend_staff;
GRANT SELECT, INSERT, UPDATE ON pharma.staff_members TO pharma_backend_staff;
GRANT EXECUTE ON FUNCTION pharma.review_label(uuid, text, text, text),
    pharma.publish_label(uuid, bigint, text, text),
    pharma.withdraw_label(uuid, text, text) TO pharma_backend_staff;

-- Curated interactions and alternatives, and pharmacy offers (006_curation.sql).
GRANT SELECT ON pharma.curation_proposals, pharma.label_versions, pharma.market_offers TO pharma_backend_staff;
GRANT EXECUTE ON FUNCTION pharma.propose_curation(text, text, uuid, uuid, text, text, text),
    pharma.decide_curation(text, bigint, boolean, text),
    pharma.remove_curation(text, text, uuid, uuid),
    pharma.record_offer(text, uuid, text, text, text, text, numeric, text, text, timestamptz),
    pharma.remove_offer(text, bigint) TO pharma_backend_staff;

-- Medicines in Palestine (008_palestine.sql). To let the API load data/palestine itself at start, make
-- its staff login the owner of the schema; otherwise run: python -m app.cli load-palestine as the owner.
GRANT USAGE ON SCHEMA palestine TO pharma_backend;
GRANT SELECT ON ALL TABLES IN SCHEMA palestine TO pharma_backend;
