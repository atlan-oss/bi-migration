"""Compare warehouse results with the dashboard and record the verdict."""
import re
from calendar import month_name
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from math import fsum

import metric
import shown
from board import Problem, label
from checks import fingerprint, MOST_PARTS, PLACES, SUMMARY_FACTS, axis, chart_rows, find, forget_comparison, table_in

SLACK = {"tsql": 1e-5}   # SQL Server writes a float with six digits
TOTALS = re.compile(r"\b(?:grand total|total(?: g[eé]n[eé]ral)?|totals|gesamt\w*|summe|totaal|totale|итого)\b|総計|合計|总计", re.I)
DOLLARS = {"USD", "AUD", "CAD", "NZD", "SGD", "HKD", "MXN"}
CURRENCIES = set(("AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC "
                  "CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR "
                  "ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK "
                  "MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE "
                  "SOS SRD SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF "
                  "YER ZAR ZMW ZWG").split())
SYMBOLS = {"$": DOLLARS, "€": {"EUR"}, "£": {"GBP"}, "₹": {"INR"}, "¥": {"JPY", "CNY"}}
CURRENCY_AT = re.compile(r"^[ (+\-−]*([a-z]{3})\s*\d|\d\s*([a-z]{3})[ )]*$", re.I)


def note_filters(board, number, place):
    """Whether someone said that no filter was on where this was read. Without that, equal can be chance."""
    unsure = [each for each in number.get("unsure", []) if each != place] + [place] * (not board.filters_known)
    number.pop("unsure", None)
    if unsure:
        number["unsure"] = unsure
    other = [each for each in number.pop("other_day", []) if each != place] + [place] * (board.refreshed not in (None, board.known.get("ran_day", board.refreshed)))
    if other:
        number["other_day"] = other
    days = {**number.pop("refreshed", {}), place: board.refreshed}
    if days := {each: day for each, day in days.items() if day}:
        number["refreshed"] = days


def compare_total(board, number, seen, same):
    compared = number.setdefault("compared", {})
    if (same is False or compared.get("total") is False) and (compared.get("total"), number.get("seen")) != (same, seen):
        number.pop("accepted_difference", None)
    number["seen"], compared["total"] = seen, same
    number.pop("too_rounded", None)
    note_filters(board, number, "total")
    board.update_verdict(number)


def place_text(value):
    return " ".join(str("" if value is None else value).split())


def dates_at(text, places):
    iso = re.fullmatch(r"(\d{4}-\d\d(?:-\d\d)?)(?:[T ]\d\d:\d\d.*)?", text)
    quarter = re.fullmatch(r"Q([1-4]) (\d{4})", text, re.I) if places == "quarters" else None
    if quarter:
        text = f"{quarter[2]}-{int(quarter[1]) * 3 - 2:02d}"
        iso = True
    elif iso:
        text = iso[1]
    if iso:
        try:
            return (date.fromisoformat(text + ("-01" if len(text) == 7 else "")),)
        except ValueError:
            return ()
    if places == "years" and re.fullmatch(r"\d{4}", text):
        formats = ("%Y",)
    elif "/" in text:
        formats = ("%m/%d/%Y", "%d/%m/%Y")
    elif "." in text:
        formats = ("%d.%m.%Y", "%m.%d.%Y")
    else:
        formats = ("%B %Y", "%b %Y", "%B %y", "%b %y")
    found = []
    for fmt in formats:
        try:
            found.append(datetime.strptime(text, fmt).date())
        except ValueError:
            pass
    return tuple(dict.fromkeys(found))


def ordered_places(value, kind, places, mark=None):
    text = place_text(value)
    if kind == "date":
        return dates_at(text, places)
    try:
        part = Decimal(text)
        return (part,) if part.is_finite() else ()
    except InvalidOperation:
        return tuple(Decimal(str(value)) for value, _, _ in shown.readings(text, mark))


