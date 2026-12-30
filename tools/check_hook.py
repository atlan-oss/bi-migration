#!/usr/bin/env python3
"""What Claude's directory refuses in the shell that a plugin's hooks run. Standard library only.

    check_hook.py [folder of a plugin | hooks.json | script.sh] ...

It reads each hook's command, and each shell script in the plugin that a command runs. REFUSED stops the check. HELD is what a person at the
directory may look at, and doesn't stop it.

The rules are from https://claude.com/docs/plugins/pre-submission-checklist and from what the directory's Validate button said about our own
plugins. That button knows more: how it reads a script isn't public, its rules change, and a security scan follows after it. So a plugin that
passes here can still be refused there.
"""
import json
import re
import sys
from pathlib import Path

ROOT = '${CLAUDE_PLUGIN_ROOT}'
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh'}
LANGUAGES = {'python', 'python3', 'node', 'perl', 'ruby', 'php', 'osascript', 'deno', 'bun'}
LAUNCHERS = {'npx', 'bunx', 'uvx', 'pipx', 'pnpx'}
INSTALLERS = {'npm', 'pnpm', 'yarn', 'pip', 'pip3', 'uv', 'brew', 'apt', 'apt-get', 'gem', 'cargo', 'go', 'git'}
FETCHES = {'install', 'i', 'ci', 'add', 'dlx', 'exec', 'config', 'set', 'clone', 'run', 'get', 'pip', 'tool'}
WRAPPERS = {'command', 'env', 'exec', 'nohup', 'time', 'sudo', 'builtin'}
BEFORE = {'if', 'then', 'elif', 'else', 'do', 'while', 'until', '!', '{', '}', 'fi', 'done', 'esac', 'time'}


class Word:
    def __init__(self, line):
        self.line, self.text, self.variables, self.computed, self.wildcard, self.quoted = line, '', [], False, False, False


