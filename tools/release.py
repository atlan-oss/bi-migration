#!/usr/bin/env python3
"""Release the plugin. Standard library, git and the gh command line tool only.

    release.py check-pr BASE    what merging a pull request leads to, or why it can't merge
    release.py preview          what the Release button would prepare now
    release.py prepare          the Release button: make the pull request that sets the next version on main
    release.py due              which version on main is not out yet, once its tests on main have passed
    release.py publish COMMIT   release the plugin version from the commit found by due

Each change to the plugin brings a note in changelog.d/. The Release button turns the waiting notes into one
pull request that sets the version and the changelog. It also brings in the newest compatible engine. Merging it
puts the tested version on stable without the files for contributors, tags it and publishes the notes. People and
Claude's directory follow stable. Notes only lead to patch and minor versions: a major one is a release owner's decision.
"""
import json
import os
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import urlopen

NAME = 'bi-migration'
MANIFEST = '.claude-plugin/plugin.json'
MANIFESTS = (MANIFEST, *(f'{folder}plugin.json' for folder in ('', '.codex-plugin/', '.cursor-plugin/', '.cortex-plugin/')))
# What changes something for the person who uses the plugin. The rest of the repository needs no release.
PLUGIN = ('skills', 'hooks', 'pyproject.toml', 'uv.lock', 'assets', 'PRIVACY.md', '.mcp.json', *MANIFESTS)
CHANGELOG, NOTES = 'CHANGELOG.md', 'changelog.d/'
STABLE, BRANCH = 'stable', 'release/next'
NOT_FOR_PEOPLE = {'tests', 'tools', 'changelog.d', 'evals', 'Makefile', 'AGENTS.md', 'CONTRIBUTING.md', '.claude', '.gitignore',
                  '.github/workflows', '.github/ISSUE_TEMPLATE', '.github/CODEOWNERS', '.github/pull_request_template.md'}
ENGINE_REPO = 'atlan-oss/analytics-agent'
ENGINE_RELEASES = f'repos/{ENGINE_REPO}/releases'
ENGINE_URL = f'https://github.com/{ENGINE_REPO}/releases/download/'
ENGINE_TAG = re.compile(r'engine-v([0-9]+\.[0-9]+\.[0-9]+)')
ENGINE_PIN = re.compile(r'"analytics-engine @ (' + re.escape(ENGINE_URL) +
                        r'engine-v([0-9]+\.[0-9]+\.[0-9]+)/analytics_engine-\2-py3-none-any\.whl)"')
PINS = ('pyproject.toml', 'uv.lock')
LEVELS = ('patch', 'minor')
LOOKS, PAUSE = 50, 30
HOW = ('Add a note in changelog.d/ that says what changes for the people who use the plugin. '
       'changelog.d/README.md shows how.')


class Refused(Exception):
    """A pull request or a release that can't go ahead, with what to do about it."""


def git(root, *args, strip=True):
    output = subprocess.run(['git', *args], cwd=root, check=True, capture_output=True, encoding='utf-8').stdout
    return output.strip() if strip else output


