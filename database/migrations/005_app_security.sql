-- Password resets, session invalidation, a shared rate-limit store and a translation cache.

-- Changing or resetting the password bumps token_version, which ends every older session.
ALTER TABLE app.users ADD COLUMN IF NOT EXISTS password_changed_at timestamptz;
ALTER TABLE app.users ADD COLUMN IF NOT EXISTS token_version integer NOT NULL DEFAULT 0;

-- Only a SHA-256 hash of each reset token is stored. A token works once, until it expires.
CREATE TABLE IF NOT EXISTS app.password_resets (
    token_hash bytea PRIMARY KEY CHECK (length(token_hash) = 32),
    user_id uuid NOT NULL REFERENCES app.users ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    CHECK (expires_at > created_at)
);
CREATE INDEX IF NOT EXISTS password_resets_user_idx ON app.password_resets (user_id, created_at DESC);

-- Fixed one-minute windows shared by every backend process (RATE_LIMIT_STORE=database).
CREATE TABLE IF NOT EXISTS app.rate_limits (
    bucket text NOT NULL CHECK (length(bucket) <= 200),
    window_start timestamptz NOT NULL,
    hits integer NOT NULL CHECK (hits > 0),
    PRIMARY KEY (bucket, window_start)
);
CREATE INDEX IF NOT EXISTS rate_limits_window_idx ON app.rate_limits (window_start);

-- Machine translations of label text, so each passage is translated once.
CREATE TABLE IF NOT EXISTS app.translations (
    source_hash bytea NOT NULL CHECK (length(source_hash) = 32),
    target_language text NOT NULL CHECK (target_language IN ('ar', 'en')),
    provider text NOT NULL,
    source_text text NOT NULL,
    translated_text text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source_hash, target_language)
);
