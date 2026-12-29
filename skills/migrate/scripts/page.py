"""The same report for the live page and the file beside what-moved.md."""
import base64
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

import board as boards
import breakdowns
import shown
from migration_report import refusal_sentence

NOTICE = "This file holds names, formulas, SQL and totals. Review it before sending it to a colleague."
TEMPLATE = Path(__file__).with_name("page.html")
STATES = {"right": "Matches", "right in total": "Matches", "differs": "Differs", "not translated": "Didn't move",
          "fails": "Didn't move", "not compared": "Not compared", "not run": "Not compared"}
ORDER = {name: index for index, name in enumerate(("Differs", "Didn't move", "Not compared", "Matches in total only", "Matches"))}


REFUSALS = (
    (r"level.of.detail|fixed lod|at its grain", "This formula calculates a value for each group first. The translation cannot reproduce those groups exactly."),
    (r"viewer|userdomain|ismemberof", "The result depends on the viewer. This check has no matching viewer information."),
    (r"analytics extension|external [RP] |outside the warehouse", "Part of this formula runs outside the database."),
    (r"pass-through SQL|RAWSQL", "This formula uses custom SQL that the translator cannot verify."),
    (r"relationship|crossfilter|join", "The translator cannot link the tables the same way as the dashboard."),
    (r"calendar|date column|time.intelligence|dateadd|datepart|datetrunc|fiscal|table of dates", "The translator cannot use the same dates and calendar rules as the dashboard."),
    (r"table calculation|window|previous_value|densified|top n|running total", "This calculation depends on how the chart groups or orders its rows."),
    (r"filter|wider context|calculate", "The translator cannot apply the same filters as the dashboard."),
    (r"fixed.decimal|operand type|precision|blank\(\)", "The translator cannot guarantee the same values and precision for this calculation."),
    (r"source column|not a column|unknown column|calculated column", "The translator cannot read a column this formula needs."),
    (r"too large|size limit", "The translated calculation is too large to run."),
    (r"no rule for .*function|unsupported function", "This formula uses a function the translator cannot reproduce."),
)


def plain_reason(reason):
    return next((plain for pattern, plain in REFUSALS if re.search(pattern, reason, re.I)),
                "The translator could not find an exact translation for this formula.")


SQL_TOKENS = re.compile(
    r"""'(?:''|[^'])*'|"(?:""|[^"])*"|`(?:``|[^`])*`|\[(?:\]\]|[^\]])*\]|--[^\n]*|/\*.*?\*/"""
    r"|(?P<clause>\b(?:SELECT|FROM|WHERE|GROUP BY|ORDER BY|HAVING|LIMIT|OFFSET|QUALIFY|WITH|"
    r"UNION(?: ALL)?|(?:(?:LEFT|RIGHT|FULL)(?: OUTER)? |INNER |CROSS )?JOIN)\b)", re.I | re.S)


def sql_display(sql):
    tokens = []
    end = 0
    for match in SQL_TOKENS.finditer(sql):
        prefix = sql[end:match.start()]
        clause = bool(match["clause"])
        if clause and match.start():
            prefix = prefix.rstrip() + "\n"
        tokens.extend(((prefix, False), (match[0], clause)))
        end = match.end()
    return tokens + [(sql[end:], False)]


def formatted(value, pattern):
    """Use the numeric masks common to both tools. Keep an unknown format's value readable."""
    amount = shown.as_number(value)
    if amount is None or not math.isfinite(amount) or not pattern:
        return shown.plainly(value)
    masks = re.sub(r'^[cnp](?=[^a-z])', '', pattern).split(';')
    negative = amount < 0 and len(masks) > 1
    mask = masks[1] if negative else masks[2] if amount == 0 and len(masks) > 2 else masks[0]
    match = re.fullmatch(r'([^#0]*)([#,]*0)(?:\.([0#]+))?(,*)([^#0]*)', mask)
    if not match:
        return shown.plainly(value, pattern)

    def literal(part):
        return re.sub(r'"([^"]*)"|\\(.)', lambda m: m[1] or m[2] or '', part)

    prefix, whole, fraction, scale, suffix = match.groups()
    fraction = fraction or ''
    places = min(18, len(fraction))
    amount = abs(amount) * (100 if shown.is_share(mask) else 1) / (1000 ** min(6, len(scale)))
    digits = format(amount, (',' if ',' in whole else '') + f'.{places}f')
    if '#' in fraction and '.' in digits:
        integer, decimal = digits.split('.')
        decimal = decimal.rstrip('0').ljust(min(places, fraction.count('0')), '0')
        digits = integer + ('.' + decimal if decimal else '')
    sign = '-' if not negative and shown.as_number(value) < 0 else ''
    return sign + literal(prefix) + digits + literal(suffix)


