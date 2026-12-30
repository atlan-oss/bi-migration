"""A dashboard whose data is only there as CSV files: a new SQLite file with the tables that its numbers ask for. It replaces nothing and needs no package.

SQLite reads "1.234,50" as 1.234 and adds that up, so a column that should hold numbers and doesn't is refused."""
import csv
import io
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from board import Problem

MOST_BYTES = 256_000_000
WHOLE, DECIMAL, DAY = re.compile(r"[+-]?(?:0|[1-9]\d*)"), re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"), re.compile(r"\d{4}-\d\d-\d\d(?:[T ].*)?")
WRITTEN = re.compile(r"[+-]?\s*[$£€¥]?\s*[+-]?\d[\d.,'\s]*\s*(?:[$£€¥%]|[A-Z]{3})?")   # 1.234,50 or £1,200 or 12 %
NUMBERS, DATES = ("int", "double", "decimal", "number", "currency", "real", "float"), ("date",)


def tables_of(board):
    """The tables that the numbers ask for, by the name that the SQLite file holds them under, with their columns where the dashboard names those."""
    found = {}
    columns = {table["name"].casefold(): table.get("columns", {}) for table in board.known.get("tables", []) if table.get("name")}
    for name in dict.fromkeys(name for number in board.numbers.values() if "sql" in number for name in number.get("tables", [])):
        short = name.rsplit(".", 1)[-1].strip('[]"`')
        if short.casefold() in {each.casefold() for each in found} and name.casefold() not in {each["name"].casefold() for each in found.values()}:
            raise Problem(f"Two tables of this dashboard are called {short}, and one SQLite file can hold only one of them.")
        found.setdefault(short, {"name": name, "columns": {key.casefold(): str(kind).casefold() for key, kind in columns.get(name.casefold(), {}).items()}})
    return found


def plain(name):
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def assign(tables, files, given):
    """Which file is which table: as they said, or by the same name."""
    chosen, by_name = {}, {file.name: file for file in files}
    for each in given:
        name, _, table = each.partition("=")
        match = next((known for known in tables if known.casefold() == table.rsplit(".", 1)[-1].casefold()), None)
        if name not in by_name or not match:
            raise Problem(f"Give each as FILE=TABLE, such as orders.csv=orders. {each} names no file or no table here.", files=sorted(by_name), tables=sorted(tables))
        chosen[match] = by_name[name]
    for table in tables:
        same = [file for file in files if plain(file.stem) == plain(table) and file not in chosen.values()]
        if table not in chosen and len(same) == 1:
            chosen[table] = same[0]
    missing = [table for table in tables if table not in chosen]
    if missing:
        raise Problem("Not every table of this dashboard has a file here. Ask which file it is, and give it as --table FILE=TABLE.", tables_without_a_file=missing,
                      files_left=[file.name for file in files if file not in chosen.values()])
    return chosen


def read(file):
    if file.stat().st_size > MOST_BYTES:
        raise Problem(f"{file.name} is larger than 256 MB. Load it into a database, and give me that.")
    try:
        text = file.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise Problem(f"{file.name} isn't saved as UTF-8. In Excel, save it as CSV UTF-8, and try again.") from None
    first = text.split("\n", 1)[0]
    mark = "\t" if "\t" in first else ";" if first.count(";") > first.count(",") else ","
    header, *rows = [line for line in csv.reader(io.StringIO(text, newline=""), delimiter=mark) if line] or [[]]
    header = [name.strip() for name in header]
    if not header or not all(header) or len({name.casefold() for name in header}) != len(header):
        raise Problem(f"The first line of {file.name} has to name each column once.")
    for at, row in enumerate(rows, 2):
        if len(row) != len(header):
            raise Problem(f"{file.name}, line {at}: it has {len(row)} values, and there are {len(header)} columns.")
    return header, rows


def kind_of(values, wanted, where):
    """An id such as 007 stays a text. What the dashboard calls a number or a date has to be one that SQLite reads right."""
    filled = [value.strip() for value in values if value.strip()]
    if filled and all(WHOLE.fullmatch(value) and abs(int(value)) < 2 ** 63 for value in filled):
        found = "INTEGER"
    elif filled and all(DECIMAL.fullmatch(value) and not re.match(r"[+-]?0\d", value) and len(re.sub(r"\D", "", value)) < 16 for value in filled):
        found = "REAL"
    else:
        found = "TEXT"
    written = found == "TEXT" and filled and not all(DECIMAL.fullmatch(value) for value in filled) and all(WRITTEN.fullmatch(value) for value in filled) and not any(DAY.fullmatch(value) for value in filled)
    if found == "TEXT" and (written or any(word in wanted for word in NUMBERS)):
        if wrong := next((value for value in filled if not DECIMAL.fullmatch(value)), None):
            raise Problem(f"{where} should hold numbers, and {wrong[:40]} isn't one that SQLite reads right. Export it with a point for the decimals and without separators or signs.")
        found = "REAL"
    if any(word in wanted for word in DATES):
        if wrong := next((value for value in filled if not DAY.fullmatch(value)), None):
            raise Problem(f"{where} should hold dates, and {wrong[:40]} isn't written like 2026-12-30. Export it in that form.")
        found = "TEXT"
    return found


def make(board, folder, given, target):
    """The new file, and what went into it."""
    folder = Path(folder)
    files = sorted(each for each in (folder.iterdir() if folder.is_dir() else [folder]) if each.suffix.lower() in (".csv", ".tsv") and not each.name.startswith((".", "~$")))
    if not files:
        raise Problem(f"There is no CSV file in {folder}.")
    if target.exists() or target.is_symlink():
        raise Problem(f"{target.name} is there already, and nothing is replaced. Use it with check --database, or move it away.")
    tables = tables_of(board)
    if not tables:
        raise Problem("This dashboard names no table, so there is nothing to make.")
    chosen, ready = assign(tables, files, given), {}
    for table, file in chosen.items():
        header, rows = read(file)
        kinds = [kind_of([row[at] for row in rows], tables[table]["columns"].get(name.casefold(), ""), f"The column {name} in {file.name}") for at, name in enumerate(header)]
        ready[table] = header, kinds, rows
    part = target.with_name(f".{target.name}.part")
    part.unlink(missing_ok=True)
    quoted = lambda name: '"' + name.replace('"', '""') + '"'   # noqa: E731
    try:
        with closing(sqlite3.connect(part)) as con, con:
            for table, (header, kinds, rows) in ready.items():
                con.execute(f"CREATE TABLE {quoted(table)} ({', '.join(f'{quoted(name)} {kind}' for name, kind in zip(header, kinds))})")
                con.executemany(f"INSERT INTO {quoted(table)} VALUES ({', '.join('?' * len(header))})", (
                    [None if not value.strip() else value if kind == "TEXT" else value.strip() for value, kind in zip(row, kinds)] for row in rows))
        part.rename(target)
    finally:
        part.unlink(missing_ok=True)
    return {"file": str(target), "tables": {file.name: table for table, file in chosen.items()}, "not_used": [file.name for file in files if file not in chosen.values()],
            "made": [{"table": table, "rows": len(rows), "columns": dict(zip(header, kinds))} for table, (header, kinds, rows) in ready.items()]}