def say_place(value, places):
    if not isinstance(value, date):   # a month can be the number 7
        return str(value)
    if places == "months":
        return f"{month_name[value.month]} {value.year}"
    if places == "quarters":
        return f"Q{(value.month - 1) // 3 + 1} {value.year}"
    if places == "years":
        return str(value.year)
    return str(value)


def another_place(ours, theirs, kind, places):
    ours, theirs = (place_text(each).casefold() for each in (ours, theirs))
    if {ours, theirs} & shown.EMPTY:
        return None
    if kind:
        a, b = (ordered_places(each, kind, places) for each in (ours, theirs))
        return (say_place(a[0], places), say_place(b[0], places)) if a and b and not set(a) & set(b) else None
    if ours != theirs and not re.search(r"\d", ours + theirs) and not {ours, theirs} & {"true", "false"}:
        return ours, theirs


def compare_facts(board, tile, number, seen, found, order=None, places_read=True):
    """One chart against the dashboard: its facts, and then which part is the lowest and the highest."""
    if tile["id"] in number.get("every_part", []):
        forget_comparison(number, tile["id"])
    ours = tile["checked"][number["id"]]
    names = {"parts": "{} parts on the data, and {} on the dashboard", "total": "a total of {} on the data, and {} on the dashboard",
             "low": "the lowest is {} on the data, and {} on the dashboard", "high": "the highest is {} on the data, and {} on the dashboard"}
    how = next((names[fact].format(*shown.side_by_side(ours.get(fact), seen.get(fact), fact != "parts" and number.get("format") or None)) for fact, agrees in found.items() if agrees is False), None)
    kind, places = axis(board, tile)
    if not how and places_read:
        for fact, edge in zip(PLACES, ("lowest", "highest")):
            if there := another_place(ours.get(fact), seen.get(fact), kind, places):
                if kind:
                    how = f"the {edge} is in {there[0]} on the data, and in {there[1]} on the dashboard"
                    if found["total"]:
                        how = f"The same total, but not in the same {places}: {how}."
                else:
                    how = f"the {edge} is {ours[fact]} on the data, and {seen[fact]} on the dashboard"
                break
    if not how and order is False and all(found.values()):
        how = f"The same total, lowest and highest, but they stand in other {places}."
    number.setdefault("apart", {}).pop(tile["id"], None)
    if how:
        number["apart"][tile["id"]] = how
    place, same = tile["id"], False if how else None if None in found.values() or not places_read else True
    compared = number.setdefault("compared", {})
    if same is False or compared.get(place) is False:
        seen_in_charts = number.setdefault("seen_in_charts", {})
        evidence = {fact: seen.get(fact) for fact in (*SUMMARY_FACTS, *PLACES)} if same is False else None
        if evidence is not None and order is False:
            evidence["in_order"] = seen["in_order"]
        if (compared.get(place), seen_in_charts.get(place)) != (same, evidence):
            number.pop("accepted_difference", None)
        if evidence is None:
            seen_in_charts.pop(place, None)
        else:
            seen_in_charts[place] = evidence
    compared[place] = same
    settled = [each for each in number.get("settled", []) if each != place]
    if same and (order is True or shown.as_number(ours.get("parts")) in (1, 2, 3) and len(tile["by"]) == 1 and all(ours.get(fact) and seen.get(fact) for fact in PLACES)):
        settled.append(place)   # its order fits too, or the total and both edges leave only one possible value for the third part
    number.pop("settled", None)
    if settled:
        number["settled"] = settled
    note_filters(board, number, place)
    board.update_verdict(number)


def unread_places(kind, number):
    return f"{label(number)}: the {'dates' if kind == 'date' else 'places'} weren't compared."


def same_order(ours, seen, parts):
    a, b = shown.as_number(ours), shown.as_number(seen)
    if a is None or b is None:
        return None
    room = shown.left_out(ours) + shown.left_out(seen) + max(abs(a), abs(b)) * 1e-12
    return abs(a - b) <= room or only_money_rounding(ours, seen, parts * (parts + 1) / 2)


