# Getting a dashboard

Read only the part you need. Never ask for a password, key or token, and never open a file that holds one.

## Files that can be read

| | |
|---|---|
| **Power BI** | `.pbip` project or its folder, `.pbit` template, `.pbix` file, `.bim` model, a folder of `.tmdl` files, `.rdl` paginated report |
| **Tableau** | `.twbx` and `.twb` workbook, with the `.tdsx` of a published data source next to it |

- **A `.pbix` with a live connection** holds the pages and no formulas: those are in the model it connects to. Use the report's link. Or ask for the model, a `.bim` file or a folder of `.tmdl` files, and read
  both together: `MIGRATE read <report.pbix> --model <the model>`. [In their browser](power-bi-browser.md) you can copy the formulas yourself.
- **A dashboard whose data is inside the file**, from Excel or an extract, has no table behind it, so there is nothing to run its numbers on.
  Ask which warehouse table holds the same data, or whether the data is there as CSV files.
- **The data is there as CSV files,** such as extracts beside the dashboard: read it with `--dialect sqlite`, then `MIGRATE data <their folder>` makes one new SQLite file from them, in the
  project's private folder. It takes a file for the table of the same name. For `tables_without_a_file`, ask which one it is, and add `--table <file>=<table>`. Say how many rows each table has and
  what each column became, and that the numbers then stand for these files. Go on with `MIGRATE check --database <file>`.