def total_difference(number):
    if number.get("by") or "seen" not in number or "value" not in number:
        return ""
    ours = shown.as_number(number["value"])
    readings = shown.readings(number["seen"], share=shown.is_share(number.get("format")))
    if ours is None or len(readings) != 1 or not math.isfinite(ours):
        return ""
    delta = ours - readings[0][0]
    if delta == 0:
        return "Same total"
    if number.get("compared", {}).get("total") is True:
        return "Same at the precision shown"
    if shown.is_share(number.get("format")):
        distance = f"{abs(delta) * 100:,.8g} percentage points"
    else:
        distance = formatted(abs(delta), number.get("format"))
        if distance == formatted(0, number.get("format")):
            distance = f"{abs(delta):,.8g}"
    relative = f" ({abs(delta / readings[0][0]) * 100:.1f}%)" if readings[0][0] else ""
    return f"{distance}{relative} {'higher' if delta > 0 else 'lower'} than the dashboard value shown"


def number_row(board, n, rule):
    kind = boards.state(n)
    tiles = board.tiles_with(n)
    pattern = n.get("format")
    by = n.get("by", [])
    compared = n.get("compared", {})
    verdict = STATES[kind]
    if verdict == "Matches" and n.get("open_charts"):
        verdict = "Matches in total only" if compared.get("total") and not any(
            same for tile, same in compared.items() if tile != "total") else "Matches the parts compared"
    charts = []
    for tile in tiles:
        if not tile["by"]:
            continue
        facts = tile.get("checked", {}).get(n["id"], {})
        chart = {"place": tile["title"], "by": ", ".join(tile["by"]),
                 "state": {True: "Matches", False: "Differs", None: "Not compared"}[compared.get(tile["id"])]}
        for edge in ("low", "high"):
            if edge in facts:
                where = facts.get(edge + "_at")
                chart[edge] = formatted(facts[edge], pattern) + (f" ({where})" if where is not None else "")
        chart["difference"] = n.get("apart", {}).get(tile["id"], "")
        charts.append(chart)
    ways = list(by)
    if n.get("in_another_way"):
        chart = board.tiles.get(n["in_another_way"], {})
        if compared.get(chart.get("id")) is not False and "error" not in chart.get("checked", {}).get(n["id"], {}):
            ways = chart.get("by", [])
    elif not by and "sql" in n and "value" in n and kind != "fails":
        ways = [way["name"] for way in breakdowns.ways(board, n)[1]]
    rules = rule.get("rules", {})
    dates = n.get("dates", [])
    date = rules.get("date_column") or n.get("date") or (dates[0] if len(dates) == 1 else "")
    def column(value):
        return value.rsplit(".", 1)[-1].strip('[]"`')

    date = column(date)
    if not date and dates:
        date = "Still to choose from " + ", ".join(map(column, dates))
    has_total = "value" in n and not by
    seen = n.get("seen")
    why = n.get("why") or n.get("error") or ""
    refusal = refusal_sentence(why) if kind == "not translated" else None
    return {"id": n["id"], "key": [n["name"], n["filters"], n.get("nth")], "name": boards.label(n),
            "meaning": n.get("meaning") or rule.get("meaning") or n.get("description") or "",
            "state": STATES[kind], "verdict": verdict, "formula": n.get("formula") or "", "sql": n.get("sql", ""),
            "sql_display": sql_display(n.get("sql", "")),
            "remaining": ", ".join(c["place"] + " by " + c["by"] for c in charts if c["state"] == "Not compared"),
            "ours": formatted(n["value"], pattern) if has_total else "By " + ", ".join(by) if by else "",
            "dashboard": (seen if isinstance(seen, str) else formatted(seen, pattern)) if "seen" in n and not by else "",
            "difference": total_difference(n), "date": date, "exclusions": rules.get("exclusions", []),
            "filters": [boards.in_words(f["column"], f.get("op"), f.get("value"), f.get("negated")) for f in n["filters"]],
            "pages": list(dict.fromkeys(t["page"] for t in tiles)), "places": board.places(n), "charts": charts, "ways": ways,
            "why": "" if refusal else why, "help": {
                "not translated": refusal or plain_reason(why),
                "fails": "The query failed. Check its table and column names, then run it again.",
                "differs": "Check the dashboard filters and refresh date, then compare again."}.get(kind, "")}