def only_money_rounding(ours, seen, parts):
    """Power BI keeps an amount of money with four decimals: 6130 / 7 is 875.7143 there. A chart's total adds up that rounding of each part."""
    ours, seen = shown.as_number(ours), shown.as_number(seen)
    if ours is None or seen is None or (ours.is_integer() and seen.is_integer()) or round(seen, 4) != seen:
        return False
    return abs(ours - seen) <= min(0.0000501 * parts, abs(seen) / 1000)


def currency_conflict(number, seen):
    unit = (number.get("unit") or shown.unit_of(number.get("format")) or "").upper()
    text = str(seen).strip()
    found = CURRENCY_AT.search(text)
    named = (found[1] or found[2]).upper() if found else ""
    if named not in CURRENCIES:
        named = next((sign for sign in SYMBOLS if sign in text), "")
    theirs = SYMBOLS.get(named, {named})
    ours = SYMBOLS.get(unit, {unit})
    if named and (unit in CURRENCIES or unit in SYMBOLS) and not theirs & ours:
        return f"This is in {named} on the dashboard and in {unit} here. Which one is it?"


def rounded_too_far(board, ours, texts, mark, share):
    """SQL that was written for a number on a screenshot fits 1.2M by chance: anything within 50,000 does. A whole number is exact, 34.1% is
    as much as a dashboard shows, and one with K or M needs enough digits of its own, such as 1,204.31K."""
    found, whole = [read[0] for text in texts if (read := shown.readings(text, mark, share))], shown.as_number(ours)
    exact = whole is not None and whole.is_integer() and all(isinstance(value, int) for value, _, _ in found)
    room = 0.0005 if any(near > 1 for _, near, _ in found) else 0.005
    return not exact and sum(near for _, near, _ in found) > room * sum(abs(value) for value, _, _ in found)


ROUNDED = "is rounded too far to show that the SQL is right. Ask for the exact number, such as from its tooltip or an export."


def compare_rows(board, rows):
    """The dashboard's own answers to the queries above. Returns what could not be compared, and why."""
    mark = shown.decimal_mark(str(value) for row in rows for fact, value in row.items() if fact in SUMMARY_FACTS)
    slack, unclear = SLACK.get(board.dialect, 1e-9), []

    def same(ours, seen, parts=1):
        verdict = shown.agrees(ours, "" if seen is None else seen, mark, slack=slack)
        return True if verdict is False and only_money_rounding(ours, seen, parts) else verdict
    for row in rows:
        tile, number = find(board, row["id"])
        ran = number["id"] in tile.get("checked", {}) and "error" not in tile["checked"][number["id"]] if tile else "value" in number
        if not ran:
            unclear.append(f"{label(number)}{' in ' + tile['title'] if tile else ''}: it hasn't run on the data. Run check first.")
        elif tile:
            warning = next((warning for fact in SUMMARY_FACTS[1:] if (warning := currency_conflict(number, row.get(fact)))), None)
            if warning:
                forget_comparison(number, tile["id"])
                board.update_verdict(number)
                unclear.append(f"{label(number)}: {warning}")
                continue
            ours = tile["checked"][number["id"]]
            parts = shown.as_number(row.get("parts")) or 1
            kind, places = axis(board, tile)
            order = same_order(ours.get("in_order"), row.get("in_order"), parts)
            readable = not kind or (
                (ours.get("in_order") is None or order is not None)
                and all(not row.get(fact) or ordered_places(row[fact], kind, places) for fact in PLACES))
            if not readable:
                unclear.append(unread_places(kind, number))
            compare_facts(board, tile, number, row, {fact: same(ours.get(fact), row.get(fact), parts if fact == "total" else 1)
                                                    for fact in SUMMARY_FACTS}, order, readable)
        else:
            total = row.get("total")
            if warning := currency_conflict(number, total):
                compare_total(board, number, total, None)
                unclear.append(f"{label(number)}: {warning}")
                continue
            can_be = shown.readings(total, mark) if isinstance(total, str) else []   # pasted text, for what Power BI returned as a number
            compare_total(board, number, can_be[0][0] if len(can_be) == 1 else total, same(number["value"], total))
    return unclear


