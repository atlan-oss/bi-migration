"""The queries that check a dashboard's numbers, on the data and in the dashboard itself, and what they return.

Both sides answer with the same short row: the number's id, how many parts it has, their total, lowest and highest, and which part the
lowest and the highest are. A number that is right in total and wrong by region shows there, and no row of the person's data goes through
the conversation."""
import csv
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing, contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory

import metric
import shown
from board import Problem, by_itself, inside_state, label, put_text, state, warehouse_message
from breakdowns import JOINS, folded_part, joins_used

SUMMARY_FACTS = ("parts", "total", "low", "high")
FACTS, PLACES = (*SUMMARY_FACTS, "in_order", "mixed"), ("low_at", "high_at")
TEXT = {"bigquery": "STRING", "databricks": "STRING", "sqlite": "TEXT", "tsql": "NVARCHAR(200)"}
MOST_IN_ONE, LONGEST, MOST_SHOWN = 25, 12_000, 18_000
LONGEST_WAIT, PAUSE = 600, 2   # seconds
MOST_PARTS = 5_000


# ---------------------------------------------------------------- on the data

def query_for(name, sql, dialect):
    """For a number that has no breakdown."""
    kind = TEXT.get(dialect, "VARCHAR")
    return (f"SELECT '{name}' AS id, 1 AS parts, CAST(q.v AS {kind}) AS total, "
            + ", ".join(f"CAST(NULL AS {kind}) AS {fact}" for fact in (*FACTS[2:], *PLACES)) + f" FROM (\n{sql}\n) q")


def axis(board, tile):
    if not tile.get("part") or len(tile["by"]) != 1:
        return None, "places"
    name = tile["by"][0].casefold()
    period = re.match(r"(year|quarter|month|week|day)(?:-trunc\(|$)", name)
    if period and "-trunc(" in name:
        return "date", period[1] + "s"
    owner = (tile.get("by_tables") or [None])[0]
    types = {str(kind).lower() for table in board.known["tables"] if not owner or table["called"] == owner
             for column, kind in table["columns"].items() if column.casefold() == name}
    if len(types) == 1:
        kind = types.pop()
        if kind in ("date", "datetime", "datetime2", "timestamp"):
            return "date", period[1] + "s" if period else "dates"
        if kind in ("int", "int64", "integer", "bigint", "float", "double", "decimal", "real", "number", "currency"):
            return "number", period[1] + "s" if period else "places"
    return None, "places"


def query_for_chart(name, sql, value, part, dialect, order=None):
    """The facts of one chart. Two parts that share the lowest have no name for it."""
    kind = TEXT.get(dialect, "VARCHAR")
    facts = ["COUNT(v) parts", *(f"CAST({how}(v) AS {kind}) {fact}" for how, fact in zip(("SUM", "MIN", "MAX"), SUMMARY_FACTS[1:]))]
    parts = metric.clauses(sql) if part else []
    folded = folded_part(list(map(metric.without_alias, metric.pieces(parts[0][1], ","))), dict(parts).get("GROUP BY", ""), part) if (
        parts and parts[0][0] == "SELECT" and len(parts) == len(dict(parts))) else None
    sql = sql.strip().rstrip(";")
    mixed = f"CAST(NULL AS {kind})"
    if folded:
        column, _, _ = folded
        collation = {"sqlite": " COLLATE BINARY", "tsql": " COLLATE Latin1_General_100_BIN2"}.get(dialect, "")
        trimmed = f"RTRIM({column}){collation}"
        used = {metric.bare(alias or item).casefold() for item, alias in map(metric.without_alias, metric.pieces(parts[0][1], ","))}
        low, high = (next(f"{edge}_{at}" for at in range(len(used) + 1) if f"{edge}_{at}" not in used) for edge in ("bi_min_spelling", "bi_max_spelling"))
        parts[0] = "SELECT", f"{parts[0][1]}, MIN({trimmed}) AS {low}, MAX({trimmed}) AS {high}"
        sql = "\n".join(f"{clause} {text}" for clause, text in parts)
        mixed = f"CAST(COUNT(CASE WHEN different_spelling=1 THEN 1 END) AS {kind})"
    part = f"p.{part}" if part else None
    ordered = bool(order and part)
    # Warehouses don't agree on where a blank part sorts, so those are ranked apart, and left out.
    rank = f",CASE WHEN {part} IS NOT NULL THEN RANK() OVER(PARTITION BY CASE WHEN {part} IS NULL THEN 1 ELSE 0 END ORDER BY {part}) END r" if ordered else ""
    total_in_order = f"CAST({'SUM(v*r)' if ordered else 'NULL'} AS {kind})"
    if ordered and dialect == "tsql":
        total_in_order = f"CONVERT({kind},SUM(v*r),3)"
    facts.append(f"{total_in_order} in_order")
    facts.append(f"{mixed} mixed")
    for edge, fact in zip(("lo", "hi"), PLACES):
        there = f"(CASE WHEN v={edge} THEN b END)"
        place = f"CASE WHEN MIN{there}=MAX{there} THEN MIN{there} END" if part else f"CAST(NULL AS {kind})"
        facts.append(f"{place} {fact}")
    place_text = f"CAST({part} AS {kind})"
    if order == "date":
        place_text = {"sqlite": f"DATE({part})", "tsql": f"CONVERT(CHAR(10),{part},23)"}.get(dialect, f"CAST(CAST({part} AS DATE) AS {kind})")
    edges = f",{place_text} b,MIN(p.{value}) OVER() lo,MAX(p.{value}) OVER() hi" if part else ""
    shown_parts = f" WHERE p.{value} IS NOT NULL" if ordered else ""
    spellings = f",CASE WHEN p.{low}{collation}<>p.{high}{collation} THEN 1 END different_spelling" if folded else ""
    return f"SELECT '{name}' id,{','.join(facts)} FROM (SELECT p.{value} v{edges}{rank}{spellings} FROM (\n{sql}\n) p{shown_parts}) q"


