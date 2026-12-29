# gen-types-comments: database comments as JSDoc in `supabase gen types typescript`

**Not affiliated with or endorsed by Supabase.** MIT. Python 3.9+, standard library only.

`supabase gen types typescript` reads table and column comments from Postgres but never writes them to the `.ts` file
([postgres-meta issue #839](https://github.com/supabase/postgres-meta/issues/839)).
`gen-types-comments` puts each `COMMENT ON` text in a JSDoc block above the matching table, view, column or function, so your editor shows it on hover.
It only adds comment lines and line breaks; it changes nothing else in the file.

Raw CLI 3.7.0 output, before:

```ts
            "items": {
                Row: {
                    "id": number,"name": string,"price_cents": number,"user-id": string | null
```

After, with `COMMENT ON TABLE shop.items IS 'Things for sale. One row per SKU.'` and a comment on `price_cents`:

```ts
            /** Things for sale. One row per SKU. */
            "items": {
                Row: {
                    "id": number,"name": string,
                    /** Price in cents, so 1999 is 19.99. */
                    "price_cents": number,"user-id": string | null
```

## Quickstart

```bash
# 1. Install (not on PyPI; installs straight from this repo).
pipx install git+https://github.com/phillipabell/gen-types-comments

# 2. Generate types as usual, export the comments, add them as JSDoc.
supabase gen types typescript --remote="$DATABASE_URL" --schema public > types.ts   # list every schema whose comments you want
gen-types-comments --print-sql | psql "$DATABASE_URL" -At > comments.json
gen-types-comments --types types.ts --comments comments.json --out types.documented.ts --strict
```

Supabase CLI 3.0 and later take `--remote=<url>`; on CLI 2.x use `--db-url "$DATABASE_URL"` instead. CLI 3.8.0 still accepts `--db-url`, with a
warning that v4 removes it.

`--print-sql` prints `comments.sql` (kept identical by a test), so the install needs nothing else from this repo.
Without installing: `python3 jsdoc_comments.py ...` takes the same arguments.

`--strict` exits 1 if a comment matched nothing in the file; comments of schemas absent from the file (you ran `gen types --schema x`) are ignored,
unless that leaves nothing documented at all: then the tool names the missing schemas with a `--schema` hint (a warning without `--strict`, exit 1 with it).
Exit 2 means a bad input file.

## What it does and does not do

- Documents tables, views and materialized views (block above the entry), their columns (above each column in `Row`, `Insert` and `Update`) and
  functions (above the function entry).
- Escapes what would break a JSDoc block: `*/` becomes `*\/`; a line starting with `@` becomes `\@` (so it is not read as a tag); CRLF and CR become
  newlines; trailing spaces are trimmed; non-ASCII is kept.
- Idempotent: a target that already has a JSDoc block right above it is skipped and counted, so a second run changes nothing.
- Reports any database comment that matched nothing in the file (renamed schema, excluded table); it never drops one silently.
- Works on the raw CLI output and on formatted output alike: it reads the `Database` type's structure from braces, strings and comments, not from
  indentation. When several columns share one line (CLI 2.121+ prints unformatted output), it breaks the line before each documented column, so the
  only changes are added comment lines and line breaks. No formatter step needed; running prettier or oxfmt afterwards is fine.
- A types file with no `export type Database = {` (a failed `gen types` run can leave an error message there) is exit 2, never an empty success.
- Does **not** handle: enum values, composite type fields, or other languages (Go, Python, Swift output). Overloaded functions get the comment of
  whichever overload the database reports; the types file has one entry per name.

## Evidence status

Everything below was measured on throwaway databases with the sample schema in this repo (`sample-schema.sql`). It has not been run against a
production Supabase project.

| Claim | Status |
|---|---|
| 25 unit tests pass, against an excerpt of the generator's own expected output (`tests/fixtures/`, MIT, from `supabase/sdk` `packages/postgrest-typegen/test/parity/expected/typescript.txt`), the real unformatted output of CLI 2.121.0 and CLI 3.7.0, and synthetic escaping/parsing cases | **measured** (`python3 -m pytest tests`) |
| The tool only adds lines (on the fixture, with one-line and multi-line comments, removing every added JSDoc block gives back the input exactly) | **measured** (test `test_the_only_change_is_added_comment_lines_nothing_else_moves`) |
| `comments.sql` returns the right rows on a real Postgres | **measured** (2026-10-23): all 9 sample-schema comments, plus 9 from auth/extensions/vault |
| End-to-end before/after, real Postgres 17 (Podman) + Supabase CLI 2.121.0 and 2.122.0, **raw** CLI output | **measured** (2026-10-23): 1 table, 1 view, 1 function, 15 columns documented on the raw output of both versions, 0 unmatched under `--strict`; the TypeScript 5.6.3 checker reports JSDoc on 18 of 40 `Database` properties after (0 before), 0 diagnostics; removing the added blocks and whitespace gives back the input; a second run changes nothing |
| Same, after prettier 3.3.3 | **measured** (same run): the same 18 documented properties, 0 lines removed |
| Same end-to-end run on Supabase CLI 3.7.0 (generator `@supabase/postgrest-typegen` 0.11.0, which adds a `ComputedFields` section), throwaway Postgres 17 (Podman), **raw** output | **measured** (2026-12-21, n=1): 1 table, 1 view, 1 function, 15 columns documented, 0 unmatched under `--strict`; 18 JSDoc blocks after (0 before); removing the added blocks and whitespace gives back the input; a second run changes nothing; `tsc --noEmit --strict` (TypeScript 5.6.3) exit 0 |
| v0.1.1: every comment sits in a schema the types file lacks (the quickstart on a database whose comments are all in `shop`) | **measured** (2026-12-25, n=1, throwaway Postgres 17 in Podman, CLI 3.8.0): a warning naming the skipped schema with a `--schema` hint, exit 1 under `--strict` (0.1.0 exited 0 with nothing documented); with `--schema shop`, 18 of 18, exit 0 |
| `measure.sh` end to end with the flag each CLI version takes (`--remote` on 3.8.0 and 3.0.0, `--db-url` on 2.122.1), throwaway Postgres 17 (Podman), **raw** output | **measured** (2026-12-29, n=1 each): 18 of 18 comments documented, 0 unmatched under `--strict`; the three output files are byte-identical; removing the added blocks and whitespace gives back the input |
| A comment line that is a generator directive (`@hasDefault`, `@notNull`, read by postgrest-typegen since 2026-12) | **by design, not measured on a real directive**: a line starting with `@` is written escaped (`\@hasDefault`), like any other leading `@` (unit test) |
| The parser survives future CLI layout changes | **hypothesis** (held once: 2.122 to 3.7.0, row above): it depends only on the `Database` type's nesting (schema > section > object > Row/Insert/Update > column), which is the public type shape; a change would show as comments that match nothing (`--strict` catches it) |

To repeat the end-to-end measurement on your own throwaway database: `DATABASE_URL=... ./measure.sh` (needs `psql` and the Supabase CLI; it creates
a schema named `shop`).

## Files

`jsdoc_comments.py` (the tool), `pyproject.toml` (package, console script `gen-types-comments`), `comments.sql` (the export query),
`sample-schema.sql` and `measure.sh` (the real-database measurement), `tests/`.

## Issues

If it mishandles your generated file, open an issue with the CLI version and the smallest piece of the types file that shows it.
