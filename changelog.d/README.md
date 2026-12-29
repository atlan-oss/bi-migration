# Release notes in waiting

After the first release, a pull request that changes the plugin (`skills/`, `hooks/`, the packages, `assets/`,
`PRIVACY.md` or a `plugin.json`) adds one file here. The release workflow edits the version and `CHANGELOG.md`.

Name the file after the change, such as `reads-running-totals.md`:

```md
release: minor

- It translates running totals.
```

The first line is how big the change is for someone using the plugin:

| Level | When |
|---|---|
| `patch` | A fix, clearer wording, or a change nobody has to notice |
| `minor` | Something new they can use, while everything that worked keeps working |

The rest is what they will read in the release notes: what changes for them, in plain words. Between two levels, take
the lower one. A note can't ask for a major version: if something people rely on goes away or behaves differently, ask a
release owner ([AGENTS.md](../AGENTS.md#releasing)). Changes to tests, tools and other documents need no note.

The Prepare a release workflow turns all waiting notes into one pull request. The highest level decides the version, the texts go into
`CHANGELOG.md`, and the used notes are removed.
When that pull request is merged, the Publish a new version workflow waits for CI and releases the tested commit on `stable`.
