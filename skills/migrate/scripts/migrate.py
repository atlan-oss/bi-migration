#!/usr/bin/env python3
"""Move the numbers on a Power BI or Tableau dashboard into metrics, and check each one against the dashboard.

    migrate.py read FILE_FOLDER_OR_LINK [--dialect D]   read a dashboard and turn every number on it into SQL. With --moved OLD=NEW: its tables
                                                        have another place now, such as --moved OLD_DB.SALES=NEW_DB.MART. With --model FOLDER: a report without
                                                        formulas, and the model that has them
    migrate.py begin                                    a dashboard of any other tool, tile by tile, as JSON on standard input: its own queries, or
                                                        what a screenshot shows and SQL written for it
    migrate.py pages [PAGE ...] [--only] [--all]        the dashboard's pages, or only these from now on, with the ones that they open. With --only: without them
    migrate.py look [--with COMMAND]                    what can't be moved and why, before anything runs. With --with, --database FILE or --connector:
                                                        also whether its tables can be read and its fixed values are still in the data
    migrate.py connection [--role R] [--warehouse W]    which of the Snowflake CLI's connections reaches this dashboard's tables
    migrate.py data FOLDER [--table FILE=TABLE ...]     a dashboard's data as CSV files: one new SQLite file with its tables. It replaces nothing
    migrate.py page [--file]                            open the migration page or write a copy for offline viewing
    migrate.py numbers [ID ...] [--after ID]            every number in short, or some of them with their SQL
    migrate.py describe                                 names and meanings, as JSON on standard input: {"n1": {"meaning": "..."}}
    migrate.py write ID                                 your own SQL for a number that couldn't be translated: {"sql": "SELECT ...", "chart": "SELECT ..."}
    migrate.py check [--with COMMAND]                   run every number on the warehouse with the person's own command line tool, which gets
                                                        each query on standard input. Without --with: the queries, to run some other way.
                                                        With --database FILE: on a local SQLite file. With --again: the ones that
                                                        failed once more. With --fresh: everything, after the data or report changed
    migrate.py results [FILE]                           what they returned
    migrate.py dashboard [--fetch] [--without ID ...]   Power BI's own numbers: a query to paste there, or fetched with the person's sign-in
    migrate.py compare [FILE] [--tile ID]               the dashboard's own numbers, as the person reads or exports them. With --filters none when
                                                        nobody had a filter on there, or what the filter was
                                                        With --tile and --with COMMAND or --database FILE: compare each part
    migrate.py keep [--also ID ...] [--drop NAME ...]    keep what is right as rules, or drop rules gone from the dashboard
    migrate.py draft                                    everything that was translated, in a file that says that nothing ran
    migrate.py offered                                  remember that sharing was offered in this project
    migrate.py mention-trident                          remember that the link to request access was shown in this project
    migrate.py metrics WORKSPACE_ID [--without ID ...]  the kept rules as metrics for Atlan Trident, in a file. With --own ID ... or --own all:
                                                        give filtered copies and shares their own metrics
    migrate.py save WORKSPACE_ID                        after a yes to what metrics named: the uploads for the metrics and the queries behind their charts
    migrate.py shared WORKSPACE_ID [--all | --queries]  which metric each one became there: {"Revenue": "metric_..."}. With --queries: which saved query. With --all: both
    migrate.py queries WORKSPACE_ID [--without ID ...]  the charts of the saved metrics as saved queries, in a file
    migrate.py readback WORKSPACE_ID [FILE]             whether Trident holds what was sent, field by field
    migrate.py steps [--rebuild]                        how far this move is, for the app's own task list. With --rebuild: they want a new page too
    migrate.py list                                     every dashboard in this project, and how far it is

Add --dashboard NAME when there are several. Every command prints one JSON object. It writes to .atlan-analytics/ in the project folder,
never to the dashboard or the data. Reading a dashboard needs a few packages, which runtime.py gets after a yes. The rest needs only
Python 3.9.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import time
from itertools import islice
from tempfile import TemporaryDirectory
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True   # an update replaces the plugin's folder, so leave nothing in it
sys.path.insert(0, str(Path(__file__).resolve().parent))   # Python can be told to leave this folder out
import before_moving  # noqa: E402
import board as boards  # noqa: E402
import breakdowns  # noqa: E402
import by_hand  # noqa: E402
import checks  # noqa: E402
import comparisons  # noqa: E402
import families  # noqa: E402
import finishing  # noqa: E402
import metric  # noqa: E402
import migration_report  # noqa: E402
import power_bi_queries  # noqa: E402
import progress  # noqa: E402
import runtime  # noqa: E402
import csv_data  # noqa: E402
import shown  # noqa: E402
import snowflake_connection  # noqa: E402
import thin_report  # noqa: E402
import usage  # noqa: E402
from board import STATE, Dashboard, Problem, label, load, save, state  # noqa: E402

TOOLS = {".pbit": "powerbi", ".pbix": "powerbi", ".pbip": "powerbi", ".bim": "powerbi", ".rdl": "powerbi", ".twb": "tableau", ".twbx": "tableau"}
GUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
MAX_REPLY = 25_000   # Claude Code cuts a command's output at 30,000 characters
ABOUT = "What this project's numbers mean, as confirmed by the people who use them. Safe to commit."


# ---------------------------------------------------------------- read

def from_link(link):
    parts = urlsplit(link.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" and (host == "powerbi.com" or host.endswith(".powerbi.com")):
        found = re.search(rf"/groups/({GUID}|me)(?:/reports/({GUID}))?", parts.path, re.I)
        if found and found[1].lower() == "me":
            raise Problem("That report is in My workspace, which can't be read directly. In Power BI, choose File, Download this file, and give me the file.")
        if found and re.fullmatch(rf"/groups/{GUID}(?:/list)?/?", parts.path, re.I):
            return {"workspace": found[1].lower(), "tool": "powerbi"}
        if not found or not found[2]:
            raise Problem("Open one report in Power BI and copy its address.")
        return {"link": f"https://app.powerbi.com/groups/{found[1].lower()}/reports/{found[2].lower()}", "tool": "powerbi"}
    if host == "public.tableau.com":
        raise Problem("A workbook on Tableau Public has its data inside. Download it there with Download, Tableau Workbook, and give me the file and "
                      "the table in your warehouse that holds the same data.")
    if parts.scheme == "https" and re.search(r"/(?:views|workbooks)/", link):
        return {"link": link, "tool": "tableau"}
    raise Problem("That is not the address of a Power BI report or a Tableau workbook.")


def from_disk(name):
    path = Path(os.path.abspath(os.path.expanduser(name)))
    if path.is_dir():
        found = sorted(each for each in path.iterdir() if each.suffix.lower() in TOOLS and not each.name.startswith((".", "~$")))
        if path.suffix in (".Report", ".SemanticModel") or not found and any(path.rglob("*.tmdl")):
            return {"path": str(path), "tool": "powerbi"}
        if len(found) != 1:
            raise Problem("There are several here. Read one at a time." if found else f"There is no Power BI or Tableau file in {path}.",
                          files=[str(each) for each in found][:50])
        path = found[0]
    if not path.exists():
        raise Problem(f"There is no file or folder at {path}.")
    if path.suffix.lower() not in TOOLS:
        raise Problem(f"{path.name} can't be read. These can: {', '.join(TOOLS)}, and a Power BI project folder.")
    return {"path": str(path), "tool": TOOLS[path.suffix.lower()]}


def command_read(project, options):
    request = from_link(options.where) if re.match(r"https?://", options.where) else from_disk(options.where)
    options.read_tool = request["tool"]
    model = Path(os.path.abspath(os.path.expanduser(options.model))) if options.model else None
    if model and (request["tool"] != "powerbi" or "path" not in request or not model.exists()):
        raise Problem("--model is the file or folder with the formulas, beside the file of a Power BI report.")
    if "workspace" in request:
        return reports_to_choose(project, request["workspace"])
    if options.dialect:
        request["dialect"] = options.dialect.lower()
    if not all(re.fullmatch(r"[^=]+=[^=]+", each) for each in options.moved):
        raise Problem("Give each as OLD=NEW, such as --moved OLD_DB.SALES=NEW_DB.MART")
    home = project / STATE / "dashboards"
    boards.inside_state(project, home)
    home.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=home, prefix=".reading-") as name:
        work = Path(name) / "engine"
        work.mkdir()
        asked = {**request, "path": str(thin_report.together(request["path"], model, Path(name) / "project"))} if model else request
        known = runtime.translate(asked, work)
        boards.name_date_parts(known)
        boards.with_their_breakdown(known)
        facts = load(work / "bi_facts.json", {})
        links = before_moving.links_in(facts)
        if links:
            known["page_links"] = links
        account = snowflake_connection.named_in(facts)
        if account:
            known["snowflake"] = account
        known.update(source=request.get("link") or request["path"], read_on=date.today().isoformat())
        path = home / metric.short_name(options.dashboard or known["dashboard"])
        boards.inside_state(project, path)
        boards.inside_state(project, path / "engine")
        boards.inside_state(project, path / "dashboard.json")
        before = load(path / "dashboard.json")
        chosen_before = dict(before or {})
        before = before and before_moving.whole(before)
        if before and not options.dashboard and before["source"] != known["source"]:
            names, had = ({number["name"] for number in each["numbers"]} for each in (known, before))
            if len(names & had) * 2 < len(names):
                raise Problem(f"Another dashboard here has this name too: {boards.warehouse_message(before['source'])}. Read this one with a name of its own: --dashboard NAME.")
        moved = dict(each.split("=") for each in options.moved)
        known["moved"] = {**(before or {}).get("moved", {}), **moved}
        boards.rename_tables(known, known["moved"], asked=moved)
        since = boards.carry_over(known, before) if before else None
        boards.tell_apart(known)
        before_moving.choose_as_before(known, chosen_before)
        runtime.empty(path / "engine")
        (path / "engine").rmdir()
        os.replace(work, path / "engine")
    boards.save_dashboard(path, known)
    board = Dashboard(path)
    judged_again(board)
    board = Dashboard(path)
    return {**dashboard_summary(project, board), **({} if since is None else {"since_last_time": since or "nothing changed"}),
            **({"previous_source": boards.warehouse_message(before["source"]), "note": "Kept what was already known about the numbers that stayed the same. Nothing was compared anew."}
               if before and before["source"] != known["source"] else {})}


def reports_to_choose(project, workspace):
    home = project / STATE
    boards.inside_state(project, home)
    home.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=home, prefix=".asking-") as name:
        found = runtime.reports_of(workspace, Path(name) / "engine")
    if not found:
        raise Problem("There is no report in this workspace that you can see.")
    return {"ok": True, "reports": found, "next": "This was the list only: nothing is read yet. Ask which report, then: read ITS_LINK"}


def judged_again(board):
    """What a number is worth goes by the pages that are here now."""
    board = Dashboard(board.path)
    for number in board.numbers.values():
        if "compared" in number:
            board.update_verdict(number)
    board.save()


def command_pages(project, options):
    board = boards.current(project, options.dashboard)
    if options.all:
        before_moving.whole(board.known)
        save(board.path / "dashboard.json", board.known)
        judged_again(board)
    elif options.pages:
        chosen, along, left = before_moving.choose(board.known, options.pages, options.only)
        save(board.path / "dashboard.json", board.known)
        judged_again(board)
        return {"ok": True, "chosen": chosen, "come_along": along, "left_out": left, "numbers": len(board.known["numbers"])}
    return {"ok": True, "pages": before_moving.list_pages(board.known), **({"chosen": board.known["pages_chosen"]} if "pages_chosen" in board.known else {})}


def command_data(project, options):
    board = boards.current(project, options.dashboard)
    if board.dialect != "sqlite":
        raise Problem(f"This dashboard was read for {board.dialect}. Read it again with --dialect sqlite first: then its queries fit a SQLite file.")
    made = csv_data.make(board, os.path.expanduser(options.where), options.table, board.path / "data.sqlite")
    boards.put_text(board.path / ".gitignore", "data.sqlite*\n")   # whatever the project's own list says
    ignore = project / STATE / ".gitignore"
    if not ignore.exists():   # rows are never committed, the rules are
        boards.put_text(ignore, "*\n!definitions.json\n")
    return {"ok": True, **made, "next": f"Say what became of each file and how many rows it has. Then: check --database {made['file']}"}


def command_look(project, options):
    board = boards.current(project, options.dashboard)
    ask = before_moving.queries(board)
    if options.connector and not options.results:
        return {"ok": True, "run": [{"id": name, "sql": sql} for name, sql in ask.items()], "next": "Run each as it is. Then: look --results FILE, with {id: rows}, and what it said in place of the rows where one failed."}
    if options.results:
        given = json.loads(text_from(options))
        rows = {name: checks.rows_in(json.dumps(given[name])) if isinstance(given.get(name), list) else None for name in ask}
        return before_moving.look(board, rows)
    if options.database and options.command_line:
        raise Problem("Give either --database or --with.")
    if options.database or options.command_line:
        found = checks.chart_rows(board, {sql: sql for sql in ask.values()}, Path(options.database).expanduser().resolve() if options.database else None, options.command_line)
        return before_moving.look(board, {name: found[sql] for name, sql in ask.items()})
    return before_moving.look(board)


def command_connection(project, options):
    board = boards.current(project, options.dashboard)
    if "snowflake" not in board.known:
        raise Problem("This dashboard doesn't name a Snowflake account. Ask them which connection to use.")
    return {"ok": True, **snowflake_connection.find({**board.known["snowflake"], **{field: value for field, value in (("role", options.role), ("warehouse", options.warehouse)) if value}})}


def command_begin(project, options):
    known = by_hand.board_from(given_as_json(project, by_hand.EXAMPLE))
    home = project / STATE / "dashboards"
    path = home / metric.short_name(options.dashboard or known["dashboard"])
    for each in (home, path, path / "dashboard.json"):
        boards.inside_state(project, each)
    before = load(path / "dashboard.json")
    if before and Dashboard(path).tool != known["tool_name"] or before and before["tool"] != "other":
        raise Problem(f"There is a {Dashboard(path).tool} dashboard with this name here. Give this one a name of its own: --dashboard NAME.")
    since = boards.carry_over(known, before) if before else None
    boards.tell_apart(known)
    boards.save_dashboard(path, known)
    board = Dashboard(path)
    for number in board.numbers.values():
        board.update_verdict(number)
    wrong = by_hand.leave_out_wrong_formats(board)   # for what has run already
    board.save()
    return {**dashboard_summary(project, board), **({"formats_left_out": wrong} if wrong else {}), **({} if since is None else {"since_last_time": since or "nothing changed"}),
            "next": "Run check. SQL from the dashboard can be kept without comparison." if known["queries"] == "its own" else
            'Run check, then compare. When the person confirms how a number is counted, use describe with "confirmed": true.'}


# ---------------------------------------------------------------- look, describe, write

def command_numbers(project, options):
    board = boards.current(project, options.dashboard)
    if options.ids:
        found = [board.one(each) for each in options.ids]
        details = [{**{field: value for field, value in each.items() if field not in ("value", "seen") or not each.get("text")}, "name": label(each), "is": state(each), "tiles": board.places(each)[:20]} for each in found]
        for each in details:
            if "seen_in_charts" in each:
                each["seen_in_charts"] = {tile: {fact: value for fact, value in facts.items() if fact != "in_order"}
                                           for tile, facts in each["seen_in_charts"].items()}
        return {"ok": True, "numbers": details}
    rows = [{"id": each["id"], "name": label(each), "is": state(each), "formula": (each.get("formula") or "")[:400], **({"value": each["value"]} if migration_report.shows_a_value(each) and not each.get("text") else {}),
             **{field: each[field] for field in ("meaning", "description", "dates", "by", "why", "seen") if each.get(field) and not (field == "seen" and each.get("text"))}} for each in board.numbers.values()]
    if options.after:
        rows = rows[[row["id"] for row in rows].index(board.one(options.after)["id"]) + 1:]
    fits = []
    while rows and len(json.dumps([*fits, rows[0]], ensure_ascii=False)) < MAX_REPLY:
        fits.append(rows.pop(0))
    return {"ok": True, "numbers": fits, **({"more": f"{len(rows)} more: numbers --after {fits[-1]['id']}"} if rows else {})}


def from_the_person_or_agent(project):
    """What the command was given. An app's shell can refuse a command that holds JSON, so it can also lie in a file of this project's own, which is read once."""
    text, own = sys.stdin.read(), project / STATE / "given.json"
    if own.is_file():
        boards.inside_state(project, own)
        if not text.strip() and time.time() - own.stat().st_mtime < 600:   # an older one was meant for a command that never ran
            text = own.read_text(encoding="utf-8")
        own.unlink()
    return text


def given_as_json(project, example):
    try:
        given = json.loads(from_the_person_or_agent(project).lstrip("\ufeff"), strict=False)
    except (ValueError, RecursionError) as error:
        raise Problem(f"Standard input is not valid JSON ({error}). Send something like {example} When your shell refuses that, write it to .atlan-analytics/given.json with your file tool, and run the command without it.") from None
    if not isinstance(given, dict) or not given:
        raise Problem(f"Send a JSON object, such as {example}")
    return given


def dashboard_summary(project, board):
    folded = families.on(board)
    if changed := families.inherit_meanings(board, folded):
        save_inherited(project, board, changed)
        board.save()
    reply = migration_report.summary(board)
    without = [name for name in reply.pop("without_meaning", []) if name not in folded]
    return {**reply, **({"without_meaning": without} if without else {})}


def save_inherited(project, board, changed):
    path = project / STATE / "definitions.json"
    boards.inside_state(project, path)
    kept = load(path, {"definitions": []})
    if families.keep_inherited(board, {each["name"].casefold(): each for each in kept["definitions"]}, changed):
        save(path, kept)


def command_describe(project, options):
    board = boards.current(project, options.dashboard)
    given = given_as_json(project, '{"n1": {"name": "Net revenue", "meaning": "...", "rows": "One row per order.", "other_names": ["net sales"], "unit": "EUR"}}')
    kinds = {"name": str, "meaning": str, "rows": str, "other_names": list, "unit": str, "date": str, "text": bool, "note": str, "confirmed": bool}
    for name, about in given.items():
        number = board.one(name)
        if not isinstance(about, dict) or any(type(value) is not kinds.get(field) or not value for field, value in about.items()):
            raise Problem(f"{name}: give name, meaning, rows, unit, date and note as text, and other_names as a list. "
                          "Use text: true for what isn't a number, or confirmed: true once the person confirms how it is counted.")
        if about.get("confirmed") and number.get("queries") != "written":
            raise Problem(f"{name}: confirmed is for a rule worked out from a picture.")
        if about.get("date") and about["date"] not in number.get("dates", []):
            raise Problem(f"{name}: its date is one of these.", dates=number.get("dates", []))
        number.update({"called" if field == "name" else field: value for field, value in about.items()})
        if "meaning" in about:
            number.pop("inherited_meaning", None)
        if about.get("text"):
            number["declared_text"] = True
    names = [label(each).casefold() for each in board.numbers.values()]
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise Problem("Two numbers would have the same name. Give one of them another.", names=twice)
    folded = families.on(board)
    if changed := families.inherit_meanings(board, folded):
        save_inherited(project, board, changed)
    board.save()
    return {"ok": True, "without_meaning": [each["id"] for each in board.numbers.values() if "sql" in each and
                                           each["id"] not in folded and not each.get("text") and not each.get("meaning")]}


def command_write(project, options):
    board, given = boards.current(project, options.dashboard), given_as_json(project, '{"sql": "SELECT ...", "chart": "SELECT month, ... AS v ... GROUP BY 1"}')
    number, sql, chart, origin = board.one(options.id), given.get("sql"), given.get("chart"), given.pop("queries", "written")
    if origin not in ("its own", "written") or origin == "its own" and board.known["tool"] != "other":
        raise Problem('Give "queries": "its own" only for SQL that came from the dashboard\'s tool or its export, and leave it out for SQL of yours.')
    charts = board.charts_of(number)
    if not number.get("written") and state(number) not in ("not translated", "fails", "differs"):
        raise Problem("This number is translated already. Write your own SQL only when that fails, or gives another number than the dashboard.")
    if set(given) - {"sql", "chart"} or not all(isinstance(text, str) and metric.only_reads(text) for text in given.values()):
        raise Problem("Send sql, for the number on its own, and chart, for the chart that breaks it down. Each is one SELECT that only reads.")
    if sql:
        boards.parts_of(sql)   # says what is wrong with it, before it runs anywhere
    if chart and not (charts and re.search(r"\bAS\s+v\b", chart, re.I)):
        raise Problem("In chart, select what the chart breaks the number down by, and then the number AS v." if charts else "No chart breaks this number down. Send only sql.")
    if not number.get("written"):
        number["instead_of"] = number.get("sql")   # so that reading the dashboard again can tell whether its own translation changed
    if "queries" in board.known:
        number["queries"] = origin
        if (sql or chart) != number.get("sql") or any(tile.get("written", {}).get(number["id"]) != (chart if tile is charts[0] else None) for tile in charts):
            number.pop("confirmed", None)
    if board.known["tool"] == "other" and isinstance(number.get("seen"), str):
        number["shows"] = number["seen"]   # the new SQL is compared with the same number
    for field in ("why", "by", "tile", "column", "in_another_way", "dates", "date", *boards.RESULTS):
        number.pop(field, None)
    for tile in board.tiles_with(number):
        for field in ("checked", "written"):
            tile.get(field, {}).pop(number["id"], None)
    if chart:
        charts[0].setdefault("written", {})[number["id"]] = chart
    number.update({"sql": sql} if sql else {"sql": chart, "by": charts[0]["by"], "tile": charts[0]["id"]}, written=True)
    if board.known["tool"] == "other":
        number["tables"] = by_hand.tables_of("\n".join(given.values()))
    board.save()
    todo = [] if chart else [f"{tile['id']} {tile['title']}, by {', '.join(tile['by'])}" for tile in charts[:1]]
    return {"ok": True, "next": 'Run check, then compare. When the person confirms how it is counted, use describe with "confirmed": true.'
            if number.get("queries") == "written" else "Run check, then compare. A number with your own SQL only counts as moved once it gives the dashboard's own number.",
            **({"without_its_chart": todo} if todo else {})}


# ---------------------------------------------------------------- check and compare

def text_from(options):
    if not options.file:
        return from_the_person_or_agent(Path(options.project).resolve())
    raw = Path(options.file).read_bytes()
    for encoding in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):   # Tableau exports the first, and Excel can save the last
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise Problem(f"{Path(options.file).name} is not a text file. Export the data as CSV.")


def source_of(database, command_line):
    return hashlib.sha256(command_line.encode("utf-8")).hexdigest() if command_line else str(database) if database else None


def same_data(board, database, command_line):
    """What is drawn or compared now has to come from where the numbers ran, or a page mixes two databases."""
    here, before = source_of(database, command_line), board.known.get("ran_on")
    if here and before and here != before:
        raise Problem("This is another database or connection than the one that the numbers ran on. Use that one. To move on to this one, run check with it first: then everything runs again and is compared again.")


def command_check(project, options):
    board = boards.current(project, options.dashboard)
    database = Path(options.database).expanduser().resolve() if options.database else None
    ran_on = source_of(database, options.command_line)
    before = board.known.get("ran_on")
    changed = bool(ran_on and before and ran_on != before)
    fresh = options.fresh or changed
    if ran_on:
        board.known["ran_on"] = ran_on
    if fresh or not any("value" in number for number in board.numbers.values()):
        board.known["ran_day"] = date.today().isoformat()
    if fresh:
        board.known.pop("one_row_each", None)
        board.known["recheck"] = [
            *(n["id"] for n in board.numbers.values() if ("value" in n or "error" in n) and not n.get("by") and not n.get("declared_text") and "sql" in n),
            *(f"{t['id']}.{name}" for t in board.tiles.values() for name in t.get("checked", {}))]
    for number in board.numbers.values() if options.again and not fresh else ():
        if "error" in number:
            for field in boards.RESULTS:
                number.pop(field, None)
    for tile in board.tiles.values() if options.again and not fresh else ():
        tile["checked"] = {name: found for name, found in tile.get("checked", {}).items() if "error" not in found}
    for each in board.lists.values():
        if fresh:
            each.pop("rows", None)
        if fresh or options.again:
            each.pop("error", None)
    if options.command_line:
        reply = checks.with_a_tool(board, options.command_line)
    elif database:
        reply = checks.on_a_file(board, database)
    else:
        reply = checks.what_is_left(board)
    reply = with_what_they_saw(board, reply)
    if changed:
        reply["note"] = "This is another database than last time, so everything runs again."
    return reply


def command_results(project, options):
    board, given = boards.current(project, options.dashboard), checks.rows_in(text_from(options))
    if isinstance(given, dict) and "error" in given:
        return checks.failed(board, given)
    if isinstance(given, dict) and given and all(isinstance(rows, list) for rows in given.values()):   # by file, as the queries came
        given = [row for rows in given.values() for row in checks.rows_in(json.dumps(rows))]
    if not isinstance(given, list) or not given or not all("id" in row for row in given):
        raise Problem('Give the rows with their id, as the query returned them, or {"file": "1.sql", "error": "..."}')
    if not all("total" in row for row in given):
        raise Problem("These rows have no total. Give every column that the query returned.")
    for row in given:
        checks.record(board, row)
    return with_what_they_saw(board, checks.what_is_left(board))


def with_what_they_saw(board, reply):
    """What a dashboard given by hand showed was said before its SQL ran, and is compared once, as soon as it has run."""
    wrong = by_hand.leave_out_wrong_formats(board)
    if wrong:
        reply["formats_left_out"] = wrong
        board.save()
    given = {each["id"]: each.pop("shows") for each in board.numbers.values() if "shows" in each and "value" in each} if reply.get("done") else {}
    if not given:
        return reply
    board.filters_known = bool(board.known.get("filters"))   # one that was on is part of the SQL
    try:
        unclear = comparisons.compare_shown(board, given)
    except Problem as error:
        unclear = [str(error)]
    found = compared(board, unclear)
    return {**reply, **{field: found[field] for field in ("counts", "differs", "could_not_compare", "filters_not_confirmed") if found.get(field)}}


def command_dashboard(project, options):
    board = boards.current(project, options.dashboard)
    if board.known["tool"] != "powerbi":
        raise Problem(f"{board.tool} has no such query. Read the numbers on the dashboard, or export a sheet's data, and give them to: compare")
    without = {board.one(each)["id"] for each in options.without}
    query, left = power_bi_queries.query_for_power_bi(board, without=without)
    if not query and any(number.get("in_model") for number in board.numbers.values()):
        raise Problem("No number has run on the data yet, so there is nothing to ask Power BI for. Run check first.")
    if not query:
        raise Problem("This report has no model that can be asked. Read the numbers on it, and give them to: compare")
    if options.fetch:
        if not board.known["source"].startswith("https:"):
            raise Problem("This dashboard was read from a file, so there is no report to ask. Leave --fetch out for a query to paste in Power BI.")
        refused, unclear = [], []
        whole, = runtime.ask_power_bi(board.known["source"], [query], board.path / "engine")
        answers = {None: whole}
        if "error" in whole:   # one formula that Power BI can't work out by itself fails them all: ask for each number alone
            each = {name: power_bi_queries.query_for_power_bi(board, name, without)[0] for name in board.numbers}
            each = {name: text for name, text in each.items() if text}
            answers = dict(zip(each, runtime.ask_power_bi(board.known["source"], list(each.values()), board.path / "engine")))
        for name, answer in answers.items():
            unclear += comparisons.compare_rows(board, checks.rows_in(json.dumps(answer.get("rows", []))))
            refused += [label(board.numbers[name])] if "error" in answer else []
        rest = [each for each in [*refused, *(name.split(" ", 1)[1] for name in left)]]
        return {**compared(board, unclear), "not_asked": left, **({"power_bi_refused": refused} if refused else {}), **({
            "read_on_the_dashboard": list(dict.fromkeys(rest)), "next": "Power BI didn't say what these are. In the same answer, ask for them as they stand on the dashboard, or for a screenshot, and give them to: compare"} if rest else {})}
    boards.put_text(board.path / "ask-power-bi.txt", query + "\n")
    return {"ok": True, "file": str(board.path / "ask-power-bi.txt"), "query": query if len(query) < MAX_REPLY - 5000 else "It is long. Give the person the file.",
            **({"not_in_it": left} if left else {}), "next": "The person runs it in Power BI and copies the result. Give that to: compare. "
            "When Power BI refuses it, its message names a formula or a column: make the query again with --without and the numbers that use it. For those, for not_in_it, and when they may not run a query there: ask for the numbers as they stand on the dashboard, or for a screenshot."}


def compared(board, unclear=()):
    board.save()
    say_in_the_rules(board)
    unsure = [label(each) for each in board.numbers.values() if boards.not_confirmed(each)]
    other = [label(each) for each in board.numbers.values() if boards.from_other_days(each) and not boards.not_confirmed(each)]
    differs = [{"id": each["id"], "name": label(each), "how": migration_report.how_it_differs(board, each), "formula": (each.get("formula") or "")[:400]}
               for each in board.numbers.values() if state(each) == "differs"]
    return {"ok": True, "counts": board.counts(), "differs": differs, "could_not_compare": list(unclear),
            "not_compared": [label(each) for each in board.numbers.values() if state(each) == "not compared"],
            "charts_not_compared": [f"{tile['id']} {tile['page']}: {tile['title']}" for tile in board.tiles.values() if tile["by"] and any(
                "error" not in found and board.numbers[name].get("compared", {}).get(tile["id"]) is None for name, found in tile.get("checked", {}).items())],
            "right_in_total_only": [f"{each['id']} {label(each)}: {migration_report.how_it_was_checked(board, each)}" for each in board.numbers.values() if state(each) == "right in total"],
            **({"filters_not_confirmed": unsure} if unsure else {}), **({"from_different_days": other} if other else {})}


def say_in_the_rules(board):
    """The kept rules say themselves how they were compared: another AI tool reads only that file."""
    path = board.path.parents[1] / "definitions.json"
    known = load(path, None) if path.is_file() else None
    if not known:
        return
    kept, before = {each["kept"]: each for each in board.numbers.values() if each.get("kept")}, json.dumps(known)
    for rule in known["definitions"]:
        if rule.get("dashboard") == board.path.name and rule["name"] in kept:
            rule["checked"] = migration_report.in_a_sentence(board, kept[rule["name"]])
    if json.dumps(known) != before:
        save(path, known)
    listed = board.path / "what-moved.md"
    if listed.is_file():   # it can be with a colleague already, and must not say more than what is known now
        active = {str(each.get("kept")).casefold() for each in [*board.numbers.values(), *board.known.get("set_aside", {}).get("numbers", [])]}
        boards.put_text(listed, migration_report.what_moved(board, [rule["name"] for rule in known["definitions"] if rule.get("dashboard") == board.path.name and rule["name"].casefold() not in active]))


def command_compare(project, options):
    board, text = boards.current(project, options.dashboard), text_from(options)
    said = " ".join((options.filters or "").split())
    in_view = " ".join(str(board.known.get("filters") or "").split()).casefold()
    if said and said.casefold() not in ("none", "no", in_view or "none"):   # one that was in view when the SQL was written is part of the SQL
        raise Problem(f"These were read with a filter on ({said[:200]}), and the numbers here count without it. So nothing was compared. Ask for them once more without that filter.")
    board.filters_known = bool(said)
    if options.refreshed:
        try:
            board.refreshed = date.fromisoformat(options.refreshed).isoformat()
        except ValueError:
            raise Problem("Give --refreshed as a day, such as 2026-12-29.") from None
    if options.tile:
        database = Path(options.database).expanduser().resolve() if options.database else None
        if database and options.command_line:
            raise Problem("Give either --database or --with.")
        same_data(board, database, options.command_line)
        given = {name: checks.rows_in(json.dumps(rows)) for name, rows in load(Path(options.rows), {}).items()} if options.rows else None
        reply = compared(board, comparisons.compare_tile(board, options.tile, text, database, options.command_line, given))
        tile = board.tiles[options.tile]
        if not (database or options.command_line or options.rows) and any(board.numbers[each].get("in_part") for each in tile["numbers"]):
            reply["every_value"] = {"run": comparisons.to_run(tile, comparisons.tile_queries(board, tile)), "next": "Only the total, the lowest and the highest are compared. "
                                    "For every value: compare the same export again, with the --database or --with that check had. With a connector: run this, save the rows as JSON, {id: rows}, and add --rows FILE."}
        return reply
    given = checks.rows_in(text)   # --database and --with are only needed for every value of a chart, and do no harm here
    if isinstance(given, dict) and given:
        return compared(board, comparisons.compare_shown(board, given))
    if board.known["tool"] == "other":   # rows with an id are what our own check returns
        raise Problem('Give the numbers as they stand on the dashboard: {"Revenue": "$1,204,310"}. For a chart, its exported data with --tile.')
    if isinstance(given, list) and given and all("id" in row for row in given):
        board.filters_known = True   # our query to Power BI holds the report's own filters, and nothing that someone clicked
        return compared(board, comparisons.compare_rows(board, given))
    raise Problem('Give the numbers as JSON, {"Revenue": "1.2M", "Margin": "34.1%"}, or what Power BI returned for its query.')


# ---------------------------------------------------------------- keep

def rule_for(board, number):
    """The number as a rule of this project, in the form that Analytics Agent keeps its rules in too."""
    places = board.places(number)
    tables = ", ".join(number.get("tables", [])) or board.known["dashboard"]
    came_from = ("D" if board.tool == by_hand.UNKNOWN else f"{board.tool} d") + f"ashboard {board.known['dashboard']}" + (f", {places[0]}" if places else ", a formula on no tile")
    dates = [number["date"]] if number.get("date") else number.get("dates", [])
    meaning = number.get("meaning") or families.default_meaning(board, number)
    return {"name": label(number), "meaning": meaning, "source": tables[:500], "came_from": came_from[:500], "date": date.today().isoformat(),
            "sql": boards.without_empty_rows_clause(number["sql"]) if number.get("by") else boards.by_itself(number, metric.short_name(label(number)).replace("-", "_")),
            "dashboard": board.path.name, "checked": migration_report.in_a_sentence(board, number), **{field: number[field] for field in ("by", "column") if number.get(field)},
            **({"rules": {"date_column": dates[0]}} if len(dates) == 1 and not number.get("by") else {}), **in_a_breakdown(board, number),
            **({"trident": number["trident"]} if number.get("trident") else {})}


def in_a_breakdown(board, number):
    """The query for a number that its chart works out in another way than on its own, such as a running total by month."""
    chart = board.tiles.get(number.get("in_another_way"), {})
    if not chart or "error" in chart.get("checked", {}).get(number["id"], {}) or number.get("compared", {}).get(chart["id"]) is False:
        return {}
    sql, called = board.queries(chart)[number["id"]]
    return {"broken_down": [{"by": chart["by"], "column": called, "sql": boards.without_empty_rows_clause(sql).split("\n")}]}


def can_be_kept(number, also):
    kind = state(number)
    if number.get("queries") == "written":
        return not boards.rule_not_confirmed(number) and boards.moved(number)
    if number["id"] in also:
        return "sql" in number and kind not in ("fails", "text")
    return kind in boards.MOVED or kind == "not compared" and (not number.get("written") or number.get("queries") == "its own") or (
        kind == "differs" and number.get("accepted_difference"))


def its_sql(rule):
    return "\n".join(rule["sql"]) if isinstance(rule.get("sql"), list) else rule.get("sql")


def together(was, rule, number):
    """The rule as it is kept: what someone added to it here, such as a meaning or an exclusion, stays."""
    ours = was.get("dashboard") == rule["dashboard"] and number.get("meaning") != number.get("inherited_meaning")
    was = {field: value for field, value in was.items() if field not in ("by", "column", "broken_down")}
    rules = {**rule.get("rules", {}), **was["rules"]} if isinstance(was.get("rules"), dict) else rule.get("rules", {})
    if number.get("date") and "date_column" in rule.get("rules", {}):
        rules["date_column"] = number["date"]
    return {**was, **rule, **({} if ours or not was.get("meaning") else {"meaning": was["meaning"]}), "sql": rule["sql"].split("\n"),
            **({"rules": rules} if rules or isinstance(was.get("rules"), dict) else {})}


NOT_KEPT = {"not compared": "not compared with the dashboard yet, so it is no rule", "differs": "it differs from the dashboard", "not translated": "it has no SQL yet"}


def command_keep(project, options):
    board = boards.current(project, options.dashboard)
    if any("sql" in each for each in board.lists.values()):
        boards.inside_state(project, board.path / "lists")
    ran = any("value" in each for each in board.numbers.values())
    also = {board.one(each)["id"] for each in options.also}
    path = project / STATE / "definitions.json"
    kept = load(path, {"definitions": []})["definitions"]
    by_name = {each["name"].casefold(): each for each in kept}
    families.keep_inherited(board, by_name, families.inherit_meanings(board, families.on(board)))
    active = {str(each.get("kept")).casefold() for each in [*board.numbers.values(), *board.known.get("set_aside", {}).get("numbers", [])]}
    gone = {key: rule["name"] for key, rule in by_name.items() if rule.get("dashboard") == board.path.name and key not in active}
    if not ran and not gone:
        raise Problem("Nothing has run on the data yet. Run check first, so that only numbers that work are kept. When they don't want to run anything now: draft")
    reply = {"moved": [], "equal_but_filters_not_confirmed": [], "equal_but_from_different_days": [], "moved_in_total_only": [], "moved_where_compared": [], "kept_but_not_compared": [], "kept_although_it_differs": [],
             "not_kept": [], "has_another_rule": [], "no_longer_kept": []}
    for name in options.drop:
        key = name.casefold()
        if key not in gone:
            raise Problem(f"{name} is not a kept rule gone from this dashboard.", still_kept_but_gone=list(gone.values()))
        reply["no_longer_kept"].append(gone.pop(key))
        del by_name[key]
    for number in board.numbers.values() if ran else ():
        kind = state(number)
        rule = rule_for(board, number) if can_be_kept(number, also) else None
        before = by_name.get(str(number.get("kept")).casefold(), {})
        if before.get("dashboard") == board.path.name and (not rule or before["name"].casefold() != rule["name"].casefold()):
            del by_name[before["name"].casefold()]   # not right any more, or it has another name now
            reply["no_longer_kept"] += [] if rule else [label(number)]
        number.pop("kept", None)
        if not rule:
            if board.known["tool"] == "other" and kind != "text":
                why = migration_report.in_a_sentence(board, number) if kind in boards.MOVED else NOT_KEPT.get(kind, kind)
                reply["not_kept"].append(f"{label(number)}: {why}")
            continue
        was = by_name.get(rule["name"].casefold(), {})
        if rule["name"].casefold() in gone and its_sql(was) == rule["sql"]:   # saved here before, and then keep was stopped
            del gone[rule["name"].casefold()]
        if rule["name"].casefold() in gone or was and its_sql(was) != rule["sql"] and was.get("dashboard") != board.path.name:
            reply["has_another_rule"].append({"name": rule["name"], "came_from": was.get("came_from"), "sql": its_sql(was)})
            continue
        number["kept"] = rule["name"]
        moved = boards.moved(number)
        reply["moved" if moved else "equal_but_filters_not_confirmed" if kind in boards.MOVED and boards.not_confirmed(number) else "equal_but_from_different_days" if kind in boards.MOVED else "kept_although_it_differs" if kind == "differs" else "kept_but_not_compared"].append(rule["name"])
        if moved and kind == "right in total":
            reply["moved_in_total_only"].append(rule["name"])
        if moved and kind == "right where compared":
            reply["moved_where_compared"].append(rule["name"])
        if kind == "differs" and number["id"] in also:
            number["accepted_difference"] = True
        by_name[rule["name"].casefold()] = together(was or (before if before.get("dashboard") == board.path.name else {}), rule, number)
    reply["still_kept_but_gone"] = list(gone.values())
    save(path, {"about": ABOUT, "definitions": sorted(by_name.values(), key=lambda each: each["name"].casefold())})
    board.save()
    for each in board.lists.values():
        if "sql" in each:
            boards.put_text(board.path / "lists" / f"{metric.short_name(each['title'])}.sql", each["sql"] + "\n")
    listed = board.path / "what-moved.md"
    boards.put_text(listed, migration_report.what_moved(board, gone.values()))
    texts = board.counts().get("text", 0)
    reply["comparison_scope"] = migration_report.comparison_scope(
        {"right": len(reply["moved"]) - len(reply["moved_in_total_only"]) - len(reply["moved_where_compared"]),
         "right in total": len(reply["moved_in_total_only"]), "right where compared": len(reply["moved_where_compared"])})
    to_share = any((rule := by_name.get(str(number.get("kept")).casefold())) and rule.get("dashboard") == board.path.name
                   and state(number) != "differs" and not number.get("trident") and not number.get("in_trident") and not rule.get("trident")
                   for number in board.numbers.values())
    if to_share and not offered_lately(board):
        reply["offer_to_share"] = True
    reply["metrics"] = families.main(board)
    reply["before_switching_off"] = migration_report.before_switching_off(board)
    for field in ("moved", "kept_but_not_compared", "equal_but_filters_not_confirmed"):
        reply[field] = few(reply[field])
    return {"ok": True, **{field: names for field, names in reply.items() if names}, "numbers": len(board.numbers) - texts, "texts": texts, "rules": str(path), "list": str(listed),
            "next": "Step 8 of the migrate skill: check for the offer, then answer."}


def command_draft(project, options):
    board = boards.current(project, options.dashboard)
    if any("value" in each for each in board.numbers.values()):
        raise Problem("Some numbers have run already, so this is more than a draft. Use keep.")
    boards.put_text(board.path / "draft.md", finishing.draft(board))
    numbers = [each for each in board.numbers.values() if not each.get("text")]
    return {"ok": True, "file": str(board.path / "draft.md"), "translated": sum("sql" in each for each in numbers), "not_translated": sum("sql" not in each for each in numbers),
            "next": "Link the file. It says that nothing ran. Nothing is kept as a rule. They can go on at any time: check, then compare."}


# ---------------------------------------------------------------- Atlan Trident

def offered_lately(board):
    for field in ("offered", "trident_mentioned"):
        try:
            if date.today() - date.fromisoformat(board.known[field]) < timedelta(days=30):
                return True
        except (KeyError, TypeError, ValueError):
            continue
    return False


def command_sharing(project, options):
    board = boards.current(project, options.dashboard)
    if not any(each.get("kept") for each in board.numbers.values()):
        raise Problem("There are no kept numbers to share. Run keep first.")
    offer = options.command == "offered"
    folder = project / STATE
    path = folder / ("offers.json" if offer else "trident-mentioned")
    if folder.is_symlink():
        raise Problem("The project's .atlan-analytics folder is a link.")
    if path.is_symlink():
        raise Problem(f"The project's {path.name} file is a link.")
    if offered_lately(board):
        raise Problem("Sharing was already brought up for this dashboard in the last 30 days.")
    today = date.today().isoformat()
    if offer:
        save(path, {"offered": today})
    else:
        boards.put_text(path, today + "\n")
    board.known["offered" if offer else "trident_mentioned"] = today
    board.save()
    return {"ok": True}


def few(names):
    """Enough of a list to say what is in it. A large dashboard has hundreds of names, and each one is paid for in every later step."""
    return names if len(names) <= 12 else [*names[:5], f"and {len(names) - 5} more"]


def upload_file(project, workspace):
    if not re.fullmatch(r"workspace_[a-z0-9_]{1,80}", workspace):
        raise Problem("Give the workspace id, such as workspace_01abc.")
    return project / STATE / f"upload-{workspace}.json"


def item_hash(item):
    definition = {field: value for field, value in item["definition"].items() if field != "version"}
    return hashlib.sha256(json.dumps({**item, "definition": definition}, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def metric_details(board, number, parts, tables, ways, copies, parsed):
    dimensions = breakdowns.dimensions(board, number, parts, ways, [condition for _, family in copies for condition in family.conditions])
    charts = [] if number.get("in_another_way") else list(islice(breakdowns.examples(board, number, parts, tables, dimensions, parsed), 5))
    more = {"examples": [{"question": question, "sql": sql, **about} for question, sql, about in [*charts, *((f"What is our {label(copy)}?", copy["sql"], {}) for copy, _ in copies[:5])]],
            **({"population": number["rows"]} if number.get("rows") and not metric.ADDRESS.search(number["rows"]) else {})}
    return {"dimensions": dimensions, "other_names": list(dict.fromkeys([*number.get("other_names", []), *(label(copy) for copy, _ in copies)]))}, more


def command_metrics(project, options):
    workspace = options.workspace
    file = upload_file(project, workspace)
    board = boards.current(project, options.dashboard)
    items, left, same, elsewhere, parsed = [], [], [], {}, {}
    without = {board.one(each)["id"] for each in options.without}
    taken, names_path, names = {board.one(each)["id"] for each in options.taken}, *names_there(project, board, workspace)
    if there := [label(board.numbers[each]) for each in taken if board.numbers[each].get("in_trident", {}).get(workspace)]:
        raise Problem(f"{', '.join(there)}: saved there from here already, so the name is its own.")
    earlier_items = load(sent_file(project, board, workspace), {})
    rules = {each["name"]: each for each in load(project / STATE / "definitions.json", {"definitions": []})["definitions"]}
    candidates, asked = {}, set() if options.own == ["all"] else {board.one(each)["id"] for each in options.own}
    for number in board.numbers.values():
        if not number.get("kept") or number["id"] in without:
            continue
        kept = rules.get(number["kept"], {})
        sql = its_sql(kept)
        if state(number) in ("not run", "not translated") or not sql or sql != rule_for(board, number)["sql"]:
            left.append({"name": number["kept"], "why": "It changed since it was kept. Check, compare and keep it again."})
            continue
        if state(number) == "differs" and not number.get("accepted_difference"):
            left.append({"name": number["kept"], "why": "It differs from the dashboard."})
            continue
        if families.only_in_its_chart(number) and not number.get("by") and options.own != ["all"] and number["id"] not in asked and not number.get("in_trident"):
            left.append({"name": number["kept"], "why": "A rank or a running total only means something inside its chart."})
            continue
        candidates[number["id"]] = {**kept, "sql": sql}
    own = set(candidates) if options.own == ["all"] else asked | taken
    groups, folded = {}, {}
    if set(candidates) - own:
        for name, family in families.on(board).items():
            number = board.numbers[name]
            if (name not in candidates or name in own or family.base not in candidates or workspace in number.get("in_trident", {})
                    or candidates[name].get("trident", "no") != "no" and not number.get("in_trident")
                    or not metric.only_reads(number["sql"]) or metric.ADDRESS.search(number["sql"])):
                continue
            groups.setdefault(family.base, []).append((number, family))
            folded[name] = family.base
    pending, accepted, handled = [], set(), set()
    for name in [*(name for name in candidates if name not in folded), *folded]:
        if len(items) == 100:
            break
        if folded.get(name) in accepted:
            continue
        handled.add(name)
        number, rule = board.numbers[name], candidates[name]
        sql = rule["sql"]
        if number.get("in_another_way"):
            by = ", ".join((board.tiles.get(number["in_another_way"]) or next(each for each in board.known["set_aside"]["tiles"] if each["id"] == number["in_another_way"]))["by"])
            rule["meaning"] = f"{rule['meaning'].rstrip('. ')}. This is its value on its own: by {by} the dashboard works it out in another way, so don't group it."
        there = number.get("in_trident", {}).get(workspace, {})
        try:
            if number.get("by"):
                raise metric.NotAMetric(f"It only means something broken down by {', '.join(number['by'])}, so it stays a rule in the project.")
            if rule.get("trident", "no") != "no" and not number.get("in_trident"):
                raise metric.NotAMetric("It is in Trident already: someone shared this rule from here.")
            tables, ways = (None, []) if number.get("in_another_way") else breakdowns.ways(board, {**number, "sql": sql}, parsed)
            parts, unit = metric.split(rule["sql"]), number.get("unit") or shown.unit_of(number.get("format"))
            tables = tables or parts["tables"]
            details, more = metric_details(board, number, parts, tables, ways, groups.get(name, []), parsed)
            made = metric.build(rule, {**parts, "tables": tables}, {
                "workspace_id": workspace, "dialect": board.dialect, "dates": metric.fixed_dates(sql),
                **({"unit": unit} if unit else {}), **details}, maker=f"bi-migration/{board.path.name}")
            made["definition"]["examples"] += [{"source": made["definition"]["examples"][0]["source"], **each} for each in more.pop("examples")]
            made["definition"].update(more)
            made["definition"]["extensions"] = finishing.compared_with_the_dashboard(board, number)
            if number["id"] in taken:
                finishing.next_name(names["metric"], made["name"])
            finishing.under_its_name(made, names["metric"])
            if before := earlier_items.get(there.get("id")):   # another name for people, and still the same metric
                made.update(name=before["name"], source_id=before["source_id"])
            if made["name"] in elsewhere:
                raise metric.NotAMetric(f"Its name is too much like {elsewhere[made['name']]}. Give one of them another with describe, and keep it again.")
        except metric.NotAMetric as error:
            left.append({"name": rule["name"], "why": str(error)})
            continue
        accepted.add(name)
        digest = item_hash(made)
        if there.get("digest") == digest:
            same.append(rule["name"])
            continue
        elsewhere[made["name"]] = rule["name"]
        made["definition"]["version"] = there.get("version", 0) + 1
        pending.append((number, {"version": made["definition"]["version"], "digest": digest}))
        items.append(made)
    known = {each["source_id"]: each for each in load(sent_file(project, board, workspace), {}).values()}
    earlier = {number["kept"] for number, _ in pending if workspace in number.get("in_trident", {})}   # 1.1.0 kept the id and not what it sent
    along, _ = finishing.queries(board, workspace, coming={number["id"] for number, _ in pending})
    agreed = [each["source_id"] for each in along]   # by the first address: a name that is taken there gets another one later
    along = [finishing.under_its_name(each, names["sql_query"]) for each in along]
    queries = {"folded": [{"into": label(board.numbers[name]), "names": few([label(number) for number, _ in copies])}
                          for name, copies in groups.items() if name in accepted],
               "numbers_covered": len(accepted) + sum(len(copies) for name, copies in groups.items() if name in accepted),
               "queries": [each["display_name"] for each in along if each["source_id"] not in known],
               "queries_that_change": [{"name": each["display_name"], "what": finishing.what_changes(known[each["source_id"]], each)} for each in along
                                       if each["source_id"] in known and each["definition"] != known[each["source_id"]]["definition"]]}
    board.known.setdefault("named", {})[workspace] = agreed
    if not items and (queries["queries"] or queries["queries_that_change"]):
        file.unlink(missing_ok=True)
        clear_upload(board, workspace)
        board.save()
        return {"ok": True, "items": [], "new": [], "changes": [], **queries, "left_out": left, "there_already": same,
                "next": "No metric changes, only these queries. Nothing is sent yet. Tell them which ones and what changes, together with the workspace, and wait for their yes. Then go on with: save WORKSPACE"}
    if not items:
        raise Problem("There is nothing new to save there. Run keep first." if not same else "Trident has all of them already.", left_out=left, folded=queries["folded"])
    save(file, {"items": items})
    save(names_path, names)
    board.known.pop("read_back", None)
    clear_upload(board, workspace)
    for number, marker in pending:
        number.setdefault("trident_next", {})[workspace] = marker
    board.save()
    return {"ok": True, "file": str(file), "items": [each["display_name"] for each in items], "new": [each["display_name"] for each in items if each["source_id"] not in known and each["display_name"] not in earlier],
            "changes": [{"name": each["display_name"], "what": finishing.what_changes(known[each["source_id"]], each) if each["source_id"] in known else ["an earlier version saved it, so what changes isn't known"]}
                        for each in items if each["source_id"] in known or each["display_name"] in earlier],
            "not_compared": [each["display_name"] for each in items if each["definition"]["extensions"]["atlan_analytics"]["dashboard_validation"]["parity"] == "unmeasured"],
            **queries, "left_out": left, "there_already": same,
            "next": "Nothing is sent yet. Tell them what is new, what changes and in what, what was never compared and what stays here, together with the workspace, and wait for their yes. When they have said yes to exactly this, go on.",
            **({"note": "The first 100. Run this again for the others once these are saved."} if any(
                name not in handled and folded.get(name) not in accepted for name in candidates) else {})}


def clear_upload(board, workspace):
    for number in board.numbers.values():
        if "trident_next" in number:
            number["trident_next"].pop(workspace, None)
            if not number["trident_next"] or "workspace" in number["trident_next"]:
                number.pop("trident_next")


def sent_file(project, board, workspace):
    upload_file(project, workspace)   # it refuses what is no workspace id
    path = board.path / f"sent-{workspace}.json"
    boards.inside_state(project, path)
    return path


def names_there(project, board, workspace):
    """The addresses that differ from the names, because something archived holds those. They stay, or the next save would make another one."""
    path = board.path / f"names-{workspace}.json"
    boards.inside_state(project, path)
    return path, {"metric": {}, "sql_query": {}, **load(path, {})}


def queries_file(project, board, workspace):
    return board.path / f"{upload_file(project, workspace).stem}-queries.json"   # each dashboard has its own: two of them can be on their way


def command_queries(project, options):
    board = boards.current(project, options.dashboard)
    file = queries_file(project, board, options.workspace)
    boards.inside_state(project, file)
    if not any(each.get("in_trident", {}).get(options.workspace) for each in board.numbers.values()):
        raise Problem("Save the metrics first: a saved query belongs to one.")
    made, items, left = queries_for(project, board, options.workspace, options.without, options.taken)
    there = load(sent_file(project, board, options.workspace), {})
    if not made and (links := finishing.links(there)):
        return {"ok": True, "items": [], "links": links, "next": "All of them are saved, but not linked yet. Give links to registry__relate_artifacts, and what it returned to: shared WORKSPACE --linked"}
    if not made:
        raise Problem("They are there already." if items else "There is no chart to save a query for.", left_out=left)
    return {"ok": True, "file": str(file), "items": made[:100], "left_out": left,
            **({"note": "The first 100. Run this again for the others once these are saved."} if len(made) > 100 else {})}


def queries_for(project, board, workspace, without=(), taken=(), coming=(), named=None):
    """Writes the file with the queries that aren't there yet, or not like this. Returns their names, every item and what is left out. `named`: only these."""
    items, left = finishing.queries(board, workspace, set(without), coming)
    names_path, names = names_there(project, board, workspace)
    for title in taken:
        found = [each["name"] for each in items if each["display_name"].casefold() == title.casefold()]
        if not found:
            raise Problem(f"No query is called {title}.", queries=[each["display_name"] for each in items])
        for name in found:
            finishing.next_name(names["sql_query"], name)
    wanted = [named is None or each["source_id"] in named for each in items]
    items = [finishing.under_its_name(each, names["sql_query"]) for each in items]
    known = {item["source_id"]: item["definition"] for item in load(sent_file(project, board, workspace), {}).values()}
    new = [each for each, agreed in zip(items, wanted) if agreed and each["definition"] != known.get(each["source_id"])]
    if new:
        save(queries_file(project, board, workspace), {"items": [{field: value for field, value in each.items() if field not in ("metrics", "numbers")} for each in new[:100]],
                                                       "numbers": {each["name"]: each["numbers"] for each in new[:100]}})
        save(names_path, names)
    return [each["display_name"] for each in new], items, left


