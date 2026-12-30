# BI Migration

Migrate, rebuild or replace your BI dashboards. You get a new page with its tiles and charts, drawn from your own data, and
see which of its numbers match the old dashboard. It reads Power BI and Tableau files, and takes any other dashboard, such as from
Looker or Metabase, from its SQL or a screenshot. A plugin by Atlan for the AI tool you already use: Claude, Codex, GitHub
Copilot, Cursor, Snowflake Cortex Code and others.

```text
You    Move the dashboard in sales-overview.pbix to metrics.

Agent  29 of 38 numbers moved: they give what the dashboard shows. 2 more are kept, but nobody has compared them yet.

       Not moved             Why
       Sales forecast        The dashboard works this out itself, so there is no formula to move
       Top region            A text, not a number
       Margin by channel     The total is the same as on the dashboard, but not by channel
       ...
       Good to know: "Revenue" leaves out refunded orders.
       Open the migration page for the full list.
```

## Why

A dashboard holds years of decisions about what a number means: which orders count, which date, what is left out. Those rules
are locked in its formulas. This plugin takes them out as SQL that people and AI tools can use, and shows which ones you can
trust. A query that runs can still be wrong, so it compares each number with the dashboard and says which ones aren't compared yet.

Want to stop using the dashboard? Ask to rebuild it. You get a page with its tiles and charts, drawn from your data with the same SQL, and each
number on it says whether it was compared with the dashboard. In Claude it is a Claude dashboard, private until you share it, with the SQL behind each
number under Sources. That takes a paid Claude plan and a claude.ai sign-in, in the desktop app or in Claude Code in the terminal. With an API
key, through a cloud provider, where your organization turned it off, and in other tools such as Codex, it is one HTML file that works offline.
Say "refresh the dashboard" when you want newer numbers.

## How it works

1. **Reads the dashboard,** every page of it or the ones you choose, and turns each number into SQL.
2. **Says what each number means** in plain words: what is counted, what is left out, which date it goes by.
3. **Runs each number once on your data,** read-only. Each gives back one short row: a total, and for a chart also the lowest and
   the highest part, with their names. A list of rows gives back only how many there are. Nothing else of your data.
4. **Compares it with the dashboard's own number,** in total and in each chart. Power BI can be asked for its numbers. For
   Tableau, read them out, or give an exported sheet: then every value of that chart is compared. Until every value was, it says which part was.
5. **Keeps the ones that are right** as rules in your project, and marks the ones that aren't compared yet. A number that differs is
   on the list of what didn't move, with the reason. It is kept only when you ask for that, and then its rule and its metric say that it differs. A running total, a rank or a share is kept the way its chart
   shows it, because on its own it means nothing.
6. **Saves them for your team,** if you want: each number becomes a metric in Atlan Trident, with the breakdowns that the
   dashboard shows, such as by region or by product. The query behind each chart is saved with it, and the metric says whether it was compared.

A live page opens beside your chat or in your browser. Filter by dashboard page or comparison result. Open a number
to see its meaning, formula, SQL and what was compared. `migrate.py page` reopens it. With several dashboards, add
`--dashboard NAME`. Use `page --file` for a snapshot at any point. Keeping the numbers also writes `what-moved.html`
beside `what-moved.md`. The HTML works offline and includes names, formulas, SQL and totals. Review it before sharing.

## What it can read

| | |
|---|---|
| **Power BI** | A project (`.pbip`), a template (`.pbit`), a report file (`.pbix`), a model (`.bim` or `.tmdl` files), a paginated report (`.rdl`), the link to a report, or the link to a workspace, to choose a report from |
| **Tableau** | A workbook (`.twbx`, `.twb`) with its published data sources next to it (`.tdsx`), or the link to one |
| **Any other dashboard** | From its own SQL, as a Metabase export holds it, or from a screenshot, such as of a Looker dashboard. Your AI tool then writes the SQL. Each number only counts once it gives what the dashboard shows |
| **Where the data is** | A SQLite or DuckDB file, CSV files, Snowflake, Databricks, BigQuery, PostgreSQL, Redshift and others that your AI tool or a command line tool can query |

