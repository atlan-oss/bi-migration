"""A dashboard that no reader here knows, given tile by tile: with its own queries, or with SQL written for what a screenshot shows."""
import math
import re
from datetime import date

import metric
import shown
from board import Problem, label, on_its_own
from comparisons import CURRENCIES
from page import formatted

ABOUT = {"dashboard": str, "tool": str, "from": str, "dialect": str, "filters": str, "queries": str, "tiles": list}
TILE = {"page": str, "title": str, "number": str, "visual": str, "by": dict, "sql": str, "shows": str, "format": str, "meaning": str, "formula": str, "subtitle": str}
UNKNOWN = "the dashboard"   # as in: the same as in the dashboard
NO_NAME = re.compile(r"(?:unknown|not known|none|n/a|screenshot|picture|image)\b", re.I)
KINDS = {"date": "date", "number": "number", "text": "string"}
EXAMPLE = ('{"dashboard": "Sales", "tool": "Metabase", "from": "a screenshot of 28 December", "dialect": "snowflake", "filters": "none", "queries": "written", "tiles": [{"page": "Overview", "title": "Revenue", '
           '"visual": "card", "format": "$#,##0", "shows": "$1,204,310", "sql": "SELECT SUM(o.amount) AS v FROM sales.orders o"}, {"page": "Overview", '
           '"title": "Revenue by month", "number": "Revenue", "visual": "line", "by": {"Month": "date"}, "sql": "SELECT ... AS month, SUM(o.amount) AS v ... GROUP BY 1"}]}')


def checked(given, kinds, needed, where):
    """What was given, with nothing in it that could pass for a result."""
    if not isinstance(given, dict):
        raise Problem(f"{where}: give an object.")
    unknown = sorted(set(given) - set(kinds))
    if unknown:
        raise Problem(f"{where}: {', '.join(unknown)} isn't known here. These are: {', '.join(kinds)}.")
    for name, kind in kinds.items():
        if given.get(name) is None and name not in needed:
            continue
        if not isinstance(given.get(name), kind) or not (given[name].strip() if kind is str else given[name]):
            raise Problem(f"{where}: give {name}, as {'text' if kind is str else 'a list' if kind is list else 'an object'}.")
    return {name: value.strip() if isinstance(value, str) else value for name, value in given.items() if value is not None}


FROM = re.compile(rf"\b(?:FROM|JOIN)\s+({metric.NAME}(?:\s*\.\s*{metric.NAME})*)", re.I)
NO_TABLE = re.compile(r"(?:\b(?:EXTRACT|SUBSTRING|TRIM|OVERLAY)\s*\([^()]*|\bDISTINCT\s+)$", re.I)   # EXTRACT(year FROM o.day) names no table


def tables_of(sql):
    plain = metric.COMMENTS.sub(lambda found: " " if found[1] else "''" if found[0][0] == "'" else found[0], sql)
    own = {metric.bare(name).casefold() for name in re.findall(rf"(?:\bWITH|,)\s+({metric.NAME})\s+AS\s*\(", plain, re.I)}
    named = [".".join(metric.bare(part.strip()) for part in found[1].split(".")) for found in FROM.finditer(plain) if not NO_TABLE.search(plain[:found.start()])]
    return list(dict.fromkeys(name for name in named if name.casefold() not in own))


def as_written(text, mark=None):
    """The digits as they stand there, whatever stands around them: 174 for £174K."""
    digits = re.search(r"\d(?:[\d.,'\u00a0\u202f ]*\d)?", text)[0]
    return shown.readings(digits, mark or shown.decimal_mark([text]))


def fits(value, pattern, seen=None):
    """Whether what the page would write gives the number again. In £#,##0K the K is only a letter, and 174201 would stand there as £174,201K.
    A percent sign or a word that isn't known can be right or not: only the dashboard's own text settles that."""
    number, share = shown.as_number(value), shown.is_share(pattern)
    if not pattern or number is None or not math.isfinite(number):
        return True
    text = formatted(value, pattern)
    found, word = shown.readings(text, ".", share), re.search(r"\d\s*([^\W\d_]+)", text)
    if found and not any(abs(number - meant) <= near * 1.0001 + abs(number) * 1e-9 for meant, near, _ in found):
        return False
    known = not word or word[1].casefold() in shown.SCALES or word[1].upper() in CURRENCIES
    if found and known and ("%" not in text or bool(share) == (abs(number) <= 1)):
        return True
    return bool(seen and re.search(r"\d", seen)) and any(abs(ours - theirs) <= max(near, room) * 1.0001 for ours, near, _ in as_written(text, ".") for theirs, room, _ in as_written(seen))


def leave_out_wrong_formats(board):
    """Before a number is shown or compared anywhere. Returns what it says to the agent."""
    said = []
    for number in board.numbers.values() if board.known["tool"] == "other" else ():
        pattern, seen = number.get("format"), number.get("shows", number.get("seen"))
        values = [number["value"]] if "value" in number else [found.get("high") for tile in board.tiles.values() for name, found in tile.get("checked", {}).items() if name == number["id"]]
        wrong = next((value for value in values if not fits(value, pattern, seen if isinstance(seen, str) else None)), None)
        if wrong is not None:
            said.append(f"{label(number)}: {pattern} would show {shown.plainly(wrong)} as {formatted(wrong, pattern)}. It shows the plain number now.")
            unit = shown.unit_of(number.pop("format"))
            if unit in CURRENCIES:
                number.setdefault("unit", unit)
    return said