def command_save(project, options):
    """The metrics and the queries behind their charts, ready to be sent together. Only what `metrics` named before, and they said yes to."""
    import trident
    workspace, file = options.workspace, upload_file(project, options.workspace)
    boards.inside_state(project, file)
    board = boards.current(project, options.dashboard)
    coming = {each["id"] for each in board.numbers.values() if workspace in each.get("trident_next", {})}
    named, marks = board.known.get("named", {}).get(workspace), sorted(each["trident_next"][workspace]["digest"] for each in board.numbers.values() if each["id"] in coming)
    # Each dashboard writes the same file. What another one put there is not what they said yes to here.
    if named is None or coming and marks != sorted(map(item_hash, load(file, {"items": []})["items"])):
        raise Problem("Run metrics for this dashboard first, tell them what it would save, and go on with this after their yes.")
    second = queries_file(project, board, workspace)
    boards.inside_state(project, second)
    made, _, left = queries_for(project, board, workspace, options.without, options.taken, coming, named)
    if not coming and not made:
        raise Problem("Trident has all of it already.")
    try:
        uploads = [{"kind": kind, **trident.prepare(str(path), workspace)} for kind, path in (*([("metric", file)] if coming else []), *([("sql_query", second)] if made else []))]
    except trident.Refused as error:
        raise Problem(str(error)) from None
    return {"ok": True, "uploads": [{field: each[field] for field in ("kind", "items", "upload", "request")} for each in uploads], **({"left_out": left} if left else {}),
            "next": "For each upload: registry__request_file_upload with its request, then send, then registry__create_artifacts with its kind. Then: shared WORKSPACE --all"}


