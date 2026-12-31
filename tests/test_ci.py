"""What GitHub tests a change with: nothing that it can break is left out, and nothing left out counts as passed by mistake."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import ci  # noqa: E402
import release  # noqa: E402

MANIFEST = '{"name": "a",\n "version": "1.0.0"}\n'
NEXT = MANIFEST.replace('1.0.0', '1.1.0')
RELEASE = {**{path: NEXT for path in ci.release.MANIFESTS}, 'CHANGELOG.md': 'new\n', 'changelog.d/a.md': None}


class Repository(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.git('init', '-q', '-b', 'main')
        for path, text in {'README.md': 'a\n', 'CHANGELOG.md': 'a\n', 'changelog.d/a.md': 'a\n', 'skills/migrate/SKILL.md': 'a\n', 'uv.lock': 'a\n',
                           **{path: MANIFEST for path in ci.release.MANIFESTS}}.items():
            self.write(path, text)
        self.first = self.commit()
        self.runs, self.pulls, self.trees, self.asked = {self.first: ['success']}, {}, {}, []

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=a', '-c', 'user.email=a@example.com', '-c', 'commit.gpgsign=false', '-c', f'core.hooksPath={os.devnull}', *args],
                              cwd=self.root, check=True, capture_output=True, encoding='utf-8').stdout.strip()

    def write(self, path, text):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text, encoding='utf-8')

    def commit(self, files=()):
        for path, text in dict(files).items():
            (self.root / path).unlink() if text is None else self.write(path, text)
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', 'a')
        return self.git('rev-parse', 'HEAD')

    def api(self, path):
        self.asked.append(path)
        if self.runs is None:
            raise ci.release.Refused('no answer')
        if path.startswith('actions/workflows/ci.yml/runs?'):
            return {'workflow_runs': [{'conclusion': result} for result in self.runs.get(path.rpartition('head_sha=')[2], [])]}
        if path.endswith('/pulls'):
            return self.pulls.get(path.split('/')[1], [])
        return {'tree': {'sha': self.trees[path.rpartition('/')[2]]}}

    def needed(self, event, base=''):
        return ci.needed(self.root, event, base, self.api)


class APullRequest(Repository):
    def after(self, files):
        self.git('reset', '-q', '--hard', self.first)
        self.commit(files)
        return self.needed('pull_request', self.first)

    def test_a_release_that_only_sets_the_version_is_not_tested_again(self):
        """A test once had the version written into it, and only the release showed that. Now each pull request is tested with the next one."""
        self.assertEqual('version', self.after(RELEASE))

    def test_anything_beside_the_version_needs_every_computer(self):
        for more in ({'skills/migrate/SKILL.md': 'b\n'}, {'uv.lock': 'another engine\n'}, {'README.md': 'b\n'}, {'new-file': 'a\n'}, {'changelog.d/new.py': 'a\n'},
                     {'plugin.json': NEXT.replace('"a"', '"b"')}, {'plugin.json': 'no JSON'}, {'plugin.json': '[]'}, {'plugin.json': None}):
            with self.subTest(more):
                self.assertEqual('full', self.after({**RELEASE, **more}))
        self.assertEqual('full', self.after({'changelog.d/a.md': 'b\n'}), 'a note alone is no release')
        self.assertEqual('full', self.after({}), 'an empty change')

    def test_a_release_on_top_of_something_that_did_not_pass_needs_every_computer(self):
        for result in (['failure'], ['cancelled'], [None], []):
            with self.subTest(result):
                self.runs = {self.first: result}
                self.assertEqual('full', self.after(RELEASE))
        self.runs = {self.first: ['failure', 'success']}
        self.assertEqual('version', self.after(RELEASE), 'run again, and passed')

    def test_without_an_answer_everything_runs(self):
        self.runs = None
        self.assertEqual('full', self.after(RELEASE))
        for base in ('', 'f' * 40, '--help'):
            with self.subTest(base):
                self.assertEqual('full', self.needed('pull_request', base))


class Main(Repository):
    """After a merge the files are the ones that the pull request was tested with, as a branch has to be up to date."""
    def merged(self, tree=None, result='success', commit=None):
        self.main = self.commit({'skills/migrate/SKILL.md': 'b\n'})
        self.pulls = {self.main: [{'merge_commit_sha': commit or self.main, 'head': {'sha': 'h' * 40}}]}
        self.trees, self.runs['h' * 40] = {'h' * 40: tree or self.git('rev-parse', 'HEAD^{tree}')}, [result]
        return self.needed('push')

    def test_the_same_files_that_passed_are_not_tested_again(self):
        self.assertEqual('none', self.merged())
        self.assertIn('actions/workflows/ci.yml/runs?event=pull_request&head_sha=' + 'h' * 40, self.asked)

    def test_other_files_or_no_pass_need_everything(self):
        self.assertEqual('full', self.merged(tree='0' * 40), 'other files')
        for result in ('failure', 'cancelled', 'skipped', None):
            with self.subTest(result):
                self.assertEqual('full', self.merged(result=result))
        self.assertEqual('full', self.merged(commit='0' * 40), 'a pull request that only holds this commit')

    def test_a_push_without_a_pull_request_or_an_answer_needs_everything(self):
        self.commit({'skills/migrate/SKILL.md': 'b\n'})
        self.assertEqual('full', self.needed('push'))
        self.runs = None
        self.assertEqual('full', self.needed('push'))

    def test_the_weekly_round_and_the_button_need_everything(self):
        for event in ('schedule', 'workflow_dispatch', 'something new', ''):
            with self.subTest(event):
                self.assertEqual('full', self.needed(event, self.first))


class TheNextVersion(Repository):
    def test_it_is_what_a_release_would_be(self):
        self.commit({'CHANGELOG.md': '# Changelog\n\n## 1.0.0\n\n- First.\n', 'changelog.d/a.md': None, 'changelog.d/more.md': 'release: minor\n\n- It does more.\n', **{path: '{\n  "name": "bi-migration",\n  "version": "1.0.0"\n}\n' for path in release.MANIFESTS}})
        self.assertEqual('1.1.0', ci.as_released(self.root))
        for path in release.MANIFESTS:
            self.assertIn('"version": "1.1.0"', (self.root / path).read_text(encoding='utf-8'))
        self.assertEqual('# Changelog\n\n## 1.1.0\n\n- It does more.\n\n## 1.0.0\n\n- First.\n', (self.root / 'CHANGELOG.md').read_text(encoding='utf-8'))
        self.assertFalse((self.root / 'changelog.d/more.md').exists())


class TheVerdict(unittest.TestCase):
    def needs(self, said='full', scope='success', tests='success'):
        return {'scope': {'result': scope, 'outputs': {'tests': said}}, 'tests': {'result': tests, 'outputs': {}}}

    def test_what_was_needed_has_passed(self):
        self.assertEqual('', ci.missing(self.needs('full')))
        self.assertEqual('', ci.missing(self.needs('version', tests='skipped')))
        self.assertEqual('', ci.missing(self.needs('none', tests='skipped')))

    def test_everything_else_is_red(self):
        for tests in ('skipped', 'failure', 'cancelled', '', None):
            with self.subTest(tests=tests):
                self.assertTrue(ci.missing(self.needs('full', tests=tests)))
        self.assertTrue(ci.missing(self.needs('none', tests='failure')), 'not needed, and failed all the same')
        for said in ('', None, 'something new'):
            self.assertTrue(ci.missing(self.needs(said, tests='skipped')))
        for scope in ('failure', 'skipped', 'cancelled', ''):
            self.assertTrue(ci.missing(self.needs('none', scope=scope, tests='skipped')))
        for needs in ({}, {'scope': None}, {'tests': {'result': 'success'}}):
            self.assertTrue(ci.missing(needs))


class TheWorkflow(unittest.TestCase):
    text = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')

    def test_every_computer_and_python_is_in_the_full_round(self):
        self.assertEqual({(system, python) for system in ('ubuntu-24.04', 'windows-latest', 'macos-latest') for python in ('3.11', '3.13')},
                         {(each['os'], each['python']) for each in ci.COMPUTERS['full']})
        self.assertEqual(1, sum(each['release'] for each in ci.COMPUTERS['full']), 'one of them tests the next version')
        self.assertRegex(self.text, r'if: matrix\.release\n        run: python tools/ci\.py release\n      - run: uv run [^\n]+ python tools/test\.py\n')

    def test_the_jobs_ask_the_script_and_the_required_one_always_runs(self):
        self.assertRegex(self.text, r'(?s)\n  tests:\n    needs: scope\n    if: needs\.scope\.outputs\.computers != .\[\].\n')
        self.assertRegex(self.text, r'(?s)\n  test:\n    needs: \[scope, tests\]\n    if: always\(\)\n')
        self.assertIn('python3 tools/ci.py scope', self.text)
        self.assertIn('python3 tools/ci.py verdict', self.text)
        self.assertRegex(self.text, r'(?m)^  schedule:$')
        self.assertRegex(self.text, r'(?m)^  workflow_dispatch:')
        self.assertNotIn('pull_request_target', self.text)

    def test_what_it_hands_over(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'out'
            said = subprocess.run([sys.executable, str(ROOT / 'tools/ci.py'), 'scope'], cwd=ROOT, capture_output=True, encoding='utf-8',
                                  env={**os.environ, 'EVENT': 'schedule', 'GITHUB_OUTPUT': str(out)})
            self.assertEqual(0, said.returncode, said.stderr)
            given = dict(line.split('=', 1) for line in out.read_text(encoding='utf-8').splitlines())
            self.assertEqual('full', given['tests'])
            self.assertEqual(ci.COMPUTERS['full'], json.loads(given['computers']))
            self.assertTrue(re.search('every', said.stdout))


if __name__ == '__main__':
    unittest.main()