def column_of(sql):
    """What a chart's query calls the thing that it is broken down by, when that is one column."""
    parts = metric.clauses(sql)
    selected = map(metric.without_alias, metric.pieces(parts[0][1], ",")) if parts and parts[0][0] == "SELECT" else []
    names = [name or item.rsplit(".", 1)[-1] for item, name in selected]
    names = [name for name in names if metric.bare(name).casefold() != "v"]
    return names[0] if len(names) == 1 and re.fullmatch(metric.NAME, names[0]) else None


def board_from(given):
    about = {"tool": UNKNOWN, **checked(given, ABOUT, set(ABOUT) - {"tool", "filters", "queries"}, "The dashboard")}
    queries = about.get("queries")
    if queries not in ("its own", "written") and (queries is not None or any(isinstance(tile, dict) and "sql" in tile for tile in about["tiles"])):
        raise Problem('Give "queries": "its own" if the SQL came from the tool or its export, or "queries": "written" if someone wrote it to fit a picture.')
    if NO_NAME.match(about["tool"]):
        about["tool"] = UNKNOWN
    if len(about["tool"]) > 40 or "\n" in about["tool"]:
        raise Problem("The dashboard: give tool as its short name, such as Metabase.")
    numbers, tiles, columns = {}, {}, {}
    for at, each in enumerate(about["tiles"], 1):
        each = checked(each, TILE, ("title",), f"Tile {at}")
        by, sql = each.get("by", {}), each.get("sql")
        name = each.get("number", each["title"])
        if any(kind not in KINDS for kind in by.values()) or not all(column.strip() for column in by):
            raise Problem(f'Tile {at}: give by as {{"Month": "date"}}. Each is a date, a number or a text.')
        if sql and not (metric.only_reads(sql) and re.search(r"\bAS\s+v\b", sql, re.I)):
            raise Problem(f"Tile {at}: give sql as one SELECT that only reads, with the number AS v.")
        if by and "shows" in each:
            raise Problem(f"Tile {at}: shows is for a single number. For a chart, export its data, and give that to: compare --tile")
        number = numbers.setdefault(name.casefold(), {"id": f"n{len(numbers) + 1}", "name": name, "filters": [], "notes": [], "tables": []})
        number.update({field: each[field] for field in ("format", "meaning", "formula", "shows") if field in each})
        if sql and not by:
            if number.get("own", sql) != sql:
                raise Problem(f"Tile {at}: there is another {name} with other SQL. Give one of them another name, as number.")
            number["own"] = sql
        there = each.get("page", "Dashboard"), each["title"], tuple(by)
        tile = tiles.setdefault(there, {"id": f"t{len(tiles) + 1}", "page": there[0], "title": there[1], "by": list(by), "numbers": [], "notes": [], "tables": [],
                                        **{field: each[field] for field in ("visual", "subtitle") if field in each}})
        if number["id"] in tile["numbers"]:
            raise Problem(f"Tile {at}: {each['title']} is here twice.")
        tile["numbers"].append(number["id"])
        columns.update({column: KINDS[kind] for column, kind in by.items()})
        if sql and by:
            if "sql" in tile or len(tile["numbers"]) > 1:
                tile.setdefault("written", {})[number["id"]] = sql
            else:
                tile.update(sql=sql, values={number["id"]: "v"}, **({"part": part} if len(by) == 1 and (part := column_of(sql)) else {}))
            number.setdefault("charts", []).append((sql, tile))
        if sql and not by:
            tile.update(sql=sql, values={number["id"]: "v"})
        if sql:
            tile["tables"] = list(dict.fromkeys([*tile["tables"], *tables_of(sql)]))
            number["tables"] = list(dict.fromkeys([*number["tables"], *tables_of(sql)]))
    for number in numbers.values():
        sql, charts = number.pop("own", None), number.pop("charts", [])
        if not sql and charts:
            sql, tile = charts[0]
            try:
                if re.search(r"\bOVER\s*\(", sql, re.I):
                    raise Problem("It only means something in its chart.")
                sql = on_its_own(sql, "v")
            except Problem:
                number.update(by=tile["by"], tile=tile["id"])
        if sql:
            number.update(sql=sql, instead_of=sql, written=True, queries=queries, values={number["id"]: "v"})
        else:
            number["why"] = "There is no SQL for it yet."
    return {"dashboard": about["dashboard"], "tool": "other", "tool_name": about["tool"], "dialect": about["dialect"].lower(), "source": about["from"], "read_on": date.today().isoformat(), "queries": queries or "written",
            **({"filters": about["filters"]} if "filters" in about else {}),
            "parameters": [], "lists": [], "tables": [{"name": "", "called": "", "columns": columns}], "numbers": list(numbers.values()), "tiles": list(tiles.values())}
