# Saving the numbers to Atlan Trident

The numbers that a team needs become metrics that people, and their AI tools, can look up. Each carries what it counts, its SQL, the ways to break it down and questions it answers. A number that is only
another one with a filter, such as North sales, doesn't become one of its own: the metric Sales has the region as a breakdown, and is found under both names. The query behind each chart of a
metric becomes a saved query, linked to it. `MIGRATE` makes all of this from the dashboard's own SQL. Do this only after a yes.

Not signed in yet: [Connect to Atlan Trident](connect.md) first. Ask nothing before step 2, not even for the workspace. `TRIDENT` below is
`python3 "<this skill's folder>/scripts/trident.py"`. For `objective` and `rationale`, write only "Save a dashboard's metrics".

**The tools named `registry__...` here often aren't in your own list of tools,** and are there all the same: Trident's connection runs them by name. Give the name and its `arguments` to `mcp__call_read_tool` for one that reads
(`registry__list_artifacts`, `registry__get_artifact`), and to `mcp__call_write_tool` for one that writes (`registry__request_file_upload`, `registry__create_artifacts`, `registry__relate_artifacts`). So never say that
one is missing before you called it that way.

1. **Look first, before any metric is sent.** Take the workspace they named, or `personal_workspace_id` from `registry__list_workspaces`.
   - What is there already? `registry__list_artifacts` with `kind` `metric`, the `workspace_id`, `limit` 500 and `select` `["items[].name", "items[].id"]`.
   - `MIGRATE metrics <workspace id>` makes the file in the project and says what the save would do: `new`, `changes` with what changes in each, `queries` that go along, `queries_that_change` and in what,
     `not_compared`, `folded` with the numbers that each metric covers, `numbers_covered` for how many that is in all, and `left_out` with the reason. It makes each metric from the kept rule's own SQL, with the breakdowns that the dashboard's charts and lists show. Never write or change one by hand.
   - They want one of the `folded` ones as a metric of its own, because the team uses it under that name: `--own "North sales" ...`, or `--own all`.
   - A metric of someone else's has the same name: read it with `registry__get_artifact`, and show both rules. Trident refuses a second one with that name: leave ours out, or give it a clearer
     name with `MIGRATE describe`, then `MIGRATE keep` and `MIGRATE metrics` again.
2. **Then ask once, for all of it.** Now read [the workspace page](workspace.md). In one message: what the look gave, in a few lines, and then which workspace and who can open it there. For example: "8 new metrics: Gross sales, Orders, ... They cover all
   174 numbers, because North sales is Gross sales for one region. Should any of those be a metric of its own, such as Paid sales? The queries behind 24 charts go along. Not compared with Power BI yet, and each metric
   says so. Stays here: Rank, because it only means something inside its chart." As the example, take one of `folded` that sounds like an official number of theirs, such as one for a status, and not one for a region. It is part of this one
   question: no answer to it means no. For the ones they name, run step 1 again with `--own`. Propose to leave out those that hold a
   period or a place in a list, such as "previous month" or a rank: they match the dashboard, and mislead a team that asks for them without a month. Their answer to this is the yes. When they named the workspace together with their yes to the offer,
   and nothing there changes or is taken, that was the yes already: say in one line what you save and where, and go on.
3. **They chose another workspace, or left some out:** run step 1 again for that one, with `--without <id> ...`. Go on without a second question when it gives the same. When something changes there, or a name
   is taken, say that and ask.
4. **Send the metrics and the queries behind their charts together.** Where several calls stand in one step, make them at once.
   1. `MIGRATE save <workspace id>`, also when only `queries` are new or change, with `--without <tile id> ...` for charts that they leave out. It returns one or two `uploads`, each with its `kind`, and holds only what `metrics` named.
   2. `registry__request_file_upload` for each, with exactly its `request`.
   3. One command for all: `TRIDENT send '<upload>' '<token_upload_url>' && TRIDENT send ...`, each value in single quotes. Take only the `token_upload_url` from Trident's reply. It works once, for 15 minutes.
   4. `registry__create_artifacts` for each, with its `kind` and the `upload_key` as `items_upload_key`, and nothing else. Each item has its own result.
