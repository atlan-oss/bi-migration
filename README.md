# BI Migration

Rebuild, migrate or replace your BI dashboards. You get a new page with its tiles and charts, drawn from your own data, and
its numbers as metrics that your team can use. It reads Power BI and Tableau files, and takes any other dashboard, such as from
Looker or Metabase, from its SQL. A plugin by Atlan for the AI tool you already use: Claude, Codex, GitHub
Copilot, Cursor, Snowflake Cortex Code and others.

```text
You    Rebuild sales-overview.pbix for me. We want to stop using Power BI.

Agent  Your new dashboard is ready: 4 pages, with 38 numbers and 12 charts from your own data.
       Say "refresh the dashboard" when you want newer numbers.

       Not on it: the sales forecast. Power BI works it out itself, so there is no formula to take over.
       Good to know: "Revenue" leaves out refunded orders.
       The formulas are the ones from Power BI. I haven't compared the results with what Power BI
       shows: send me a screenshot of it before you switch it off, and I will.

       Your team can use these same numbers in their own AI tools. Shall I save the 6 metrics
       behind them, such as Revenue, Orders and Margin, to Atlan Trident?
```

## Why

A dashboard holds years of decisions about what a number means: which orders count, which date, what is left out. Those rules
are locked in its formulas. This plugin takes them out as SQL that people and AI tools can use. A query that runs can still be
wrong, so it compares the numbers with the old dashboard when you want that, and says which ones were compared.

The new page has the old one's tiles and charts, drawn from your data with the same SQL. In Claude it is a Claude dashboard, private until you share it, with the SQL behind each
number under Sources. That takes a paid Claude plan and a claude.ai sign-in, in the desktop app or in Claude Code in the terminal. With an API
key, through a cloud provider, where your organization turned it off, and in other tools such as Codex, it is one HTML file that works offline. Where Claude has artifacts but no dashboards, that page becomes a private artifact.
Say "refresh the dashboard" when you want newer numbers.

## How it works

1. **Reads the dashboard,** every page of it or the ones you choose, and turns each number into SQL.
2. **Says what each number means** in plain words: what is counted, what is left out, which date it goes by.
3. **Runs each number once on your data,** read-only. Each gives back one short row: a total, and for a chart also the lowest and
   the highest part, with their names. A list of rows gives back only how many there are. Checks before and after that can also read a few values, as the table below says.
4. **Draws the new page** with the tiles and charts, and compares the numbers with the old dashboard when it can or when you want it. A report that it read from
   a Power BI link can be asked for its numbers. For the others, give a screenshot, or an exported sheet: then the values of that chart are compared, and it says so when there were too many to compare all.
5. **Keeps the numbers** as rules in your project. Each says whether it was compared. A number that differs from the dashboard is named, with both values. It is kept only when you ask for that, and then its rule and its metric say that it differs. A running total, a rank or a share is kept the way its chart
   shows it, because on its own it means nothing.
6. **Saves them for your team,** if you want: as metrics in Atlan Trident, each with the ways to break it down, such as by region or by product. "North sales" and "South sales" become one
   metric, Sales, that can be asked for each region. The query behind each chart is saved with it, and the metric says whether it was compared.

A live page opens beside your chat or in your browser. Filter by dashboard page or comparison result. Open a number
to see its meaning, formula, SQL and what was compared. `migrate.py page` reopens it. With several dashboards, add
`--dashboard NAME`. Use `page --file` for a snapshot at any point. Keeping the numbers also writes `what-moved.html`
beside `what-moved.md`. The HTML works offline and includes names, formulas, SQL and totals. Review it before sharing.

## What it can read

| | |
|---|---|
| **Power BI** | A project (`.pbip`), a template (`.pbit`), a report file (`.pbix`), a model (`.bim` or `.tmdl` files), a paginated report (`.rdl`), the link to a report, or the link to a workspace, to choose a report from |
| **Tableau** | A workbook (`.twbx`, `.twb`) with its published data sources next to it (`.tdsx`), or the link to one |
| **Any other dashboard** | From its own SQL, as a Metabase export holds it or as Looker shows it for each tile |
| **Only a picture of it** | Shows the numbers and not how they are counted. Your AI tool then has to work out each rule, and you say whether it is right. Until you do, it isn't kept. With the file or its SQL there is nothing to guess |
| **Where the data is** | A SQLite or DuckDB file, CSV files, Snowflake, Databricks, BigQuery, PostgreSQL, Redshift and others that your AI tool or a command line tool can query |

## What isn't supported

- **Other tools' own files,** such as a LookML project or a Qlik app. Give the SQL behind the charts.
- **A dashboard whose data is inside its file,** from Excel or an extract. There is no table to run its numbers on, unless you name
  one that holds the same data, or give the data as CSV files.
