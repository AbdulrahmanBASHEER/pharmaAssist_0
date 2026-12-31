#!/usr/bin/env bash
# Builds the catalogue in a PostgreSQL that lives only while this runs, and writes it as one file.
# The two accounts that publish the labels get passwords nobody ever sees.
set -euo pipefail
out=$1
root=$(cd "$(dirname "$0")/.." && pwd)
bin=$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)
work=$(mktemp -d)
chown postgres "$work"
as_pg() { su postgres -c "$1"; }
as_pg "$bin/initdb -D $work/data -E UTF8 --locale=C.UTF-8 -A trust >/dev/null"
as_pg "$bin/pg_ctl -D $work/data -o '-k $work -p 5599 -c listen_addresses= -c fsync=off' -l $work/log -w start >/dev/null"
trap 'as_pg "$bin/pg_ctl -D $work/data -m immediate stop >/dev/null" || true; rm -rf "$work"' EXIT
as_pg "$bin/createdb -h $work -p 5599 seed"
export DATABASE_URL="postgresql://postgres@/seed?host=$work&port=5599"
export JWT_SECRET=$(head -c 32 /dev/urandom | base64)
"$bin/psql" -X -q -v ON_ERROR_STOP=1 -f "$root/database/init.sql" "$DATABASE_URL"
python "$root/database/import_labels.py"
cd "$root/backend"
for role in pharmacist admin; do
    python -m app.cli create-user --email "$role@pharmaassist.example" --name "Label $role" --role "$role" --password "$(head -c 24 /dev/urandom | base64)"
done
python -m app.cli load-palestine
python -m app.cli dev-publish --pharmacist pharmacist@pharmaassist.example --admin admin@pharmaassist.example
# transaction_timeout is unknown to servers older than 17
"$bin/pg_dump" --no-owner --no-privileges --no-comments "$DATABASE_URL" | grep -v '^SET transaction_timeout' | gzip -9 > "$out"
ls -l "$out"
