"""Start the parts that need packages: reading a dashboard, and asking Power BI for its own numbers. Everything else here needs only Python."""
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import locked_runtime
from board import Problem

HERE = Path(__file__).resolve().parent


def empty(folder):
    """An empty folder of our own, inside .atlan-analytics/."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)


def groups_for(request):
    if "database" in request:
        return ["duckdb"]
    return ["pbix"] if request.get("path", "").lower().endswith(".pbix") else []


def can_sign_in(request):
    """A person signs in to Power BI in their browser, or an app with a secret or a token. The two ways that need more packages are left out.
    A Tableau link needs a sign-in of its own."""
    if request.get("tool") == "tableau" and "link" in request:
        if not os.environ.get("TABLEAU_SERVER_URL", "").strip() or not any(os.environ.get(f"TABLEAU_{name}", "").strip() for name in (
                "PAT_SECRET", "UAT", "JWT", "CONNECTED_APP_SECRET_VALUE", "PASSWORD")):
            raise Problem("Reading a Tableau link needs a sign-in that is set where this app starts, and there is none here: the server's address and a personal access token, "
                          "a name and password, a connected app, or a token from another system. Easiest without any: open the workbook in Tableau, "
                          "choose Download, Tableau Workbook, and give me the file. A published data source that it uses has a Download of its own.")
    if request.get("tool", "powerbi") != "powerbi" or not {"link", "workspace"} & request.keys():
        return
    chosen, given = os.environ.get("PBI_SIGN_IN", ""), lambda *names: all(os.environ.get(name, "").strip() for name in names)
    if chosen in ("certificate", "managed-identity") or not chosen and given("PBI_CLIENT_CERTIFICATE_PATH") and not (
            given("PBI_ACCESS_TOKEN") or given("PBI_TENANT_ID", "PBI_CLIENT_ID", "PBI_CLIENT_SECRET")):
        name = "PBI_SIGN_IN" if chosen else "PBI_CLIENT_CERTIFICATE_PATH"
        raise Problem(f"This computer is set to sign in to Power BI with a {'managed identity' if chosen == 'managed-identity' else 'certificate'} ({name}), "
                      f"and that isn't supported here. Start the app without {name} to sign in in the browser, or give me the report's file.")


def setup_check(groups):
    """The command to run next. It downloads nothing, and prints what to ask the person."""
    script = str(locked_runtime.words.PREPARE)
    quoted = "'" + script.replace("'", "''") + "'" if os.name == "nt" else shlex.quote(script)
    return f"{locked_runtime.python_launcher()} {quoted} --check {' '.join(groups or ['core'])}"


def say_what_repairs(groups):
    """A damaged package breaks the reader in any way at all, so look for one before blaming the dashboard."""
    try:
        locked_runtime.inspect_cache(groups)
    except ValueError as error:
        raise Problem(str(error)) from None


def start(request, folder, *, script=None, aloud=False):
    """Run with the locked packages. A sign-in says what the person has to do while it waits, on standard error."""
    can_sign_in(request)
    groups = groups_for(request)
    missing = locked_runtime.check_ready(groups)
    if missing == locked_runtime.SANDBOX_HELP:
        raise Problem(missing)
    if missing:
        what = "The package that reads a DuckDB file isn't" if groups == ["duckdb"] else "The packages that read dashboards aren't"
        raise Problem(f"{what} ready on this computer. {missing}", next=setup_check(groups))
    given = folder.with_name(f"{folder.name}-request.json")   # beside it: the engine reads into an empty folder
    given.write_text(json.dumps({**request, "folder": str(folder)}), encoding="utf-8")
    command = (locked_runtime.command(HERE / script, [given], groups) if script else
               [*locked_runtime._command(groups), "python", "-P", "-m", "metrics_agent.dashboard", str(given)])
    try:
        done = subprocess.run(command, env=locked_runtime.environment(["powerbi", "tableau"]),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=None if aloud else subprocess.PIPE, encoding="utf-8", errors="replace")
    finally:
        given.unlink(missing_ok=True)
    try:
        reply = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        say_what_repairs(groups)
        raise Problem("The reader stopped without an answer. " + locked_runtime.failure("" if aloud else done.stderr, features=groups)) from None
    if not reply.pop("ok"):
        if "could not finish" in reply["error"]:
            say_what_repairs(groups)
        raise Problem(reply.pop("error"), **reply)
    return reply


def translate(request, folder):
    return start(request, folder, aloud="link" in request)["read"]


def ask_duckdb(database, queries, tables, folder, most=5_000):
    """The rows that a DuckDB file gives to each query, or why it refused."""
    return start({"database": str(database), "queries": queries, "tables": tables, "most": most}, folder, script="duckdb_queries.py")["answers"]


def reports_of(workspace, folder):
    return start({"workspace": workspace}, folder, script="power_bi_numbers.py", aloud=True)["reports"]


def ask_power_bi(link, queries, folder):
    """What Power BI answers to each query: its rows, or why it refused."""
    return start({"link": link, "queries": queries}, folder, script="power_bi_numbers.py", aloud=True)["answers"]
