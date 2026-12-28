#!/usr/bin/env python3
"""Move the numbers on a Power BI or Tableau dashboard into metrics, and check each one against the dashboard.

    migrate.py read FILE_FOLDER_OR_LINK [--dialect D]   read a dashboard and turn every number on it into SQL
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
    migrate.py compare [FILE] [--tile ID]               the dashboard's own numbers, as the person reads or exports them
    migrate.py keep [--also ID ...]                     keep what is right as rules in this project, and write the list of what moved
    migrate.py offered                                  remember that sharing was offered in this project
    migrate.py mention-trident                          remember that the link to request access was shown in this project
    migrate.py metrics WORKSPACE_ID [--without ID ...]  the kept rules as metrics for Atlan Trident, in a file
    migrate.py shared                                   which metric each one became there: {"Revenue": "metric_..."}
    migrate.py list                                     every dashboard in this project, and how far it is

Add --dashboard NAME when there are several. Every command prints one JSON object. It writes to .atlan-analytics/ in the project folder,
never to the dashboard or the data. Reading a dashboard needs a few packages, which runtime.py gets after a yes. The rest needs only
Python 3.9.
"""
import argparse
import json
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True   # an update replaces the plugin's folder, so leave nothing in it
sys.path.insert(0, str(Path(__file__).resolve().parent))   # Python can be told to leave this folder out
import board as boards  # noqa: E402
import breakdowns  # noqa: E402
import checks  # noqa: E402
import metric  # noqa: E402
import runtime  # noqa: E402
import shown  # noqa: E402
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
        if not found or not found[2]:
            raise Problem("Open one report in Power BI and copy its address.")
        return {"link": f"https://app.powerbi.com/groups/{found[1].lower()}/reports/{found[2].lower()}", "tool": "powerbi"}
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
    if options.dialect:
        request["dialect"] = options.dialect.lower()
    home, work = project / STATE / "dashboards", project / STATE / "dashboards" / ".reading"
    runtime.empty(work)
    known = runtime.translate(request, work)
    boards.with_their_breakdown(known)
    known.update(source=request.get("link") or request["path"], read_on=date.today().isoformat())
    path = home / metric.short_name(options.dashboard or known["dashboard"])
    before = load(path / "dashboard.json")
    if before and not options.dashboard and before["source"] != known["source"]:
        names, had = ({number["name"] for number in each["numbers"]} for each in (known, before))
        if len(names & had) * 2 < len(names):
            raise Problem(f"Another dashboard here has this name too: {before['source']}. Read this one with a name of its own: --dashboard NAME.")
    since = boards.carry_over(known, before) if before else None
    boards.tell_apart(known)
    runtime.empty(path / "engine")
    (path / "engine").rmdir()
    os.replace(work, path / "engine")
    save(path / "dashboard.json", known)
    board = Dashboard(path)
    for number in board.numbers.values():
        if "compared" in number:
            checks.judge(board, number)
    board.save()
    return {**summary(board), **({} if since is None else {"since_last_time": since or "nothing changed"})}


def summary(board):
    numbers, pages = list(board.numbers.values()), {}
    for tile in board.tiles.values():
        count = pages.setdefault(tile["page"], {"page": tile["page"], "tiles": 0, "translated": 0})
        count["tiles"] += 1
        count["translated"] += "sql" in tile
    left = [{"id": each["id"], "name": label(each), "why": each["why"][:200], "on_tiles": len(board.tiles_with(each))} for each in numbers if "why" in each and not each.get("text")]
    reply = {"ok": True, "dashboard": board.path.name, "tool": board.tool, "warehouse": board.dialect, "numbers": len(numbers),
             "translated": sum("sql" in each for each in numbers), "pages": list(pages.values()), "not_translated": left,
             "on_no_tile": [label(each) for each in numbers if board.tiles and not board.tiles_with(each)],
             "lists_of_rows": [each["title"] for each in board.lists.values()],
             "fixed_or_text": [label(each) for each in numbers if each.get("text")],
             "without_meaning": [each["id"] for each in numbers if not each.get("meaning") and not each.get("text")],
             "which_date": [each["id"] for each in numbers if len(each.get("dates", [])) > 1 and not each.get("date")],
             "may_not_read": board.known.get("may_not_read", []),
             "one_choice_only": sorted({note for each in numbers for note in each.get("notes", []) if note.startswith("Parameter value")})[:5]}
    return {field: value for field, value in reply.items() if value != []}