def github(path, method='GET', body=None):
    """One GitHub API call. None when there is nothing at that address."""
    if method == 'GET' and path.startswith(ENGINE_RELEASES):
        # Pull request checks can read public engine releases without a workflow token.
        try:
            with urlopen(f'https://api.github.com/{path}', timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code == 404:
                return None
            raise Refused(f'GitHub returned HTTP {error.code} for the engine releases.') from error
        except (URLError, TimeoutError, ValueError) as error:
            raise Refused('GitHub did not return the engine releases.') from error
    ran = subprocess.run(['gh', 'api', f'repos/{os.environ["GITHUB_REPOSITORY"]}/{path}', '--method', method,
                          *(['--input', '-'] if body else [])],
                         input=json.dumps(body) if body else None, capture_output=True, encoding='utf-8')
    if ran.returncode and method == 'GET' and 'HTTP 404' in ran.stderr:
        return None
    if ran.returncode:
        raise Refused(f'{method} {path}: {ran.stderr.strip()}')
    return json.loads(ran.stdout) if ran.stdout.strip() else {}


def version_at(root, ref):
    """None before the plugin is there. A new repository starts as the template, which is another plugin."""
    try:
        manifest = json.loads(git(root, 'show', f'{ref}:{MANIFEST}'))
    except subprocess.CalledProcessError:
        return None
    return manifest['version'] if manifest['name'] == NAME else None


def notes(root, ref):
    """(path, level, text) of each waiting note, the larger changes first."""
    found = []
    for path in git(root, 'ls-tree', '--name-only', ref, NOTES).splitlines():
        if path == NOTES + 'README.md':
            continue
        if not re.fullmatch(NOTES + r'[A-Za-z0-9._-]+\.md', path):
            raise Refused(f'{path}: name a note with letters, digits and dashes, ending in .md.')
        first, _, text = git(root, 'show', f'{ref}:{path}').partition('\n')
        level = first[len('release:'):].strip() if first.startswith('release:') else ''
        if level == 'major':
            raise Refused(f'{path}: a note can only lead to a patch or minor version. Ask a release owner whether this is a '
                          'major one. AGENTS.md says how that goes.')
        if level not in LEVELS or not text.strip():
            raise Refused(f'{path}: start with "release: patch" or "release: minor", then a blank line, then the note.')
        found.append((path, level, text.strip()))
    return sorted(found, key=lambda note: -LEVELS.index(note[1]))


def next_version(version, found):
    major, minor, patch = map(int, version.split('.'))
    return f'{major}.{minor + 1}.0' if any(level == 'minor' for _, level, _ in found) else f'{major}.{minor}.{patch + 1}'


def next_major(version):
    return f'{int(version.split(".")[0]) + 1}.0.0'


def with_version(manifest, version):
    return re.sub(r'("version": ")[^"]+', rf'\g<1>{version}', manifest, count=1)


def section(changelog, version):
    """What the changelog says about a version."""
    found = re.search(rf'^## {re.escape(version)}\n(.*?)(?=^## |\Z)', changelog, re.M | re.S)
    return found[1].strip() if found else ''


def owners(root, ref):
    """Who can decide a major version: the owners of the file that holds the version."""
    for line in git(root, 'show', f'{ref}:.github/CODEOWNERS').splitlines():
        if line.startswith('/' + MANIFEST):
            return [name.lstrip('@').casefold() for name in line.split()[1:]]
    raise Refused(f'.github/CODEOWNERS names nobody for /{MANIFEST}.')


def owner_only(root, ref, who):
    allowed = owners(root, ref)
    if who.casefold() not in allowed:
        raise Refused(f'Only {" or ".join("@" + name for name in allowed)} can decide on a major version.')


def engine_pin(root, ref):
    if not git(root, 'ls-tree', ref, '--', PINS[0]):
        return None
    return ENGINE_PIN.search(git(root, 'show', f'{ref}:{PINS[0]}'))


def newer_engine(current, candidate):
    def version(number):
        return tuple(map(int, number.split('.')))

    return version(current)[0] == version(candidate)[0] and version(current) < version(candidate)


def public_engine(release):
    return bool(release and release.get('draft') is False and release.get('prerelease') is False)


def latest_engine(current, api):
    compatible, higher = {}, []
    page = 1
    while True:
        releases = api(f'{ENGINE_RELEASES}?per_page=100&page={page}')
        if releases is None:
            raise Refused('GitHub did not return the engine releases.')
        for release in releases:
            tag = ENGINE_TAG.fullmatch(release['tag_name'])
            if not tag or not public_engine(release):
                continue
            number = tuple(map(int, tag[1].split('.')))
            if number[0] > int(current.split('.')[0]):
                higher.append(number)
            elif newer_engine(current, tag[1]):
                compatible[number] = release
        if len(releases) < 100:
            break
        page += 1
    warning = ''
    if higher:
        version = '.'.join(map(str, max(higher)))
        warning = f'Engine {version} is available. To use it, this plugin has to change first.'
    return compatible[max(compatible)] if compatible else None, warning


def engine_files(root, ref, current, release):
    tag = release['tag_name']
    number = ENGINE_TAG.fullmatch(tag)[1]
    name = f'analytics_engine-{number}-py3-none-any.whl'
    address = f'{ENGINE_URL}{tag}/{name}'
    old_address, old_number = current.groups()
    asset = next((asset for asset in release.get('assets', []) if asset['name'] == name), {})
    digest, size = asset.get('digest'), asset.get('size')
    if (asset.get('browser_download_url') != address or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest or '')
            or type(size) is not int or size <= 0):
        raise Refused(f'Engine {number} has no wheel with a published SHA-256 fingerprint and size.')
    project, lock = (git(root, 'show', f'{ref}:{path}', strip=False) for path in PINS)
    version = f'name = "analytics-engine"\nversion = "{old_number}"'
    wheel = re.compile(r'\{ url = "' + re.escape(old_address) + r'", hash = "sha256:[0-9a-f]{64}"(?:, size = [0-9]+)? \}')
    if project.count(old_address) != 1 or lock.count(old_address) != 3 or lock.count(version) != 1 or len(wheel.findall(lock)) != 1:
        raise Refused(f'Cannot find the engine {old_number} pin in pyproject.toml and uv.lock.')
    lock = wheel.sub(f'{{ url = "{old_address}", hash = "{digest}", size = {size} }}', lock)
    return {PINS[0]: project.replace(old_address, address),
            PINS[1]: lock.replace(old_address, address).replace(version, f'name = "analytics-engine"\nversion = "{number}"')}


