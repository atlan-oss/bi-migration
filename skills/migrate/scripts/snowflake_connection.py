"""Which of the person's own Snowflake CLI connections reaches the account that a dashboard's tables are in. It only reads the CLI's list, and of that only
names and places: the list can hold masked secrets and fields that nobody knows yet, so everything else is dropped. The CLI keeps the sign-in."""
import json
import re
import shutil
import subprocess

from board import Problem

FIELDS = ("account", "role", "warehouse")
HOST = re.compile(r"([\w.-]+)\.snowflakecomputing\.com", re.I)
CALL = re.compile(r'Snowflake\.Databases\(\s*"([^"]+)"\s*,\s*"([^"]+)"')


def account_key(value):
    return re.sub(r"\.snowflakecomputing\.com$", "", str(value).strip().casefold())


def named_in(facts):
    """The account, and the warehouse where the model names one, from what the dashboard says about its tables."""
    text = "\n".join(str(value) for table in facts.get("tables") or [] for value in _texts(table.get("source_lineage") or {}))
    call, host = CALL.search(text), HOST.search(text)
    if not call and not host:
        return {}
    return {"account": account_key(call[1] if call else host[1]), **({"warehouse": call[2]} if call else {})}


def _texts(value):
    if isinstance(value, dict):
        for each in value.values():
            yield from _texts(each)
    elif isinstance(value, list):
        for each in value:
            yield from _texts(each)
    elif isinstance(value, str):
        yield value


def connections():
    tool = shutil.which("snow")
    if not tool:
        raise Problem("The Snowflake CLI isn't on this computer. Use a connector, or ask them to install it and sign in.")
    try:
        done = subprocess.run([tool, "connection", "list", "--all", "--format", "JSON"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
        rows = json.loads(done.stdout) if not done.returncode else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        rows = None
    if not isinstance(rows, list):
        raise Problem("The Snowflake CLI didn't give its list of connections. Ask them which connection to use.")
    found = []
    for row in rows:
        name = row.get("connection_name", row.get("name")) if isinstance(row, dict) else None
        values = row.get("parameters", row) if name else None
        if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name) and isinstance(values, dict):
            found.append({"connection": name, "is_default": row.get("is_default") is True,
                          **{field: values[field] for field in FIELDS if isinstance(values.get(field), str) and 0 < len(values[field]) <= 256}})
    return found


def find(wanted):
    """The one connection to use, or the ones to choose from."""
    here = [each for each in connections() if account_key(each.get("account", "")) == wanted["account"]]
    exact = [each for each in here if wanted.get("warehouse") and str(each.get("warehouse", "")).casefold() == wanted["warehouse"].casefold()]
    here = exact or here
    if len(here) > 1:
        here = [each for each in here if each["is_default"]] or here
    if not here:
        raise Problem(f"None of the connections in the Snowflake CLI is for {wanted['account']}, where this dashboard's tables are. They can add one with: snow connection add", account=wanted["account"])
    if len(here) > 1:
        return {"choose_from": [{field: each[field] for field in ("connection", *FIELDS) if field in each} for each in here[:8]]}
    name = here[0]["connection"]
    return {**{field: here[0][field] for field in ("connection", *FIELDS) if field in here[0]}, "with": f"snow sql -c {name} --format json --enable-templating NONE -i"}