def query_for_list(name, sql, dialect):
    """For a list of rows, which has no number: how many rows there are, which also shows that each of its columns is there."""
    return (f"SELECT '{name}' AS id, COUNT(*) AS parts, " + ", ".join(f"CAST(NULL AS {TEXT.get(dialect, 'VARCHAR')}) AS {fact}" for fact in (*FACTS[1:], *PLACES))
            + f" FROM (\n{sql.strip().rstrip(';')}\n) q")


def query_for_joins(name, tables, dialect):
    """How many rows a table has alone, and how many with these joins. As many: each row finds at most one."""
    kind = TEXT.get(dialect, "VARCHAR")
    return (f"SELECT '{name}' id,a.c parts,CAST(b.c AS {kind}) total," + ",".join(f"CAST(NULL AS {kind}) {fact}" for fact in (*FACTS[2:], *PLACES))
            + f" FROM (SELECT COUNT(*) c FROM {tables.first}) a CROSS JOIN (SELECT COUNT(*) c FROM {tables.text()}) b")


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
    first, pending = {}, set(board.known.get("recheck", []))
    for number in [each for each in board.numbers.values() if (state(each) == "not run" or each["id"] in pending) and not each.get("by")]:
        try:
            first[number["id"]] = query_for(number["id"], by_itself(number, "v"), board.dialect)
        except Problem as error:   # one odd query says so itself, and stops nothing else
            record(board, {"id": number["id"], "error": str(error)})
    return first or {**{f"{tile['id']}.{number}": query_for_chart(f"{tile['id']}.{number}", sql, value, part, board.dialect, order)
                     for tile in board.tiles.values() if tile["by"] for number, (sql, value) in board.queries(tile).items()
                     for part in [None if number in tile.get("written", {}) else tile.get("part")] for order, _ in [axis(board, tile)]
                     for before in [tile.get("checked", {}).get(number)]
                     if (before is None or f"{tile['id']}.{number}" in pending or part and order and not {"in_order", "error"} & before.keys())
                     and (state(board.numbers[number]) not in ("fails", "text")
                          or board.numbers[number].get("tile") == tile["id"] and f"{tile['id']}.{number}" in pending)},
                     **{each["id"]: query_for_list(each["id"], each["sql"], board.dialect) for each in board.lists.values() if "sql" in each and not {"rows", "error"} & set(each)},
                     **{name: query_for_joins(name, tables, board.dialect) for name, tables in joins_used(board).items() if name not in board.known.get("one_row_each", {})}}


