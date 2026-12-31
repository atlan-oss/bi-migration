"""Ask Power BI for the numbers of a report's own model, with the sign-in that read the report. runtime.py starts this with its packages.

    power_bi_numbers.py REQUEST.json        {"link": "https://app.powerbi.com/groups/.../reports/...", "queries": ["EVALUATE ..."]}

    or                                  {"workspace": "..."}, for the names of its reports and their pages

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

WHY = {401: "Power BI refused the sign-in.", 403: "You may not query this report's model: it needs Build permission. The numbers can be compared without it: read them on the dashboard, or give a screenshot.", 404: "Power BI doesn't find this report."}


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


def reports(client, workspace):
    """Every report in a workspace, with its pages where this sign-in may see them. No report is opened or downloaded."""
    found = []
    for item in client.get_paged(f"/workspaces/{workspace}/items?type=Report"):
        about = {"report": item.get("displayName") or item["id"], "link": f"https://app.powerbi.com/groups/{workspace}/reports/{item['id']}"}
        if len(found) < 25:
            try:
                _, _, pages = client._request("GET", f"{power_bi.PBI_API}/groups/{workspace}/reports/{item['id']}/pages")
                about["pages"] = [each.get("displayName") or each.get("name") for each in pages.get("value", [])]
            except power_bi.ApiError:
                pass   # the name is enough to choose by
        found.append(about)
    return sorted(found, key=lambda each: each["report"].casefold())


def main():
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    try:
        reply = {"ok": True, **({"reports": reports(connect(), request["workspace"])} if "workspace" in request else
                                {"answers": ask(connect(), request["link"], request["queries"])})}
    except (power_bi.AuthError, plug.SignInRefused) as error:
        reply = {"ok": False, "error": f"The sign-in to Power BI didn't work: {error}"}
    except power_bi.ApiError as error:
        if "workspace" in request and error.status in (403, 404):
            reply = {"ok": False, "error": "You may not see this workspace in Power BI, or it isn't there any more. Give me the link of one report, or its file."}
        else:
            reply = {"ok": False, "error": f"{WHY.get(error.status, 'Power BI could not answer.')} ({str(error)[:200]})"}
    print(json.dumps(reply, ensure_ascii=False))
    return 0 if reply["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
