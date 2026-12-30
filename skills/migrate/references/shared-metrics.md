# Saving the numbers to Atlan Trident

Each kept number becomes a metric that the team, and their AI tools, can look up. The query behind each of its charts becomes a saved query, linked to the
metric. Do this only after a yes.

Read [the workspace page](workspace.md) first, or [Connect to Atlan Trident](connect.md) when they aren't signed in. `TRIDENT` below is
`python3 "<this skill's folder>/scripts/trident.py"`. For `objective` and `rationale`, write only "Save a dashboard's metrics".

1. **Ask once, for all of it,** as [the workspace page](workspace.md) says: which workspace, who can open it there, and which numbers, by name, with
   the queries behind their charts. In the same question, name the numbers that aren't compared with the dashboard yet, and propose to leave out those that already hold a period or a place
   in a list, such as "previous month" or a rank: they match the dashboard, and mislead a team that asks for them without a month. The number
   underneath, such as revenue, answers those questions better. Their pick is the yes.
2. **What is there already?** `registry__list_artifacts` with `kind` `metric`, the `workspace_id`, `limit` 500 and `select` `["items[].name", "items[].id"]`.
   When another metric has the same name, show both rules. Trident refuses a second one with that name: leave ours out, or give it a clearer
   name with `MIGRATE describe`, then `MIGRATE keep` again.
3. **Make the file:** `MIGRATE metrics <workspace id>`, with `--without <id> ...` for the ones they leave out. It makes each metric from the kept
   rule's own SQL, with the breakdowns that the dashboard's charts and lists show, so that people can also ask for it by region or by product.
   Never write or change one by hand.
4. `TRIDENT prepare <file> <workspace id>`, then call `registry__request_file_upload` with exactly the `request` it prints.
5. `TRIDENT send <upload> <token_upload_url>`, with the link as Trident returned it. It works once, for 15 minutes.
6. `registry__create_artifacts` with `kind` `metric` and the `upload_key` as `items_upload_key`, and nothing else. Each item has its own result.
   When all of them are refused with "You do not have permission to perform this action", there are two possible causes, and the reply doesn't
   say which. Say: "Atlan refused to save them in <workspace>, so nothing was written, and your numbers are still kept here. Either the Metric
   app isn't installed in your Atlan organization, which can be so even when your plan includes it, or your role can't add metrics to that
   workspace. An admin can check both, and can install Metric from the Store in Atlan. Then I can save them." In their personal workspace the
   first is more likely. Trying again gives the same answer. If they name another workspace, try it once.
   **`conflict` on an item: its name is taken there.** The others are saved, so do step 7 for them. When step 2's list has the name, do what step 2 says. When it doesn't,
   something that was archived still holds the name, and Trident lists it nowhere: run `MIGRATE metrics <workspace id> --taken "Revenue" ...` with the refused names, then steps 4 to 7. People still see the
   same name, only its address in Atlan gets a number. Say so in one sentence.
7. `MIGRATE shared <workspace id>`, with the name and id of each one that was saved on standard input: `{"Revenue": "metric_..."}`. The next save
   then updates the same metrics. It also deletes the file.
   **No reply?** It may have been saved all the same: list the metrics as in step 2. Take the ids of ours from there. Only when some are missing, do
   steps 4 to 6 again with the same file. It never makes a second metric.
8. **The queries behind the charts:** `MIGRATE queries <workspace id>` makes their file, with `--without <tile id> ...` for the ones they leave out. Save it with steps 4 to 6,
   with `kind` `sql_query`. Then `MIGRATE shared <workspace id> --queries`, with the name and id of each: `{"Revenue by month": "sql_query_..."}`. It returns `links`: give them, as
   they are, to `registry__relate_artifacts` in one call. After a `conflict`, `queries` takes `--taken "Revenue by month" ...` as well. When it says that there is no chart, go on. When this step fails, the metrics are saved all the same: say which
   queries aren't.
9. **Read back what stands there:** `registry__get_artifact` with `artifact_id` for each id from steps 6 and 8, up to 8 at a time through `mcp__call_read_tools`, each with `select` `["id",
   "is_released", "metadata.definition.formula", "metadata.definition.mandatory_filters", "metadata.definition.question"]`, and nothing more: the rest is long, and the upload's
   checksum covers it. Write the replies as they came, as one JSON list, to `.atlan-analytics/readback.json` with your file tool,
   and run `MIGRATE readback <workspace id> .atlan-analytics/readback.json`: in a shell command, the quotes in a formula get refused. It deletes the file. Only what comes back under `as_sent` is saved for sure. Its `links` open each one
   in Atlan. When you know the address of their Atlan page, such as `https://app.atlan.com/acme`, add `--company` with it. Without it there may be no links, and `no_links` says why. Name what
   is under `differs` or `not_read`, and don't send it again before you have looked at it.
10. **Can people use them yet?** What `readback` names under `not_released` waits for someone: that workspace releases by hand: "They're saved, but not released yet, so people's AI tools don't use them. Someone who looks after <workspace> can release
   them in Atlan." When only some do, name those.
11. **Say so,** as [after a save](saved.md) says, with step 10 for whether people can use them yet. In two lines: how many, where, and one sentence to
   pass on. Make each name a link, when `readback` gave one, and never put one together yourself. For a metric it asks for the number, in place of the one on that page: "What is our <one of the numbers>? Use the metric my team has in
   Atlan Trident." Without it, an AI tool may work the number out in its own way. Each metric carries whether it was compared with the
   dashboard. So when some weren't, say that an answer with them can say so. Name each one that wasn't saved, with its reason. The ids are there
   when they ask.

Without a shell or `curl`, call `registry__create_artifacts` with `items` instead, ten at a time.
