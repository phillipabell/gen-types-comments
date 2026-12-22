-- comments.sql: every COMMENT ON for tables, views, materialized views, partitioned and foreign tables, their columns, and functions/procedures,
-- as one JSON list for jsdoc_comments.py. Run: psql "$DATABASE_URL" -At -f comments.sql > comments.json
-- Not affiliated with Supabase. Measured on a real Postgres 17 (2026-10-23, measure.sh). `gen-types-comments --print-sql` prints this file.
SELECT coalesce(json_agg(r ORDER BY r.schema, r.object, r."column" NULLS FIRST), '[]'::json)
FROM (
  SELECT n.nspname AS schema, c.relname AS object, NULL::text AS "column", 'relation'::text AS kind,
         obj_description(c.oid, 'pg_class') AS comment
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
    AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
    AND obj_description(c.oid, 'pg_class') IS NOT NULL
  UNION ALL
  SELECT n.nspname, c.relname, a.attname, 'relation', col_description(c.oid, a.attnum)
  FROM pg_attribute a
  JOIN pg_class c ON c.oid = a.attrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE a.attnum > 0 AND NOT a.attisdropped
    AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
    AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
    AND col_description(c.oid, a.attnum) IS NOT NULL
  UNION ALL
  SELECT n.nspname, p.proname, NULL, 'function', obj_description(p.oid, 'pg_proc')
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
  WHERE p.prokind IN ('f', 'p')
    AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
    AND obj_description(p.oid, 'pg_proc') IS NOT NULL
) r;
