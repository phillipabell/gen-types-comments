# fixtures

`upstream-typescript-excerpt.ts.txt` is an excerpt (header, schemas `inventory` and `public` with one table, one view and two
functions) of the expected TypeScript output in `supabase/sdk` `packages/postgrest-typegen/test/parity/expected/typescript.txt`
(MIT, (c) Supabase, read 2026-10-23), so the tests run against what the real generator emits. Not affiliated with Supabase.

`cli-2.121-unformatted.ts.txt` is the first 57 lines (the whole `Database` type) of what Supabase CLI 2.121.0 printed for `gen types typescript
--schema shop` against `../sample-schema.sql` on a throwaway Postgres 17 (2026-10-23), byte for byte: unformatted, several columns per line,
uneven indentation. 2.122.0 prints the same layout.

`cli-3.7.0-unformatted.ts.txt` is everything Supabase CLI 3.7.0 printed for the same command and schema on a throwaway Postgres 17 (2026-12-21),
byte for byte. By then the CLI generates through `@supabase/typegen`; the layout gained a `ComputedFields` line per table and view.
