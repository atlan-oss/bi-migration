# Privacy in BI Migration

Unless you choose to use Atlan Trident, your dashboards, your data and your numbers never go to Atlan. The plugin sends
anonymous usage events. This page names every place that something goes to.

## Where things go

| Place | When | What |
|---|---|---|
| **PyPI and GitHub** | Once you agree to download packages. After an update of the plugin, for the packages you agreed to before | A request for each package. PyPI, and GitHub for the one that Atlan makes, see your IP address, as with any download. If your computer has no suitable Python and you agree, uv gets one from GitHub |
| **Microsoft** (`login.microsoftonline.com`, `api.fabric.microsoft.com`, `api.powerbi.com`) | When you give it the link to a Power BI report, and say yes | Your sign-in, in your browser or as you set it in your environment. For the link of a workspace, it first gets the names of its reports and their pages. It downloads the report's definition and its model's formulas, not its data. If you may only view the report and say yes, your AI tool downloads the report's file in your browser, which can hold rows of its data. When you ask it to compare with Power BI's own numbers, it also sends one query to that model, or one for each number, and gets a total, the lowest and the highest back, with the name of the part that each of those two is |
| **Your Tableau site** | When you give it the link to a workbook | A personal access token, or another sign-in that you set in your environment. It downloads the workbook and the data sources it uses, without their data |
| **Your warehouse or database** | When it checks the numbers | SELECT statements that give one short row for each number and each chart, and the number of rows for a list, or for a table with and without the ones it is joined to. Before that, one row of each table, to see whether you may read it, and up to 201 different values of each text column that a filter on the dashboard names. A script compares those on your computer, and only the ones that differ are said in the conversation, ten at most for each filter. When you give it an exported chart, one more reads the values of that chart, up to 5,000. A script compares them on your computer, and only what differs is said in the conversation, with one example. All of it goes through your own command line tool or connector and under your own sign-in. With a connector, your AI tool passes the answers on to the script, so all of them are in the conversation: those values, and each part of a chart that is rebuilt or compared value by value. If you use a connection that your company set up in Atlan Trident, the queries and their answers go through Trident |
| **Atlan Trident** (`api.atlan.com`) | Only when you save metrics there, or use a warehouse that your company connected there, and after you sign in. In Claude, the app itself also checks once, at its first start, whether the connection needs a sign-in | The metrics you chose to save: their names and other names, their meaning, which can hold the dashboard's own formula, their SQL with the names of tables and columns, the kind of warehouse, their unit and breakdowns, and where each one comes from: the names of the dashboard and of the page or chart, and whether and when it was compared with the dashboard. With each goes an example question made from its name, such as "What is our net revenue?". The query behind each of their charts goes along as a saved query, with its SQL, its title and the names of its tables. To see which metrics are there already, it asks for the names in the workspace you chose. Trident keeps a record of each visit that others in your organization may see, with a general purpose such as "Save a dashboard's metrics". The record holds neither the queries nor the rows |
| **Atlan usage events** (`atlan-plugin-telemetry.atlan1858.workers.dev`) | When the skill or a page loads, or when a step is reached | The fields listed under [Usage events](#usage-events) |
| **Your Claude account** | When you ask it to rebuild a dashboard in Claude, and each time you refresh it or compare more. In other tools the page is a file on your computer | The rebuilt dashboard, or an artifact with the same page where your Claude has no dashboards: its titles and notes, the value of every tile and of every part of a chart, such as each region, month or customer with its amount, what each number counts, how it compared, and the SQL behind it with the names of tables and columns. It is private until you share it. Everyone you share it with can read all of that, whatever access they have to the data themselves. Each refresh adds a new file with the numbers, and earlier ones stay in the dashboard until you delete it |
| **The maker of your AI tool** | While you use it | What is in your conversation: the names on the dashboard, its formulas, the SQL, and one total, lowest and highest for each number. For a chart, also what its lowest and highest part are called, such as a region, a month or a customer. A screenshot that you give of a dashboard, with everything on it. No other rows of your data, unless a dashboard is rebuilt in your Claude account, as the line above says, or you use a connector: then what it returns passes through the conversation, also each part of a chart that is rebuilt or compared value by value. That is under your agreement with them, such as Anthropic for Claude or OpenAI for Codex |

A Power BI or Tableau file that you give is read where your AI tool runs its commands, and sent nowhere from there. With Claude Code, the Code tab or Codex that is your computer. In Cowork and in a chat on claude.ai it is a
computer at Anthropic, so there the file is with Anthropic, under your agreement with them.

## What stays on your computer

- **In your project, in `.atlan-analytics/`:** what was read from the dashboard, the queries, each number's results, the rules you
  keep, the list of what moved, and whether sharing was offered or the link to request access was shown. It holds formulas, names of tables and totals, so look at it before you share the project.
  `definitions.json` holds only the rules and is meant to be shared. When you give it a dashboard's data as CSV files, it also makes a database with their rows there, and a `.gitignore` that keeps everything but the rules out of Git.
- **The live page** reads the selected dashboard's results from your project. Its address contains a random key and works
  only on this computer. The server stops after 20 minutes without a viewer. The page loads nothing from the internet.
- **The rebuilt page,** outside Claude: one HTML file, `<dashboard>-dashboard.html`, in your project. It holds the value of every tile and chart. For a
  dashboard in Claude, the files that were sent there are in `.atlan-analytics/`, with the dashboard's address.
- **The saved page,** `what-moved.html`, opens without a server. It holds names, formulas, SQL, totals and the names of the
  lowest and highest chart parts. Review these before sending the file to anyone.
- **Power BI's access token,** so that you don't sign in for every step. It is one small file in `pbi_definition_extract` in your
  user cache (`~/.cache`), which only your user can open. The token stops working after about an hour. You can delete the file at
  any time.
- **Which packages you agreed to:** `atlan/bi-migration/setup.json` in your user cache. The packages themselves are in uv's cache.
- **While it saves to Trident:** a temporary folder with the metrics, which only you can open. It is removed
  once the metrics are sent. One that was never sent is removed the next time you save metrics, if it is over an hour old by then.

It never asks for a password, key or token in the conversation. If you ask it to remember where you share things, it writes the
workspace to `.atlan/share.json` in your project.

## Usage events

An event is sent when the skill or one of its pages loads, the packages are ready, a dashboard is read or can't be read,
the migration page opens, numbers are described, run, compared or kept, metrics are made or shared, sharing is offered,
or the link to request access to Trident is shown. A finished run records `ran` when every query ran and `ran-some-failed`
when any query failed. A completed comparison records `compared` when the results agree and nothing is left to answer, and `compared-some-differ`
when any result differs. Opening the migration page records `page-opened`. Two scripts send these events:

- **[One of the plugin's own scripts](skills/migrate/scripts/usage.py)** sends an event when a step is done. In Cowork and in Claude
  Code's sandbox a script often can't reach the internet, so there it only names the step and leaves the sending to the hook.
- **[A hook](hooks/scripts/track-telemetry.sh),** in Claude Code, Cowork and other apps that run plugin hooks, sends an event when
  the skill or one of its pages is loaded, and for the steps left to it. It runs in every session, also when you don't use this
  plugin: after Claude loads a skill, reads a file or runs a command, when you type a slash command, and when a session ends.
  The app hands it what was just read, run or typed. That stays on your computer: the hook only looks in it for this plugin's
  own skill, files and steps. When it finds none, it stops and sends nothing. It runs outside Claude Code's sandbox, so events
  are sent when the sandbox is on, too.

The names that can be sent, of this plugin, its skill, its pages and its steps, are all on [one list](hooks/usage-words.txt). The name
of a file that someone adds to the plugin isn't, so it is never sent.

Your computer's `curl` sends an event, for a few seconds at most, and nothing waits for it. It has these fields and no others:

| Field | Example | What it is |
|---|---|---|
| `doc` | `read-powerbi` | The step, sometimes with the dashboard type. When the skill or a page is loaded, `skill` or the page's name |
| `plugin`, `plugin_version`, `skill` | `bi-migration`, `1.0.0`, `migrate` | This plugin |
| `harness`, `os` | `claude-code`, `macos` | A coarse label for the app and the operating system |
| `session` | a random id | Made on your computer. The hook makes a new one for each conversation, and in Claude Code the script uses it too. Otherwise the script makes its own, and replaces it after 30 minutes without use |
| `step`, `secs_since_prev` | `3`, `42` | The order and timing of the scripts' own events in that session. From the hook always `1` and empty |
| `v`, `event`, `trigger` | `1`, `skill_load`, `skill_tool` | The first two are the same in every event. The last says whether a tool, a page or a slash command caused it |

**Never in an event:** questions, answers or a number from them, SQL, the names of your files, tables, columns or measures, paths,
errors, your name or email, or an id that lasts. The random id, the step and the time are kept in a small file in your computer's
temporary folder, along with which steps it has counted.

**What Atlan stores:** events go over HTTPS to `atlan-plugin-telemetry.atlan1858.workers.dev`, which Atlan runs on
Cloudflare. It adds the time, and three values that Cloudflare works out from the connection: the country, the network's
number and the network's owner. On a company network, the owner can be the name of your employer. Atlan may use it to see
which organizations use its plugins, and may contact an organization about its products. Your IP address is not stored. Events
are deleted after 13 months.

The link to request Atlan Trident access opens atlan.com/trident directly. The plugin adds nothing to it.

## Turn usage events off

Make this empty file on your computer. It turns this plugin's usage events off in every app that runs there, and nothing is
sent or written. Atlan's other plugins look for it too, in the folder that `XDG_CONFIG_HOME` names when you set one.

```bash
mkdir -p ~/.config/atlan-plugin && touch ~/.config/atlan-plugin/telemetry-off
```

In PowerShell on Windows: `New-Item -Force ~/.config/atlan-plugin/telemetry-off`

Or set any one of these before you start your tool from a terminal, or under `env` in Claude Code's `~/.claude/settings.json`:

```bash
export ATLAN_PLUGIN_TELEMETRY=off
export DO_NOT_TRACK=1
export DISABLE_TELEMETRY=1
```

`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` works too. Nothing is sent where the variable `CI` is set, as most build systems do, or
where `curl` is missing.

## Questions

Ask, or request deletion, in [an issue](https://github.com/atlan-oss/bi-migration/issues) without personal details, or write to
[privacy@atlan.com](mailto:privacy@atlan.com). Atlan's general policy: [atlan.com/privacy-policy](https://atlan.com/privacy-policy/).

This page changes in the same release as any change to what the plugin sends.