def compare_shown(board, given):
    """Numbers as the person reads them on the dashboard, by id or by name. Returns what could not be compared, and why."""
    mark, unclear, done = shown.decimal_mark(map(str, given.values())), [], 0
    for name, seen in given.items():
        try:
            number = board.one(name)
        except Problem as error:
            unclear.append(str(error))
            if len(given) == 1:
                raise
            continue
        if number.get("by"):
            unclear.append(f"{label(number)} only means something by {', '.join(number['by'])}. Compare its chart: compare --tile {number['tile']}")
        elif "value" not in number:
            unclear.append(f"{label(number)} hasn't run on the data yet. Run check first.")
        elif number.get("text"):
            compare_total(board, number, str(seen), " ".join(str(seen).split()).casefold() == " ".join(str(number["value"]).split()).casefold())
            done += 1
        else:
            warning = currency_conflict(number, seen)
            same = None if warning else shown.agrees(number["value"], seen, mark, shown.is_share(number.get("format")), SLACK.get(board.dialect, 1e-9))
            rounded = same and rounded_too_far(board, number["value"], [seen], mark, shown.is_share(number.get("format")))
            compare_total(board, number, seen, None if rounded else same)
            done += 1
            if rounded:
                number["too_rounded"] = str(seen)
                unclear.append(f"{label(number)}: {seen} {ROUNDED}")
            elif warning:
                unclear.append(f"{label(number)}: {warning}")
            elif same is None:
                can_be = sorted({value for value, *_ in shown.readings(seen, mark)}, reverse=True)
                unclear.append(f"{label(number)}: " + (
                    f"{seen} can't be compared with {number['value']} for certain. Ask for it with more digits, or without the percent sign."
                    if "%" in str(seen) or len(can_be) != 2 else
                    f"{seen} can be {shown.plainly(can_be[0])} or {can_be[1]:g}, depending on the country. Ask which one it is, and give it as a plain number."))
    if not done:
        raise Problem(" ".join(unclear))
    return unclear