def shared_queries(project, options, given):
    board = boards.current(project, options.dashboard)
    file = queries_file(project, board, options.workspace)
    boards.inside_state(project, file)
    made = load(file, {"items": [], "numbers": {}})
    items = {each["display_name"]: {**each, "numbers": made["numbers"].get(each["name"], [])} for each in made["items"]}
    if not all(re.fullmatch(r"sql_query_[a-z0-9]{1,60}", str(there)) and name in items for name, there in given.items()):
        raise Problem("Give each saved query's name with the id that Trident returned for it, such as sql_query_01abc.")
    path = sent_file(project, board, options.workspace)
    save(path, with_their_metrics(board, options.workspace, {**load(path, {}), **{there: items[name] for name, there in given.items()}}))
    file.unlink(missing_ok=True)
    return {"ok": True, "shared": list(given), "links": finishing.links(load(path, {})),
            "next": "Give links to registry__relate_artifacts. Then give what it returned to: shared WORKSPACE --linked"}


def with_their_metrics(board, workspace, sent):
    """Each saved query with the metrics that it shows, also the ones that were saved later than it."""
    ids = {name: each.get("in_trident", {}).get(workspace, {}).get("id") for name, each in board.numbers.items()}
    return {there: {**item, "metrics": [ids[name] for name in item["numbers"] if ids.get(name)]} if "numbers" in item else item for there, item in sent.items()}


