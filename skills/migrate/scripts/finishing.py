"""The end of a move: a draft that never ran, what each metric says about its comparison, saved queries for the charts, and what Trident holds afterwards."""
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

import metric
from board import STATE, Problem, from_other_days, label, not_confirmed, rule_not_confirmed, state, titled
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
    elif from_other_days(number):
        found = {"parity": "unmeasured", "reasons": ["different_days"]}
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
    if any(each.get("compared", {}).get(place) and place in each.get("other_day", []) for each in numbers):
        return validation(board, {"parity": "unmeasured", "reasons": ["different_days"]})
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

def queries(board, workspace, without=(), coming=()):
    """One saved query for each chart whose metric is in the workspace, or is `coming` there. Returns the items, and what stays here and why."""
    items, left, titles = [], [], []
    for tile in board.tiles.values():
        if not tile["by"]:
            continue
        for sql in tile_queries(board, tile):
            shown = [board.numbers[name] for name, (own, _) in board.queries(tile).items() if own == sql]
            there = {each["id"]: each.get("in_trident", {}).get(workspace, {}).get("id") for each in shown}
            if any(map(rule_not_confirmed, shown)):
                continue
            title = titled(tile["title"] if len(tile["numbers"]) == 1 else f"{tile['title']}: {', '.join(map(label, shown))}", tile["by"])
            if tile["id"] in without or not any(there.values()) and not there.keys() & set(coming):
                continue
            if "error" in str([tile.get("checked", {}).get(each["id"], {}) for each in shown]):
                left.append({"name": title, "why": "Its query fails on the data."})
                continue
            if metric.ADDRESS.search(sql):
                left.append({"name": title, "why": "Its SQL names a person's email address, and everyone who can open the workspace would see it."})
                continue
            by = ", ".join(tile["by"])
            question = f"What is our {' and '.join(map(label, shown))} by {by}?"
            titles.append((title[:150], tile["page"][:40], tile["id"]))
            items.append({"name": "", "display_name": "", "workspace_id": workspace, "source_id": "",
                          "description": f"{title}, as {board.tool} shows it on the page {tile['page']}.", "definition": {
                              "spec_version": QUERY_SPEC, "sql": sql, "dialect": board.dialect, "question": question, "review_status": "unreviewed",
                              "analysis": {"tables": tile.get("tables", []), "dimensions": list(tile["by"]), "measures": [label(each) for each in shown]},
                              "usage_note": f"The query behind one chart of {board.known['dashboard']}. For another breakdown, use the metric itself.",
                              "extensions": chart_compared(board, tile, shown)}})
            items[-1].update(metrics=[each for each in there.values() if each], numbers=[name for name, saved in there.items() if saved or name in coming])
    by_sql = {}
    for item, title in zip(items, told_apart(titles)):
        name = f"{board.path.name[:60]}-{metric.short_name(title)}"
        item.update(name=name, display_name=title, source_id=f"bi-migration/{board.path.name}/query/{name}")
        first = by_sql.setdefault(item["definition"]["sql"], item)
        for field in ("metrics", "numbers"):
            first[field] = list(dict.fromkeys([*first[field], *item[field]]))
    return list(by_sql.values()), left


def told_apart(titles):
    """Two charts with one title are common, on two pages or even on one. Each needs a name of its own, or one of them gets lost after the save."""
    def same(names):
        return [metric.short_name(name) for name in names]
    by_title = [title for title, _, _ in titles]
    by_page = [f"{title} ({page})" if same(by_title).count(metric.short_name(title)) > 1 else title for title, page, _ in titles]
    return [f"{name} {tile}" if same(by_page).count(metric.short_name(name)) > 1 else name for name, (_, _, tile) in zip(by_page, titles)]


def to_link(sent):
    """Every query with a metric that Trident hasn't said is linked: [(query id, metric id)]."""
    return [(there, one) for there, item in sent.items() for one in item.get("metrics", []) if one not in item.get("linked", [])]


def links(sent):
    return [{"artifact_id": there, "subject_id": one, "rel_type": "uses_metric", "attributes": {"why": "The chart shows this metric, broken down.", "confidence": 1}} for there, one in to_link(sent)]


def note_links(sent, answer):
    """What registry__relate_artifacts said about each link, in the order in which they were sent."""
    said = answer.get("items", answer.get("results")) if isinstance(answer, dict) else None
    pairs = to_link(sent)
    if not pairs and isinstance(said, list):
        return []   # noted before
    if not isinstance(said, list) or len(said) != len(pairs) or not all(isinstance(each, dict) for each in said):
        raise Problem("Give what registry__relate_artifacts returned for these links, whole, as JSON on standard input.", links=links(sent))
    for (there, one), each in zip(pairs, said):
        if each.get("ok") is True or each.get("status") == "ok":
            sent[there].setdefault("linked", []).append(one)
    return links(sent)


def artifacts_in(value):
    """Every artifact with what came back of its definition, however the tool wraps it."""
    if isinstance(value, dict):
        about = value.get("metadata") if isinstance(value.get("metadata"), dict) else value
        definition, mark = about.get("definition"), about.get("definition_sha256")
        if isinstance(value.get("id"), str) and (isinstance(definition, dict) or isinstance(mark, str)):
            yield value["id"], definition if isinstance(definition, dict) else None, mark, value.get("is_released")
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


