"""What the dashboard showed, for a page that stands in for it: its tiles and charts with every part, from the person's data.

This says what goes on the page and draws nothing. Every number carries whether it was compared with the dashboard."""
from board import Problem, label, state
from checks import axis, chart_rows
from comparisons import ordered_places, place_text, say_place, tile_queries
from page import formatted, name_of
import shown

TOOLS = {"powerbi": "Power BI", "tableau": "Tableau"}
PIES = {"pie": "a pie", "donut": "a ring", "treemap": "a treemap", "funnel": "a funnel"}


def kind_of(visual, by, axis_kind):
    """The dashboard's own kind of chart. Tableau says Bar for both directions, and columns are what it draws over time."""
    name = (visual or "").casefold()
    if len(by) != 1 or any(word in name for word in ("table", "matrix")):
        return "table"
    if "column" in name:
        return "column"
    if name == "bar" and axis_kind == "date":
        return "column"
    if any(word in name for word in ("line", "area")):
        return "line"
    if "bar" in name or any(word in name for word in PIES):
        return "bar"
    return "line" if axis_kind == "date" else "bar"


def parts_of(board, *, database=None, command=None, given=None):
    """Each chart's rows by its query: read from a file or with a command here, or as a connector returned them."""
    queries = {tile["id"]: tile_queries(board, tile) for tile in board.tiles.values() if tile["by"]}
    if given is None:
        rows = chart_rows(board, {sql: query for each in queries.values() for sql, (query, _) in each.items()}, database, command)
    else:
        rows = {sql: given.get(name) for name, each in asked(queries).items() for sql in [each]}
    return {name: {sql: (rows.get(sql), keys) for sql, (_, keys) in each.items()} for name, each in queries.items()}


def asked(queries):
    """One name for each query. A chart has one, unless some of its numbers were written by hand."""
    return {name if at == 0 else f"{name}.{at + 1}": sql for name, each in queries.items() for at, sql in enumerate(each)}


def to_run(board):
    queries = {tile["id"]: tile_queries(board, tile) for tile in board.tiles.values() if tile["by"]}
    names = {sql: name for name, sql in asked(queries).items()}
    return [{"id": names[sql], "sql": query} for each in queries.values() for sql, (query, _) in each.items()]


def says(board, number, place):
    tool = TOOLS.get(board.known.get("tool"), "the dashboard")
    kind, same = state(number), number.get("compared", {}).get(place)
    if place == "total":
        if kind in ("not translated", "fails"):
            return "This number couldn't be worked out on the data"
        if same is False:
            return f"{tool} shows {number['seen'] if isinstance(number['seen'], str) else formatted(number['seen'], number.get('format'))}"
        return f"The same as in {tool}" if same else f"Not compared with {tool} yet"
    if same is False:
        return number.get("apart", {}).get(place) or f"Not the same as in {tool}"
    if same:
        return f"The same as in {tool}" + ("" if place in number.get("every_part", []) else " in total, lowest and highest")
    return f"Not compared with {tool} yet"


def drawn_tile(board, tile, number):
    value = number.get("value")
    text = formatted(value, number.get("format")) if "value" in number else ""
    exact = shown.plainly(value) if "value" in number and not shown.is_share(number.get("format")) else ""
    return {"title": tile["title"] if len(tile["numbers"]) == 1 else label(number), "text": text or "–", "exact": "" if exact in text else exact,
            "note": number.get("note") or tile.get("subtitle") or "", "status": says(board, number, "total")}


def drawn_chart(board, tile, number, found):
    sql, _ = board.queries(tile).get(number["id"], (None, None))
    rows, keys = found.get(sql, (None, {}))
    axis_kind, places = axis(board, tile)
    title = tile["title"] if len(tile["numbers"]) == 1 else f"{tile['title']}: {label(number)}"
    chart = {"title": title, "kind": kind_of(tile.get("visual"), tile["by"], axis_kind), "by": list(tile["by"]), "note": tile.get("subtitle") or "",
             "status": says(board, number, tile["id"]), "parts": []}
    pie = next((name for word, name in PIES.items() if word in (tile.get("visual") or "").casefold()), None)
    if pie:
        chart["note"] = " ".join(filter(None, (chart["note"], f"The dashboard shows this as {pie}.")))
    value_key = keys.get(number["id"])
    if not rows or value_key not in rows[0]:
        chart["status"] = "This chart has no rows on the data" if rows == [] else "This chart couldn't be worked out on the data"
        return chart
    ordered, months = [], axis_kind == "date" and places == "dates" and len(rows) > 1 and all(
        (at := ordered_places(row.get("part_0"), axis_kind, places)) and at[0].day == 1 for row in rows)
    places = "months" if months else places
    for row in rows:
        amount = shown.as_number(row[value_key])
        if amount is None:
            continue
        parts = [row.get(f"part_{at}") for at in range(len(tile["by"]))]
        at = ordered_places(parts[0], axis_kind, places) if axis_kind and len(parts) == 1 else ()
        name = say_place(at[0], places) if at else ", ".join(place_text(part) or "(blank)" for part in parts)
        ordered.append((at[0] if at else None, {"name": name, "value": amount, "text": formatted(row[value_key], number.get("format"))}))
    if axis_kind and all(at is not None for at, _ in ordered):
        ordered.sort(key=lambda each: each[0])
    else:
        ordered.sort(key=lambda each: -each[1]["value"])
    chart["parts"] = [part for _, part in ordered]
    if (shown.as_number(rows[0].get("part_count")) or 0) > len(rows):
        chart["note"] = " ".join(filter(None, (chart["note"], f"Only the first {len(rows):,} parts.")))
    return chart


def spec(board, parts):
    """The whole page, and what of the dashboard isn't on it."""
    pages, missing = {}, []
    for tile in board.tiles.values():
        page = pages.setdefault(tile["page"], {"title": tile["page"], "tiles": [], "charts": []})
        for number in (board.numbers[name] for name in tile["numbers"]):
            if number.get("text"):
                missing.append({"title": tile["title"], "why": "a text, not a number"})
            elif tile["by"]:
                page["charts"].append(drawn_chart(board, tile, number, parts.get(tile["id"], {})))
            else:
                page["tiles"].append(drawn_tile(board, tile, number))
    missing += [{"title": each["title"], "why": "a list of rows"} for each in board.lists.values()]
    if not any(page["tiles"] or page["charts"] for page in pages.values()):
        raise Problem("There is no number on this dashboard to put on a page.")
    return {"title": name_of(board), "pages": list(pages.values()), "missing": missing}, missing
