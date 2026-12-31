-- Email confirmation for new accounts, and photos of boxes the search did not know, given by the people who took them.

-- Accounts made before this migration stay valid; a new one has no date until its code is typed in.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'app' AND table_name = 'users' AND column_name = 'email_verified_at') THEN
        ALTER TABLE app.users ADD COLUMN email_verified_at timestamptz;
        UPDATE app.users SET email_verified_at = created_at;
    END IF;
END $$;

-- One live code for each account. Only a keyed hash is stored; it stops working after a few wrong tries.
CREATE TABLE IF NOT EXISTS app.email_codes (
    user_id uuid PRIMARY KEY REFERENCES app.users ON DELETE CASCADE,
    code_hash bytea NOT NULL CHECK (length(code_hash) = 32),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    wrong_tries integer NOT NULL DEFAULT 0 CHECK (wrong_tries >= 0),
    CHECK (expires_at > created_at)
);

-- A photo is kept only when the person agreed to it. It goes with the account when that is deleted.
CREATE TABLE IF NOT EXISTS app.box_photos (
    photo_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid REFERENCES app.users ON DELETE CASCADE,
    sent_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    image bytea NOT NULL CHECK (length(image) BETWEEN 1000 AND 3000000),
    image_sha256 bytea NOT NULL UNIQUE CHECK (length(image_sha256) = 32),
    read_text text CHECK (length(read_text) <= 4000),
    said_name text NOT NULL CHECK (btrim(said_name) <> '' AND length(said_name) <= 80),
    said_ingredient text CHECK (length(said_ingredient) <= 160),
    -- what the box classifier made of it: the same box gives nearly the same numbers again
    signature real[],
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved')),     -- a refused photo is deleted
    name text CHECK (length(name) <= 80),
    ingredient_key text CHECK (length(ingredient_key) <= 300),
    company text CHECK (length(company) <= 120),
    reviewed_by text,
    reviewed_at timestamptz,
    CHECK (status <> 'approved' OR (btrim(name) <> '' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS box_photos_queue_idx ON app.box_photos (status, sent_at);

-- What was learned from approved photos: names the search and the box reader use from then on. They stay when the
-- photo is deleted.
CREATE TABLE IF NOT EXISTS app.learned_names (
    name text PRIMARY KEY CHECK (btrim(name) <> '' AND length(name) <= 80),
    ingredient_key text CHECK (length(ingredient_key) <= 300),
    company text CHECK (length(company) <= 120),
    approved_by text NOT NULL,
    approved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
