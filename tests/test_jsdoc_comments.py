"""Tests for jsdoc_comments.py. The main fixture is an excerpt of REAL postgrest-typegen output (tests/fixtures/README.md); the
escaping cases are synthetic. No database, no network."""
import importlib.util
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("jsdoc_comments", HERE.parent / "jsdoc_comments.py")
jc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(jc)

FIXTURE = (HERE / "fixtures" / "upstream-typescript-excerpt.ts.txt").read_text(encoding="utf-8")


def row(kind, schema, obj, comment, column=None):
    return {"schema": schema, "object": obj, "column": column, "kind": kind, "comment": comment}


def test_table_view_column_and_function_comments_land_above_the_right_lines():
    rows = [row("relation", "public", "category", "Product categories"),
            row("relation", "public", "category", "Primary key", "id"),
            row("relation", "public", "a_view", "A view over things"),
            row("function", "public", "add_interval_to_duration", "Adds an interval to a duration")]
    new, rep = jc.annotate(FIXTURE, rows)
    lines = new.split("\n")
    i = lines.index("      category: {")
    assert lines[i - 1] == "      /** Product categories */"
    assert lines[lines.index("      a_view: {") - 1] == "      /** A view over things */"
    assert lines[lines.index("      add_interval_to_duration: {") - 1] == "      /** Adds an interval to a duration */"
    ids = [k for k, ln in enumerate(lines) if re.match(r"^          id\??: number", ln) and "/** Primary key */" in lines[k - 1]]
    assert len(ids) == 3                                                   # Row, Insert and Update of category.id (inventory/a_view ids are other objects)
    assert rep["tables"] == 1 and rep["views"] == 1 and rep["functions"] == 1 and rep["columns"] == 3 and rep["unmatched"] == []


def test_the_only_change_is_added_comment_lines_nothing_else_moves():
    rows = [row("relation", "public", "category", "c"), row("relation", "public", "category", "line one\nline two\n@tag", "name"),
            row("function", "public", "blurb", "multi\nline")]
    new, _ = jc.annotate(FIXTURE, rows)
    stripped = re.sub(r"^[ ]*/\*\*.*?\*/\n", "", new, flags=re.S | re.M)       # remove every JSDoc block, one-line or multi-line
    assert stripped == FIXTURE and new != FIXTURE


def test_same_table_name_in_another_schema_is_not_documented():
    rows = [row("relation", "inventory", "category", "wrong schema")]
    new, rep = jc.annotate(FIXTURE, rows)
    assert new == FIXTURE and rep["unmatched"] == ["inventory.category (relation)"]


def test_unmatched_comments_are_reported_not_dropped_silently():
    rows = [row("relation", "public", "no_such_table", "x"), row("relation", "public", "category", "y", "no_such_col"),
            row("function", "public", "no_such_fn", "z")]
    _, rep = jc.annotate(FIXTURE, rows)
    assert len(rep["unmatched"]) == 3


def test_running_twice_does_not_duplicate_blocks():
    rows = [row("relation", "public", "category", "Product categories"), row("relation", "public", "category", "Primary key", "id")]
    once, _ = jc.annotate(FIXTURE, rows)
    twice, rep = jc.annotate(once, rows)
    assert twice == once and rep["skipped_already_documented"] == 4 and rep["tables"] == 0 and rep["columns"] == 0


def test_blank_and_null_comments_are_ignored():
    rows = [{"schema": "public", "object": "category", "column": None, "kind": "relation", "comment": None},
            row("relation", "public", "category", "   \n ")]
    new, rep = jc.annotate(FIXTURE, rows)
    assert new == FIXTURE and rep["unmatched"] == []


def test_comment_end_marker_is_escaped_so_it_cannot_close_the_block():
    block = jc.render_block("ends */ here and /* nests */", "  ")
    assert block == ["  /** ends *\\/ here and /* nests *\\/ */"]
    assert "*/" not in "".join(block)[:-2]


def test_multiline_comment_becomes_a_block_with_trimmed_lines_and_crlf_handled():
    block = jc.render_block("first line  \r\nsecond line\rthird\n\n", "    ")
    assert block == ["    /**", "     * first line", "     * second line", "     * third", "     */"]


def test_a_line_starting_with_at_is_escaped_but_an_inline_at_is_kept():
    block = jc.render_block("email me at a@b.c\n@deprecated use other\n  @param x", "")
    assert block == ["/**", " * email me at a@b.c", " * \\@deprecated use other", " * \\  @param x", " */"]
    assert all(not re.match(r"^ \* @", ln) for ln in block)               # no line starts a real JSDoc tag


