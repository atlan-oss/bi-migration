"""The queries that check a dashboard's numbers, on the data and in the dashboard itself, and what they return.

Both sides answer with the same short row: the number's id, how many parts it has, their total, lowest and highest, and which part the
lowest and the highest are. A number that is right in total and wrong by region shows there, and no row of the person's data goes through
the conversation."""
import csv
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path

import metric
import shown
from board import Problem, by_itself, label, state

FACTS, PLACES = ("parts", "total", "low", "high"), ("low_at", "high_at")
TEXT = {"bigquery": "STRING", "databricks": "STRING", "sqlite": "TEXT", "tsql": "NVARCHAR(200)"}
MOST_IN_ONE, LONGEST, MOST_SHOWN = 25, 12_000, 18_000
SLACK = {"tsql": 1e-5}   # SQL Server writes a float with six digits
LONGEST_WAIT, PAUSE = 600, 2   # seconds
TOTALS = re.compile(r"\b(?:grand total|total(?: g[eé]n[eé]ral)?|totals|gesamt\w*|summe|totaal|totale|итого)\b|総計|合計|总计", re.I)


# ---------------------------------------------------------------- on the data

def query_for(name, sql, dialect):
    """For a number that has no breakdown."""
    kind = TEXT.get(dialect, "VARCHAR")
    return (f"SELECT '{name}' AS id, 1 AS parts, CAST(q.v AS {kind}) AS total, "
            + ", ".join(f"CAST(NULL AS {kind}) AS {fact}" for fact in (*FACTS[2:], *PLACES)) + f" FROM (\n{sql}\n) q")


def query_for_chart(name, sql, value, part, dialect):
    """For a number by region or by month. `part` is what the region is called there. Two parts that share the lowest have no name for it."""
    kind = TEXT.get(dialect, "VARCHAR")
    facts = [f"COUNT(q.v) AS {FACTS[0]}", *(f"CAST({how}(q.v) AS {kind}) AS {fact}" for how, fact in zip(("SUM", "MIN", "MAX"), FACTS[1:]))]
    for edge, fact in zip(("lo", "hi"), PLACES):
        there = f"(CASE WHEN q.v = q.{edge} THEN q.part END)"
        facts.append(f"CASE WHEN MIN{there} = MAX{there} THEN MIN{there} END AS {fact}")
    part = f"CAST(p.{part} AS {kind})" if part else f"CAST(NULL AS {kind})"
    return (f"SELECT '{name}' AS id, {', '.join(facts)} FROM (SELECT p.{value} AS v, {part} AS part, MIN(p.{value}) OVER () AS lo, "
            f"MAX(p.{value}) OVER () AS hi FROM (\n{sql.strip().rstrip(';')}\n) p) q")


def query_for_list(name, sql, dialect):
    """For a list of rows, which has no number: how many rows there are, which also shows that each of its columns is there."""
    return (f"SELECT '{name}' AS id, COUNT(*) AS parts, " + ", ".join(f"CAST(NULL AS {TEXT.get(dialect, 'VARCHAR')}) AS {fact}" for fact in (*FACTS[1:], *PLACES))
            + f" FROM (\n{sql.strip().rstrip(';')}\n) q")


def to_run(board):
    """What to send to the data next. A dashboard can come from anyone and hold SQL of its own, so a query that does more than read is never sent."""
    while True:
        queries = not_run_yet(board)
        unsafe = [name for name, query in queries.items() if not metric.only_reads(query)]
        if queries and not unsafe:
            return queries
        for name in unsafe:
            record(board, {"id": name, "error": "The dashboard's own SQL for this is not one SELECT that only reads, so it was not run."})
        if not unsafe:
            return {}