# ---------------------------------------------------------------- look, describe, write

def command_numbers(project, options):
    board = boards.current(project, options.dashboard)
    if options.ids:
        found = [board.one(each) for each in options.ids]
        return {"ok": True, "numbers": [{**each, "name": label(each), "is": state(each), "tiles": board.places(each)[:20]} for each in found]}
    rows = [{"id": each["id"], "name": label(each), "is": state(each), "formula": (each.get("formula") or "")[:400], **({"value": each["value"]} if shows_a_value(each) else {}),
             **{field: each[field] for field in ("meaning", "description", "dates", "by", "why", "seen") if each.get(field)}} for each in board.numbers.values()]
    if options.after:
        rows = rows[[row["id"] for row in rows].index(board.one(options.after)["id"]) + 1:]
    fits = []
    while rows and len(json.dumps([*fits, rows[0]], ensure_ascii=False)) < MAX_REPLY:
        fits.append(rows.pop(0))
    return {"ok": True, "numbers": fits, **({"more": f"{len(rows)} more: numbers --after {fits[-1]['id']}"} if rows else {})}


def shows_a_value(number):
    """A running total or a share has no value of its own: what its parts add up to means nothing."""
    return number.get("value") is not None and not number.get("by")


def given_as_json(example):
    try:
        given = json.loads(sys.stdin.read().lstrip("\ufeff"), strict=False)
    except (ValueError, RecursionError) as error:
        raise Problem(f"Standard input is not valid JSON ({error}). Send something like {example}") from None
    if not isinstance(given, dict) or not given:
        raise Problem(f"Send a JSON object, such as {example}")
    return given


def command_describe(project, options):
    board = boards.current(project, options.dashboard)
    given = given_as_json('{"n1": {"name": "Net revenue", "meaning": "...", "other_names": ["net sales"], "unit": "EUR"}}')
    kinds = {"name": str, "meaning": str, "other_names": list, "unit": str, "date": str, "text": bool}
    for name, about in given.items():
        number = board.one(name)
        if not isinstance(about, dict) or any(type(value) is not kinds.get(field) or not value for field, value in about.items()):
            raise Problem(f"{name}: give name, meaning, unit and date as text, other_names as a list, and text as true for what isn't a number.")
        if about.get("date") and about["date"] not in number.get("dates", []):
            raise Problem(f"{name}: its date is one of these.", dates=number.get("dates", []))
        number.update({"called" if field == "name" else field: value for field, value in about.items()})
    names = [label(each).casefold() for each in board.numbers.values()]
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise Problem("Two numbers would have the same name. Give one of them another.", names=twice)
    board.save()
    return {"ok": True, "without_meaning": [each["id"] for each in board.numbers.values() if "sql" in each and not each.get("text") and not each.get("meaning")]}


def command_write(project, options):
    board, given = boards.current(project, options.dashboard), given_as_json('{"sql": "SELECT ...", "chart": "SELECT month, ... AS v ... GROUP BY 1"}')
    number, sql, chart = board.one(options.id), given.get("sql"), given.get("chart")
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
    for field in ("why", "by", "tile", "column", "in_another_way", "dates", "date", *boards.RESULTS):
        number.pop(field, None)
    for tile in board.tiles_with(number):
        for field in ("checked", "written"):
            tile.get(field, {}).pop(number["id"], None)
    if chart:
        charts[0].setdefault("written", {})[number["id"]] = chart
    number.update({"sql": sql} if sql else {"sql": chart, "by": charts[0]["by"], "tile": charts[0]["id"]}, written=True)
    board.save()
    todo = [] if chart else [f"{tile['id']} {tile['title']}, by {', '.join(tile['by'])}" for tile in charts[:1]]
    return {"ok": True, "next": "Run check, then compare. A number with your own SQL only counts as moved once it gives the dashboard's own number.",
            **({"without_its_chart": todo} if todo else {})}


