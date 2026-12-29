"""Starting the reader: with the engine that is pinned, offline, leaving nothing in the plugin, and only for a sign-in that works."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/migrate/scripts'
sys.path.insert(0, str(SCRIPTS))
import board  # noqa: E402
import runtime  # noqa: E402
from packages import run_probe  # noqa: E402
from test_migrate import Case  # noqa: E402

LINK = 'https://app.powerbi.com/groups/0a1b2c3d-0000-4000-8000-000000000001/reports/0a1b2c3d-0000-4000-8000-000000000002'
PROGRAM = """
import json, subprocess, sys
import metrics_agent, metrics_agent_powerbi, sqlglot
from importlib.metadata import version
from importlib.util import find_spec
from metrics_agent import plugs
step = subprocess.run([sys.executable, '-c', 'import metrics_agent; print(metrics_agent.__file__)'],
                      capture_output=True, encoding='utf-8', check=True).stdout.strip()
print(json.dumps({'engine': metrics_agent.__file__, 'version': version('analytics-engine'), 'step': step, 'connectors': [name for name in sorted(plugs.installed()) if plugs.load(name)],
                  'more': [name for name in ('duckdb', 'pbixray', 'azure') if find_spec(name)]}))
"""


class Reading(Case):
    def test_core_is_the_pinned_engine_and_no_more_packages(self):
        done = run_probe(PROGRAM, connectors=('powerbi', 'tableau'), text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        seen = json.loads(done.stdout)
        self.assertEqual(seen['engine'], seen['step'])
        self.assertIn(f'name = "analytics-engine"\nversion = "{seen["version"]}"', (ROOT / 'uv.lock').read_text(encoding='utf-8'))
        self.assertEqual(seen['connectors'], ['files', 'local-files', 'powerbi-fabric', 'tableau-cloud'])
        self.assertEqual(seen['more'], [])

    def test_the_locked_reader_uses_the_engines_dashboard_entry_point(self):
        program = "import json, sys; print(json.dumps({'ok': True, 'read': sys.argv[1:]}))"
        with mock.patch.object(runtime.locked_runtime, 'check_ready', return_value=None), \
                mock.patch.object(runtime.locked_runtime, '_command', return_value=[sys.executable, '-c', program]):
            command = runtime.translate({'tool': 'tableau', 'path': 'report.twb'}, self.folder)
        self.assertEqual(command[-3:], ['-m', 'metrics_agent.dashboard', str(self.folder.with_name(f'{self.folder.name}-request.json'))])
        self.assertFalse(Path(command[-1]).exists())   # it holds the report's address

    def test_missing_packages_come_with_the_exact_command(self):
        for path, group in (('report.twb', 'core'), ('report.pbix', 'pbix')):
            with mock.patch.object(runtime.locked_runtime, 'check_ready', return_value='Some local tools are missing.'), \
                    self.assertRaises(board.Problem) as problem:
                runtime.translate({'tool': 'powerbi', 'path': path}, self.folder)
            self.assertRegex(problem.exception.details['next'], rf"^(python3|uv run .*) '?.*skills.migrate.scripts.prepare\.py'? --check {group}$")

    def test_in_a_sandbox_the_same_command_runs_again_and_no_setup(self):
        with mock.patch.object(runtime.locked_runtime, 'check_ready', return_value=runtime.locked_runtime.SANDBOX_HELP), self.assertRaises(board.Problem) as problem:
            runtime.translate({'tool': 'powerbi', 'path': 'report.pbit'}, self.folder)
        self.assertEqual((str(problem.exception), problem.exception.details), (runtime.locked_runtime.SANDBOX_HELP, {}))

    def test_a_reader_that_breaks_on_a_damaged_package_names_the_repair(self):
        repair = 'A package on this computer is damaged: sqlglot. To repair it, run uv cache clean sqlglot.'
        broken = {'ok': False, 'error': 'The dashboard command could not finish (SyntaxError: invalid syntax (builders.py, line 1)).'}
        for program in ('raise SystemExit(1)', f'print({json.dumps(json.dumps(broken))})'):
            for check, words in (({'side_effect': ValueError(repair)}, 'uv cache clean sqlglot'), ({'return_value': {}}, 'could not finish|stopped without an answer')):
                with mock.patch.object(runtime.locked_runtime, 'check_ready', return_value=None), \
                        mock.patch.object(runtime.locked_runtime, 'inspect_cache', **check), \
                        mock.patch.object(runtime.locked_runtime, '_command', return_value=[sys.executable, '-c', program]), \
                        self.assertRaisesRegex(board.Problem, words):
                    runtime.translate({'tool': 'tableau', 'path': 'report.twb'}, self.folder)

    def test_reading_leaves_nothing_in_the_plugin_or_the_temporary_folder(self):
        files = lambda: {path: path.stat().st_mtime_ns for path in (ROOT / 'skills').rglob('*')}
        before, temporary = files(), self.folder / 'temporary'
        temporary.mkdir()
        with mock.patch.dict(os.environ, {name: str(temporary) for name in ('TMPDIR', 'TEMP', 'TMP')}):
            reply = self.run_it('read', ROOT / 'tests/fixtures/tableau/box-office-pulse.twb', '--dialect', 'sqlite')
        if '--check' in reply.get('next', ''):
            self.skipTest(reply['error'])
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(files(), before)
        self.assertEqual(list(temporary.glob('atlan-*')), [])


class SigningIn(unittest.TestCase):
    """A certificate and a managed identity need packages that are left out on purpose."""

    def refused(self, given, request=None):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, given, clear=True), \
                mock.patch.object(runtime.locked_runtime, 'check_ready', side_effect=board.Problem('the check of the packages')):
            with self.assertRaises(board.Problem) as problem:
                runtime.translate(request or {'link': LINK, 'tool': 'powerbi'}, Path(folder))
        return str(problem.exception)

    def test_what_is_left_out_is_refused_by_name_before_anything_starts(self):
        certificate = {'PBI_TENANT_ID': 't', 'PBI_CLIENT_ID': 'c', 'PBI_CLIENT_CERTIFICATE_PATH': '/c.pem'}
        for given, words in ((certificate, ('certificate (PBI_CLIENT_CERTIFICATE_PATH)', "isn't supported", 'browser', 'file')),
                             ({'PBI_SIGN_IN': 'certificate'}, ('certificate (PBI_SIGN_IN)',)),
                             ({'PBI_SIGN_IN': 'managed-identity'}, ('managed identity (PBI_SIGN_IN)',))):
            for word in words:
                self.assertIn(word, self.refused(given))
        with mock.patch.dict(os.environ, certificate, clear=True), self.assertRaisesRegex(board.Problem, "isn't supported"):
            runtime.ask_power_bi(LINK, ['EVALUATE {1}'], Path('nowhere'))

    def test_a_tableau_link_without_a_token_leads_to_the_download(self):
        """Most people have no token. They get the way that needs none, not the name of a script that failed."""
        link, server = {'link': 'https://10ax.online.tableau.com/#/site/acme/workbooks/12/views', 'tool': 'tableau'}, 'https://10ax.online.tableau.com'
        token = {'TABLEAU_PAT_NAME': 'n', 'TABLEAU_PAT_SECRET': 's'}
        for given in ({}, {'TABLEAU_SERVER_URL': server}, token):
            for word in ('Download', 'Tableau Workbook', 'token'):
                self.assertIn(word, self.refused(given, link))
        for way in (token, {'TABLEAU_UAT': 'x'}, {'TABLEAU_USERNAME': 'n', 'TABLEAU_PASSWORD': 'p'}):
            self.assertIn('the check of the packages', self.refused({'TABLEAU_SERVER_URL': server, **way}, link))

    def test_every_other_way_goes_on(self):
        certificate = {'PBI_CLIENT_CERTIFICATE_PATH': '/c.pem'}
        for given in ({}, {'PBI_SIGN_IN': 'browser', **certificate}, {'PBI_ACCESS_TOKEN': 'x', **certificate},
                      {'PBI_TENANT_ID': 't', 'PBI_CLIENT_ID': 'c', 'PBI_CLIENT_SECRET': 's', **certificate}):
            self.assertIn('the check of the packages', self.refused(given))
        self.assertIn('the check of the packages', self.refused(certificate, {'path': '/report.pbit', 'tool': 'powerbi'}))


class OldPython(unittest.TestCase):
    def test_an_older_python_starts_the_script_again_with_a_supported_one(self):
        old = next((found for name in ('/usr/bin/python3', 'python3.9', 'python3.10') if (found := shutil.which(name)) and subprocess.run(
            [found, '-c', 'import sys; sys.exit(sys.version_info >= (3, 11))']).returncode == 0), None)
        if not old or not shutil.which('uv'):
            self.skipTest('no Python older than 3.11 here')
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([old, str(SCRIPTS / 'prepare.py'), '--plan', 'core'], capture_output=True, encoding='utf-8',
                                  env={**os.environ, 'XDG_CACHE_HOME': folder})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('jsonschema==4.26.0', json.loads(done.stdout)['direct_packages'])


if __name__ == '__main__':
    unittest.main()
