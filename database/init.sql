\set ON_ERROR_STOP on
BEGIN;
\ir migrations/001_catalog.sql
\ir migrations/002_publication.sql
\ir migrations/003_read_api.sql
\ir migrations/004_app.sql
COMMIT;
