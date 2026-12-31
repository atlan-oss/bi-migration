"""Saving many items to Atlan Trident at once, and links to it: what leaves the computer, to where, and what never shows.

A stand-in for curl writes down what it was given, so nothing leaves the computer."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/migrate/scripts/trident.py"
TEAM = "workspace_01team"
LINK = "/file/v1/files/token-uploads/org_1/key_1"


@unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
class TridentTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.folder, True)
        for name in ("bin", "temp", "project"):
            (self.folder / name).mkdir()
        self.answer(204)

    def answer(self, status):
        curl = self.folder / "bin/curl"
        curl.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" > "{self.folder}/args"\ncat > "{self.folder}/header"\n'
                        f'for a in "$@"; do case "$a" in @-) ;; @*) cp "${{a#@}}" "{self.folder}/body";; esac; done\nprintf {status}\n', encoding="utf-8")
        curl.chmod(0o755)

    def run_it(self, *arguments, **settings):
        done = subprocess.run([sys.executable, str(SCRIPT), *arguments], cwd=self.folder / "project", capture_output=True,
                              encoding="utf-8", timeout=30, env={"PATH": f"{self.folder / 'bin'}:/usr/bin:/bin",
                                                                 "TMPDIR": str(self.folder / "temp"), "HOME": str(self.folder), **settings})
        self.assertEqual("", done.stderr)
        return json.loads(done.stdout), done.stdout

    def items(self, count=3, **changes):
        path = self.folder / "project/items.json"
        path.write_text(json.dumps({"items": [{"name": f"m{i}", "source_id": f"s{i}", "workspace_id": TEAM, "definition": {"é": i},
                                               **changes} for i in range(count)]}), encoding="utf-8")
        return str(path)

    def test_from_a_file_to_trident(self):
        ready, _ = self.run_it("prepare", self.items(), TEAM)
        self.assertEqual((True, 3), (ready["ok"], ready["items"]))
        sent, _ = self.run_it("send", ready["upload"], LINK)
        self.assertEqual({"ok": True, "status": 204}, sent)
        body = (self.folder / "body").read_bytes()
        self.assertEqual((len(body), hashlib.sha256(body).hexdigest(), TEAM),
                         tuple(ready["request"][field] for field in ("size_bytes", "sha256", "workspace_id")))
        self.assertEqual(["m0", "m1", "m2"], [item["name"] for item in json.loads(body)["items"]])
        self.assertIn("https://api.atlan.com" + LINK, (self.folder / "args").read_text(encoding="utf-8"))
        self.assertEqual([], list((self.folder / "temp").rglob("*.json")), "nothing is left behind")

    def test_the_key_is_stored_and_shown_nowhere(self):
        """Trident takes only the announced file with it, so it can be worked out from that file when it's needed."""
        ready, printed = self.run_it("prepare", self.items(), TEAM)
        waiting = [file for file in (self.folder / "temp").rglob("*") if file.is_file()]
        self.assertEqual(["body.json"], [file.name for file in waiting])
        body = waiting[0].read_bytes()
        sent, also = self.run_it("send", ready["upload"], LINK)
        name, key = (self.folder / "header").read_text(encoding="utf-8").splitlines()[0].split(": ")
        self.assertEqual("upload-token", name)
        self.assertRegex(key, "^[0-9a-f]{64}$")
        self.assertEqual(ready["request"]["upload_token_sha256"], hashlib.sha256(key.encode()).hexdigest())
        self.assertNotIn(key.encode(), body)
        for text in (printed, also, (self.folder / "args").read_text(encoding="utf-8")):
            self.assertNotIn(key, text)

    def test_the_same_items_get_another_key_each_time(self):
        first, second = (self.run_it("prepare", self.items(), TEAM)[0]["request"] for _ in range(2))
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertNotEqual(first["upload_token_sha256"], second["upload_token_sha256"])

    def test_an_upload_that_was_never_sent_is_removed_later(self):
        temp, hours_ago = self.folder / "temp", time.time() - 2 * 3600
        old, new = (self.run_it("prepare", self.items(), TEAM)[0]["upload"] for _ in range(2))
        for name in ("someone-elses", "atlan-upload-file", "outside"):
            (temp / name).mkdir() if name != "atlan-upload-file" else (temp / name).write_text("x", encoding="utf-8")
        (temp / "outside/kept").write_text("x", encoding="utf-8")
        (temp / "atlan-upload-link").symlink_to(temp / "outside", target_is_directory=True)
        for name in (old, "someone-elses", "atlan-upload-file", "outside"):
            os.utime(temp / name, (hours_ago, hours_ago))
        last = self.run_it("prepare", self.items(), TEAM)[0]["upload"]
        self.assertEqual(sorted([new, last, "someone-elses", "atlan-upload-file", "outside", "atlan-upload-link"]), sorted(os.listdir(temp)))
        self.assertTrue((temp / "outside/kept").exists())
        self.assertTrue(self.run_it("send", new, LINK)[0]["ok"])

    def test_without_curl_nothing_stays_behind(self):
        ready, _ = self.run_it("prepare", self.items(), TEAM)
        reply, _ = self.run_it("send", ready["upload"], LINK, PATH=str(self.folder / "project"))
        self.assertIn("curl is missing", reply["error"])
        self.assertEqual([], os.listdir(self.folder / "temp"))

    def test_what_is_refused_before_anything_is_sent(self):
        for count, changes, word in ((3, {"workspace_id": "workspace_other"}, "workspace"), (3, {"source_id": ""}, "source_id"),
                                     (3, {"source_id": "same"}, "same source_id"), (0, {}, "items"), (101, {}, "100")):
            reply, _ = self.run_it("prepare", self.items(count, **changes), TEAM)
            self.assertFalse(reply["ok"])
            self.assertIn(word, reply["error"])

    def test_it_only_sends_to_trident(self):
        ready, _ = self.run_it("prepare", self.items(), TEAM)
        for link in ("https://example.com/file/v1/files/token-uploads/a/b", "/registry/v1/users", LINK + "/../../../x", "//example.com/x"):
            self.assertFalse(self.run_it("send", ready["upload"], link)[0]["ok"], link)
        self.assertFalse((self.folder / "args").exists())
        self.assertFalse(self.run_it("send", "../../project", LINK)[0]["ok"])

    def test_a_link_opens_the_saved_answer(self):
        path = "%2Facme%2Flibrary%2Foutput_01abc%3FsharedFrom%3Dworkspace_01team%26sharedName%3DQ3%2Bchurn%2B%2526%2Bgrowth"
        for company in ("acme", "https://app.atlan.com/acme", "https://app.atlan.com/acme/registry?view=all"):
            reply, _ = self.run_it("link", company, "output_01abc", TEAM, "Q3 churn & growth")
            self.assertEqual({"ok": True, "link": "https://app.atlan.com/?open=" + path}, reply)
        for company, saved in (("https://example.com/acme", "output_01abc"), ("a/../b", "output_01abc"), ("", "output_01abc"), ("acme", "../x")):
            self.assertFalse(self.run_it("link", company, saved, TEAM, "Q3")[0]["ok"], company)

    def test_a_refusal_says_what_to_do_and_keeps_the_file(self):
        ready, _ = self.run_it("prepare", self.items(), TEAM)
        self.answer(401)
        reply, _ = self.run_it("send", ready["upload"], LINK)
        self.assertEqual((False, 401), (reply["ok"], reply["status"]))
        self.assertIn("prepare", reply["error"])