def linked(project, options):
    board = boards.current(project, options.dashboard)
    path = sent_file(project, board, options.workspace)
    sent = load(path, {})
    left = finishing.note_links(sent, given_as_json(project, '{"items": [{"index": 0, "ok": true}]}'))
    save(path, sent)
    return {"ok": True, **({"still_to_link": left} if left else {})}


def command_readback(project, options):
    own = project / STATE / "readback.json"
    if not options.file and own.is_file() and not own.is_symlink():
        options.file = str(own)
    board, text = boards.current(project, options.dashboard), text_from(options)
    path = sent_file(project, board, options.workspace)
    sent = load(path, {})
    if not sent:
        earlier = any(options.workspace in each.get("in_trident", {}) for each in board.numbers.values())
        raise Problem("An earlier version of this plugin saved them, and didn't keep what it sent. Save them once more, with metrics, and then read them back." if earlier else "Nothing from here is saved in that workspace.")
    try:
        given = json.loads(text)
    except ValueError:
        raise Problem("Give what registry__get_artifact returned for each of them, as one JSON list.") from None
    if isinstance(given, dict) and isinstance(given.get("codes"), dict):
        if given.get("linked"):
            finishing.note_links(sent, given["linked"])
            save(path, sent)
        given = finishing.from_codes(given)
    reply = finishing.read_back(sent, given)
    ids = reply.pop("ids")
    board.known["read_back"] = len(sent) if len(reply["as_sent"]) == len(sent) and not reply["not_linked"] else 0
    board.save()
    if options.file and Path(options.file).resolve() == own.resolve():
        Path(options.file).unlink()
    return {"ok": True, **reply, **links_to(project, options.company, [{"id": there, "name": sent[there]["display_name"], "workspace_id": options.workspace} for there in ids])}