def not_run_yet(board):
    """Every number first, and then the breakdowns of those that turned out to be numbers and not texts, and the lists."""
    first = {}
    for number in [each for each in board.numbers.values() if state(each) == "not run" and not each.get("by")]:
        try:
            first[number["id"]] = query_for(number["id"], by_itself(number, "v"), board.dialect)
        except Problem as error:   # one odd query says so itself, and stops nothing else
            record(board, {"id": number["id"], "error": str(error)})
    return first or {**{f"{tile['id']}.{number}": query_for_chart(f"{tile['id']}.{number}", sql, value, None if number in tile.get("written", {}) else tile.get("part"), board.dialect)
                     for tile in board.tiles.values() if tile["by"] for number, (sql, value) in board.queries(tile).items()
                     if number not in tile.get("checked", {}) and state(board.numbers[number]) not in ("fails", "text")},
                     **{each["id"]: query_for_list(each["id"], each["sql"], board.dialect) for each in board.lists.values() if "sql" in each and not {"rows", "error"} & set(each)}}


def in_files(board, queries):
    """The queries in a few files, each one statement."""
    groups = [[]]
    for name in queries:
        if groups[-1] and (len(groups[-1]) == MOST_IN_ONE or sum(len(queries[each]) for each in groups[-1]) + len(queries[name]) > LONGEST):
            groups.append([])
        groups[-1].append(name)
    asked, run = board.known.setdefault("asked", {}), []
    (board.path / "check").mkdir(exist_ok=True)
    for group in filter(None, groups):
        file = board.path / "check" / f"{len(asked) + 1}.sql"
        file.write_text("\nUNION ALL\n".join(queries[name] for name in group) + "\n", encoding="utf-8")
        asked[file.name] = group
        run.append({"file": str(file), "holds": len(group)})
    if sum(Path(each["file"]).stat().st_size for each in run) < MOST_SHOWN:
        run = [{**each, "sql": Path(each["file"]).read_text(encoding="utf-8")} for each in run]
    return run


def what_is_left(board):
    queries = to_run(board)
    reply = {"ok": True}
    if queries:
        reply.update(run=in_files(board, queries), next="Run each file as it is on the warehouse. Then give what it returned to: results")
    else:
        reply.update(done=True, counts=board.counts(), fails=[{"id": each["id"], "name": label(each), "error": each["error"][:300]}
                                                              for each in board.numbers.values() if "error" in each],
                     charts_that_fail=[{"id": tile["id"], "title": tile["title"], "number": number, "error": found["error"][:300]} for tile in board.tiles.values()
                                       for number, found in tile.get("checked", {}).items() if "error" in found and "error" not in board.numbers[number]],
                     lists_that_fail=[{"id": each["id"], "title": each["title"], "error": each["error"][:300]} for each in board.lists.values() if "error" in each],
                     texts=[label(each) for each in board.numbers.values() if each.get("text")])
    board.save()
    return {field: value for field, value in reply.items() if value != []}


def find(board, name):
    tile, _, number = str(name).rpartition(".")
    if number not in board.numbers or tile and tile not in board.tiles:
        raise Problem(f"There is no {name} in this dashboard. Give the rows as the query returned them, with their id.")
    return board.tiles.get(tile), board.numbers[number]


def record(board, row):
    """What one query returned, or that it failed."""
    if row["id"] in board.lists:
        board.lists[row["id"]].update({"error": row["error"]} if "error" in row else {"rows": row.get("parts")})
        return
    tile, number = find(board, row["id"])
    if tile:
        tile.setdefault("checked", {})[number["id"]] = {"error": row["error"]} if "error" in row else {fact: row.get(fact) for fact in (*FACTS, *PLACES)}
    if not tile or tile["id"] == number.get("tile"):   # its own query, or the only tile where it means something
        number.pop("error", None)
        if "error" in row:
            number["error"] = row["error"]
        else:
            number["value"] = row.get("total")
            if number["value"] is not None and shown.as_number(number["value"]) is None:
                number["text"] = True


TOO_LONG = "It took longer than ten minutes."


