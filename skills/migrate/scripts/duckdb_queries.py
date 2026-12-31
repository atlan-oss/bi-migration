"""Run read-only queries on a DuckDB file. runtime.py starts this with its package.

    duckdb_queries.py REQUEST.json        {"database": "/orders.duckdb", "queries": ["SELECT ..."], "tables": ["shop.orders"], "most": 5000}

The file is opened to read only. Nothing else on the computer or the network is within reach of a query.
"""
import json
import sys
from pathlib import Path

import duckdb

SETTINGS = {"autoload_known_extensions": "false", "autoinstall_known_extensions": "false", "allow_community_extensions": "false", "python_enable_replacements": "false"}


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def connect(path, tables):
    """The dashboard calls a table shop.orders. Where the file has no schema shop, its own table orders answers to that name."""
    con = duckdb.connect(":memory:", config=SETTINGS)
    con.execute(f"ATTACH '{str(path).replace(chr(39), chr(39) * 2)}' AS the_file (READ_ONLY)")
    there = {(schema.lower(), table.lower()): (schema, table) for schema, table in con.execute(
        "SELECT table_schema, table_name FROM information_schema.tables WHERE table_catalog = 'the_file'").fetchall()}
    for name in tables:
        parts = [part.strip('"`[]') for part in name.split(".")]
        schema, table = (parts[-2] if len(parts) > 1 else "main"), parts[-1]
        found = there.get((schema.lower(), table.lower())) or there.get(("main", table.lower()))
        if found:
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {quoted(schema)}")
            con.execute(f"CREATE OR REPLACE VIEW {quoted(schema)}.{quoted(table)} AS SELECT * FROM the_file.{quoted(found[0])}.{quoted(found[1])}")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con


def run(con, queries, most):
    answers = []
    for sql in queries:
        try:
            if len(duckdb.extract_statements(sql)) != 1 or duckdb.extract_statements(sql)[0].type != duckdb.StatementType.SELECT:
                raise ValueError("Only one SELECT at a time.")
            found = con.execute(sql)
            names = [column[0] for column in found.description]
            answers.append({"rows": [dict(zip(names, row)) for row in found.fetchmany(most)]})
        except (duckdb.Error, ValueError) as error:
            answers.append({"error": " ".join(str(error).split())[:500]})
    return answers


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    try:
        reply = {"ok": True, "answers": run(connect(request["database"], request["tables"]), request["queries"], request["most"])}
    except duckdb.Error as error:
        reply = {"ok": False, "error": "The DuckDB file could not be opened: " + " ".join(str(error).split())[:300]}
    print(json.dumps(reply, ensure_ascii=False, default=str))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
