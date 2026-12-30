"""Before a dashboard moves: which of its pages matter, what on them can't be moved, and whether its tables and fixed values are as the dashboard has them."""
import re
import unicodedata

import metric
from board import RESULTS, Problem, label
from migration_report import refusal_sentence

MOST_VALUES = 200   # a longer list of values isn't one that someone typed into a filter
SAID = 10


# ---------------------------------------------------------------- pages

def plain(name):
    """A page's name as people type it: case, quotes and runs of spaces, _ and - make no difference."""
    text = unicodedata.normalize("NFKC", str(name or "")).strip().strip("\"'`").strip()
    return re.sub(r"[\s_\-]+", " ", text).casefold()


def links_in(facts):
    """The pages that each page's tiles open, as their tooltip or with a drillthrough button."""
    links = {}
    for unit in facts.get("usage") or []:
        for target in unit.get("links") or []:
            here = links.setdefault(str(unit.get("container") or ""), [])
            if target not in here:
                here.append(target)
    return links


def in_order(rows):
    return sorted(rows, key=lambda each: int(re.sub(r"\D", "", each["id"]) or 0))


def whole(known):
    """The dashboard with every page again. What was found out about a page that was left out is still there."""
    aside = known.pop("set_aside", {})
    known.pop("pages_chosen", None)
    known.pop("only_these", None)
    for field, rows in aside.items():
        known[field] = in_order([*known.get(field, []), *rows])
    return known


def pages_of(known):
    return list(dict.fromkeys(each["page"] for each in [*known["tiles"], *known.get("lists", [])]))


def choose(known, wanted, only=False):
    """Keep the pages that were asked for and, without `only`, those that they open. Set the others aside. Returns what came along and what is left out."""
    whole(known)
    pages = pages_of(known)
    called = {plain(page): page for page in pages}
    missing = [name for name in wanted if plain(name) not in called]
    if missing:
        raise Problem("There is no page with that name.", no_such_page=missing, pages=pages)
    chosen = list(dict.fromkeys(called[plain(name)] for name in wanted))
    kept, along = list(chosen), []
    for page in () if only else kept:   # it grows while it is read
        for target in known.get("page_links", {}).get(page, []):
            opened = called.get(plain(target))
            if opened and opened not in kept:
                kept.append(opened)
                along.append({"page": opened, "for": page})
    left = [page for page in pages if page not in kept]
    if left:
        aside = {field: [each for each in known.get(field, []) if each["page"] in left] for field in ("tiles", "lists")}
        for field in aside:
            known[field] = [each for each in known.get(field, []) if each["page"] not in left]
        shown = {name for each in known["tiles"] for name in each["numbers"]}
        aside["numbers"] = [each for each in known["numbers"] if each["id"] not in shown]
        known["numbers"] = [each for each in known["numbers"] if each["id"] in shown]
        for number in known["numbers"]:
            with_a_chart_that_stays(number, known["tiles"])
        known.update(set_aside=aside, pages_chosen=chosen, **({"only_these": True} if only else {}))
    return chosen, along, left


def with_a_chart_that_stays(number, tiles):
    """A number that only means something in a chart, such as a running total, takes its query from one. When that chart is left out, from another."""
    if number.get("tile") in (None, *(each["id"] for each in tiles)):
        return
    charts = [each for each in tiles if each["by"] and number["id"] in {**each.get("values", {}), **each.get("written", {})}]
    chart = min(charts, key=lambda each: (each["by"] != number.get("by"), len(each["numbers"])), default=None)
    if not chart:
        return
    sql = chart.get("written", {}).get(number["id"]) or chart["sql"]
    if (sql, chart["by"]) != (number.get("sql"), number.get("by")):
        for field in (*RESULTS, "column"):
            number.pop(field, None)
    facts = chart.get("checked", {}).get(number["id"], {})
    number.update(tile=chart["id"], sql=sql, by=chart["by"], **{field: chart[field] for field in ("notes", "tables") if field in chart})
    if len(chart.get("values", {})) > 1 and number["id"] in chart["values"]:
        number["column"] = chart["values"][number["id"]]
    if "value" not in number and "total" in facts:
        number["value"] = facts["total"]


def choose_as_before(known, before):
    """The same pages when the dashboard is read again, as far as they are still there."""
    there = {plain(page) for page in pages_of(known)}
    still = [page for page in before.get("pages_chosen", []) if plain(page) in there]
    if still:
        choose(known, still, before.get("only_these", False))


def list_pages(known):
    rows = []
    links = known.get("page_links", {})
    tiles = in_order([*known["tiles"], *known.get("set_aside", {}).get("tiles", [])])
    for page in dict.fromkeys(each["page"] for each in tiles):
        here = [each for each in tiles if each["page"] == page]
        rows.append({"page": page, "tiles": len(here), "can_move": sum("sql" in each for each in here), **({"opens": links[page]} if links.get(page) else {})})
    return rows


# ---------------------------------------------------------------- what can be moved

def stay_out(board):
    found = []
    for tile in board.tiles.values():
        if "sql" not in tile and not all(board.numbers[name].get("text") for name in tile["numbers"]):
            why = next((each["why"] for each in (tile, *(board.numbers[name] for name in tile["numbers"])) if each.get("why")), "")
            found.append({"page": tile["page"], "tile": tile["title"], "why": refusal_sentence(why) or why[:200]})
    return found