def compare_tile(board, name, text, database=None, command=None, given=None):
    """A tile's own data, as Tableau and Power BI export it: what it is broken down by, and then its numbers. `given` has the chart's rows by the id
    of its query, as a connector returned them."""
    tile = board.tiles.get(name)
    if not tile or not tile["by"]:
        raise Problem("Say which chart.", tiles=[f"{each['id']} {each['page']}: {each['title']}" for each in board.tiles.values() if each["by"]][:80])
    lines = table_in(text.lstrip("\ufeff").strip())
    header, lines = [cell.strip().casefold() for cell in lines[0]] if lines else [], lines[1:]
    detailed = database or command or given is not None
    queries = tile_queries(board, tile) if detailed else {}
    rows = {sql: given.get(each["id"]) for sql, each in zip(queries, to_run(tile, queries))} if given is not None else chart_rows(
        board, {sql: query for sql, (query, _) in queries.items()}, database, command)
    values = value_columns(board, tile, header)
    axes = [column for column in range(len(header)) if column not in values]
    unclear, done, columns = [], 0, {}
    for number in (board.numbers[each] for each in tile["numbers"]):
        ours = tile.get("checked", {}).get(number["id"])
        named = [at for at, cell in enumerate(header) if cell in (number["name"].casefold(), label(number).casefold())]
        at = named[0] if len(named) == 1 else len(header) - 1 if len(tile["numbers"]) == 1 else None
        columns[number["id"]] = at
        if not ours or "error" in ours:
            unclear.append(f"{label(number)}: " + (f"this chart's own query fails: {ours['error'][:200]}" if ours else "this chart hasn't run on the data yet. Run check first."))
        elif at is None:
            unclear.append(f"{label(number)}: no column has its name. The columns are {', '.join(header)}.")
        else:
            cells = [([line[column] for column in axes], line[at]) for line in lines if all(column < len(line) for column in [at, *axes])]
            if warning := next((warning for _, value in cells if (warning := currency_conflict(number, value))), None):
                forget_comparison(number, tile["id"])
                board.update_verdict(number)
                unclear.append(f"{label(number)}: {warning}")
                done += 1
                continue
            sql = board.queries(tile).get(number["id"], (None, None))[0]
            if detailed:
                found = rows.get(sql)
                reason = "the chart's parts couldn't be read on the data."
                if found is not None:
                    if found and shown.as_number(found[0].get("part_count")) != len(found):
                        reason = f"the chart has more than {MOST_PARTS:,} parts."
                    elif compare_parts(board, tile, number, cells, found, queries[sql][1][number["id"]]):
                        done += 1
                        continue
                    else:
                        reason = "the parts in the export couldn't be read separately."
                unclear.append(f"{label(number)}: {reason} Compared the chart's facts.")
            compared, warning = compare_column(board, tile, number, cells)
            done += compared
            if warning:
                unclear.append(warning)
    for name, at in columns.items():
        number, texts = board.numbers[name], [line[at] for line in lines if at is not None and at < len(line)]
        total = tile.get("checked", {}).get(name, {}).get("total")
        if number.get("compared", {}).get(tile["id"]) and rounded_too_far(board, total, texts, shown.decimal_mark(texts), shown.is_share(number.get("format"))):
            forget_comparison(number, tile["id"])
            board.update_verdict(number)
            unclear.append(f"{label(number)} in {tile['title']} {ROUNDED}")
    if not done:
        raise Problem(" ".join(unclear))
    return unclear


def value_columns(board, tile, header):
    names = {name.casefold() for key in tile["numbers"] for name in (board.numbers[key]["name"], label(board.numbers[key]))}
    if len(tile["numbers"]) == 1:
        return {next((at for at, cell in enumerate(header) if cell in names), len(header) - 1)}
    return {at for at, cell in enumerate(header) if cell in names}


def tile_queries(board, tile):
    sources, found = {}, {}
    for name, (sql, value) in board.queries(tile).items():
        sources.setdefault(sql, {})[name] = value
    for sql, values in sources.items():
        if not metric.only_reads(sql):
            continue
        parts = metric.clauses(sql)
        selected = metric.pieces(parts[0][1], ",") if parts and parts[0][0] == "SELECT" else []
        columns = [alias or item.rsplit(".", 1)[-1] for item, alias in map(metric.without_alias, selected)] if selected else [tile.get("part", ""), *values.values()]
        by = [column for column in columns if metric.bare(column).casefold() not in {metric.bare(value).casefold() for value in values.values()}]
        if len(by) != len(tile["by"]) or not all(re.fullmatch(metric.NAME, column) for column in [*by, *values.values()]):
            continue
        keys = {name: f"value_{at}" for at, name in enumerate(values)}
        projection = [*(f"p.{column} AS part_{at}" for at, column in enumerate(by)),
                      *(f"p.{column} AS {keys[name]}" for name, column in values.items())]
        top, limit = (f"TOP ({MOST_PARTS}) ", "") if board.dialect == "tsql" else ("", f" LIMIT {MOST_PARTS}")
        query = f"SELECT {top}'chart' AS id, COUNT(*) OVER() AS part_count, {', '.join(projection)} FROM (\n{sql.strip().rstrip(';')}\n) p{limit}"
        if metric.only_reads(query):
            found[sql] = query, keys
    return found


