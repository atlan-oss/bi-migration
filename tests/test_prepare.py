"""Preparing asks before the first download. A later plugin update may only refresh what was approved there."""
import contextlib
import importlib.util
import io
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / "skills/migrate/scripts"
SCRIPT = SCRIPTS / "prepare.py"
SPEC = importlib.util.spec_from_file_location("bi_migration_prepare", SCRIPT)
setup = importlib.util.module_from_spec(SPEC)
with mock.patch.object(sys, "path", sys.path.copy()):
    SPEC.loader.exec_module(setup)
    import runtime_check

runtime = setup.locked_runtime
FIND_PYTHON = runtime.installed_python
INFO = {"python": "3.12.1", "platform": "linux", "machine": "x86_64"}
OK = subprocess.CompletedProcess([], 0, json.dumps(INFO), "")
MISS = subprocess.CompletedProcess([], 1, "", "Network connectivity is disabled: private detail")
DOWNLOAD_FAILURE = subprocess.CompletedProcess([], 1, "", "× Failed to download `analytics-engine==1.2.3`\n"
    "  ├─▶ Failed to fetch: `https://synthetic-user:synthetic-password@github.com/example/wheel?private=query-value`\n"
    "  ╰─▶ Read timed out")


class Setup(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(folder)}))
        self.enterContext(mock.patch.object(runtime.shutil, "which", return_value="/existing/uv"))
        self.enterContext(mock.patch.object(runtime, "installed_python", return_value=sys.executable))
        platform.uname()   # the first time, Python 3.11 on Windows asks a command, which would count as one of the plugin's
        self.run_uv = self.enterContext(mock.patch.object(subprocess, "run", return_value=OK))
        self.path = runtime.summary_path()

    def cli(self, *args, code=0):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(setup.main(args), code)
        return json.loads(output.getvalue())

    def commands(self):
        return [call.args[0] for call in self.run_uv.call_args_list]

    def test_profile_names_are_fixed_and_independent_of_project_contents(self):
        self.assertEqual(setup.features(["core"]), [])
        self.assertEqual(setup.features(["core", "pbix", "pbix"]), ["pbix"])
        self.assertEqual(set(runtime_check.IMPORTS), runtime.EXTRAS | {"core"})
        for args in ([], ["--app", "core"], ["--apply"], ["--apply", "--with"],
                     ["--apply", "powerbi"], ["--plan", "snowflake"], ["--plan", "core", "--apply", "pbix"],
                     ["--status", "--apply", "core"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                setup.main(args)
        self.run_uv.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_core_is_a_small_offline_check(self):
        result = self.cli("--check", "core")
        self.assertEqual((result["status"], result["tools_for"]), ("ready", [runtime.CORE]))
        self.assertEqual(self.commands(), [runtime._command([]) + [str(SCRIPTS / "runtime_check.py"), "--verify"]])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["features"], [])

    def test_cached_selection_recovers_stale_status_without_downloading(self):
        self.cli("--apply", "pbix")
        self.run_uv.reset_mock()
        with mock.patch.object(runtime, "fingerprint", return_value="updated"):
            self.assertEqual(self.cli("--status", code=2)["status"], "stale")
            self.assertEqual(self.cli("--check", "core")["status"], "ready")
            status = self.cli("--status")
            self.assertTrue(status["recorded"])
            self.assertEqual(status["tools_for"], [runtime.CORE], "pbix was not checked again")
            self.assertEqual(len(self.commands()), 2)
            self.assertTrue(all("--offline" in cmd for cmd in self.commands()))

    def test_check_only_previews_a_download_on_a_cache_miss(self):
        self.run_uv.return_value = MISS
        result = self.cli("--check", "core", "pbix")
        self.assertEqual(result, self.cli("--plan", "pbix"))
        self.run_uv.assert_called_once()
        self.assertIn("--offline", self.commands()[0])
        self.assertEqual(self.commands()[0][-2:], ["--verify", "pbix"])
        self.assertFalse(self.path.exists())

    def test_check_is_scoped_to_this_task_even_with_a_saved_selection(self):
        self.cli("--apply", "pbix")
        before = self.path.read_bytes()
        self.run_uv.reset_mock()
        self.assertEqual(self.cli("--check", "core")["status"], "ready")
        self.assertNotIn("--extra", self.commands()[0])
        self.run_uv.return_value = MISS
        self.assertEqual(self.cli("--check", "core")["tools_for"], [runtime.CORE])
        self.assertNotIn("--extra", self.commands()[1])
        self.assertTrue(all("--offline" in cmd for cmd in self.commands()))
        self.assertEqual(before, self.path.read_bytes())

    def test_check_does_not_offer_downloads_for_other_errors(self):
        self.run_uv.return_value = subprocess.CompletedProcess([], 1, "pbix", "")
        self.assertIn("Power BI files", self.cli("--check", "pbix", code=2)["reason"])
        self.run_uv.return_value = subprocess.CompletedProcess([], 1, "core", "")
        self.assertIn(runtime.CORE, self.cli("--check", "core", code=2)["reason"])
        self.assertTrue(all("--offline" in cmd for cmd in self.commands()))
        self.assertFalse(self.path.exists())

    def test_preview_names_direct_pins_and_never_launches_a_project(self):
        result = self.cli("--plan", "pbix")
        self.assertEqual(result["source"], runtime.package_sources())
        self.assertTrue(result["source"].startswith("PyPI"))
        self.assertEqual(result["tools_for"], [runtime.CORE, "Power BI files (.pbix)"])
        manifest = tomllib.loads((PLUGIN / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        expected = manifest["dependencies"] + manifest["optional-dependencies"]["pbix"]
        self.assertEqual(result["direct_packages"], expected)
        self.assertLessEqual({pin.lower() for pin in expected if " @ " not in pin}, set(result["packages"]))
        core = self.cli("--plan", "core")["packages"]
        self.assertEqual((len(core), len(result["packages"])), (9, 21))
        self.assertLess(set(core), set(result["packages"]))
        self.assertNotIn("duckdb", json.dumps(result), "only a DuckDB file needs it")
        self.run_uv.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_the_preview_says_about_how_much_this_computer_downloads(self):
        packages = {groups: setup.locked(groups) for groups in ((), ("pbix",))}
        for group in packages.values():
            engine = next(each for each in group if each["name"] == "analytics-engine")
            engine["wheels"][0]["size"] = 1497130
        self.enterContext(mock.patch.object(setup, "locked", side_effect=lambda groups: packages[tuple(groups)]))
        size = lambda name: self.cli("--plan", name)["download_size"]
        linux_pbix = 40 if sys.version_info[1] == 13 else 45
        for system, machine, core, pbix in (("darwin", "arm64", 4, 35), ("linux", "x86_64", 4, linux_pbix), ("win32", "AMD64", 3, 30)):
            with self.subTest(system), mock.patch.object(sys, "platform", system), \
                    mock.patch.object(setup.platform, "machine", return_value=machine):
                self.assertEqual((size("core"), size("pbix")), (f"about {core} MB", f"about {pbix} MB"))

    def test_the_size_counts_one_file_for_each_package_and_only_those_that_fit(self):
        wheel = lambda name, size: {"url": f"https://example.com/{name}.whl", "size": size}
        python = f"cp3{sys.version_info[1]}"
        packages = [{"name": "plain", "wheels": [wheel("plain-1-py3-none-any", 1_200_000)]},
                    {"name": "built", "wheels": [wheel(f"built-1-{python}-{python}-manylinux_2_28_x86_64", 3_000_000),
                                                 wheel(f"built-1-{python}-{python}-musllinux_1_2_x86_64", 2_000_000),
                                                 wheel(f"built-1-{python}-{python}-manylinux_2_28_aarch64", 80_000_000),
                                                 wheel("built-1-cp39-cp39-manylinux_2_28_x86_64", 80_000_000),
                                                 wheel(f"built-1-{python}-{python}-win_amd64", 80_000_000)]},
                    {"name": "elsewhere", "wheels": [wheel("elsewhere-1-py3-none-win_amd64", 80_000_000)]}]
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(setup.platform, "machine", return_value="x86_64"):
            self.assertEqual(setup.download_size(packages), "about 5 MB")

    def test_apply_only_primes_named_groups_then_verifies_with_the_network_disabled(self):
        result = self.cli("--apply", "pbix")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["tools_for"], [runtime.CORE, "Power BI files (.pbix)"])
        online, offline = self.commands()
        probe = str(SCRIPTS / "runtime_check.py")
        self.assertEqual(online, [arg for arg in runtime._command(["pbix"])
                                  if arg != "--offline"] + [probe, "--prime"])
        self.assertEqual(offline, runtime._command(["pbix"])
                         + [probe, "--verify", "pbix"])
        for flag in ("--frozen", "--no-dev", "--isolated", "--no-build", "--no-config", "--no-python-downloads"):
            self.assertIn(flag, online)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {
            "features": ["pbix"], "fingerprint": runtime.fingerprint(),
            "approved": {"features": ["pbix"], "sources": ["GitHub", "PyPI"]}, **INFO})
        with self.assertRaises(ValueError):
            runtime.command(SCRIPT, ["--apply", "pbix"])

    def test_downloads_allow_slow_reads_and_respect_the_persons_timeout(self):
        for env, expected in (({}, "300"), ({"UV_HTTP_TIMEOUT": "420"}, "420")):
            with self.subTest(env=env), mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.path.parents[2]), **env}, clear=True):
                self.run_uv.reset_mock()
                self.cli("--apply", "pbix")
                online = self.run_uv.call_args_list[0].kwargs
                self.assertEqual(expected, online["env"]["UV_HTTP_TIMEOUT"])
                self.assertIsNone(online.get("timeout"))

    def test_a_failed_download_names_only_the_package_and_host(self):
        self.run_uv.return_value = DOWNLOAD_FAILURE
        without_uv = {name: value for name, value in os.environ.items() if not name.startswith("UV_")}   # the rest stays: Windows finds the home folder in it
        with mock.patch.dict(os.environ, without_uv, clear=True):
            reason = self.cli("--apply", "pbix", code=2)["reason"]
        self.assertIn("analytics-engine from github.com", reason)
        self.assertIn("Try again", reason)
        self.assertIn("check that github.com can be reached", reason)
        self.assertNotRegex(reason, r"https?://|synthetic-|query-value|/example/wheel")

    def test_a_yes_to_core_never_downloads_or_forgets_the_rest(self):
        self.cli("--apply", "pbix")
        self.cli("--apply", "core")
        self.assertNotIn("--extra", self.commands()[2])
        self.assertNotIn("--extra", self.commands()[3])
        before = self.path.read_bytes()
        result = self.cli("--status")
        self.assertIn("--offline", self.commands()[-1])
        self.assertEqual(result["tools_for"], [runtime.CORE, "Power BI files (.pbix)"])
        self.assertEqual(before, self.path.read_bytes())

    def test_missing_or_stale_summary_cannot_select_online_packages(self):
        self.assertFalse(self.cli("--status")["recorded"])
        self.assertFalse(self.path.exists())
        self.assertIn("--offline", self.commands()[0])
        self.cli("--apply", "pbix")
        self.run_uv.reset_mock()
        with mock.patch.object(runtime, "fingerprint", return_value="updated"):
            stale = self.cli("--status", code=2)
            self.assertEqual(stale["status"], "stale")
            self.assertIn("Packages changed", stale["reason"])
            self.run_uv.assert_not_called()
            self.cli("--apply", "core")
            self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["features"], [])
        for invalid in ("[", '{"features":["--with"]}', '{"features":[{}]}'):
            self.path.write_text(invalid, encoding="utf-8")
            self.assertFalse(self.cli("--status")["recorded"])
            self.assertIn("--offline", self.commands()[-1])
            self.assertNotIn("--extra", self.commands()[-1])

    def test_cache_eviction_and_a_failed_repair_do_not_destroy_the_last_summary(self):
        self.cli("--apply", "pbix")
        before = self.path.read_bytes()
        self.run_uv.return_value = MISS
        missing = self.cli("--status", code=2)
        self.assertIn("Prepare them", missing["reason"])
        self.assertIn("pbix", missing["reason"])
        self.assertIn("--offline", self.commands()[-1])
        failed = self.cli("--apply", "pbix", code=2)
        self.assertIn("PyPI", failed["reason"])
        self.assertNotIn("private", str(failed))
        self.assertEqual(before, self.path.read_bytes())

    def test_success_requires_a_second_isolated_launch_and_working_system_libraries(self):
        for failure, expected in ((MISS, "cache"), (subprocess.CompletedProcess([], 1, "pbix\n", ""), "could not load")):
            with self.subTest(expected=expected):
                self.run_uv.side_effect = [OK, failure]
                failed = self.cli("--apply", "pbix", code=2)
                self.assertIn(expected, failed["reason"])
                self.assertFalse(self.path.exists())

    def test_integrity_failure_is_not_a_network_retry(self):
        self.run_uv.return_value = subprocess.CompletedProcess([], 1, "", "Failed to download: hash mismatch, private detail")
        result = self.cli("--apply", "core", code=2)
        self.assertIn("locked hash", result["reason"])
        self.assertNotIn("private", result["reason"])
        self.assertFalse(self.path.exists())
        self.run_uv.assert_called_once()

    def test_missing_uv_stops_before_any_download(self):
        with mock.patch.object(runtime.shutil, "which", return_value=None):
            self.assertIn("uv on PATH", self.cli("--apply", "core", code=2)["reason"])
        self.assertFalse(self.path.exists())
        self.run_uv.assert_not_called()

    def test_missing_python_plans_without_downloading_or_recording_readiness(self):
        self.run_uv.return_value = subprocess.CompletedProcess([], 1, b"", b"error: No interpreter found")
        with mock.patch.object(runtime, "installed_python", FIND_PYTHON):
            result = self.cli("--check", "core")
            self.assertEqual(result, self.cli("--plan", "core"))
            self.assertNotEqual(self.cli("--status", code=2)["status"], "ready")
        self.assertEqual(result["status"], "plan")
        self.assertEqual(result["python_download"], "Python 3.13.5, from the builds uv uses, on GitHub, checked against uv's list of checksums; about 17 to 30 MB")
        self.assertFalse(self.path.exists())
        self.assertEqual(len(self.commands()), 3)
        for cmd in self.commands():
            self.assertEqual(cmd[1:3], ["python", "find"])
            self.assertIn("--no-python-downloads", cmd)
            self.assertIn("--offline", cmd)

    def test_apply_never_downloads_python_and_says_it_comes_first(self):
        self.run_uv.return_value = subprocess.CompletedProcess([], 1, b"", b"error: No interpreter found")
        with mock.patch.object(runtime, "installed_python", FIND_PYTHON):
            result = self.cli("--apply", "core", code=2)
        self.assertIn("Install Python 3.13 with uv first", result["reason"])
        self.assertEqual([cmd[1:3] for cmd in self.commands()], [["python", "find"]])
        self.assertFalse(self.path.exists())

    def test_package_sources_are_named_from_the_lock_without_credentials(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "uv.lock").write_text(
            '[[package]]\nname = "a"\nsource = { registry = "https://pypi.org/simple" }\n'
            '[[package]]\nname = "b"\nsource = { registry = "https://user:secret@mirror.example:8443/simple/" }\n'
            '[[package]]\nname = "plugin"\nsource = { virtual = "." }\n', encoding="utf-8")
        with mock.patch.object(runtime, "ROOT", folder):
            self.assertEqual(runtime.package_sources(), "PyPI and mirror.example:8443")
        (folder / "uv.lock").write_text(
            '[[package]]\nname = "b"\nsource = { registry = "https://mirror.example/simple/" }\n', encoding="utf-8")
        (folder / "pyproject.toml").write_bytes((PLUGIN / "pyproject.toml").read_bytes())
        self.run_uv.return_value = MISS
        with mock.patch.object(runtime, "ROOT", folder):
            reason = self.cli("--apply", "core", code=2)["reason"]
        self.assertIn("mirror.example", reason)
        self.assertNotIn("PyPI", reason)


