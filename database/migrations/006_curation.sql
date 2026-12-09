-- Pharmacist-reviewed interactions and alternatives (propose, then approve), pharmacy offers
-- entered by staff, and Arabic and international names that point to catalogue ingredients.

-- Proposals: a pharmacist proposes, a different admin approves. Approval writes the existing
-- curated tables, which keep the two-person rule.
CREATE TABLE IF NOT EXISTS pharma.curation_proposals (
    proposal_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('interaction', 'alternative')),
    first_label_id uuid NOT NULL REFERENCES pharma.label_versions,
    second_label_id uuid NOT NULL REFERENCES pharma.label_versions,
    severity text CHECK (severity IN ('contraindicated', 'major', 'moderate', 'minor')),
    statement text NOT NULL CHECK (btrim(statement) <> '' AND length(statement) <= 2000),
    evidence_url text NOT NULL CHECK (evidence_url LIKE 'https://%'),
    pharmacist_id text NOT NULL REFERENCES pharma.staff_members,
    proposed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    admin_id text REFERENCES pharma.staff_members,
    decided_at timestamptz,
    decision_notes text,
    CHECK (first_label_id <> second_label_id),
    CHECK ((kind = 'interaction') = (severity IS NOT NULL)),
    CHECK ((status = 'pending') = (admin_id IS NULL AND decided_at IS NULL))
);
CREATE INDEX IF NOT EXISTS curation_proposals_pending_idx
    ON pharma.curation_proposals (proposed_at) WHERE status = 'pending';