def links_to(project, company, items):
    """Where the person opens what was saved. The shared script knows Atlan's addresses, and reads its list from a file."""
    import trident
    file, known = project / STATE / "links.json", project / ".atlan/share.json"
    boards.inside_state(project, file)
    if not company and known.is_file():
        found = load(known, {})
        company = found.get("org") if isinstance(found, dict) and isinstance(found.get("org"), str) else None
    made = {"links": []}
    try:
        for at in range(0, len(items), 100):
            save(file, items[at:at + 100])
            part = trident.links(str(file), company)
            made = {"links": made["links"] + part["links"], **({"no_links": part["why"]} if "why" in part else {})}
    except trident.Refused as error:
        raise Problem(str(error)) from None
    finally:
        file.unlink(missing_ok=True)
    return made


def command_shared(project, options):
    if options.linked:
        return linked(project, options)
    if options.queries:
        given = given_as_json(project, '{"Revenue by month": "sql_query_01abc"}')
        return shared_queries(project, options, given["queries"] if isinstance(given.get("queries"), dict) else given)
    if not options.everything:
        return shared_metrics(project, options, given_as_json(project, '{"Revenue": "metric_01abc"}'))
    given = given_as_json(project, '{"metrics": {"Revenue": "metric_01abc"}, "queries": {"Revenue by month": "sql_query_01abc"}}')
    if given.keys() - {"metrics", "queries"} or not all(isinstance(each, dict) for each in given.values()):
        raise Problem('Give both: {"metrics": {"Revenue": "metric_01abc"}, "queries": {"Revenue by month": "sql_query_01abc"}}')
    if given.get("metrics"):
        shared_metrics(project, options, given["metrics"])
    if given.get("queries"):
        shared_queries(project, options, given["queries"])
    links = finishing.links(load(sent_file(project, boards.current(project, options.dashboard), options.workspace), {}))
    ids = [there for part in ("metrics", "queries") for there in given.get(part, {}).values()]
    return {"ok": True, "shared": len(ids), "links": links, "read": [ids[at:at + 8] for at in range(0, len(ids), 8)],
            "next": "At once: links to registry__relate_artifacts, and each group in read to mcp__call_read_tools. Then readback."}


