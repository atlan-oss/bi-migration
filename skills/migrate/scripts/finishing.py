"""The end of a move: a draft that never ran, what each metric says about its comparison, saved queries for the charts, and what Trident holds afterwards."""
import json
import re
from pathlib import Path

import metric
from board import STATE, Problem, label, not_confirmed, state
from comparisons import tile_queries

QUERY_SPEC = "1.0-draft.1"


# ---------------------------------------------------------------- a draft

def draft(board):
    """Everything that was translated, for someone who doesn't want to run anything now."""
    lines = [f"# {board.known['dashboard']}: a draft that never ran", "",
             f"Written from the formulas in {board.tool}. No query ran on any data, and nothing was compared with the dashboard. So no number here is known to be right.", ""]
    for number in board.numbers.values():
        if number.get("text"):
            continue
        lines += [f"## {label(number)}", "", number.get("meaning") or "No meaning written yet.", ""]
        lines += [f"Formula: `{' '.join(number['formula'].split())}`", ""] if number.get("formula") else []
        lines += ["```sql", number["sql"].replace("```", "'''"), "```", ""] if "sql" in number else [f"Not translated: {number.get('why', '')[:300]}", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- what a metric says about its comparison

def compared_with_the_dashboard(board, number):
    """In the place where Atlan's tools look for it, so that an answer can say that a number was never compared."""
    if state(number) == "differs":
        found = {"parity": "failed", "reasons": ["accepted_difference"]}
    elif not number.get("agrees"):
        found = {"parity": "unmeasured", "reasons": ["independent_reference_not_compared"]}
    elif not_confirmed(number):
        found = {"parity": "unmeasured", "reasons": ["filters_not_confirmed"]}
    else:
        places = {"right": "everywhere", "right in total": "in total", "right where compared": "in part"}
        found = {"parity": "matched", "reasons": [], "scope": places[state(number)], "on": max(number.get("proved", {}).values(), default="")}
    return validation(board, found)


def validation(board, found):
    return {"atlan_analytics": {"dashboard_validation": {**found, "compared_with": board.tool}}}


def chart_compared(board, tile, numbers):
    """What a saved query says: only its own chart counts, not the number's total."""
    place = tile["id"]
    same = [None if place in each.get("unsure", []) else each.get("compared", {}).get(place) for each in numbers]
    days = [each.get("proved", {}).get(place) for each in numbers]
    if False in same:
        return validation(board, {"parity": "failed", "reasons": ["accepted_difference"]})
    if any(place in each.get("unsure", []) for each in numbers):
        return validation(board, {"parity": "unmeasured", "reasons": ["filters_not_confirmed"]})
    if not all(one or day for one, day in zip(same, days)):
        return validation(board, {"parity": "unmeasured", "reasons": ["independent_reference_not_compared"]})
    every = all(place in each.get("every_part", []) for each in numbers)
    return validation(board, {"parity": "matched", "reasons": [], "scope": "every part" if every else "in total, lowest and highest", "on": max(filter(None, days), default="")})


# ---------------------------------------------------------------- a name in Trident

def next_name(names, base):
    """Trident keeps a name for what was archived, and says only "conflict". What people see stays, the address gets a number."""
    names[base] = f"{base}-{int(names[base].rsplit('-', 1)[1]) + 1 if base in names else 2}"


def under_its_name(item, names):
    if name := names.get(item["name"]):
        item["source_id"], item["name"] = item["source_id"][:-len(item["name"])] + name, name
    return item


# ---------------------------------------------------------------- the saved queries

def queries(board, workspace, without=()):
    """One saved query for each chart whose metric is in the workspace. Returns the items, and what stays here and why."""
    items, left, names = [], [], set()
    for tile in board.tiles.values():
        if not tile["by"]:
            continue
        for sql in tile_queries(board, tile):
            shown = [board.numbers[name] for name, (own, _) in board.queries(tile).items() if own == sql]
            there = {each["id"]: each.get("in_trident", {}).get(workspace, {}).get("id") for each in shown}
            title = tile["title"] if len(tile["numbers"]) == 1 else f"{tile['title']}: {', '.join(map(label, shown))}"
            if tile["id"] in without or not any(there.values()):
                continue
            if "error" in str([tile.get("checked", {}).get(each["id"], {}) for each in shown]):
                left.append({"name": title, "why": "Its query fails on the data."})
                continue
            if metric.ADDRESS.search(sql):
                left.append({"name": title, "why": "Its SQL names a person's email address, and everyone who can open the workspace would see it."})
                continue
            name = f"{board.path.name[:60]}-{metric.short_name(title)}"
            while name in names:
                name += f"-{tile['id']}"
            names.add(name)
            by = ", ".join(tile["by"])
            question = f"What is our {' and '.join(map(label, shown))} by {by}?"
            items.append({"name": name, "display_name": title[:200], "workspace_id": workspace, "source_id": f"bi-migration/{board.path.name}/query/{name}",
                          "description": f"{title}, as {board.tool} shows it on the page {tile['page']}.", "definition": {
                              "spec_version": QUERY_SPEC, "sql": sql, "dialect": board.dialect, "question": question, "review_status": "unreviewed",
                              "analysis": {"tables": tile.get("tables", []), "dimensions": list(tile["by"]), "measures": [label(each) for each in shown]},
                              "usage_note": f"The query behind one chart of {board.known['dashboard']}. For another breakdown, use the metric itself.",
                              "extensions": chart_compared(board, tile, shown)}})
            items[-1]["metrics"] = [each for each in there.values() if each]
    return items, left


def links(sent):
    return [{"artifact_id": there, "subject_id": metric_id, "rel_type": "uses_metric", "attributes": {"why": "The chart shows this metric, broken down.", "confidence": 1}}
            for there, item in sent.items() for metric_id in item.get("metrics", [])]


# ---------------------------------------------------------------- reading back

def artifacts_in(value):
    """Every artifact with its definition, however the tool wraps it."""
    if isinstance(value, dict):
        definition = (value.get("metadata") or {}).get("definition") if isinstance(value.get("metadata"), dict) else value.get("definition")
        if isinstance(value.get("id"), str) and isinstance(definition, dict):
            yield value["id"], definition, value.get("is_released")
        for each in value.values():
            yield from artifacts_in(each)
    elif isinstance(value, list):
        for each in value:
            yield from artifacts_in(each)
    elif isinstance(value, str) and value[:1] in "{[" and len(value) > 1:
        try:
            yield from artifacts_in(json.loads(value))
        except ValueError:
            pass


def differs(ours, theirs):
    """Whether anything that we sent stands there in another way. What Trident adds by itself is no difference."""
    if isinstance(ours, dict):
        return not isinstance(theirs, dict) or any(differs(value, theirs.get(key)) for key, value in ours.items())
    if isinstance(ours, list):
        return not (isinstance(theirs, list) and len(ours) == len(theirs)) and bool(ours or theirs) or any(differs(*each) for each in zip(ours, theirs or []))
    return ours != theirs


DECIDES = ("formula", "mandatory_filters", "version", "question")   # what makes a number another number. The file as a whole arrived whole, or Trident refuses it.


def read_back(sent, given):
    """`given` has some of the fields that decide a number. Those are compared, and one that came back without any of them counts as not read."""
    reply, read = {"as_sent": [], "differs": [], "not_read": [], "not_released": []}, {}
    for there, definition, released in artifacts_in(given):
        read[there] = definition, released
    for there, item in sent.items():
        name = item["display_name"]
        if there not in read or not any(field in read[there][0] for field in DECIDES):
            reply["not_read"].append(name)
            continue
        definition, released = read[there]
        fields = [field for field, value in item["definition"].items() if field in definition and differs(value, definition[field])]
        if fields:
            reply["differs"].append({"name": name, "fields": fields})
        else:
            reply["as_sent"].append(name)
        if released is False:
            reply["not_released"].append(name)
    return reply


# ---------------------------------------------------------------- jobs of the plugin that came before

def earlier_jobs(project):
    """What the plugin before this one left in the project: the dashboard, and its original file when that is still there. Their results aren't taken over:
    they lack what a comparison needs here, and would look checked."""
    found = []
    home = project / STATE
    for folder in sorted(home.iterdir()) if home.is_dir() and not home.is_symlink() else ():
        facts = next(iter(sorted(folder.glob("engine*/bi_facts.json"))), None) if folder.is_dir() and folder.name != "dashboards" and not folder.is_symlink() else None
        try:
            about = json.loads(facts.read_text(encoding="utf-8")) if facts and facts.stat().st_size < 50_000_000 else None
        except (OSError, ValueError):
            about = None
        if isinstance(about, dict):
            source = str(about.get("source_file") or "")
            there = bool(re.search(r"\.(?:pbit|pbix|pbip|bim|rdl|twbx?)$", source, re.I))
            try:
                there = there and Path(source).is_file()
            except OSError:
                there = False
            found.append({"folder": folder.name, "dashboard": str(about.get("model_name") or folder.name)[:120], **({"original": source} if there else {})})
    return found
