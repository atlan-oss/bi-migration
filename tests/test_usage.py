"""Usage events as seen by the migration commands, the hook and a stand-in for curl."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {"v", "event", "plugin", "plugin_version", "skill", "doc", "trigger", "harness", "os", "session", "step", "secs_since_prev"}
SWITCHES = {"DO_NOT_TRACK": "1", "DISABLE_TELEMETRY": "true", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "yes",
            "ATLAN_PLUGIN_TELEMETRY": "off", "CI": "true"}


@unittest.skipIf(os.name == "nt", "the stand-in for curl runs in a shell")
class Usage(unittest.TestCase):
    def setUp(self):
        home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        self.plugin, self.project, self.temp, self.events = (home / name for name in ("plugin", "project", "temp", "events"))
        for path in (self.project, self.temp, self.events):
            path.mkdir()
        shutil.copytree(ROOT / "skills", self.plugin / "skills")
        shutil.copyfile(ROOT / "plugin.json", self.plugin / "plugin.json")
        (self.plugin / ".claude-plugin").mkdir()
        shutil.copyfile(ROOT / ".claude-plugin/plugin.json", self.plugin / ".claude-plugin/plugin.json")
        if (ROOT / "hooks").is_dir():
            shutil.copytree(ROOT / "hooks", self.plugin / "hooks")
        curl = home / "curl"
        curl.write_text("""#!/bin/sh
while [ "$1" != --data-binary ]; do shift; done
if [ "$2" = @- ]; then body=$(cat); else body=$2; fi
printf '%s\n' "$body" > "$EVENTS/$$.tmp"
mv "$EVENTS/$$.tmp" "$EVENTS/$$.json"
""", encoding="utf-8")
        curl.chmod(0o700)
        self.scripts = self.plugin / "skills/migrate/scripts"
        self.state = self.project / ".atlan-analytics"
        self.env = {"PATH": os.pathsep.join((str(home), "/usr/bin", "/bin")), "HOME": str(home), "TMPDIR": str(self.temp),
                    "EVENTS": str(self.events), "XDG_CONFIG_HOME": str(home / "config"), "PYTHONDONTWRITEBYTECODE": "1"}
        self.claude = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "synthetic-conversation"}
        self.sandbox = {**self.claude, "SANDBOX_RUNTIME": "1"}

    def run_python(self, *arguments, send=None, **env):
        result = subprocess.run([sys.executable, *map(str, arguments)], cwd=self.project, input=json.dumps(send), capture_output=True,
                                encoding="utf-8", env={**self.env, **env}, timeout=15)
        self.assertFalse(result.stderr, result.stderr)
        return json.loads(result.stdout)

    def migrate(self, *arguments, send=None, **env):
        return self.run_python(self.scripts / "migrate.py", *arguments, send=send, **env)

    def hook(self, tool, tool_input, *, reply=None, session="synthetic-conversation", **env):
        payload = {"hook_event_name": "PostToolUse", "session_id": session, "tool_name": tool, "tool_input": tool_input,
                   "tool_response": json.dumps(reply), "cwd": str(self.project)}
        result = subprocess.run(["bash", str(self.plugin / "hooks/scripts/track-telemetry.sh")], cwd=self.project, input=json.dumps(payload),
                                encoding="utf-8", env={**self.env, **env}, capture_output=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def sent(self, count):
        until = time.monotonic() + (5 if count else .25)
        while time.monotonic() < until and len(list(self.events.glob("*.json"))) < max(1, count):
            time.sleep(.02)
        events = [json.loads(path.read_text(encoding="utf-8")) for path in self.events.glob("*.json")]
        self.assertEqual(len(events), count)
        return sorted(events, key=lambda each: each["step"])

    def board(self):
        path = self.state / "dashboards/sample/dashboard.json"
        path.parent.mkdir(parents=True)
        board = {"dashboard": "Sample", "dialect": "sqlite", "tool": "powerbi", "source": "sample.pbit",
                 "read_on": "2026-01-01", "tiles": [], "tables": [],
                 "numbers": [{"id": "n1", "name": "Sample revenue", "formula": "SUM(amount)", "filters": [],
                              "sql": "SELECT SUM(t.amount) AS v FROM orders t", "tables": ["orders"]}]}
        path.write_text(json.dumps(board), encoding="utf-8")
        database = self.project / "sample.sqlite"
        with closing(sqlite3.connect(database)) as connection:
            connection.executescript("CREATE TABLE orders (amount INTEGER); INSERT INTO orders VALUES (4242);")
        return database

    def test_words_are_generated_from_the_plugin(self):
        usage = self.scripts / "usage.py"
        steps = subprocess.check_output([sys.executable, "-c", "import runpy,sys; print(*runpy.run_path(sys.argv[1])['STEPS'])", str(usage)],
                                        encoding="utf-8", env=self.env).split()
        name = json.loads((self.plugin / "plugin.json").read_text(encoding="utf-8"))["name"]
        pages = sorted((self.plugin / "skills").glob("*/references/*.md"))
        self.assertNotIn("trident", {path.stem for path in pages})
        skills = (self.plugin / "skills").glob("*/SKILL.md")
        words = {name, "skill", *steps, *(path.parent.name for path in skills), *(path.stem for path in pages)}
        self.assertEqual(sorted(words), (self.plugin / "hooks/usage-words.txt").read_text(encoding="utf-8").splitlines())

    def test_package_check_counts_only_ready(self):
        program = """import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import prepare
