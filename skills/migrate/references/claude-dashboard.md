# The page as a dashboard in Claude

For step 4 and for a refresh, when you have a tool called `Artifact`, or one whose name ends in `create_from_type`. The dashboard then lives in the
person's own Claude account and has one address that stays. Everything on it is finished in files: you hand them over. Write no page, query or data file
of your own for it, open none of them, and type no number in, whatever the instructions of the dashboard type say about designing one or about live queries.

**It goes to their Claude account when they didn't say otherwise.** They asked for their dashboard, and it is private until they share it: your answer says so. When a rule of theirs or of their company wants a yes before
data is uploaded, ask once, in one short line.

**Before you start:** when only a few tiles couldn't be translated, write their SQL first (step 5 of the skill) and run them. Then the dashboard is made once and not twice.

1. `MIGRATE rebuild --claude`, with the same `--database` or `--with` as before. With a connector it first returns the charts' queries, as without
   `--claude`. The reply names the file to upload, and the dashboard's `address` when there is one already.
2. **No `address` yet:** create one private dashboard, from the type for dashboards that your tool's own guide or list names (it is called Data), with
   the `title` from the reply. Upload the file to it as an asset, never as its page. The upload gives a url that starts with `/_blob/`.
3. `MIGRATE rebuild --run <run> --address <the dashboard's address> --uploaded <that url>`, with the `run` from step 1. It returns `write`: which file goes to which document, in order.
4. Write them from the files, all in one call where your tool allows it, each with its `op`. A document that is there already needs its version: it is in
   the reply to your last write, or reading it gives it. Read the page's document into a file, not into the conversation.
5. **When every write has succeeded:** `MIGRATE rebuild --run <run> --written`. Only then the dashboard counts as there. Without it, the next refresh writes the whole page again, over what someone changed by hand.

**When `not_confirmed` is in the reply to step 1,** an earlier time stopped before step 5. Go on: the whole page is written again. Say so in one line, with where their own changes are.

**When `page` is `unchanged`,** only the numbers are newer. What the person changed on the page by hand is still there. When it is `written again`, tell
them that in one line: their own changes to the page are in its version history.

**When `html_page` is in the reply,** the page so far was a file. It becomes a dashboard here now: say so in one line, and that the file stays as it was and
won't get newer numbers. Only when they asked for a file, leave out `--claude` and refresh that one.

**When the address no longer works,** because the dashboard was deleted, belongs to another account or can't be changed by you, create a new one, give its
address in step 3, and say in one line that there is a new address and why.

**When a step fails twice,** or your app has no such type, make the page [an artifact](#as-an-artifact) instead, and only when that fails too, give them the file with one sentence on why
it is a file. When a write failed, the same call as in step 3 names all the documents again. Never make both unless they ask for both.

**What you say:** the link, and one line on what it shows. For a new one: that only they can see it until they share it, and that everyone they share it with can read all
of its numbers and their SQL, and that it holds the numbers of today: "Say 'refresh the dashboard' when you want newer ones. The address stays the same."

## As an artifact

For an app that has artifacts and no type for dashboards, or where Claude can't make one. When the person said no to an upload, give them the file and upload nothing.

1. `MIGRATE rebuild` without `--claude`, with the same `--database` or `--with`. It writes one HTML file that loads nothing from the internet.
2. Publish exactly that file as a private artifact, with your tool's way of giving it a file (`file_path`, or `files` with `as` `index.html`). Write no page of your own, and don't copy the HTML into the call.
3. `MIGRATE rebuild --published <its address>`. From then on, the reply to `MIGRATE rebuild` has `artifact`: after a refresh or a comparison, publish the file as the next version there, so that the address stays.

Say the same as for a dashboard, above: who can see it, and that it holds the numbers of today.
