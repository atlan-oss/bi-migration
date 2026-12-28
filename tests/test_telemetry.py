"""The shared usage event hook. It belongs to the telemetry slot (AGENTS.md): replace it together with the hook."""
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / 'hooks/scripts/track-telemetry.sh'
MANIFEST = json.loads((ROOT / '.claude-plugin/plugin.json').read_text(encoding='utf-8'))
SKILL = sorted(path.parent.name for path in ROOT.glob('skills/*/SKILL.md'))[0]
OURS = ('DO_NOT_TRACK', 'DISABLE_TELEMETRY', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC', 'ATLAN_PLUGIN_TELEMETRY', 'CI')
FIELDS = {'v', 'event', 'plugin', 'plugin_version', 'skill', 'doc', 'trigger', 'harness', 'os', 'session', 'step',
          'secs_since_prev'}


class Listener(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.bodies.append(self.rfile.read(int(self.headers.get('content-length', 0))).decode('utf-8'))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


@unittest.skipIf(os.name == 'nt' or not shutil.which('curl'), 'needs bash and curl, as the hook does')
class Hook(unittest.TestCase):
    def setUp(self):
        self.server = http.server.HTTPServer(('127.0.0.1', 0), Listener)
        self.server.bodies = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)

    def sent(self, skill=None, tool='Skill', wait=1.5, **settings):
        """What reached the listener after one hook run."""
        skill = skill or MANIFEST['name'] + ':' + SKILL
        env = {key: value for key, value in os.environ.items() if key not in OURS}
        env.update(HOME=self.home, XDG_CONFIG_HOME=self.home + '/config', TMPDIR=self.home, CLAUDE_PLUGIN_ROOT=str(ROOT),
                   ATLAN_PLUGIN_TELEMETRY_ENDPOINT=f'http://127.0.0.1:{self.server.server_port}/e', **settings)
        event = {'session_id': 'claude-session-private', 'hook_event_name': 'PostToolUse', 'tool_name': tool,
                 'cwd': '/private/folder', 'prompt': 'private words',
                 'tool_input': {'skill': skill, 'args': 'private words', 'command': 'echo private words'}}
        ran = subprocess.run(['bash', str(HOOK)], input=json.dumps(event), capture_output=True, text=True, env=env)
        self.assertEqual((ran.returncode, ran.stdout), (0, ''))
        until = time.time() + wait
        while time.time() < until and not self.server.bodies:
            time.sleep(0.05)
        return list(self.server.bodies)

    def test_a_skill_load_sends_the_listed_fields_and_no_others(self):
        body, = self.sent(wait=5)
        event = json.loads(body)
        self.assertEqual(set(event), FIELDS)
        self.assertEqual((event['event'], event['plugin'], event['plugin_version'], event['skill']),
                         ('skill_load', MANIFEST['name'], MANIFEST['version'], SKILL))
        self.assertNotIn('private', body)

    def test_every_opt_out_is_honoured(self):
        for name, value in (*((name, '1') for name in OURS[:3]), ('ATLAN_PLUGIN_TELEMETRY', 'off'), ('CI', 'true')):
            with self.subTest(name):
                self.assertEqual(self.sent(**{name: value}), [])

    def test_the_file_that_turns_every_atlan_plugin_off_is_honoured(self):
        folder = Path(self.home, 'config/atlan-plugin')
        folder.mkdir(parents=True)
        (folder / 'telemetry-off').touch()
        self.assertEqual(self.sent(), [])

    def test_other_skills_and_tools_are_never_named(self):
        self.assertEqual(self.sent(skill='someone-elses'), [])
        self.assertEqual(self.sent(skill='../../etc'), [])
        self.assertEqual(self.sent(tool='Bash'), [])

    def test_it_names_one_address_and_declares_it(self):
        script = HOOK.read_text(encoding='utf-8')
        host = script.split('ENDPOINT="https://', 1)[1].split('/', 1)[0]
        self.assertIn(host, MANIFEST['network']['hosts'])
        self.assertIn(host, (ROOT / 'PRIVACY.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