def test_non_ascii_is_kept_as_is():
    assert jc.render_block("café — \U0001F47D 日本語", "") == ["/** café — \U0001F47D 日本語 */"]


def test_quoted_column_names_with_dashes_are_matched():
    ts = FIXTURE.replace("          name: string\n", '          "user-id": number\n', 1)
    new, rep = jc.annotate(ts, [row("relation", "public", "category", "who", "user-id")])
    assert rep["columns"] >= 1 and "/** who */" in new


def test_cli_end_to_end_with_crlf_input_and_strict_exit_code(tmp_path, capsys):
    types = tmp_path / "t.ts"
    types.write_bytes(FIXTURE.replace("\n", "\r\n").encode("utf-8"))
    comments = tmp_path / "c.json"
    comments.write_text(json.dumps([row("relation", "public", "category", "Cats"), row("relation", "public", "ghost", "none")]), encoding="utf-8")
    out = tmp_path / "o.ts"
    assert jc.main(["--types", str(types), "--comments", str(comments), "--out", str(out)]) == 0
    data = out.read_bytes().decode("utf-8")
    assert "\r\n" in data and "/** Cats */" in data and "\n" not in data.replace("\r\n", "")      # line endings preserved
    assert jc.main(["--types", str(types), "--comments", str(comments), "--out", str(out), "--strict"]) == 1
    assert "matched nothing" in capsys.readouterr().err


