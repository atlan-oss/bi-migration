"""What the dashboard showed, for a page that stands in for it: its tiles and charts with every part, from the person's data.

This says what goes on the page and draws nothing. Every number carries whether it was compared with the dashboard."""
from calendar import month_name
from datetime import date
import re

from board import Problem, label, rule_not_confirmed, state
from checks import axis, chart_rows, fingerprint
from migration_report import without_a_day
from comparisons import ordered_places, place_text, say_place, tile_queries
from page import formatted, name_of
import shown

TOOLS = {"powerbi": "Power BI", "tableau": "Tableau"}
# What this page draws in another way, and says so.
OTHERS = {"pie": "a pie", "donut": "a ring", "treemap": "a treemap", "funnel": "a funnel", "map": "a map", "scatter": "a scatter chart", "bubble": "a bubble chart", "waterfall": "a waterfall chart",
          "gauge": "a gauge", "ribbon": "a ribbon chart", "combo": "bars with a line"}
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


def day(text):
    """2026-12-29 as 29 December 2026."""
    found = date.fromisoformat(text)
    return f"{found.day} {month_name[found.month]} {found.year}"


def tool_of(board):
    return TOOLS.get(board.known.get("tool")) or board.known.get("tool_name", "the dashboard")


def says(board, number, place):
    tool = tool_of(board)
    kind, same = state(number), number.get("compared", {}).get(place)
    equal = f"Equal to {tool}, but filters are not confirmed"
    apart = f"Equal to {tool}, but from different days"
    proved = number.get("proved", {}).get(place) if same is None and kind not in ("not translated", "fails") else None
    if proved:   # newer data came in since, and the dashboard may be gone by now
        return f"The same rule as in {tool}, compared on {day(proved)}"
    if place == "total":
        if kind in ("not translated", "fails"):
            return "This number couldn't be worked out on the data"
        if same is False:
            return f"{tool} shows {number['seen'] if isinstance(number['seen'], str) else formatted(number['seen'], number.get('format'))}"
        if same and place in number.get("other_day", []) and place not in number.get("unsure", []):
            return apart
        return (equal if place in number.get("unsure", []) else f"The same as in {tool}") if same else ""
    if same is False:
        return number.get("apart", {}).get(place) or f"Not the same as in {tool}"
    if same and place in number.get("unsure", []):
        return equal
    if same and place in number.get("other_day", []):
        return apart
    if same:
        return f"The same as in {tool}" + ("" if place in number.get("every_part", []) else " in total, lowest and highest")
    return ""


def exact(value, pattern):
    """The number with the decimals it has, in the dashboard's own form, or nothing when the dashboard shows it in full."""
    text, plain = formatted(value, pattern), shown.plainly(value)
    if not pattern or shown.is_share(pattern) or shown.as_number(value) is None:
        return ""
    decimals = len(plain.partition(".")[2])
    masks = re.sub(r"^[cnp](?=[^a-z])", "", pattern).split(";")
    if decimals and re.search(r"[$€£¥₹]", pattern):
        decimals = max(decimals, 2)
    for at, mask in enumerate(masks):
        found = re.fullmatch(r"([^#0]*)[#,]*0(?:\.[0#]+)?(,*)([^#0]*)", mask)
        if found:
            masks[at] = f"{found[1]}#,##0{'.' * bool(decimals)}{'0' * decimals}{'' if found[2] else found[3]}"
    full = formatted(value, ";".join(masks))
    return "" if full == text else full


def drawn_tile(board, tile, number):
    value = number.get("value")
    if number.get("text"):   # its answer is a name, such as the best customer
        text = " ".join(str(value).split())[:200]
    else:
        text = formatted(value, number.get("format")) if "value" in number else ""
    return {"id": f"{tile['id']}.{number['id']}", "value": shown.as_number(value), "counts": number.get("meaning") or "", "sql": number.get("sql") or "",
            "title": tile["title"] if len(tile["numbers"]) == 1 else label(number), "text": text or "–", "exact": exact(value, number.get("format")) if text and not number.get("text") else "",
            "note": number.get("note") or tile.get("subtitle") or "", "status": says(board, number, "total")}


def drawn_chart(board, tile, number, found):
    sql, _ = board.queries(tile).get(number["id"], (None, None))
    rows, keys = found.get(sql, (None, {}))
    axis_kind, places = axis(board, tile)
    title = tile["title"] if len(tile["numbers"]) == 1 else f"{tile['title']}: {label(number)}"
    by = [column.replace("_", " ") for column in tile["by"]]
    words = title.replace("_", " ")
    if not re.search(r"\b(?:by|per|over)\b", words, re.I) and not any(
            re.search(rf"(?<!\w){re.escape(column)}(?!\w)", words, re.I) for column in by):
        title += " by " + ", ".join(by)
    chart = {"id": f"{tile['id']}.{number['id']}", "counts": number.get("meaning") or "", "sql": sql or "", "title": title, "kind": kind_of(tile.get("visual"), tile["by"], axis_kind), "by": list(tile["by"]), "note": tile.get("subtitle") or "",
             "status": says(board, number, tile["id"]), "parts": []}
    other = next((name for word, name in OTHERS.items() if word in (tile.get("visual") or "").casefold()), None)
    if other:
        chart["note"] = " ".join(filter(None, (chart["note"], f"The dashboard shows this as {other}.")))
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
    was, day_of = number.get("compared", {}).get(tile["id"]), number.get("proved", {}).get(tile["id"])
    seen = number.get("compared_rows", {}).get(tile["id"])
    if was is not None and (fingerprint(rows, value_key) != seen if seen else changed_since(tile.get("checked", {}).get(number["id"], {}), chart["parts"])):
        chart["status"] = f"The same rule as in {tool_of(board)}, compared on {day(day_of)}" if was and day_of else "The data has changed since this was compared"
    if (shown.as_number(rows[0].get("part_count")) or 0) > len(rows):
        chart["note"] = " ".join(filter(None, (chart["note"], f"Only the first {len(rows):,} parts.")))
    return chart