CREATE OR REPLACE FUNCTION pharma.propose_curation(
    p_pharmacist_id text, p_kind text, p_first_set_id uuid, p_second_set_id uuid,
    p_severity text, p_statement text, p_evidence_url text
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    first_label uuid;
    second_label uuid;
    new_id bigint;
BEGIN
    PERFORM 1 FROM pharma.staff_members
    WHERE actor_id = p_pharmacist_id AND staff_role = 'pharmacist' AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Only an active pharmacist can propose curated data' USING ERRCODE = '42501';
    END IF;
    IF p_first_set_id = p_second_set_id THEN
        RAISE EXCEPTION 'Choose two different medicines';
    END IF;
    SELECT label_id INTO first_label FROM pharma.label_publications WHERE set_id = p_first_set_id;
    SELECT label_id INTO second_label FROM pharma.label_publications WHERE set_id = p_second_set_id;
    IF first_label IS NULL OR second_label IS NULL THEN
        RAISE EXCEPTION 'Both medicines must have a published label';
    END IF;
    INSERT INTO pharma.curation_proposals (kind, first_label_id, second_label_id, severity, statement,
                                           evidence_url, pharmacist_id)
    VALUES (p_kind, first_label, second_label, CASE WHEN p_kind = 'interaction' THEN p_severity END,
            btrim(p_statement), p_evidence_url, p_pharmacist_id)
    RETURNING proposal_id INTO new_id;
    RETURN new_id;
END;
$$;

CREATE OR REPLACE FUNCTION pharma.decide_curation(
    p_admin_id text, p_proposal_id bigint, p_approve boolean, p_notes text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    proposal pharma.curation_proposals%ROWTYPE;
BEGIN
    PERFORM 1 FROM pharma.staff_members WHERE actor_id = p_admin_id AND staff_role = 'admin' AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Only an active admin can approve curated data' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO proposal FROM pharma.curation_proposals WHERE proposal_id = p_proposal_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Proposal % does not exist', p_proposal_id;
    END IF;
    IF proposal.status <> 'pending' THEN
        RAISE EXCEPTION 'Proposal % was already %', p_proposal_id, proposal.status;
    END IF;
    IF proposal.pharmacist_id = p_admin_id THEN
        RAISE EXCEPTION 'The admin who approves must be a different person from the pharmacist who proposed';
    END IF;

    IF p_approve THEN
        PERFORM 1 FROM pharma.label_publications WHERE label_id = proposal.first_label_id;
        IF FOUND THEN
            PERFORM 1 FROM pharma.label_publications WHERE label_id = proposal.second_label_id;
        END IF;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'A label in this proposal is no longer the published version; propose it again';
        END IF;
        IF proposal.kind = 'interaction' THEN
            INSERT INTO pharma.curated_interactions (first_label_id, second_label_id, evidence_url, summary,
                                                     severity, pharmacist_id, admin_id, reviewed_at, approved_at)
            VALUES (least(proposal.first_label_id, proposal.second_label_id),
                    greatest(proposal.first_label_id, proposal.second_label_id),
                    proposal.evidence_url, proposal.statement, proposal.severity, proposal.pharmacist_id,
                    p_admin_id, proposal.proposed_at, clock_timestamp())
            ON CONFLICT (first_label_id, second_label_id) DO UPDATE
            SET evidence_url = EXCLUDED.evidence_url, summary = EXCLUDED.summary, severity = EXCLUDED.severity,
                pharmacist_id = EXCLUDED.pharmacist_id, admin_id = EXCLUDED.admin_id,
                reviewed_at = EXCLUDED.reviewed_at, approved_at = EXCLUDED.approved_at;
        ELSE
            INSERT INTO pharma.curated_alternatives (label_id, alternative_label_id, evidence_url, rationale,
                                                     pharmacist_id, admin_id, reviewed_at, approved_at)
            VALUES (proposal.first_label_id, proposal.second_label_id, proposal.evidence_url, proposal.statement,
                    proposal.pharmacist_id, p_admin_id, proposal.proposed_at, clock_timestamp())
            ON CONFLICT (label_id, alternative_label_id) DO UPDATE
            SET evidence_url = EXCLUDED.evidence_url, rationale = EXCLUDED.rationale,
                pharmacist_id = EXCLUDED.pharmacist_id, admin_id = EXCLUDED.admin_id,
                reviewed_at = EXCLUDED.reviewed_at, approved_at = EXCLUDED.approved_at;
        END IF;
    END IF;

    UPDATE pharma.curation_proposals
    SET status = CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END,
        admin_id = p_admin_id, decided_at = clock_timestamp(), decision_notes = nullif(btrim(p_notes), '')
    WHERE proposal_id = p_proposal_id;
    RETURN CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END;
END;
$$;

CREATE OR REPLACE FUNCTION pharma.remove_curation(
    p_admin_id text, p_kind text, p_first_set_id uuid, p_second_set_id uuid
) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    removed integer;
BEGIN
    PERFORM 1 FROM pharma.staff_members WHERE actor_id = p_admin_id AND staff_role = 'admin' AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Only an active admin can remove curated data' USING ERRCODE = '42501';
    END IF;
    IF p_kind = 'interaction' THEN
        DELETE FROM pharma.curated_interactions AS entry
        USING pharma.label_versions AS a, pharma.label_versions AS b
        WHERE a.label_id = entry.first_label_id AND b.label_id = entry.second_label_id
          AND ((a.set_id = p_first_set_id AND b.set_id = p_second_set_id)
               OR (a.set_id = p_second_set_id AND b.set_id = p_first_set_id));
    ELSE
        DELETE FROM pharma.curated_alternatives AS entry
        USING pharma.label_versions AS a, pharma.label_versions AS b
        WHERE a.label_id = entry.label_id AND b.label_id = entry.alternative_label_id
          AND a.set_id = p_first_set_id AND b.set_id = p_second_set_id;
    END IF;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed > 0;
END;
$$;

-- Offers: who entered them, where the pharmacy is, and when.
ALTER TABLE pharma.market_offers
    ADD COLUMN IF NOT EXISTS city text CHECK (city IS NULL OR (btrim(city) <> '' AND length(city) <= 80)),
    ADD COLUMN IF NOT EXISTS entered_by text REFERENCES pharma.staff_members,
    ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();

CREATE OR REPLACE FUNCTION pharma.record_offer(
    p_actor_id text, p_set_id uuid, p_pharmacy_name text, p_city text, p_country_code text,
    p_availability text, p_price numeric, p_currency text, p_source_url text, p_observed_at timestamptz
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    new_id bigint;
BEGIN
    PERFORM 1 FROM pharma.staff_members WHERE actor_id = p_actor_id AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Only active staff can record pharmacy offers' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM pharma.label_publications WHERE set_id = p_set_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Offers can only be recorded for a medicine with a published label';
    END IF;
    IF p_observed_at > clock_timestamp() + interval '5 minutes' THEN
        RAISE EXCEPTION 'The observation time is in the future';
    END IF;
    INSERT INTO pharma.market_offers (set_id, pharmacy_name, city, country_code, availability, price, currency,
                                      source_url, observed_at, entered_by)
    VALUES (p_set_id, btrim(p_pharmacy_name), nullif(btrim(p_city), ''), upper(p_country_code), p_availability,
            p_price, upper(p_currency), p_source_url, p_observed_at, p_actor_id)
    RETURNING offer_id INTO new_id;
    RETURN new_id;
END;
$$;

CREATE OR REPLACE FUNCTION pharma.remove_offer(p_actor_id text, p_offer_id bigint) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    role text;
    removed integer;
BEGIN
    SELECT staff_role INTO role FROM pharma.staff_members WHERE actor_id = p_actor_id AND active;
    IF role IS NULL THEN
        RAISE EXCEPTION 'Only active staff can remove pharmacy offers' USING ERRCODE = '42501';
    END IF;
    DELETE FROM pharma.market_offers
    WHERE offer_id = p_offer_id AND (role = 'admin' OR entered_by = p_actor_id);
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed > 0;
END;
$$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA pharma FROM PUBLIC;

-- New columns go at the end so the view keeps its existing shape.
CREATE OR REPLACE VIEW pharma_api.market_offers AS
SELECT offer.set_id AS medicine_id, offer.pharmacy_name, offer.country_code, offer.availability,
       offer.price, offer.currency, offer.source_url, offer.observed_at, offer.offer_id, offer.city
FROM pharma.market_offers AS offer
JOIN pharma.label_publications AS publication USING (set_id);

-- Names people type that are not in the US labels: Arabic names, international names and
-- brands sold in the region. Each points to an English search term.
CREATE TABLE IF NOT EXISTS pharma.name_aliases (
    alias text NOT NULL CHECK (btrim(alias) <> ''),
    language text NOT NULL CHECK (language IN ('ar', 'en')),
    kind text NOT NULL CHECK (kind IN ('ingredient_name', 'international_name', 'regional_brand')),
    target text NOT NULL CHECK (btrim(target) <> ''),
    note text,
    PRIMARY KEY (alias, target)
);

CREATE OR REPLACE VIEW pharma_api.name_aliases AS
SELECT alias, language, kind, target, note FROM pharma.name_aliases;