- **Any other tool,** or a dashboard of which they only have a picture: [Any other dashboard](#any-other-dashboard).

## A Power BI link

1. Say what happens and wait for a yes: "I'll open Microsoft's sign-in page in your browser, and then download the report's definition and its
   model's formulas. Not its data. Shall I?"
2. Run `MIGRATE read <link>` in the background, because it waits for the sign-in, and tell them to sign in. Where no browser can open, it prints
   an address and a code: give them both. It remembers the sign-in for about an hour.
3. It needs at least Contributor on the workspace. When Power BI refuses, tell them what `error` says to ask for, and offer the file: they download it in Power
   BI with **File**, **Download this file**, or [you do it in their browser](power-bi-browser.md). It can hold rows of data, so ask first.

**The link of a workspace:** the same sign-in. `MIGRATE read <link>` then returns only the names of its reports and their pages, and reads none of them. Ask "Which
report should I move?", with the page counts beside the names, and read the one they pick by its `link`. One report only: name it and go on.

A report in **My workspace** can only be downloaded.

## A Tableau link

A download from the browser needs no token, so offer it first: on the workbook, **Download**, **Tableau Workbook**, and **Download** on each published
data source that it uses. When you can use their signed-in browser, offer to do it for them, and wait for a yes: "The files can hold rows of its data." Keep the files in one folder and give that folder to `MIGRATE read`.

When a browser download isn't practical, such as for a job that runs on its own, a personal access token works too. It signs them in and gives no more rights: who may not download in the browser may not
with a token either. The person makes it in Tableau under **My Account Settings**, and sets it in the
environment that this app starts with, never in the chat: `TABLEAU_SERVER_URL`, `TABLEAU_SITE`, `TABLEAU_PAT_NAME` and `TABLEAU_PAT_SECRET`. Then
`MIGRATE read <link>`.

Other ways to sign in work too, each set in the environment that this app starts with, together with `TABLEAU_SERVER_URL` and `TABLEAU_SITE`. Offer them only when a token
isn't possible, or when they are set already:

| | |
|---|---|
| **Tableau Server, or Tableau Cloud without single sign-on or a second factor** | `TABLEAU_USERNAME` and `TABLEAU_PASSWORD` |
| **A connected app that their admin set up** | `TABLEAU_CONNECTED_APP_CLIENT_ID`, `TABLEAU_CONNECTED_APP_SECRET_ID`, `TABLEAU_CONNECTED_APP_SECRET_VALUE` and `TABLEAU_USERNAME` |
| **A token that another system made** | `TABLEAU_JWT`, or `TABLEAU_UAT` for a unified access token |

**They may not download the workbook:** no sign-in changes that. Its owner can: ask them for the `.twbx`, or to allow **Download/Save a Copy** for this person. Without the owner, move it from
[a screenshot of each page](#any-other-dashboard), with SQL written for each number.

**A published data source that can't be downloaded:** the workbook has a copy of its fields, and only where the tables are is missing. It is on the
data source's page in Tableau, under **Lineage**. Write it next to the workbook as `<data source name>.lineage.json`, and read again:

```json
{"datasource": "<its name>", "connection": "snowflake", "database": "<DB>", "schema": "<SCHEMA>", "tables": ["<TABLE>", "<OTHER_SCHEMA>.<TABLE>"],
 "source": "Tableau lineage page"}
```

## Any other dashboard

For Metabase, Superset, Redash, Mode, Looker, Qlik, QuickSight and the like, and for a picture of any dashboard. No packages, no download.

1. **Get the rule behind each tile,** in the first way that works:
   - **The tile's own query,** `"queries": "its own"`. Metabase, Superset, Redash and Mode show it for each chart. Ask for it, or for an export that holds it, and take it as it is:
     change only the name of the number's column to `v`. These are the dashboard's own rules, like the formulas in a Power BI file.
   - **Only a picture.** It shows the numbers and the layout, and not how anything is counted. So ask once for the rest, and say why: "With the file or its queries I can take over the real rules. From a picture I'd have
     to guess them, and a guess can fit today and be wrong next month." In Power BI it is **File**, **Download this file**, in Tableau **Download**, **Tableau Workbook**, in Looker and Metabase the SQL of each tile.
   - **They can't get it,** because the tool is gone or not theirs: go on with `"queries": "written"`. Write the SQL from the tables in their warehouse. Then list in one message what each number counts by it, in plain
     words, and ask them to say yes or to correct it. Point to what the picture can't settle: which day counts as late, whether cancelled orders are in. For the ones they confirm, give `"confirmed": true` to
     `MIGRATE describe`, never on your own. The others are on the page, marked, and aren't kept or saved for the team, also when their number fits.
2. **Give it to `MIGRATE begin`,** as JSON on standard input, every tile in one go:

```json
{"dashboard": "Sales", "tool": "Metabase", "from": "its export of 28 December", "queries": "its own", "dialect": "snowflake", "filters": "none", "tiles": [
  {"page": "Overview", "title": "Revenue", "visual": "card", "format": "$#,##0", "shows": "$1,204,310", "meaning": "Money from paid orders, before refunds.",
   "sql": "SELECT SUM(o.amount) AS v FROM sales.orders o WHERE o.status = 'paid'"},
  {"page": "Overview", "title": "Revenue by month", "number": "Revenue", "visual": "line", "by": {"Month": "date"},
   "sql": "SELECT DATE_TRUNC('month', o.paid_on) AS month, SUM(o.amount) AS v FROM sales.orders o WHERE o.status = 'paid' GROUP BY 1"}]}
```

   - `tool` is what the dashboard was made with. Leave it out when nobody says, and never write "screenshot" there.
   - `shows` is the number as it stands on the dashboard, with its sign and its K or M. Copy it before any SQL has run, and never from a query's result.
     When you can't read every digit for certain, leave it out. Never work it out from a chart or from the data.
   - `format` is how the dashboard writes it: `£#,##0`, `0.0%` for a share such as 0.341. For thousands with a K it is `£#,##0,K`, for millions `$0.0,,M`: each
     comma before the letter divides by a thousand. `formats_left_out` names a format that would show another number.
   - `sql` is one SELECT with the number `AS v`. Leave it out when you don't know yet: `MIGRATE write <id>` adds it later, with `"queries": "its own"` beside it when it is the tile's own query.
   - `by` names what a chart is broken down by, each a `date`, a `number` or a `text`. A chart of the same number has the same `number`.
   - A filter that is set on the dashboard, such as "last 30 days" or one region, belongs in the SQL and in the `meaning`, and its name in `filters`. An exact number or an export from
     that same view can follow later, with the same words after `--filters`. When the picture shows
     every filter and none is set, `filters` is `none`. When you can't see it, leave `filters` out and ask: without it, an equal number isn't called the same.
3. **Go on with step 2 of the skill.** `MIGRATE check` compares each `shows` by itself. The dashboard's own queries need no comparison to be kept. For SQL that you wrote:
   - A rounded number such as `$1.2M` can't prove it. Ask for the exact one: it is often in the tooltip or in an export.
   - When you ask for a number that is missing or rounded, don't add what the data gives or what it should be. People say yes to a number that they are told, and then nothing was compared.
   - The values in a chart need its exported data: `MIGRATE compare --tile <id> <file.csv>`. Where the picture has a number written on every bar or point,
     you can type those into the file. Never read a value off a bar's length or an axis.
   - When a number differs after two tries, stop: it goes on the list. Never bend the SQL until it fits.
   - A number that isn't compared or confirmed yet is on the page and is no rule: `MIGRATE keep` names it under `not_kept`, with the reason. Never say that it was kept.
   - Delete the files that you made for the JSON and the values once they are read in.
