"""Read one dashboard and turn every number on it into SQL. migrate.py starts this with the packages that the engine needs.

    translate.py REQUEST.json

The engine, metrics_agent, does the reading and the translating: this only calls its steps, and adds one question the engine
doesn't ask by itself. A tile shows a number with a breakdown, such as revenue by month. So each number is also translated on its own,
once for each set of filters that a tile puts on it, and once for each formula that is on no tile. The result is one file, read.json:
the numbers, the tiles that show them, and why something couldn't be translated.
"""
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import sqlglot
import metric
from metrics_agent.lib import slugs
from required_filters import required_filter_holds

WAREHOUSES = (("snowflake", "snowflake"), ("databricks", "databricks"), ("bigquery", "bigquery"), ("redshift", "redshift"), ("postgres", "postgres"),
              ("database.windows.net", "tsql"), ("sqlserver", "tsql"), ("duckdb", "duckdb"), ("sqlite", "sqlite"))
OWN = "number::"   # marks the questions that are added here
# What a formula uses to look at other rows than its own, such as the months before or all regions.
LOOKS_AROUND = re.compile(r"\b(?:TOTAL[YQMW]TD|DATES[YQMW]TD|DATESINPERIOD|DATESBETWEEN|DATEADD|SAMEPERIODLASTYEAR|PARALLELPERIOD|(?:PREVIOUS|NEXT)(?:DAY|MONTH|QUARTER|YEAR)?"
                          r"|RANK(?:X|_\w+)?|ROWNUMBER|INDEX|OFFSET|WINDOW(?:_\w+)?|RUNNING_?\w+|MOVINGAVERAGE|ALL(?:SELECTED|EXCEPT|NOBLANKROW|CROSSFILTERED)?|REMOVEFILTERS"
                          r"|LOOKUP|FIRST|LAST|TOTAL)\s*\(", re.I)


class Stopped(Exception):
    pass


def step(name, folder, *arguments, aloud=False):
    """One step of the engine. What it says goes to a log in the project, and the last line of a refusal to the person. A sign-in
    waits for the person, so what that says goes to them right away."""
    done = subprocess.run([sys.executable, "-m", f"metrics_agent.stages.{name}", "--run", str(folder), *arguments], stdout=subprocess.PIPE,
                          stderr=None if aloud else subprocess.PIPE, encoding="utf-8", errors="replace", cwd=folder,
                          env=dict(os.environ, METRICS_AGENT_ATTENDED="1"))
    with (folder / "engine.log").open("a", encoding="utf-8") as log:
        log.write(f"== {name}: {done.returncode}\n{done.stdout}{done.stderr or ''}\n")
    if done.returncode:
        said = [line.strip() for line in (done.stderr or done.stdout).splitlines() if line.strip()]
        raise Stopped(re.sub(r"^\w+(?:\.\w+)*(?:Error|Exit|Exception): |^\w+: ", "", said[-1]) if said else f"{name} stopped without saying why.")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def settings(request, dialect):
    """The engine's own run file. A link is fetched with the person's sign-in, a file is read where it is."""
    if "link" in request:
        reader, given = ("powerbi-fabric", {"targets": [request["link"]], "with_model": True}) if request["tool"] == "powerbi" else (
            "tableau-cloud", {"workbooks": [request["link"]]})
    else:
        paginated = request["path"].lower().endswith(".rdl")   # another kind of Power BI report, with a reader of its own
        reader, given = "local-files", {"bi": request["path"], "bi_vendor": "powerbi-paginated" if paginated else request["tool"]}
    return {"version": 1, "scope": "migrate", "dialect": dialect, "mode": "standalone", "settings": {reader: {**given, **request.get("settings", {})}},
            "inputs": {"history": [], "schema": [], "bi": [reader], "sql_check": None}, "witness_mode": "parse", "publish": ["files"], "observers": []}


def connections_in(workbook):
    """The kinds of connection that a Tableau workbook names. The engine only passes on that there are several."""
    path = Path(workbook)
    if path.suffix == ".twbx":
        with zipfile.ZipFile(path) as packed:
            text = b" ".join(packed.read(name) for name in packed.namelist() if name.endswith(".twb"))
    else:
        text = path.read_bytes() if path.suffix == ".twb" else b""
    return " ".join(re.findall(r"<connection [^>]*?class='([\w.-]+)'", text.decode("utf-8", "replace")))


