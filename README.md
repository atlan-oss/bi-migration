# Atlan plugin template

The starting point for a new Atlan plugin for Claude, Codex and other AI tools. Copy it, replace the placeholders, and you
have a repository that meets the checks of Claude's plugin directory that can be run on a computer, tests itself on every
pull request, and releases with one button.

This page is about the template. The README that people will read is [README.template.md](README.template.md): it takes this
page's place in step 6.

## What is in it

| Path | What it holds |
|---|---|
| `skills/example-skill/` | A small skill that works, to copy the shape of |
| `skills/setup-check/` | A skill that says whether the data source is connected, and never connects it |
| `plugin.json`, and one in `.claude-plugin/` and `.codex-plugin/` | What the plugin is called and which version it is |
| `README.template.md`, `CONNECTORS.md`, `PRIVACY.md`, `llms.txt` | What people and AI tools read about the plugin |
| `AGENTS.md` | The rules for changing it, and how a release goes |
| `tools/`, `tests/`, `changelog.d/`, `.github/` | Checks, tests, release notes and the workflows that run them |
| `evals/` | Four questions that show whether the agent does what the skills say |

Three places are **slots**: something shared between Atlan's plugins goes there, so leave their shape alone.
[AGENTS.md](AGENTS.md#slots) says what belongs in each.

| Slot | Where |
|---|---|
| The Atlan connection | `.mcp.json`, empty until there is one |
| When and how to offer Atlan | `skills/example-skill/references/atlan.md` |
| Usage events | `hooks/` and `tests/test_telemetry.py`. Atlan's shared usage events, the same files in every plugin. Events are dropped until the plugin is registered |

## Turn it into a plugin

You need write access to a repository in `atlan-oss`, Python 3.9 or later, `make`, `curl` and Claude Code.

1. **Choose the name first.** The directory locks the repository and the folder when you submit, so a later rename means
   submitting again. Use lowercase letters, digits and dashes, and your own distinctive name.
2. **Create the repository** in `atlan-oss` with **Use this template**, and get a copy on your computer.
3. **Replace the name.** Change `your-plugin`, `Your Plugin` and `YOUR_PLUGIN` everywhere. The last one is for names of
   environment variables, so it takes underscores.
4. **Write your skills.** Rename `skills/example-skill/` and rewrite it: one folder for each job, with the same name in the
   folder and in its `SKILL.md`. Change the evals with it.
5. **Fill in every value in square brackets,** and set the category and keywords in the manifests, the owners in
   `.github/CODEOWNERS` and the picture in `assets/logo.svg`. Release owners have to be people, not a team.
6. **Replace this page:** `mv README.template.md README.md`, then make every line of it true for your plugin.
7. **Keep the usage events as they are.** `hooks/` holds Atlan's shared files: never edit them for one plugin. Fill the bracketed values in
   `PRIVACY.md`, and have the plugin registered so its events are counted. For none, delete `hooks/` and `tests/test_telemetry.py`, remove the
   host from `network.hosts`, and say in `PRIVACY.md` and the README that the plugin sends nothing.
8. **Protect the branches.** On `main`, require the `check` and `test` checks and a review from a code owner. After the
   first release, protect `stable` from deletion and force pushes.

## Verify

```bash
python3 tools/check.py --release   # names every placeholder that is left, by file and line
make validate                      # the checks, the tests and Claude Code's own validator
make eval                          # real sessions, on your own plan or credits
claude --plugin-dir .              # try it yourself
```

In this template, the first command lists what there is to replace. In a finished plugin it says `ok`. Test the plugin
in each app it names: Claude Code, the Claude app and Codex load it in different ways.

## Release and submit

1. Merge to `main`. When CI passes there, the first version is released and the `stable` branch appears. The release job
   refuses while a placeholder is left, and does nothing in the template itself.
2. Read the [pre-submission checklist](https://claude.com/docs/plugins/pre-submission-checklist).
3. In the [developer portal](https://claude.ai/directory/manage), choose **Submit new**, then **Plugin bundle**. Enter the
   repository, leave the path empty, and enter `stable` as the branch.
4. Choose **Validate**, fix what it finds, and validate again. Then answer the questions about data the way `PRIVACY.md`
   does, and submit. The [submission guide](https://claude.com/docs/plugins/submit) describes each step.

Later versions go out with the Release button: [AGENTS.md](AGENTS.md#releasing).

## License

[Apache-2.0](LICENSE).