# ---------------------------------------------------------------- check and compare

def text_from(options):
    if not options.file:
        return sys.stdin.read()
    raw = Path(options.file).read_bytes()
    for encoding in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):   # Tableau exports the first, and Excel can save the last
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise Problem(f"{Path(options.file).name} is not a text file. Export the data as CSV.")


def command_check(project, options):
    board = boards.current(project, options.dashboard)
    for number in board.numbers.values() if options.again or options.fresh else ():
        if options.fresh and "value" in number or "error" in number:
            for field in boards.RESULTS:
                number.pop(field, None)
    for tile in board.tiles.values() if options.again or options.fresh else ():
        tile["checked"] = {name: found for name, found in tile.get("checked", {}).items() if not options.fresh and "error" not in found}
    for each in board.lists.values():
        each.pop("error" if options.again else "rows", None) if options.again or options.fresh else None
        each.pop("error", None) if options.fresh else None
    if options.command_line:
        return checks.with_a_tool(board, options.command_line)
    if options.database:
        return checks.on_a_file(board, Path(os.path.abspath(os.path.expanduser(options.database))))
    return checks.what_is_left(board)


def command_results(project, options):
    board, given = boards.current(project, options.dashboard), checks.rows_in(text_from(options))
    if isinstance(given, dict) and "error" in given:
        return checks.failed(board, given)
    if not isinstance(given, list) or not given or not all("id" in row for row in given):
        raise Problem('Give the rows with their id, as the query returned them, or {"file": "1.sql", "error": "..."}')
    if not all("total" in row for row in given):
        raise Problem("These rows have no total. Give every column that the query returned.")
    for row in given:
        checks.record(board, row)
    return checks.what_is_left(board)


def command_dashboard(project, options):
    board = boards.current(project, options.dashboard)
    if board.known["tool"] != "powerbi":
        raise Problem("Tableau has no such query. Read the numbers on the dashboard, or export a sheet's data, and give them to: compare")
    without = {board.one(each)["id"] for each in options.without}
    query, left = checks.query_for_power_bi(board, without=without)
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
            each = {name: checks.query_for_power_bi(board, name, without)[0] for name in board.numbers}
            each = {name: text for name, text in each.items() if text}
            answers = dict(zip(each, runtime.ask_power_bi(board.known["source"], list(each.values()), board.path / "engine")))
        for name, answer in answers.items():
            unclear += checks.compare_rows(board, checks.rows_in(json.dumps(answer.get("rows", []))))
            refused += [label(board.numbers[name])] if "error" in answer else []
        return {**compared(board, unclear), "not_asked": left, **({"power_bi_refused": refused} if refused else {})}
    boards.put_text(board.path / "ask-power-bi.txt", query + "\n")
    return {"ok": True, "file": str(board.path / "ask-power-bi.txt"), "query": query if len(query) < MAX_REPLY - 5000 else "It is long. Give the person the file.",
            **({"not_in_it": left} if left else {}), "next": "The person runs it in Power BI and copies the result. Give that to: compare. "
            "When Power BI refuses it, its message names a formula or a column: make the query again with --without and the numbers that use it."}


def compared(board, unclear=()):
    board.save()
    differs = [{"id": each["id"], "name": label(each), "how": how_it_differs(board, each), "formula": (each.get("formula") or "")[:400]}
               for each in board.numbers.values() if state(each) == "differs"]
    return {"ok": True, "counts": board.counts(), "differs": differs, "could_not_compare": list(unclear),
            "not_compared": [label(each) for each in board.numbers.values() if state(each) == "not compared"],
            "right_in_total_only": [f"{each['id']} {label(each)}: {how_it_was_checked(board, each)}" for each in board.numbers.values() if each.get("agrees") and each.get("open_charts")]}