class Shell:
    """Splits a script into its simple commands. It knows quotes, comments, tests, `case` and what stands inside $( )."""

    def __init__(self, text):
        self.text, self.at, self.line = text, 0, 1
        self.commands, self.written, self.found, self.pending = [], set(), [], []
        self.block(None)

    def look(self, count=1):
        return self.text[self.at:self.at + count]

    def step(self, count=1):
        taken = self.look(count)
        self.at += count
        self.line += taken.count('\n')
        return taken

    def note(self, kind, line=None):
        self.found.append((line or self.line, kind))

    def skip_to(self, end):
        """Past the next `end` that isn't quoted. What stands inside is read for its substitutions only."""
        while self.at < len(self.text) and not self.text.startswith(end, self.at):
            if self.look() in '\'"$`\\':
                self.piece(Word(self.line))
            else:
                self.step()
        self.step(len(end))

    def arithmetic(self):
        """Past (( ... )), with brackets of its own inside."""
        self.step(2)
        depth = 2
        while depth and self.at < len(self.text):
            if self.look() in '\'"$`\\':
                self.piece(Word(self.line))
            else:
                depth += {'(': 1, ')': -1}.get(self.step(), 0)

    def block(self, end):
        words, choosing = [], False   # choosing: at the patterns of a `case`
        while self.at < len(self.text):
            here = self.look()
            if self.look(2) == '\\\n':
                self.step(2)
            elif here in ' \t':
                self.step()
            elif here == '#':
                while self.at < len(self.text) and self.look() != '\n':
                    self.step()
            elif here == end and not choosing:
                self.step()
                self.done(words)
                return
            elif here == ')':   # the end of a pattern in a `case`
                self.step()
                words, choosing = [], False
            elif choosing and here in '|(':
                self.step()
            elif here in '\n;&|':
                closes = self.look(2) == ';;'
                self.step()
                if here == '\n':
                    self.here_documents()
                if not choosing:
                    self.done(words)
                    words = []
                if closes:
                    self.step()
                    choosing = True
            elif self.look(2) == '((' and not words:
                self.arithmetic()
            elif here == '(' and not words:
                self.step()
                self.block(')')
            elif here == '(':   # name(): a function
                self.step(2)
                words = []
            elif here in '<>':
                self.redirect(words)
            else:
                word = self.word()
                if choosing and word.text == 'esac' and not words:
                    choosing = False
                elif word.text == '[[' and not word.quoted:
                    self.skip_to(']]')
                    words = []
                elif not choosing and not words and word.text in BEFORE and not word.quoted:
                    pass
                else:
                    words.append(word)
                if word.text == 'in' and words[0].text == 'case' and len(words) == 3:
                    words, choosing = [], True
        self.done(words)

    def redirect(self, words):
        line, sign = self.line, self.step()
        while self.look() in ('<', '>', '&', '|') and self.look():
            sign += self.step()
        if words and words[-1].text.isdigit():
            words.pop()
        if self.look() == '(':
            self.step()
            self.note('a program in place of a file, <( )', line)
            self.block(')')
            return
        if sign.startswith('<<'):
            self.note('a here-string' if sign == '<<<' else 'a here-document', line)
            if sign == '<<' and self.look() == '-':
                self.step()
        while self.look() in (' ', '\t'):
            self.step()
        target = self.word()
        if sign == '<<':
            self.pending.append(target.text)
        elif '>' in sign and target.text not in ('/dev/null', '') and not target.text.isdigit():
            self.written.add(target.text)

    def here_documents(self):
        for end in self.pending:
            while self.at < len(self.text):
                until = self.text.find('\n', self.at)
                until = len(self.text) if until < 0 else until
                line = self.text[self.at:until]
                self.step(until - self.at + 1)
                if line.strip('\t') == end:
                    break
        self.pending = []

    def word(self):
        word = Word(self.line)
        while self.at < len(self.text):
            here = self.look()
            if here in ' \t\n;&|<>)' or (here == '(' and not word.text.endswith('=')):
                break
            if here == '(':   # a list of values: name=( ... )
                self.step()
                self.skip_to(')')
            else:
                self.piece(word)
        return word

    def piece(self, word, inside=False):
        here = self.look()
        if here == "'" and not inside:
            self.step()
            word.quoted = True
            while self.at < len(self.text) and self.look() != "'":
                word.text += self.step()
            self.step()
        elif here == '"' and not inside:
            self.step()
            word.quoted = True
            while self.at < len(self.text) and self.look() != '"':
                self.piece(word, inside=True)
            self.step()
        elif here == '\\':
            word.text += self.step(2)[1:]
        elif self.look(3) == '$((':
            self.step()
            self.arithmetic()
            word.text += '0'
        elif self.look(2) == '$(' or here == '`':
            word.computed = True
            word.text += '$(...)'
            self.note('a command inside a command, $( )')
            self.step(2 if here == '$' else 1)
            self.block(')' if here == '$' else '`')
        elif self.look(2) == '${':
            start = self.at
            self.step(2)
            self.skip_to('}')
            name = self.text[start:self.at]
            word.variables.append(name)
            word.text += name
        elif here == '$' and re.match(r'\$(\w+|[@*#?$!-])', self.text[self.at:self.at + 80]):
            name = self.step(len(re.match(r'\$(\w+|[@*#?$!-])', self.text[self.at:self.at + 80])[0]))
            word.variables.append(name)
            word.text += name
        else:
            word.wildcard = word.wildcard or not inside and here in '*?['
            word.text += self.step()

    def done(self, words):
        while words and re.match(r'\w+\+?=', words[0].text):
            words = words[1:]
        if words and words[0].text in ('for', 'select'):
            if any(word.wildcard for word in words):
                self.note('a loop over a wildcard', words[0].line)
            return
        if words and words[0].text not in ('case', 'function', 'in'):
            self.commands.append(words)


def own(word):
    """A path in full from the plugin's folder, which the directory can follow."""
    return word.variables == [ROOT] and word.text.startswith(ROOT + '/') and not word.computed and not word.wildcard


def in_command(words, written):
    """(refused, what it is) for one simple command."""
    while len(words) > 1 and words[0].text in WRAPPERS:
        words = words[1:]
        while len(words) > 1 and re.match(r'-|\w+=', words[0].text):
            words = words[1:]
    program, rest = words[0], words[1:]
    name = program.text.rsplit('/', 1)[-1]
    texts = [word.text for word in rest]
    if (program.variables or program.computed) and not own(program):
        yield True, f'the program is only known when the line runs: {program.text}'
        return
    if name in ('eval', 'source', '.'):
        yield True, f'{name}: runs text or a file that has to be worked out'
    if name in SHELLS | LANGUAGES:
        file = next((word for word in rest if not word.text.startswith('-')), None)
        inline = r'-[a-zA-Z]*c' if name in SHELLS else r'-[a-zA-Z]*[ce]|--eval|--print'
        if any(re.fullmatch(inline, text) for text in texts):
            yield True, f'an inline program: {name} {texts[0]}'
        elif file is None:
            yield True, f'{name} runs what it is given'
        elif not own(file):
            yield True, f'{name} runs a file whose path is not written from {ROOT}: {file.text}'
        else:
            yield False, f'calls another file: {file.text}'
    elif '/' in program.text and not program.text.startswith(('/usr/bin/', '/bin/')):
        yield not own(program), f'calls another file: {program.text}'
    if name in LAUNCHERS or name in INSTALLERS and FETCHES & set(texts):
        yield True, f'downloads code or changes how it is installed: {" ".join([name, *texts[:2]])}'
    if name == 'awk' or name in ('jq', 'sed') and any(len(text) > 60 for text in texts):
        yield False, f'an inline program: {name}'
    if name in ('find', 'xargs') and (name == 'xargs' or {'-exec', '-execdir', '-ok'} & set(texts)):
        yield True, f'{name} starts another program'
    for word in words:
        if word.text in written and (word is program or name in SHELLS | LANGUAGES | {'source', '.'}):
            yield True, f'writes a file and then runs it: {word.text}'