def shared_metrics(project, options, given):
    workspace = options.workspace
    file = upload_file(project, workspace)
    boards.inside_state(project, file)
    board = boards.current(project, options.dashboard)
    maker = f"bi-migration/{board.path.name}/"
    items = {each["display_name"]: each for each in load(file, {"items": []})["items"]
             if each["workspace_id"] == workspace and each["source_id"] == maker + each["name"]}
    path = project / STATE / "definitions.json"
    kept = load(path, {"definitions": []})
    for name, there in given.items():
        number = board.one(name)
        saved = number.get("trident_next", {}).get(workspace, {})
        item = items.get(number.get("kept"))
        if not re.fullmatch(r"metric_[a-z0-9]{1,60}", str(there)) or not item or saved != {
                "version": item["definition"]["version"], "digest": item_hash(item)}:
            raise Problem(f"{name}: give the id that Trident returned for it, such as metric_01abc.")
        number.setdefault("in_trident", {})[workspace] = {**saved, "id": there}
        number["trident"] = there
        for rule in kept["definitions"]:
            if rule["name"] == number.get("kept"):
                rule["trident"] = there
    save(path, kept)
    there_already = sent_file(project, board, workspace)
    save(there_already, with_their_metrics(board, workspace, {**load(there_already, {}), **{there: items[board.one(name)["kept"]] for name, there in given.items()}}))
    clear_upload(board, workspace)
    board.save()
    file.unlink(missing_ok=True)
    return {"ok": True, "shared": list(given)}