def fingerprint(definition):
    """Trident's own fingerprint of a definition (`definition_sha256`), so that one short code stands for all of it: the SQL, the filters and the source."""
    def written(value):
        if isinstance(value, dict):
            return "{" + ",".join(f"{json.dumps(key, ensure_ascii=False)}:{written(value[key])}" for key in sorted(value)) + "}"
        if isinstance(value, list):
            return "[" + ",".join(map(written, value)) + "]"
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            sign, digits, exponent = Decimal(repr(value)).normalize().as_tuple()
            return "0" if not any(digits) else f"{'-' * sign}{''.join(map(str, digits))}e{exponent}"
        return json.dumps(value, ensure_ascii=False)
    return hashlib.sha256(written(definition).encode("utf-8")).hexdigest()


def same_mark(mark, definition):
    """Trident's fingerprint, or its first 12 signs or more: nobody has to copy 64 of them, and 12 are never the same by chance."""
    return isinstance(mark, str) and len(mark) >= 12 and fingerprint(definition).startswith(mark.casefold())


def from_codes(given):
    """What was copied from the replies, as the replies have it: {"codes": {id: code}, "released": true, "not_released": [id]}."""
    held = set(given.get("not_released") or [])
    return [{"id": there, "is_released": False if there in held else given.get("released"), "metadata": {"definition_sha256": code}}
            for there, code in given["codes"].items() if isinstance(code, str) and len(code) >= 12]


def what_changes(before, now):
    """The fields of a saved metric or query that the next save changes, in words of its form."""
    ours, theirs = ({**item["definition"], "name": item.get("display_name"), "description": item.get("description"),
                     "search_text": item.get("search_text")} for item in (now, before))
    names = {"extensions": "whether it was compared", "output": "unit or type", "source": "where its data comes from", "examples": "its examples"}
    return [names.get(field, field) for field in dict.fromkeys([*ours, *theirs]) if field != "version" and ours.get(field) != theirs.get(field)]


def not_linked(item):
    return bool(set(item.get("metrics", [])) - set(item.get("linked", [])))


def read_back(sent, given):
    """What stands in Trident against what was sent, as a whole: by the fingerprint, or by a definition that came back in full. Anything less is not read."""
    reply, read = {"as_sent": [], "differs": [], "not_read": [], "not_released": [], "release_not_known": [], "not_linked": [], "ids": []}, {}
    for there, definition, mark, released in artifacts_in(given):
        read[there] = definition, mark, released
    titles = [item["display_name"].casefold() for item in sent.values()]
    for there, item in sent.items():
        name, ours = item["display_name"], item["definition"]
        if "sql" in ours and titles.count(name.casefold()) > 1:   # a metric can have the title of a chart
            name += " (the query behind the chart)"
        definition, mark, released = read.get(there, (None, None, None))
        whole = definition is not None and ours.keys() <= definition.keys()
        fields = [field for field, value in ours.items() if differs(value, definition.get(field))] if whole else []
        if whole and not fields or not whole and same_mark(mark, ours):
            reply["as_sent"].append(name)
            reply["ids"].append(there)
        elif whole or mark:
            reply["differs"].append({"name": name, "id": there, **({"fields": fields} if whole else {})})
        else:
            reply["not_read"].append(name)
            continue
        if released is not True:
            reply["not_released" if released is False else "release_not_known"].append(name)
        if not_linked(item):
            reply["not_linked"].append(name)
    if any("fields" not in each for each in reply["differs"]):
        reply["next"] = "Read each one under differs once more, whole and without select, and give that to readback: then it names the fields."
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
    return found + helper_jobs(home, {each["folder"] for each in found})


def helper_jobs(home, known):
    """Jobs that began with the link of a Power BI report: run.json with its jobs beside it, or a job whose index was never written."""
    found = []
    for path in [*sorted(home.glob("*/run.json")), *sorted(home.glob("*/*/run.json")), *sorted(home.glob("**/jobs/job_*/state.json"))] if home.is_dir() and not home.is_symlink() else ():
        folder = path.parent.relative_to(home).as_posix()
        if folder in known or any(folder.startswith(f"{each}/") for each in known) or path.is_symlink() or path.stat().st_size > 4_000_000:
            continue
        try:
            about = json.loads(path.read_text(encoding="utf-8"))
            job = path.parent / "jobs" / str(about.get("job_id")) / "state.json" if path.name == "run.json" else path
            title = json.loads(job.read_text(encoding="utf-8")).get("title") if job.is_file() and not job.is_symlink() and re.fullmatch(r"[\w-]+", job.parent.name) else None
        except (OSError, ValueError, AttributeError):
            continue
        source = about.get("source")
        if not isinstance(source, dict) or not ("job_id" in about):
            continue
        link = re.fullmatch(r"(https://app\.powerbi\.com/groups/[0-9a-fA-F-]{36}/reports/[0-9a-fA-F-]{36})(?:[/?].*)?", str(source.get("url")))
        known.add(folder)
        found.append({"folder": folder, "dashboard": str(title or "A Power BI report")[:120], **({"original": link[1]} if link else {})})
    return found
