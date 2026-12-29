#!/usr/bin/env python3
"""jsdoc_comments.py -- add Postgres COMMENT ON text to `supabase gen types typescript` output as JSDoc.

Not affiliated with Supabase. MIT. Stdlib only.

`supabase gen types typescript` (postgrest-typegen) reads table and column comments from the database but never writes them to the .ts file
(postgres-meta issue #839). This tool takes the generated file plus a JSON export of the comments and puts each one in a
JSDoc block above the matching table, view, column or function, so editors show it on hover. It never changes anything else in the file.

    psql "$DATABASE_URL" -At -f comments.sql > comments.json
    supabase gen types typescript --db-url "$DATABASE_URL" > types.ts
    python jsdoc_comments.py --types types.ts --comments comments.json --out types.documented.ts

comments.json is a JSON list of {"schema", "object", "column" (or null), "kind": "relation" | "function", "comment"} (comments.sql makes it).

Escaping: `*/` becomes `*\\/` (it would close the block), `@` at the start of a line becomes `\\@` (it would start a JSDoc tag), CRLF and CR become
newlines, trailing spaces are trimmed, non-ASCII is kept. A target that already has a JSDoc block right above it is left alone (so running the tool
twice, or on an already documented file, is safe). Comments that matched nothing in the file are reported, never silently dropped.

Layout: the file is read as structure (braces, strings, comments), not indentation, so raw CLI 2.121+ output (unformatted, several columns per line)
works without a formatter; a documented column that shares a line is moved to its own line, the only non-comment change the tool makes.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

IDENT_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
SECTIONS_WITH_COLUMNS = ("Tables", "Views")
COLUMN_PARTS = ("Row", "Insert", "Update")
__version__ = "0.1.1"

# The comment export, kept identical to comments.sql (a test checks) so a pipx install can print it: `gen-types-comments --print-sql`.
COMMENTS_SQL = r"""-- comments.sql: every COMMENT ON for tables, views, materialized views, partitioned and foreign tables, their columns, and functions/procedures,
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
"""


def unquote(name: str) -> str:
    return name[1:-1] if name.startswith('"') else name


def escape_jsdoc(text: str) -> list[str]:
    """The comment as a list of already-escaped lines (no `/**`, no ` * `)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("*/", "*\\/")
    lines = [ln.rstrip() for ln in text.split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    return [("\\" + ln if ln.lstrip().startswith("@") and not ln.lstrip().startswith("\\@") else ln) for ln in lines]


def render_block(text: str, indent: str) -> list[str]:
    lines = escape_jsdoc(text)
    if not lines:
        return []
    if len(lines) == 1:
        return [f"{indent}/** {lines[0]} */"]
    return [f"{indent}/**"] + [f"{indent} * {ln}".rstrip() for ln in lines] + [f"{indent} */"]


def index_comments(rows: list[dict]) -> dict:
    """{('relation'|'function', schema, object, column|None): comment}. Rows with an empty comment are ignored."""
    out = {}
    for r in rows:
        c = r.get("comment")
        if c is None or not str(c).strip():
            continue
        out[(r["kind"], r["schema"], r["object"], r.get("column"))] = str(c)
    return out


def scan_keys(ts: str):
    """Yield (pos, path, documented) for every property key inside `export type Database = { ... }`.

    pos is the index of the key's first character, path the tuple of enclosing property keys ending with this one (unquoted), and documented
    whether a /** */ block is the last thing before the key. It reads structure from braces, strings and comments, not from indentation or line
    breaks, so it works on prettier-formatted output and on the unformatted output CLI 2.121+ writes (several columns on one line). Keys inside
    an array or parentheses (Relationships, Args tuples) get a path containing None and are not yielded.
    """
    m = re.search(r"export type Database\s*=\s*\{", ts)
    if not m:
        return
    i, n = m.end(), len(ts)
    frames = [{"open": "{", "owner": None, "pending": None}]     # the Database object itself; schema keys are its properties
    owners: list = []                                              # owner key of each frame below the root, for the path
    last_sig, nl_since_sig, jsdoc_last = "{", False, False
    while i < n and frames:
        ch = ts[i]
        if ch in " \t\r":
            i += 1
        elif ch == "\n":
            nl_since_sig, i = True, i + 1
        elif ts.startswith("//", i):
            j = ts.find("\n", i)
            i = n if j < 0 else j
        elif ts.startswith("/*", i):
            j = ts.find("*/", i + 2)
            j = n if j < 0 else j + 2
            jsdoc_last = ts.startswith("/**", i) and not ts.startswith("/**/", i)
            i = j
        elif ch in "\"'`" or IDENT_RE.match(ts, i):
            if ch in "\"'`":
                j = i + 1
                while j < n and ts[j] != ch:
                    j += 2 if ts[j] == "\\" else 1
                tok, j = ts[i:j + 1], j + 1
                name = tok[1:-1]
            else:
                tok = IDENT_RE.match(ts, i).group(0)
                j, name = i + len(tok), tok
            k = j
            while k < n and ts[k] in " \t":
                k += 1
            if ts.startswith("?", k):
                k += 1
            frame = frames[-1]
            is_key = (frame["open"] == "{" and ts.startswith(":", k) and not ts.startswith("::", k)
                      and (last_sig in "{,;" or nl_since_sig))
            if is_key:
                frame["pending"] = name
                path = tuple(owners) + (name,)
                if None not in path:
                    yield i, path, jsdoc_last
            last_sig, nl_since_sig, jsdoc_last = tok[-1], False, False
            i = j
        else:
            if ch in "{[(":
                owner = frames[-1]["pending"] if ch == "{" and frames[-1]["open"] == "{" else None
                frames.append({"open": ch, "owner": owner, "pending": None})
                owners.append(owner)
            elif ch in "}])":
                frames.pop()
                if owners and frames:
                    owners.pop()
            last_sig, nl_since_sig, jsdoc_last = ch, False, False
            i += 1


def annotate(ts: str, rows: list[dict]) -> tuple[str, dict]:
    """(new text, report). report: documented tables/views/functions/columns, skipped_already_documented, unmatched (comments not found in the file)."""
    if not re.search(r"export type Database\s*=\s*\{", ts):
        raise ValueError("no `export type Database = {` in the types file (is it `supabase gen types typescript` output, or an error message?)")
    comments = index_comments(rows)
    used: set = set()
    report = {"tables": 0, "views": 0, "functions": 0, "columns": 0, "skipped_already_documented": 0, "unmatched": [], "other_schemas": 0}
    seen_schemas: set = set()
    inserts: list = []                                             # (start, end, text): ts[start:end] is whitespace; increasing order
    for pos, path, documented in scan_keys(ts):
        if len(path) == 1:
            seen_schemas.add(path[0])
            continue
        if len(path) == 3 and path[1] in SECTIONS_WITH_COLUMNS + ("Functions",):
            kind = "function" if path[1] == "Functions" else "relation"
            key, bucket = (kind, path[0], path[2], None), ("functions" if kind == "function" else path[1].lower())
        elif len(path) == 5 and path[1] in SECTIONS_WITH_COLUMNS and path[3] in COLUMN_PARTS:
            key, bucket = ("relation", path[0], path[2], path[4]), "columns"
        else:
            continue
        if key not in comments:
            continue
        used.add(key)
        if documented:
            report["skipped_already_documented"] += 1
            continue
        line_start = ts.rfind("\n", 0, pos) + 1
        before = ts[line_start:pos]
        indent = before[:len(before) - len(before.lstrip(" \t"))]
        block = render_block(comments[key], indent)
        if not before.strip():                                    # key starts its line: block lines go above it
            inserts.append((line_start, line_start, "".join(ln + "\n" for ln in block)))
        else:                                                     # key shares a line (unformatted output): break the line before it,
            gap = len(before) - len(before.rstrip(" \t"))         # dropping the spaces that would be left trailing
            inserts.append((pos - gap, pos, "\n" + "\n".join(block) + "\n" + indent))
        report[bucket] += 1
    out, prev = [], 0
    for start, end, text in inserts:
        out += [ts[prev:start], text]
        prev = end
    out.append(ts[prev:])
    # comments of schemas the file does not contain (gen types was run with --schema) are not failures
    report["other_schemas"] = sum(1 for k in comments if k not in used and k[1] not in seen_schemas)
    report["other_schema_names"] = sorted({k[1] for k in comments if k not in used and k[1] not in seen_schemas})
    report["unmatched"] = sorted(f"{k[1]}.{k[2]}" + (f".{k[3]}" if k[3] else "") + f" ({k[0]})" for k in comments if k not in used and k[1] in seen_schemas)
    return "".join(out), report


def load_rows(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    rows = json.loads(text) if text else []
    if not isinstance(rows, list):
        raise ValueError("comments file must be a JSON list")
    for r in rows:
        if not isinstance(r, dict) or not {"schema", "object", "kind", "comment"} <= set(r) or r["kind"] not in ("relation", "function"):
            raise ValueError(f"bad comment row: {str(r)[:120]}")
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--types", help="the generated .ts file")
    ap.add_argument("--comments", help="comments.json (see comments.sql, or --print-sql)")
    ap.add_argument("--out", help="output file (default: stdout)")
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 when any comment matched nothing in the file, or when nothing was documented because every comment sits in a schema the file lacks")
    ap.add_argument("--print-sql", action="store_true", help="print the SQL that exports comments.json, then exit")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    a = ap.parse_args(argv)
    if a.print_sql:
        sys.stdout.write(COMMENTS_SQL)
        return 0
    if not (a.types and a.comments):
        ap.error("--types and --comments are required (or use --print-sql)")
    try:
        with open(a.types, encoding="utf-8", newline="") as f:
            ts = f.read()
        eol = "\r\n" if "\r\n" in ts else "\n"
        new, rep = annotate(ts.replace("\r\n", "\n"), load_rows(a.comments))
    except (OSError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    new = new.replace("\n", eol)
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="") as f:
            f.write(new)
    else:
        sys.stdout.write(new)
    print(f"documented: {rep['tables']} tables, {rep['views']} views, {rep['functions']} functions, {rep['columns']} columns; "
          f"{rep['skipped_already_documented']} already documented; {len(rep['unmatched'])} comment(s) matched nothing; {rep['other_schemas']} in schemas not in the file (ignored)"
          + (": " + ", ".join(rep["unmatched"][:6]) if rep["unmatched"] else ""), file=sys.stderr)
    documented = rep["tables"] + rep["views"] + rep["functions"] + rep["columns"] + rep["skipped_already_documented"]
    nothing_landed = documented == 0 and rep["other_schemas"] > 0
    if nothing_landed:
        names = ", ".join(rep["other_schema_names"])
        flags = " ".join(f"--schema {n}" for n in rep["other_schema_names"])
        print(f"WARNING: nothing documented; every comment is in a schema the types file lacks ({names}). "
              f"gen types writes only `public` by default: rerun it with {flags} (add public too if you use it).", file=sys.stderr)
    return 1 if (a.strict and (rep["unmatched"] or nothing_landed)) else 0


if __name__ == "__main__":
    raise SystemExit(main())