def refused_access(folder):
    """What the sign-in may not read, and whom to ask for it. The rest of the dashboard is read all the same."""
    path = folder / "access_report.json"
    blocked = read(path)["blockers"] if path.exists() else []
    asks = [{"not_read": each["not_read"], "ask": each["ask"]["what"], "whom": each["ask"]["who"].replace("bi_", "").replace("_", " ")} for each in blocked]
    if any(each.get("blocked") for each in (read(folder / "bi_fetch.json").get("fetched") or {}).values() if isinstance(each, dict)):
        raise Stopped("This sign-in may not read the dashboard. " + " ".join(f"{each['not_read']}: {each['ask']}." for each in asks[:3]))
    return asks


def warehouse_of(facts):
    """The warehouse that the dashboard's own tables name."""
    named = " ".join(str((table.get("source_lineage") or {}).get(field) or "") for table in facts["tables"]
                     for field in ("connection", "raw_expression"))
    named = f"{named} {connections_in(facts['source_file'])}".lower()
    found = [dialect for word, dialect in WAREHOUSES if word in named]
    return found[0] if found else None


def filters_of(tile, out_of_reach=()):
    """The filters that say what a number counts. One that only picks which rows of a breakdown to show, such as a top 10, does not, and
    neither does an empty one, which Power BI saves with every chart. Only on a page that opens for one member it stands for that one.
    `out_of_reach` has the ones on a table that nothing links to the tile's own: the dashboard shows the same number with and without."""
    return [each for each in tile["filters"] if each.get("stage") != "measure" and (each.get("value_kind") != "absent" or opens_for_one(each))
            and (each.get("table"), each.get("column")) not in out_of_reach and not (
                each.get("op") == "top_n" and each["column"].casefold() in map(str.casefold, tile["columns"]))]


def opens_for_one(each):
    return each.get("value_kind") == "absent" and "drillthrough" in each["evidence"].lower()


def shows_some(tile):
    """Whether a chart leaves out some of its parts, by their value or by their place in a ranking."""
    return bool(tile.get("top_n")) or any(each.get("stage") == "measure" or each.get("op") == "top_n" for each in tile["filters"])


def same(filters):
    return json.dumps(sorted(json.dumps({key: each.get(key) for key in ("column", "op", "value", "negated")}, sort_keys=True) for each in filters))


def measures_by_name(facts):
    """Orders[Revenue] as [Revenue], when Revenue is a measure of that table. DAX takes both, and the engine reads the first as a column."""
    known = {(str(table.get("logical_name") or table["name"]).casefold(), column["name"].casefold()) for table in facts["tables"] for column in table["columns"]}
    measures = {(str(each.get("home_table")).casefold(), each["name"].casefold()) for each in facts["measures"]} - known

    def named(found):
        table = (found[1] or "").strip("'").replace("''", "'").casefold()
        return f"[{found[2]}]" if found[2] and (table, found[2].casefold()) in measures else found[0]
    for each in [*facts["measures"], *(column for table in facts["tables"] for column in table["columns"])]:
        if each.get("formula") and each.get("formula_language") == "dax":
            each["formula"] = re.sub(r"""\"(?:[^"]|"")*\"|('(?:[^']|'')+'|\w+)\s*\[([^\]]+)\]""", named, each["formula"])


def cannot_reach(facts, units):
    """By tile and formula, the filters on a table that nothing links to the tile's own. A formula that reads such a table itself, for a
    choice that people make on the page, does go by them."""
    formulas = {each["name"]: each for each in facts["measures"]}

    def reads(name, seen=()):
        formula = str(formulas.get(name, {}).get("formula") or "")
        return formula + "".join(reads(other, (*seen, name)) for other in re.findall(r"\[([^\]]+)\]", formula) if other in formulas and other not in (*seen, name))
    return {(unit["unit_id"], name): {(each.get("table"), each.get("column")) for each in unit["disconnected_filters"] if str(each.get("table")).casefold() not in reads(name).casefold()}
            for unit in units if unit.get("disconnected_filters") for name in (each["name"] for each in unit["measures"])}