5. `MIGRATE shared <workspace id> --all`, with the name and id of each one that was saved on standard input: `{"metrics": {"Revenue": "metric_..."}, "queries": {"Revenue by month": "sql_query_..."}}`.
   The next save then updates the same ones. It returns `links` and `read`.
6. **Link them and read them back:** `registry__relate_artifacts` with `{"links": [...]}`, the list as it is, and for each group in `read` one `mcp__call_read_tools` that calls `registry__get_artifact` with each `artifact_id` and
   `select` `["id", "is_released", "metadata.definition_sha256"]`. That code is Trident's fingerprint of the whole definition: the SQL, the filters and whether it was compared.
7. `MIGRATE readback <workspace id>` with what came back, on standard input: the whole reply about the links, the first 12 signs of each code, and `not_released` for those that say `false`:
   `{"linked": {...}, "codes": {"metric_...": "3f9a01c27be4", "sql_query_...": "..."}, "released": true, "not_released": []}`. When you know the address of their Atlan page, such as
   `https://app.atlan.com/acme`, add `--company` with it. Only what comes back under `as_sent` is saved for sure, and its `links` open it in Atlan: without them, `no_links` says why.
   - **`differs`:** read that one again, whole and without `select`, give the replies to `readback` as one JSON list, and name the `fields`. Don't send it again before they have looked at it.
   - **`not_linked`:** `MIGRATE queries <workspace id>` returns its `links` once more. Give them to `registry__relate_artifacts` as `links`, and its reply to `MIGRATE shared <workspace id> --linked`.
   - **`not_read`:** say that you couldn't check it.

**When something is refused**
- **All of them, with "You do not have permission to perform this action":** there are two possible causes, and the reply doesn't
  say which. Say: "Atlan refused to save them in <workspace>, so nothing was written, and your numbers are still kept here. Either the Metric
  app isn't installed in your Atlan organization, which can be so even when your plan includes it, or your role can't add metrics to that
  workspace. An admin can check both, and can install Metric from the Store in Atlan. Then I can save them." In their personal workspace the
  first is more likely. Trying again gives the same answer. If they name another workspace, try it once.
- **`conflict` on an item: its name is taken there.** The others are saved, so go on with step 5 for them. When step 1's list has the name, do what step 1 says. When it doesn't,
  something that was archived still holds the name, and Trident lists it nowhere: run `MIGRATE metrics <workspace id> --taken "Revenue" ...` with the refused metrics, then `MIGRATE save <workspace id> --taken "Revenue by month" ...` with the refused queries, and go on with step 4.2 for
  all of them together. That is the same yes: don't ask again. People still
  see the same name, only its address in Atlan gets a number. Say so in one sentence.
- **No reply to `registry__create_artifacts`:** it may have been saved all the same. List the metrics as in step 1, and take the ids of ours from there. Only when some are missing, do step 4 again: it never makes a second one.
- **The queries fail and the metrics don't:** the metrics are saved all the same. Say which queries aren't.

8. **Can people use them yet?** For `release_not_known`, say that you don't know. What `readback` names under `not_released` waits for someone: that workspace releases by hand: "They're saved, but not released yet, so people's AI tools don't use them. Someone who looks after <workspace> can release
   them in Atlan." When only some do, name those.
9. **Say so,** as [after a save](saved.md) says, with step 8 for whether people can use them yet. In two lines: how many, where, and one sentence to
   pass on. Make each name a link, when `readback` gave one, and never put one together yourself. For a metric it asks for the number, in place of the one on that page: "What is our <one of the numbers>? Use the metric my team has in
   Atlan Trident." Without it, an AI tool may work the number out in its own way. Each metric carries whether it was compared with the
   dashboard. So when some weren't, say that an answer with them can say so. Name each one that wasn't saved, with its reason. The ids are there
   when they ask.

Without a shell or `curl`, call `registry__create_artifacts` with `items` instead, ten at a time.
