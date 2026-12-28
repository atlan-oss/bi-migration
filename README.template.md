# Your Plugin

[One sentence: what the person can do now that they could not do before, to confirm] A plugin by Atlan for the AI tool you
already use: Claude, Codex and others.

```text
You    What did we decide in these notes, and who does what next?

Agent  Decisions
       1. The new price list starts on 1 March.

       Next steps
       | What                  | Who      | By         |
       | Update the order form | Sam      | 20 Feb     |
       | Tell the resellers    | not said | not said   |

       Not settled: whether old orders keep the old price.
```

[Replace the example with a real exchange from your plugin, with made-up data, to confirm]

## Install

**Claude Code**

```text
/plugin install your-plugin --marketplace atlan-oss/your-plugin
```

**Claude app and Cowork:** **Customize**, **Plugins**, **Add**, **Add marketplace**, `atlan-oss/your-plugin`, then add
**Your Plugin**.

**OpenAI Codex:** add this to `~/.codex/config.toml`, then start Codex again.

```toml
[marketplaces.your-plugin]
source_type = "git"
source = "https://github.com/atlan-oss/your-plugin.git"

[plugins."your-plugin@your-plugin"]
enabled = true
```

If a tool asks for a branch, choose `stable`: it holds the released version. `main` holds what comes next.

## Try it

- "What did we decide in these notes, and who does what next?"
- "[A second prompt people would really type, to confirm]"
- "[A third prompt people would really type, to confirm]"

## Skills

| Skill | What it does |
|---|---|
| [`example-skill`](skills/example-skill/SKILL.md) | Pulls the decisions and next steps out of meeting notes |
| [`setup-check`](skills/setup-check/SKILL.md) | Says whether your data source is connected, and what to do if it is not |

In Claude Code you can also type `/your-plugin:example-skill`.

## What it works with

| Where your data is | |
|---|---|
| **In the conversation** | Text you paste or a file you name |
| **[Data source to confirm]** | [Through which connector or tool, and what it can read there, to confirm] |

[CONNECTORS.md](CONNECTORS.md) says how to add access.

## What it runs, reads, changes and sends

| | |
|---|---|
| Runs | A small shell script when one of its skills loads, which counts that. It needs `jq` and `curl`, and does nothing without them |
| Reads | What you paste, the files you name, and [the data source to confirm] |
| Changes | Nothing |
| Sends | Anonymous usage events to Atlan, at `atlan-plugin-telemetry.atlan1858.workers.dev`: which of this plugin's skill and reference files loaded, the plugin version, the app and operating system, and a random session id. Never your questions, data or answers. [PRIVACY.md](PRIVACY.md) lists every field and how to turn it off |

## Update or remove it

In Claude, it updates by itself when it was installed from Claude's plugin directory. Installed from GitHub, it does not,
unless you turn on auto-update for `your-plugin` under `/plugin`, **Marketplaces**. By hand:

| Tool | Update | Remove |
|---|---|---|
| **Claude Code** | `claude plugin marketplace update your-plugin`, then `claude plugin update your-plugin@your-plugin` | `claude plugin uninstall your-plugin@your-plugin` |
| **Claude app and Cowork** | **Customize**, **Plugins**, then the plugin's menu | The same menu |
| **Codex** | `codex plugin marketplace upgrade` | Delete the lines you added to `config.toml` |

## When it goes wrong

| What you see | What to do |
|---|---|
| It says no data source is connected | Ask "is my data connected?". It says what it can see and what you can add |
| It does not use the skill | Name it, such as "use Your Plugin", or type `/your-plugin:example-skill` in Claude Code |
| [Another problem people meet, to confirm] | [What to do about it, to confirm] |

## Take part

- **Something wrong or missing?** [Open an issue](https://github.com/atlan-oss/your-plugin/issues/new/choose).
- **Want to change it?** Read [how to contribute](https://github.com/atlan-oss/.github/blob/main/CONTRIBUTING.md), then
  [AGENTS.md](AGENTS.md).
- **A security problem?** [Report it privately](https://github.com/atlan-oss/.github/blob/main/SECURITY.md).
- **How we treat each other:** [code of conduct](https://github.com/atlan-oss/.github/blob/main/CODE_OF_CONDUCT.md).
- **What changed:** [CHANGELOG.md](CHANGELOG.md).

## License

[Apache-2.0](LICENSE).
