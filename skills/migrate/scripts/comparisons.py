"""Compare warehouse results with the dashboard and record the verdict."""
import re

import shown
from board import Problem, label
from checks import FACTS, PLACES, find, table_in

SLACK = {"tsql": 1e-5}   # SQL Server writes a float with six digits
TOTALS = re.compile(r"\b(?:grand total|total(?: g[eé]n[eé]ral)?|totals|gesamt\w*|summe|totaal|totale|итого)\b|総計|合計|总计", re.I)


def compare_total(board, number, seen, same):
    compared = number.setdefault("compared", {})
    if (same is False or compared.get("total") is False) and (compared.get("total"), number.get("seen")) != (same, seen):
        number.pop("accepted_difference", None)
    number["seen"], compared["total"] = seen, same
    board.update_verdict(number)


def another_place(ours, theirs):
    """Whether two names of a part are clearly not the same one. Dates and numbers are written in many ways, so those say nothing."""
    ours, theirs = (" ".join(str("" if each is None else each).split()).casefold() for each in (ours, theirs))
    return bool(ours and theirs and ours != theirs and not re.search(r"\d", ours + theirs) and not {ours, theirs} & {"true", "false", *shown.EMPTY})


def compare_facts(board, tile, number, seen, found):
    """One chart against the dashboard: its facts, and then which part is the lowest and the highest."""
    ours = tile["checked"][number["id"]]
    names = {"parts": "{} parts on the data, and {} on the dashboard", "total": "a total of {} on the data, and {} on the dashboard",
             "low": "the lowest is {} on the data, and {} on the dashboard", "high": "the highest is {} on the data, and {} on the dashboard"}
    how = next((names[fact].format(*shown.side_by_side(ours.get(fact), seen.get(fact), fact != "parts" and number.get("format") or None)) for fact, agrees in found.items() if agrees is False), None)
    for fact, edge in zip(PLACES, ("lowest", "highest")):
        if not how and another_place(ours.get(fact), seen.get(fact)):
            how = f"the {edge} is {ours[fact]} on the data, and {seen[fact]} on the dashboard"
    number.setdefault("apart", {}).pop(tile["id"], None)
    if how:
        number["apart"][tile["id"]] = how
    place, same = tile["id"], False if how else None if None in found.values() else True
    compared = number.setdefault("compared", {})
    if same is False or compared.get(place) is False:
        seen_in_charts = number.setdefault("seen_in_charts", {})
        evidence = {fact: seen.get(fact) for fact in (*FACTS, *PLACES)} if same is False else None
        if (compared.get(place), seen_in_charts.get(place)) != (same, evidence):
            number.pop("accepted_difference", None)
        if evidence is None:
            seen_in_charts.pop(place, None)
        else:
            seen_in_charts[place] = evidence
    compared[place] = same
    board.update_verdict(number)


def only_money_rounding(ours, seen, parts):
    """Power BI keeps an amount of money with four decimals: 6130 / 7 is 875.7143 there. A chart's total adds up that rounding of each part."""
    ours, seen = shown.as_number(ours), shown.as_number(seen)
    if ours is None or seen is None or (ours.is_integer() and seen.is_integer()) or round(seen, 4) != seen:
        return False
    return abs(ours - seen) <= min(0.0000501 * parts, abs(seen) / 1000)


def compare_rows(board, rows):
    """The dashboard's own answers to the queries above. Returns what could not be compared, and why."""
    mark, slack, unclear = shown.decimal_mark(str(value) for row in rows for fact, value in row.items() if fact in FACTS), SLACK.get(board.dialect, 1e-9), []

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
            compare_facts(board, tile, number, row, {fact: same(ours.get(fact), row.get(fact), parts if fact == "total" else 1) for fact in FACTS})
        else:
            compare_total(board, number, row.get("total"), same(number["value"], row.get("total")))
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
                unclear.append(f"{label(number)}: {seen} can't be compared with {number['value']} for certain. Ask for it with more digits, or without the percent sign.")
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
        elif compare_column(board, tile, number, [(line[:at] + line[at + 1:], line[at]) for line in lines if len(line) > at]):
            done += 1
        else:
            unclear.append(f"{label(number)}: its column holds no numbers.")
    if not done:
        raise Problem(" ".join(unclear))
    return unclear


def compare_column(board, tile, number, cells):
    mark, share, ours = shown.decimal_mark(text for _, text in cells), shown.is_share(number.get("format")), tile["checked"][number["id"]]
    cells = [(parts, found) for parts, text in cells if (found := shown.readings(text, mark, share))]
    if len(cells) > 1 and str(ours["parts"]) == str(len(cells) - 1):   # a total of its own, first or last
        cells = [each for each in cells if not any(TOTALS.search(part) for part in each[0])] or cells
    if not cells:
        return False
    # One way of reading them must fit the whole column: 63.4% as 0.634 or as 63.4, never some of each.
    tried = []
    for way in range(max(len(found) for _, found in cells)):
        values, near = zip(*(found[min(way, len(found) - 1)][:2] for _, found in cells))
        low, high = min(values), max(values)
        seen = dict(zip(FACTS, (len(values), sum(values), low, high)))
        room = dict(zip(FACTS, (0, sum(near), max(near), max(near))))
        if len(tile["by"]) == 1:
            seen.update({fact: " ".join(cells[values.index(edge)][0]) for fact, edge in zip(PLACES, (low, high)) if values.count(edge) == 1})

        def same(fact, mine, value, room=room):
            number = shown.as_number(mine)
            return number is not None and shown.within(mine, number, value, room[fact] * 1.0001 + abs(value) * 1e-9 + shown.left_out(number))
        tried.append((sum(not same(fact, ours[fact], seen[fact]) for fact in FACTS), way, seen, same))
    _, _, seen, same = min(tried, key=lambda each: each[:2])
    compare_facts(board, tile, number, seen, {fact: same(fact, ours.get(fact), seen.get(fact)) for fact in FACTS})
    return True
