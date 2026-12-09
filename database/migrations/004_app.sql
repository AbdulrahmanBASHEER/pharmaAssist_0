-- Application data owned by the backend: accounts, preferences, saved chats and searches,
-- saved medicines and feedback. Guest use stores nothing here.
CREATE SCHEMA IF NOT EXISTS app;

CREATE TABLE IF NOT EXISTS app.users (
    user_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL CHECK (email = lower(btrim(email)) AND position('@' IN email) > 1),
    password_hash text NOT NULL,
    display_name text NOT NULL CHECK (btrim(display_name) <> '' AND length(display_name) <= 80),
    language text NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'ar')),
    save_history boolean NOT NULL DEFAULT true,
    notify_label_changes boolean NOT NULL DEFAULT true,
    notify_feedback_replies boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS users_email_key ON app.users (email);

CREATE TABLE IF NOT EXISTS app.conversations (
    conversation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES app.users ON DELETE CASCADE,
    title text NOT NULL CHECK (btrim(title) <> '' AND length(title) <= 120),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS conversations_user_recent_idx
    ON app.conversations (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS app.messages (
    message_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES app.conversations ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL CHECK (btrim(content) <> ''),
    medicine_id uuid,
    label_id uuid,
    details jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(details) = 'object'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS messages_conversation_idx ON app.messages (conversation_id, message_id);

CREATE TABLE IF NOT EXISTS app.search_history (
    search_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app.users ON DELETE CASCADE,
    query text NOT NULL CHECK (btrim(query) <> '' AND length(query) <= 120),
    result_count integer NOT NULL CHECK (result_count >= 0),
    top_medicine_id uuid,
    searched_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS search_history_user_recent_idx
    ON app.search_history (user_id, searched_at DESC);

-- label_id is the version the user saved; a different live version means the label changed.
CREATE TABLE IF NOT EXISTS app.saved_medicines (
    user_id uuid NOT NULL REFERENCES app.users ON DELETE CASCADE,
    medicine_id uuid NOT NULL REFERENCES pharma.label_sets (set_id),
    label_id uuid NOT NULL REFERENCES pharma.label_versions (label_id),
    saved_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, medicine_id)
);

CREATE TABLE IF NOT EXISTS app.feedback (
    feedback_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app.users ON DELETE CASCADE,
    category text NOT NULL CHECK (category IN (
        'incorrect_information', 'missing_information', 'answer_quality', 'search_result', 'other')),
    message text NOT NULL CHECK (btrim(message) <> '' AND length(message) <= 2000),
    medicine_id uuid REFERENCES pharma.label_sets (set_id),
    search_id bigint REFERENCES app.search_history ON DELETE SET NULL,
    message_id bigint REFERENCES app.messages ON DELETE SET NULL,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_review', 'resolved')),
    staff_response text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    user_seen_at timestamptz
);

CREATE INDEX IF NOT EXISTS feedback_user_recent_idx ON app.feedback (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS feedback_status_idx ON app.feedback (status, created_at);
