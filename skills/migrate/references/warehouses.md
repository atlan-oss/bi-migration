# Running the queries

Every query is one SELECT that returns a short row for each number: its id, how many parts it has, their total, lowest and highest, and what the lowest
and the highest part are called. A few only count a table's rows, with and
without its joins, so that a metric can be broken down without counting anything twice. No other data comes back, except for `compare --tile` with an exported chart: its values are read and compared by the script,
and stay out of the conversation. Use a read-only role when there is one. Never ask for, print or store a password, key or token.

## With a command line tool

The tool must be signed in already: if it isn't, the person signs in. `MIGRATE check --with '<command>'` sends each query to it on standard input. It
tries the command once first, and when a query fails, it finds out which number it was and goes on with the others. When the sign-in ends halfway, it
stops without blaming any number: they sign in again, and you run the same command once more.

| Warehouse | `<command>` |
|---|---|
| Snowflake | `snow sql -c <connection> --format json --enable-templating NONE -i` |
| BigQuery | `bq query --use_legacy_sql=false --format=json --max_rows=1000 --maximum_bytes_billed=100000000000` |
| PostgreSQL, Redshift | `psql -X --csv -v ON_ERROR_STOP=1 "<connection name>"` |
| Databricks | `databricks api post /api/2.0/sql/statements -p <profile> --json @{request:<warehouse id>}` |

**Snowflake, and they didn't name a connection:** `MIGRATE connection` looks for the one that reaches the account the dashboard's tables are in, and returns the
command under `with`. Say what it does and wait for a yes, because it reads the list of their Snowflake connections: "May I look which of your Snowflake connections
reaches this dashboard's tables? I only see their names, accounts, roles and warehouses." With `choose_from`, ask which one, and say its `note`: another role can see other rows. When they name a role or a
warehouse, add `--role` or `--warehouse`. Never guess a connection or a user name.

**No connection fits, or they have none:** the reply has `sign_in`, one command of the Snowflake CLI. Ask: "May I open Snowflake's sign-in? The Snowflake CLI adds a connection to its own list." On a yes, run it in
the background as it is and tell them to sign in, or let them run it when it asks for something. Then run `MIGRATE connection` again. Otherwise offer the `other_ways`. Never ask for a password.

BigQuery bills what a query reads. Say so before you start, and when the cap stops one, say how much it would read and ask.

## With a connector

Use a query tool that is already here, or one their company connected in Atlan Trident ([connect](connect.md), then `mcp__search_tools` with
"read-only SQL query on Snowflake", and run it with `mcp__call_read_tool` only).

For `MIGRATE look --connector` it is the same: run what is under `run`, and give `{"table-1.sql": [rows], "values-1.sql": [rows]}` to `MIGRATE look --results` on stdin,
with what the tool said in place of the rows where one failed.

1. `MIGRATE check` returns the queries under `run`. A long one is only in its file: read it from there.
2. Run each as it is. Give the rows to `MIGRATE results` on stdin, as the tool returned them:
   `[{"ID": "n1", "PARTS": 1, "TOTAL": "118681", "LOW": null, "HIGH": null}]`. JSON and CSV both work.
3. When one fails: `{"file": "1.sql", "error": "<what it said>"}`. The next reply holds the same queries in smaller files, until only the bad one is
   left out.
4. Go on until it says `done`. The breakdowns come after the totals.

## A file on this computer

`MIGRATE check --database <file>` runs them on a SQLite or a DuckDB file, opened to read only. Read the dashboard with `--dialect sqlite` or `--dialect duckdb` then.

**A DuckDB file** needs one more package. Before the first use, run `PREPARE --check duckdb`, together with the check in step 1 of the skill when both are needed: `PREPARE --check core duckdb`.
`plan`: ask as in that step, with the size it gives, and run `PREPARE --apply` with the same words on a yes. On a no, say that the numbers can't run on that file here. Never install
`duckdb` in another way. In an app with a sandbox, such as Codex, each command with `--database` needs your app's permission then, because it starts that package. Say so once,
and when the app can remember a permission, ask for one that covers `migrate.py` with this file.

## The tables have another name now

When every query fails because a table is missing, the dashboard may point to an old database. Ask where the tables are now. Don't guess. Then
read the dashboard again with `--moved <old>=<new>`, such as `--moved OLD_DB.SALES=NEW_DB.MART`: every query asks there from then on. When it was the role that couldn't see them, run the check with `--again` once that is solved: it runs only what failed.