def in_files(board, queries):
    """The queries in a few files, each one statement."""
    groups = [[]]
    for name in queries:
        if groups[-1] and (len(groups[-1]) == MOST_IN_ONE or sum(len(queries[each]) for each in groups[-1]) + len(queries[name]) > LONGEST):
            groups.append([])
        groups[-1].append(name)
    asked, run = board.known.setdefault("asked", {}), []
    folder = board.path / "check"
    inside_state(board.path.parents[2], folder)
    folder.mkdir(exist_ok=True)
    for group in filter(None, groups):
        file = folder / f"{len(asked) + 1}.sql"
        put_text(file, "\nUNION ALL\n".join(queries[name] for name in group) + "\n")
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
    if "error" in row:
        row = {**row, "error": warehouse_message(row["error"])[:500]}
    pending = board.known.get("recheck", [])
    if row["id"] in pending:
        pending.remove(row["id"])
    if str(row["id"]).startswith(JOINS):   # one that fails proves nothing, and nobody has to do anything about it
        board.known.setdefault("one_row_each", {})[row["id"]] = "error" not in row and same_value(row.get("parts"), row.get("total"))
        return
    if row["id"] in board.lists:
        if "error" not in row:
            board.lists[row["id"]].pop("error", None)
        board.lists[row["id"]].update({"error": row["error"]} if "error" in row else {"rows": row.get("parts")})
        return
    tile, number = find(board, row["id"])
    if tile:
        checked = tile.setdefault("checked", {})
        before = checked.get(number["id"], {})
        result = {"error": row["error"]} if "error" in row else {fact: row.get(fact) for fact in (*FACTS, *PLACES)}
        if ("error" in before or "error" in result or number["id"] not in checked or tile["id"] in number.get("every_part", [])
                or any(not same_value(before.get(fact), result[fact]) for fact in FACTS if fact not in ("in_order", "mixed") or before.get(fact) is not None)
                or any(before.get(place) != result[place]
                       and not (result[place] and axis(board, tile)[0] == "date" and str(before.get(place))[:10] == result[place])
                       for place in PLACES)):
            forget_comparison(number, tile["id"])
        checked[number["id"]] = result
    if not tile or tile["id"] == number.get("tile"):
        changed = "error" in row or "value" not in number or not same_value(number["value"], row.get("total"))
        if not tile and changed:
            forget_comparison(number, "total")
        number.pop("error", None)
        if not number.get("declared_text"):
            number.pop("text", None)
        if "error" in row:
            number.pop("value", None)
            number["error"] = row["error"]
        else:
            if changed:
                number["value"] = row.get("total")
            if number["value"] is not None and shown.as_number(number["value"]) is None:
                number["text"] = True
    board.update_verdict(number)


def same_value(before, after):
    if isinstance(before, bool) or isinstance(after, bool):
        return before is after
    if before == after:
        return True
    try:
        return Decimal(str(before)) == Decimal(str(after))
    except InvalidOperation:
        return False


def forget_comparison(number, place):
    if number.get("compared", {}).pop(place, None) is False:
        number.pop("accepted_difference", None)
    for field in ("apart", "seen_in_charts"):
        number.get(field, {}).pop(place, None)
    if place in number.get("every_part", []):
        number["every_part"].remove(place)
        if not number["every_part"]:
            number.pop("every_part")
    for field in ("unsure", "other_day"):
        if place in number.get(field, []):
            number[field].remove(place)
    number.get("compared_rows", {}).pop(place, None)
    if place == "total":
        number.pop("seen", None)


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
    error = warehouse_message(given["error"])
    if len(names) == 1:
        record(board, {"id": names[0], "error": error})
        return what_is_left(board)
    queries = to_run(board)
    bad, fine = split_by(error, [name for name in names if name in queries], queries)
    run = [each for part in (*bad, fine) for each in in_files(board, {name: queries[name] for name in part})]
    board.save()
    return {"ok": True, "run": run, "next": "One of these fails and the rest is fine. Run them, and give each result to: results"}


def one_run(words, sql, folder, *, allow_empty=False):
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
        raise Problem(f"The command could not run: {warehouse_message(error)}") from None
    finally:
        file.unlink()
    if isinstance(rows, list) and (rows or allow_empty) and all("id" in row for row in rows):
        return rows, None
    return None, TOO_LONG if isinstance(rows, dict) and rows.get("waiting") else warehouse_message(rows["error"]) if isinstance(rows, dict) and "error" in rows else said


def printed(words, text):
    """What a command printed as rows, and what it said when there are none."""
    words = [shutil.which(words[0]) or words[0], *words[1:]]   # on Windows some of them are .cmd files
    env = {**os.environ, "SNOWFLAKE_CLI_SQL_LOCAL_ONLY": "true"}   # text in a query can't make snow fetch a script
    env.setdefault("PGOPTIONS", "-c default_transaction_read_only=on")
    done = subprocess.run(words, input=text, capture_output=True, encoding="utf-8", errors="replace", timeout=LONGEST_WAIT,
                          env=env)
    said = warehouse_message(done.stderr or done.stdout)
    return rows_in(done.stdout) if not done.returncode else None, " ".join(said.split())[-600:] or "it printed nothing"