def ask_for_each_number(facts, out_of_reach):
    """Add a question for each number without its breakdown. Returns them by id, with the tiles that show them."""
    asked, tiles = {}, list(facts["usage"])
    for tile in tiles:
        for name in tile["measures"]:
            filters = filters_of(tile, out_of_reach.get((tile["unit_id"], name), ()))
            asked.setdefault((name, same(filters)), {"name": name, "like": tile, "filters": filters, "tiles": []})["tiles"].append(tile["unit_id"])
    on_a_tile = {name for name, _ in asked}
    for measure in facts["measures"]:
        if measure["name"] not in on_a_tile and tiles:
            asked[measure["name"], "[]"] = {"name": measure["name"], "like": tiles[0], "filters": [], "tiles": []}
    for number, each in enumerate(asked.values(), 1):
        each["unit_id"] = f"{facts['vendor']}::{OWN}{number}"
        question = copy.deepcopy(each["like"])
        question.update(unit_id=each["unit_id"], visual_id=f"{OWN}{number}", visual_type="card", title=each["name"], measures=[each["name"]],
                        columns=[], filters=copy.deepcopy(each["filters"]), sort=None, top_n=None)
        question.update({field: empty for field, empty in (("column_tables", []), ("table_calcs", {})) if field in question})
        facts["usage"].append(question)
    return {each["unit_id"]: each for each in asked.values()}


def alone(facts):
    """A model without a report has one question for each formula already."""
    return {tile["unit_id"]: {"name": tile["measures"][0], "filters": [], "tiles": [], "unit_id": tile["unit_id"]}
            for tile in facts["usage"] if tile.get("container_kind") == "model"}


