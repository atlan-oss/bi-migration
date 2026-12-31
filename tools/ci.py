#!/usr/bin/env python3
"""How much a change is tested on GitHub, for .github/workflows/ci.yml. Standard library, git and the gh command line tool only.

    ci.py scope     full: on every computer. version: not at all, for a release that only sets the version. none: the same files passed already
    ci.py release   set the next version and its notes here, as a release does, so that a pull request is tested with them too
    ci.py verdict   whether what was needed has passed

Whatever isn't clear is tested in full, so a mistake here costs minutes and hides nothing.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import release

# One of them tests what the next release will be: the same files with the next version.
COMPUTERS = {'full': [{'os': system, 'python': python, 'release': (system, python) == ('ubuntu-24.04', '3.13')}
                      for system in ('ubuntu-24.04', 'windows-latest', 'macos-latest') for python in ('3.11', '3.13')],
             'version': [], 'none': []}
WHY = {'full': 'This is tested on every computer.',
       'version': 'Only the version and the changelog change, on top of a commit that passed with the next version too. Only the quick checks run.',
       'none': 'The pull request passed with exactly these files, so they are not tested again.'}
NOTES = re.compile(r'CHANGELOG\.md|changelog\.d/[^/]+\.md')


def passed(api, commit, where):
    return any(run['conclusion'] == 'success' for run in api(f'actions/workflows/ci.yml/runs?{where}&head_sha={commit}')['workflow_runs'])


def only_the_version(root, base, path):
    before, after = (json.loads(release.git(root, 'show', f'{commit}:{path}')) for commit in (base, 'HEAD'))
    return before != after and {**before, 'version': ''} == {**after, 'version': ''}


def is_release(root, base):
    """Every manifest gets another version, and beside them only the notes change."""
    changed = release.git(root, 'diff', '--name-only', '--no-renames', '-z', '--end-of-options', base, 'HEAD', '--').split('\0')
    others = {path for path in changed if path} - set(release.MANIFESTS)
    return all(NOTES.fullmatch(path) for path in others) and all(only_the_version(root, base, path) for path in release.MANIFESTS)


def passed_before(root, api):
    """Whether the pull request that was merged with this commit passed with the same files. A branch has to be up to date before
    it is merged, so they are the same unless something went another way."""
    commit, files = release.git(root, 'rev-parse', 'HEAD'), release.git(root, 'rev-parse', 'HEAD^{tree}')
    heads = [pull['head']['sha'] for pull in api(f'commits/{commit}/pulls') or [] if pull['merge_commit_sha'] == commit]
    return any(api(f'git/commits/{head}')['tree']['sha'] == files and passed(api, head, 'event=pull_request') for head in heads)


def needed(root, event, base='', api=release.github):
    try:
        if event == 'pull_request' and is_release(root, base) and passed(api, base, 'branch=main&event=push'):
            return 'version'
        if event == 'push' and passed_before(root, api):
            return 'none'
    except (release.Refused, subprocess.CalledProcessError, ValueError, KeyError, TypeError):
        pass   # nothing to compare with, or no answer
    return 'full'


def as_released(root):
    """The next version in every manifest and in the changelog, as tools/release.py writes them."""
    root = Path(root)
    before, found = release.version_at(root, 'HEAD'), release.notes(root, 'HEAD')
    after = release.next_version(before, found)
    for name in release.MANIFESTS:
        (root / name).write_bytes(release.with_version((root / name).read_text(encoding='utf-8'), after).encode('utf-8'))
    title, _, older = (root / release.CHANGELOG).read_text(encoding='utf-8').partition('\n\n')
    (root / release.CHANGELOG).write_bytes(f'{title}\n\n## {after}\n\n{release.joined(found) or "- A trial of the next release."}\n\n{older}'.encode('utf-8'))
    for path, _, _ in found:
        (root / path).unlink()
    return after


def missing(needs):
    """What keeps "test" from passing, from GitHub's `needs`. Skipped tests count only when the first job said that they aren't needed."""
    first, tests = needs.get('scope') or {}, needs.get('tests') or {}
    said = (first.get('outputs') or {}).get('tests')
    if first.get('result') != 'success' or said not in COMPUTERS:
        return 'The job "scope" did not say what is needed.'
    return '' if tests.get('result') == ('success' if COMPUTERS[said] else 'skipped') else f'The tests: {tests.get("result") or "no result"}.'


def main(arguments):
    if arguments == ['scope']:
        said = needed('.', os.environ.get('EVENT', ''), os.environ.get('BASE_SHA', ''))
        print(WHY[said])
        if os.environ.get('GITHUB_OUTPUT'):
            with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as outputs:
                outputs.write(f'tests={said}\ncomputers={json.dumps(COMPUTERS[said])}\n')
        return 0
    if arguments == ['release']:
        print(f'Tested as version {as_released(".")}.')
        return 0
    if arguments == ['verdict']:
        try:
            problem = missing(json.loads(os.environ.get('NEEDS', '')))
        except (ValueError, AttributeError):
            problem = 'GitHub gave no results.'
        print(problem or 'What this change needs has passed.')
        return int(bool(problem))
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
