# Saving the numbers to Atlan Trident

The numbers that a team needs become metrics that people, and their AI tools, can look up. Each carries what it counts, its SQL, the ways to break it down and questions it answers. A number that is only
another one with a filter, such as North sales, doesn't become one of its own: the metric Sales has the region as a breakdown, and is found under both names. The query behind each chart of a
metric becomes a saved query, linked to it. `MIGRATE` makes all of this from the dashboard's own SQL. Do this only after a yes.

Not signed in yet: [Connect to Atlan Trident](connect.md) first. Ask nothing before step 2, not even for the workspace. `TRIDENT` below is
`python3 "<this skill's folder>/scripts/trident.py"`. For `objective` and `rationale`, write only "Save a dashboard's metrics".

1. **Look first, and send nothing.** Take the workspace they named, or `personal_workspace_id` from `registry__list_workspaces`.
   - What is there already? `registry__list_artifacts` with `kind` `metric`, the `workspace_id`, `limit` 500 and `select` `["items[].name", "items[].id"]`.
   - `MIGRATE metrics <workspace id>` makes the file in the project and says what the save would do: `new`, `changes` with what changes in each, `queries` that go along, `queries_that_change` and in what,
     `not_compared`, `folded` with the numbers that each metric covers, and `left_out` with the reason. It makes each metric from the kept rule's own SQL, with the breakdowns that the dashboard's charts and lists show. Never write or change one by hand.
   - They want one of the `folded` ones as a metric of its own, because the team uses it under that name: `--own "North sales" ...`, or `--own all`.
   - A metric of someone else's has the same name: read it with `registry__get_artifact`, and show both rules. Trident refuses a second one with that name: leave ours out, or give it a clearer
     name with `MIGRATE describe`, then `MIGRATE keep` and `MIGRATE metrics` again.
2. **Then ask once, for all of it.** Now read [the workspace page](workspace.md). In one message: what the look gave, in a few lines, and then which workspace and who can open it there. For example: "8 new metrics: Gross sales, Orders, ... They cover all
   174 numbers, because North sales is Gross sales for one region. The queries behind 24 charts go along. Not compared with Power BI yet, and each metric says so. Stays here: Rank, because it only means something
   inside its chart." Propose to leave out those that hold a
   period or a place in a list, such as "previous month" or a rank: they match the dashboard, and mislead a team that asks for them without a month. Their answer to this is the yes. When they named the workspace together with their yes to the offer,
   and nothing there changes or is taken, that was the yes already: say in one line what you save and where, and go on.
3. **They chose another workspace, or left some out:** run step 1 again for that one, with `--without <id> ...`. Go on without a second question when it gives the same. When something changes there, or a name
   is taken, say that and ask.
4. `TRIDENT prepare <file> <workspace id>`, then call `registry__request_file_upload` with exactly the `request` it prints.
5. `TRIDENT send <upload> <token_upload_url>`, with the link as Trident returned it. It works once, for 15 minutes.
6. `registry__create_artifacts` with `kind` `metric` and the `upload_key` as `items_upload_key`, and nothing else. Each item has its own result.
   When all of them are refused with "You do not have permission to perform this action", there are two possible causes, and the reply doesn't
   say which. Say: "Atlan refused to save them in <workspace>, so nothing was written, and your numbers are still kept here. Either the Metric
   app isn't installed in your Atlan organization, which can be so even when your plan includes it, or your role can't add metrics to that
   workspace. An admin can check both, and can install Metric from the Store in Atlan. Then I can save them." In their personal workspace the
   first is more likely. Trying again gives the same answer. If they name another workspace, try it once.
   **`conflict` on an item: its name is taken there.** The others are saved, so do step 7 for them. When step 1's list has the name, do what step 1 says. When it doesn't,
   something that was archived still holds the name, and Trident lists it nowhere: run `MIGRATE metrics <workspace id> --taken "Revenue" ...` with the refused names, then steps 4 to 7. People still see the
   same name, only its address in Atlan gets a number. Say so in one sentence.
7. `MIGRATE shared <workspace id>`, with the name and id of each one that was saved on standard input: `{"Revenue": "metric_..."}`. The next save
   then updates the same metrics. It also deletes the file.
   **No reply?** It may have been saved all the same: list the metrics as in step 1. Take the ids of ours from there. Only when some are missing, do
   steps 4 to 6 again with the same file. It never makes a second metric.
8. **The queries behind the charts:** `MIGRATE queries <workspace id>` makes their file, with `--without <tile id> ...` for the ones they leave out. Save it with steps 4 to 6,
   with `kind` `sql_query`. Then `MIGRATE shared <workspace id> --queries`, with the name and id of each: `{"Revenue by month": "sql_query_..."}`. It returns `links`: give them, as
   they are, to `registry__relate_artifacts` in one call, and give its whole reply to `MIGRATE shared <workspace id> --linked` on stdin. `still_to_link` names what Trident refused. After a `conflict`, `queries` takes `--taken "Revenue by month" ...` as well. When it says that there is no chart, go on. When this step fails, the metrics are saved all the same: say which
   queries aren't.
9. **Read back what stands there:** `registry__get_artifact` with `artifact_id` for each id from steps 6 and 8, up to 8 at a time through `mcp__call_read_tools`, each with `select` `["id",
   "is_released", "metadata.definition_sha256"]`. That code is Trident's fingerprint of the whole definition: the SQL, the filters and whether it was compared. Write the replies as they came, as one JSON list, to
   `.atlan-analytics/readback.json` with your file tool, and run `MIGRATE readback <workspace id>`. It finds the file there, and deletes it. Copy each code exactly. When you know the address of their Atlan page, such as
   `https://app.atlan.com/acme`, add `--company` with it. Only what comes back under `as_sent` is saved for sure, and its `links` open it in Atlan: without them, `no_links` says why.
   - **`differs`:** read that one again, whole and without `select`, give it to `readback`, and name the `fields`. Don't send it again before they have looked at it.
   - **`not_linked`:** `MIGRATE queries <workspace id>` returns its `links` once more. Do the end of step 8 with them.
   - **`not_read`:** say that you couldn't check it.
10. **Can people use them yet?** For `release_not_known`, say that you don't know. What `readback` names under `not_released` waits for someone: that workspace releases by hand: "They're saved, but not released yet, so people's AI tools don't use them. Someone who looks after <workspace> can release
   them in Atlan." When only some do, name those.
11. **Say so,** as [after a save](saved.md) says, with step 10 for whether people can use them yet. In two lines: how many, where, and one sentence to
   pass on. Make each name a link, when `readback` gave one, and never put one together yourself. For a metric it asks for the number, in place of the one on that page: "What is our <one of the numbers>? Use the metric my team has in
   Atlan Trident." Without it, an AI tool may work the number out in its own way. Each metric carries whether it was compared with the
   dashboard. So when some weren't, say that an answer with them can say so. Name each one that wasn't saved, with its reason. The ids are there
   when they ask.

Without a shell or `curl`, call `registry__create_artifacts` with `items` instead, ten at a time.
