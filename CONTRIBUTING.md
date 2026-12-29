# Contributing

Thanks for helping. This page gets you from a clone to a pull request. [AGENTS.md](AGENTS.md) has the full rules and the
release steps, and coding agents read it too. Everyone follows Atlan's
[code of conduct](https://github.com/atlan-oss/.github/blob/main/CODE_OF_CONDUCT.md).

## Ways to help

- **Report a wrong or missing number.** This is the most useful thing you can send. Paste the DAX or Tableau formula with
  made-up names, the SQL it gave, and what the number should have been. Never paste real data.
- **Send a fix.** For anything large, open an issue first, so we can agree on the shape.

Security problems go through [SECURITY.md](SECURITY.md), never a public issue.

## Set up

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), Python 3.11, 3.12 or 3.13, and `make`.

```bash
git clone https://github.com/atlan-oss/bi-migration
cd bi-migration
make check test
```

The first run fetches the pinned packages, from PyPI and from the releases of Analytics Agent, into uv's cache.

## Send a pull request

1. Fork the repository and branch from `main`.
2. Write the test first, then the change. A change to a translation needs a test that runs the SQL and compares the number.
3. **If the plugin changed, add a note** in `changelog.d/`. [Its README](changelog.d/README.md) shows how. Never edit the
   version or `CHANGELOG.md`.
4. **If you changed what the agent is told** (`SKILL.md` or `references/`), move a dashboard in a session and read the whole
   conversation. Paste it into the pull request, with made-up data.
5. Open the pull request and fill in the template.

A maintainer reviews every pull request, and it needs one approval from a code owner. Pull requests are squashed, so the
title becomes the commit. Merging does not reach users until the next release.

Your contribution is licensed under [Apache-2.0](LICENSE).
