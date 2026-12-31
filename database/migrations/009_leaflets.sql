-- Leaflets that Palestinian companies publish for their own medicines, and more from the Ministry of Health
-- register: what each product is used for and when its registration ends. The rows come from data/palestine;
-- the leaflets themselves stay on the companies' sites (docs/medicines-in-palestine.md). Safe to run again.

ALTER TABLE palestine.sources DROP CONSTRAINT IF EXISTS sources_kind_check;
ALTER TABLE palestine.sources ADD CONSTRAINT sources_kind_check CHECK (kind IN ('official', 'university', 'study', 'company'));

ALTER TABLE palestine.products ADD COLUMN IF NOT EXISTS uses text[] NOT NULL DEFAULT '{}';
ALTER TABLE palestine.products ADD COLUMN IF NOT EXISTS registered_until date;
ALTER TABLE palestine.products DROP CONSTRAINT IF EXISTS products_linked_by_check;
ALTER TABLE palestine.products ADD CONSTRAINT products_linked_by_check CHECK (linked_by IN ('register', 'list', 'brand', 'name', 'checked'));
COMMENT ON COLUMN palestine.products.uses IS 'Terms of the kind use, read from the product''s page in the ministry register';
COMMENT ON COLUMN palestine.products.linked_by IS 'How the ingredient is known: register or list = the ministry names it, brand = other packs of the brand have it, name = the product is named after it, checked = a source outside the lists, named in data/israel/brand_ingredients.csv';

-- Arabic names of ingredients the formulary does not have
CREATE TABLE IF NOT EXISTS palestine.ingredient_names (
    ingredient_key  text PRIMARY KEY,
    name_ar         text NOT NULL
);

CREATE TABLE IF NOT EXISTS palestine.leaflets (
    leaflet         integer PRIMARY KEY,
    name            text NOT NULL,
    ingredient_key  text NOT NULL,
    company         text NOT NULL,
    company_ar      text NOT NULL,
    source          text NOT NULL REFERENCES palestine.sources,
    url             text NOT NULL,
    page_url        text,
    languages       text[] NOT NULL,
    revised         text
);
COMMENT ON COLUMN palestine.leaflets.revised IS 'Year and month printed on the leaflet, when it was found';
CREATE INDEX IF NOT EXISTS leaflets_key ON palestine.leaflets (ingredient_key);

CREATE TABLE IF NOT EXISTS palestine.leaflet_facts (
    leaflet    integer NOT NULL REFERENCES palestine.leaflets,
    kind       text NOT NULL CHECK (kind IN ('use', 'avoid', 'caution', 'side_effect', 'interaction')),
    term       text NOT NULL,
    term_kind  text NOT NULL,
    position   integer NOT NULL,
    PRIMARY KEY (leaflet, kind, term),
    FOREIGN KEY (term_kind, term) REFERENCES palestine.terms (kind, term)
);

-- The same readable rows as medicine_information, from the companies' leaflets
CREATE OR REPLACE VIEW palestine.leaflet_information AS
SELECT l.name AS leaflet, l.company, l.ingredient_key, f.kind, t.name_en AS information, t.name_ar AS information_ar, l.url
FROM palestine.leaflet_facts f
JOIN palestine.leaflets l USING (leaflet)
JOIN palestine.terms t ON (t.kind, t.term) = (f.term_kind, f.term)
ORDER BY l.name, f.kind, f.position;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pharma_backend') THEN
        GRANT SELECT ON ALL TABLES IN SCHEMA palestine TO pharma_backend;
    END IF;
END;
$$;