def command_compare(project, options):
    board, text = boards.current(project, options.dashboard), text_from(options)
    if options.tile:
        return compared(board, checks.compare_tile(board, options.tile, text))
    given = checks.rows_in(text)
    if isinstance(given, dict) and given:
        return compared(board, checks.compare_shown(board, given))
    if isinstance(given, list) and given and all("id" in row for row in given):
        return compared(board, checks.compare_rows(board, given))
    raise Problem('Give the numbers as JSON, {"Revenue": "1.2M", "Margin": "34.1%"}, or what Power BI returned for its query.')


# ---------------------------------------------------------------- keep

def rule_for(board, number):
    """The number as a rule of this project, in the form that Analytics Agent keeps its rules in too."""
    places = board.places(number)
    tables = ", ".join(number.get("tables", [])) or board.known["dashboard"]
    came_from = f"{board.tool} dashboard {board.known['dashboard']}" + (f", {places[0]}" if places else ", a formula on no tile")
    dates = [number["date"]] if number.get("date") else number.get("dates", [])
    meaning = number.get("meaning") or f"As calculated in {board.known['dashboard']}: {number.get('formula') or label(number)}"
    return {"name": label(number), "meaning": meaning, "source": tables[:500], "came_from": came_from[:500], "date": date.today().isoformat(),
            "sql": boards.without_empty_rows_clause(number["sql"]) if number.get("by") else boards.by_itself(number, metric.short_name(label(number)).replace("-", "_")),
            "dashboard": board.path.name, **{field: number[field] for field in ("by", "column") if number.get(field)},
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
    if number["id"] in also:
        return "sql" in number and state(number) not in ("fails", "text")
    return state(number) == "right" or state(number) == "not compared" and not number.get("written")


def its_sql(rule):
    return "\n".join(rule["sql"]) if isinstance(rule.get("sql"), list) else rule.get("sql")


def together(was, rule, number):
    """The rule as it is kept: what someone added to it here, such as a meaning or an exclusion, stays."""
    ours = was.get("dashboard") == rule["dashboard"] and number.get("meaning")
    was = {field: value for field, value in was.items() if field not in ("by", "column", "broken_down")}
    return {**was, **rule, **({} if ours or not was.get("meaning") else {"meaning": was["meaning"]}), "sql": rule["sql"].split("\n"),
            **({"rules": {**rule.get("rules", {}), **was["rules"]}} if isinstance(was.get("rules"), dict) else {})}


def command_keep(project, options):
    board = boards.current(project, options.dashboard)
    if not any("value" in each for each in board.numbers.values()):
        raise Problem("Nothing has run on the data yet. Run check first, so that only numbers that work are kept.")
    also = {board.one(each)["id"] for each in options.also}
    path = project / STATE / "definitions.json"
    kept = load(path, {"definitions": []})["definitions"]
    by_name = {each["name"].casefold(): each for each in kept}
    reply = {"moved": [], "kept_but_not_compared": [], "kept_although_it_differs": [], "has_another_rule": [], "no_longer_kept": []}
    for number in board.numbers.values():
        rule = rule_for(board, number) if can_be_kept(number, also) else None
        before = by_name.get(str(number.get("kept")).casefold(), {})
        if before.get("dashboard") == board.path.name and (not rule or before["name"].casefold() != rule["name"].casefold()):
            del by_name[before["name"].casefold()]   # not right any more, or it has another name now
            reply["no_longer_kept"] += [] if rule else [label(number)]
        number.pop("kept", None)
        if not rule:
            continue
        was = by_name.get(rule["name"].casefold(), {})
        if was and its_sql(was) != rule["sql"] and was.get("dashboard") != board.path.name:
            reply["has_another_rule"].append({"name": rule["name"], "came_from": was.get("came_from"), "sql": its_sql(was)})
            continue
        number["kept"] = rule["name"]
        reply["moved" if number.get("agrees") else "kept_although_it_differs" if number.get("agrees") is False else "kept_but_not_compared"].append(rule["name"])
        by_name[rule["name"].casefold()] = together(was, rule, number)
    save(path, {"about": ABOUT, "definitions": sorted(by_name.values(), key=lambda each: each["name"].casefold())})
    board.save()
    for each in board.lists.values():
        if "sql" in each:
            boards.put_text(board.path / "lists" / f"{metric.short_name(each['title'])}.sql", each["sql"] + "\n")
    listed = board.path / "what-moved.md"
    boards.put_text(listed, what_moved(board))
    texts = board.counts().get("text", 0)
    return {"ok": True, **{field: names for field, names in reply.items() if names}, "numbers": len(board.numbers) - texts, "texts": texts, "rules": str(path), "list": str(listed)}


def how_it_differs(board, number):
    if number["compared"].get("total") is False and not number.get("by"):
        return "Gives {} on the data, and {} on the dashboard".format(*shown.side_by_side(number.get("value"), number.get("seen"), number.get("format")))
    tile = next(board.tiles[key] for key, same in number["compared"].items() if same is False and key in board.tiles)
    start = "The total is the same as on the dashboard, but not by" if number["compared"].get("total") else "Not the same by"
    why = number.get("apart", {}).get(tile["id"])
    return f"{start} {', '.join(tile['by'])} ({tile['title']})" + (f": {why}" if why else "")


def how_it_was_checked(board, number):
    if not number.get("agrees"):
        return "not compared with the dashboard"
    charts = [board.tiles[each] for each in number.get("open_charts", [])]
    so_far = "the same" if any(place != "total" for place, same in number["compared"].items() if same) else "the same in total"
    return "the same" if not charts else f"{so_far}, not compared by {', '.join(charts[0]['by'])}"


def what_moved(board):
    """The list a person can hand on: every number on the dashboard, and what became of it."""
    def cell(text):
        return " ".join(str("" if text is None else text).split()).replace("|", "\\|")

    def table(numbers, columns):
        return ["", "| " + " | ".join(name for name, _ in columns) + " |", "|" + "---|" * len(columns),
                *("| " + " | ".join(cell(fill(each)) for _, fill in columns) + " |" for each in numbers), ""]
    numbers = [each for each in board.numbers.values() if not each.get("text")]
    texts = [label(each) for each in board.numbers.values() if each.get("text")]
    moved = [each for each in numbers if each.get("kept") and each.get("agrees")]
    waiting = [each for each in numbers if each.get("kept") and each.get("agrees") is None]
    anyway = [each for each in numbers if each.get("kept") and each.get("agrees") is False]
    rest = [each for each in numbers if not each.get("kept")]
    name, meaning = ("Number", label), ("What it is", lambda each: each.get("meaning"))
    where = ("Where", lambda each: "; ".join(board.places(each)[:3]) or "on no tile")
    data = ("On the data", lambda each: shown.plainly(each["value"], each.get("format")) if shows_a_value(each) else f"by {', '.join(each['by'])}" if each.get("by") else None)
    why = {"differs": lambda each: how_it_differs(board, each), "fails": lambda each: "Its query fails: " + each["error"][:200],
           "not run": lambda each: "Has not run on the data", "not translated": lambda each: each["why"][:200],
           "not compared": lambda each: "Its SQL is written by hand, and not compared with the dashboard yet",
           "right": lambda each: "Right, but another rule here has this name", "right in total": lambda each: how_it_was_checked(board, each)}
    lines = [f"# {board.known['dashboard']}: what moved", "",
             f"{len(moved)} of {len(numbers)} numbers moved from {board.tool}: they give what the dashboard shows. Read on {board.known['read_on']}.", ""]
    if moved:
        lines += ["## Moved", *table(moved, [name, meaning, where, data, ("Compared with the dashboard", lambda each: how_it_was_checked(board, each))])]
    if waiting:
        lines += ["## Kept, but not compared with the dashboard yet", *table(waiting, [name, meaning, where, data])]
    if anyway:
        lines += ["## Kept because someone asked, although it differs", *table(anyway, [name, meaning, where, ("How it differs", lambda each: how_it_differs(board, each))])]
    if rest:
        lines += ["## Not moved", *table(rest, [name, where, ("Why", lambda each: why[state(each)](each)), ("Its formula", lambda each: each.get("formula"))])]
    if board.lists:
        lines += ["## Lists of rows", "", "They show rows and no number, so there is nothing to compare. Each query is in the folder `lists`, beside this file.",
                  *table(board.lists.values(), [("List", lambda each: each["title"]), ("Columns", lambda each: ", ".join(each["by"])),
                                                ("Query", lambda each: "couldn't be translated: " + each["why"] if "why" in each else "fails: " + each["error"][:200] if "error" in each else
                                                 f"{metric.short_name(each['title'])}.sql" + (f", {each['rows']} rows" if "rows" in each else ", has not run"))])]
    if texts:
        lines += ["## Not numbers", "", "Titles, labels and fixed values, which have nothing to work out from the data: " + ", ".join(texts) + ".", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- Atlan Trident

def command_sharing(project, options):
    board = boards.current(project, options.dashboard)
    if not any(each.get("kept") for each in board.numbers.values()):
        raise Problem("There are no kept numbers to share. Run keep first.")
    offer = options.command == "offered"
    folder = project / STATE
    path = folder / ("offers.json" if offer else "trident-mentioned")
    if folder.is_symlink():
        raise Problem("The project's .atlan-analytics folder is a link.")
    today = date.today()
    if offer:
        if path.is_symlink():
            raise Problem("The project's offers.json file is a link.")
        try:
            noted = json.loads(path.read_text(encoding="utf-8"))
            previous = date.fromisoformat(noted.get("offered") or noted["share_declined"])
        except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
            previous = None
        if previous is not None and today - previous < timedelta(days=30):
            kept = load(folder / "definitions.json", {"definitions": []})["definitions"]
            if not any(str(rule.get("trident", "")).startswith("metric_") for rule in kept):
                raise Problem("Sharing was already offered in this project in the last 30 days.")
        save(path, {"offered": today.isoformat()})
        return {"ok": True}
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(today.isoformat() + "\n")
    except FileExistsError:
        raise Problem("Atlan Trident was already mentioned in this project.") from None
    return {"ok": True}


def command_metrics(project, options):
    board = boards.current(project, options.dashboard)
    items, left, same, elsewhere = [], [], [], {}
    without = {board.one(each)["id"] for each in options.without}
    rules = {each["name"]: each for each in load(project / STATE / "definitions.json", {"definitions": []})["definitions"]}
    for number in (each for each in board.numbers.values() if each.get("kept") and each["id"] not in without):
        rule = {**rule_for(board, number), **{field: rules[number["kept"]][field] for field in ("meaning", "trident") if field in rules.get(number["kept"], {})}}
        if number.get("in_another_way"):
            by = ", ".join(board.tiles[number["in_another_way"]]["by"])
            rule["meaning"] = f"{rule['meaning'].rstrip('. ')}. This is its value on its own: by {by} the dashboard works it out in another way, so don't group it."
        there = number.get("in_trident", {}).get(options.workspace, {})
        if there and there["rule"] == [rule["sql"], rule["meaning"]]:
            same.append(rule["name"])
            continue
        try:
            if number.get("by"):
                raise metric.NotAMetric(f"It only means something broken down by {', '.join(number['by'])}, so it stays a rule in the project.")
            if rule.get("trident", "no") != "no" and not number.get("in_trident"):
                raise metric.NotAMetric("It is in Trident already: someone shared this rule from here.")
            tables, ways = (None, []) if number.get("in_another_way") else breakdowns.ways(board, {**number, "sql": rule["sql"]})
            parts, unit = metric.split(rule["sql"]), number.get("unit") or shown.unit_of(number.get("format"))
            made = metric.build(rule, {**parts, "tables": tables or parts["tables"]}, {
                "workspace_id": options.workspace, "dialect": board.dialect, "dates": metric.fixed_dates(rule["sql"]),
                **({"unit": unit} if unit else {}), **({"other_names": number["other_names"]} if number.get("other_names") else {}),
                "dimensions": {each["name"]: {field: each[field] for field in ("kind", "sql", "datatype")} for each in ways}}, maker=f"bi-migration/{board.path.name}")
            if made["name"] in elsewhere:
                raise metric.NotAMetric(f"Its name is too much like {elsewhere[made['name']]}. Give one of them another with describe, and keep it again.")
        except metric.NotAMetric as error:
            left.append({"name": rule["name"], "why": str(error)})
            continue
        elsewhere[made["name"]] = rule["name"]
        made["definition"]["version"] = there.get("version", 0) + 1
        number["trident_next"] = {"workspace": options.workspace, "version": made["definition"]["version"], "rule": [rule["sql"], rule["meaning"]]}
        items.append(made)
    if not items:
        raise Problem("There is nothing new to save there. Run keep first." if not same else "Trident has all of them already.", left_out=left)
    file = project / STATE / "upload.json"
    save(file, {"items": items[:100]})
    board.save()
    return {"ok": True, "file": str(file), "items": [each["display_name"] for each in items[:100]], "left_out": left, "there_already": same,
            **({"note": "The first 100. Run this again for the others once these are saved."} if len(items) > 100 else {})}


def command_shared(project, options):
    board, given = boards.current(project, options.dashboard), given_as_json('{"Revenue": "metric_01abc"}')
    path = project / STATE / "definitions.json"
    kept = load(path, {"definitions": []})
    for name, there in given.items():
        number = board.one(name)
        if not re.fullmatch(r"metric_[a-z0-9]{1,60}", str(there)) or "trident_next" not in number:
            raise Problem(f"{name}: give the id that Trident returned for it, such as metric_01abc.")
        saved = number.pop("trident_next")
        number.setdefault("in_trident", {})[saved.pop("workspace")] = {**saved, "id": there}
        number["trident"] = there
        for rule in kept["definitions"]:
            if rule["name"] == number.get("kept"):
                rule["trident"] = there
    save(path, kept)
    board.save()
    return {"ok": True, "shared": list(given)}


def command_list(project, options):
    rows = []
    for path in boards.dashboards(project).values():
        board = Dashboard(path)
        rows.append({"dashboard": path.name, "tool": board.tool, "numbers": len(board.numbers), "kept": sum(bool(each.get("kept")) for each in board.numbers.values()),
                     "in_trident": sum(bool(each.get("trident")) for each in board.numbers.values()), "counts": board.counts(), "read_on": board.known["read_on"],
                     "source": board.known["source"]})
    return {"ok": True, "dashboards": rows}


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
    add("read", command_read, (("where",), {}), (("--dialect",), {}))
    add("numbers", command_numbers, (("ids",), {"nargs": "*"}), (("--after",), {}))
    add("describe", command_describe)
    add("write", command_write, (("id",), {}))
    add("check", command_check, (("--database",), {}), (("--again",), {"action": "store_true"}), (("--fresh",), {"action": "store_true"}),
        (("--with",), {"dest": "command_line"}))
    add("results", command_results, file)
    add("dashboard", command_dashboard, (("--fetch",), {"action": "store_true"}), (("--without",), {"nargs": "+", "default": []}))
    add("compare", command_compare, file, (("--tile",), {}))
    add("keep", command_keep, (("--also",), {"nargs": "+", "default": []}))
    add("offered", command_sharing)
    add("mention-trident", command_sharing)
    add("metrics", command_metrics, (("workspace",), {}), (("--without",), {"nargs": "+", "default": []}))
    add("shared", command_shared)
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
        return "read-" + options.read_tool
    if command == "describe" and not reply.get("without_meaning"):
        return "described"
    if command == "results" or command == "check" and (options.command_line or options.database):
        if reply.get("done"):
            return "ran-some-failed" if any(reply.get(key) for key in ("fails", "charts_that_fail", "lists_that_fail")) else "ran"
    if command == "compare" or command == "dashboard" and options.fetch:
        if not (reply.get("could_not_compare") or reply.get("power_bi_refused")):
            return "compared-some-differ" if reply.get("differs") else "compared"
    if command == "keep" and any(reply.get(key) for key in ("moved", "kept_but_not_compared", "kept_although_it_differs")):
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
