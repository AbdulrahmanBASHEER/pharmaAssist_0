#!/bin/sh
# Starts the server on a host. The first time, it fills the empty database.
set -eu
cd "$(dirname "$0")/.."

# Neon's copy button may give the whole command, psql 'postgresql://...', and an address with -pooler in it
url=$(printf '%s' "${DATABASE_URL:-}" | tr -d '\n\r' | sed -nE "s/.*(postgres(ql)?:\/\/[^'\" ]+).*/\1/p" | sed 's/-pooler\././')
if [ -z "$url" ]; then
    echo "DATABASE_URL is missing. It is the connection string of the database, and starts with postgresql://" >&2
    exit 1
fi
export DATABASE_URL="$url"
export APP_BASE_URL="${APP_BASE_URL:-${RENDER_EXTERNAL_URL:-http://localhost:8000}}"
MAIL_HOOK_URL=$(printf '%s' "${MAIL_HOOK_URL:-}" | tr -d '[:space:]')
GEMINI_API_KEY=$(printf '%s' "${GEMINI_API_KEY:-}" | tr -d '[:space:]')
export MAIL_HOOK_URL GEMINI_API_KEY

tries=0
until ready=$(psql -X -tAc "SELECT to_regclass('pharma.label_sets') IS NOT NULL" "$DATABASE_URL"); do
    tries=$((tries + 1))
    if [ "$tries" -ge 6 ]; then echo "The database did not answer. Check DATABASE_URL." >&2; exit 1; fi
    sleep 5
done
if [ "$ready" != "t" ]; then
    echo "First start: copying the medicines into the database..."
    gunzip -c seed.sql.gz | psql -X -q -v ON_ERROR_STOP=1 --single-transaction "$DATABASE_URL" >/dev/null
    psql -X -q -c "ANALYZE" "$DATABASE_URL" 2>/dev/null || true
    echo "The database is ready."
fi

cd backend
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-10000}" --proxy-headers --forwarded-allow-ips '*'
