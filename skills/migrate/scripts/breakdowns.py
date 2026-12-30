"""The ways to break a number down that its dashboard uses: every column that a chart or a list shows, with the join that brings it. A
metric takes them all, so that a team can ask for revenue by region, and not only for revenue.

Nothing here guesses. A column counts when a query that shows it has run. A join counts when a chart of this number that uses it gave its total or
the dashboard's own parts, or when the table has as many rows with the join as without: one that finds two rows for an order counts that order
twice. What another number's chart gave proves nothing, because its filter can hide such rows."""
import hashlib
import re

import families
import metric
import shown
from board import label

MOST = 40
CUT = {"LIMIT", "OFFSET", "FETCH", "QUALIFY"}   # the first ten are no answer to "by region"
JOINS = "joins-"   # what the check of a set of joins is called
HOW = {"LEFT", "RIGHT", "FULL", "OUTER", "INNER", "CROSS", "NATURAL", "ASOF"}
TYPES = {"date": ("time", "date"), "datetime": ("time", "timestamp"), "datetime2": ("time", "timestamp"), "timestamp": ("time", "timestamp"),
         **dict.fromkeys(("int64", "integer", "int", "bigint", "smallint"), ("categorical", "integer")),
         **dict.fromkeys(("double", "decimal", "real", "numeric", "number", "float", "currency"), ("categorical", "decimal")),
         **dict.fromkeys(("boolean", "bool"), ("categorical", "boolean"))}


class Odd(Exception):
    """A query of another form than the plain one."""


def squeezed(text):
    return "".join(text.split()).casefold()


def renamed(text, names):
    """The text with each table called by its new name: j1.area as j2.area. What stands in quotes stays."""
    found, before, last = [], "", 0
    for token in metric.TOKENS.finditer(text):
        if token[0] in names and before != "." and text[token.end():token.end() + 1] == ".":
            found += [text[last:token.start()], names[token[0]]]
            last = token.end()
        before = token[0]
    return "".join([*found, text[last:]])


class Tables:
    """What stands after FROM: a first table, and what is joined to it."""

    def __init__(self, text):
        found, cuts = list(metric.tokens(text)), []
        for at, token in enumerate(found):
            if token[0] == ",":
                raise Odd
            if token[0].upper() == "JOIN":
                first = at
                while first and found[first - 1][0].upper() in HOW:
                    first -= 1
                cuts.append((found[first].start(), token.end(), " ".join(each[0].upper() for each in found[first:at])))
        self.first = text[:cuts[0][0] if cuts else len(text)].strip()
        self.alias = metric.main_table(self.first)[1]
        self.joins = [self.join(how, text[end:stop]) for (_, end, how), stop in zip(cuts, [cut[0] for cut in cuts[1:]] + [len(text)])]

    @staticmethod
    def join(how, text):
        on = next((token for token in metric.tokens(text) if token[0].upper() == "ON"), None)
        if not on:
            raise Odd
        table = text[:on.start()].strip()
        return {"how": how, "table": table, "alias": metric.main_table(table)[1], "on": text[on.end():].strip()}

    def names_in(self, other):
        """What the tables of another query are called here, with its joins added where they are missing."""
        if squeezed(other.first) != squeezed(self.first):
            first, another = metric.TABLE.fullmatch(self.first), metric.TABLE.fullmatch(other.first)
            if not first or not another or squeezed(first[1]) != squeezed(another[1]):
                raise Odd
        if other.alias != self.alias and any(re.search(r"""["`\]]\s*$""", each.first) for each in (self, other)):
            raise Odd   # a quoted name can't be put in the place of another one without knowing how this warehouse writes it
        names, added = {other.alias: self.alias}, []
        for join in other.joins:
            on = renamed(join["on"], {**names, join["alias"]: "?"})
            same = next((mine for mine in [*self.joins, *added] if meaning(mine) == (squeezed(join["table"][:-len(join["alias"])]), squeezed(on))), None)
            if not same:
                if join["how"] not in ("LEFT", "LEFT OUTER"):   # any other kind leaves rows out
                    raise Odd
                taken = {self.alias, *(each["alias"] for each in [*self.joins, *added])}
                alias = next(name for name in (join["alias"], *(f"j{n}" for n in range(1, 99))) if name not in taken)
                same = {**join, "alias": alias, "table": join["table"][:-len(join["alias"])] + alias, "on": renamed(join["on"], {**names, join["alias"]: alias})}
                added.append(same)
            names[join["alias"]] = same["alias"]
        self.joins += added
        return names

    def text(self):
        return "\n".join([self.first, *(f"{join['how']} JOIN {join['table']} ON {join['on']}" for join in self.joins)])


