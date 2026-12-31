"""The Python project shipped with the plugin, and how its tools are launched, without contacting a registry."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
import unittest
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / 'skills/migrate/scripts'
sys.path.insert(0, str(SCRIPTS))
import locked_runtime
import packages


def the_engine(packages):
    return next(package for package in packages if package['name'] == 'analytics-engine')


class AnalyticsLock(unittest.TestCase):
    def setUp(self):
        self.manifest = tomllib.loads((PLUGIN / 'pyproject.toml').read_text(encoding='utf-8'))
        self.packages = tomllib.loads((PLUGIN / 'uv.lock').read_text(encoding='utf-8'))['package']
        self.engine = f'analytics-engine @ {the_engine(self.packages)["source"]["url"]}'

    def test_one_plain_project_and_one_lock(self):
        self.assertEqual(list(PLUGIN.rglob('pyproject.toml')), [PLUGIN / 'pyproject.toml'])
        self.assertEqual(list(PLUGIN.rglob('*.lock')), [PLUGIN / 'uv.lock'])
        self.assertEqual(set(self.manifest), {'project', 'dependency-groups'})
        project = self.manifest['project']
        self.assertNotIn('dynamic', project)
        self.assertEqual(project['requires-python'], '>=3.11,<3.14')
        for name in ('.venv', '.python-version', 'setup.py', 'uv.toml', 'requirements.txt', 'Dockerfile'):
            self.assertEqual(list(PLUGIN.rglob(name)), [])
        self.assertEqual([p['name'] for p in self.packages if p['source'] == {'virtual': '.'}], [project['name']])

    def test_only_locked_and_explicit_features(self):
        project = self.manifest['project']
        extras = project['optional-dependencies']
        self.assertEqual(set(extras), locked_runtime.EXTRAS)
        self.assertEqual({dep.split('==')[0].lower() for dep in project['dependencies']},
                         {'jsonschema', 'pyyaml', 'sqlglot', self.engine})
        self.assertEqual(self.manifest['dependency-groups'], {'dev': ['duckdb==1.5.6']}, 'for the tests only')
        root, = [p for p in self.packages if p['source'] == {'virtual': '.'}]
        locked = {None: root['dependencies'], **root['optional-dependencies']}
        for extra, dependencies in [(None, project['dependencies']), *extras.items()]:
            # A frozen install reads the lock's own list for the group: one missing there never reaches a user.
            self.assertEqual({d['name'] for d in locked[extra]},
                             {d.split(' @ ')[0].split('==')[0].lower() for d in dependencies}, extra)
        pins = {(p['name'], p['version']) for p in self.packages}
        for dependencies in [project['dependencies'], *extras.values()]:
            for dependency in set(dependencies) - {self.engine}:
                self.assertIn(tuple(dependency.lower().split('==')), pins)

    def test_the_engine_is_a_release_of_analytics_agent(self):
        engine = the_engine(self.packages)
        address = (f'https://github.com/atlan-oss/analytics-agent/releases/download/engine-v{engine["version"]}/analytics_engine-{engine["version"]}-py3-none-any.whl')
        self.assertEqual((engine['source'], [item['url'] for item in engine['wheels']]), ({'url': address}, [address]))
        self.assertRegex(engine['wheels'][0]['hash'], r'^sha256:[0-9a-f]{64}$')

    def test_the_first_engine_pin_matches_its_wheel(self):
        engine = the_engine(self.packages)
        if json.loads((PLUGIN / 'plugin.json').read_text(encoding='utf-8'))['version'] == '1.0.0':
            self.assertEqual((engine['version'], engine['wheels'][0]['hash'], engine['wheels'][0].get('size')),
                             ('1.0.0', 'sha256:b3e9026468af7ae5265308ee5ac72432425ae95b6a45118a5b370850d91ecaa3', 1622023))

    def test_missing_packages_fail_in_ci(self):
        with mock.patch.object(locked_runtime, 'preflight', return_value='Packages unavailable.'), mock.patch.dict(os.environ, {'CI': 'true'}):
            with self.assertRaisesRegex(RuntimeError, 'Packages unavailable'):
                packages.run([])

    def test_every_other_distribution_has_pypi_wheels_with_hashes(self):
        for package in self.packages:
            if package['source'] == {'virtual': '.'} or package['name'] == 'analytics-engine':
                continue
            name = package['name']
            self.assertNotIn(name, {'pip', 'setuptools', 'hatchling', 'wheel'})
            self.assertEqual(package['source'], {'registry': 'https://pypi.org/simple'})
            self.assertTrue(package['wheels'], name)
            for item in package['wheels']:
                self.assertRegex(item['url'], r'^https://files\.pythonhosted\.org/packages/.*\.whl$')
                self.assertRegex(item['hash'], r'^sha256:[0-9a-f]{64}$')
        self.assertEqual(locked_runtime.package_sources(), 'PyPI and GitHub')

    def test_no_other_installers_or_examples_in_shipped_files(self):
        installer = re.compile(
            r"\b(?:uvx|npx)\b|\b(?:pip3?|npm|pnpm|yarn|brew)\s+"
            r"(?:-{1,2}[\w-]+(?:=\S+)?\s+)*(?:install|sync|add|i|config)\b"
            r"|\buv\s+(?:sync|add|tool\s+(?:run|install)|python\s+install)\b"
            r"|\b(?:curl|wget)\b[^\n|]*\|\s*(?:sh|bash|python3?)\b"
            r"|\b(?:claude|codex)\s+plugin\s+(?:install|add)\b|^# /// script", re.I | re.M)
        for path in (PLUGIN / 'skills').rglob('*'):
            if not path.is_file() or '__pycache__' in path.parts or path.suffix in {'.pyc', '.pyo'}:
                continue
            if path.name.startswith('.env'):
                continue
            try:
                source = path.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                continue
            source = re.sub(r"""["']\s*,\s*["']""", " ", source)
            self.assertIsNone(installer.search(source), path)
            if re.search(r'\buv\s+run\b', source):
                self.assertEqual(path, SCRIPTS / 'locked_runtime.py')


@mock.patch.object(locked_runtime.shutil, 'which', return_value='/usr/bin/uv')
class Launcher(unittest.TestCase):
    def setUp(self):
        # The developer's own setup must not decide whether a launch checks for updates.
        self.enterContext(mock.patch.object(locked_runtime, 'read_summary', return_value={}))

    def test_project_isolated_from_the_working_directory(self, _):
        script = SCRIPTS / 'power_bi_numbers.py'
        args = locked_runtime.command(script, ['request.json'], ['pbix', 'pbix'])
        self.assertEqual(args, ['uv', 'run', '--directory', str(PLUGIN), '--project', str(PLUGIN),
                                '--frozen', '--isolated', '--no-dev', '--no-build', '--no-config',
                                '--no-python-downloads', '--offline', '--extra', 'pbix', str(script), 'request.json'])
        with mock.patch.dict(os.environ, {'PYTHONPATH': 'elsewhere', 'VIRTUAL_ENV': 'outside'}):
            env = locked_runtime.environment(['tableau', 'powerbi'])
            self.assertNotIn('PYTHONPATH', env)
            self.assertEqual(env['METRICS_AGENT_FEATURES'], 'powerbi,tableau')
            self.assertNotIn('VIRTUAL_ENV', env)

    def test_runtime_checks_use_the_bundled_probe_offline(self, _):
        info = json.dumps({'python': '3.12.1', 'platform': 'darwin', 'machine': 'arm64'})
        with mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=info)) as call:
            self.assertIsNone(locked_runtime.check_ready(['pbix', 'pbix']))
        call.assert_called_once()
        args = call.call_args.args[0]
        self.assertIn('--offline', args)
        self.assertIn('--frozen', args)
        self.assertIn('--no-python-downloads', args)
        self.assertNotIn('-c', args)
        self.assertEqual([args[i + 1] for i, flag in enumerate(args) if flag == '--extra'], ['pbix'])
        self.assertEqual(args[-2:], [str(SCRIPTS / 'runtime_check.py'), 'pbix'])

    def test_cache_miss_requests_only_the_selected_packages_without_an_online_retry(self, _):
        failed = subprocess.CompletedProcess([], 1, stderr='Network connectivity is disabled: private index')
        for features, selection in (([], 'local tools'), (['pbix'], 'Power BI files')):
            with self.subTest(features=features), mock.patch.object(subprocess, 'run', return_value=failed) as call:
                reason = locked_runtime.check_ready(features)
                call.assert_called_once()
                self.assertIn('--offline', call.call_args.args[0])
                self.assertIn(selection, reason)
                self.assertIn('Prepare them, then resume', reason)
                self.assertNotIn('private index', reason)

    def test_probe_must_supply_a_valid_interpreter_summary(self, _):
        for output in ('', '{}', '{"python":"3.12.1","platform":"darwin"}', 'private diagnostic'):
            result = subprocess.CompletedProcess([], 0, stdout=output)
            with self.subTest(output=output), mock.patch.object(subprocess, 'run', return_value=result):
                self.assertEqual(locked_runtime.check_ready([]), locked_runtime.failure())

    def test_refuse_unexpected_scripts_and_features(self, _):
        with self.assertRaisesRegex(ValueError, 'bundled'):
            locked_runtime.command(Path(__file__), [])
        with self.assertRaisesRegex(ValueError, 'bundled'):
            locked_runtime.command(SCRIPTS / 'prepare.py', ['--apply', 'pbix'])
        with self.assertRaisesRegex(ValueError, 'feature'):
            locked_runtime.command(SCRIPTS / 'power_bi_numbers.py', [], ['--with'])

    NO_WRITE = 'error: failed to open file `/private-detail/uv/sdists-v9/.git`: {} (os error 1)'
    NO_NETWORK = ("thread 'main2' panicked at /private-detail/system-configuration-0.6.1/src/dynamic_store.rs:154:1:\nAttempted to create a NULL object.\n\n"
                  "thread 'main' panicked at /private-detail/uv/crates/uv/src/lib.rs:2409:10:\nTokio executor failed, was there a panic?: Any { .. }")

    def said(self, stderr, env=None, *, setup=False):
        plain = {key: value for key, value in os.environ.items() if not key.startswith('CODEX_SANDBOX')}
        done = subprocess.CompletedProcess([], 2, stdout='', stderr=stderr)
        with mock.patch.dict(os.environ, {**plain, **(env or {})}, clear=True), mock.patch.object(subprocess, 'run', return_value=done):
            if not setup:
                return locked_runtime.check_ready([])
            with self.assertRaises(ValueError) as refused:
                locked_runtime.prepare([])
            return str(refused.exception)

    def test_a_sandbox_is_named_and_nobody_is_sent_around_it(self, _):
        """What uv says in Codex's own sandbox on a Mac, without its folder and without the network."""
        inside = {'CODEX_SANDBOX_NETWORK_DISABLED': '1'}
        for stderr, env in ((self.NO_WRITE.format('Operation not permitted'), None), (self.NO_NETWORK, None), (self.NO_WRITE.format('Permission denied'), inside),
                            (self.NO_WRITE.format('Read-only file system'), inside), ("thread 'main' panicked at uv/src/lib.rs:1:1:\nTokio executor failed", {'CODEX_SANDBOX': 'seatbelt'})):
            for setup in (False, True):
                with self.subTest(stderr=stderr[-60:], setup=setup):
                    said = self.said(stderr, env, setup=setup)
                    self.assertEqual(said, locked_runtime.SANDBOX_HELP)
        for word in ('sandbox', 'not in the project', 'Nothing is broken'):
            self.assertIn(word, locked_runtime.SANDBOX_HELP)
        for word in ('Update uv', 'Prepare', 'turn off', 'outside', 'Ask', 'private-detail'):
            self.assertNotIn(word, locked_runtime.SANDBOX_HELP)

    def test_a_download_that_a_sandbox_blocks_is_no_missing_network(self, _):
        failed = 'error: Failed to download a wheel: dns error: private-detail'
        self.assertEqual(self.said(failed, {'CODEX_SANDBOX_NETWORK_DISABLED': '1'}, setup=True), locked_runtime.SANDBOX_HELP)
        self.assertIn('Try again. If it fails again, check', self.said(failed, setup=True))
        self.assertIn('Some local tools are missing', self.said(failed, {'CODEX_SANDBOX_NETWORK_DISABLED': '1'}), 'without a download, only the packages can be missing')

    def test_outside_a_sandbox_the_old_advice_stays_where_it_is_true(self, _):
        self.assertIn('Update uv', self.said("thread 'main' panicked at uv/src/lib.rs:1:1:\nTokio executor failed"))
        said = self.said(self.NO_WRITE.format('Permission denied'))
        self.assertIn('who owns', said)
        self.assertNotIn('private-detail', said)

    def test_known_uv_failures_are_named_without_their_raw_output(self, _):
        private = 'synthetic-private-detail'
        for code, diagnostic, reason in (
                (101, "thread 'main' panicked at uv/src/lib.rs:2409:10:\nTokio executor failed", 'uv crashed'),
                (1, "Network connectivity is disabled, but the requested data wasn't found in the cache", 'Prepare them,'),
                (1, 'Failed to download a wheel: dns error: failed to lookup address information', 'Prepare them,'),
                (1, 'The package has no wheels with a matching Python ABI tag', 'no compatible wheel'),
                (2, "Distribution can't be installed because it is marked as `--no-build` but has no binary distribution",
                 'no compatible wheel')):
            done = subprocess.CompletedProcess([], code, stdout=private, stderr=f'{diagnostic} {private}')
            with self.subTest(diagnostic=diagnostic), mock.patch.object(subprocess, 'run', return_value=done):
                said = locked_runtime.check_ready(['pbix'])
                self.assertIn(reason, said)
                self.assertNotIn(private, said)
