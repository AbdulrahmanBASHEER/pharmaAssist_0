CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS fuzzystrmatch WITH SCHEMA public;
CREATE SCHEMA IF NOT EXISTS pharma_api;

CREATE OR REPLACE VIEW pharma.label_details AS
SELECT l.set_id AS medicine_id, l.label_id, l.version, l.effective_date, l.source_url, l.market,
       '{"brand_name": [], "generic_name": [], "substance_name": [], "manufacturer_name": [],
          "route": [], "product_type": [], "product_ndc": [], "rxcui": []}'::jsonb
           || COALESCE(attributes.values, '{}'::jsonb) AS attributes,
       COALESCE(sections.values, '{}'::jsonb) AS sections
FROM pharma.label_versions AS l
LEFT JOIN LATERAL (
    SELECT jsonb_object_agg(attribute, entries) AS values
    FROM (
        SELECT attribute, jsonb_agg(value ORDER BY position) AS entries
        FROM pharma.label_attributes WHERE label_id = l.label_id GROUP BY attribute
    ) AS grouped
) AS attributes ON true
LEFT JOIN LATERAL (
    SELECT jsonb_object_agg(section, entries) AS values
    FROM (
        SELECT section, jsonb_agg(content ORDER BY position) AS entries
        FROM pharma.label_sections WHERE label_id = l.label_id GROUP BY section
    ) AS grouped
) AS sections ON true;

CREATE OR REPLACE VIEW pharma.review_queue AS
SELECT b.batch_id, b.dataset_key, member.source_order, member.sample_terms,
       l.set_id AS medicine_id, l.label_id, l.version, l.effective_date, l.market,
       recent.review_id, recent.decision, recent.reviewed_at,
       CASE WHEN p.label_id IS NOT NULL THEN 'published'
            ELSE COALESCE(recent.decision, 'pending_review') END AS review_status
FROM pharma.batch_labels AS member
JOIN pharma.import_batches AS b USING (batch_id)
JOIN pharma.label_versions AS l USING (label_id)
LEFT JOIN pharma.label_publications AS p USING (label_id)
LEFT JOIN LATERAL (
    SELECT review_id, decision, reviewed_at
    FROM pharma.label_reviews WHERE label_id = l.label_id
    ORDER BY review_id DESC LIMIT 1
) AS recent ON true;

CREATE OR REPLACE VIEW pharma_api.medicines AS
SELECT detail.*, publication.published_at
FROM pharma.label_publications AS publication
JOIN pharma.label_details AS detail USING (label_id);

CREATE OR REPLACE VIEW pharma_api.alternatives AS
SELECT original.set_id AS medicine_id, replacement.set_id AS alternative_medicine_id,
       entry.evidence_url, entry.rationale, entry.reviewed_at
FROM pharma.curated_alternatives AS entry
JOIN pharma.label_publications AS original ON original.label_id = entry.label_id
JOIN pharma.label_publications AS replacement ON replacement.label_id = entry.alternative_label_id;

CREATE OR REPLACE VIEW pharma_api.interactions AS
SELECT least(first_label.set_id, second_label.set_id) AS first_medicine_id,
       greatest(first_label.set_id, second_label.set_id) AS second_medicine_id,
       entry.evidence_url, entry.summary, entry.severity, entry.reviewed_at
FROM pharma.curated_interactions AS entry
JOIN pharma.label_publications AS first_label ON first_label.label_id = entry.first_label_id
JOIN pharma.label_publications AS second_label ON second_label.label_id = entry.second_label_id;

CREATE OR REPLACE VIEW pharma_api.market_offers AS
SELECT offer.set_id AS medicine_id, offer.pharmacy_name, offer.country_code, offer.availability,
       offer.price, offer.currency, offer.source_url, offer.observed_at
FROM pharma.market_offers AS offer
JOIN pharma.label_publications AS publication USING (set_id);

