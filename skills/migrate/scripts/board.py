"""What is known about one dashboard: its numbers, its tiles, and how far each one is. Kept in the project, in
.atlan-analytics/dashboards/<name>/dashboard.json."""
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import date
from pathlib import Path

import metric

if os.name == "nt":
    import msvcrt
else:
    import fcntl

STATE = ".atlan-analytics"
REFRESH_PAGE = ('Made by the BI Migration plugin. To refresh or change it, use its skill "migrate" (bi-migration:migrate) in this project. '
                'An edit by hand is lost at the next refresh.')
CURRENT_STEP = ContextVar("migration_step", default=None)
NAMES = {"powerbi": "Power BI", "tableau": "Tableau"}
RESULTS = ("value", "text", "error", "seen", "agrees", "compared", "apart", "open_charts", "open_total", "seen_in_charts", "accepted_difference", "every_part", "proved", "unsure", "too_rounded", "refreshed", "other_day", "compared_rows")
DECIDED = ("called", "other_names", "unit", "date", "declared_text", "note", "rows", "kept", "trident", "in_trident")   # what people and earlier steps settled about it
TESTS = {"in": "is", "eq": "is", "filter": "is", "not_in": "is not", "ne": "is not", "gt": "is more than", "lt": "is less than", "gte": "is at least",
         "lte": "is at most", "contains": "contains", "not_contains": "doesn't contain", "starts_with": "starts with", "not_starts_with": "doesn't start with"}
OPPOSITE = {"in": "not_in", "eq": "ne", "filter": "ne", "not_in": "in", "ne": "in", "contains": "not_contains", "not_contains": "contains",
            "starts_with": "not_starts_with", "not_starts_with": "starts_with", "is_null": "not_null", "not_null": "is_null"}


ADDRESS_LOGIN = re.compile(r"(//)[^/?#\s'\"<>]+@")
CREDENTIAL = re.compile(
    r"""(?ix)(?<![\w-])((?:--)?(?:[^\W_]*[_-])*(?:password|passwd|pwd|token|secret|key|user[ _-]?(?:name|id)?|uid|authorization)"""
    r"""['"]?\s*[:=]\s*|--(?:[\w]+-)*(?:password|passwd|pwd|token|secret|key|user(?:name)?|uid)\s+)"""
    r"""(?:Bearer[ \t]+)?(?:"(?:\\.|[^"\\\r\n])*"?|'(?:\\.|[^'\\\r\n])*'?|\{[^}]*\}|[^\s;,&]+)"""
)


def warehouse_message(error):
    text = ADDRESS_LOGIN.sub(r"\1[hidden]@", str(error))
    return CREDENTIAL.sub(r"\1[hidden]", text)


class Problem(Exception):
    """Something to report, with any details that help to fix it."""

    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def inside_state(project, folder):
    try:
        if folder.resolve().is_relative_to((project / STATE).resolve()):
            return
    except (OSError, RuntimeError):
        pass
    raise Problem("A migration folder points outside the project's .atlan-analytics folder.")