def spec(board, parts):
    """The whole page, what of the dashboard isn't on it, and which of its parts still have to be compared."""
    pages, missing, drawn = {}, [], []
    for tile in board.tiles.values():
        page = pages.setdefault(tile["page"], {"title": tile["page"], "tiles": [], "charts": []})
        for number in (board.numbers[name] for name in tile["numbers"]):
            if number.get("text") and (tile["by"] or number.get("declared_text") or not str(number.get("value") or "").strip()):
                missing.append({"title": tile["title"], "why": "a text, not a number"})
            elif tile["by"]:
                item = drawn_chart(board, tile, number, parts.get(tile["id"], {}))
                page["charts"].append(item)
                drawn.append((item, number, tile["id"]))
            else:
                item = drawn_tile(board, tile, number)
                page["tiles"].append(item)
                drawn.append((item, number, "total"))
    missing += [{"title": each["title"], "why": "a list of rows"} for each in board.lists.values()]
    missing += [{"title": page, "why": "a page that you left out"} for page in dict.fromkeys(each["page"] for each in board.known.get("set_aside", {}).get("tiles", []))]
    if not drawn:
        raise Problem("There is no number on this dashboard to put on a page.")
    tool = tool_of(board)
    waiting = {kind: [each["title"] for page in pages.values() for each in page[kind] if not each["status"]] for kind in ("tiles", "charts")}
    waiting = {kind: names for kind, names in waiting.items() if names}
    same, partial, compared, unconfirmed = 0, 0, False, False
    for item, number, place in drawn:
        status = item["status"]
        compared |= number.get("compared", {}).get(place) is not None and not status.startswith(
            ("The same rule", "The data has changed", "This chart", "This number"))
        if status.startswith(f"The same as in {tool}"):
            if not rule_not_confirmed(number):
                same += 1
                partial += status.endswith(" in total, lowest and highest")
            status = ""
        if rule_not_confirmed(number):
            unconfirmed = True
            if status.startswith("The same rule"):
                status = ""
            status = f"{status}. Rule not confirmed" if status else "Rule not confirmed"
        item["status"] = status
    states = {item["status"] for item, _, _ in drawn}
    only = min(states)
    subtitle, footer = "", []
    if same == len(drawn):
        subtitle = f"Every number here is the same as in {tool}."
    elif len(states) == 1 and only.startswith("The same rule"):
        subtitle = f"Every number here follows the same rule as in {tool}, compared on " + only.split(", compared on ", 1)[1] + "."
        for item, _, _ in drawn:
            item["status"] = ""
    elif compared:
        subtitle = f"{same} of these {len(drawn)} numbers and charts were compared with {tool} and are the same."
    elif not any(place in number.get("proved", {}) for _, number, place in drawn):
        if board.known["tool"] != "other" or all(number.get("queries") == "its own" for _, number, _ in drawn):
            footer.append(f"The formulas are the ones from {tool}.")
        footer.append(f"The numbers haven't been compared with what {tool} shows.")
    if partial:
        footer.append(f"For {partial} {'chart' if partial == 1 else 'charts'}, only the total, lowest and highest were compared.")
    if unconfirmed:
        footer.append("Some rules were worked out from a picture. They can give another number when new data comes in.")
    footer.append(from_day(board))
    return {"title": name_of(board), **({"subtitle": subtitle} if subtitle else {}), "pages": list(pages.values()), "missing": missing,
            "footer": " ".join(filter(None, footer))}, missing, waiting


def changed_since(facts, parts):
    """Whether the rows that are drawn now add up to something else than the ones that were compared."""
    values = [part["value"] for part in parts]
    now = dict(zip(("total", "low", "high"), (sum(values), min(values), max(values)))) if values else {}
    before = {fact: shown.as_number(facts.get(fact)) for fact in now}
    return any(before[fact] is not None and abs(before[fact] - value) > 1e-6 * max(1, abs(value)) for fact, value in now.items())


def from_day(board):
    if "ran_day" not in board.known:
        return ""
    asked = f" Nobody said when {tool_of(board)} was refreshed last, so the numbers it was compared with can be from another day." if any(map(without_a_day, board.numbers.values())) else ""
    return f"The numbers are from {day(board.known['ran_day'])}. This page doesn't update by itself. For newer ones, ask your AI tool in this project to refresh the dashboard." + asked
