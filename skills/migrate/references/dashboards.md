# Getting a dashboard

Read only the part you need. Never ask for a password, key or token, and never open a file that holds one.

## Files that can be read

| | |
|---|---|
| **Power BI** | `.pbip` project or its folder, `.pbit` template, `.pbix` file, `.bim` model, a folder of `.tmdl` files, `.rdl` paginated report |
| **Tableau** | `.twbx` and `.twb` workbook, with the `.tdsx` of a published data source next to it |

- **A `.pbix` with a live connection** holds no formulas: they are in the model it connects to. Use the report's link, or ask for the model.
- **A dashboard whose data is inside the file**, from Excel or an extract, has no table behind it, so there is nothing to run its numbers on.
  Ask which warehouse table holds the same data.
- Looker, Qlik and others can't be read. Say so.

## A Power BI link

1. Say what happens and wait for a yes: "I'll open Microsoft's sign-in page in your browser, and then download the report's definition and its
   model's formulas. Not its data. Shall I?"
2. Run `MIGRATE read <link>` in the background, because it waits for the sign-in, and tell them to sign in. Where no browser can open, it prints
   an address and a code: give them both. It remembers the sign-in for about an hour.
3. It needs at least Contributor on the workspace. When Power BI refuses, tell them what `error` says to ask for, and offer the file: in Power BI,
   **File**, **Download this file**, with the report and its data. That file holds rows of data, so ask first.

A report in **My workspace** can only be downloaded.

## A Tableau link

A download from the browser needs no token, so offer it first: on the workbook, **Download**, **Tableau Workbook**, and **Download** on each published
data source that it uses. Keep the files in one folder and give that folder to `MIGRATE read`.

Without download rights, a personal access token works. The person makes it in Tableau under **My Account Settings**, and sets it in the
environment that this app starts with, never in the chat: `TABLEAU_SERVER_URL`, `TABLEAU_SITE`, `TABLEAU_PAT_NAME` and `TABLEAU_PAT_SECRET`. Then
`MIGRATE read <link>`.

**A published data source that can't be downloaded:** the workbook has a copy of its fields, and only where the tables are is missing. It is on the
data source's page in Tableau, under **Lineage**. Write it next to the workbook as `<data source name>.lineage.json`, and read again:

```json
{"datasource": "<its name>", "connection": "snowflake", "database": "<DB>", "schema": "<SCHEMA>", "tables": ["<TABLE>", "<OTHER_SCHEMA>.<TABLE>"],
 "source": "Tableau lineage page"}
```
