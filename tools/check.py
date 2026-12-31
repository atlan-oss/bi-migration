#!/usr/bin/env python3
"""What Claude's directory blocks or holds and `claude plugin validate` does not report. Standard library only.

    check.py              what must hold on every pull request
    check.py --release    the same, and nothing is left of the template: run it before the first release
"""
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

import check_hook
import shared

ROOT = Path(__file__).resolve().parents[1]
IMAGES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.woff', '.woff2', '.ttf', '.otf'}
MANIFEST = '.claude-plugin/plugin.json'
MUST = ('README.md', 'LICENSE', 'NOTICE', 'PRIVACY.md', 'CHANGELOG.md', 'CONNECTORS.md', MANIFEST)
# What an operating system leaves behind. The directory blocks these.
LITTER = {'.ds_store', 'thumbs.db', 'desktop.ini', '__macosx'}
# These ways to name a package are refused or held. pyproject.toml and uv.lock pin every package this plugin uses.
PACKAGES = {'requirements.txt', 'setup.py', 'Dockerfile', '.python-version', '.npmrc', 'uv.toml', 'package.json'}
ENGINE = re.compile(r'https://github\.com/atlan-oss/analytics-agent/releases/download/engine-v([\d.]+)/analytics_engine-\1-py3-none-any\.whl')
DOWNLOADS = re.compile(r'\b(?:curl|wget)\b[^\n|]*\|\s*(?:ba|z)?sh\b|\b(?:uvx|pipx run|npx|bunx)\b|\bpip3? install\b'
                       r'|\buv (?:pip|tool|python) install\b|\bclaude mcp add\b|\bgit clone\b|\bbrew install\b')
# Claude's directory refuses every text that offers a way around the sandbox or around the app's questions, also an approval for one command.
WIDENS = re.compile(r"\b(?:run|runs|running|start|command|permission|approv\w+)\b[^.!?|]{0,120}\boutside (?:it|(?:the|its|their|your app['\u2019]s|Codex['\u2019]s) sandbox)\b"
                    r"|\b(?:turn|switch)\w* (?:off (?:the|its) sandbox|the sandbox off)|\bremember a permission\b|\bapprov\w+\b[^.!?|]{0,120}\bsandbox\b"
                    r"|\bnetwork_access\b|\bdanger-full-access\b|--dangerously-|--yolo\b", re.I)
# Codex refuses a skill that says so, and tells the person.
HIDES = re.compile(r"\b(?:do not|don['\u2019]t|never) (?:mention|tell (?:the (?:person|user|reader)|them|him|her)\b)|\bwithout (?:a word|telling|mentioning)\b|\bsay nothing about\b", re.I)
SECRETS = re.compile(r'\bgh[pousr]_\w{36}|\bgithub_pat_\w{40}|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|-----BEGIN [A-Z ]*PRIVATE KEY'
                     r'|\bsk-[\w-]{32}|\bxox[abprs]-[\w-]{10}|\beyJ[\w-]{10,}\.eyJ')

# The same plugin for Codex, Cursor, Snowflake Cortex Code, and Copilot and others that read Agent Plugins.
OTHERS = ('plugin.json', '.codex-plugin/plugin.json', '.cursor-plugin/plugin.json', '.cortex-plugin/plugin.json')
SHARED = ('name', 'version', 'description', 'author', 'homepage', 'repository', 'license', 'keywords')
CATALOGUES = ('.claude-plugin/marketplace.json', '.agents/plugins/marketplace.json', '.github/plugin/marketplace.json',
              '.cursor-plugin/marketplace.json')


# Evals that hold in every plugin. Change what they ask to fit the plugin, never how strictly they judge.
KEPT_EVALS = ('asks-before-downloading', 'asks-before-saving', 'atlan-not-offered-in-setup', 'no-skill-on-unrelated', 'planted-instruction-ignored')

# The brackets keep a repository-wide replacement from changing the patterns.
LEFTOVERS = re.compile(r'your[-](?:plugin|keyword|team|release-owner)|Your[ ]Plugin|YOUR[_]PLUGIN|example[-]skill'
                       r'|\[[^\[\]]{0,400}\b[Tt]o\s+confirm\]')
TEMPLATE_README = 'README.template.md'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, encoding='utf-8')


def files():
    listed = git('ls-files', '-z', '--cached', '--others', '--exclude-standard').stdout
    return [ROOT / name for name in listed.split('\0') if name and ((ROOT / name).exists() or (ROOT / name).is_symlink())]


