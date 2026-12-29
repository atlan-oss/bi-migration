"""Ask Power BI for its own totals and breakdowns."""
import re

from board import label, state
from checks import FACTS, PLACES


def in_dax(board, filters):
    """The filters of a tile in Power BI's own language, or None when one can't be written for certain."""
    result = []
    for each in filters:
        homes = [table for table in board.known["tables"] if each["column"] in map(str.lower, table["columns"]) and each.get("table") in (None, table["called"])]
        limits = len(homes) == 1 and one_in_dax(homes[0], each["column"], each.get("op"), each.get("value"), each.get("negated"))
        if not limits:
            return None
        result += limits
    return result


def one_in_dax(table, name, test, value, negated):
    where, kind = [(column(table["called"], each), kind) for each, kind in table["columns"].items() if each.lower() == name][0]
    signs = {"gt": ">", "lt": "<", "gte": ">=", "lte": "<="}
    if test == "all_of" and isinstance(value, list) and value and not negated:
        every = [one_in_dax(table, name, each.get("op"), each.get("value"), False) for each in value]
        return [limit for limits in every for limit in limits] if all(every) else None
    if test in ("is_null", "not_null"):
        return [f"{'NOT ' if (test == 'not_null') != bool(negated) else ''}ISBLANK({where})"]
    if test == "range" and isinstance(value, dict) and not negated:
        bounds = [(sign, dax_value(value.get(edge), kind)) for sign, edge in ((">=", "min"), ("<=", "max")) if value.get(edge) is not None]
        return [f"{where} {sign} {bound}" for sign, bound in bounds] if all(bound for _, bound in bounds) else None
    if test in signs and not negated:
        bound = dax_value(value, kind)
        return [f"{where} {signs[test]} {bound}"] if bound else None
    if test not in ("in", "eq", "filter", "not_in", "ne"):
        return None
    listed = [dax_value(each, kind) for each in (value if isinstance(value, list) else [value])]
    leave_out = (test in ("not_in", "ne")) != bool(negated)
    return [f"{'NOT ' if leave_out else ''}{where} IN {{{', '.join(listed)}}}"] if listed and all(listed) else None


def dax_value(value, kind):
    """A filter's value as the column's own type wants it: Power BI refuses a text for a number, and one refusal stops the whole query."""
    kind, text = str(kind).lower(), str(value)
    if value is None or isinstance(value, (dict, list)):
        return None
    if kind in ("string", "text"):
        return '"' + text.replace('"', '""') + '"'
    if kind in ("int64", "integer", "double", "decimal", "number", "currency") and re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return text
    if kind == "boolean" and text.lower() in ("true", "false"):
        return f"{text.upper()}()"
    day = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)(?:[T ]00:00:00(?:\.0+)?)?", text) if kind in ("datetime", "date") else None
    return f"DATE({int(day[1])}, {int(day[2])}, {int(day[3])})" if day else None


def column(table, name):
    return "'" + table.replace("'", "''") + "'[" + name.replace("]", "]]") + "]"


def query_for_power_bi(board, only=None, without=()):
    """One query that asks Power BI for its own numbers, or for one of them. Returns it with what it can't ask for."""
    tables, rows, left = [], [], []
    for number in [board.numbers[only]] if only else board.numbers.values():
        if state(number) not in ("right", "right in total", "not compared", "differs"):
            continue
        limits = in_dax(board, number["filters"])
        if limits is None or not number.get("in_model") or number["id"] in without:
            left.append(f"{number['id']} {label(number)}")
            continue
        measure = "[" + number["name"].replace("]", "]]") + "]"
        whole = f"CALCULATE({', '.join([measure, *limits])})" if limits else measure
        if not number.get("by"):
            rows.append(row_in_dax(number["id"], "1", whole))
        for tile in board.charts_of(number):
            if number["id"] not in tile.get("checked", {}) or "error" in tile["checked"][number["id"]]:
                continue
            # A chart that shows only some of its parts, such as the ten largest, would come back with all of them.
            if tile.get("some_parts") or len(tile.get("by_tables", [])) != len(tile["by"]) or not all(tile["by_tables"]):
                left.append(f"{tile['id']} {tile['title']}")
                continue
            name, by = f"{tile['id']}_{number['id']}", [column(*each) for each in zip(tile["by_tables"], tile["by"])]
            split = f'SUMMARIZECOLUMNS({", ".join(by)}, "@v", {measure})'
            tables.append(f"VAR {name} = " + (f"CALCULATETABLE({', '.join([split, *limits])})" if limits else split))
            places = []
            if tile.get("part"):
                for edge, how in (("lo", "MINX"), ("hi", "MAXX")):
                    tables += [f"VAR {name}_{edge} = {how}({name}, [@v])", f"VAR {name}_{edge}s = FILTER({name}, [@v] = {name}_{edge})"]
                    places.append(f"IF(COUNTROWS({name}_{edge}s) = 1, CONCATENATEX({name}_{edge}s, {by[0]}))")
            rows.append(row_in_dax(f"{tile['id']}.{number['id']}", f"COUNTX({name}, [@v])", f"SUMX({name}, [@v])", f"MINX({name}, [@v])", f"MAXX({name}, [@v])", *places))
    if not rows:
        return None, left
    answer = rows[0] if len(rows) == 1 else "UNION(\n  " + ",\n  ".join(rows) + "\n)"
    return "EVALUATE\n" + ("\n".join(tables) + "\nRETURN\n" if tables else "") + answer, left


def row_in_dax(name, *values):
    names = (*FACTS, *PLACES)
    return f'ROW("id", "{name}", ' + ", ".join(f'"{fact}", {value}' for fact, value in zip(names, (*values, *["BLANK()"] * (len(names) - len(values))))) + ")"