def tables_of(board):
    """Each table that the queries read, and the tiles that need it."""
    tables = {}
    for tile in board.tiles.values():
        for name in tile.get("tables", []) if "sql" in tile else ():
            tables.setdefault(name, []).append(tile["id"])
    return tables


def fixed_values(board):
    """The texts that a filter on the dashboard names, and where the number's own query reads that column. A date or a number is no list that goes out of date."""
    kinds = {(each.get("called"), column): kind for each in board.known.get("tables", []) for column, kind in each["columns"].items()}
    found = {}
    for number in board.numbers.values():
        source = dict(metric.clauses(number.get("sql", ""))).get("FROM") or ""
        for each in number.get("filters", []):
            values = each["value"] if isinstance(each.get("value"), list) else [each.get("value")]
            if source and each.get("op") in ("in", "eq") and all(isinstance(value, str) for value in values) and kinds.get((each.get("table"), each["column"])) == "string" \
                    and re.fullmatch(metric.NAME, each["column"]) and (read := re.search(rf"\b\w+\.{re.escape(each['column'])}\b", number["sql"].replace(source, " "))):
                around = re.search(rf"((?:\b\w+\s*\(\s*)*){re.escape(read[0])}\b", number["sql"].replace(source, " "))[1].upper()
                loose = board.dialect in ("tsql", "mysql")   # these take upper and lower case, and spaces at the end, as the same by themselves
                folds = (loose or "UPPER" in around or "LOWER" in around, loose or "TRIM" in around)
                found.setdefault((read[0], source, each["column"], tuple(dict.fromkeys(values)), folds), []).append(number["id"])
    return [{"read": read, "from": source, "column": column, "values": list(values), "folds": folds, "on": on} for (read, source, column, values, folds), on in found.items()]


def queries(board):
    """One small query for each table and for each filter's column. {id: query}"""
    top, limit = ("TOP ({}) ", "") if board.dialect == "tsql" else ("", " LIMIT {}")
    ask = {f"table-{at}.sql": f"SELECT {top.format(1)}'t' AS id, 1 AS found FROM {table}{limit.format(1)}" for at, table in enumerate(tables_of(board), 1)}
    for at, each in enumerate(fixed_values(board), 1):
        ask[f"values-{at}.sql"] = f"SELECT DISTINCT {top.format(MOST_VALUES + 1)}'v' AS id, {each['read']} AS found FROM {each['from']} WHERE {each['read']} IS NOT NULL{limit.format(MOST_VALUES + 1)}"
    return {name: sql for name, sql in ask.items() if metric.only_reads(sql)}


def look(board, rows=None):
    """`rows`: what each query gave, or None for one that failed."""
    out, tables, fixed = stay_out(board), tables_of(board), fixed_values(board)
    reply = {"ok": True, "tiles": len(board.tiles), "can_move": len(board.tiles) - len(out), "stay_out": out}
    if rows is None:
        return {**reply, "tables": list(tables), "fixed_values": len(fixed)}
    unread = [table for at, table in enumerate(tables, 1) if rows.get(f"table-{at}.sql") is None]
    blocked = {tile for table in unread for tile in tables[table]}
    reply.update(can_move=reply["can_move"] - len(blocked), tables_not_read=[{"table": table, "tiles": len(set(tables[table]))} for table in unread])
    differ, not_read = [], []
    for at, each in enumerate(fixed, 1):
        found = rows.get(f"values-{at}.sql")
        if found is None or len(found) > MOST_VALUES:
            not_read.append(each["column"])
            continue
        def as_asked(value, folds=each["folds"]):   # as the number's own query compares it: with upper and lower case and spaces at the end, or without
            value = str(value).rstrip() if folds[1] else str(value)
            return value.casefold() if folds[0] else value
        there = {as_asked(row.get("found")): str(row.get("found")) for row in found}
        named = {as_asked(value) for value in each["values"]}
        gone = [value for value in each["values"] if as_asked(value) not in there]
        loose = {value.rstrip().casefold(): value for value in there.values()}
        otherwise = {value: loose[value.rstrip().casefold()] for value in gone if value.rstrip().casefold() in loose}
        gone = [value for value in gone if value not in otherwise]
        extra = sorted(there[key] for key in there.keys() - named) if len(named) > 1 and len(named & there.keys()) * 2 > len(there) else []   # three of eleven states are a choice, not a list with gaps
        extra = [value for value in extra if value not in otherwise.values()]
        if gone or extra or otherwise:
            differ.append({"column": each["column"], "on": [label(board.numbers[name]) for name in each["on"]],
                           **({"written_otherwise": dict(list(otherwise.items())[:SAID])} if otherwise else {}), **({"not_in_the_data": gone[:SAID]} if gone else {}), **({"only_in_the_data": extra[:SAID]} if extra else {}),
                           **({"more": len(gone[SAID:]) + len(extra[SAID:])} if len(gone) > SAID or len(extra) > SAID else {})})
    return {**reply, **({"values_that_differ": differ} if differ else {}), **({"values_not_read": not_read} if not_read else {})}