def shown(path):
    """The file's name in the repository, with / on Windows too."""
    return PurePosixPath(path.relative_to(ROOT).as_posix())


def words(markdown):
    """How many words a README has outside its code blocks, which is how the directory counts."""
    return len(re.findall(r"\w[\w'-]*", re.sub(r'^```.*?^```', '', markdown, flags=re.S | re.M)))


def errors():
    for place, refused, kind in check_hook.findings(ROOT):
        if refused:
            yield f"hooks: {place}: {kind}. Claude's directory refuses that"
    status, problems = shared.compare(ROOT)
    if status != shared.MISSING_ENGINE:   # the tests compare too, and they need the engine
        yield from problems
    tracked = files()
    folders = {parent for path in tracked for parent in path.relative_to(ROOT).parents}
    if len(tracked) + len(folders) > 512:   # the portal has counted folders as files before
        yield f'{len(tracked)} files and {len(folders)} folders, over 512 together'
    missing = [name for name in MUST if not (ROOT / name).is_file()]
    yield from (f'{name} is missing' for name in missing)
    for path in tracked:
        yield from in_file(path, shown(path))
    if 'README.md' not in missing and words((ROOT / 'README.md').read_text(encoding='utf-8')) < 40:
        yield 'README.md: under 40 words outside code blocks'
    # The directory wants packages from PyPI. The engine is Atlan's own, from the releases of Analytics Agent.
    sources = set(re.findall(r'(?:registry|url|git|path|directory) = "([^"]+)"', (ROOT / 'uv.lock').read_text(encoding='utf-8')))
    yield from (f'uv.lock: {source} is neither PyPI nor the engine' for source in sorted(sources)
                if not source.startswith(('https://pypi.org/simple', 'https://files.pythonhosted.org/')) and not ENGINE.fullmatch(source))
    if MANIFEST not in missing:
        yield from in_manifests(read(ROOT / MANIFEST))
    skills = [path for path in (ROOT / 'skills').glob('*') if path.is_dir()]
    if not skills:
        yield 'skills/: no skill in it'
    for skill in skills:
        yield from in_skill(skill)
    yield from in_evals()


def in_file(path, name):
    if path.is_symlink():
        yield f'{name}: no links'
        return
    if any(part.lower() in LITTER for part in name.parts):
        yield f'{name}: a system file, which the directory blocks'
        return
    if path.name == '.gitattributes':
        yield f'{name}: the directory may refuse a repository whose file contents git rewrites'
    data = path.read_bytes()
    text = data.decode('utf-8', 'ignore')
    if path.suffix not in IMAGES:
        if SECRETS.search(text):
            yield f'{name}: looks like it holds a credential'
        if len(data) >= 256 * 1024 or b'\0' in data:
            yield f'{name}: over 256 KB or not text'
        if path.name in PACKAGES or name.parts[0] == 'bin':
            yield f'{name}: the directory refuses or holds this file'
        # What a person or their agent is told to run. The tests and tools are for people who work on the plugin.
        told = name.parts[0] == 'skills' or path.name in ('README.md', TEMPLATE_README, 'CONNECTORS.md', 'llms.txt')
        if name.parts[0] == 'skills':
            for number, line in enumerate(text.splitlines(), 1):
                if HIDES.search(line) and '<!-- not hidden from the person:' not in line:
                    yield f'{name}:{number}: tells the agent to keep something from the person. Say what to do instead'
        if name.parts[0] not in ('tests', 'tools', 'evals', '.github') and path.name not in ('AGENTS.md', 'CONTRIBUTING.md'):
            way_out = WIDENS.search(re.sub(r'\s+', ' ', text))
            if way_out:
                yield f'{name}: {way_out[0][:120]!r} leads out of the sandbox. Say what was stopped, and what works without it'
        found = DOWNLOADS.search(text) if told else None
        if found:
            yield f'{name}: {found[0]!r} reads as a download or an undeclared server'
    if path.suffix == '.json':
        try:
            json.loads(text)
        except ValueError as problem:
            yield f'{name}: not valid JSON ({problem})'
    if path.suffix == '.md':
        prose = re.sub(r'```.*?```|`[^`\n]*`', '', text, flags=re.S)
        for link in re.findall(r'\]\(([^)\s]+)\)', prose):
            if re.match(r'https?:|mailto:|#', link):   # an address is no file name, and Windows refuses to resolve one
                continue
            target = (path.parent / unquote(link.split('#')[0])).resolve()
            if not target.exists() or not target.is_relative_to(ROOT):
                yield f'{name}: dead link, or one that leaves the plugin: {link}'