def load(path, otherwise=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return otherwise
    except ValueError:
        raise Problem(f"{path} cannot be read; it may hold a merge conflict. Fix the file, or move it away.") from None


def put_text(path, text):
    """Put a file in place in one go. A link of that name, which a project from someone else can hold, is replaced and never followed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".new")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        replace_file(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def replace_file(name, path):
    for _ in range(50 if os.name == "nt" else 0):
        try:
            os.replace(name, path)
            return
        except PermissionError:
            time.sleep(0.02)
    os.replace(name, path)


@contextmanager
def project_lock(project):
    path = project / STATE / ".migration.lock"
    if path.parent.is_symlink() or path.is_symlink():
        raise Problem("The project's migration folder or lock is a link.")
    path.parent.mkdir(exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "r+b") as stream:
        until = time.monotonic() + 10
        while True:
            try:
                if os.name == "nt":
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError):
                left = until - time.monotonic()
                if left <= 0:
                    raise Problem("Another chat is working on this project. Try again when it finishes.") from None
                time.sleep(min(0.02, left))
        try:
            yield
        finally:
            if os.name == "nt":
                with suppress(OSError):
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def save(path, value):
    put_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def save_dashboard(path, known):
    save(path / "dashboard.json", {"about": REFRESH_PAGE.replace("change it", "change this dashboard"),
                                  **{field: value for field, value in known.items() if field != "about"}})


def as_word(value):
    if value is None or value == "":
        return "empty"
    if isinstance(value, bool):
        return str(value).lower()
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def in_words(column, test, value, negated=False):
    """One filter, as people say it. A test that isn't known here is never put into words that could mean something else."""
    if negated:
        return in_words(column, OPPOSITE[test], value) if test in OPPOSITE else f"not ({in_words(column, test, value)})"
    if test == "one":   # a page that opens for one member at a time
        return f"one {column}"
    if test == "top_n" and isinstance(value, dict) and value.get("n"):
        by = str(value.get("by") or "").strip("[]")
        return f"{'bottom' if value.get('direction') == 'asc' else 'top'} {value['n']} {column}" + (f" by {by}" if by else "")
    if test in ("is_null", "not_null"):
        return f"{column} {'is' if test == 'is_null' else 'is not'} empty"
    if test in ("any_of", "all_of") and isinstance(value, list) and all(isinstance(each, dict) for each in value):
        return (" or " if test == "any_of" else " and ").join(in_words(column, each.get("op"), each.get("value")) for each in value)
    if test == "range" and isinstance(value, dict):
        low, high = value.get("min"), value.get("max")
        if low is not None and high is not None:
            return f"{column} is from {as_word(low)} to {as_word(high)}"
        return in_words(column, "gte" if high is None else "lte", low if high is None else high)
    values = value if isinstance(value, list) else [value]
    if test in TESTS and values and not any(isinstance(each, (dict, list)) for each in values):
        return f"{column} {TESTS[test]} {', '.join(map(as_word, values))}"
    return f"another filter on {column}"


def label(number):
    """The number's name, with the filters that a tile puts on it: the same formula with another filter is another number."""
    if number.get("called"):
        return number["called"]
    words = [in_words(each["column"], each.get("op"), each.get("value"), each.get("negated")) for each in number["filters"]]
    return number["name"] + (f" ({'; '.join(words)})" if words else "") + (f" no. {number['nth']}" if number.get("nth") else "")


def titled(title, by):
    """A chart's title, with what it is broken down by unless it says that already: "Orders by channel" where the dashboard has only "Orders"."""
    by, words = [column.replace("_", " ") for column in by], title.replace("_", " ")
    if re.search(r"\b(?:by|per|over)\b", words, re.I) or any(re.search(rf"(?<!\w){re.escape(column)}(?!\w)", words, re.I) for column in by):
        return title
    return f"{title} by {', '.join(by)}"


def tell_apart(known):
    """Two numbers with one name would become one rule."""
    seen = {}
    for number in known["numbers"]:
        number.pop("nth", None)
        name = label(number).casefold()
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1 and not number.get("called"):
            number["nth"] = seen[name]


def state(number):
    if number.get("text"):
        return "text"
    if "sql" not in number:
        return "not translated"
    if "error" in number:
        return "fails"
    if number.get("agrees") is False:
        return "differs"
    if "value" not in number:
        return "not run"
    if number.get("agrees") is None:
        return "not compared"
    if number.get("open_charts"):
        return "right in total" if number.get("compared", {}).get("total") else "right where compared"
    if number.get("open_total") or number.get("in_part"):
        return "right where compared"
    return "right"


def not_confirmed(number):
    """It is equal to the dashboard, and nobody said whether a filter was on there."""
    return bool(number.get("agrees")) and any(number.get("compared", {}).get(place) for place in number.get("unsure", []))


def rule_not_confirmed(number):
    return number.get("queries") == "written" and not number.get("confirmed")


def from_other_days(number):
    """It is equal to what the dashboard showed for another day than the data that it was compared with."""
    return bool(number.get("agrees")) and any(number.get("compared", {}).get(place) for place in number.get("other_day", []))


MOVED = ("right", "right in total", "right where compared")
NOT_CONFIRMED, OTHER_DAYS = "equal, filters not confirmed", "equal, from different days"


def moved(number):
    """It gives what the dashboard shows. One that is only equal, while nobody said whether a filter was on there, or that
    comes from another day, waits."""
    return state(number) in MOVED and not not_confirmed(number) and not from_other_days(number)


class Dashboard:
    def __init__(self, path):
        self.path, self.known = path, load(path / "dashboard.json")
        self.filters_known = True   # False while numbers are compared of which nobody said whether a filter was on
        self.refreshed = None   # the day of the dashboard's own data, when someone said it
        if "asks_about_filters" not in self.known:   # an earlier version compared these, and never asked
            for each in self.known["numbers"]:
                places = [place for place, same in each.get("compared", {}).items() if same]
                if places or each.pop("proved", None):
                    each.pop("proved", None)
                    each["unsure"] = list(dict.fromkeys([*each.get("unsure", []), *places]))
            self.known["asks_about_filters"] = True
        self.numbers = {each["id"]: each for each in self.known["numbers"]}
        self.tiles = {each["id"]: each for each in self.known["tiles"]}
        self.lists = {each["id"]: each for each in self.known.get("lists", [])}
        self.tool, self.dialect = NAMES.get(self.known["tool"]) or self.known["tool_name"], self.known["dialect"]
        for row in [*self.numbers.values(), *self.lists.values(), *(facts for tile in self.tiles.values() for facts in tile.get("checked", {}).values())]:
            if "error" in row:
                row["error"] = warehouse_message(row["error"])

    def save(self):
        if CURRENT_STEP.get():
            self.known["step"] = CURRENT_STEP.get()
        save_dashboard(self.path, self.known)

    def one(self, name):
        if name in self.numbers:
            return self.numbers[name]
        named = [each for each in self.numbers.values() if label(each).casefold() == str(name).casefold()]
        if len(named) != 1:
            raise Problem(f"There is no number {name}.", numbers=[f"{each['id']} {label(each)}" for each in self.numbers.values()][:80])
        return named[0]

    def tiles_with(self, number):
        return [tile for tile in self.tiles.values() if number["id"] in tile["numbers"]]

    def charts_of(self, number):
        """The tiles that break this number down."""
        return [tile for tile in self.tiles_with(number) if tile["by"]]

    def shown_at(self, number):
        """Where the dashboard shows this number, so where it can be compared: by itself, and in each chart. One that only charts show has
        no total of its own there. One that is on no tile can still be asked for."""
        tiles = self.tiles_with(number)
        alone = not number.get("by") and (not tiles or any(not tile["by"] for tile in tiles))
        return ["total"] * alone + [tile["id"] for tile in tiles if tile["by"]]

    def update_verdict(self, number):
        compared = {place: same for place, same in number.get("compared", {}).items() if place == "total" or place in self.tiles}   # what was found on a page that is left out stays, and doesn't count
        for field in ("agrees", "open_charts", "open_total", "in_part", "in_part_at"):
            number.pop(field, None)
        found = [same for place, same in compared.items() if same is not None and not (number.get("by") and place == "total")]
        if found:
            number["agrees"] = all(found)
            still_open = [place for place in self.shown_at(number) if compared.get(place) is None]
            number["open_charts"] = [place for place in still_open if place != "total"]
            if "total" in still_open:
                number["open_total"] = True
            part = [place for place, same in compared.items() if same and place in self.tiles and place not in number.get("every_part", [])]
            if part:
                number.update(in_part=True, in_part_at=part)   # only the total, the lowest and the highest of a chart: two others can have changed places
        if number.get("agrees") is not False:
            number.pop("accepted_difference", None)
        for place, same in compared.items():   # the day on which the rule gave the dashboard's number, which newer data doesn't undo
            if same and place not in (*number.get("unsure", []), *number.get("other_day", [])):
                number.setdefault("proved", {}).setdefault(place, date.today().isoformat())
            elif same is False:
                number.get("proved", {}).pop(place, None)

    def queries(self, tile):
        """The query for each number on a tile, and what the number is called in it. One written by hand comes before the translation."""
        return {**{number: (tile["sql"], called) for number, called in tile.get("values", {}).items()},
                **{number: (sql, "v") for number, sql in tile.get("written", {}).items()}}

    def places(self, number):
        return [f"{tile['page']}: {tile['title']}" for tile in self.tiles_with(number)]

    def counts(self):
        found = {}
        for number in self.numbers.values():
            kind = state(number)
            if kind in MOVED and not moved(number):
                kind = NOT_CONFIRMED if not_confirmed(number) else OTHER_DAYS
            found[kind] = found.get(kind, 0) + 1
        return found


def dashboards(project):
    return {path.parent.name: path.parent for path in sorted((project / STATE).glob("dashboards/*/dashboard.json"))}


def current_path(project, name):
    found = dashboards(project)
    if name and metric.short_name(name) in found:
        return found[metric.short_name(name)]
    if len(found) == 1 and not name:
        return next(iter(found.values()))
    raise Problem("Say which dashboard, with --dashboard NAME." if found else "No dashboard has been read here yet. Start with: read FILE_OR_LINK",
                  dashboards=list(found))


def current(project, name):
    path = current_path(project, name)
    inside_state(project, path / "dashboard.json")
    return Dashboard(path)


def renamed(sql, was, now, tables):
    """The query with one table, or the place of several, called by its new name. What stands in quotes as a text stays."""
    found = list(metric.TOKENS.finditer(sql))
    words, parts, last = [metric.bare(each[0]).casefold() for each in found], [], 0
    wanted = [word for part in was for word in (part, ".")][:-1]
    for at in range(len(found) - len(wanted) + 1):
        ends = at + len(wanted)
        inside = words[ends:ends + 1] == ["."]
        whole = len(was) > 1 or inside and any(each.startswith(f"{was[0]}.{''.join(words[ends + 1:ends + 2])}") for each in tables)
        if words[at:ends] == wanted and words[at - 1:at] != ["."] and whole:
            parts += [sql[last:found[at].start()], now]
            last = found[ends - 1].end()
    return "".join([*parts, sql[last:]])


def rename_tables(known, moved, asked=None):
    """The dashboard names tables that have another place now. Every query asks for them there."""
    rows = [*known["numbers"], *known["tiles"], *known.get("lists", [])]
    tables = sorted({name for row in rows for name in row.get("tables", [])})
    plain = [".".join(metric.bare(part) for part in name.split(".")).casefold() for name in tables]
    for old, new in moved.items():
        was = [metric.bare(part.strip()).casefold() for part in old.split(".")]
        before = json.dumps(rows)
        for row in rows:
            if row.get("sql"):
                row["sql"] = renamed(row["sql"], was, new, plain)
            if row.get("tables"):
                row["tables"] = [renamed(name, was, new, plain) for name in row["tables"]]
        if json.dumps(rows) == before and (asked is None or old in asked):
            raise Problem(f"No table of this dashboard is called {old}, or is inside it.", tables=tables[:50])


DATE_PART = re.compile(r"(YEAR|QUARTER|MONTH|WEEK|WEEKDAY|DAY|HOUR|MINUTE|SECOND)(-TRUNC)?\((.+)\)", re.S)


def name_date_parts(known):
    """Tableau calls the months of a chart MONTH-TRUNC(order_date), and the twelve months of any year MONTH(order_date). Here they are
    order_date month, and order_date month of the year."""
    if known["tool"] != "tableau":
        return

    def named(name):
        found = DATE_PART.fullmatch(name)
        if not found:
            return name, None
        part, whole, field = found[1].lower(), found[2] or found[1] == "YEAR", found[3]
        if whole:
            return f"{field} {part}", "date" if part not in ("hour", "minute", "second") else "datetime"
        return f"{field} " + {"weekday": "day of the week", "day": "day of the month", "hour": "hour of the day"}.get(
            part, f"{part} of the {'year' if part in ('quarter', 'month', 'week') else 'hour' if part == 'minute' else 'minute'}"), "int64"
    for tile in [*known["tiles"], *known.get("lists", [])]:
        tile["by"] = [named(each)[0] for each in tile["by"]]
    for table in known["tables"]:
        table["columns"] = {named(name)[0]: named(name)[1] or kind for name, kind in table["columns"].items()}


def with_their_breakdown(known):
    """Some formulas only mean something in a breakdown, such as a rank, a share of the total or a running total. When the dashboard shows one
    only that way, its rule is the query of that chart: on its own, a running total is the total."""
    for number in known["numbers"]:
        tiles = [each for each in known["tiles"] if number["id"] in each["numbers"]]
        chart = min((each for each in tiles if each["by"] and number["id"] in each.get("values", {})), key=lambda each: len(each["numbers"]), default=None)
        in_another_way = chart and "sql" in number and number.get("looks_around") and not only_broken_down(number, chart)
        if in_another_way and not all(each["by"] for each in tiles):   # it is on a card too, so it has a value of its own
            number["in_another_way"] = chart["id"]
        elif chart and ("sql" not in number or in_another_way):
            number.pop("why", None)
            number.update(sql=chart["sql"], by=chart["by"], tile=chart["id"], notes=chart["notes"], tables=chart["tables"])
            if len(chart["values"]) > 1:
                number["column"] = chart["values"][number["id"]]


def only_broken_down(number, chart):
    """Whether the chart's query is the number's own with a breakdown added, so that anyone can break it down in the same way."""
    def told(sql, called):
        parts = dict(metric.clauses(sql))
        named = [text for text, name in map(metric.without_alias, metric.pieces(parts.get("SELECT", ""), ",")) if metric.bare(name or text) == metric.bare(called)]
        return "".join("".join(named[:1]).split()), "".join(parts.get("FROM", "").split())
    own, there = told(number["sql"], number["values"][number["id"]]), told(chart["sql"], chart["values"][number["id"]])
    return own[0] == there[0] and there[1].startswith(own[1])


def carry_over(known, before):
    """The dashboard was read before. What was decided, written and compared stays for whatever is still the same. Both can count their
    numbers and tiles in another order, so everything is matched by what it is. Returns what changed."""
    def key(number):
        return number["name"], json.dumps(number["filters"], sort_keys=True)

    known.update({field: before[field] for field in ("ran_on", "ran_day", "one_row_each", "rebuilt", "on_the_page", "claude", "artifact", "asks_about_filters", "read_back", "offered", "trident_mentioned") if field in before})
    old, pairs = {key(each): each for each in before["numbers"]}, {}
    since = {"new": [], "changed": [], "translated_anew": [], "charts": [], "gone": []}
    for number in known["numbers"]:
        was = old.pop(key(number), None)
        if was is None:
            since["new"].append(label(number))
            continue
        pairs[was["id"]] = was, number
        number.update({field: was[field] for field in DECIDED if field in was})
        if number.get("declared_text"):
            number["text"] = True
        if was.get("formula") != number.get("formula"):
            since["changed"].append({"number": label(number), "before": was.get("formula"), "now": number.get("formula")})
        elif was.get("meaning"):
            number["meaning"] = was["meaning"]
            if was.get("inherited_meaning"):
                number["inherited_meaning"] = was["inherited_meaning"]
    same_origin = known.get("queries") == before.get("queries")
    same = {name for name, (was, number) in pairs.items()
            if (was.get("formula"), was["instead_of"] if was.get("written") else was.get("sql")) == (number.get("formula"), number.get("sql"))
            and (same_origin or was.get("sql") == number.get("sql"))}
    tiles, still, changed_charts = {}, {}, set()
    for tile in before["tiles"]:
        there = tile["page"], tile["title"], tuple(tile["by"]), frozenset(pairs[each][1]["id"] if each in pairs else None for each in tile["numbers"])
        tiles.setdefault(there, []).append(tile)
    for tile in known["tiles"]:
        found = tiles.get((tile["page"], tile["title"], tuple(tile["by"]), frozenset(tile["numbers"])), [])
        was = found.pop(0) if found else {}
        other_sql = any(was.get("written", {}).get(name) != tile["written"][pairs[name][1]["id"]]
                        for name in was.get("numbers", []) if name in pairs and pairs[name][1]["id"] in tile.get("written", {}))
        if not was or was.get("sql") != tile.get("sql") or other_sql:
            if tile["by"] and set(tile["numbers"]) <= {number["id"] for _, number in pairs.values()}:
                since["charts"].append(f"{tile['page']}: {tile['title']} by {', '.join(tile['by'])}")
            if tile["by"]:
                changed_charts.update(tile["numbers"])
            continue
        still[was["id"]] = tile["id"]
        for field in ("checked", "written"):
            kept = {pairs[name][1]["id"]: value for name, value in was.get(field, {}).items() if name in same}
            tile.update({field: kept} if kept else {})
    for name in same:
        was, number = pairs[name]
        if was.get("tile") and was["tile"] not in still:   # its only chart is another one now
            continue
        for field in ("why", "by", "tile", "column", "in_another_way") if was.get("written") else ():
            number.pop(field, None)
        number.update({field: was[field] for field in ("sql", "by", "written", "instead_of", *RESULTS) if field in was and (was.get("written") or field in RESULTS)})
        if same_origin and "queries" in was:
            number["queries"] = was["queries"]
            if was.get("confirmed") and number["id"] not in changed_charts:
                number["confirmed"] = True
        if was.get("written") and was.get("tile"):
            number["tile"] = still[was["tile"]]
        for field in ("compared", "apart", "seen_in_charts", "proved", "refreshed", "compared_rows"):
            if field in was:
                number[field] = {still.get(place, place): found for place, found in was[field].items() if place == "total" or place in still}
        places = [still[place] for place in was.get("every_part", []) if place in still]
        number.pop("every_part", None)
        if places:
            number["every_part"] = places
        for field in ("unsure", "other_day"):
            places = [still.get(place, place) for place in was.get(field, []) if place == "total" or place in still]
            number.pop(field, None)
            if places:
                number[field] = places
        if any(place != "total" and place not in still and verdict is False for place, verdict in was.get("compared", {}).items()):
            number.pop("accepted_difference", None)
    ran = {(each["title"], each.get("sql")): each for each in before.get("lists", [])}
    for each in known.get("lists", []):
        each.update({field: value for field, value in ran.get((each["title"], each.get("sql")), {}).items() if field == "rows"})
    since["translated_anew"] = [label(number) for name, (was, number) in pairs.items() if name not in same and was.get("formula") == number.get("formula")]
    since["gone"] = [label(each) for each in old.values()]
    return {field: names for field, names in since.items() if names}


def without_empty_rows_clause(sql):
    """A tile leaves out the rows where its number is empty, with HAVING ... IS NOT NULL. A metric has no rows to leave out."""
    found = metric.clauses(sql)
    kept = []
    for name, text in found:
        if name == "HAVING":
            text = without_null_tests(text)
        if text or name != "HAVING":
            kept.append((name, text))
    return "\n".join(f"{name} {text}" for name, text in kept) if kept != found else sql


def without_null_tests(text):
    whole = unwrapped(text)
    if hides_empty_rows(whole):
        return ""
    if len(metric.pieces(whole, "OR")) > 1:
        return text
    parts = metric.pieces(whole, "AND")
    if len(parts) == 1:
        return text
    kept = list(map(without_null_tests, parts))
    return " AND ".join(filter(None, kept)) if kept != parts else text


def unwrapped(text):
    """Without the brackets around it all."""
    while [token[0] for token in metric.tokens(text)] == ["(", ")"] and not re.match(r"\s*\(\s*SELECT\b", text, re.I):
        text = text.strip()[1:-1].strip()
    return text


def hides_empty_rows(having):
    for part in metric.pieces(unwrapped(having), "OR"):
        words = [token[0].upper() for token in metric.tokens(unwrapped(part))]
        if words[-3:] != ["IS", "NOT", "NULL"] or set(words[:-3]) & {"AND", "OR", "NOT", "IS", "BETWEEN", "IN", "LIKE", "=", "<", ">"}:
            return False
    return True


def parts_of(sql):
    try:
        return metric.split(without_empty_rows_clause(sql), "v")
    except metric.NotAMetric as error:
        raise Problem(str(error).replace('Say which, such as "value": ', "Call that one v, and not ")) from None


def on_its_own(sql, name):
    """The query for one number, without a breakdown."""
    parts = parts_of(sql)
    return metric.statement({**parts, "selected": [(unwrapped(parts["selected"][parts["value"]][0]), name)], "group": None})


def by_itself(number, name):
    """The query for a number that has no breakdown. One that isn't the plain kind runs as it is."""
    try:
        return on_its_own(number["sql"], name)
    except Problem:
        called = number.get("values", {}).get(number["id"])
        if not called:
            raise
        return f"SELECT q.{called} AS {name}\nFROM (\n{number['sql'].strip().rstrip(';')}\n) q"
