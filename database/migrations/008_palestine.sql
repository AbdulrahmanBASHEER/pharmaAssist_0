-- Medicines in Palestine: what the Ministry of Health and Palestinian universities publish about them.
-- The rows come from the files in data/palestine (docs/medicines-in-palestine.md). The app loads them
-- at start when the files are newer than the database, or run: python -m app.cli load-palestine
-- Safe to run again.

CREATE SCHEMA IF NOT EXISTS palestine;

CREATE TABLE IF NOT EXISTS palestine.sources (
    source        text PRIMARY KEY,
    kind          text NOT NULL CHECK (kind IN ('official', 'university', 'study')),
    title_en      text NOT NULL,
    title_ar      text NOT NULL,
    publisher_en  text NOT NULL,
    publisher_ar  text NOT NULL,
    year          integer,
    url           text,
    read_on       date NOT NULL,
    used_for      text NOT NULL,
    read_as       text NOT NULL CHECK (read_as IN ('full', 'extract'))
);
COMMENT ON COLUMN palestine.sources.read_as IS 'extract: only the abstract or a search extract was read, not the whole paper';

-- Every use, side effect, caution and so on has one name in each language
CREATE TABLE IF NOT EXISTS palestine.terms (
    kind     text NOT NULL,
    term     text NOT NULL,
    name_en  text NOT NULL,
    name_ar  text NOT NULL,
    PRIMARY KEY (kind, term)
);

CREATE TABLE IF NOT EXISTS palestine.ingredients (
    ingredient      text PRIMARY KEY,
    name_en         text NOT NULL,
    name_ar         text NOT NULL,
    ingredient_key  text NOT NULL,
    essential       boolean NOT NULL,
    birzeit_manual  boolean NOT NULL
);
COMMENT ON COLUMN palestine.ingredients.ingredient_key IS 'Active ingredients in one spelling, joined by +. Links the formulary, the products and the US labels';
CREATE INDEX IF NOT EXISTS ingredients_key ON palestine.ingredients (ingredient_key);

CREATE TABLE IF NOT EXISTS palestine.formulary_chapters (
    chapter  integer PRIMARY KEY,
    name_en  text NOT NULL,
    name_ar  text NOT NULL
);

-- One row for each monograph: a medicine can have several, such as tablets and eye drops
CREATE TABLE IF NOT EXISTS palestine.formulary_entries (
    entry               integer PRIMARY KEY,
    ingredient          text NOT NULL REFERENCES palestine.ingredients,
    chapter             integer NOT NULL REFERENCES palestine.formulary_chapters,
    page                integer NOT NULL,
    pregnancy_category  text,
    breastfeeding       text CHECK (breastfeeding IN ('compatible', 'avoid', 'caution', 'passes', 'unknown')),
    storage             text[] NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS formulary_entries_ingredient ON palestine.formulary_entries (ingredient);

CREATE TABLE IF NOT EXISTS palestine.formulary_facts (
    entry      integer NOT NULL REFERENCES palestine.formulary_entries,
    kind       text NOT NULL CHECK (kind IN ('use', 'avoid', 'caution', 'side_effect', 'interaction')),
    term       text NOT NULL,
    term_kind  text NOT NULL,
    position   integer NOT NULL,
    PRIMARY KEY (entry, kind, term),
    FOREIGN KEY (term_kind, term) REFERENCES palestine.terms (kind, term)
);
CREATE INDEX IF NOT EXISTS formulary_facts_term ON palestine.formulary_facts (kind, term);

CREATE TABLE IF NOT EXISTS palestine.formulary_forms (
    entry         integer NOT NULL REFERENCES palestine.formulary_entries,
    position      integer NOT NULL,
    presentation  text NOT NULL,
    form          text NOT NULL,
    PRIMARY KEY (entry, position)
);

-- The ministry's register and its list of medicines on the market, joined by name
CREATE TABLE IF NOT EXISTS palestine.products (
    product          text PRIMARY KEY,
    name             text NOT NULL,
    scientific_name  text,
    ingredient_key   text,
    linked_by        text CHECK (linked_by IN ('list', 'brand', 'name')),
    company          text,
    company_ar       text,
    country          text,
    agent            text,
    form             text,
    pack             text,
    origin           text NOT NULL CHECK (origin IN ('local', 'imported')),
    registered       integer,
    listed           boolean NOT NULL
);
COMMENT ON COLUMN palestine.products.linked_by IS 'How the ingredient is known: list = the ministry names it, brand = other packs of the brand have it, name = the product is named after it';
COMMENT ON COLUMN palestine.products.registered IS 'Number in the ministry register, when the product was found there';
CREATE INDEX IF NOT EXISTS products_key ON palestine.products (ingredient_key);

CREATE TABLE IF NOT EXISTS palestine.essential_medicines (
    item            integer PRIMARY KEY,
    code            text,
    name            text NOT NULL,
    ingredient_key  text,
    form            text,
    medicine_group  text
);

CREATE TABLE IF NOT EXISTS palestine.brands (
    brand            text NOT NULL,
    other_spellings  text,
    brand_ar         text,
    ingredient       text NOT NULL,
    ingredient_key   text,
    company          text,
    origin           text,
    source_urls      text NOT NULL,
    PRIMARY KEY (brand, ingredient)
);

CREATE TABLE IF NOT EXISTS palestine.study_findings (
    finding         integer PRIMARY KEY,
    ingredient_key  text,
    source          text NOT NULL REFERENCES palestine.sources,
    text_en         text NOT NULL,
    text_ar         text NOT NULL
);
CREATE INDEX IF NOT EXISTS study_findings_key ON palestine.study_findings (ingredient_key);

CREATE TABLE IF NOT EXISTS palestine.loads (
    files_sha256  text PRIMARY KEY,
    loaded_at     timestamptz NOT NULL DEFAULT now()
);

-- Everything about a medicine in readable rows, for people who open the database with a SQL tool
CREATE OR REPLACE VIEW palestine.medicine_information AS
SELECT i.name_en AS medicine, i.name_ar AS medicine_ar, f.kind, t.name_en AS information, t.name_ar AS information_ar,
       e.page AS formulary_page, c.name_en AS chapter
FROM palestine.formulary_facts f
JOIN palestine.formulary_entries e USING (entry)
JOIN palestine.ingredients i USING (ingredient)
JOIN palestine.formulary_chapters c USING (chapter)
JOIN palestine.terms t ON (t.kind, t.term) = (f.term_kind, f.term)
ORDER BY i.name_en, e.page, f.kind, f.position;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pharma_backend') THEN
        GRANT USAGE ON SCHEMA palestine TO pharma_backend;
        GRANT SELECT ON ALL TABLES IN SCHEMA palestine TO pharma_backend;
    END IF;
END;
$$;
