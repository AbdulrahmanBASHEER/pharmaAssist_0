CREATE TABLE IF NOT EXISTS pharma.staff_members (
    actor_id text PRIMARY KEY CHECK (btrim(actor_id) <> ''),
    staff_role text NOT NULL CHECK (staff_role IN ('pharmacist', 'admin')),
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS pharma.label_reviews (
    review_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    label_id uuid NOT NULL REFERENCES pharma.label_versions,
    pharmacist_id text NOT NULL REFERENCES pharma.staff_members,
    decision text NOT NULL CHECK (decision IN ('accepted', 'needs_changes', 'rejected')),
    notes text NOT NULL CHECK (btrim(notes) <> ''),
    reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (label_id, review_id)
);

CREATE INDEX IF NOT EXISTS label_reviews_latest_idx
    ON pharma.label_reviews (label_id, review_id DESC);

CREATE TABLE IF NOT EXISTS pharma.label_publications (
    set_id uuid PRIMARY KEY,
    label_id uuid NOT NULL UNIQUE,
    review_id bigint NOT NULL,
    admin_id text NOT NULL REFERENCES pharma.staff_members,
    published_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (set_id, label_id) REFERENCES pharma.label_versions (set_id, label_id),
    FOREIGN KEY (label_id, review_id) REFERENCES pharma.label_reviews (label_id, review_id)
);

CREATE TABLE IF NOT EXISTS pharma.publication_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    label_id uuid NOT NULL,
    review_id bigint NOT NULL,
    admin_id text NOT NULL REFERENCES pharma.staff_members,
    action text NOT NULL CHECK (action IN ('published', 'superseded', 'withdrawn')),
    notes text NOT NULL CHECK (btrim(notes) <> ''),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (label_id, review_id) REFERENCES pharma.label_reviews (label_id, review_id)
);