def words_of(command):
    if os.name != "nt":
        return shlex.split(command)
    words = shlex.shlex(command, posix=True, punctuation_chars=False)
    words.whitespace_split, words.escape, words.commenters = True, "", ""   # a backslash is part of a path there
    return list(words)


def with_a_tool(board, command):
    with tool_queries(board, command) as (words, folder):
        return run_with_tool(board, words, folder)


@contextmanager
def tool_queries(board, command):
    folder = board.path / "check"
    inside_state(board.path.parents[2], folder)
    folder.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=folder) as name:
        yield words_of(command), Path(name)


def run_with_tool(board, words, folder):
    """Run what is left with the person's own command line tool. A query that can't be wrong tells a bad query from a bad command, first and
    before any number is blamed. Everything is saved as it comes in, so that a run that was stopped goes on where it was."""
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


def is_duckdb(path):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return stream.read(12)[8:] == b"DUCK"


def on_duckdb(board, path, queries, most=MOST_PARTS):
    """What each query gave, in one go: starting the reader takes longer than asking it."""
    import runtime
    tables = sorted({name for each in [*board.numbers.values(), *board.tiles.values(), *board.lists.values()] for name in each.get("tables", [])})
    return runtime.ask_duckdb(path, queries, tables, board.path / "duckdb", most)


def on_a_file(board, path):
    """Run what is left on a local SQLite or DuckDB file, which is opened to read only."""
    if is_duckdb(path):
        while queries := to_run(board):
            for (name, _), answer in zip(queries.items(), on_duckdb(board, path, list(queries.values()), 1)):
                record(board, {**answer["rows"][0], "id": name} if answer.get("rows") else {"id": name, "error": answer.get("error", "It gave no row.")})
            board.save()
        return what_is_left(board)
    with file_queries(board, path) as con:
        while queries := to_run(board):
            for count, (name, query) in enumerate(queries.items(), 1):
                try:
                    record(board, dict(zip(("id", *FACTS, *PLACES), con.execute(query).fetchone() or (name, 0))))
                except sqlite3.Error as error:
                    record(board, {"id": name, "error": str(error)})
                if count % MOST_IN_ONE == 0 or count == len(queries):
                    board.save()
    return what_is_left(board)


@contextmanager
def file_queries(board, path):
    not_sqlite = f"{path.name} is not a SQLite or DuckDB database. For a warehouse, leave --database out."
    if not path.is_file():
        raise Problem(not_sqlite)
    with path.open("rb") as stream:
        if stream.read(15) != b"SQLite format 3":
            raise Problem(not_sqlite)
    schemas = {name.split(".")[0].lower() for each in board.numbers.values() for name in each.get("tables", []) if "." in name} - {"main", "temp"}
    if len(schemas) > 10:
        raise Problem(f"The dashboard's tables are in {len(schemas)} schemas, and one SQLite file can stand for ten.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as con:
        for schema in sorted(schemas):
            con.execute(f'ATTACH ? AS "{schema}"', (path.as_uri() + "?mode=ro",))
        con.execute("PRAGMA query_only = ON")
        yield con


def fingerprint(rows, value_key):
    """Of a chart's rows for one number, so that it is known later whether they are still the ones that were compared."""
    return hashlib.sha256(json.dumps(sorted([[str(value) for key, value in sorted(row.items()) if key.startswith("part_") and key != "part_count"], str(shown.as_number(row.get(value_key)))]
                                            for row in rows)).encode("utf-8")).hexdigest()


def chart_rows(board, queries, database=None, command=None):
    found = {}
    if not queries:
        return found
    if database and is_duckdb(database):
        return dict(zip(queries, (answer.get("rows") for answer in on_duckdb(board, database, list(queries.values())))))
    if database:
        with file_queries(board, database) as con:
            for sql, query in queries.items():
                try:
                    cursor = con.execute(query)
                    found[sql] = [dict(zip((column[0] for column in cursor.description), row)) for row in cursor.fetchmany(MOST_PARTS)]
                except sqlite3.Error:
                    found[sql] = None
    else:
        with tool_queries(board, command) as (words, folder):
            for sql, query in queries.items():
                found[sql], _ = one_run(words, query, folder, allow_empty=True)
    return found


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
