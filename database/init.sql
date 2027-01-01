\set ON_ERROR_STOP on
BEGIN;
\ir migrations/001_catalog.sql
\ir migrations/002_publication.sql
\ir migrations/003_read_api.sql
\ir migrations/004_app.sql
\ir migrations/005_app_security.sql
\ir migrations/006_curation.sql
\ir migrations/007_name_aliases.sql
\ir migrations/008_palestine.sql
\ir migrations/009_leaflets.sql
\ir migrations/010_notices.sql
\ir migrations/011_israel.sql
\ir migrations/012_accounts_and_photos.sql
\ir migrations/013_owner_notices.sql
COMMIT;
