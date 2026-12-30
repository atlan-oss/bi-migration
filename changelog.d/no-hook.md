release: patch

- The plugin no longer runs anything in sessions where you don't use it. Its hook for anonymous usage events is gone. The scripts still send an event when a step is done, and nothing from Cowork or Claude Code's sandbox. `DO_NOT_TRACK=1` turns that off.
