# Changelog

## 1.1.0

- It takes any other dashboard too: from its own SQL, as a Metabase export holds it, or from a screenshot. A number
  only counts as moved once its SQL gives what the dashboard shows, and a rounded number such as $1.2M is not enough for that.
- In Codex, it now says when the sandbox is what stops its tools, and asks to run that one command outside it. Before, it told you to set them up
  again or to update uv, which did not help.
- The packages stay in one place, so that a new chat finds them.
- An install no longer holds files that only matter to people who work on the plugin.
- The description says first what you can do with it: migrate, rebuild or replace your BI dashboards.
- Since 1.0.0, "Rebuild this dashboard for me" gives you a page of your own with its tiles and charts, on your data. It isn't a copy of the old
  layout. "Refresh the dashboard" brings it up to date.

## 1.0.0

- Give it a Power BI or Tableau dashboard, as a file or a link. It turns every number on it into SQL, and says what each one means.
- It runs each number once on your own data, read-only, and compares it with the dashboard's own number.
- What is right is kept as a rule in your project, and what isn't compared yet is marked. What differs or didn't move is on a list, with
  the reason.
- Follow each number on a live migration page and open the saved report offline.
- When the dashboard changes, read it again: it says what is new, changed or gone.
- If you want, it saves the numbers as metrics to Atlan Trident for your team.
- Anonymous usage events count which steps people reach. Set `DO_NOT_TRACK=1` to turn them off.
