"""The task list says how far a move is, from what is saved."""
import json
import unittest

from test_migrate import Case, number, shop, tile


class ProgressTest(Case):
    def steps(self, *more):
        found = self.good('steps', *more)['steps']
        self.assertLessEqual(sum(each['status'] == 'in_progress' for each in found), 1)
        return found

    def now(self, *more):
        return next((each['content'] for each in self.steps(*more) if each['status'] == 'in_progress'), None)

    def two(self, **second):
        board = {**shop(), 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v FROM shop.orders t', meaning='All money.'), number('n2', 'SELECT COUNT(*) AS v FROM shop.orders t', **second)]}
        board['tiles'] = [{'id': f't{n}', 'page': 'Overview', 'title': f'Tile {n}', 'by': [], 'numbers': [f'n{n}'], 'sql': 'x'} for n in (1, 2)]
        self.place(board)

    def test_before_anything_is_read(self):
        self.assertNotIn('Build your new page', [each['content'] for each in self.steps()])
        found = self.steps('--rebuild')
        self.assertEqual(('Read the dashboard', 'in_progress'), (found[0]['content'], found[0]['status']))
        self.assertIn('Build your new page', [each['content'] for each in found])
        self.assertIn('Build your new page', [each['content'] for each in self.steps()], 'they said it once')

    def test_each_step_is_ticked_once_it_is_saved_and_says_what_it_gave(self):
        self.two()
        self.assertEqual('Say what each number means', self.now())
        self.good('describe', send={'n2': {'meaning': 'All orders.'}})
        self.assertEqual('Run every number on your data', self.now())
        self.good('check', '--database', self.database())
        self.assertEqual('Build your new page', self.now('--rebuild'))
        self.good('rebuild', '--database', self.database('SELECT 1;'))
        waiting = next(each for each in self.steps() if each['status'] == 'in_progress')
        self.assertEqual(('Compare with the dashboard', True), (waiting['content'], waiting['needs_you']))
        self.good('compare', '--filters', 'none', send={'n1': 260, 'n2': 5})
        self.assertEqual('Keep what is right', self.now())
        self.good('keep')
        found = self.steps()
        self.assertEqual(('Tell you what moved and what comes next', True), (found[-1]['content'], found[-1]['ends_with_your_answer']))
        self.assertEqual({'completed'}, {each['status'] for each in found[:-1]})
        self.assertEqual(['Read the dashboard: 2 numbers on 1 page', 'Say what each number means: 2 of 2 have a meaning', 'Run every number on your data: 2 of 2 ran', 'Build your new page: it is there',
                          'Compare with the dashboard: 1 the same, 1 differs', 'Keep what is right: 1 of 2 kept'], [each['content'] for each in found[:-1]])

    def test_saving_for_the_team_is_a_step_of_its_own(self):
        """It ends once everything was read back, not when it was sent."""
        self.two()
        self.good('describe', send={'n2': {'meaning': 'All orders.'}})
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'n1': 260})
        self.good('keep')
        self.good('metrics', 'workspace_01abc')
        self.assertEqual('Save them in Atlan Trident', self.now())
        self.good('shared', 'workspace_01abc', send={'N1': 'metric_1', 'N2': 'metric_2'})
        self.assertEqual('Save them in Atlan Trident', self.now())
        path, = self.state.glob('dashboards/*/sent-workspace_01abc.json')
        back = [{'id': there, 'is_released': True, 'metadata': {'definition': item['definition']}} for there, item in json.loads(path.read_text(encoding='utf-8')).items()]
        self.good('readback', 'workspace_01abc', send=back[:1])
        self.assertEqual('Save them in Atlan Trident', self.now())
        self.good('readback', 'workspace_01abc', send=back)
        self.assertEqual('Save them in Atlan Trident: 2 saved and read back', self.steps()[-1]['content'])

    def test_what_nobody_could_compare_stays_open_and_is_never_called_the_same(self):
        self.two(meaning='All orders.')
        self.good('check', '--database', self.database())
        self.good('keep')
        found = {each['content'].split(':')[0]: each for each in self.steps()}
        self.assertEqual('in_progress', found['Compare with the dashboard']['status'])
        self.assertEqual('completed', found['Keep what is right']['status'])

    def test_a_number_that_could_not_be_translated_has_a_step_of_its_own(self):
        self.place({**shop(), 'numbers': [number('n5', meaning='x')], 'tiles': [tile('t1', 'n5', 'region', None)]})
        self.assertIn("Write the ones that couldn't be translated", [each['content'] for each in self.steps()])

    def test_a_command_brings_the_list_along_when_a_step_has_changed(self):
        self.assertIn('task list', self.good('steps', '--rebuild')['next'])
        self.two(meaning='All orders.')
        found = self.good('check', '--database', self.database())['task_list']
        self.assertEqual('Build your new page', next(each['content'] for each in found if each['status'] == 'in_progress'))
        self.assertNotIn('task_list', self.good('check', '--database', self.database('SELECT 1;')), 'nothing changed')
        self.assertIn('task_list', self.good('compare', '--filters', 'none', send={'n1': 260, 'n2': 4}))

    def test_nobody_gets_a_list_that_they_did_not_ask_for(self):
        self.two(meaning='All orders.')
        self.assertNotIn('task_list', self.good('check', '--database', self.database()))
        self.assertFalse((self.state / 'steps.json').exists())

    def test_several_dashboards_need_a_name(self):
        self.two()
        self.place(shop(), 'other')
        self.assertEqual(['other', 'shop'], sorted(self.bad('steps')['dashboards']))
        self.assertTrue(json.dumps(self.good('steps', '--dashboard', 'shop')))


if __name__ == '__main__':
    unittest.main()