def meaning(join):
    """A join, whatever its table is called."""
    return squeezed(join["table"][:-len(join["alias"])]), squeezed(renamed(join["on"], {join["alias"]: "?"}))


def without_folding(text):
    """MIN(RTRIM(t.region)), which is how a query shows one spelling of a region, as t.region."""
    while (whole := [token[0].upper() for token in metric.tokens(text)])[1:] == ["(", ")"] and whole[0] in ("MIN", "MAX", "RTRIM"):
        text = text[text.index("(") + 1:text.rindex(")")].strip()
    return text


def folded_part(selected, group, part=None):
    groups = metric.pieces(group, ",")
    if len(groups) == 1:
        column = re.fullmatch(rf"UPPER\s*\(\s*RTRIM\s*\(\s*({metric.NAME}(?:\s*\.\s*{metric.NAME})?)\s*\)\s*\)", groups[0], re.I)
        if column:
            for item, name in selected:
                if name and (part is None or metric.bare(part).casefold() == metric.bare(name).casefold()):
                    if squeezed(item) == squeezed(f"MIN(RTRIM({column[1]}))"):
                        return column[1], name, groups[0]


class Query:
    """A chart or a list: what it shows, broken down by which columns, and from which tables."""

    def __init__(self, tile):
        found = metric.clauses(tile["sql"])
        parts = dict(reversed(found))   # of several SELECTs, the first
        if not found or "FROM" not in parts:
            raise Odd
        self.tables = Tables(parts["FROM"])
        selected = list(map(metric.without_alias, metric.pieces(parts["SELECT"], ",")))
        shows = [(item, metric.bare(name or item)) for item, name in selected]
        values = {metric.bare(called): number for number, called in tile.get("values", {}).items()}
        self.formulas = {values[name]: item for item, name in shows if name in values}
        columns = [without_folding(item) for item, name in shows if name not in values]
        if len(columns) != len(tile["by"]) or any(metric.AGGREGATE.search(each) or re.search(r"\bSELECT\b|\bOVER\s*\(", each, re.I) for each in columns):
            raise Odd
        self.columns = list(zip(tile.get("by_tables") or [None] * len(columns), tile["by"], columns))
        self.one_select = [name for name, _ in found].count("SELECT") == 1
        self.group = parts.get("GROUP BY")
        self.where = parts.get("WHERE", "")
        self.folded = folded_part(selected, parts.get("GROUP BY", "")) if self.one_select else None


def joins_used(board, parsed=None):
    """The sets of joins that the charts and lists use, each with a name that stays the same as long as the joins do."""
    found = {}
    for tile in [*board.tiles.values(), *board.known.get("lists", [])]:
        query = tile["by"] and (parsed[id(tile)] if parsed and id(tile) in parsed else query_of(tile))
        if query and query.tables.joins and all(join["how"] in ("LEFT", "LEFT OUTER") for join in query.tables.joins):
            found.setdefault(joins_name(query.tables), query.tables)
    return found


def joins_name(tables):
    return JOINS + hashlib.sha256(repr((squeezed(tables.first), sorted(map(meaning, tables.joins)))).encode("utf-8")).hexdigest()[:12]


def query_of(tile):
    try:
        return Query(tile) if tile.get("sql") else None
    except (Odd, metric.NotAMetric):
        return None


def has_run(tile):
    return any("error" not in each for each in tile.get("checked", {}).values()) or bool(tile.get("rows"))


def adds_up(board, tile, only=None):
    """Whether a chart gave a number's own total, or was the same as on the dashboard, part by part."""
    for name, found in tile.get("checked", {}).items():
        number = board.numbers.get(name, {}) if only in (None, name) else {}
        ours, whole = shown.as_number(found.get("total")), shown.as_number(number.get("value"))
        if number.get("compared", {}).get(tile.get("id")) or ours is not None and whole is not None and abs(ours - whole) <= 1e-6 * max(1, abs(whole)):
            return True
    return False