def to_run(tile, queries):
    """One id for each query of a chart. It has one, unless some of its numbers were written by hand."""
    return [{"id": tile["id"] if at == 0 else f"{tile['id']}.{at + 1}", "sql": query} for at, (query, _) in enumerate(queries.values())]


def part_key(value, kind, places, mark=None):
    text = str("" if value is None else value).strip()
    if text.casefold() in shown.EMPTY:
        return ("",)
    return ordered_places(text, kind, places, mark) if kind else (text.casefold(),)


def keyed_parts(cells, axes, marks, way):
    found = {}
    for labels, value in cells:
        if len(labels) != len(axes):
            return None
        options = [part_key(text, kind, places, mark) for text, (kind, places), mark in zip(labels, axes, marks)]
        if not all(options):
            return None
        key = tuple(parts[min(way, len(parts) - 1)] for parts in options)
        if key in found:
            return None
        found[key] = value
    return found


def same_part(raw, seen, way):
    if seen is None:
        return raw is None or str(raw).strip().casefold() in shown.EMPTY
    value, near, _ = seen[min(way, len(seen) - 1)]
    number = shown.as_number(raw)
    return number is not None and shown.within(raw, number, value, near * 1.0001)


def compare_parts(board, tile, number, cells, rows, value_key):
    axes = [axis(board, {"part": True, "by": [name], "by_tables": [table]}) for name, table in
            zip(tile["by"], tile.get("by_tables") or [None] * len(tile["by"]))]
    columns = [f"part_{at}" for at in range(len(axes))]
    needed = {*columns, value_key}
    if any(not needed <= row.keys() for row in rows):
        return False
    source = [([row[column] for column in columns], row[value_key]) for row in rows]
    ours = keyed_parts(source, axes, [None] * len(axes), 0)
    if ours is None or not cells or len(cells) > MOST_PARTS + 1:
        return False
    if len(cells) == len(rows) + 1:
        for at in (0, -1):
            labels, _ = cells[at]
            keyed = keyed_parts([cells[at]], axes, [None] * len(axes), 0)
            if any(TOTALS.fullmatch(part.strip()) for part in labels) and not set(keyed or {}) & ours.keys():
                cells = cells[1:] if at == 0 else cells[:-1]
                break
    mark = shown.decimal_mark(value for _, value in cells)
    share = shown.is_share(number.get("format"))
    read = [(labels, None if value.strip().casefold() in shown.EMPTY else shown.readings(value, mark, share)) for labels, value in cells]
    if any(found == [] for _, found in read):
        return False
    marks = [shown.decimal_mark(labels[at] for labels, _ in read) if kind == "number" else None for at, (kind, _) in enumerate(axes)]
    tried = []
    for way in range(2 if any(kind for kind, _ in axes) else 1):
        theirs = keyed_parts(read, axes, marks, way)
        if theirs is None:
            continue
        keys = dict.fromkeys([*theirs, *ours])
        for reading in range(max((len(found) for found in theirs.values() if found), default=1)):
            different = [key for key in keys if key not in ours or key not in theirs or not same_part(ours[key], theirs[key], reading)]
            tried.append((different, keys, theirs, reading))
    if not tried:
        return False
    different, keys, theirs, reading = min(tried, key=lambda trial: len(trial[0]))
    how = None
    if different:
        key = different[0]
        name = ", ".join(say_place(part, places) if part != "" else "the blank part" for part, (_, places) in zip(key, axes))
        seen = theirs.get(key)
        value = seen[min(reading, len(seen) - 1)][0] if seen else None
        mine, theirs_text = shown.side_by_side(ours.get(key), value, number.get("format"))
        mine = mine if key in ours else "missing"
        theirs_text = theirs_text if key in theirs else "missing"
        places = axes[0][1] if len(axes) == 1 else "parts"
        how = (f"{len(different)} of {len(keys)} {places} {'differs' if len(different) == 1 else 'differ'}, "
               f"such as {name}: {mine} on the data, {theirs_text} on the dashboard.")
    place = tile["id"]
    if place not in number.get("every_part", []) or number.get("apart", {}).get(place) != how:
        forget_comparison(number, place)
    if place not in number.setdefault("every_part", []):
        number["every_part"].append(place)
    if how:
        number.setdefault("apart", {})[place] = how
    number.setdefault("compared", {})[place] = not different
    number.setdefault("compared_rows", {})[place] = fingerprint(rows, value_key)
    note_filters(board, number, place)
    board.update_verdict(number)
    return True


