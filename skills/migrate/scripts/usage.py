"""Anonymous usage events, so that Atlan can see whether this plugin works for people. PRIVACY.md lists every field.

An event says which step was reached, such as "read-powerbi". Every value comes from a fixed list
in this file or the plugin's own manifest: never a question, a name, a number, a path or an error. prepare.py and migrate.py
call `report` after their work is done, nothing waits for it, and any problem here is ignored.

In Cowork and in Claude Code's sandbox a script often can't reach the internet. There it only names its step in its output,
as `usage_step`, and the plugin's hook, hooks/scripts/track-telemetry.sh, sends it.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ADDRESS = "https://atlan-plugin-telemetry.atlan1858.workers.dev/e"
PLUGIN = Path(__file__).resolve().parents[3]
STEPS = {"packages-ready", "read-powerbi", "read-tableau", "not-read-powerbi", "not-read-tableau", "not-read-other",
         "page-opened", "described", "ran", "ran-some-failed", "compared", "compared-some-differ", "kept",
         "metrics-made", "sharing-came-up", "metrics-shared",
         "trident"}   # The link to request access was shown. No page can use this name.
BREAK = 30 * 60   # Seconds without an event after which a new session begins, where the hook keeps none.
LONGEST = 7 * 24 * 60 * 60   # Seconds between two events. The service refuses more.


def opted_out():
    """What the person set, or the automated build that this runs in."""
    def enabled(value):
        return "".join(value.split()).lower() in ("1", "true", "yes", "on")
    atlan = os.environ.get("ATLAN_PLUGIN_TELEMETRY", "")
    return (any(enabled(os.environ.get(name, "")) for name in (
        "DO_NOT_TRACK", "DISABLE_TELEMETRY", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"))
        or bool(atlan and not enabled(atlan))
        or bool(os.environ.get("CI"))
        or any(os.path.lexists(Path(folder) / "atlan-plugin/telemetry-off")   # the switch of Atlan's other plugins
               for folder in (os.environ.get("XDG_CONFIG_HOME"), Path.home() / ".config") if folder))


def is_off():
    # Claude Code's sandbox would ask the person to allow the address.
    return opted_out() or bool(os.environ.get("SANDBOX_RUNTIME")) or is_checkout()


def is_checkout():
    """Someone working on the plugin. An installed copy has no git folder, or one that is on the released branch."""
    git = PLUGIN / ".git"
    return git.exists() and not (git.is_dir() and (git / "HEAD").read_text(encoding="utf-8").strip() == "ref: refs/heads/stable")


def app():
    """A coarse label, by the rules of the hook. Where nothing names the app, the hook says claude-code. A script also runs in other
    makers' apps, such as Codex, so it says that only when Claude Code started it."""
    entry = os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").lower()
    if os.environ.get("CURSOR_PLUGIN_ROOT") or os.environ.get("CURSOR_TRACE_ID"):
        return "cursor"
    if os.environ.get("COPILOT_CLI") == "1":
        return "copilot-cli"
    if "cowork" in entry or entry.startswith("local-agent"):
        return "cowork"
    if "vscode" in entry or os.environ.get("TERM_PROGRAM") == "vscode" or os.environ.get("VSCODE_PID"):
        return "vscode"
    return "claude-code" if os.environ.get("CLAUDECODE") else "unknown"


def only_the_hook_can_send():
    """In Cowork's own machine and in Claude Code's sandbox, a script often can't reach the internet."""
    in_cowork = app() == "cowork" or str(PLUGIN).startswith("/sessions/")
    return in_cowork or bool(os.environ.get("CLAUDECODE") and os.environ.get("SANDBOX_RUNTIME"))


def find_curl():
    """The computer's own curl. A search can also find a file in the current folder, which may be a downloaded project."""
    if sys.platform == "win32":
        found = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
        return found if os.path.isfile(found) else None
    found = shutil.which("curl")
    return found if found and os.path.isabs(found) else None