- **A `.pbix` that only connects to a model somewhere else,** on its own. It holds the pages and no formulas. Use the report's link, or give the model with it.
- **A report in My workspace by its link.** Download it and use the file.
- **A copy of the old layout,** or the dashboard built in another BI tool. You get one new page with its tiles and charts. Bars, columns, lines and tables keep their kind. A pie, a map
  or a gauge becomes bars, and the page says so. A chart with more than 30 parts shows 30 and folds the rest, and one with more than 5,000 shows the first 5,000. A list of rows isn't on the page: it is named there.
- **Some formulas.** They are on the list. Your AI tool can write the SQL for one, and it only counts when it gives the dashboard's number.

## Where it works

| Your app | What works |
|---|---|
| **Claude Code, the Code tab of the Claude desktop app, Codex,** and other tools that run commands on your computer | Everything here |
| **Cowork, and a chat on claude.ai** | Not the whole move, and we haven't tried it there yet. Claude runs its commands on a computer at Anthropic and not on yours. So it can't open a sign-in for Power BI on your screen, or use your warehouse's command line tool. Where your organization allows its packages, a dashboard file with its data as files can work, or a screenshot with a connector. Use Claude Code or the Code tab for the rest |
| **A tool that runs no commands** | Nothing. The numbers come from scripts, never from the AI's own reckoning |

## Install

It installs straight from this GitHub repository. Where a tool says "marketplace", it means the place a plugin comes from:
here, this repository.

**Claude Code**

```text
/plugin install bi-migration --marketplace atlan-oss/bi-migration
```

**Claude desktop app:** **Customize**, **Plugins**, **Add**, **Add marketplace**, `atlan-oss/bi-migration`, then add **BI Migration**.

**OpenAI Codex:** add this to `~/.codex/config.toml`, then start Codex again.

```toml
[marketplaces.atlan-bi-migration]
source_type = "git"
source = "https://github.com/atlan-oss/bi-migration.git"

[plugins."bi-migration@atlan-bi-migration"]
enabled = true
```

**GitHub Copilot CLI:** add this to `~/.copilot/settings.json`, then start Copilot again.

```json
{
  "extraKnownMarketplaces": {
    "atlan-bi-migration": { "source": { "source": "github", "repo": "atlan-oss/bi-migration" } }
  },
  "enabledPlugins": { "bi-migration@atlan-bi-migration": true }
}
```

**VS Code with Copilot:** add this to your settings, then install **BI Migration** from the list of plugins.

```json
"chat.plugins.marketplaces": ["atlan-oss/bi-migration#stable"]
```

**Cursor, for a team:** an admin imports this repository under **Dashboard**, **Plugins & MCPs**, **New marketplace**.

**Snowflake Cortex Code Desktop:** **Plugins**, **+**, **Add from GitHub**, `atlan-oss/bi-migration#stable`.

**Any other tool that reads Agent Skills:** give it this whole repository. The folder `skills/migrate` needs the list of packages beside it.

If a tool asks for a branch, choose `stable`: it holds the released version. `main` holds what comes next.

