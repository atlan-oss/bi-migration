"""Find filtered copies of dashboard numbers from their SQL."""
import re
from typing import NamedTuple

import metric
from board import in_words, label, unwrapped

IDENTIFIER = r'(?:"(?:[^"]|"")+"|`[^`]+`|\[[^\]]+\]|[a-z_][\w$]*)'
COLUMN = rf'{IDENTIFIER}(?:\s*\.\s*{IDENTIFIER})*'
FOLDED_COLUMN = rf'UPPER\s*\(\s*RTRIM\s*\(\s*(?P<folded>{COLUMN})\s*\)\s*\)'
LITERAL = r"'(?:[^'\\]|'')*'|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?"
AGGREGATES = {"SUM", "COUNT", "AVG", "MIN", "MAX"}
# What a warehouse divides by: REAL in SQLite, DOUBLE in Snowflake and Databricks, FLOAT in SQL Server, * 1.0 in PostgreSQL, and nothing in BigQuery.
FRACTION = r"(?:REAL|FLOAT64|FLOAT|DOUBLE(?:\s+PRECISION)?|(?:DECIMAL|NUMERIC)(?:\s*\([\d\s,]*\))?)"
SCALAR = {"CAST", "REAL", "FLOAT", "FLOAT64", "DOUBLE", "PRECISION", "DECIMAL", "NUMERIC", "NULLIF", "COALESCE", "CASE", "WHEN", "THEN", "ELSE", "END", "NULL", "IS", "NOT", "AND", "OR",
          "(", ")", ",", "+", "-", "*", "/", "%", ".", "=", "<", ">", "AS"}


class Condition(NamedTuple):
    column: str
    value: str
    sql: str
    displayed: str = ""


class Family(NamedTuple):
    base: str
    conditions: tuple
    share: bool


def words(text):
    return tuple(token[0] if token[0][0] in "'\"`[" else token[0].upper() for token in metric.TOKENS.finditer(text))


def signature(text):
    """Ignore brackets that enclose the whole expression or an indivisible part."""
    text = unwrapped(text)
    found, at = [], 0
    for token in metric.tokens(text):
        if token[0] == "(":
            start = token.start()
        if token[0] != ")":
            continue
        before = words(text[at:start])
        inside = text[start + 1:token.start()]
        parts = tuple(signature(part) for part in metric.pieces(inside, ","))
        call = bool(before and re.fullmatch(IDENTIFIER, before[-1], re.I) and before[-1] not in
                    {"AND", "OR", "NOT", "WHEN", "THEN", "ELSE", "IN", "IS", "DISTINCT", "BETWEEN", "AS", "FROM", "WHERE"})
        inner = unwrapped(inside)
        atomic = re.fullmatch(rf"(?:{COLUMN}|{LITERAL})", inner, re.I) or re.fullmatch(
            rf"{IDENTIFIER}\s*\(.*\)", inner, re.I | re.S) and [word[0] for word in metric.tokens(inner)][1:] == ["(", ")"]
        found.extend(before)
        if not call and len(parts) == 1 and atomic:
            found.extend(parts[0])
        else:
            found.append(parts)
        at = token.end()
    return (*found, *words(text[at:]))


def column_name(column):
    return metric.bare(list(metric.TOKENS.finditer(column))[-1][0])


def conjuncts(text):
    text = unwrapped(text)
    parts = metric.pieces(text, "AND")
    return [text] if len(parts) == 1 else [part for item in parts for part in conjuncts(item)]


def equality(text):
    parts = metric.pieces(text, "=")
    if len(parts) != 2:
        return None
    for left, right in (parts, parts[::-1]):
        left, right = unwrapped(left), unwrapped(right)
        folded = re.fullmatch(FOLDED_COLUMN, left, re.I)
        if (folded or re.fullmatch(COLUMN, left, re.I) and left.upper() not in metric.NOT_A_NAME) and re.fullmatch(LITERAL, right, re.I) and not metric.fixed_dates(right):
            return Condition(folded["folded"] if folded else left, right[1:-1].replace("''", "'") if right.startswith("'") else right, text)
    return None


def conditions(text):
    found = [equality(part) for part in conjuncts(text)] if text else []
    return {signature(item.sql): item for item in found} if all(found) else None


def call_arg(text, name):
    text = unwrapped(text)
    matched = re.fullmatch(rf"{name}\s*\((.*)\)", text, re.I | re.S)
    if matched and [each[0] for each in metric.tokens(text)][1:] == ["(", ")"]:
        return matched[1]
    return ""


def case_parts(text):
    text = unwrapped(text)
    marks = list(metric.tokens(text))
    if [mark[0].upper() for mark in marks] != ["CASE", "END"]:
        return "", "", ""
    body = text[marks[0].end():marks[-1].start()].strip()
    when = list(metric.tokens(body))
    turns = [each for each in when if each[0].upper() in ("WHEN", "THEN", "ELSE")]
    if turns and turns[0].start() == 0 and [each[0].upper() for each in turns] in (["WHEN", "THEN"], ["WHEN", "THEN", "ELSE"]):
        test = body[turns[0].end():turns[1].start()].strip()
        yes = body[turns[1].end():turns[2].start() if len(turns) == 3 else len(body)].strip()
        return test, yes, body[turns[2].end():].strip() if len(turns) == 3 else ""
    return "", "", ""


