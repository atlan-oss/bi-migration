# Connectors

Your Plugin uses the tools that your conversation already has. It never adds a connector, and never asks for a password, key
or token.

## What it uses

| Tool | What for | Needed? |
|---|---|---|
| [Data source to confirm] | [What the skills read there, to confirm] | [Yes, or what still works without it, to confirm] |

Any connector or command line tool that can read this source works. The skills look for what it can do, not for one name.

## What it includes

No connector. `.mcp.json` is there, and empty.

## How to add access

| Way | Where it works | What to know |
|---|---|---|
| Paste the text or name a file | Everywhere | Works now, with nothing to set up |
| A connector from the tool's own list of connectors | Claude app, Cowork, Claude Code | [Which one, who makes it and what account it needs, to confirm] |
| A command line tool that you are already signed in to | Claude Code, Codex | [Which one, to confirm] |

Use a sign-in that can only read, if you have one. Then ask "is my data connected?" to see what the plugin can reach.

## Atlan

<!-- Slot: the Atlan connection. AGENTS.md says how it is filled. Keep this section, and keep it true. -->

This version does not connect to Atlan and does not need an Atlan account.

[What the Atlan connection gives, which account it needs, what it reads and what it sends, to confirm. Remove this line if the plugin has none.]