def engine_note(release):
    number = ENGINE_TAG.fullmatch(release['tag_name'])[1]
    body = (release.get('body') or '').strip()
    quoted = '\n'.join('> ' + line if line else '>' for line in body.splitlines())
    return f'### Analytics engine {number}' + (f'\n\n{quoted}' if quoted else '')


def check_release(root, base, before, after, author, api):
    """A pull request that changes the version is the one the Release button made, and holds nothing else."""
    changed = git(root, 'diff', '--name-only', '--no-renames', base, 'HEAD').splitlines()
    engine = None
    expected = {}
    if any(path in changed for path in PINS):
        current, proposed = (engine_pin(root, ref) for ref in (base, 'HEAD'))
        if not current or not proposed or not newer_engine(current[2], proposed[2]):
            raise Refused('A release can move to a newer engine with the same major version only.')
        tag = f'engine-v{proposed[2]}'
        engine = api(f'{ENGINE_RELEASES}/tags/{tag}')
        if not public_engine(engine) or engine['tag_name'] != tag:
            raise Refused(f'{tag} is not a published engine release.')
        if git(root, 'diff', '--summary', base, 'HEAD', '--', *PINS):
            raise Refused('A release can only change the engine pin in pyproject.toml and uv.lock.')
        expected = engine_files(root, base, current, engine)
    pending = notes(root, base)
    major = after == next_major(before)
    if notes(root, 'HEAD') or not major and (not (pending or engine) or after != next_version(before, pending)):
        raise Refused('Only the Release button sets the version. If it made this pull request, something was merged since: '
                      'press Release again to include it.')
    if major and author != 'github-actions[bot]':   # the button asked already
        owner_only(root, base, author)
    others = [name for name in changed if name not in (*MANIFESTS, CHANGELOG, *expected) and not name.startswith(NOTES)]
    others += [path for path, want in expected.items() if git(root, 'show', f'HEAD:{path}', strip=False) != want]
    others += [path for path in MANIFESTS
               if with_version(git(root, 'show', f'{base}:{path}'), after) != git(root, 'show', f'HEAD:{path}')]
    if others:
        raise Refused(f'A release sets the version, changelog and engine pin only. See {", ".join(others)}')
    said = section(git(root, 'show', f'HEAD:{CHANGELOG}'), after)
    if not said:
        raise Refused(f'{CHANGELOG} says nothing about {after}.')
    if engine and not said.endswith(engine_note(engine)):
        raise Refused(f'{CHANGELOG} must include the published engine release notes under {after}.')
    return f'Merging this releases {after}{", a MAJOR version" if major else ""}.'


def check_engine(root, base, api):
    """uv.lock alone decides which engine people download, so it has to name the published file and its fingerprint."""
    current = engine_pin(root, 'HEAD')
    if not current or not git(root, 'diff', '--name-only', base, 'HEAD', '--', *PINS):
        return
    tag = f'engine-v{current[2]}'
    release = api(f'{ENGINE_RELEASES}/tags/{tag}')
    if not public_engine(release) or release['tag_name'] != tag:
        raise Refused(f'{tag} is not a published engine release.')
    if engine_files(root, 'HEAD', current, release)[PINS[1]] != git(root, 'show', f'HEAD:{PINS[1]}', strip=False):
        raise Refused(f'The engine in uv.lock is not the file that {tag} published.')


