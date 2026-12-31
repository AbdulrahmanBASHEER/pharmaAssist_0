-- Products that are only on the Israeli Ministry of Health's prescription price list. Many reach pharmacies and
-- hospitals here, but they are not on the lists of the Palestinian ministry, and the app says so. The rows come from
-- data/israel (docs/medicines-in-palestine.md). Safe to run again.

ALTER TABLE palestine.products DROP CONSTRAINT IF EXISTS products_origin_check;
ALTER TABLE palestine.products ADD CONSTRAINT products_origin_check CHECK (origin IN ('local', 'imported', 'israel'));
COMMENT ON COLUMN palestine.products.origin IS 'local = made in Palestine, imported = on a list of the Palestinian ministry, israel = only on the Israeli ministry''s price list';