def export_orders(labels, kind, places):
    mark = shown.decimal_mark(labels) if kind == "number" else None
    keys = [(at, ordered_places(text, kind, places, mark)) for at, text in enumerate(labels) if text.casefold() not in shown.EMPTY]
    if any(not key for _, key in keys):
        return []
    orders = []
    for way in range(max((len(key) for _, key in keys), default=1)):
        ranked = sorted((key[min(way, len(key) - 1)], at) for at, key in keys)
        if len({key for key, _ in ranked}) == len(ranked):
            order = [at for _, at in ranked]
            if order not in orders:
                orders.append(order)
    return orders


def compare_column(board, tile, number, cells):
    mark, share, ours = shown.decimal_mark(text for _, text in cells), shown.is_share(number.get("format")), tile["checked"][number["id"]]
    cells = [(parts, found) for parts, text in cells if (found := shown.readings(text, mark, share))]
    if len(cells) > 1 and str(ours["parts"]) == str(len(cells) - 1):   # a total of its own, first or last
        cells = [each for each in cells if not any(TOTALS.search(part) for part in each[0])] or cells
    if not cells:
        return False, f"{label(number)}: its column holds no numbers."
    kind, places = axis(board, tile)
    labels = [place_text(" ".join(parts)) for parts, _ in cells]
    named = [name.casefold() for name in labels if name.casefold() not in shown.EMPTY]
    places_read = len(tile["by"]) != 1 or len(set(named)) == len(named)
    orders = export_orders(labels, kind, places) if kind and places_read else []
    places_read = places_read and (not kind or bool(orders))
    # One way of reading them must fit the whole column: 63.4% as 0.634 or as 63.4, never some of each.
    tried = []
    for way in range(max(len(found) for _, found in cells)):
        values, near = zip(*(found[min(way, len(found) - 1)][:2] for _, found in cells))
        low, high = min(values), max(values)
        seen = dict(zip(SUMMARY_FACTS, (len(values), sum(values), low, high)))
        room = dict(zip(SUMMARY_FACTS, (0, sum(near), max(near), max(near))))
        if places_read and len(tile["by"]) == 1:
            seen.update({fact: labels[values.index(edge)] for fact, edge in zip(PLACES, (low, high)) if values.count(edge) == 1})

        def same(fact, mine, value, room=room):
            number = shown.as_number(mine)
            return number is not None and shown.within(mine, number, value, room[fact] * 1.0001 + abs(value) * 1e-9 + shown.left_out(number))
        order = None
        if (mine := shown.as_number(ours.get("in_order"))) is not None and orders:
            for ranks in orders:
                value = fsum(rank * values[at] for rank, at in enumerate(ranks, 1))
                room_at = fsum(rank * near[at] for rank, at in enumerate(ranks, 1))
                order = abs(mine - value) <= room_at * 1.0001 + abs(value) * 1e-12 + shown.left_out(ours["in_order"])
                seen["in_order"] = value
                if order:
                    break
        facts = {fact: same(fact, ours.get(fact), seen.get(fact)) for fact in SUMMARY_FACTS}
        tried.append((sum(not agrees for agrees in facts.values()), order is False, way, seen, facts, order))
    _, _, _, seen, facts, order = min(tried, key=lambda each: each[:3])
    compare_facts(board, tile, number, seen, facts, order, places_read)
    return True, None if places_read else unread_places(kind, number)