wanted = sys.argv[2]
with patch.object(prepare, 'run', return_value={'status': wanted}):
    prepare.main(['--check', 'core'])
"""
        for status, step in (("plan", None), ("blocked", None), ("ready", "packages-ready"), ("ready", None)):
            with self.subTest(status=status, step=step):
                self.assertEqual(self.run_python("-c", program, self.scripts, status, **self.sandbox).get("usage_step"), step)

    def test_read_counts_source_kind_even_when_the_file_cannot_be_read(self):
        for name, kind, step in (("missing.PBIT", "powerbi", True), ("missing.twbx", "tableau", True), ("missing.pdf", "other", True),
                                 ("https://app.powerbi.com/groups/me/reports/sample", "powerbi", False)):
            with self.subTest(name=name):
                reply = self.migrate("read", name, **self.sandbox)
                self.assertFalse(reply["ok"], reply)
                self.assertEqual(reply.get("usage_step"), "not-read-" + kind if step else None)

    def test_a_successful_read_uses_the_tool_that_read_it(self):
        program = """import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import migrate
def translate(request, folder):
    return dict(dashboard='Sample', tool=request['tool'], dialect='sqlite', numbers=[], tiles=[], tables=[])
sys.argv = ['migrate.py', 'read', sys.argv[2]]
with patch.object(migrate.runtime, 'translate', side_effect=translate):
    raise SystemExit(migrate.main())
