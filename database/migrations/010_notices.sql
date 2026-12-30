-- What the Ministry of Health published about single medicines (recalls, safety letters, falsified and unsafe
-- products), its list of controlled medicines, and safety facts from the US label of ingredients that neither the
-- formulary nor a local leaflet covers. The rows come from data/palestine; the letters stay on the ministry's site
-- (docs/medicines-in-palestine.md). Safe to run again.

CREATE TABLE IF NOT EXISTS palestine.notices (
    notice           text PRIMARY KEY,
    published        date NOT NULL,
    kind             text NOT NULL CHECK (kind IN ('recall', 'safety', 'fake', 'unsafe')),
    subject_en       text NOT NULL,
    subject_ar       text NOT NULL,
    brands           text[] NOT NULL,
    ingredient_keys  text[] NOT NULL,
    batches          text[] NOT NULL,
    every_batch      boolean NOT NULL,
    company          text,
    company_ar       text,
    expires          text,
    url              text NOT NULL
);
COMMENT ON COLUMN palestine.notices.kind IS 'recall = taken off the market, safety = a safety letter to health workers, fake = a falsified product was found, unsafe = an unregistered product the ministry warned about';
COMMENT ON COLUMN palestine.notices.batches IS 'Batch numbers printed in the letter; empty with every_batch false means they are only in the letter';
CREATE INDEX IF NOT EXISTS notices_keys ON palestine.notices USING gin (ingredient_keys);

CREATE TABLE IF NOT EXISTS palestine.controlled (
    ingredient_key  text PRIMARY KEY,
    name_ar         text NOT NULL,
    level           text NOT NULL CHECK (level IN ('narcotic', 'controlled')),
    brands          text NOT NULL
);
COMMENT ON TABLE palestine.controlled IS 'Medicines the ministry lets out only with its unified prescription, from its 2026 tables';

CREATE TABLE IF NOT EXISTS palestine.us_labels (
    ingredient_key  text PRIMARY KEY,
    set_id          uuid NOT NULL,
    labels          integer NOT NULL
);
COMMENT ON COLUMN palestine.us_labels.set_id IS 'One DailyMed label the facts can be read in';
COMMENT ON COLUMN palestine.us_labels.labels IS 'How many labels with only this ingredient were read';

CREATE TABLE IF NOT EXISTS palestine.us_label_facts (
    ingredient_key  text NOT NULL REFERENCES palestine.us_labels,
    kind            text NOT NULL CHECK (kind IN ('use', 'avoid', 'caution', 'side_effect', 'interaction')),
    term            text NOT NULL,
    term_kind       text NOT NULL,
    position        integer NOT NULL,
    PRIMARY KEY (ingredient_key, kind, term),
    FOREIGN KEY (term_kind, term) REFERENCES palestine.terms (kind, term)
);

-- Notices next to the products they may concern
CREATE OR REPLACE VIEW palestine.product_notices AS
SELECT p.name AS product, p.company, n.published, n.kind, n.subject_en AS notice_about, n.batches, n.every_batch, n.url
FROM palestine.notices n
JOIN LATERAL unnest(n.brands) AS brand ON true
JOIN palestine.products p ON lower(p.name) = brand OR lower(p.name) LIKE brand || ' %' OR lower(p.name) LIKE brand || '-%'
ORDER BY n.published DESC, p.name;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pharma_backend') THEN
        GRANT SELECT ON ALL TABLES IN SCHEMA palestine TO pharma_backend;
    END IF;
END;
$$;