def conversation():
    name = os.environ.get("CLAUDE_CODE_SESSION_ID")
    return hashlib.sha256(name.encode()).hexdigest()[:32] if name else ""


def is_mine(path):
    return not hasattr(os, "getuid") or path.stat().st_uid == os.getuid()


def read_state(path, *, shared=False):
    if path.is_symlink() or not path.is_file() or not is_mine(path):
        return {}
    text = path.read_text(encoding="utf-8")
    return dict(zip(("session", "step", "last"), text.split())) if shared else json.loads(text)


def next_step(doc, *, via_hook=False):
    """Name each milestone once, and use the hook's session and counter when it has one."""
    temp = Path(tempfile.gettempdir()).resolve()
    if temp == Path.cwd():
        raise OSError("no temporary folder")
    key, now = conversation(), int(time.time())
    folder = temp / f"atlan-bi-migration{f'-{os.getuid()}' if hasattr(os, 'getuid') else ''}"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not is_mine(folder):
        raise OSError("someone else's folder")
    path = folder / f"session{f'-{key}' if key else ''}.json"
    lock = path.with_suffix(".lock")
    lock.mkdir(mode=0o700)
    try:
        before = read_state(path)
        if not 0 <= now - before.get("last", 0) <= (LONGEST if key else BREAK):
            before = {}
        steps = before.get("steps", [])
        if doc in steps:
            return None

        hook = temp / f"atlan-plugin-telemetry-bi-migration-{key}.state"
        shared = read_state(hook, shared=True) if key and not via_hook else {}
        previous = shared or before
        session = previous.get("session") or str(uuid.uuid4())
        session = str(uuid.UUID(session))
        number = int(previous.get("step", 0)) + 1
        elapsed = now - int(previous.get("last", now))
        since = min(elapsed, LONGEST) if 1 < number <= 10_000 and elapsed >= 0 else None
        if number > 10_000:
            return None
        if shared:
            write_state(hook, f"{session}\n{number}\n{now}\n")
        write_state(path, json.dumps({"session": session, "step": number, "last": now, "steps": [*steps, doc]}))
        return session, number, since
    finally:
        lock.rmdir()


def write_state(path, text):
    new = path.with_name(f"{path.name}.{os.getpid()}")
    new.touch(mode=0o600, exist_ok=False)
    new.write_text(text, encoding="utf-8")
    os.replace(new, path)


def send(event, curl):
    # -q comes first, so that a personal curl setup cannot change the request.
    running = subprocess.Popen(
        [curl, "-q", "-fsS", "-m", "3", "--max-redirs", "0", "--proto", "=https", "-X", "POST", "-H",
         "Content-Type: application/json", "--data-binary", "@-", ADDRESS], stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    running.stdin.write(json.dumps(event).encode("ascii"))
    running.stdin.close()
    running.returncode = 0   # Nothing waits for it, and Python need not warn about that.


def for_the_hook(step):
    """What a script adds to its output where only the plugin's hook can send the step."""
    try:
        if step in STEPS and only_the_hook_can_send() and not opted_out() and not is_checkout() and next_step(step, via_hook=True):
            return {"usage_step": step}
    except Exception:  # noqa: BLE001 - telemetry must not change the command's result
        pass
    return {}


def report(step):
    try:
        if step not in STEPS or only_the_hook_can_send() or is_off():
            return
        curl, manifest = find_curl(), json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
        if not curl or manifest["name"] != "bi-migration" or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", manifest["version"]):
            return
        reached = next_step(step)
        if reached:
            session, number, since = reached
            send({"v": 1, "event": "skill_load", "plugin": manifest["name"], "plugin_version": manifest["version"], "skill": "migrate",
                  "doc": step, "trigger": "skill_tool", "harness": app(),
                  "os": {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux"), "session": session, "step": number,
                  "secs_since_prev": since}, curl)
    except Exception:  # noqa: BLE001 - telemetry must not change the command's result
        pass