def command_rebuild(project, options):
    """The page that stands in for the dashboard, written into the project. The reply counts and names, and holds no rows of the data."""
    import drawn
    import rebuild
    board = boards.current(project, options.dashboard)
    if options.written:
        return confirmed_in_claude(board, options)
    if options.uploaded or options.address:
        return into_claude(board, options)
    if options.published:
        if not re.fullmatch(r"https://[\w.-]+/[\w/.?=&%#-]+", options.published):
            raise Problem("Give the address that the artifact got, https://...")
        if not board.known.get("rebuilt"):
            raise Problem("Run rebuild first. It writes the page to publish.")
        board.known["artifact"] = options.published
        board.save()
        return {"ok": True, "artifact": options.published, "next": "Now say that it is there, with the link."}
    if not any("value" in number for number in board.numbers.values()):
        raise Problem("No number has run on the data yet. Run check first.")
    if board.known.get("recheck"):
        raise Problem("The last run isn't finished, so old and new numbers would stand side by side. Run check again until it says done.")
    if board.known.get("ran_day", date.today().isoformat()) != date.today().isoformat():
        raise Problem(f"The numbers ran on {rebuild.day(board.known['ran_day'])}. Run check --fresh first, with the same --database or --with, so that tiles and charts are from the same day.")
    database = Path(options.database).expanduser().resolve() if options.database else None
    if database and options.command_line:
        raise Problem("Give either --database or --with.")
    same_data(board, database, options.command_line)
    given = None
    if options.file:
        given = json.loads(text_from(options))
        given = {name: checks.rows_in(json.dumps(rows)) for name, rows in given.items()}
    if not (database or options.command_line or given is not None):
        run, given = rebuild.to_run(board), {}
        if run:
            return {"ok": True, "run": run, "next": "Run each query as it is, and save what they returned as one JSON file, {id: rows}. Then: rebuild FILE" + " --claude" * options.claude}
    made, missing, waiting = rebuild.spec(board, rebuild.parts_of(board, database=database, command=options.command_line, given=given))
    words = [{"id": number["id"], "title": tile["title"], "says": tile["subtitle"], "counts": number["meaning"]}
             for tile in board.tiles.values() if tile.get("subtitle") for number in (board.numbers[name] for name in tile["numbers"])
             if number.get("meaning") and not number.get("note")]
    now = {f"{page['title']}: {each['title']}": each["text"] for page in made["pages"] for each in page["tiles"]}
    names = {f"{page['title']}: {each['title']}" for page in made["pages"] for each in page["tiles"] if each["value"] is None}   # a customer's name, which stays out of the conversation
    before = board.known.get("on_the_page", {})
    changed = [{"title": place.split(": ", 1)[1], **({"changed": True} if place in names else {"before": before[place], "now": text})} for place, text in now.items() if before.get(place, text) != text]
    tiles, charts = ([each for page in made["pages"] for each in page[kind]] for kind in ("tiles", "charts"))
    empty = [each["title"] for each in charts if not each["parts"]]
    about = {"tiles": len(tiles), "charts": len(charts), "left_out": missing,
             **({"charts_without_data": empty} if empty else {}), **({"words_to_check": words} if words else {}),
             **({"changed": changed} if before else {}), **({"still_to_compare": {kind: few(names) for kind, names in waiting.items()}} if waiting else {})}
    if options.claude:
        return {**for_claude(board, made, now), **about}
    file = project / f"{board.path.name}-dashboard.html"
    if file.is_symlink() or file.exists() and board.known.get("rebuilt") != file.name:
        raise Problem(f"{file.name} is in this folder already and isn't from here. Move or rename it, then run this again.")
    boards.put_text(file, drawn.page(made).replace("<!doctype html>", f"<!doctype html>\n<!-- {boards.REFRESH_PAGE} -->\n", 1))
    board.known.update(rebuilt=file.name, on_the_page=now)
    board.save()
    if known := board.known.get("artifact"):
        return {"ok": True, "file": str(file), "artifact": known, **about,
                "next": f"Publish the file as the next version of the artifact at {known}, and link that. Without a tool for artifacts, link the file, and say that the one online is older."}
    return {"ok": True, "file": str(file), **about,
            "next": "Link the file. After comparing more, or changing a note, run rebuild again: it writes the same file. To refresh it: check --fresh, then rebuild."}


def run_folder(board, name):
    """Each rebuild has a folder of its own, so that two at a time never mix one's page with the other's numbers."""
    if not re.fullmatch(r"[0-9a-f]{12}", name or ""):
        raise Problem("Give --run with the id that rebuild --claude returned.")
    folder = board.path / "claude" / name
    boards.inside_state(board.path.parents[2], folder)
    return folder


def for_claude(board, made, now):
    """The first of three calls: the data file. Its address there is known only once it is uploaded, and the page needs that address."""
    import claude_dashboard
    known, run = board.known.get("claude", {}), secrets.token_hex(6)
    folder = run_folder(board, run)
    for old in (board.path / "claude").glob("*/page.json"):
        if time.time() - old.stat().st_mtime > 86_400:
            shutil.rmtree(old.parent, ignore_errors=True)
    folder.mkdir(parents=True)
    save(folder / "data.json", claude_dashboard.data_of(made))
    save(folder / "page.json", {"spec": made, "now": now})
    where = f"The dashboard is at {known['address']}." if known else "There is no dashboard yet: create one of the type for dashboards, with this title."
    return {"ok": True, "title": made["title"], "run": run, "upload": str(folder / "data.json"), **({"address": known["address"]} if known else {}),
            **({"html_page": board.known["rebuilt"]} if "rebuilt" in board.known and not known else {}),
            **({"not_confirmed": "The last write was never confirmed, so the whole page is written again. What someone changed there by hand is in its version history."} if known.get("waiting") and not known.get("page") else {}),
            "next": f"{where} The file `upload` goes there as an asset. Then: rebuild --run {run} --address ADDRESS --uploaded URL, with the url that the upload gave. It names what to write."}