CREATE OR REPLACE FUNCTION pharma.review_label(
    p_label_id uuid, p_pharmacist_id text, p_decision text, p_notes text
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    new_review_id bigint;
BEGIN
    PERFORM 1 FROM pharma.staff_members
    WHERE actor_id = p_pharmacist_id AND staff_role = 'pharmacist' AND active
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'An active pharmacist must review the label' USING ERRCODE = '42501';
    END IF;

    PERFORM 1 FROM pharma.label_sets AS s
    JOIN pharma.label_versions AS l USING (set_id)
    WHERE l.label_id = p_label_id FOR UPDATE OF s;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Unknown label %', p_label_id;
    END IF;
    IF EXISTS (SELECT 1 FROM pharma.label_publications WHERE label_id = p_label_id) THEN
        RAISE EXCEPTION 'Withdraw the live label before changing its review';
    END IF;

    INSERT INTO pharma.label_reviews (label_id, pharmacist_id, decision, notes)
    VALUES (p_label_id, p_pharmacist_id, p_decision, p_notes)
    RETURNING review_id INTO new_review_id;
    RETURN new_review_id;
END;
$$;

CREATE OR REPLACE FUNCTION pharma.publish_label(
    p_label_id uuid, p_review_id bigint, p_admin_id text, p_notes text
) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    candidate pharma.label_versions%ROWTYPE;
    reviewed pharma.label_reviews%ROWTYPE;
    current_publication pharma.label_publications%ROWTYPE;
BEGIN
    PERFORM 1 FROM pharma.staff_members
    WHERE actor_id = p_admin_id AND staff_role = 'admin' AND active
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'An active admin must publish the label' USING ERRCODE = '42501';
    END IF;
    IF p_notes IS NULL OR btrim(p_notes) = '' THEN
        RAISE EXCEPTION 'A publication note is required';
    END IF;

    SELECT * INTO STRICT candidate FROM pharma.label_versions WHERE label_id = p_label_id;
    PERFORM 1 FROM pharma.label_sets WHERE set_id = candidate.set_id FOR UPDATE;
    SELECT * INTO reviewed FROM pharma.label_reviews
    WHERE label_id = p_label_id ORDER BY review_id DESC LIMIT 1;
    IF NOT FOUND OR reviewed.decision <> 'accepted' OR reviewed.review_id IS DISTINCT FROM p_review_id THEN
        RAISE EXCEPTION 'The latest pharmacist review must accept this version';
    END IF;
    SELECT * INTO current_publication FROM pharma.label_publications WHERE set_id = candidate.set_id;
    IF current_publication.label_id = p_label_id THEN
        RETURN false;
    END IF;
    IF current_publication.label_id IS NOT NULL THEN
        IF EXISTS (
            SELECT 1 FROM pharma.label_versions AS live
            WHERE live.label_id = current_publication.label_id
              AND (live.effective_date, live.version) >= (candidate.effective_date, candidate.version)
        ) THEN
            RAISE EXCEPTION 'The set already has a newer or same-version publication';
        END IF;
        INSERT INTO pharma.publication_events (label_id, review_id, admin_id, action, notes)
        VALUES (current_publication.label_id, current_publication.review_id, p_admin_id, 'superseded', p_notes);
    END IF;

    INSERT INTO pharma.label_publications (set_id, label_id, review_id, admin_id)
    VALUES (candidate.set_id, p_label_id, p_review_id, p_admin_id)
    ON CONFLICT (set_id) DO UPDATE SET label_id = EXCLUDED.label_id,
        review_id = EXCLUDED.review_id, admin_id = EXCLUDED.admin_id, published_at = EXCLUDED.published_at;
    INSERT INTO pharma.publication_events (label_id, review_id, admin_id, action, notes)
    VALUES (p_label_id, p_review_id, p_admin_id, 'published', p_notes);
    RETURN true;
END;
$$;

CREATE OR REPLACE FUNCTION pharma.withdraw_label(p_label_id uuid, p_admin_id text, p_notes text)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    removed pharma.label_publications%ROWTYPE;
BEGIN
    PERFORM 1 FROM pharma.staff_members
    WHERE actor_id = p_admin_id AND staff_role = 'admin' AND active
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'An active admin must withdraw the label' USING ERRCODE = '42501';
    END IF;

    PERFORM 1 FROM pharma.label_sets AS s
    JOIN pharma.label_versions AS l USING (set_id)
    WHERE l.label_id = p_label_id FOR UPDATE OF s;
    DELETE FROM pharma.label_publications WHERE label_id = p_label_id RETURNING * INTO removed;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    INSERT INTO pharma.publication_events (label_id, review_id, admin_id, action, notes)
    VALUES (p_label_id, removed.review_id, p_admin_id, 'withdrawn', p_notes);
    RETURN true;
END;
$$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA pharma FROM PUBLIC;

CREATE TABLE IF NOT EXISTS pharma.curated_alternatives (
    label_id uuid NOT NULL REFERENCES pharma.label_versions,
    alternative_label_id uuid NOT NULL REFERENCES pharma.label_versions,
    evidence_url text NOT NULL CHECK (evidence_url LIKE 'https://%'),
    rationale text NOT NULL CHECK (btrim(rationale) <> ''),
    pharmacist_id text NOT NULL REFERENCES pharma.staff_members,
    admin_id text NOT NULL REFERENCES pharma.staff_members,
    reviewed_at timestamptz NOT NULL,
    approved_at timestamptz NOT NULL CHECK (approved_at >= reviewed_at),
    PRIMARY KEY (label_id, alternative_label_id),
    CHECK (label_id <> alternative_label_id AND pharmacist_id <> admin_id)
);

CREATE TABLE IF NOT EXISTS pharma.curated_interactions (
    first_label_id uuid NOT NULL REFERENCES pharma.label_versions,
    second_label_id uuid NOT NULL REFERENCES pharma.label_versions,
    evidence_url text NOT NULL CHECK (evidence_url LIKE 'https://%'),
    summary text NOT NULL CHECK (btrim(summary) <> ''),
    severity text,
    pharmacist_id text NOT NULL REFERENCES pharma.staff_members,
    admin_id text NOT NULL REFERENCES pharma.staff_members,
    reviewed_at timestamptz NOT NULL,
    approved_at timestamptz NOT NULL CHECK (approved_at >= reviewed_at),
    PRIMARY KEY (first_label_id, second_label_id),
    CHECK (first_label_id < second_label_id AND pharmacist_id <> admin_id)
);

CREATE TABLE IF NOT EXISTS pharma.market_offers (
    offer_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    set_id uuid NOT NULL REFERENCES pharma.label_sets,
    pharmacy_name text NOT NULL CHECK (btrim(pharmacy_name) <> ''),
    country_code text NOT NULL CHECK (country_code ~ '^[A-Z]{2}$'),
    availability text CHECK (availability IN ('available', 'unavailable', 'unknown')),
    price numeric(14, 4) CHECK (price >= 0),
    currency text CHECK (currency ~ '^[A-Z]{3}$'),
    source_url text NOT NULL CHECK (source_url LIKE 'https://%'),
    observed_at timestamptz NOT NULL,
    CHECK ((price IS NULL) = (currency IS NULL)),
    CHECK (availability IS NOT NULL OR price IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS market_offers_set_latest_idx
    ON pharma.market_offers (set_id, observed_at DESC);