def check_pr(base, root='.', author='', api=github):
    base = git(root, 'merge-base', base, 'HEAD')
    before, after = version_at(root, base), version_at(root, 'HEAD')
    if before in (None, after):
        check_engine(root, base, api)
    if before is None:
        return f'Merging this releases {after}, the first version.'
    if before != after:
        return check_release(root, base, before, after, author, api)
    found = notes(root, 'HEAD')
    changed = git(root, 'diff', '--name-only', base, 'HEAD', '--', *PLUGIN)
    added = git(root, 'diff', '--name-only', '--diff-filter=A', base, 'HEAD', '--', NOTES)
    if changed and not [name for name in added.splitlines() if not name.endswith('README.md')]:
        if not git(root, 'tag', '--list', f'{NAME}--v{after}'):   # a fix that a release waits for
            return f'{after} is not out yet, so this becomes part of {after}.'
        raise Refused(f'This changes the plugin but has no note. {HOW}')
    return f'This goes out with the next release, {next_version(after, found)}.' if found else 'This adds nothing to release.'


def joined(found):
    return '\n'.join(text for _, _, text in found)


def preview(root='.'):
    version, found = version_at(root, 'HEAD'), notes(root, 'HEAD')
    if not found:
        return f'Nothing to release since {version}.'
    return f'The next release is {next_version(version, found)}:\n\n{joined(found)}'


def is_out(version, api):
    return bool(api(f'releases/tags/{NAME}--v{version}'))


def point(branch, commit, api, force=False):
    if api(f'git/ref/heads/{branch}'):
        api(f'git/refs/heads/{branch}', 'PATCH', {'sha': commit, 'force': force})
    else:
        api('git/refs', 'POST', {'ref': f'refs/heads/{branch}', 'sha': commit})


def prepare(root='.', api=github, breaks='', who=''):
    head, before, found = git(root, 'rev-parse', 'HEAD'), version_at(root, 'HEAD'), notes(root, 'HEAD')
    if not is_out(before, api):
        raise Refused(f'{before} is not out yet. Wait until its release has finished.')
    breaks = ' '.join(breaks.split())
    if breaks:
        owner_only(root, 'HEAD', who)
    current = engine_pin(root, 'HEAD')
    engine, warning = latest_engine(current[2], api) if current else (None, '')
    if not (breaks or found or engine):
        raise Refused('\n'.join(filter(None, [preview(root), warning])))
    after = next_major(before) if breaks else next_version(before, found)
    said = '\n\n'.join(filter(None, [breaks and f'**Major: {breaks}**', joined(found), engine_note(engine) if engine else '']))
    title, _, older = git(root, 'show', f'HEAD:{CHANGELOG}').partition('\n\n')
    files = {**{path: with_version(git(root, 'show', f'HEAD:{path}'), after) + '\n' for path in MANIFESTS},
             CHANGELOG: f'{title}\n\n## {after}\n\n{said}\n\n{older}\n'}
    if engine:
        files.update(engine_files(root, 'HEAD', current, engine))
    tree = api('git/trees', 'POST', {'base_tree': git(root, 'rev-parse', 'HEAD^{tree}'), 'tree': [
        *({'path': path, 'mode': '100644', 'type': 'blob', 'content': text} for path, text in files.items()),
        *({'path': path, 'mode': '100644', 'type': 'blob', 'sha': None} for path, _, _ in found)]})['sha']
    # GitHub signs a commit that a workflow's token makes without naming an author.
    commit = api('git/commits', 'POST', {'message': f'Release {after}', 'tree': tree, 'parents': [head]})['sha']
    point(BRANCH, commit, api, force=True)
    return '\n'.join(filter(None, [ask_to_merge(f'Release {after}{" (major)" if breaks else ""}', after, said, api), warning]))


def ask_to_merge(title, version, said, api):
    """Open the release pull request, bring the open one up to date, or give a link that opens it."""
    repository = os.environ.get('GITHUB_REPOSITORY', '')
    about = {'title': title, 'body': f'Merging this releases BI Migration {version} to everyone who uses it.\n\n{said}'}
    pull = next(iter(api(f'pulls?state=open&base=main&head={repository.split("/")[0]}:{BRANCH}') or []), None)
    try:
        made = api(f'pulls/{pull["number"]}', 'PATCH', about) if pull else \
            api('pulls', 'POST', {**about, 'head': BRANCH, 'base': 'main'})
    except Refused:   # the organization may not let a workflow open one
        return (f'{title} is ready. Open this and click "Create pull request": https://github.com/{repository}/compare/'
                f'main...{BRANCH}?expand=1&title={quote(title)}&body={quote(about["body"][:3000])}')
    return f'{title} is ready to approve and merge: {made["html_url"]}'