CREATE OR REPLACE FUNCTION pharma.normalize_name(input text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $$
    SELECT btrim(regexp_replace(lower(input), '[^[:alnum:]]+', ' ', 'g'));
$$;

CREATE OR REPLACE FUNCTION pharma.find_label_matches(p_query text, p_limit integer, p_batch_id bigint)
RETURNS TABLE (
    medicine_id uuid, label_id uuid, display_name text, matched_name text, match_kind text, score real
)
LANGUAGE sql STABLE
SET search_path = pg_catalog
AS $$
    WITH query AS (
        SELECT lower(btrim(p_query)) AS exact_name, pharma.normalize_name(p_query) AS normalized_name
        WHERE length(btrim(p_query)) BETWEEN 1 AND 120
    ), eligible AS (
        SELECT p.label_id FROM pharma.label_publications AS p WHERE p_batch_id IS NULL
        UNION ALL
        SELECT b.label_id FROM pharma.batch_labels AS b WHERE b.batch_id = p_batch_id
    ), terms AS (
        SELECT labels.set_id, labels.label_id, attribute.value, attribute.attribute,
               lower(btrim(attribute.value)) AS exact_name,
               pharma.normalize_name(attribute.value) AS normalized_name
        FROM eligible
        JOIN pharma.label_versions AS labels USING (label_id)
        JOIN pharma.label_attributes AS attribute USING (label_id)
        WHERE attribute.attribute IN ('brand_name', 'generic_name', 'substance_name')
    ), matches AS (
        SELECT terms.*,
               CASE
                   WHEN terms.exact_name = query.exact_name AND terms.attribute <> 'substance_name' THEN 1
                   WHEN terms.normalized_name = query.normalized_name AND terms.attribute <> 'substance_name' THEN 2
                   WHEN terms.attribute = 'brand_name' AND length(query.normalized_name) >= 4
                        AND strpos(' ' || terms.normalized_name || ' ', ' ' || query.normalized_name || ' ') > 0 THEN 3
                   WHEN terms.normalized_name = query.normalized_name THEN 4
                   WHEN length(query.normalized_name) >= 3 AND comparison.similarity >= 0.38 THEN 5
                   WHEN length(query.normalized_name) >= 4 AND length(terms.normalized_name) BETWEEN 4 AND 255 THEN
                       CASE WHEN public.levenshtein_less_equal(query.normalized_name, terms.normalized_name, 1) = 1
                            THEN 5 END
               END AS match_rank,
               comparison.similarity
        FROM terms CROSS JOIN query
        CROSS JOIN LATERAL (
            SELECT public.similarity(query.normalized_name, terms.normalized_name) AS similarity
        ) AS comparison
        WHERE query.normalized_name <> '' AND terms.normalized_name <> ''
    ), best_per_label AS (
        SELECT DISTINCT ON (matches.label_id) matches.* FROM matches WHERE match_rank IS NOT NULL
        ORDER BY matches.label_id, match_rank, similarity DESC, attribute, value
    )
    SELECT best.set_id, best.label_id, COALESCE(display.value, best.value), best.value,
           CASE best.match_rank WHEN 1 THEN 'exact_name' WHEN 2 THEN 'normalized_name'
                WHEN 3 THEN 'brand_variant' WHEN 4 THEN 'ingredient' ELSE 'similar_name' END,
           CASE WHEN best.match_rank IN (1, 2, 4) THEN 1::real ELSE best.similarity END
    FROM best_per_label AS best
    LEFT JOIN LATERAL (
        SELECT a.value FROM pharma.label_attributes AS a
        WHERE a.label_id = best.label_id AND a.attribute IN ('brand_name', 'generic_name')
        ORDER BY a.attribute, a.position LIMIT 1
    ) AS display ON true
    ORDER BY best.match_rank, best.similarity DESC, lower(COALESCE(display.value, best.value)), best.label_id
    LIMIT greatest(1, least(COALESCE(p_limit, 20), 50));
$$;

CREATE OR REPLACE FUNCTION pharma_api.search_medicines(p_query text, p_limit integer DEFAULT 20)
RETURNS TABLE (
    medicine_id uuid, label_id uuid, display_name text, matched_name text, match_kind text, score real
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog
AS $$
    SELECT * FROM pharma.find_label_matches(p_query, p_limit, NULL);
$$;

CREATE OR REPLACE FUNCTION pharma.preview_search(p_batch_id bigint, p_query text, p_limit integer DEFAULT 20)
RETURNS TABLE (
    medicine_id uuid, label_id uuid, display_name text, matched_name text, match_kind text, score real
)
LANGUAGE sql STABLE
SET search_path = pg_catalog
AS $$
    SELECT result.* FROM pharma.find_label_matches(p_query, p_limit, p_batch_id) AS result
    WHERE p_batch_id IS NOT NULL;
$$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA pharma FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION pharma_api.search_medicines(text, integer) FROM PUBLIC;
