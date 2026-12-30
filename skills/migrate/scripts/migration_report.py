"""Summaries of what a dashboard contains and how its numbers were checked."""
import metric
import shown
from datetime import date

from board import MOVED, label, from_other_days, moved as has_moved, not_confirmed, state

CHART_COMPARISON = ("For each chart we compare how many parts it has, their total, the lowest and highest and where they are. "
                    "For dates and numbers a check of their order finds most values that stand in the wrong place. "
                    "With an exported chart, every value can be compared.")


def refusal_sentence(why):
    """The engine's reason where it wrote one for a person: a full sentence. Its other reasons name a rule or a function."""
    return why if why.endswith(".") and " " in why and "\n" not in why and not why.startswith("measure ") else None


def summary(board):
    numbers, pages = list(board.numbers.values()), {}
    for tile in board.tiles.values():
        count = pages.setdefault(tile["page"], {"page": tile["page"], "tiles": 0, "translated": 0})
        count["tiles"] += 1
        count["translated"] += "sql" in tile
    left = [{"id": each["id"], "name": label(each), "why": refusal_sentence(each["why"]) or each["why"][:200],
             "on_tiles": len(board.tiles_with(each))} for each in numbers if "why" in each and not each.get("text")]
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


def shows_a_value(number):
    """A running total or a share has no value of its own: what its parts add up to means nothing."""
    return number.get("value") is not None and not number.get("by")


def how_it_differs(board, number):
    if number.get("text"):   # it can be a customer's name, and stays out of the conversation
        return "It gives another text than the dashboard"
    if number["compared"].get("total") is False and not number.get("by"):
        return "Gives {} on the data, and {} on the dashboard".format(*shown.side_by_side(number.get("value"), number.get("seen"), number.get("format")))
    tile = next(board.tiles[key] for key, same in number["compared"].items() if same is False and key in board.tiles)
    start = "The total is the same as on the dashboard, but not by" if number["compared"].get("total") else "Not the same by"
    why = number.get("apart", {}).get(tile["id"])
    if why and why.startswith("The same total,"):
        return why
    return f"{start} {', '.join(tile['by'])} ({tile['title']})" + (f": {why}" if why else "")


def chart_match(number, place):
    return "every value matches" if place in number.get("every_part", []) else "the total, lowest and highest match"


def how_it_was_checked(board, number):
    if not number.get("agrees"):
        return "not compared with the dashboard"
    compared = number["compared"]
    checked = [f"{board.tiles[place]['title']}: {chart_match(number, place)}" for place, same in compared.items() if place in board.tiles and same]
    if compared.get("total"):
        checked.insert(0, "the same in total" if checked or number.get("open_charts") else "the same")
    if number.get("open_total"):
        checked.append("total wasn't compared")
    if number.get("open_charts"):
        checked.append(f"not compared by {', '.join(board.tiles[number['open_charts'][0]]['by'])}")
    if from_other_days(number):
        checked.append("the dashboard's number is from another day")
    if not_confirmed(number):
        checked.append("filters on the dashboard were not confirmed")
    return ", ".join(checked)


def in_a_sentence(board, number):
    """For whoever reads only the rule, such as another AI tool."""
    tool = board.tool if board.tool != "a dashboard" else "the dashboard"
    if state(number) == "differs":
        return f"Differs from {tool}. {how_it_differs(board, number).rstrip('.')}."
    if not number.get("agrees"):
        return f"Never compared with {tool}."
    if not_confirmed(number):
        return f"Equal to {tool}, but nobody said whether a filter was on there, so it isn't confirmed."
    if from_other_days(number):
        theirs = sorted(date.fromisoformat(number["refreshed"][place]) for place in number["other_day"])[0]
        return f"Equal to {tool}, but its number is from {theirs.day} {theirs:%B %Y} and this one is from another day, so it isn't confirmed."
    days = sorted(number.get("proved", {}).values())
    day = date.fromisoformat(days[-1]) if days else None
    seen = sorted({date.fromisoformat(each) for each in number.get("refreshed", {}).values()})
    when = "Nobody said when the dashboard was refreshed last." if without_a_day(number) or not seen else f"The dashboard was refreshed last on {seen[0].day} {seen[0]:%B %Y}."
    return f"Compared with {tool}{f' on {day.day} {day:%B %Y}' if day else ''}: {how_it_was_checked(board, number)}. {when}"


def without_a_day(number):
    """It gave what the dashboard showed, and nobody said from when that was."""
    return any(same and place not in number.get("refreshed", {}) for place, same in number.get("compared", {}).items())


def before_switching_off(board):
    """What is still open before someone can do without the dashboard. Only an empty list means that nothing is."""
    numbers = [each for each in board.numbers.values() if not each.get("text")]
    def names(found):
        found = list(found)
        return ", ".join(found[:5]) + (f" and {len(found) - 5} more" if len(found) > 5 else "")
    charts = [f"{tile['title']} by {', '.join(tile['by'])}" for tile in board.tiles.values() if tile["by"] and any(
        board.numbers[name].get("compared", {}).get(tile["id"]) is None or tile["id"] in board.numbers[name].get("in_part_at", []) for name in tile["numbers"] if name in board.numbers and has_moved(board.numbers[name]))]
    rest = [label(each) for each in numbers if not has_moved(each)]
    undated = [label(each) for each in numbers if has_moved(each) and without_a_day(each)]
    said = [*([f"These numbers haven't moved: {names(rest)}."] if rest else []), *([f"In these charts, not every value was compared: {names(charts)}."] if charts else []),
            *([f"Nobody said when {board.tool} was refreshed last for: {names(undated)}."] if undated else []),
            *([f"{len(board.lists)} list{'s' * (len(board.lists) != 1)} of rows {'is' if len(board.lists) == 1 else 'are'} not on the new page."] if board.lists else [])]
    return said


