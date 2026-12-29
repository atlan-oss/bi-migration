"""Compare warehouse results with the dashboard and record the verdict."""
import re
from calendar import month_name
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from math import fsum

import shown
from board import Problem, label
from checks import PLACES, SUMMARY_FACTS, axis, find, table_in

SLACK = {"tsql": 1e-5}   # SQL Server writes a float with six digits
TOTALS = re.compile(r"\b(?:grand total|total(?: g[eé]n[eé]ral)?|totals|gesamt\w*|summe|totaal|totale|итого)\b|総計|合計|总计", re.I)


def compare_total(board, number, seen, same):
    compared = number.setdefault("compared", {})
    if (same is False or compared.get("total") is False) and (compared.get("total"), number.get("seen")) != (same, seen):
        number.pop("accepted_difference", None)
    number["seen"], compared["total"] = seen, same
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
        else:
            same = shown.agrees(number["value"], seen, mark, shown.is_share(number.get("format")), SLACK.get(board.dialect, 1e-9))
            compare_total(board, number, seen, same)
            done += 1
            if same is None:
                can_be = sorted({value for value, *_ in shown.readings(seen, mark)}, reverse=True)
                unclear.append(f"{label(number)}: " + (
                    f"{seen} can't be compared with {number['value']} for certain. Ask for it with more digits, or without the percent sign."
                    if "%" in str(seen) or len(can_be) != 2 else
                    f"{seen} can be {shown.plainly(can_be[0])} or {can_be[1]:g}, depending on the country. Ask which one it is, and give it as a plain number."))
    if not done:
        raise Problem(" ".join(unclear))
    return unclear


def compare_tile(board, name, text):
    """A tile's own data, as Tableau and Power BI export it: what it is broken down by, and then its numbers."""
    tile = board.tiles.get(name)
    if not tile or not tile["by"]:
        raise Problem("Say which chart.", tiles=[f"{each['id']} {each['page']}: {each['title']}" for each in board.tiles.values() if each["by"]][:80])
    lines = table_in(text.lstrip("\ufeff").strip())
    header, lines = [cell.strip().casefold() for cell in lines[0]] if lines else [], lines[1:]
    unclear, done = [], 0
    for number in (board.numbers[each] for each in tile["numbers"]):
        ours = tile.get("checked", {}).get(number["id"])
        named = [at for at, cell in enumerate(header) if cell in (number["name"].casefold(), label(number).casefold())]
        at = named[0] if len(named) == 1 else len(header) - 1 if len(tile["numbers"]) == 1 else None
        if not ours or "error" in ours:
            unclear.append(f"{label(number)}: " + (f"this chart's own query fails: {ours['error'][:200]}" if ours else "this chart hasn't run on the data yet. Run check first."))
        elif at is None:
            unclear.append(f"{label(number)}: no column has its name. The columns are {', '.join(header)}.")
        else:
            compared, warning = compare_column(board, tile, number, [(line[:at] + line[at + 1:], line[at]) for line in lines if len(line) > at])
            done += compared
            if warning:
                unclear.append(warning)
    if not done:
        raise Problem(" ".join(unclear))
    return unclear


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
