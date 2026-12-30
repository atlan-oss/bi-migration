<!-- The same in every Atlan plugin. Change it in github.com/atlan-oss/plugin-template, not in a plugin. -->
# Connect to Atlan Trident

In Claude, this plugin brings a connection, `atlan-trident`. Use it only when the person asked for something that needs it.

1. **Signed in?** Search for `atlan-trident registry__list_workspaces`. A tool that ends in `registry__list_workspaces` is Atlan Trident's,
   whatever its name starts with: they may have connected it themselves. They are signed in once it answers, so call it before you say so. Keep to
   the tools of that one connection from here on, and go to [workspace.md](workspace.md).
2. **Not signed in:** first say, in one or two sentences, that they sign in with a work email and that it only works when their company already uses
   Atlan Trident. Then give both ways in the same message.

   **They have an account.** The sign-in is a page in their browser, so ask before you open it. Take the first of these ways that is there, and never a connection of another
   product: its page leads somewhere else.
   - **A shell that can work in the background, in Claude Code or Codex:** `claude mcp list` or `codex mcp list` shows the connection. Run `claude mcp login "<name>"` or `codex mcp login "<name>"` in
     the background, with the name as it is listed: Atlan's plugins share one connection, so it ends in **atlan-trident** and can start with the name of another Atlan plugin. The
     command opens the page by itself. Never start a second one while it runs. When the connection isn't in that list, take the next way.
   - **A tool with `atlan-trident` in its name that ends in `authenticate`:** call it and give them its link.
   - **Neither:** send them to the connection in their app.
     - Claude Code: type `/mcp`.
     - Claude chat and Cowork: this plugin's page, under **Connectors**. The Atlan entry can have the name their company gave it. On a Team or
       Enterprise plan, an Owner may have to add it first.
     - Codex and any other app: it isn't set up there, so that nobody is asked before they want it. They add it themselves in the app's MCP settings, with
       the name `atlan-trident` and the address `https://api.atlan.com/mcp`, sign in there, and start a new chat.

   **Then go on by yourself.** When the command ends, search for the tools again and call `registry__list_workspaces`. Only its answer shows that they are signed in here: the command's own
   success doesn't. Once it answers, go on in the same answer with what they asked for, from where the skill's own page was. They don't have to tell you that they are done. A choice they haven't made
   yet, such as the workspace, still comes first. Where nothing tells you that they are done, ask them to say done, and search again.

   **It takes more than ten minutes, or they stop:** end the command that you started, and say so once. Nothing they made is lost: it's saved in their project. They can say later that they want to go
   on, and you start here again.

   **They have none:** "Atlan Trident is opening to a few companies first. You can request access: that puts you on a waitlist, and the Atlan team gets in touch." Give the link and leave
   opening it to them: https://atlan.com/trident
3. **Signed in, and still no tools:** in Claude Code, `/mcp` and **Reconnect** at that connection can bring them. Otherwise they only show in a new
   conversation. Give them a message to paste there that holds everything it needs, with the text to save, because files may not carry over.
4. **Signed in, but the first call is refused:** ask them to open https://app.atlan.com once, and try again. A call that says
   they need to sign in again: that is normal after some weeks. Do step 2 again, even if the tools are still listed.
5. **They stop, have no account, or the page says they're on the list:** say plainly that they can't save there yet, and that nothing is lost. Offer what
   needs no account: to keep it in their project, the text, or a file to send. Don't bring Atlan Trident up again.