def split_by(error, names, queries):
    """The queries that hold a name from the error message, and the others. Without a clue, two halves."""
    if error == TOO_LONG:   # each alone, so that the slow one is waited for only once more
        return [[name] for name in names], []
    clues = [each for pair in re.findall(r"'([^']{2,})'|\"([^\"]{2,})\"", str(error)) for each in pair if each]
    bad = [name for name in names if any(clue.casefold() in queries[name].casefold() for clue in clues)]
    if 0 < len(bad) < len(names):
        return [[name] for name in bad] if len(bad) < 4 else [bad], [name for name in names if name not in bad]
    return [names[:len(names) // 2]], names[len(names) // 2:]


def failed(board, given):
    """One bad query fails its whole file. Split the file until only the bad one is left out."""
    asked = board.known.get("asked", {})
    names = asked.get(Path(str(given.get("file", ""))).name)
    if not names:
        raise Problem('Say which file failed: {"file": "1.sql", "error": "..."}', files=list(asked))
    if len(names) == 1:
        record(board, {"id": names[0], "error": str(given["error"])[:500]})
        return what_is_left(board)
    queries = to_run(board)
    bad, fine = split_by(given["error"], [name for name in names if name in queries], queries)
    run = [each for part in (*bad, fine) for each in in_files(board, {name: queries[name] for name in part})]
    board.save()
    return {"ok": True, "run": run, "next": "One of these fails and the rest is fine. Run them, and give each result to: results"}


def one_run(words, sql, folder):
    """Send one query to the person's own command line tool: on standard input, or in a file for a tool that wants one."""
    asks = re.search(r"\{request:([\w-]+)\}", " ".join(words))   # Databricks takes a JSON request with the warehouse's id
    file = folder / ("request.json" if asks else "query.sql")
    file.write_text(json.dumps({"warehouse_id": asks[1], "statement": sql, "wait_timeout": "50s"}) if asks else sql, encoding="utf-8")
    try:
        rows, said = printed([word.replace(asks[0], str(file)) if asks else word.replace("{file}", str(file)) for word in words], sql)
        until = time.monotonic() + LONGEST_WAIT
        while asks and isinstance(rows, dict) and rows.get("waiting") and time.monotonic() < until:   # the warehouse is starting, or the query is long
            time.sleep(PAUSE)
            again = [word for word in words if asks[0] not in word and word != "--json"]
            rows, said = printed(["get" if word == "post" else f"{word}/{rows['waiting']}" if word.endswith("/statements") else word for word in again], "")
    except subprocess.TimeoutExpired:
        return None, TOO_LONG
    except OSError as error:
        raise Problem(f"The command could not run: {error}") from None
    finally:
        file.unlink()
    if isinstance(rows, list) and rows and all("id" in row for row in rows):
        return rows, None
    return None, TOO_LONG if isinstance(rows, dict) and rows.get("waiting") else rows.get("error") if isinstance(rows, dict) and "error" in rows else said


def printed(words, text):
    """What a command printed as rows, and what it said when there are none."""
    words = [shutil.which(words[0]) or words[0], *words[1:]]   # on Windows some of them are .cmd files
    done = subprocess.run(words, input=text, capture_output=True, encoding="utf-8", errors="replace", timeout=LONGEST_WAIT,
                          env={**os.environ, "SNOWFLAKE_CLI_SQL_LOCAL_ONLY": "true"})   # so that text in a query can't make snow fetch a script
    return rows_in(done.stdout) if not done.returncode else None, " ".join((done.stderr or done.stdout).split())[-600:] or "it printed nothing"


def words_of(command):
    if os.name != "nt":
        return shlex.split(command)
    return [word.strip('"') for word in shlex.split(command, posix=False)]   # a backslash is part of a path there


def with_a_tool(board, command):
    """Run what is left with the person's own command line tool. A query that can't be wrong tells a bad query from a bad command, first and
    before any number is blamed. Everything is saved as it comes in, so that a run that was stopped goes on where it was."""
    words, folder = words_of(command), board.path / "check"
    folder.mkdir(exist_ok=True)

    def still_works(since):
        _, said = one_run(words, "SELECT 'n0' AS id, '1' AS total", folder)
        if said:
            raise Problem(f"The command itself {since}: {said}")
    still_works("doesn't work, so nothing was checked")
    waiting, blamed = what_is_left(board).get("run", []), set()
    while waiting:
        file = Path(waiting.pop(0)["file"])
        rows, said = one_run(words, file.read_text(encoding="utf-8"), folder)
        names = board.known["asked"][file.name]
        if said and len(names) > 1:
            waiting += failed(board, {"file": file.name, "error": said})["run"]
            continue
        if said:
            if said != TOO_LONG and said not in blamed:
                still_works("stopped working halfway. What had run is saved. Make it work again, and run the same check once more")
                blamed.add(said)
            rows = [{"id": names[0], "error": said[:500]}]
        for row in rows:
            record(board, row)
        board.save()
        if not waiting:
            waiting = what_is_left(board).get("run", [])
    return what_is_left(board)


def on_a_file(board, path):
    """Run what is left on a local SQLite file, which is opened to read only."""
    if not path.is_file() or path.open("rb").read(15) != b"SQLite format 3":
        raise Problem(f"{path.name} is not a SQLite database. For a warehouse, leave --database out.")
    schemas = {name.split(".")[0].lower() for each in board.numbers.values() for name in each.get("tables", []) if "." in name} - {"main", "temp"}
    if len(schemas) > 10:
        raise Problem(f"The dashboard's tables are in {len(schemas)} schemas, and one SQLite file can stand for ten.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as con:
        for schema in sorted(schemas):
            con.execute(f'ATTACH ? AS "{schema}"', (path.as_uri() + "?mode=ro",))
        con.execute("PRAGMA query_only = ON")
        while queries := to_run(board):
            for name, query in queries.items():
                try:
                    record(board, dict(zip(("id", *FACTS, *PLACES), con.execute(query).fetchone() or (name, 0))))
                except sqlite3.Error as error:
                    record(board, {"id": name, "error": str(error)})
    return what_is_left(board)


# ---------------------------------------------------------------- in the dashboard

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


# ---------------------------------------------------------------- what came back

def json_in(text):
    """The JSON in what a tool printed, which can come with a line of its own before or after it."""
    for found in re.finditer(r"^[\[{]", text, re.M):
        try:
            return json.JSONDecoder(strict=False).raw_decode(text, found.start())[0]
        except ValueError:
            continue
    return None


def table_in(text):
    """A table copied or exported as text."""
    first = text.split("\n")[0]
    mark = "\t" if "\t" in first else ";" if first.count(";") > first.count(",") else ","
    return [line for line in csv.reader(io.StringIO(text), delimiter=mark) if any(line)]


def rows_in(text):
    """Rows as a tool prints them: a list of objects, columns with rows, or a table copied as text. Names in any case."""
    text = text.lstrip("\ufeff").strip()
    given = json_in(text)
    if given is None:
        lines = table_in(text)
        given = {"columns": lines[0], "rows": lines[1:]} if len(lines) > 1 else []
    if isinstance(given, dict) and isinstance(given.get("status"), dict):   # Databricks
        if given["status"].get("state") in ("PENDING", "RUNNING") and given.get("statement_id"):
            return {"waiting": given["statement_id"]}
        if given["status"].get("state") != "SUCCEEDED":
            return {"error": str((given["status"].get("error") or {}).get("message") or given["status"].get("state"))}
        given = {"columns": given["manifest"]["schema"]["columns"], "rows": (given.get("result") or {}).get("data_array", [])}
    if isinstance(given, dict) and "columns" in given and "rows" in given:
        names = [each if isinstance(each, str) else str(each.get("name")) for each in given["columns"]]
        given = [dict(zip(names, row)) if isinstance(row, list) else row for row in given["rows"]]
    if isinstance(given, list) and given and all(isinstance(each, dict) for each in given):
        return [{re.sub(r'[\[\]"]', "", key).strip().lower(): None if value == "" else value for key, value in each.items()} for each in given]
    return given


def judge(board, number):
    """Right when everything that was compared agrees. A chart that wasn't compared stays open: a running total is right in total and can
    be wrong in every month. A number that only means something in a chart is right when that chart is."""
    compared = number.get("compared", {})
    for field in ("agrees", "open_charts"):
        number.pop(field, None)
    found = [same for place, same in compared.items() if same is not None and not (number.get("by") and place == "total")]
    if found:
        number["agrees"] = all(found)
        number["open_charts"] = [tile["id"] for tile in board.charts_of(number) if compared.get(tile["id"]) is None]


def another_place(ours, theirs):
    """Whether two names of a part are clearly not the same one. Dates and numbers are written in many ways, so those say nothing."""
    ours, theirs = (" ".join(str("" if each is None else each).split()).casefold() for each in (ours, theirs))
    return bool(ours and theirs and ours != theirs and not re.search(r"\d", ours + theirs) and not {ours, theirs} & {"true", "false", *shown.EMPTY})


def compare_facts(board, tile, number, seen, same):
    """One chart against the dashboard: its facts, and then which part is the lowest and the highest."""
    ours = tile["checked"][number["id"]]
    found = {fact: same(fact, ours.get(fact), seen.get(fact)) for fact in FACTS}
    names = {"parts": "{} parts on the data, and {} on the dashboard", "total": "a total of {} on the data, and {} on the dashboard",
             "low": "the lowest is {} on the data, and {} on the dashboard", "high": "the highest is {} on the data, and {} on the dashboard"}
    how = next((names[fact].format(*shown.side_by_side(ours.get(fact), seen.get(fact), fact != "parts" and number.get("format") or None)) for fact, agrees in found.items() if agrees is False), None)
    for fact, edge in zip(PLACES, ("lowest", "highest")):
        if not how and another_place(ours.get(fact), seen.get(fact)):
            how = f"the {edge} is {ours[fact]} on the data, and {seen[fact]} on the dashboard"
    number.setdefault("apart", {}).pop(tile["id"], None)
    if how:
        number["apart"][tile["id"]] = how
    number.setdefault("compared", {})[tile["id"]] = False if how else None if None in found.values() else True
    judge(board, number)


def compare_rows(board, rows):
    """The dashboard's own answers to the queries above. Returns what could not be compared, and why."""
    mark, slack, unclear = shown.decimal_mark(str(value) for row in rows for fact, value in row.items() if fact in FACTS), SLACK.get(board.dialect, 1e-9), []

    def same(fact, ours, seen):
        return shown.agrees(ours, "" if seen is None else seen, mark, slack=slack)
    for row in rows:
        tile, number = find(board, row["id"])
        ran = number["id"] in tile.get("checked", {}) and "error" not in tile["checked"][number["id"]] if tile else "value" in number
        if not ran:
            unclear.append(f"{label(number)}{' in ' + tile['title'] if tile else ''}: it hasn't run on the data. Run check first.")
        elif tile:
            compare_facts(board, tile, number, row, same)
        else:
            number["seen"] = row.get("total")
            number.setdefault("compared", {})["total"] = same("total", number["value"], row.get("total"))
            judge(board, number)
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
            number["seen"] = seen
            number.setdefault("compared", {})["total"] = same
            judge(board, number)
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
            mine = shown.as_number(mine)
            return mine is not None and abs(mine - value) <= room[fact] * 1.0001 + abs(value) * 1e-9 + shown.left_out(mine)
        tried.append((sum(not same(fact, ours[fact], seen[fact]) for fact in FACTS), way, seen, same))
    _, _, seen, same = min(tried, key=lambda each: each[:2])
    compare_facts(board, tile, number, seen, same)
    return True
