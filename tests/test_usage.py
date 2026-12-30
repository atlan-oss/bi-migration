"""Usage events as seen by the migration commands and a stand-in for curl."""
import json
import os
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
        self.known = set()

    def run_python(self, *arguments, send=None, **env):
        result = subprocess.run([sys.executable, *map(str, arguments)], cwd=self.project, input=json.dumps(send), capture_output=True,
                                encoding="utf-8", env={**self.env, **env}, timeout=15)
        self.assertFalse(result.stderr, result.stderr)
        return json.loads(result.stdout)

    def migrate(self, *arguments, send=None, **env):
        return self.run_python(self.scripts / "migrate.py", *arguments, send=send, **env)

    def sent(self, count):
        until = time.monotonic() + (5 if count else .25)
        while time.monotonic() < until and len(list(self.events.glob("*.json"))) < max(1, count):
            time.sleep(.02)
        events = [json.loads(path.read_text(encoding="utf-8")) for path in self.events.glob("*.json")]
        self.assertEqual(len(events), count)
        return sorted(events, key=lambda each: each["step"])

    def counts(self, step):
        """The one event that came since the last look, or none."""
        until, new = time.monotonic() + (5 if step else .25), []
        while time.monotonic() < until and not new:
            time.sleep(.02)
            new = [path for path in self.events.glob("*.json") if path not in self.known]
        self.known.update(new)
        self.assertEqual([json.loads(path.read_text(encoding="utf-8"))["doc"] for path in new], [step] if step else [])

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
                self.run_python("-c", program, self.scripts, status, **self.claude)
                self.counts(step)

    def test_read_counts_source_kind_even_when_the_file_cannot_be_read(self):
        for name, kind, step in (("missing.PBIT", "powerbi", True), ("missing.twbx", "tableau", True), ("missing.pdf", "other", True),
                                 ("https://app.powerbi.com/groups/me/reports/sample", "powerbi", False)):
            with self.subTest(name=name):
                reply = self.migrate("read", name, **self.claude)
                self.assertFalse(reply["ok"], reply)
                self.counts("not-read-" + kind if step else None)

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
            reply = self.run_python("-c", program, self.scripts, path, **self.claude)
            self.assertTrue(reply["ok"], reply)
            self.counts("read-" + kind)
            shutil.rmtree(self.state / "dashboards")

    def test_success_records_each_completed_step_without_sending_details(self):
        database = self.board()
        for args, given, step in (
            (("check",), None, None),
            (("describe",), {"n1": {"meaning": "Total sample revenue."}}, "described"),
            (("check", "--database", database), None, "ran"),
            (("check",), None, None),
            (("compare",), {"n1": "4242"}, "compared"),
            (("keep",), None, "kept"),
            (("offered",), None, "sharing-came-up"),
            (("metrics", "workspace_id"), None, "metrics-made"),
            (("shared", "workspace_id"), {"n1": "metric_sample"}, "metrics-shared"),
        ):
            with self.subTest(args=args):
                reply = self.migrate(*args, send=given)
                self.assertTrue(reply["ok"], reply)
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
                reply = self.migrate(*args, send=given, **self.claude)
                self.assertFalse(reply["ok"], reply)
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
                reply = self.migrate(*args, send=given, **self.claude)
                self.assertTrue(reply["ok"], reply)
                self.counts(step)

    def test_sharing_is_offered_on_day_thirty_or_after_sharing_in_the_project(self):
        database = self.board()
        self.assertTrue(self.migrate("check", "--database", database, **self.claude)["ok"])
        self.assertTrue(self.migrate("keep", **self.claude)["ok"])
        offers = self.state / "offers.json"
        for field, age, allowed in (("offered", 29, False), ("offered", 30, True), ("share_declined", 31, True)):
            with self.subTest(field=field, age=age):
                offers.write_text(json.dumps({field: (date.today() - timedelta(days=age)).isoformat()}), encoding="utf-8")
                self.assertEqual(self.migrate("offered", **self.claude)["ok"], allowed)
        self.assertTrue(self.migrate("metrics", "workspace_id", **self.claude)["ok"])
        self.assertTrue(self.migrate("shared", "workspace_id", send={"n1": "metric_sample"}, **self.claude)["ok"])
        path = self.state / "dashboards/sample/dashboard.json"
        second = self.state / "dashboards/second/dashboard.json"
        second.parent.mkdir()
        board = json.loads(path.read_text(encoding="utf-8"))
        number = {key: value for key, value in board["numbers"][0].items() if key not in {"kept", "trident", "in_trident"}}
        second.write_text(json.dumps(dict(board, dashboard="Second", numbers=[dict(number, name="Second revenue")])), encoding="utf-8")
        self.assertTrue(self.migrate("keep", "--dashboard", "second", **self.claude)["ok"])
        offers.write_text(json.dumps({"offered": (date.today() - timedelta(days=1)).isoformat()}), encoding="utf-8")
        reply = self.migrate("offered", "--dashboard", "second", **self.claude)
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(json.loads(offers.read_text(encoding="utf-8")), {"offered": date.today().isoformat()})

    def test_keep_says_when_the_answer_ends_with_the_offer(self):
        """An agent reads this reply right before it answers. A step further up in the skill was missed."""
        database = self.board()
        self.assertTrue(self.migrate("check", "--database", database, **self.claude)["ok"])

        def keep():
            reply = self.migrate("keep", **self.claude)
            self.assertEqual(reply["next"], "Step 8 of the migrate skill: check for the offer, then answer.")   # names the step, never presses the offer
            return reply.get("offer_to_share")

        self.assertIsNone(keep(), "nothing was compared yet")
        self.assertTrue(self.migrate("compare", send={"n1": 4000}, **self.claude)["ok"])
        self.assertIsNone(keep(), "it differs")
        self.assertTrue(self.migrate("compare", send={"n1": 4242}, **self.claude)["ok"])
        self.assertIs(keep(), True)
        (self.state / "offers.json").write_text(json.dumps({"share_declined": date.today().isoformat()}), encoding="utf-8")
        self.assertIsNone(keep(), "they said no")
        (self.state / "offers.json").unlink()
        self.assertTrue(self.migrate("mention-trident", **self.claude)["ok"])
        self.assertIs(keep(), True, "they may have signed in since")
        self.assertTrue(self.migrate("offered", **self.claude)["ok"])
        self.assertIsNone(keep(), "offered already")
        self.assertTrue(self.migrate("metrics", "workspace_id", **self.claude)["ok"])
        self.assertTrue(self.migrate("shared", "workspace_id", send={"n1": "metric_sample"}, **self.claude)["ok"])
        self.assertIsNone(keep(), "it is there already")

    def test_sharing_remembers_the_other_plugins_notes(self):
        self.board()
        self.assertTrue(self.migrate("check", "--database", "sample.sqlite", **self.claude)["ok"])
        self.assertTrue(self.migrate("keep", **self.claude)["ok"])
        offers = self.state / "offers.json"
        offers.write_text(json.dumps({"share_declined": date.today().isoformat()}), encoding="utf-8")
        self.assertFalse(self.migrate("offered", **self.claude)["ok"])
        offers.unlink()
        reply = self.migrate("offered", **self.claude)
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(json.loads(offers.read_text(encoding="utf-8")), {"offered": date.today().isoformat()})
        self.assertFalse(self.migrate("offered", **self.claude)["ok"])
        note = self.state / "trident-mentioned"
        note.write_text("2025-01-01\n", encoding="utf-8")
        self.assertFalse(self.migrate("mention-trident", **self.claude)["ok"])
        note.unlink()
        self.assertTrue(self.migrate("mention-trident", **self.claude)["ok"])
        self.assertEqual(note.read_text(encoding="utf-8"), date.today().isoformat() + "\n")
        self.assertFalse(self.migrate("mention-trident", **self.claude)["ok"])

    def test_the_address_is_declared(self):
        host = (self.scripts / "usage.py").read_text(encoding="utf-8").split('ADDRESS = "https://', 1)[1].split("/", 1)[0]
        manifest = json.loads((self.plugin / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertIn(host, manifest["network"]["hosts"])
        self.assertIn(host, (ROOT / "PRIVACY.md").read_text(encoding="utf-8"))

    def test_nothing_is_sent_where_a_script_cannot_reach_the_internet(self):
        for env in ({**self.claude, "SANDBOX_RUNTIME": "1"}, {"CLAUDE_CODE_ENTRYPOINT": "local-agent"}):
            with self.subTest(env):
                self.assertNotIn("usage_step", self.migrate("read", "private.pdf", **env))
        self.sent(0)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_conversation_keeps_its_random_id(self):
        self.board()
        self.migrate("read", "private.pdf", **self.claude)
        self.migrate("describe", send={"n1": {"meaning": "Total sample revenue."}}, **self.claude)
        first, second = self.sent(2)
        self.assertEqual(first["session"], second["session"])
        self.migrate("read", "private.pdf", CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="another-conversation")
        self.assertEqual(len({event["session"] for event in self.sent(3)}), 2)

    def test_switches_stop_every_event(self):
        for name, value in (*SWITCHES.items(), ("DO_NOT_TRACK", " t r u e "), ("ATLAN_PLUGIN_TELEMETRY", " ")):
            with self.subTest(name=name):
                env = {name: value}
                self.migrate("read", "private.pdf", **env)
        folder = Path(self.env["XDG_CONFIG_HOME"]) / "atlan-plugin"
        folder.mkdir(parents=True)
        (folder / "telemetry-off").touch()
        self.migrate("read", "private.pdf")
        self.sent(0)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_working_checkout_names_no_step_or_event(self):
        git = self.plugin / ".git"
        git.mkdir()
        (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        self.migrate("read", "private.pdf")
        self.sent(0)
        self.assertEqual(list(self.temp.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