def distinct_nulls(formula):
    """The engine counts a NULL member with MAX, then makes the empty count NULL."""
    args = metric.pieces(call_arg(formula, "NULLIF"), ",")
    if len(args) != 2 or args[1] != "0":
        return None
    terms = metric.pieces(unwrapped(args[0]), "+")
    if len(terms) != 2:
        return None
    distinct = re.match(r"\s*DISTINCT\b(.*)", call_arg(terms[0], "COUNT"), re.I | re.S)
    if not distinct:
        return None
    test, value, otherwise = case_parts(distinct[1])
    fixed = conditions(test)
    if not fixed or otherwise.upper() not in ("", "NULL") or not re.fullmatch(COLUMN, value, re.I):
        return None
    test, yes, no = case_parts(call_arg(terms[1], "MAX"))
    rest = [part for part in conjuncts(test) if signature(part) not in fixed]
    if yes == "1" and no == "0" and len(rest) == 1 and words(rest[0]) == (*words(value), "IS", "NULL"):
        removed = {signature(part) for part in conjuncts(test)} - {signature(rest[0])}
        if removed == fixed.keys():
            return f"NULLIF(COUNT(DISTINCT {value}) + MAX(CASE WHEN {rest[0]} THEN 1 ELSE 0 END), 0)", fixed
    return None


def without_cases(formula):
    if special := distinct_nulls(formula):
        return special
    edits, scalar, start, fixed = [], [], 0, {}
    for token in metric.TOKENS.finditer(formula):
        if token.start() < start or not metric.AGGREGATE.match(formula, token.start()):
            continue
        name = token[0].upper()
        if name not in AGGREGATES:
            return None
        opening = formula.index("(", token.end())
        closing = next((opening + mark.start() for mark in metric.tokens(formula[opening:]) if mark[0] == ")"), None)
        if closing is None:
            return None
        arg = formula[opening + 1:closing].strip()
        distinct = re.match(r"DISTINCT\b", arg, re.I)
        test, value, otherwise = case_parts(arg[distinct.end():] if distinct else arg)
        found = conditions(test)
        if not found or not value or otherwise.upper() not in ("", "NULL") or fixed and fixed.keys() != found.keys():
            return None
        fixed = found
        if name == "COUNT" and not distinct and value == "1":
            value = "*"
        edits += [formula[start:opening + 1], ("DISTINCT " if distinct else "") + value]
        scalar.append(formula[start:token.start()])
        start = closing
    scalar.append(formula[start:])
    if fixed and all(word in SCALAR or re.fullmatch(LITERAL, word, re.I) for text in scalar for word in words(text)):
        return "".join([*edits, formula[start:]]), fixed


def share_of(formula):
    terms = metric.pieces(unwrapped(formula), "/")
    if len(terms) != 2:
        return None
    cast = re.fullmatch(rf"(.*)\s+AS\s+{FRACTION}\s*", call_arg(terms[0], "CAST"), re.I | re.S)
    denominator = metric.pieces(call_arg(terms[1], "NULLIF"), ",")
    if len(denominator) == 2 and denominator[1] == "0":
        times = metric.pieces(unwrapped(terms[0]), "*")   # PostgreSQL: amount * 1.0
        stripped = without_cases(cast[1] if cast else times[0] if times[1:] == ["1.0"] else terms[0])
        if stripped and signature(stripped[0]) == signature(denominator[0]):
            return stripped
    return None


def only_in_its_chart(number):
    """A rank or a running total: for a team that asks for it without its chart, it is a wrong answer."""
    if re.search(r"\b(?:RANKX?|RANK_\w+|INDEX|OFFSET|ROWNUMBER|WINDOW(?:_\w+)?|RUNNING_\w+|LOOKUP)\s*\(", number.get("formula") or "", re.I):
        return True
    code = metric.TOKENS.sub(lambda word: "" if word[0][0] == "'" else word[0] + " ", number.get("sql") or "")
    return bool(re.search(r"\b(?:rank_value|value_up_to_the_row)\b|\bOVER\s*\(", code, re.I))


def main(board):
    """The kept numbers that a team needs as metrics: no filtered copies or shares of another kept one."""
    folded = on(board)
    return [each["kept"] for each in board.numbers.values() if each.get("kept") and not each.get("by") and not only_in_its_chart(each)
            and not (each["id"] in folded and board.numbers.get(folded[each["id"]].base, {}).get("kept"))]


