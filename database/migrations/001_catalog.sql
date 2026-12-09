CREATE SCHEMA IF NOT EXISTS pharma;

CREATE TABLE IF NOT EXISTS pharma.import_batches (
    batch_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset_key text NOT NULL CHECK (btrim(dataset_key) <> ''),
    source_name text NOT NULL CHECK (btrim(source_name) <> ''),
    source_endpoint text NOT NULL,
    market text NOT NULL CHECK (market ~ '^[A-Z]{2}$'),
    fetched_at timestamptz NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now(),
    raw_sha256 text NOT NULL CHECK (raw_sha256 ~ '^[0-9a-f]{64}$'),
    labels_sha256 text NOT NULL CHECK (labels_sha256 ~ '^[0-9a-f]{64}$'),
    quality_sha256 text NOT NULL CHECK (quality_sha256 ~ '^[0-9a-f]{64}$'),
    raw_payload jsonb NOT NULL CHECK (jsonb_typeof(raw_payload) = 'object'),
    quality_report jsonb NOT NULL CHECK (jsonb_typeof(quality_report) = 'object'),
    UNIQUE (dataset_key, raw_sha256, labels_sha256, quality_sha256)
);

CREATE TABLE IF NOT EXISTS pharma.label_sets (
    set_id uuid PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS pharma.label_versions (
    label_id uuid PRIMARY KEY,
    set_id uuid NOT NULL REFERENCES pharma.label_sets,
    version integer NOT NULL CHECK (version > 0),
    effective_date date NOT NULL,
    source_url text NOT NULL CHECK (source_url LIKE 'https://%'),
    market text NOT NULL CHECK (market ~ '^[A-Z]{2}$'),
    content_sha256 bytea NOT NULL,
    UNIQUE (set_id, label_id)
);

CREATE INDEX IF NOT EXISTS label_versions_set_date_idx
    ON pharma.label_versions (set_id, effective_date DESC, version DESC);

CREATE TABLE IF NOT EXISTS pharma.batch_labels (
    batch_id bigint NOT NULL REFERENCES pharma.import_batches,
    label_id uuid NOT NULL REFERENCES pharma.label_versions,
    source_order integer NOT NULL CHECK (source_order > 0),
    sample_terms text[] NOT NULL,
    PRIMARY KEY (batch_id, label_id),
    UNIQUE (batch_id, source_order)
);

CREATE TABLE IF NOT EXISTS pharma.label_attributes (
    label_id uuid NOT NULL REFERENCES pharma.label_versions,
    attribute text NOT NULL CHECK (attribute ~ '^[a-z][a-z0-9_]*$'),
    position integer NOT NULL CHECK (position > 0),
    value text NOT NULL CHECK (btrim(value) <> ''),
    PRIMARY KEY (label_id, attribute, position)
);

CREATE TABLE IF NOT EXISTS pharma.label_sections (
    label_id uuid NOT NULL REFERENCES pharma.label_versions,
    section text NOT NULL CHECK (section ~ '^[a-z][a-z0-9_]*$'),
    position integer NOT NULL CHECK (position > 0),
    content text NOT NULL CHECK (btrim(content) <> ''),
    PRIMARY KEY (label_id, section, position)
);

CREATE OR REPLACE FUNCTION pharma.import_label_batch(
    p_dataset_key text, p_raw_sha256 text, p_labels_sha256 text, p_quality_sha256 text,
    p_raw_payload jsonb, p_normalized_payload jsonb, p_quality_payload jsonb
) RETURNS bigint
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $$
DECLARE
    imported_batch_id bigint;
    conflicting_label_id uuid;
BEGIN
    IF jsonb_typeof(p_normalized_payload->'labels') IS DISTINCT FROM 'array'
       OR jsonb_array_length(p_normalized_payload->'labels') = 0
       OR p_normalized_payload->>'raw_sha256' IS DISTINCT FROM p_raw_sha256
       OR p_quality_payload->>'raw_sha256' IS DISTINCT FROM p_raw_sha256
       OR EXISTS (
           SELECT 1 FROM jsonb_array_elements(p_normalized_payload->'labels') AS source(label)
           WHERE source.label->>'review_status' IS DISTINCT FROM 'pending_review'
       ) THEN
        RAISE EXCEPTION 'Invalid normalized input for dataset %', p_dataset_key;
    END IF;

    INSERT INTO pharma.import_batches (
        dataset_key, source_name, source_endpoint, market, fetched_at, raw_sha256,
        labels_sha256, quality_sha256, raw_payload, quality_report
    ) VALUES (
        p_dataset_key, p_normalized_payload->>'source', p_raw_payload->>'endpoint',
        p_normalized_payload->>'market', (p_normalized_payload->>'fetched_at_utc')::timestamptz,
        p_raw_sha256, p_labels_sha256, p_quality_sha256, p_raw_payload, p_quality_payload
    ) ON CONFLICT (dataset_key, raw_sha256, labels_sha256, quality_sha256) DO NOTHING
    RETURNING batch_id INTO imported_batch_id;

    IF imported_batch_id IS NULL THEN
        SELECT b.batch_id INTO STRICT imported_batch_id FROM pharma.import_batches AS b
        WHERE b.dataset_key = p_dataset_key AND b.raw_sha256 = p_raw_sha256
          AND b.labels_sha256 = p_labels_sha256 AND b.quality_sha256 = p_quality_sha256;
        RETURN imported_batch_id;
    END IF;

    INSERT INTO pharma.label_sets (set_id)
    SELECT DISTINCT (source.label->>'set_id')::uuid
    FROM jsonb_array_elements(p_normalized_payload->'labels') AS source(label)
    ORDER BY 1
    ON CONFLICT DO NOTHING;

    INSERT INTO pharma.label_versions (
        label_id, set_id, version, effective_date, source_url, market, content_sha256
    )
    SELECT (source.label->>'label_id')::uuid, (source.label->>'set_id')::uuid,
           (source.label->>'version')::integer, (source.label->>'effective_date')::date,
           source.label->>'source_url', p_normalized_payload->>'market',
           sha256(convert_to((source.label - ARRAY['sample_terms', 'review_status'])::text, 'UTF8'))
    FROM jsonb_array_elements(p_normalized_payload->'labels') AS source(label)
    ORDER BY 1
    ON CONFLICT (label_id) DO NOTHING;

    SELECT version.label_id INTO conflicting_label_id
    FROM jsonb_array_elements(p_normalized_payload->'labels') AS source(label)
    JOIN pharma.label_versions AS version ON version.label_id = (source.label->>'label_id')::uuid
    WHERE version.market <> p_normalized_payload->>'market'
       OR version.content_sha256 <> sha256(convert_to(
           (source.label - ARRAY['sample_terms', 'review_status'])::text, 'UTF8'))
    LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'Conflicting content for source label ID % in %', conflicting_label_id, p_dataset_key;
    END IF;

    INSERT INTO pharma.batch_labels (batch_id, label_id, source_order, sample_terms)
    SELECT imported_batch_id, (source.label->>'label_id')::uuid, source.source_order,
           ARRAY(SELECT jsonb_array_elements_text(source.label->'sample_terms'))
    FROM jsonb_array_elements(p_normalized_payload->'labels') WITH ORDINALITY AS source(label, source_order);

    INSERT INTO pharma.label_attributes (label_id, attribute, position, value)
    SELECT (source.label->>'label_id')::uuid, entry.key, item.position, item.value
    FROM jsonb_array_elements(p_normalized_payload->'labels') AS source(label)
    CROSS JOIN LATERAL jsonb_each(source.label->'annotations') AS entry
    CROSS JOIN LATERAL jsonb_array_elements_text(entry.value) WITH ORDINALITY AS item(value, position)
    ORDER BY 1, 2, 3
    ON CONFLICT DO NOTHING;

    INSERT INTO pharma.label_sections (label_id, section, position, content)
    SELECT (source.label->>'label_id')::uuid, entry.key, item.position, item.value
    FROM jsonb_array_elements(p_normalized_payload->'labels') AS source(label)
    CROSS JOIN LATERAL jsonb_each(source.label->'sections') AS entry
    CROSS JOIN LATERAL jsonb_array_elements_text(entry.value) WITH ORDINALITY AS item(value, position)
    ORDER BY 1, 2, 3
    ON CONFLICT DO NOTHING;

    RETURN imported_batch_id;
END;
$$;

REVOKE EXECUTE ON FUNCTION pharma.import_label_batch(text, text, text, text, jsonb, jsonb, jsonb) FROM PUBLIC;