def translate_tiles(folder):
    """The engine translates all questions in one go, so one that it can't handle at all would take the others with it. Then this
    halves the list until only that one is left out."""
    asked, waiting = read(folder / "question_units.json"), []
    waiting.append(asked["units"])
    candidates, report = [], []
    while waiting:
        units = waiting.pop()
        write(folder / "question_units.json", {**asked, "units": units})
        try:
            step("a3_translate", folder)
        except Stopped as error:
            if len(units) > 1:
                waiting += [units[len(units) // 2:], units[:len(units) // 2]]
            else:
                report.append({"unit_id": units[0]["unit_id"], "reason": f"The translator stopped on this one ({error})"})
            continue
        candidates += read(folder / "bi_candidates.json")["candidates"]
        report += read(folder / "a3_compile_report.json")["refused"]
    write(folder / "question_units.json", asked)
    refused = {each["unit_id"]: each["reason"] for each in report}
    translated = {each["provenance"]["bi"]["unit_id"]: each for each in candidates}
    named = {each["candidate_id"]: unit_id for unit_id, each in translated.items()}
    wide = required_filter_holds({"dialect": read(folder / "config.yml")["dialect"], "objects": [
        {"vq_id": name, "sql": translated[unit_id]["sql"], "provenance": translated[unit_id]["provenance"]} for name, unit_id in named.items()]}, asked)
    for name, each in wide.items():   # without that filter it would count too much
        refused[named[name]] = each["detail"]
        del translated[named[name]]
    return translated, refused


NOTES = re.compile(metric.QUOTED + r"|((?:\n[ \t]*)?(?:--[^\n]*|/\*.*?(?:\*/|\Z)))", re.S)


def without_notes(sql):
    """The query without the notes that someone wrote in it. One with a quote or a semicolon in it could end a text for one tool and not for
    another, so the query would not be sent."""
    return NOTES.sub(lambda found: " " if found[1] else found[0], sql)


def why_not(text):
    """The engine's reason, without the part that repeats the name, and short enough to read."""
    return " ".join(re.sub(r"^measure '[^']*': |\x1b\[[0-9;]*m", "", text).split())[:300]


def outcome(unit_id, shows, translated, refused, dialect):
    """The query of a tile, and what each of its numbers is called there. `shows` has their names by id. A query can hold only
    some of them: the engine leaves out a number that it can't translate, and keeps the rest."""
    if unit_id not in translated:
        return {"why": why_not(refused.get(unit_id, "The translator gave no reason."))}
    found = translated[unit_id]
    twice, query = slugs.unique_column_aliases(list(shows.values())), sqlglot.parse_one(found["sql"], read=dialect)
    selected = query.named_selects
    values = {number: called for number, name in shows.items() if (called := twice.get(name) or slugs.column_alias(name)) in selected}
    if not values:
        return {"why": why_not("; ".join(each["why"] for each in found["untranslatable"]) or "Its number is missing from the translation.")}
    others = [each for each in query.selects if each.alias_or_name not in values.values()]
    part = others[0].args.get("alias") or others[0].this if len(others) == 1 else None   # what the chart is broken down by
    return {"sql": without_notes(found["sql"]), "values": values, "notes": found["gotchas"], "tables": found["tables"],
            **({"part": part.sql(dialect=dialect)} if isinstance(part, sqlglot.exp.Identifier) else {}),
            **({} if query.find(sqlglot.exp.From) else {"text": True})}   # a fixed value, such as a target or a title: nothing to work out from data


def title_of(facts, units):
    """What people call the dashboard: the report's or the workbook's own name before the file's."""
    named = [asset["name"] for unit in units.values() for asset in unit["container"].get("assets", []) if asset["role"] in ("report", "workbook")]
    name = named[0] if named else facts["model_name"] if facts["model_name"] not in ("model", "", None) else Path(facts["source_file"]).stem
    return re.sub(r"\.(?:Report|SemanticModel)$", "", name)


def dates_of(sql, formula, unit, facts, dialect):
    """The date that a number goes by, as its query calls it, so that someone can later ask for last month. First the one that the model links
    to its calendar, or else every date in the table: then a person has to say which."""
    tables = [table for table in facts["tables"] if table["name"] in unit["warehouse_tables"]]
    known = {str(column.get("source_column") or column["name"]).casefold() for table in tables for column in table["columns"]
             if str(column.get("data_type")).lower() in ("date", "datetime", "datetime2", "timestamp")}
    links = [link for link in unit.get("join_graph") or [] if link["is_active"] and link["from_table"] == (unit["warehouse_tables"] or [None])[0]]
    linked = {link["from_column"].casefold() for link in links} & known
    if re.search("USERELATIONSHIP", formula or "", re.I):   # it goes by another date than the one that is linked
        linked = set()
    query = sqlglot.parse_one(sql, read=dialect)
    source = query.find(sqlglot.exp.From)
    if source is None or source.parent is not query or not unit["warehouse_tables"]:
        return []
    source = source.this
    if isinstance(source, sqlglot.exp.Subquery):
        there = {name.casefold(): name for name in source.this.named_selects}
    else:
        there = {name: name for name in known} if source.sql(dialect=dialect).split(" ")[0].casefold() == unit["warehouse_tables"][0].casefold() else {}
    found = [there[name] for name in sorted(linked if len(linked) == 1 else known) if name in there]
    return [f"{source.alias_or_name}.{name}" for name in found]


def looks_around(name, formulas, seen=()):
    """Whether a number is worked out from other rows than its own, by itself or through a formula that it uses."""
    formula = str(formulas.get(name, {}).get("formula") or "")
    return bool(LOOKS_AROUND.search(formula)) or any(looks_around(other, formulas, (*seen, name)) for other in re.findall(r"\[([^\]]+)\]", formula)
                                                     if other in formulas and other not in (*seen, name))


def collect(folder, asked, translated, refused):
    dialect = read(folder / "config.yml")["dialect"]
    facts, units = read(folder / "bi_facts.json"), {each["unit_id"]: each for each in read(folder / "question_units.json")["units"]}
    formulas = {each["name"]: each for each in facts["measures"]}
    columns = {column["name"]: column for table in facts["tables"] for column in table["columns"]}
    numbers, by_tile = [], {}
    for count, (unit_id, each) in enumerate(asked.items(), 1):
        known = {**columns.get(each["name"], {}), **{key: value for key, value in formulas.get(each["name"], {}).items() if value}}
        shown = next((one for one in units.get(unit_id, {}).get("measures", [])), {})
        number = {"id": f"n{count}", "name": each["name"], "formula": known.get("formula") or shown.get("formula"),
                  "description" if each["filters"] else "meaning": (known.get("description") or "").strip(), "format": known.get("format_string") or known.get("default_format"),
                  "filters": [{key: one.get(key) for key in ("column", "table", "op", "value", "negated") if one.get(key) is not None}
                              | ({"op": "one"} if opens_for_one(one) else {}) for one in each["filters"]],
                  "in_model": facts["vendor"] == "powerbi" and each["name"] in formulas or None, **outcome(unit_id, {f"n{count}": each["name"]}, translated, refused, dialect)}
        if "sql" in number:
            number["dates"] = dates_of(number["sql"], number["formula"], units[unit_id], facts, dialect)
        if looks_around(each["name"], formulas):
            number["looks_around"] = True
        numbers.append({key: value for key, value in number.items() if value not in ("", None)})
        for tile in each["tiles"]:
            by_tile.setdefault(tile, []).append(number["id"])
    names = {each["id"]: each["name"] for each in numbers}
    tiles = [{"id": f"t{count}", "page": tile["container"], "title": tile["title"], "by": tile["columns"], "numbers": by_tile[tile["unit_id"]],
              **({"by_tables": tile["column_tables"]} if tile.get("column_tables") else {}), **({"some_parts": True} if shows_some(tile) else {}),
              **outcome(tile["unit_id"], {number: names[number] for number in by_tile[tile["unit_id"]]}, translated, refused, dialect)}
             for count, tile in enumerate((one for one in facts["usage"] if one["unit_id"] in by_tile), 1)]
    lists = [{"id": f"l{count}", "page": each["container"], "title": each["title"], "by": each["columns"], "numbers": [],
              **({"by_tables": each["column_tables"]} if each.get("column_tables") else {}),
              **({"sql": without_notes(translated[each["unit_id"]]["sql"])} if each["unit_id"] in translated else {"why": why_not(refused.get(each["unit_id"], "The translator gave no reason."))})}
             for count, each in enumerate((one for one in facts["usage"] if not one["measures"] and one["columns"] and one.get("container_kind") != "model"), 1)]
    tables = [{"name": table["name"], "called": table.get("logical_name") or table["name"], "columns": {column["name"]: column.get("data_type") for column in table["columns"]}}
              for table in facts["tables"]]
    return {"dashboard": title_of(facts, units),
            "dialect": dialect, "numbers": numbers, "tiles": tiles, "lists": lists, "tables": tables,
            "parameters": facts.get("parameters", [])}


def translate(request):
    folder = Path(request["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    config, dialect = folder / "config.yml", request.get("dialect") or "snowflake"
    write(config, settings(request, dialect))
    if "link" in request:
        step("s_fetch_bi", folder, "--config", str(config), aloud=True)
        refused_access(folder)
    step("s0_inputs", folder, "--config", str(config))
    step("a1_parse_bi", folder)
    facts = read(folder / "bi_facts.json")
    named = warehouse_of(facts)
    if not request.get("dialect") and named != dialect:
        if not named:
            raise Stopped("The dashboard doesn't say which warehouse its tables are in. Send its dialect, such as snowflake or databricks.")
        write(config, settings(request, named))
        step("s0_inputs", folder, "--config", str(config))
        step("a1_parse_bi", folder)
        facts = read(folder / "bi_facts.json")
    if facts["vendor"] == "powerbi":
        measures_by_name(facts)
        write(folder / "bi_facts.json", facts)
    step("a2_question_units", folder)   # once before, to see which filters reach which tile
    asked = alone(facts) or ask_for_each_number(facts, cannot_reach(facts, read(folder / "question_units.json")["units"]))
    write(folder / "bi_facts.json", facts)
    step("a2_question_units", folder)
    return {**collect(folder, asked, *translate_tiles(folder)), "tool": request["tool"], "may_not_read": refused_access(folder) if "link" in request else []}


def main():
    request = read(Path(sys.argv[1]))
    # The engine's steps are separate processes. They share one compiled copy of it, which goes when this ends.
    compiled = tempfile.TemporaryDirectory(prefix="atlan-bi-migration-")
    os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
    os.environ["PYTHONPYCACHEPREFIX"] = compiled.name
    try:
        reply = {"ok": True, "read": translate(request)}
    except Stopped as error:
        reply = {"ok": False, "error": str(error)}
    except Exception as error:   # whatever it is, say so: without an answer, the packages would get the blame
        reply = {"ok": False, "error": f"The dashboard could not be read ({type(error).__name__}: {error})."}
    finally:
        compiled.cleanup()
    print(json.dumps(reply, ensure_ascii=False))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