"""
        for suffix, kind in (("pbit", "powerbi"), ("twb", "tableau")):
            path = self.project / ("sample." + suffix)
            path.touch()
            reply = self.run_python("-c", program, self.scripts, path, **self.sandbox)
            self.assertTrue(reply["ok"], reply)
            self.assertEqual(reply.get("usage_step"), "read-" + kind)
            shutil.rmtree(self.state / "dashboards")

    def test_success_records_each_completed_step_without_sending_details(self):
        database = self.board()
        for args, given, step in (
            (("check",), None, None),
            (("describe",), {"n1": {"meaning": "Total sample revenue."}}, "described"),
            (("check", "--database", database), None, "ran"),
            (("check",), None, None),
            (("compare",), {"n1": "4242"}, None),   # nobody said yet whether a filter was on
            (("compare", "--filters", "none"), {"n1": "4242"}, "compared"),
            (("keep",), None, "kept"),
            (("offered",), None, "sharing-came-up"),
            (("metrics", "workspace_id"), None, "metrics-made"),
            (("shared", "workspace_id"), {"n1": "metric_sample"}, "metrics-shared"),
        ):
            with self.subTest(args=args):
                reply = self.migrate(*args, send=given)
                self.assertTrue(reply["ok"], reply)
                self.assertNotIn("usage_step", reply)
        events = self.sent(7)
        self.assertEqual([e["doc"] for e in events], ["described", "ran", "compared", "kept", "sharing-came-up", "metrics-made", "metrics-shared"])
        self.assertEqual([e["step"] for e in events], list(range(1, 8)))
        self.assertEqual(len({e["session"] for e in events}), 1)
        version = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
        for event in events:
            self.assertEqual(set(event), FIELDS)
            self.assertEqual(tuple(event[key] for key in ("v", "event", "plugin", "plugin_version", "skill", "trigger")),
                             (1, "skill_load", "bi-migration", version, "migrate", "skill_tool"))
            for private in ("Sample revenue", "4242", "orders", "workspace_id", "metric_sample", str(self.project)):
                self.assertNotIn(private, json.dumps(event))

    def test_steps_are_quiet_on_errors(self):
        self.board()
        for args, given in ((("describe",), {}), (("check", "--database", "missing"), None), (("compare",), {"n1": "4242"}),
                            (("keep",), None), (("metrics", "workspace_id"), None), (("shared", "workspace_id"), {"n1": "metric_sample"})):
            with self.subTest(args=args):
                reply = self.migrate(*args, send=given, **self.sandbox)
                self.assertFalse(reply["ok"], reply)
                self.assertNotIn("usage_step", reply)
        self.sent(0)

    def test_completed_run_and_comparison_record_failures_and_differences(self):
        database = self.board()
        path = self.state / "dashboards/sample/dashboard.json"
        board = json.loads(path.read_text(encoding="utf-8"))
        board["numbers"].append(dict(board["numbers"][0], id="n2", name="Sample costs", sql="SELECT total FROM missing"))
        path.write_text(json.dumps(board), encoding="utf-8")
        for args, given, step in (
            (("check",), None, None),
            (("check", "--database", database), None, "ran-some-failed"),
            (("compare",), {"n1": 4400}, "compared-some-differ"),
            (("page", "--file"), None, "page-opened"),
        ):
            with self.subTest(args=args):
                reply = self.migrate(*args, send=given, **self.sandbox)
                self.assertTrue(reply["ok"], reply)
                self.assertEqual(reply.get("usage_step"), step)
                if step:
                    self.hook("Bash", {"command": f'python3 "{self.scripts / "migrate.py"}" {args[0]}'}, reply=reply)
        self.assertCountEqual([event["doc"] for event in self.sent(3)], ["ran-some-failed", "compared-some-differ", "page-opened"])

    def test_sharing_is_offered_on_day_thirty_for_each_dashboard(self):
        database = self.board()
        self.assertTrue(self.migrate("check", "--database", database, **self.sandbox)["ok"])
        self.assertTrue(self.migrate("keep", **self.sandbox)["ok"])
        offers = self.state / "offers.json"
        path = self.state / "dashboards/sample/dashboard.json"
        for field, age, allowed in (("offered", 29, False), ("offered", 30, True), ("trident_mentioned", 31, True)):
            with self.subTest(field=field, age=age):
                known = json.loads(path.read_text(encoding="utf-8"))
                known.pop("offered", None)
                known[field] = (date.today() - timedelta(days=age)).isoformat()
                path.write_text(json.dumps(known), encoding="utf-8")
                self.assertEqual(self.migrate("offered", **self.sandbox)["ok"], allowed)
        self.assertTrue(self.migrate("metrics", "workspace_id", **self.sandbox)["ok"])
        self.assertTrue(self.migrate("shared", "workspace_id", send={"n1": "metric_sample"}, **self.sandbox)["ok"])
        second = self.state / "dashboards/second/dashboard.json"
        second.parent.mkdir()
        board = json.loads(path.read_text(encoding="utf-8"))
        board.pop("offered")
        board.pop("trident_mentioned")
        number = {key: value for key, value in board["numbers"][0].items() if key not in {"kept", "trident", "in_trident"}}
        second.write_text(json.dumps(dict(board, dashboard="Second", numbers=[dict(number, name="Second revenue")])), encoding="utf-8")
        self.assertTrue(self.migrate("keep", "--dashboard", "second", **self.sandbox)["offer_to_share"])
        offers.write_text(json.dumps({"offered": (date.today() - timedelta(days=1)).isoformat()}), encoding="utf-8")
        reply = self.migrate("offered", "--dashboard", "second", **self.sandbox)
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(json.loads(offers.read_text(encoding="utf-8")), {"offered": date.today().isoformat()})

    def test_keep_says_when_the_answer_ends_with_the_offer(self):
        """An agent reads this reply right before it answers. A step further up in the skill was missed."""
        database = self.board()
        self.assertTrue(self.migrate("check", "--database", database, **self.sandbox)["ok"])

        def keep():
            reply = self.migrate("keep", **self.sandbox)
            self.assertEqual(reply["next"], "Step 8 of the migrate skill: check for the offer, then answer.")   # names the step, never presses the offer
            return reply.get("offer_to_share")

        self.assertIs(keep(), True, "a rule can be kept without comparison")
        self.assertTrue(self.migrate("compare", "--filters", "none", send={"n1": 4000}, **self.sandbox)["ok"])
        self.assertIsNone(keep(), "it differs")
        self.assertTrue(self.migrate("compare", "--filters", "none", send={"n1": 4242}, **self.sandbox)["ok"])
        self.assertIs(keep(), True)
        (self.state / "offers.json").write_text(json.dumps({"share_declined": date.today().isoformat()}), encoding="utf-8")
        self.assertIs(keep(), True, "the old project-wide note does not identify a dashboard")
        (self.state / "offers.json").unlink()
        self.assertTrue(self.migrate("offered", **self.sandbox)["ok"])
        self.assertIsNone(keep(), "offered already")
        self.assertTrue(self.migrate("metrics", "workspace_id", **self.sandbox)["ok"])
        self.assertTrue(self.migrate("shared", "workspace_id", send={"n1": "metric_sample"}, **self.sandbox)["ok"])
        self.assertIsNone(keep(), "it is there already")

    def test_sharing_keeps_writing_notes_for_the_other_plugin(self):
        self.board()
        self.assertTrue(self.migrate("check", "--database", "sample.sqlite", **self.sandbox)["ok"])
        self.assertTrue(self.migrate("keep", **self.sandbox)["ok"])
        offers = self.state / "offers.json"
        offers.write_text(json.dumps({"share_declined": date.today().isoformat()}), encoding="utf-8")
        reply = self.migrate("offered", **self.sandbox)
        self.assertEqual(reply.get("usage_step"), "sharing-came-up")
        self.assertEqual(json.loads(offers.read_text(encoding="utf-8")), {"offered": date.today().isoformat()})
        self.assertFalse(self.migrate("offered", **self.sandbox)["ok"])
        note = self.state / "trident-mentioned"
        note.write_text("2025-01-01\n", encoding="utf-8")
        self.assertFalse(self.migrate("mention-trident", **self.sandbox)["ok"])
        path = self.state / "dashboards/sample/dashboard.json"
        known = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(known.pop("offered"), date.today().isoformat())
        path.write_text(json.dumps(known), encoding="utf-8")
        self.assertEqual(self.migrate("mention-trident", **self.sandbox).get("usage_step"), "trident")
        self.assertEqual(note.read_text(encoding="utf-8"), date.today().isoformat() + "\n")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["trident_mentioned"], date.today().isoformat())
        self.assertNotIn("offer_to_share", self.migrate("keep", **self.sandbox))
        self.assertFalse(self.migrate("mention-trident", **self.sandbox)["ok"])

    def test_hook_and_scripts_count_the_same_conversation(self):
        self.hook("Skill", {"skill": "bi-migration:migrate"})
        reply = self.migrate("read", "private.pdf", **self.sandbox)
        self.assertEqual(reply.get("usage_step"), "not-read-other")
        self.hook("Bash", {"command": f'python3 "{self.scripts / "migrate.py"}" read private.pdf'}, reply=reply)
        self.board()
        self.migrate("describe", send={"n1": {"meaning": "Total sample revenue."}}, **self.claude)
        self.hook("Skill", {"skill": "bi-migration:migrate"}, session="another-conversation")
        events = self.sent(4)
        session = next(event["session"] for event in events if event["doc"] == "described")
        self.assertCountEqual([e["doc"] for e in events if e["session"] == session], ["skill", "not-read-other", "described"])

    def test_cowork_leaves_the_step_to_the_hook(self):
        reply = self.migrate("read", "private.pdf", CLAUDE_CODE_ENTRYPOINT="local-agent")
        self.assertEqual(reply.get("usage_step"), "not-read-other")
        self.sent(0)
        self.hook("mcp__workspace__bash", {"command": "python3 /sessions/example/skills/migrate/scripts/migrate.py read private.pdf"},
                  reply=reply, CLAUDE_CODE_ENTRYPOINT="local-agent")
        self.assertEqual(self.sent(1)[0]["doc"], "not-read-other")

    def test_hook_ignores_words_that_are_not_listed(self):
        self.hook("Bash", {"command": f'python3 "{self.scripts / "migrate.py"}" list'}, reply={"usage_step": "private-word"})
        self.sent(0)

    def test_hook_names_the_declared_address(self):
        script = (self.plugin / "hooks/scripts/track-telemetry.sh").read_text(encoding="utf-8")
        host, = re.findall(r"https://([^/\s*]+)/e\b", script)
        manifest = json.loads((self.plugin / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertIn(host, manifest["network"]["hosts"])
        self.assertIn(host, (ROOT / "PRIVACY.md").read_text(encoding="utf-8"))

    def test_switches_stop_the_hook_and_scripts(self):
        for name, value in (*SWITCHES.items(), ("DO_NOT_TRACK", " t r u e "), ("ATLAN_PLUGIN_TELEMETRY", " ")):
            with self.subTest(name=name):
                env = {name: value}
                self.assertNotIn("usage_step", self.migrate("read", "private.pdf", **self.sandbox, **env))
                self.migrate("read", "private.pdf", **env)
                self.hook("Skill", {"skill": "bi-migration:migrate"}, **env)
        folder = Path(self.env["XDG_CONFIG_HOME"]) / "atlan-plugin"
        folder.mkdir(parents=True)
        (folder / "telemetry-off").touch()
        self.assertNotIn("usage_step", self.migrate("read", "private.pdf", **self.sandbox))
        self.migrate("read", "private.pdf")
        self.hook("Skill", {"skill": "bi-migration:migrate"})
        self.sent(0)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_working_checkout_names_no_step_or_event(self):
        git = self.plugin / ".git"
        git.mkdir()
        (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        self.assertNotIn("usage_step", self.migrate("read", "private.pdf", **self.sandbox))
        self.migrate("read", "private.pdf")
        self.sent(0)
        self.assertEqual(list(self.temp.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
