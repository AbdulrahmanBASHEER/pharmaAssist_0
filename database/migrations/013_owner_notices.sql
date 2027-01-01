-- What the server has told its owner once, such as that the site is online.
CREATE TABLE IF NOT EXISTS app.owner_notices (
    name       text PRIMARY KEY,
    sent_at    timestamptz NOT NULL DEFAULT now()
);