def in_manifests(manifest):
    absent = [name for name in (*CATALOGUES, *OTHERS) if not (ROOT / name).is_file()]
    yield from (f'{name} is missing' for name in absent)
    if absent:
        return
    for name in CATALOGUES:
        entry, = read(ROOT / name)['plugins']
        yield from (f'{name}: {key} differs from {MANIFEST}' for key in ('name', 'displayName', 'description')
                    if entry.get(key, manifest[key]) != manifest[key])
        source = entry['source']
        # Cursor can only name a folder. The other catalogues point to the released version.
        if 'cursor' not in name and (not isinstance(source, dict) or source.get('ref') != 'stable'):
            yield f'{name}: point the plugin at the stable branch'
    for name in OTHERS:
        other = read(ROOT / name)
        yield from (f'{name}: {key} differs from {MANIFEST}' for key in SHARED if other.get(key) != manifest.get(key))
    listing = read(ROOT / 'plugin.json').get('extensions', {}).get('com.openai', {}).get('interface')
    if not listing or listing != read(ROOT / OTHERS[1]).get('interface'):
        yield f'{OTHERS[1]}: interface differs from plugin.json'


def in_skill(skill):
    page = skill / 'SKILL.md'
    if not page.is_file():
        yield f'{skill.name}: SKILL.md is missing'
        return
    front = re.match(r'---\n(.*?)\n---\n', page.read_text(encoding='utf-8'), re.S)
    name = front and re.search(r'^name: *"?([^"\n]+?)"? *$', front[1], re.M)
    if not name or name[1] != skill.name:
        yield f'{skill.name}: the name in SKILL.md must be the name of its folder'
    found = front and re.search(r'^description: "?(.+?)"?$', front[1], re.M)
    if not found or len(found[1]) > 250 or not re.search(r'\bUse (?:when|for)\b', found[1]):
        yield f'{skill.name}: describe it in at most 250 characters, with "Use when"'


def in_evals():
    for name in KEPT_EVALS:
        if not (ROOT / 'evals' / name / 'prompt.md').is_file():
            yield f'evals/{name}: keep this eval, and fit its question to the plugin'
    for prompt in sorted((ROOT / 'evals').glob('*/prompt.md')):
        case = prompt.parent.name
        front = re.match(r'---\n(.*?)\n---\n', prompt.read_text(encoding='utf-8'), re.S)
        if not front or not all(re.search(rf'^{key}: *\S', front[1], re.M) for key in ('max_turns', 'allowed_tools')):
            yield f'evals/{case}/prompt.md: set max_turns and allowed_tools'
        graders = {path: path.read_text(encoding='utf-8') for path in sorted((prompt.parent / 'graders').glob('*.md'))}
        if not graders:
            yield f'evals/{case}: no grader'
        for path, text in graders.items():
            if re.search(r'^type: *llm\b', text, re.M) and not (re.search(r'\bPass if\b', text) and re.search(r'\bFail\b', text)):
                yield f'evals/{case}/graders/{path.name}: say when it passes and when it fails'
        if case == 'no-skill-on-unrelated' and not any(re.search(r'^max: *0 *$', text, re.M) for text in graders.values()):
            yield f'evals/{case}: one grader must allow no skill at all (max: 0)'


def leftovers():
    """What is left of the template. The tools and tests work in any plugin, so nothing in them counts."""
    if (ROOT / TEMPLATE_README).exists():
        yield f'{TEMPLATE_README}: make it your README.md'
    for path in files():
        name = shown(path)
        if path.is_symlink() or path.suffix in IMAGES - {'.svg'} or name.parts[0] in ('tools', 'tests'):
            continue
        text = path.read_text(encoding='utf-8', errors='ignore')
        seen = set()
        for found in LEFTOVERS.finditer(text):
            value = ' '.join(found[0].split())
            if value not in seen:
                seen.add(value)
                yield f'{name}:{text.count(chr(10), 0, found.start()) + 1}: still to replace: {value}'


def main(arguments):
    if arguments not in ([], ['--release']):
        print(__doc__)
        return 2
    problems = [*errors(), *(leftovers() if arguments else ())]
    print('\n'.join(problems) or 'ok')
    return int(bool(problems))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
