"""Ask Power BI for the numbers of a report's own model, with the sign-in that read the report. runtime.py starts this with its packages.

    power_bi_numbers.py REQUEST.json        {"link": "https://app.powerbi.com/groups/.../reports/...", "queries": ["EVALUATE ..."]}

It only reads: https://learn.microsoft.com/rest/api/power-bi/datasets/execute-queries-in-group. The person needs Build permission on the model.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from metrics_agent_powerbi import pbi_definition_extract as power_bi
from metrics_agent_powerbi import plug

WHY = {401: "Power BI refused the sign-in.", 403: "You may not query this report's model: it needs Build permission.", 404: "Power BI doesn't find this report."}


def connect():
    os.environ["METRICS_AGENT_ATTENDED"] = "1"
    how = plug.sign_in({})
    return power_bi.FabricClient(power_bi.acquire_token(argparse.Namespace(
        auth=how, tenant=os.environ.get("PBI_TENANT_ID", "").strip() or "organizations", client_id=power_bi.public_client_id(),
        scope=power_bi.DEFAULT_SCOPE, no_token_cache=False, sign_in_timeout=300)))


def ask(client, link, queries):
    workspace, report = re.search(r"/groups/([0-9a-f-]+)/reports/([0-9a-f-]+)", link).groups()
    _, _, about = client._request("GET", f"{power_bi.PBI_API}/groups/{workspace}/reports/{report}")
    address = f"{power_bi.PBI_API}/groups/{about.get('datasetWorkspaceId') or workspace}/datasets/{about['datasetId']}/executeQueries"
    answers = []
    for query in queries:
        if answers:
            time.sleep(0.5)   # it allows 120 queries a minute
        try:
            _, _, answer = client._request("POST", address, {"queries": [{"query": query}], "serializerSettings": {"includeNulls": True}})
            answers.append({"rows": answer["results"][0]["tables"][0]["rows"]})
        except power_bi.ApiError as error:
            if error.status != 400:
                raise
            answers.append({"error": str(error)[:300]})   # one formula that Power BI can't work out by itself
    return answers


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    try:
        reply = {"ok": True, "answers": ask(connect(), request["link"], request["queries"])}
    except (power_bi.AuthError, plug.SignInRefused) as error:
        reply = {"ok": False, "error": f"The sign-in to Power BI didn't work: {error}"}
    except power_bi.ApiError as error:
        reply = {"ok": False, "error": f"{WHY.get(error.status, 'Power BI could not answer.')} ({str(error)[:200]})"}
    print(json.dumps(reply, ensure_ascii=False))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
