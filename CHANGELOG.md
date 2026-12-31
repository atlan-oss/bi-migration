# Changelog

## 1.2.2

- When an update of the plugin needs new versions of its packages, it asks again before it downloads them.
- The README and the privacy page say more exactly what is read, sent and offered: what the Atlan Trident connection can do beyond what the plugin uses, that the offer to save metrics there is Atlan's own, and when values from your data pass through the conversation.
- When an app's sandbox stops the plugin's tools, it says so and what works without them. It no longer suggests a way around the sandbox.

## 1.2.1

- Nothing of the plugin runs in your other conversations any more. The small script that ran in every session to count its use is gone. Its own steps still send an anonymous usage event when they are done, and in Cowork and Claude Code's sandbox nothing is sent.

## 1.2.0

- Start from the link of a Power BI workspace and choose a report from its list. In a large report, choose the pages that matter. The pages that their tiles open come along, and you can change your mind later.
- Before the numbers run, it says which tables you can't read and which values in the dashboard's filters aren't in your data any more.
- It finds the Snowflake connection that fits the dashboard, and it can download a report in your own browser when you may view it but not read its definition. Both only after you say yes.
- In Claude, a rebuilt dashboard is now a Claude dashboard and no longer an HTML file. It is private until you share it, shows the SQL behind each number under Sources, and keeps its address when you refresh it. What you change on the page by hand stays when only the numbers are newer. Otherwise it is in the page's version history. Where Claude has artifacts and no dashboards, it is a private artifact, which keeps its address too. In other tools, such as Codex, it is still an HTML file.
- The new page comes first, and it looks finished. It says once whether its numbers were compared with the old dashboard, and no longer on every tile. Chart titles say what they break down by.
- You are asked one thing at the end: whether to save the metrics behind the dashboard for your team. Comparing is an offer, and a screenshot is enough for it.
- A dashboard's own SQL, such as from a Metabase export, is kept right away. A rule that was worked out from a picture is only kept once you say that it is right: a number can fit by chance.
- "Refresh the dashboard" finds its way in a new chat too.
- On a slow connection, the setup has more time. When a download fails, it says which one and what to do.
- Save the few metrics behind a dashboard to Atlan Trident, and not one for each tile. "North sales" and "South sales" become the metric Sales, which can be asked for each region and is found under the old names too. A report with 176 numbers becomes 8 metrics.
- Each metric brings more ways to break it down, the queries behind its charts as examples, and what one row of the data stands for.
- A number that would surprise someone says so in one sentence, such as "Work on cancelled jobs counts too", in your project and in Atlan Trident.
- Before it saves, it asks whether one of the covered numbers should be a metric of its own, because your team uses it under that name.
- A rank or a running total stays in your project: without its chart it would be a wrong answer.
- The numbers can run on a DuckDB file, not only on SQLite. It is opened to read only. Reading it needs one more package, and only someone who gives such a file is asked for it.
- Saving to Atlan Trident takes the query behind each chart along, linked to its metric. Each metric says whether it was compared with the dashboard. After the save, what stands there is read back and compared with what was sent.
- When you don't want to run anything yet, you get a draft with everything that was translated. It says that nothing ran.
- It finds an unfinished job of Atlan's earlier plugin in your project, and offers to start again from its original dashboard file.
- After you sign in to Atlan Trident, saving goes on by itself. You don't have to say that you are done.
- It offers your personal workspace first, where only you can open what you save.
- Each saved metric comes with a link that opens it in Atlan, when your company's address there is known.
- A number is only called the same as on the dashboard when no filter was on there. When nobody said so, it is "equal, but filters and date are not confirmed", on the page and in every list.
- A Power BI report without its formulas can be read together with the model that has them, so that its pages come along.
- When a dashboard's data is there as CSV files, its numbers can run on them. A number written like 1.234,50 is refused in place of being read wrong.
- It takes the Snowflake connection with the dashboard's role, says so when none has it, and opens a sign-in for someone who has no connection yet.
- What Power BI doesn't answer is asked for in the same message, as you see it on the dashboard. A screenshot that you gave already isn't asked for again.
- Refreshing a dashboard works with a connector too.
- It also finds unfinished jobs of Atlan's earlier plugin that began with a report's link.
- The task list goes on to the end: what moved, and saving for your team.
- The README says what works in Cowork and in a chat on claude.ai, and the plugin says so itself there.
- A number that is equal but from another day is listed on its own, and counts once both are from the same day.
- "The same" on a chart holds only for exactly the values that were compared. For newer ones it says the same rule, and from when.
- A rounded number such as 1.2M no longer proves a rule, whatever the dashboard was made with. It says that it fits.
- You are told what is still open before you can switch the dashboard off.
- Before a save, you also see which queries change and in what.
- A picture with a filter in view can be followed by the exact number from the same view.
- The page says so when it draws a map, a gauge or a pie as bars.
- A page never mixes two databases, and a chart whose data has changed since says so in place of "the same".
- "No filter was on" no longer stands for the date too. When nobody says when the dashboard was refreshed last, the page and the rules say that.
- What version 1.1.0 compared is called "equal, but filters are not confirmed" until you answer: that version never asked.
- A filter on "Active" is reported when your data has "ACTIVE" and the query wouldn't find it.
- A running total keeps its chart when you choose only some of the pages.
- A dashboard in Claude counts as made only once every part of it was written. Two rebuilds at a time no longer mix.
- Two charts with the same title are both saved to Atlan Trident, each with its link.
- When a tile shows a name, such as your top customer, a refresh says only that it changed.
- `what-moved.md` follows every later comparison.
- A number that is equal while nobody said whether a filter was on is listed on its own, and moves once you answer.
- A chart counts as the same only when every value was compared. With only the total, the lowest and the highest, it says "where compared". Every value can be compared with a connector too.
- Each rule in your project says itself whether it was compared with the dashboard, so that any AI tool can tell you.
- Before anything goes to Atlan Trident, you see what is new, what changes and what stays here, and say yes to that.
- After the save, the whole of each metric and query is checked in Trident, a changed chart is sent again, and a missing link is made up for.
- A task list shows how far the move is, with what each step gave, in apps that have one. Questions with choices come as a card.
- A refresh that was stopped halfway never puts old and new numbers on one page.
- Two dashboards in one project keep their saved queries apart.
- What version 1.1.0 saved to Atlan Trident is known as such, and no longer offered as new.
- You can leave out a page after comparing it.
- Long ids in CSV files keep every digit. On Windows, an option with a space in it reaches your command line tool whole.
- Saving to Atlan Trident no longer ends at "conflict" when something that you archived there still holds the name. The metric keeps the name that people see.
- A rounded number that fits, such as 5.9%, no longer reads "not compared yet" on the page. It says that the number fits, and that a rounded one doesn't prove the rule.

## 1.1.0

- It takes any other dashboard too: from its own SQL, as a Metabase export holds it, or from a screenshot. A number
  only counts as moved once its SQL gives what the dashboard shows, and a rounded number such as $1.2M is not enough for that.
- In Codex, it now says when the sandbox is what stops its tools. Before, it told you to set them up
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
