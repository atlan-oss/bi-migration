"""Asking Power BI for a report's own numbers: where the sign-in's token goes, what is asked, and what a refusal says. Nothing leaves the
computer: a stand-in answers in place of Microsoft."""
import json
from pathlib import Path
import unittest

from packages import run_probe

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/migrate/scripts'
WORKSPACE, REPORT, MODEL = ('0a1b2c3d-0000-4000-8000-00000000000%d' % number for number in (1, 2, 3))
PROGRAM = f'''
import io, json, sys, urllib.error
sys.path.insert(0, {str(SCRIPTS)!r})
import power_bi_numbers as numbers
from metrics_agent_powerbi import pbi_definition_extract as power_bi
answers, sent = json.loads(sys.argv[1]), []
numbers.time.sleep = power_bi.time.sleep = lambda seconds: None

class Reply(io.BytesIO):
    status, headers = 200, {{}}

def stand_in(request, timeout):
    sent.append([request.get_method(), request.full_url, json.loads(request.data) if request.data else None, request.get_header("Authorization")])
    status, body = answers.pop(0)
    if status != 200:
        raise urllib.error.HTTPError(request.full_url, status, "", {{}}, io.BytesIO(json.dumps(body).encode()))
    return Reply(json.dumps(body).encode())

power_bi._open = stand_in
try:
    got = numbers.ask(power_bi.FabricClient("the-token"), "https://app.powerbi.com/groups/{WORKSPACE}/reports/{REPORT}", ["EVALUATE one", "EVALUATE two"])
except power_bi.ApiError as error:
    got = numbers.WHY.get(error.status, str(error))
print(json.dumps([got, sent]))
'''
ABOUT = [200, {'datasetId': MODEL}]
ROWS = [200, {'results': [{'tables': [{'rows': [{'[id]': 'n1', '[total]': 5}]}]}]}]


class PowerBiNumbersTest(unittest.TestCase):
    def ask(self, *answers):
        done = run_probe(PROGRAM, json.dumps(answers), text=True)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def test_each_query_goes_to_the_reports_own_model(self):
        got, sent = self.ask(ABOUT, ROWS, ROWS)
        self.assertEqual([{'rows': [{'[id]': 'n1', '[total]': 5}]}] * 2, got)
        api = 'https://api.powerbi.com/v1.0/myorg/groups/' + WORKSPACE
        self.assertEqual([['GET', f'{api}/reports/{REPORT}'], ['POST', f'{api}/datasets/{MODEL}/executeQueries'], ['POST', f'{api}/datasets/{MODEL}/executeQueries']],
                         [each[:2] for each in sent])
        self.assertEqual({'queries': [{'query': 'EVALUATE one'}], 'serializerSettings': {'includeNulls': True}}, sent[1][2])
        self.assertEqual({'Bearer the-token'}, {each[3] for each in sent})

    def test_a_model_in_another_workspace(self):
        other = WORKSPACE.replace('1', '9')
        _, sent = self.ask([200, {'datasetId': MODEL, 'datasetWorkspaceId': other}], ROWS, ROWS)
        self.assertIn(f'/groups/{other}/datasets/{MODEL}/', sent[1][1])

    def test_one_formula_that_power_bi_refuses_leaves_the_others(self):
        got, _ = self.ask(ABOUT, [400, {'error': {'code': 'DatasetExecuteQueriesError', 'message': 'no such measure'}}], ROWS)
        self.assertIn('error', got[0])
        self.assertIn('rows', got[1])

    def test_no_permission_says_which(self):
        self.assertIn('Build permission', self.ask(ABOUT, [403, {'error': {'code': 'Forbidden'}}])[0])


if __name__ == '__main__':
    unittest.main()