def same_formula(number, parts, query, names):
    """Whether a chart shows the number itself, and nothing that it works out in another way for each of its parts."""
    if not query.one_select:
        return False
    filters = metric.pieces(query.where, "AND") if query.where else []
    if any(token[0].upper() == "OR" for token in metric.tokens(query.where)):
        filters = [f"({query.where})"]
    plain = families.signature
    return plain(renamed(query.formulas.get(number["id"], ""), names)) == plain(parts["selected"][parts["value"]][0]) and sorted(
        (plain(renamed(each, names)) for each in filters), key=repr) == sorted(map(plain, parts["filters"]), key=repr)


def kind_of(datatype):
    return TYPES.get(str(datatype).lower(), ("categorical", "string"))


def source_columns(source):
    tables = Tables(source)
    first = tables.first
    closing = next((token for token in metric.tokens(first) if token[0] == ")"), None) if first.startswith("(") else None
    if not closing:
        return {}
    rest = first[closing.end():].strip()
    alias = re.fullmatch(rf"(?:AS\s+)?({families.IDENTIFIER})", rest, re.I)
    select = metric.clauses(first[1:closing.start()])
    if (not alias and (rest or tables.joins)) or not select or select[0][0] != "SELECT":
        return {}
    columns = {}
    for item in metric.pieces(re.sub(r"^DISTINCT\s+", "", select[0][1], flags=re.I), ","):
        expression, name = metric.without_alias(item)
        if not name and re.fullmatch(families.COLUMN, expression, re.I):
            name = list(metric.TOKENS.finditer(expression))[-1][0]
        if not name or metric.bare(name).casefold() in columns:
            return {}
        columns[metric.bare(name).casefold()] = (metric.bare(name), f"{alias[1]}.{name}" if alias else name)
    return columns


def dimensions(board, number, parts, ways, folded):
    try:
        columns = source_columns(parts["tables"])
    except Odd:
        columns = {}
    known = [{name.casefold(): str(kind).casefold() for name, kind in table["columns"].items()} for table in board.known["tables"]]
    matching = [cols for cols in known if columns and columns.keys() <= cols.keys()]
    known = matching or known

    def kinds(name):
        return {cols[name] for cols in known if name in cols}

    formula = parts["selected"][parts["value"]][0]
    held = families.without_cases(formula)
    filters = [condition for text in parts["filters"] if (fixed := families.conditions(text)) for condition in fixed.values()]
    fixed = {families.column_name(each.column).casefold() for each in [*filters, *(held[1].values() if held else ())]}
    found, expressions = {}, set()

    without_case = {families.column_name(each.column).casefold(): each for each in folded if re.search(r"\bUPPER\s*\(", each.sql, re.I)}

    def add(name, sql, kind, datatype):
        key, expression = name.casefold(), families.words(sql)
        if key not in fixed and key not in found and expression not in expressions and len(found) < MOST and datatype not in ("integer", "decimal"):
            said = f"Compare it as the dashboard does, without regard to case or spaces behind it: {without_case[key].sql.strip()}" if key in without_case else ""
            found[key] = (name, {"kind": kind, "sql": sql, "datatype": datatype, **({"description": said} if said else {})})
            expressions.add(expression)

    for way in ways:
        add(*(way[key] for key in ("name", "sql", "kind", "datatype")))
    extra, rest = [(families.column_name(each.column), each.column) for each in folded], list(columns.values())
    if rest and rest[0][0].casefold().endswith("id"):   # what comes first and is called an id is most often the row itself: one group for each row says nothing
        rest = rest[1:]
    for name, sql in [*extra, *rest]:
        types = kinds(name.casefold())
        if len(types) == 1 and (datatype := next(iter(types))) in (
                "string", "text", "varchar", "char", "boolean", "bool", "date", "datetime", "datetime2", "timestamp"):
            add(name, sql, *kind_of(datatype))
    return dict(found.values())