def parts_of(number):
    sql = number.get("sql")
    if not sql or any(number.get(field) for field in ("by", "in_another_way", "text")):
        return None
    parts = metric.clauses(sql)
    if [key for key, _ in parts] not in (["SELECT", "FROM"], ["SELECT", "FROM", "WHERE"]):
        return None
    parts = dict(parts)
    select = metric.pieces(parts["SELECT"], ",")
    if len(select) != 1:
        return None
    formula, _ = metric.without_alias(select[0])
    if not metric.AGGREGATE.search(formula) or {"SELECT", "OVER", ";"} & set(words(formula)):
        return None
    filters = conditions(parts.get("WHERE", ""))
    return (formula, words(parts["FROM"]), filters) if filters is not None else None


def find(numbers, date_columns=()):
    """The plain base in this dashboard, the extra equalities, and whether the number is a share."""
    known, found = {}, {}
    for number in numbers:
        if parts := parts_of(number):
            known[number["id"]] = (*parts, signature(parts[0]), number)
    for name, (formula, source, where, plain, number) in known.items():
        share = share_of(formula)
        removed = share or without_cases(formula)
        forms = [(plain, {}, False)]
        if removed:
            forms.insert(0, (signature(removed[0]), removed[1], bool(share)))
        choices = []
        for form, case, is_share in forms:
            for base, (_, tables, filters, key, _) in known.items():
                if base == name or source != tables or form != key or not filters.keys() <= where.keys() or is_share and filters.keys() != where.keys():
                    continue
                extra = {**case, **{key: item for key, item in where.items() if key not in filters}}
                if extra and all(column_name(each.column).casefold() not in date_columns for each in extra.values()):
                    choices.append((base, tuple(extra.values()), is_share))
        if choices:
            closest = min(len(conds) for _, conds, _ in choices)
            matches = [each for each in choices if len(each[1]) == closest]
            if len(matches) == 1:
                base, fixed, share = matches[0]
                found[name] = Family(base, tuple(each._replace(displayed=display_value(number, each)) for each in fixed), share)
    resolved = {}
    for name, (base, fixed, share) in found.items():
        while not share and base in found and not found[base].share:
            parent = found[base]
            base, fixed = parent.base, tuple({signature(each.sql): each for each in (*parent.conditions, *fixed)}.values())
        if base not in found:
            resolved[name] = Family(base, fixed, share)
    return resolved


def dashboard_numbers(board):
    return {**{each["id"]: each for each in board.known.get("set_aside", {}).get("numbers", [])}, **board.numbers}


def on(board):
    dates = {name.casefold() for table in board.known.get("tables", []) for name, kind in table["columns"].items()
             if str(kind).casefold() in ("date", "datetime", "datetime2", "timestamp")}
    found = find(dashboard_numbers(board).values(), dates)
    return {name: found[name] for name in board.numbers if name in found}


def display_value(number, condition):
    name = column_name(condition.column)
    reference = re.compile(rf"""\[{re.escape(name)}\]\s*=\s*("(?:[^"]|"")*"|'(?:[^']|'')*')""", re.I)
    for match in reference.finditer(number.get("formula") or ""):
        quote = match[1][0]
        value = match[1][1:-1].replace(quote * 2, quote)
        if value.casefold() == condition.value.casefold():
            return value
    for item in number.get("filters", []):
        value = item.get("value")
        if (item.get("op") in ("eq", "in", "filter") and item["column"].casefold() == name.casefold()
                and isinstance(value, str) and value.casefold() == condition.value.casefold()):
            return value
    return condition.value


def meaning_of(base, family):
    where = " and ".join(in_words(column_name(each.column), "eq", each.displayed) for each in family.conditions)
    if family.share:
        return f"Share of {label(base)} where {where}."
    if meaning := base.get("meaning"):
        counted, *more = re.split(r"(?<=\w\w)\.\s+(?=[A-Z])", meaning.strip(), maxsplit=1)
        # What stands behind the first sentence can be wrong with the filter: "refunded orders count too" isn't true for the paid ones.
        return f"{counted.rstrip('. ')}, only where {where}." + (f" Otherwise as {label(base)}." if more else "")


def default_meaning(board, number):
    return f"As calculated in {board.known['dashboard']}: {number.get('formula') or label(number)}"


def inherit_meanings(board, folded):
    changed, numbers = {}, dashboard_numbers(board)
    for name, number in board.numbers.items():
        before = number.get("inherited_meaning")
        if number.get("meaning") and number["meaning"] != before:
            continue
        family = folded.get(name)
        after = meaning_of(numbers[family.base], family) if family else None
        if before == after:
            continue
        if after:
            number.update(meaning=after, inherited_meaning=after)
        else:
            number.pop("meaning", None)
            number.pop("inherited_meaning", None)
        changed[name] = before, after
    return changed


def keep_inherited(board, rules, changed):
    updated = False
    for name, (before, after) in changed.items():
        number = board.numbers[name]
        rule = rules.get(str(number.get("kept")).casefold(), {})
        fallback = default_meaning(board, number)
        if rule.get("dashboard") == board.path.name and rule.get("meaning") in (before, fallback):
            rule["meaning"] = after or fallback
            updated = True
    return updated
