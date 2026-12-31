# Without Python

The scripts need Python 3.9 or later, and reading a dashboard needs 3.11, 3.12 or 3.13. When a computer has none that fits, uv can run them.
Both commands for that are at the top of `scripts/locked_runtime.py`, under the names used here.

**`python3` is missing, or opens an installer.** Write the command `OFFLINE_PYTHON` in its place, everywhere. It uses a Python that uv
already has, and downloads nothing.

**The plan lists `python_download`, or that command finds no Python.** Ask once, for everything together: "To read dashboards I need Python
3.13.5 (about 17 to 30 MB, from GitHub) and <n> packages from <source>, <download_size>. They stay in a cache on your computer. Shall I get them?"
Without a plan, take the names of the sources from `uv.lock` in the plugin's folder.

- **Yes:** run the plan's `python_setup` command. Without a plan, run `PREPARE --apply core` with `MANAGED_PYTHON` in place of `python3`, and
  `pbix` in place of `core` for a `.pbix` file. After that, `OFFLINE_PYTHON` works.
- **No:** stop.
- **uv is missing too:** say that this computer needs uv or Python 3.11 to 3.13, and that the person or whoever looks after the computer can
  install it. Don't install it yourself.
- **uv finds no download for this version:** their uv is from before June 2025. Say that updating uv, or any Python from 3.11 to 3.13, solves it, and leave that to them.
- **The download fails:** say in one sentence why, and what to check: the way to GitHub, or whether the company blocks it.
