#!/usr/bin/env bash
# measure.sh: the before/after measurement for jsdoc_comments.py on a REAL database. Needs: psql, the Supabase CLI (supabase gen types), python3.
# Point DATABASE_URL at a THROWAWAY self-hosted Postgres (e.g. `postgres:17-alpine` under Podman). It creates schema `shop` in it. Not affiliated with Supabase.
#   DATABASE_URL="postgresql://postgres:postgres@127.0.0.1:54322/postgres?sslmode=disable" ./measure.sh   # plain Postgres needs sslmode=disable for the CLI
# FORMAT=1 also needs node (npx) for the prettier step.
set -euo pipefail
: "${DATABASE_URL:?set DATABASE_URL to a throwaway database}"
cd "$(dirname "$0")"
out="${OUT_DIR:-measure-out}"; mkdir -p "$out"
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -q -c "DROP SCHEMA IF EXISTS shop CASCADE" -f sample-schema.sql   # idempotent: reruns start clean
supabase gen types typescript --db-url "$DATABASE_URL" --schema shop > "$out/before.ts"
# CLI 2.121+ prints unformatted output; the tool reads it as is (no formatter step since the 2026-10-23 tokenizer). FORMAT=1 measures the formatted path.
if [ "${FORMAT:-0}" = 1 ]; then npx --yes prettier@3.3.3 --parser typescript --write "$out/before.ts" >/dev/null; fi
psql "$DATABASE_URL" -At -f comments.sql > "$out/comments.json"
python3 jsdoc_comments.py --types "$out/before.ts" --comments "$out/comments.json" --out "$out/after.ts" --strict
diff -u "$out/before.ts" "$out/after.ts" > "$out/before-after.diff" || true
echo "before: $(grep -c '/\*\*' "$out/before.ts") JSDoc blocks; after: $(grep -c '/\*\*' "$out/after.ts") JSDoc blocks"
echo "diff lines added: $(grep -c '^+[^+]' "$out/before-after.diff"), removed: $(grep -c '^-[^-]' "$out/before-after.diff") (removed must be 0)"
echo "output in $out/ (before.ts, after.ts, before-after.diff, comments.json)"
