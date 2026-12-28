# Privacy in BI Migration

Unless you choose to use Atlan Trident, your dashboards, your data and your numbers never go to Atlan. The plugin sends no
usage events. This page names every place that something goes to.

## Where things go

| Place | When | What |
|---|---|---|
| **PyPI and GitHub** | Once you agree to download packages. After an update of the plugin, for the packages you agreed to before | A request for each package. PyPI, and GitHub for the one that Atlan makes, see your IP address, as with any download. If your computer has no suitable Python and you agree, uv gets one from GitHub |
| **Microsoft** (`login.microsoftonline.com`, `api.fabric.microsoft.com`, `api.powerbi.com`) | When you give it the link to a Power BI report, and say yes | Your sign-in, in your browser or as you set it in your environment. It downloads the report's definition and its model's formulas, not its data. When you ask it to compare with Power BI's own numbers, it also sends one query to that model, or one for each number, and gets a total, the lowest and the highest back, with the name of the part that each of those two is |
| **Your Tableau site** | When you give it the link to a workbook | A personal access token, or another sign-in that you set in your environment. It downloads the workbook and the data sources it uses, without their data |
| **Your warehouse or database** | When it checks the numbers | SELECT statements that give one short row for each number and each chart, and the number of rows for a list, through your own command line tool or connector and under your own sign-in. If you use a connection that your company set up in Atlan Trident, the queries and their answers go through Trident |
| **Atlan Trident** (`api.atlan.com`) | Only when you save metrics there, or use a warehouse that your company connected there, and after you sign in. In Claude, the app itself also checks once, at its first start, whether the connection needs a sign-in | The metrics you chose to save: their names and other names, their meaning, which can hold the dashboard's own formula, their SQL with the names of tables and columns, the kind of warehouse, their unit and breakdowns, and where each one comes from: the names of the dashboard and of the page or chart. With each goes an example question made from its name, such as "What is our net revenue?". To see which metrics are there already, it asks for the names in the workspace you chose. Trident keeps a record of each visit that others in your organization may see, with a general purpose such as "Save a dashboard's metrics". The record holds neither the queries nor the rows |
| **The maker of your AI tool** | While you use it | What is in your conversation: the names on the dashboard, its formulas, the SQL, and one total, lowest and highest for each number. For a chart, also what its lowest and highest part are called, such as a region, a month or a customer. No other rows of your data. That is under your agreement with them, such as Anthropic for Claude or OpenAI for Codex |

A dashboard that you give as a file is read on your computer and sent nowhere.

## What stays on your computer

- **In your project, in `.atlan-analytics/`:** what was read from the dashboard, the queries, each number's results, the rules you
  keep, and the list of what moved. It holds formulas, names of tables and totals, so look at it before you share the project.
  `definitions.json` holds only the rules and is meant to be shared.
- **The live page** reads the selected dashboard's results from your project. Its address contains a random key and works
  only on this computer. The server stops after 20 minutes without a viewer. The page loads nothing from the internet.
- **The saved page,** `what-moved.html`, opens without a server. It holds names, formulas, SQL, totals and the names of the
  lowest and highest chart parts. Review these before sending the file to anyone.
- **Power BI's access token,** so that you don't sign in for every step. It is one small file in `pbi_definition_extract` in your
  user cache (`~/.cache`), which only your user can open. The token stops working after about an hour. You can delete the file at
  any time.
- **Which packages you agreed to:** `atlan/bi-migration/setup.json` in your user cache. The packages themselves are in uv's cache.
- **While it saves to Trident:** a temporary folder with the metrics and a one-time secret, which only you can open. It is removed
  once the metrics are sent. One that was never sent is removed the next time you save metrics, if it is over an hour old by then.

It never asks for a password, key or token in the conversation. If you ask it to remember where you share things, it writes the
workspace to `.atlan/share.json` in your project.

## Questions

Ask, or request deletion, in [an issue](https://github.com/atlan-oss/bi-migration/issues) without personal details, or write to
[privacy@atlan.com](mailto:privacy@atlan.com). Atlan's general policy: [atlan.com/privacy-policy](https://atlan.com/privacy-policy/).

This page changes in the same release as any change to what the plugin sends.