def in_script(text):
    """(line, refused, what it is) for each finding in a shell script."""
    shell = Shell(text.replace('\r\n', '\n'))
    found = [(line, 'here-' in kind or '<( )' in kind, kind) for line, kind in shell.found]
    found += [(words[0].line, refused, kind) for words in shell.commands for refused, kind in in_command(words, shell.written)]
    yield from sorted(found, key=lambda one: one[0])


def in_hook(command):
    """(refused, what it is) for the command of a hook, where the directory allows nothing but paths from the plugin's folder."""
    shell = Shell(command)
    yield from ((True, kind) for _, kind in shell.found)
    for words in shell.commands:
        yield from in_command(words, shell.written)
        for word in words:
            if [name for name in word.variables if name != ROOT]:
                yield True, f'another variable than {ROOT}: {word.text}'
            if word.wildcard:
                yield True, f'a wildcard: {word.text}'
            if '..' in word.text.split('/'):
                yield True, f'a path that climbs out of the plugin: {word.text}'


def in_hooks(path):
    """(place, refused, what it is) for a hooks.json and the scripts in the plugin that it runs."""
    plugin, seen = path.parent.parent, set()

    def files(place, text):
        """The scripts that a command or another script names, each once, and what they run in turn."""
        for name in re.findall(re.escape(ROOT) + r'/([^\s"\']+)', text):
            if name in seen:
                continue
            seen.add(name)
            script = plugin / name
            if script.suffix == '.sh' and script.is_file():
                inside = script.read_text(encoding='utf-8')
                yield from ((f'{name}:{line}', refused, kind) for line, refused, kind in in_script(inside))
                yield from files(name, inside)
            elif text is command:
                yield (place, True, f'runs a file that is not there: {name}') if not script.is_file() else (
                    name, False, 'not a shell script, so the directory does not read it')

    for event, groups in json.loads(path.read_text(encoding='utf-8')).get('hooks', {}).items():
        for hook in (hook for group in groups for hook in group.get('hooks', [])):
            parts = [hook.get('command', ''), *hook.get('args', [])]
            command = parts[0] if len(parts) == 1 else ' '.join(f'"{part}"' for part in parts)
            for refused, kind in in_hook(command):
                if 'calls another file' not in kind:
                    yield f'{path.name}, {event}', refused, kind
            yield from files(f'{path.name}, {event}', command)


def findings(path):
    if path.is_dir():
        hooks = path / 'hooks/hooks.json'
        yield from in_hooks(hooks) if hooks.is_file() else ()
    elif path.suffix == '.json':
        yield from in_hooks(path)
    else:
        for line, refused, kind in in_script(path.read_text(encoding='utf-8')):
            yield f'{path.name}:{line}', refused, kind


def main(arguments):
    if any(name.startswith('-') for name in arguments):
        print(__doc__)
        return 2
    stop = False
    for path in map(Path, arguments or [Path(__file__).resolve().parents[1]]):
        held = {}
        for place, refused, kind in dict.fromkeys(findings(path)):
            if refused:
                print(f'REFUSED {place}: {kind}')
                stop = True
            else:
                held.setdefault((place.rsplit(':', 1)[0], kind), []).append(place.rsplit(':', 1)[-1])
        for (name, kind), lines in held.items():
            print(f'held    {name}: {kind}, line {", ".join(lines)}' if name != lines[0] else f'held    {name}: {kind}')
    print('REFUSED: fix these before you submit' if stop else 'ok: nothing here that we know the directory refuses')
    return int(stop)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