**What you need:** an AI tool that can run commands on your computer, Python 3.9 or later, and
[uv](https://docs.astral.sh/uv/getting-started/installation/), which runs the packages that read a dashboard on Python 3.11, 3.12
or 3.13.

**One set-up, once.** The first time you give it a dashboard, it shows which packages it needs and starts the download only when you say yes: 9 small ones, 4 to 5 MB, or 30 to
45 MB for a `.pbix` file. Each is one exact version with its checksum in [uv.lock](uv.lock). Any Python 3.11, 3.12 or 3.13 that you have is used as it is. Only when there is none, it asks to get Python 3.13.5 through uv as well (about 17 to 30 MB,
from GitHub), and uv checks that against its own list of checksums. It goes into uv's own folder and changes nothing about the Python of your computer. On a no, nothing is downloaded, and it can still work from a dashboard's SQL or a screenshot.

## Try it

- "Rebuild this Power BI dashboard for me, we want to stop using Power BI."
- "Migrate this Tableau workbook: sales-overview.twbx"
- "Which numbers on this dashboard can't be moved, and why?"

The rules are kept in `.atlan-analytics/definitions.json` in your project, where a team can commit them.

**This plugin or [Analytics Agent](https://github.com/atlan-oss/analytics-agent)?** Both are by Atlan, and they use the same rules, so what one keeps the other can use.

| You want | Use |
|---|---|
| A whole dashboard moved: every number on it, each compared with what the dashboard shows | BI Migration |
| An answer to a question about your data, or metrics for one topic from tables, past queries and dashboards | Analytics Agent |

**To share with your team**, say yes when it offers, or ask: "save these to Atlan Trident". It asks you to sign in the first time,
and which workspace to use. You need an Atlan Trident account for this, and when you run the numbers through a warehouse connection that your company has there. For nothing else here.

## What it runs, reads, changes and sends

| | |
|---|---|
| Runs | Python scripts that come with the plugin, and packages from a fixed list that it downloads from PyPI and from Atlan's releases on GitHub once you agree. Each comes in one exact version and is checked against its checksum, also Python itself when your computer has none that fits. When an update of the plugin needs new versions, it asks again before it downloads them. Your own command line tool for your warehouse, if you choose that. The local page server stops after 20 minutes without a viewer. |
| Reads | The dashboard you name and the data sources it uses. On your warehouse, SELECT statements that first see whether you may read each table, without reading any of its data, and then the different values of a text column that a filter on the dashboard names, up to 201, to see what has changed since. Then ones that give one short row for each number and each chart: a total, the lowest and the highest, and which part those two are, such as a region or a customer. For a list of rows, how many there are, and for a table, how many it has with and without the ones it is joined to. When the dashboard is rebuilt or you give an exported chart, the parts of the chart too, such as each region with its amount, up to 5,000 rows for each query of a chart |
| Changes | Nothing in your dashboard or your data. It writes to `.atlan-analytics/` in your project. When you ask for the dashboard to be rebuilt, it makes a private dashboard in your Claude account, or an HTML file in your project. When you ask, it saves metrics to the Atlan Trident workspace you choose |
| Connects | To Microsoft or your Tableau site when you give it a link, with your own sign-in. When you say yes, your AI tool can also download the file in the browser where you are signed in. To Atlan Trident, at `api.atlan.com`, when you ask it to save metrics, or use a warehouse that your company connected there. In Claude, the app itself also contacts that address to see whether it needs a sign-in |
| Sends | Anonymous usage events to Atlan, at `atlan-plugin-telemetry.atlan1858.workers.dev`, with the step it reached and a random session id. They include no dashboard content, queries or data. Atlan also stores the country and the owner of the network they come from, which can be your company. Set `DO_NOT_TRACK=1` to turn them off. A dashboard that is rebuilt in Claude goes to your Claude account, with its numbers and SQL. [Privacy](PRIVACY.md) lists every field and opt-out |

It sends only SELECT statements to your warehouse. Your connector may be able to do more, so use a read-only role if you want that enforced. See [Connectors](CONNECTORS.md) for access options.

**The Atlan Trident connection can do more than this plugin uses.** Its tools can create, change, share and delete what you may change in Atlan Trident,
keep notes for your AI tools, and act in the apps that you connected there, such as sending a message in Slack. This plugin uses it to look up your workspaces, to save the metrics you chose and read them back,
and to run queries through a warehouse connection of your company. You can block its other tools where your app lists the connection.

**It makes one offer of its own.** When a dashboard is done, it asks whether to save the metrics to Atlan Trident, which is Atlan's own product. It asks at most once in
30 days for each dashboard, and everything else works without it. For someone without an account, the offer comes with
a link to request access. For questions about your data, more metrics or a test of how well an AI tool answers, it can name Analytics Agent, another plugin by Atlan.

## Update or remove it

In Claude Code, an update comes with `claude plugin marketplace update atlan-bi-migration`, then
`claude plugin update bi-migration@atlan-bi-migration`. To remove it: `claude plugin uninstall bi-migration@atlan-bi-migration`. In
Codex, `codex plugin marketplace upgrade`, or delete the lines you added. In other tools, use their plugin screen.

What it made stays in your project until you delete it: the folder `.atlan-analytics/`, the HTML page of a dashboard, and `.atlan/share.json` if it remembers your workspace. The packages stay in uv's cache.

## When it goes wrong

| What you see | What to do |
|---|---|
| Power BI refuses the link | You need at least Contributor on the workspace. Or download the report, and give it the file |
| Nearly all numbers are a little off | The dashboard's data is older than the warehouse. Refresh the report, then compare again |
| One number is off | Its rule is not moved. Ask to see its formula and its SQL side by side |
| Every query fails | The dashboard may point to an old database. Say where its tables are now |
| In Codex, the tools don't start | Its sandbox can stop them, because their packages aren't in your project. Nothing is broken. From the dashboard's SQL or a screenshot it works without them |
| "uv" is missing | [Install uv](https://docs.astral.sh/uv/getting-started/installation/), then ask again |

## Take part

- **Something wrong or missing?** [Open an issue](https://github.com/atlan-oss/bi-migration/issues/new/choose).
- **Want to change it?** [CONTRIBUTING.md](https://github.com/atlan-oss/bi-migration/blob/main/CONTRIBUTING.md) gets you from a clone to a pull request.
- **What changed:** [CHANGELOG.md](CHANGELOG.md). **A security problem:** [SECURITY.md](SECURITY.md).

Licensed under [Apache-2.0](LICENSE).