def snapshot(board):
    numbers = [n for n in board.numbers.values() if not n.get("text")]
    definitions = boards.load(board.path.parents[1] / "definitions.json", {"definitions": []})
    rules = {r["name"]: r for r in definitions["definitions"] if r.get("dashboard") == board.path.name}
    step = "Read"
    for field, title in (("meaning", "Explained"), ("value", "Run"), ("compared", "Compared"), ("kept", "Kept"), ("in_trident", "Shared")):
        if any(field in n and (field == "value" or n[field]) for n in numbers):
            step = title
    rows = [number_row(board, n, rules.get(n.get("kept"), {})) for n in numbers]
    rows.sort(key=lambda row: ORDER.get(row["verdict"], ORDER[row["state"]]))
    name = board.known.get("dashboard") or Path(board.known["source"]).name
    for tile in board.tiles.values():
        if re.sub(r"[^a-z0-9]+", "-", tile["page"].lower()).strip("-") == name:
            name = tile["page"]
            break
    return {"name": name, "tool": board.tool, "step": board.known.get("step", step),
            "numbers": rows,
            "lists": [{k: row[k] for k in ("page", "title", "by", "rows", "why", "error") if k in row} for row in board.lists.values()]}


def document(data, live=False):
    template = TEMPLATE.read_text(encoding="utf-8")
    def source(tag):
        code = re.search(f"<{tag}>(.*?)</{tag}>", template, re.S)[1]
        return "'sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode() + "'"
    policy = (f"default-src 'none'; style-src {source('style')}; script-src {source('script')}; "
              + ("connect-src 'self'; " if live else "") + "base-uri 'none'; form-action 'none'")
    encoded = json.dumps(data, ensure_ascii=True, allow_nan=False).replace("<", r"\u003c")
    return template.replace("REPORT_POLICY", policy).replace("REPORT_MODE", "live" if live else "file").replace("REPORT_DATA", encoded), policy


def project_files(folder):
    files = (folder / "dashboard.json", folder.parents[1] / "definitions.json")
    if any(path.resolve() != path for path in files):
        raise boards.Problem("The page can only use dashboard files in this project.")
    return files


def read_board(folder):
    project_files(folder)
    return boards.Dashboard(folder)


def write_file(board):
    path = board.path / "what-moved.html"
    html, _ = document(snapshot(board))
    fd, tmp = tempfile.mkstemp(dir=board.path, prefix=".what-moved-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            out.write(html)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return {"file": str(path), "notice": NOTICE}


def command(project, options):
    board = read_board(boards.current_path(project, options.dashboard))
    if not options.file:
        import page_server
        address = page_server.address(project)
        if address:
            return {"ok": True, "url": address + board.path.name + "/", "open": "Open this address in a visible pane beside the chat when available. Otherwise open it in the browser. If neither opens, use page --file."}
    return {"ok": True, **write_file(board), "open": "Open the HTML file in a browser."}


def run(project, options):
    steps = {"read": "Read", "describe": "Explained", "write": "Explained", "check": "Run", "results": "Run",
             "compare": "Compared", "dashboard": "Compared", "keep": "Kept", "shared": "Shared"}
    token = boards.CURRENT_STEP.set(steps.get(options.command))
    try:
        reply = options.action(project, options)
    finally:
        boards.CURRENT_STEP.reset(token)
    if options.command == "keep":
        try:
            reply.update(write_file(read_board(Path(reply["list"]).parent)))
        except (OSError, ValueError, KeyError, TypeError, boards.Problem):
            reply["page_error"] = "The HTML page could not be written. The Markdown list is ready."
    return reply
