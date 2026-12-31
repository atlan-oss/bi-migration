# Connectors

BI Migration reads the dashboard you name and runs read-only queries with access you already have. It never asks for a
password, key or token in the conversation.

## What it uses

| Tool | What it does | When you need it |
|---|---|---|
| Power BI | Reads a report definition and its model's formulas. It can also ask the model for the numbers to compare | For a Power BI report link |
| Tableau | Downloads the workbook and the data sources it uses without their data. A download in the browser can hold rows of the data | For a Tableau workbook link |
| Warehouse query tool | Runs a SELECT for each number and chart. You can use an existing connector or a signed-in command line tool | To check the numbers. A local SQLite file also works |
| Atlan Trident | Shares the kept numbers as metrics. It can also run queries with a warehouse connection your company set up there | When you choose to share the metrics or use one of those warehouse connections |

## How to add access

- For a local dashboard, give BI Migration the file or folder. For a link, follow [Getting a dashboard](skills/migrate/references/dashboards.md).
- For a warehouse, use a connector in your AI tool or a command line tool you already use. Follow [Running the queries](skills/migrate/references/warehouses.md).
- Use a read-only account or role when one is available.

## Atlan

The plugin includes the `atlan-trident` connection at `https://api.atlan.com/mcp`. Its tools can also create, change, share and delete what you may change there, and act in the apps
that you connected to it. This plugin uses it to look up your workspaces and the metrics that are there already, to save what you chose and read it back, and to run the queries you asked for. For sharing, sign in to an Atlan account
and choose a workspace where you can save metrics. The plugin asks before sending your rules and their SQL. See
[Connect to Atlan Trident](skills/migrate/references/connect.md) and [Privacy](PRIVACY.md) for what the connection sends.