class Update(unittest.TestCase):
    """What the first tool launches do once a plugin update has changed the pinned packages."""

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(folder)}))
        self.enterContext(mock.patch.object(runtime.shutil, "which", return_value="/existing/uv"))
        self.enterContext(mock.patch.object(runtime, "installed_python", return_value=sys.executable))
        self.pins = self.enterContext(mock.patch.object(runtime, "fingerprint", return_value="first"))
        self.run_uv = self.enterContext(mock.patch.object(subprocess, "run", side_effect=self.uv))
        self.enterContext(mock.patch.object(runtime, "_refresh_tried", set()))
        self.path, self.cached, self.calls, self.online = runtime.summary_path(), set(), [], OK
        self.keeps = True
        # The switch for it is off in this plugin. The code is shared, so it is tried with the switch on.
        self.enterContext(mock.patch.object(runtime.words, "REFRESH_NOTICE", "Preparing the tools, from {sources}."))

    def uv(self, argv, **_):
        """Stand in for uv and its package cache: a wheel is there only once it was fetched for these pins."""
        needs = {(self.pins(), name) for name in ["core", *(argv[i + 1] for i, arg in enumerate(argv) if arg == "--extra")]}
        self.calls.append("offline" if "--offline" in argv else sorted(name for _, name in needs))
        if "--offline" in argv:
            return OK if needs <= self.cached else MISS
        if self.online is OK and self.keeps:
            self.cached |= needs
        return self.online

    def setup(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            setup.main(args)
        return json.loads(output.getvalue())

    def update(self):
        self.pins.return_value = "second"
        self.calls.clear()

    def launch(self, *features):
        with contextlib.redirect_stderr(io.StringIO()) as said:
            problem = runtime.check_ready(features)
        return problem, said.getvalue()

    def downloads(self):
        return [call for call in self.calls if call != "offline"]

    def test_this_plugin_fetches_no_new_version_without_a_new_yes(self):
        with mock.patch.object(runtime.words, "REFRESH_NOTICE", ""):
            self.setup("--apply", "pbix")
            self.update()
            self.assertIn("Prepare them", self.launch("pbix")[0])
            plan = self.setup("--check", "pbix")
            self.assertEqual((plan["status"], plan.get("update_approved")), ("plan", None))
            self.assertIn("Packages changed", self.setup("--status")["reason"])
            self.assertEqual(self.downloads(), [])
            self.setup("--apply", "pbix")
            self.assertEqual(self.launch("pbix"), (None, ""))
            self.assertEqual(self.downloads(), [["core", "pbix"]])
        self.assertIn('REFRESH_NOTICE = STALE_APPROVED = ""', (SCRIPTS / "package_words.py").read_text(encoding="utf-8"))

    def test_the_first_use_of_an_approved_tool_fetches_its_new_version_once(self):
        self.setup("--apply", "pbix")
        self.update()
        problem, said = self.launch()
        self.assertIsNone(problem)
        self.assertIn("PyPI", said)
        self.assertEqual(self.downloads(), [["core"]])
        self.assertEqual(self.launch(), (None, ""))
        self.assertEqual(self.launch("pbix")[0], None)
        self.assertEqual(self.downloads(), [["core"], ["core", "pbix"]])
        self.calls.clear()
        self.assertEqual(self.launch("pbix"), (None, ""))
        self.assertEqual(self.calls, ["offline"])

    def test_a_script_launch_fetches_first_and_itself_stays_offline(self):
        self.setup("--apply", "pbix")
        self.update()
        with contextlib.redirect_stderr(io.StringIO()):
            argv = runtime.command(SCRIPTS / "power_bi_numbers.py", ["request.json"], ["pbix"])
        self.assertEqual(self.downloads(), [["core", "pbix"]])
        self.assertIn("--offline", argv)

    def test_a_tool_that_was_only_checked_is_never_fetched(self):
        self.setup("--apply", "core")
        self.cached |= {("first", name) for name in ("core", "pbix")}
        self.assertEqual(self.setup("--check", "pbix")["status"], "ready")
        self.update()
        self.assertIn("Prepare them", self.launch("pbix")[0])
        self.assertEqual(self.downloads(), [])
        self.assertIsNone(self.launch()[0])
        self.assertEqual(self.downloads(), [["core"]])

    def test_a_new_package_source_needs_a_new_yes(self):
        self.setup("--apply", "pbix")
        self.update()
        with mock.patch.object(runtime, "source_names", return_value={"PyPI", "mirror.example"}):
            self.assertIn("Prepare them", self.launch("pbix")[0])
            self.assertEqual(self.downloads(), [])
            self.setup("--apply", "core")   # A yes to the new source for one tool does not cover the others.
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["approved"], {"features": [], "sources": ["PyPI", "mirror.example"]})

    def test_a_cached_version_is_used_without_contacting_a_source(self):
        self.setup("--apply", "pbix")
        self.update()
        self.cached |= {("second", "core"), ("second", "pbix")}
        self.online = MISS
        self.assertEqual(self.launch("pbix"), (None, ""))
        self.assertEqual(self.downloads(), [])

    def test_a_failed_download_is_tried_once_per_launch_and_again_later(self):
        self.setup("--apply", "pbix")
        before = self.path.read_bytes()
        self.update()
        self.online = DOWNLOAD_FAILURE
        self.run_uv.reset_mock()
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.path.parents[2])}, clear=True):
            self.assertIn("analytics-engine from github.com", self.launch("pbix")[0])
            self.assertIn("Prepare them", self.launch("pbix")[0])
        self.assertEqual(len(self.downloads()), 1)
        [online] = [call.kwargs for call in self.run_uv.call_args_list if "--offline" not in call.args[0]]
        self.assertEqual("300", online["env"]["UV_HTTP_TIMEOUT"])
        self.assertIsNone(online.get("timeout"))
        self.assertEqual(self.path.read_bytes(), before)
        self.online = OK
        with mock.patch.object(runtime, "_refresh_tried", set()):   # The next command is a new process.
            self.assertIsNone(self.launch("pbix")[0])

    def test_a_download_that_uv_does_not_keep_is_not_recorded(self):
        self.setup("--apply", "pbix")
        before = self.path.read_bytes()
        self.update()
        self.keeps = False
        self.assertIn("Prepare them", self.launch("pbix")[0])
        self.assertEqual(self.downloads(), [["core", "pbix"]])
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_wrong_hash_stops_the_launch_with_its_own_message(self):
        self.setup("--apply", "pbix")
        self.update()
        self.online = subprocess.CompletedProcess([], 1, "", "hash mismatch, private detail")
        self.assertIn("locked hash", self.launch("pbix")[0])
        with mock.patch.object(runtime, "_refresh_tried", set()), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(ValueError, "locked hash"):
            runtime.command(SCRIPTS / "power_bi_numbers.py", ["request.json"], ["pbix"])

    def test_a_damaged_or_older_record_approves_nothing(self):
        good = {"features": ["pbix"], "fingerprint": "first",
                "approved": {"features": ["pbix"], "sources": ["PyPI", "GitHub"]}, **INFO}
        for change in ({"approved": None}, {"approved": 7}, {"approved": {"features": ["pbix"]}},
                       {"approved": {"features": ["--with"], "sources": ["PyPI", "GitHub"]}},
                       {"approved": {"features": ["pbix"], "sources": 7}},
                       {"approved": {"features": {"pbix": False}, "sources": ["PyPI", "GitHub"]}},
                       {"approved": {"features": ["pbix"], "sources": {"PyPI": False, "GitHub": False}}},
                       {"features": {"pbix": False}}, {"fingerprint": None}, {"features": 7}):
            with self.subTest(change=change):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps({**good, **change}), encoding="utf-8")
                self.pins.return_value = "second"
                self.calls.clear()
                self.assertIn("Prepare them", self.launch("pbix")[0])
                self.assertEqual(self.setup("--check", "pbix")["status"], "plan")
                self.assertEqual(self.downloads(), [])

    def test_a_setup_saved_during_the_download_is_kept(self):
        self.setup("--apply", "pbix")
        self.update()

        def save_meanwhile(argv, **kwargs):
            result = self.uv(argv, **kwargs)
            if "--offline" not in argv:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                saved["approved"]["sources"] = ["PyPI", "mirror.example"]
                self.path.write_text(json.dumps(saved), encoding="utf-8")
            return result

        with mock.patch.object(subprocess, "run", side_effect=save_meanwhile):
            self.assertIsNone(self.launch("pbix")[0])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["approved"]["sources"], ["PyPI", "mirror.example"])

    def test_two_setups_at_once_keep_both_approvals(self):
        def finish_another_setup(argv, **kwargs):
            result = self.uv(argv, **kwargs)
            if "--offline" not in argv:
                with mock.patch.object(subprocess, "run", side_effect=self.uv):
                    self.setup("--apply", "pbix")
            return result

        with mock.patch.object(subprocess, "run", side_effect=finish_another_setup):
            self.setup("--apply", "core")
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["approved"]["features"], ["pbix"])

    def test_a_record_that_cannot_be_written_leaves_nothing_behind(self):
        self.setup("--apply", "pbix")
        self.update()
        with mock.patch.object(os, "replace", side_effect=PermissionError) as replace:
            self.assertIsNone(self.launch("pbix")[0])
            replace.assert_called_once()
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_the_sources_include_the_hosts_the_files_come_from(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "uv.lock").write_text(
            '[[package]]\nname = "a"\nsource = { registry = "https://pypi.org/simple" }\n'
            'wheels = [\n    { url = "https://user:secret@files.mirror.example/a.whl", hash = "sha256:0" },\n'
            "    { url = 'https://other.example/a.whl' },\n]\n", encoding="utf-8")
        with mock.patch.object(runtime, "ROOT", folder):
            self.assertEqual(runtime.source_names(), {"PyPI", "files.mirror.example", "other.example"})
        self.assertEqual(runtime.source_names(), {"PyPI", "GitHub"})


class ImportCheck(unittest.TestCase):
    def test_import_checks_never_expose_native_module_errors(self):
        def load(module):
            if module == "pbixray":
                raise ImportError("private path: native library not found")

        with mock.patch.object(runtime_check.importlib, "import_module", side_effect=load), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(runtime_check.main(["pbix"], verify=True), 1)
        self.assertEqual(output.getvalue(), "pbix\n")