def for_people(root, commit, version, api):
    """The tested files on top of the previous stable release."""
    def tree(folder, left_out):
        listed = [line.split('\t') for line in git(root, 'ls-tree', f'{commit}:{folder}').splitlines()]
        kept = [{'path': path, **dict(zip(('mode', 'type', 'sha'), about.split()))} for about, path in listed if path not in left_out]
        for item in kept:
            inside = {path[len(item['path']) + 1:] for path in left_out if path.startswith(item['path'] + '/')}
            if inside:
                item['sha'] = tree(folder + item['path'] + '/', inside)
        return api('git/trees', 'POST', {'tree': kept})['sha']

    tree = tree('', NOT_FOR_PEOPLE)
    before = git(root, 'for-each-ref', '--format=%(objectname) %(tree)', f'refs/remotes/origin/{STABLE}').split()
    if before[1:] == [tree]:   # an earlier run stopped after this step
        return before[0]
    return api('git/commits', 'POST', {'message': f'BI Migration {version}\n\nFrom {commit} on main.', 'tree': tree,
                                       'parents': before[:1]})['sha']


def since(root, named):
    """The commits of main that have the version it has now, newest first."""
    now, commits = named(root, 'HEAD'), []
    for commit in git(root, 'rev-list', '--first-parent', 'HEAD').splitlines():
        if named(root, commit) != now:
            break
        commits.append(commit)
    return commits


def for_the_plugin(root):
    """Those that belong to the version. Later changes to the plugin bring a new note, and wait for the next one."""
    commits = since(root, version_at)
    waiting = notes(root, commits[-1])
    return [commit for commit in commits if notes(root, commit) == waiting]


def tested(commits, api):
    """The first commit that passed CI on main, after any earlier runs finish."""
    for commit in reversed(commits):
        runs = api(f'actions/workflows/ci.yml/runs?branch=main&event=push&head_sha={commit}')['workflow_runs']
        if any(run['conclusion'] == 'success' for run in runs):
            return commit, False
        if not runs or any(run['status'] != 'completed' for run in runs):
            return None, True
    return None, False


def due(root='.', api=github, sleep=time.sleep):
    """The commit to release, once its CI on main has passed."""
    version = version_at(root, 'HEAD')
    if is_out(version, api):
        return {}, 'No new version on main, so there is nothing to release.'
    commits = for_the_plugin(root)
    for _ in range(LOOKS):
        commit, running = tested(commits, api)
        if commit:
            return {'plugin': commit}, f'To release now: BI Migration {version}.'
        if not running:
            raise Refused('The tests on main failed. Re-run them, or merge a fix without a note, then re-run this job.')
        sleep(PAUSE)
    raise Refused('The tests on main are still running. Re-run this job when they have finished.')


def publish(root='.', api=github, *, commit=None):
    version = version_at(root, commit or 'HEAD')
    if is_out(version, api):
        return f'{version} is already out.'
    if commit is None:
        commit, _ = tested(for_the_plugin(root), api)
    if not commit:
        raise Refused(f'CI has not passed on {version} yet.')
    said = section(git(root, 'show', f'{commit}:{CHANGELOG}'), version)
    given = for_people(root, commit, version, api)
    point(STABLE, given, api)
    made = api('releases', 'POST', {'tag_name': f'{NAME}--v{version}', 'target_commitish': given,
                                    'name': f'BI Migration {version}', 'body': said})
    return f'Released {version}: {made["html_url"]}'


def main(arguments):
    try:
        if arguments[:1] == ['check-pr'] and len(arguments) == 2:
            print(check_pr(arguments[1], author=os.environ.get('PR_AUTHOR', '')))
        elif arguments == ['preview']:
            print(preview())
        elif arguments == ['prepare']:
            print(prepare(breaks=os.environ.get('BREAKS', ''), who=os.environ.get('WHO', '')))
        elif arguments == ['due']:
            found, said = due()
            print(said)
            if os.environ.get('GITHUB_OUTPUT'):
                with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as outputs:
                    outputs.writelines(f'{name}={commit}\n' for name, commit in found.items())
        elif arguments[:1] == ['publish'] and len(arguments) == 2:
            print(publish(commit=arguments[1]))
        else:
            print(__doc__)
            return 2
    except Refused as problem:
        print(problem)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