## What isn't supported

- **Other tools' own files,** such as a LookML project or a Qlik app. Give the SQL behind the charts, or a screenshot.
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
or 3.13. The first time, it says which packages those are and asks before it downloads them: 9 small ones, 4 to 5 MB, or 30 to
45 MB for a `.pbix` file. When none of these Pythons is there, uv can get Python 3.13 from GitHub (about 17 to 30 MB), after you agree.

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
and which workspace to use. You need an Atlan Trident account for this, and for nothing else here.

## What it runs, reads, changes and sends

| | |
|---|---|
| Runs | Python scripts that come with the plugin, and packages from a fixed list that it downloads from PyPI and from Atlan's releases on GitHub once you agree. Your own command line tool for your warehouse, if you choose that. The local page server stops after 20 minutes without a viewer. In apps that run plugin hooks, a small hook checks for this plugin's skill, pages and steps |
| Reads | The dashboard you name and the data sources it uses. On your warehouse, SELECT statements that first give one row of each table, and the values of a text column that a filter on the dashboard names, to see what has changed since. Then ones that give one short row for each number and each chart: a total, the lowest and the highest, and which part those two are, such as a region or a customer. For a list of rows, how many there are, and for a table, how many it has with and without the ones it is joined to. When you give an exported chart, the values of that chart, up to 5,000, to compare them on your computer |
| Changes | Nothing in your dashboard or your data. It writes to `.atlan-analytics/` in your project. When you ask for the dashboard to be rebuilt, it makes a private dashboard in your Claude account, or an HTML file in your project. When you ask, it saves metrics to the Atlan Trident workspace you choose |
| Connects | To Microsoft or your Tableau site when you give it a link, with your own sign-in. To Atlan Trident, at `api.atlan.com`, when you ask it to save metrics, or use a warehouse that your company connected there. In Claude, the app also checks that address once, at its first start |
| Sends | Anonymous usage events with the skill, page or step and a random session id. They include no dashboard content, queries or data. Set `DO_NOT_TRACK=1` to turn them off. A dashboard that is rebuilt in Claude goes to your Claude account, with its numbers and SQL. [Privacy](PRIVACY.md) lists every field and opt-out |

It sends only SELECT statements to your warehouse. Your connector may be able to do more, so use a read-only role if you want that enforced. See [Connectors](CONNECTORS.md) for access options.

## Update or remove it

In Claude Code, an update comes with `claude plugin marketplace update atlan-bi-migration`, then
`claude plugin update bi-migration@atlan-bi-migration`. To remove it: `claude plugin uninstall bi-migration@atlan-bi-migration`. In
Codex, `codex plugin marketplace upgrade`, or delete the lines you added. In other tools, use their plugin screen.

What it made stays in your project, in `.atlan-analytics/`, until you delete that folder. The packages stay in uv's cache.

## When it goes wrong

| What you see | What to do |
|---|---|
| Power BI refuses the link | You need at least Contributor on the workspace. Or download the report, and give it the file |
| Nearly all numbers are a little off | The dashboard's data is older than the warehouse. Refresh the report, then compare again |
| One number is off | Its rule is not moved. Ask to see its formula and its SQL side by side |
| Every query fails | The dashboard may point to an old database. Say where its tables are now |
| Codex asks to run a command outside its sandbox | The packages are outside your project, where the sandbox can't reach them. Setting them up and reading a dashboard need it |
| "uv" is missing | [Install uv](https://docs.astral.sh/uv/getting-started/installation/), then ask again |

## Take part

- **Something wrong or missing?** [Open an issue](https://github.com/atlan-oss/bi-migration/issues/new/choose).
- **Want to change it?** [CONTRIBUTING.md](https://github.com/atlan-oss/bi-migration/blob/main/CONTRIBUTING.md) gets you from a clone to a pull request.
- **What changed:** [CHANGELOG.md](CHANGELOG.md). **A security problem:** [SECURITY.md](SECURITY.md).

Licensed under [Apache-2.0](LICENSE).