def examples(board, number, parts, tables, dimensions, parsed):
    def grouping(sql):
        folded = re.fullmatch(families.FOLDED_COLUMN, sql, re.I)
        return families.words(folded["folded"] if folded else without_folding(sql))

    keys = {grouping(value["sql"]): name for name, value in dimensions.items()}
    seen = set()
    for tile in board.charts_of(number):
        checked = tile.get("checked", {}).get(number["id"])
        if checked is None or "error" in checked or number["id"] not in board.queries(tile):
            continue
        sql, called = board.queries(tile)[number["id"]]
        query = parsed.get(id(tile)) if sql == tile.get("sql") else query_of({**tile, "sql": sql, "values": {number["id"]: called}})
        if sql in seen or not query or not query.group or CUT & {name for name, _ in metric.clauses(sql)} or re.match(r"\s*SELECT\s+TOP\b", sql, re.I) or not metric.only_reads(sql) or metric.ADDRESS.search(sql):
            continue
        try:
            original, available = Tables(parts["tables"]), Tables(tables)
            if not {meaning(join) for join in original.joins} <= {meaning(join) for join in query.tables.joins}:
                continue
            if original.first.startswith("(") and families.words(original.first) != families.words(query.tables.first):
                continue
            count = len(available.joins)
            names = available.names_in(query.tables)
        except Odd:
            continue
        if len(available.joins) != count or not same_formula(number, parts, query, names):
            continue
        by = [keys.get(grouping(renamed(column, names))) for _, _, column in query.columns]
        if by and all(by):
            seen.add(sql)
            yield f"What is our {label(number)} by {', '.join(by)}?", sql, {"group_by": by}


def ways(board, number, parsed=None):
    """The number's tables with every join that a breakdown needs, and the breakdowns."""
    try:
        parts = metric.split(number["sql"])
        tables = Tables(parts["tables"])
    except (Odd, metric.NotAMetric, KeyError):
        return None, []
    if parts["group"]:
        return None, []
    if parsed is None:
        parsed = {}

    def chart_query(tile):
        name = id(tile)
        if name not in parsed:
            parsed[name] = query_of(tile)
        return parsed[name]

    queries = [(tile, query) for tile in [*board.tiles.values(), *board.known.get("lists", [])] if tile["by"] and has_run(tile) and (query := chart_query(tile))]
    queries.sort(key=lambda each: number["id"] not in each[0].get("numbers", []))   # its own charts first
    one_row_each = board.known.get("one_row_each", {})
    trusted = {meaning(join) for tile, query in queries if query.tables.joins
               and (adds_up(board, tile, number["id"]) or one_row_each.get(joins_name(query.tables)) and squeezed(query.tables.first) == squeezed(tables.first))
               for join in query.tables.joins} | {meaning(join) for join in tables.joins}
    otherwise = set()
    for tile in board.tiles.values():
        if number["id"] in tile.get("numbers", []) and tile["by"] and not tile.get("some_parts") and "sql" in tile:
            query = chart_query(tile)
            try:
                plain = query and same_formula(number, parts, query, Tables(tables.text()).names_in(query.tables))
            except Odd:
                plain = False
            if not plain and not adds_up(board, tile, number["id"]):
                otherwise |= set(zip(tile.get("by_tables") or [None] * len(tile["by"]), tile["by"]))
    types = {table["called"]: table["columns"] for table in board.known["tables"]}
    types[None] = {name: kind for columns in types.values() for name, kind in columns.items()}
    found = {}
    for tile, query in queries:
        if not {meaning(join) for join in query.tables.joins} <= trusted:
            continue
        try:
            names = tables.names_in(query.tables)
        except Odd:
            continue
        for table, name, column in query.columns:
            kind, datatype = kind_of(types.get(table, {}).get(name))
            in_a_list = "rows" in tile and datatype in ("integer", "decimal")   # an amount in a list of orders is nothing to group by
            if (table, name) not in otherwise and not in_a_list and len(found) < MOST:
                raw = renamed(column, names)
                mixed = query.folded and squeezed(column) == squeezed(query.folded[0]) and any(
                    (shown.as_number(facts.get("mixed")) or 0) > 0 for facts in tile.get("checked", {}).values())
                key = squeezed(raw)
                if key not in found or mixed and found[key]["sql"] == raw:
                    found[key] = {"name": name, "table": table, "sql": renamed(query.folded[2], names) if mixed else raw, "kind": kind, "datatype": datatype}
    names, named = [each["name"].casefold() for each in found.values()], {}
    for each in found.values():
        name = each["name"] if names.count(each["name"].casefold()) == 1 or not each["table"] else f"{each['table']} {each['name']}"
        named.setdefault(name.casefold(), {**each, "name": name})
    return tables.text(), list(named.values())