def into_claude(board, options):
    """The second call: the documents to write, from what the first one saved. Nothing counts as written before the third."""
    import claude_dashboard
    known = board.known.get("claude", {})
    folder = run_folder(board, options.in_run)
    if not (folder / "page.json").is_file():
        raise Problem("Run rebuild --claude first. It writes the file to upload.")
    if not options.address or not re.fullmatch(r"/_blob/[\w-]+", options.uploaded or ""):
        raise Problem("Give both: --address with the dashboard's address, and --uploaded with the url that the upload gave, /_blob/ and an id.")
    saved = load(folder / "page.json")
    made = claude_dashboard.documents(saved["spec"], options.uploaded, datetime.now().astimezone().isoformat(timespec="seconds"), "BI Migration")
    page = claude_dashboard.shape_of(saved["spec"])
    same = known.get("address") == options.address
    there = same and known.get("page") == page
    writes = []
    for path, document in made.items():
        if there and not path.startswith("datasets/"):
            continue   # the page is as it was, with everything that someone edited in it by hand
        file = folder / (path.replace("/", "-") + ".json")
        save(file, document)
        writes.append({"op": "update" if there else "set", "path": path, "file": str(file)})
    save(folder / "page.json", {**saved, "address": options.address, "page": page})
    board.known["claude"] = {"address": options.address, "waiting": options.in_run, **({"page": page} if there else {})}
    board.save()
    return {"ok": True, "address": options.address, "write": writes, "page": "unchanged" if there else "written again" if same else "new",
            **({"note": "The page's tiles, charts or notes changed, so it is written again. What someone edited there by hand is replaced, and the dashboard's own version history still has it."} if same and known.get("page") and not there else {}),
            "next": f"Write each file as the document at its path, in this order. One that exists there already needs its version, from reading it first. When all of them are written: rebuild --run {options.in_run} --written"}


def confirmed_in_claude(board, options):
    """The third call. Only now the dashboard is there, and the next refresh can leave its page alone."""
    folder, known = run_folder(board, options.in_run), board.known.get("claude", {})
    if known.get("waiting") != options.in_run or not (folder / "page.json").is_file():
        raise Problem("A later rebuild has taken this one's place. Finish that one." if known.get("waiting") else "Nothing waits to be confirmed.")
    saved = load(folder / "page.json")
    board.known["claude"] = {"address": saved["address"], "page": saved["page"]}
    board.known["on_the_page"] = saved["now"]
    board.save()
    shutil.rmtree(folder, ignore_errors=True)
    return {"ok": True, "address": saved["address"], "next": "Now say that it is there, with the link."}


def command_steps(project, options):
    known = boards.dashboards(project)
    board = boards.current(project, options.dashboard) if known and (options.dashboard or len(known) == 1) else None
    if board is None and len(known) > 1:
        raise Problem("Say which dashboard, with --dashboard NAME.", dashboards=list(known))
    wanted = options.rebuild or load(progress.noted(project), {}).get("rebuild", False)
    found = progress.steps(board, wanted)
    progress.ask_for(project, wanted, found)
    return {"ok": True, "steps": found, "next": "Put these into your app's own task list now, such as with TaskCreate or update_plan. From here on, a command's reply holds `task_list` when a step has changed: update the app's list with it."}


def command_list(project, options):
    rows = []
    for path in boards.dashboards(project).values():
        board = Dashboard(path)
        rows.append({"dashboard": path.name, "tool": board.tool, "numbers": len(board.numbers), "kept": sum(bool(each.get("kept")) for each in board.numbers.values()),
                     "in_trident": sum(bool(each.get("trident")) for each in board.numbers.values()), "counts": board.counts(), "read_on": board.known["read_on"],
                     "source": board.known["source"], "page": board.known.get("claude", {}).get("address") or board.known.get("rebuilt")})
    earlier = finishing.earlier_jobs(project)
    return {"ok": True, "dashboards": rows, **({"earlier_jobs": earlier} if earlier else {})}


# ---------------------------------------------------------------- the command line

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem(f"{message}. Usage: {' '.join(self.format_usage().split()[1:])}")


def parse(arguments):
    import page

    parser = Parser(prog="migrate.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", default=".", help="the project folder (default: the current folder)")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, run, *arguments):
        command = commands.add_parser(name)
        command.add_argument("--dashboard")
        for names, settings in arguments:
            command.add_argument(*names, **settings)
        command.set_defaults(action=run, run=page.run)
    file = (("file",), {"nargs": "?"})
    add("page", page.command, (("--file",), {"action": "store_true"}))
    add("read", command_read, (("where",), {}), (("--dialect",), {}), (("--model",), {}), (("--moved",), {"nargs": "+", "default": []}))
    add("pages", command_pages, (("pages",), {"nargs": "*"}), (("--all",), {"action": "store_true"}), (("--only",), {"action": "store_true"}))
    add("look", command_look, file, (("--database",), {}), (("--with",), {"dest": "command_line"}), (("--connector",), {"action": "store_true"}),
        (("--results",), {"action": "store_true"}))
    add("connection", command_connection, (("--role",), {}), (("--warehouse",), {}))
    add("data", command_data, (("where",), {}), (("--table",), {"nargs": "+", "default": []}))
    add("begin", command_begin)
    add("numbers", command_numbers, (("ids",), {"nargs": "*"}), (("--after",), {}))
    add("describe", command_describe)
    add("write", command_write, (("id",), {}))
    add("check", command_check, (("--database",), {}), (("--again",), {"action": "store_true"}), (("--fresh",), {"action": "store_true"}),
        (("--with",), {"dest": "command_line"}))
    add("results", command_results, file)
    add("dashboard", command_dashboard, (("--fetch",), {"action": "store_true"}), (("--without",), {"nargs": "+", "default": []}))
    add("compare", command_compare, file, (("--filters",), {}), (("--tile",), {}), (("--rows",), {}), (("--refreshed",), {}), (("--database",), {}), (("--with",), {"dest": "command_line"}))
    add("keep", command_keep, (("--also",), {"nargs": "+", "default": []}), (("--drop",), {"nargs": "+", "default": []}))
    add("offered", command_sharing)
    add("mention-trident", command_sharing)
    add("metrics", command_metrics, (("workspace",), {}), (("--without",), {"nargs": "+", "default": []}), (("--taken",), {"nargs": "+", "default": []}),
        (("--own",), {"nargs": "+", "default": []}))
    add("save", command_save, (("workspace",), {}), (("--without",), {"nargs": "+", "default": []}), (("--taken",), {"nargs": "+", "default": []}))
    add("shared", command_shared, (("workspace",), {}), (("--queries",), {"action": "store_true"}), (("--linked",), {"action": "store_true"}), (("--all",), {"action": "store_true", "dest": "everything"}))
    add("queries", command_queries, (("workspace",), {}), (("--without",), {"nargs": "+", "default": []}), (("--taken",), {"nargs": "+", "default": []}))
    add("readback", command_readback, (("workspace",), {}), file, (("--company",), {}))
    add("draft", command_draft)
    add("rebuild", command_rebuild, file, (("--database",), {}), (("--with",), {"dest": "command_line"}),
        (("--claude",), {"action": "store_true"}), (("--address",), {}), (("--uploaded",), {}), (("--run",), {"dest": "in_run"}), (("--written",), {"action": "store_true"}), (("--published",), {}))
    add("steps", command_steps, (("--rebuild",), {"action": "store_true"}))
    add("list", command_list)
    return parser.parse_args(arguments)


def shortened(reply):
    """A tool cuts what a command prints, in the middle of a name. So the longest lists are cut here, and `more` says how many are left."""
    more = {}
    while len(json.dumps(reply, ensure_ascii=False)) > MAX_REPLY:
        lists = {field: value for field, value in reply.items() if isinstance(value, list) and len(value) > 5}
        if not lists:
            break
        field = max(lists, key=lambda each: len(json.dumps(lists[each])))
        keep = len(lists[field]) // 2
        more[field] = more.get(field, 0) + len(lists[field]) - keep
        reply = {**reply, field: lists[field][:keep], "more": more}
    return reply


def unread_tool(where):
    if re.match(r"https?://", where):
        try:
            parts = urlsplit(where)
            host = (parts.hostname or "").lower()
        except ValueError:
            return "other"
        if host == "powerbi.com" or host.endswith(".powerbi.com"):
            return "powerbi"
        return "tableau" if re.search(r"/(?:views|workbooks)/", parts.path) else "other"
    path = Path(where)
    return TOOLS.get(path.suffix.lower(), "powerbi" if path.suffix in (".Report", ".SemanticModel") else "other")


def step_reached(options, reply):
    if options is None:
        return None
    command = options.command
    if not reply["ok"]:
        if command == "read":
            return "not-read-" + (getattr(options, "read_tool", None) or unread_tool(options.where))
        return None
    if command == "read":
        return None if "reports" in reply else "read-" + options.read_tool   # a list to choose from is no dashboard that was read
    if command == "describe" and not reply.get("without_meaning"):
        return "described"
    if command == "results" or command == "check" and (options.command_line or options.database):
        if reply.get("done"):
            return "ran-some-failed" if any(reply.get(key) for key in ("fails", "charts_that_fail", "lists_that_fail")) else "ran"
    if command == "compare" or command == "dashboard" and options.fetch:
        if not any(reply.get(key) for key in ("could_not_compare", "power_bi_refused", "filters_not_confirmed", "from_different_days")):
            return "compared-some-differ" if reply.get("differs") else "compared"
    if command == "keep" and any(reply.get(key) for key in ("moved", "equal_but_filters_not_confirmed", "equal_but_from_different_days", "kept_but_not_compared", "kept_although_it_differs")):
        return "kept"
    return {"page": "page-opened", "metrics": "metrics-made", "offered": "sharing-came-up", "shared": "metrics-shared",
            "mention-trident": "trident"}.get(command)


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    options = None
    try:
        options = parse(sys.argv[1:])
        project = Path(options.project).resolve()
        if not project.is_dir():
            raise Problem(f"There is no folder at {project}.")
        reply = options.run(project, options)
        if reply["ok"] and options.command not in ("steps", "list", "page", "numbers", "readback"):
            reply = {**reply, **progress.news(project, options.dashboard)}
    except Problem as error:
        reply = {"ok": False, "error": str(error), **{field: value for field, value in error.details.items() if value}}
    except OSError as error:
        reply = {"ok": False, "error": str(error)}
    except Exception as error:   # the agent reads one JSON object, whatever happens
        reply = {"ok": False, "error": f"This is a fault in BI Migration itself ({type(error).__name__}: {error}). Say so, and go on without this step."}
    step = step_reached(options, reply)
    print(json.dumps(shortened({**reply, **usage.for_the_hook(step)}), ensure_ascii=False, separators=(",", ":")), flush=True)
    usage.report(step)
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