def comparison_scope(counts):
    full, total, parts = (counts.get(kind, 0) for kind in MOVED)
    if not (total or parts):
        return ""
    lines = [f"{full} {'gives the same everywhere it appears' if full == 1 else 'give the same everywhere they appear'}."]
    if total:
        lines.append(f"{total} {'gives the same in total. At least one chart still needs comparison.' if total == 1 else 'give the same in total. Their charts still need comparison.'}")
    if parts:
        lines.append(f"{parts} {'matches' if parts == 1 else 'match'} where compared. More comparisons are needed.")
    return " ".join(lines)


def what_moved(board, gone=()):
    """The list a person can hand on: every number on the dashboard, and what became of it."""
    def cell(text):
        return " ".join(str("" if text is None else text).split()).replace("|", "\\|")

    def table(numbers, columns):
        return ["", "| " + " | ".join(name for name, _ in columns) + " |", "|" + "---|" * len(columns),
                *("| " + " | ".join(cell(fill(each)) for _, fill in columns) + " |" for each in numbers), ""]
    numbers = [each for each in board.numbers.values() if not each.get("text")]
    texts = [label(each) for each in board.numbers.values() if each.get("text")]
    moved, unsure, other, waiting, anyway, rest = [], [], [], [], [], []
    for each in numbers:
        kind = state(each)
        if each.get("kept") and kind in MOVED:
            (moved if has_moved(each) else unsure if not_confirmed(each) else other).append(each)
        elif each.get("kept") and kind in ("not compared", "not run"):
            waiting.append(each)
        elif each.get("kept") and kind == "differs" and each.get("accepted_difference"):
            anyway.append(each)
        else:
            rest.append(each)
    name, meaning = ("Number", label), ("What it is", lambda each: each.get("meaning"))
    where = ("Where", lambda each: "; ".join(board.places(each)[:3]) or "on no tile")
    data = ("On the data", lambda each: shown.plainly(each["value"], each.get("format")) if shows_a_value(each) else f"by {', '.join(each['by'])}" if each.get("by") else None)
    why = {"differs": lambda each: how_it_differs(board, each), "fails": lambda each: "Its query fails: " + each["error"][:200],
           "not run": lambda each: "Has not run on the data", "not translated": lambda each: refusal_sentence(each["why"]) or each["why"][:200],
           "not compared": lambda each: "Its SQL is written by hand, and not compared with the dashboard yet",
           **{kind: lambda each: "Another rule here has this name" for kind in MOVED}}
    scope = comparison_scope({kind: sum(state(each) == kind for each in moved) for kind in MOVED})
    lines = [f"# {board.known['dashboard']}: what moved", "",
             f"{len(moved)} of {len(numbers)} numbers moved from {board.tool}" +
             (f". {scope}" if scope else ": they give what the dashboard shows." if moved else ".") + f" Read on {board.known['read_on']}.", ""]
    if any(tile["by"] for tile in board.tiles.values()):
        lines += [CHART_COMPARISON, ""]
    if moved:
        lines += ["## Moved", *table(moved, [name, meaning, where, data, ("Compared with the dashboard", lambda each: how_it_was_checked(board, each))])]
    if unsure:
        lines += ["## Equal, but filters are not confirmed", "", f"With another filter on in {board.tool}, an equal number can be chance. They count as moved once someone says that none was on.",
                  *table(unsure, [name, meaning, where, data, ("Compared with the dashboard", lambda each: how_it_was_checked(board, each))])]
    if other:
        lines += ["## Equal, but from different days", "", f"The number in {board.tool} is from another day than the data here. They count as moved once both are from the same day.",
                  *table(other, [name, meaning, where, data, ("Compared with the dashboard", lambda each: how_it_was_checked(board, each))])]
    if waiting:
        lines += ["## Kept, but not compared with the dashboard yet", *table(waiting, [name, meaning, where, data])]
    if anyway:
        lines += ["## Kept because someone asked, although it differs", *table(anyway, [name, meaning, where, ("How it differs", lambda each: how_it_differs(board, each))])]
    if rest:
        lines += ["## Not moved", *table(rest, [name, where, ("Why", lambda each: why[state(each)](each)), ("Its formula", lambda each: each.get("formula"))])]
    if gone:
        lines += ["## Still kept, though gone from the dashboard", *table(gone, [("Rule", str)])]
    if board.lists:
        lines += ["## Lists of rows", "", "They show rows and no number, so there is nothing to compare. Each query is in the folder `lists`, beside this file.",
                  *table(board.lists.values(), [("List", lambda each: each["title"]), ("Columns", lambda each: ", ".join(each["by"])),
                                                ("Query", lambda each: "couldn't be translated: " + each["why"] if "why" in each else "fails: " + each["error"][:200] if "error" in each else
                                                 f"{metric.short_name(each['title'])}.sql" + (f", {each['rows']} rows" if "rows" in each else ", has not run"))])]
    if texts:
        lines += ["## Not numbers", "", "Titles, labels and fixed values, which have nothing to work out from the data: " + ", ".join(texts) + ".", ""]
    return "\n".join(lines)