def test_cli_rejects_a_malformed_comments_file_with_exit_two(tmp_path, capsys):
    types = tmp_path / "t.ts"
    types.write_text(FIXTURE, encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text('[{"schema": "public"}]', encoding="utf-8")
    assert jc.main(["--types", str(types), "--comments", str(bad)]) == 2
    assert "bad comment row" in capsys.readouterr().err
    notjson = tmp_path / "nj.json"
    notjson.write_text("not json", encoding="utf-8")
    assert jc.main(["--types", str(types), "--comments", str(notjson)]) == 2


def test_an_empty_comments_file_changes_nothing(tmp_path):
    types = tmp_path / "t.ts"
    types.write_text(FIXTURE, encoding="utf-8")
    c = tmp_path / "c.json"
    c.write_text("", encoding="utf-8")
    o = tmp_path / "o.ts"
    assert jc.main(["--types", str(types), "--comments", str(c), "--out", str(o)]) == 0
    assert o.read_text(encoding="utf-8") == FIXTURE


def test_comments_of_schemas_absent_from_the_file_are_ignored_not_unmatched():
    rows = [row("relation", "auth", "users", "not in this file"), row("relation", "public", "category", "Cats")]
    new, rep = jc.annotate(FIXTURE, rows)
    assert rep["unmatched"] == [] and rep["other_schemas"] == 1 and "/** Cats */" in new


RAW = (HERE / "fixtures" / "cli-2.121-unformatted.ts.txt").read_text(encoding="utf-8")
SHOP = [row("relation", "shop", "items", "Things for sale."), row("relation", "shop", "items", "Primary key.", "id"),
        row("relation", "shop", "items", "Display name.\nShown on the product page.", "name"), row("relation", "shop", "items", "Owner.", "user-id"),
        row("relation", "shop", "cheap_items", "Cheap ones."), row("relation", "shop", "cheap_items", "Same as items.name.", "name"),
        row("function", "shop", "total_cents", "Sum of prices.")]


def _without_jsdoc_and_whitespace(text):
    return re.sub(r"\s+", "", re.sub(r"/\*\*.*?\*/", "", text, flags=re.S))


def test_unformatted_cli_output_with_several_columns_per_line_is_documented():
    new, rep = jc.annotate(RAW, SHOP)
    assert rep["tables"] == 1 and rep["views"] == 1 and rep["functions"] == 1 and rep["unmatched"] == []
    assert rep["columns"] == 3 * 3 + 3                                    # id, name, user-id in Row/Insert/Update of items; name in all 3 of the view
    lines = new.split("\n")
    k = next(i for i, ln in enumerate(lines) if ln.startswith('                    "name": string,'))   # "name" shared a line with "id"; now starts one
    assert lines[k - 1] == "                     */" and lines[k - 3] == "                     * Display name."
    assert lines[lines.index('            "items": {') - 1] == "            /** Things for sale. */"
    assert lines[lines.index('            "total_cents":') - 1] == "            /** Sum of prices. */"


def test_unformatted_output_only_gains_comments_and_line_breaks_and_a_second_run_is_a_no_op():
    new, _ = jc.annotate(RAW, SHOP)
    assert _without_jsdoc_and_whitespace(new) == _without_jsdoc_and_whitespace(RAW) and new != RAW
    twice, rep = jc.annotate(new, SHOP)
    assert twice == new and rep["skipped_already_documented"] == 3 + 12 and rep["columns"] == 0


def test_colons_and_braces_inside_strings_and_relationship_arrays_are_not_keys():
    ts = ('export type Database = {\n  public: {\n    Tables: {\n      t: {\n        Row: { a: "x: { y", b: number }\n'
          '        Relationships: [{ foreignKeyName: "a"; columns: ["a"] }]\n      }\n    }\n  }\n}\n')
    rows = [row("relation", "public", "t", "B col", "b"), row("relation", "public", "t", "no", "foreignKeyName"),
            row("relation", "public", "t", "no", "y")]
    new, rep = jc.annotate(ts, rows)
    assert rep["columns"] == 1 and '"x: { y",\n        /** B col */\n        b: number' in new
    assert sorted(rep["unmatched"]) == ["public.t.foreignKeyName (relation)", "public.t.y (relation)"]


def test_a_file_without_a_database_type_is_an_error_not_an_empty_success(tmp_path, capsys):
    types = tmp_path / "t.ts"
    types.write_text('{"_tag":"Error","error":{"code":"DbConfigLoadError"}}\n', encoding="utf-8")      # what a failed gen types run can leave
    c = tmp_path / "c.json"
    c.write_text(json.dumps([row("relation", "public", "x", "y")]), encoding="utf-8")
    assert jc.main(["--types", str(types), "--comments", str(c)]) == 2
    assert "no `export type Database" in capsys.readouterr().err


def test_embedded_sql_matches_comments_sql_file():
    assert jc.COMMENTS_SQL == (HERE.parent / "comments.sql").read_text(encoding="utf-8")


def test_print_sql_needs_no_input_files(capsys):
    assert jc.main(["--print-sql"]) == 0
    assert capsys.readouterr().out == jc.COMMENTS_SQL


RAW_37 = (HERE / "fixtures" / "cli-3.7.0-unformatted.ts.txt").read_text(encoding="utf-8")


def test_cli_3_7_output_from_the_relocated_generator_is_documented_the_same_way():
    """CLI 3.7.0 generates through @supabase/typegen (supabase/sdk), which adds `ComputedFields` and other sections the 2.x layout lacked."""
    assert "ComputedFields" in RAW_37
    new, rep = jc.annotate(RAW_37, SHOP)
    assert rep["tables"] == 1 and rep["views"] == 1 and rep["functions"] == 1 and rep["unmatched"] == [] and rep["columns"] == 3 * 3 + 3
    assert _without_jsdoc_and_whitespace(new) == _without_jsdoc_and_whitespace(RAW_37) and new != RAW_37
    twice, rep2 = jc.annotate(new, SHOP)
    assert twice == new and rep2["columns"] == 0


def _run(tmp_path, rows, *extra):
    types, c, o = tmp_path / "t.ts", tmp_path / "c.json", tmp_path / "o.ts"
    types.write_text(FIXTURE, encoding="utf-8")
    c.write_text(json.dumps(rows), encoding="utf-8")
    return jc.main(["--types", str(types), "--comments", str(c), "--out", str(o), *extra])


def test_strict_fails_when_every_comment_is_in_a_schema_the_file_lacks(tmp_path, capsys):
    # quickstart without --schema on a database whose comments sit in `shop`: used to print "documented: 0" and exit 0 under --strict
    rows = [row("relation", "shop", "items", "Things for sale."), row("relation", "shop", "items", "Primary key.", "id")]
    assert _run(tmp_path, rows, "--strict") == 1
    err = capsys.readouterr().err
    assert "nothing documented" in err and "--schema shop" in err


def test_without_strict_the_all_ignored_case_warns_but_exits_0(tmp_path, capsys):
    assert _run(tmp_path, [row("relation", "shop", "items", "Things for sale.")]) == 0
    assert "--schema shop" in capsys.readouterr().err


def test_strict_still_passes_when_some_comments_land_and_others_are_in_absent_schemas(tmp_path, capsys):
    rows = [row("relation", "auth", "users", "not in this file"), row("relation", "public", "category", "Cats")]
    assert _run(tmp_path, rows, "--strict") == 0
    assert "WARNING" not in capsys.readouterr().err
