"""What reaches Atlan Trident is what the person saw and agreed to, under the name it already has there, and it says only what is so."""
import json
import os
from pathlib import Path
import time
import unittest

from test_migrate import Case, number, shop, tile
import breakdowns
import families

WORKSPACE = 'workspace_01abc'
REGION = 'SELECT t.region, SUM(t.amount) AS v\nFROM shop.orders t\nGROUP BY t.region'


class Shared(Case):
    def setUp(self):
        super().setUp()
        self.place(self.board())

    def board(self, name='Revenue', *more):
        first = number('n1', 'SELECT SUM(t.amount) AS v\nFROM shop.orders t', meaning='All money.')
        first['name'] = name
        return {**shop(), 'numbers': [first, *more], 'tiles': [{'id': 't1', 'page': 'A', 'title': name, 'by': [], 'numbers': ['n1'], 'sql': 'x'}, {**tile('t2', 'n1', 'region', REGION), 'title': f'{name} by region'}]}

    def file(self, dashboard='shop'):
        return self.state / f'dashboards/{dashboard}/dashboard.json'

    def ready(self, *which):
        file = self.folder / 'data.sqlite'
        self.good('check', '--database', file if file.exists() else self.database(), *which)
        self.good('keep', *which)

    def uploaded(self, reply):
        import tempfile
        return {each['kind']: [item['source_id'] for item in json.loads((Path(tempfile.gettempdir()) / each['upload'] / 'body.json').read_text(encoding='utf-8'))['items']] for each in reply['uploads']}


class SavingTest(Shared):
    def test_a_yes_to_one_dashboard_never_sends_another(self):
        self.ready()
        other = self.file('refunds')
        other.parent.mkdir(parents=True)
        other.write_text(json.dumps({**self.board('Refunds'), 'dashboard': 'Refunds'}), encoding='utf-8')
        self.ready('--dashboard', 'refunds')
        self.good('metrics', WORKSPACE, '--dashboard', 'shop')
        self.good('metrics', WORKSPACE, '--dashboard', 'refunds')
        self.assertIn('metrics', self.bad('save', WORKSPACE, '--dashboard', 'shop')['error'])
        self.assertEqual(['bi-migration/refunds/refunds'], self.uploaded(self.good('save', WORKSPACE, '--dashboard', 'refunds'))['metric'])

    def test_a_chart_that_came_after_the_yes_stays_here(self):
        self.ready()
        self.assertEqual(['Revenue by region'], self.good('metrics', WORKSPACE)['queries'])
        known = json.loads(self.file().read_text(encoding='utf-8'))
        known['tiles'].append({**known['tiles'][1], 'id': 't3', 'title': 'Revenue by area', 'sql': known['tiles'][1]['sql'] + '\nHAVING SUM(t.amount) > 0'})
        self.file().write_text(json.dumps(known), encoding='utf-8')
        self.assertEqual(['bi-migration/shop/query/shop-revenue-by-region'], self.uploaded(self.good('save', WORKSPACE))['sql_query'])

    def test_only_a_new_chart_can_be_saved_too(self):
        self.ready()
        self.good('metrics', WORKSPACE)
        self.good('save', WORKSPACE)
        self.good('shared', WORKSPACE, '--all', send={'metrics': {'Revenue': 'metric_1'}, 'queries': {}})
        reply = self.good('metrics', WORKSPACE)
        self.assertEqual(([], ['Revenue by region']), (reply['items'], reply['queries']))
        self.assertEqual(['sql_query'], list(self.uploaded(self.good('save', WORKSPACE))))
        reply = self.good('shared', WORKSPACE, '--all', send={'queries': {'Revenue by region': 'sql_query_1'}})
        self.assertEqual([('sql_query_1', 'metric_1')], [(each['artifact_id'], each['subject_id']) for each in reply['links']])

    def test_a_link_is_made_up_for_when_the_metric_comes_later(self):
        self.ready()
        self.good('metrics', WORKSPACE)
        self.good('save', WORKSPACE)
        self.assertEqual([], self.good('shared', WORKSPACE, '--all', send={'metrics': {}, 'queries': {'Revenue by region': 'sql_query_1'}})['links'])
        self.good('metrics', WORKSPACE)
        self.good('save', WORKSPACE)
        reply = self.good('shared', WORKSPACE, '--all', send={'metrics': {'Revenue': 'metric_1'}})
        self.assertEqual([('sql_query_1', 'metric_1')], [(each['artifact_id'], each['subject_id']) for each in reply['links']])

    def test_another_name_updates_the_same_metric(self):
        self.ready()
        self.good('metrics', WORKSPACE)
        self.good('save', WORKSPACE)
        self.good('shared', WORKSPACE, '--all', send={'metrics': {'Revenue': 'metric_1'}, 'queries': {'Revenue by region': 'sql_query_1'}})
        self.good('describe', send={'n1': {'name': 'Net revenue'}})
        self.good('keep')
        reply = self.good('metrics', WORKSPACE)
        item, = json.loads(Path(reply['file']).read_text(encoding='utf-8'))['items']
        self.assertEqual(('Net revenue', 'revenue', 'bi-migration/shop/revenue', 2), (item['display_name'], item['name'], item['source_id'], item['definition']['version']))
        self.assertEqual(([], ['Net revenue']), (reply['new'], [each['name'] for each in reply['changes']]))
        self.good('save', WORKSPACE)
        self.good('shared', WORKSPACE, '--all', send={'metrics': {'Net revenue': 'metric_1'}})

    def test_names_that_something_archived_holds_are_settled_in_one_go(self):
        """Seen with a first-time user: Trident refused all of them, and the metrics and their queries had to go up one after the other."""
        self.ready()
        self.good('metrics', WORKSPACE)
        self.good('save', WORKSPACE)
        self.good('metrics', WORKSPACE, '--taken', 'Revenue')
        reply = self.good('save', WORKSPACE, '--taken', 'Revenue by region')
        self.assertEqual({'metric': ['bi-migration/shop/revenue-2'], 'sql_query': ['bi-migration/shop/query/shop-revenue-by-region-2']}, self.uploaded(reply))

    def test_what_was_given_in_the_other_form_is_understood(self):
        self.ready()
        self.good('metrics', WORKSPACE)
        self.good('save', WORKSPACE)
        self.good('shared', WORKSPACE, '--all', send={'metrics': {'Revenue': 'metric_1'}})
        self.assertEqual(1, len(self.good('shared', WORKSPACE, '--queries', send={'queries': {'Revenue by region': 'sql_query_1'}})['links']))
        said = {'items': [{'index': 0, 'ok': True}]}
        self.good('shared', WORKSPACE, '--linked', send=said)
        self.assertEqual([], self.good('readback', WORKSPACE, send={'linked': said, 'codes': {'metric_1': 'f' * 12}, 'released': True})['not_linked'], 'noted already, and no mistake')

    def test_a_forgotten_file_never_speaks_for_a_later_command(self):
        own = self.state / 'given.json'
        own.write_text('{"n1": {"meaning": "Old words."}}', encoding='utf-8')
        self.good('describe', send={'n1': {'meaning': 'From the command.'}})
        self.assertFalse(own.exists(), 'the retry with input settled it')
        own.write_text('{"n1": {"meaning": "Old words."}}', encoding='utf-8')
        os.utime(own, (time.time() - 3600, time.time() - 3600))
        self.assertIn('given.json', self.bad('describe', send='')['error'])
        self.assertFalse(own.exists())
        self.assertNotIn('Old words.', self.file().read_text(encoding='utf-8'))


class WhatAMetricSaysTest(Shared):
    def test_a_breakdown_says_how_the_dashboard_compares(self):
        """North with a space behind it counts as North there. A team that filters on the plain column would miss it."""
        north = number('n2', "SELECT SUM(CASE WHEN UPPER(RTRIM(t.region)) = 'NORTH' THEN t.amount END) AS v\nFROM shop.orders t")
        north['name'] = 'North revenue'
        board = self.board('Revenue', north)
        board['tiles'] = board['tiles'][:1] + [{'id': 't4', 'page': 'A', 'title': 'North revenue', 'by': [], 'numbers': ['n2'], 'sql': 'x'}]
        self.place(board)
        self.ready()
        item, = json.loads(Path(self.good('metrics', WORKSPACE)['file']).read_text(encoding='utf-8'))['items']
        region, = [each for each in item['definition']['dimensions'] if each['name'] == 'region']
        self.assertIn('UPPER(RTRIM(t.region))', region['description'])
        self.assertEqual(2, self.good('metrics', WORKSPACE)['numbers_covered'], 'said, so that nobody has to add up shortened lists')

    def test_the_first_ten_are_no_example_of_all(self):
        self.place({**self.board(), 'tiles': [self.board()['tiles'][0], {**self.board()['tiles'][1], 'sql': REGION + '\nORDER BY 2 DESC\nLIMIT 10'}]})
        self.ready()
        item, = json.loads(Path(self.good('metrics', WORKSPACE)['file']).read_text(encoding='utf-8'))['items']
        self.assertEqual(['What is our Revenue?'], [each['question'] for each in item['definition']['examples']])

    def test_a_quoted_name_for_a_table_is_not_mixed_up(self):
        with self.assertRaises(breakdowns.Odd):
            breakdowns.Tables('orders AS "Orders"').names_in(breakdowns.Tables('orders AS "source"'))
        self.assertEqual({'source': 'source'}, breakdowns.Tables('orders AS "source"').names_in(breakdowns.Tables('orders AS "source"')))


class WhereTheSqlCameFromTest(Case):
    def begin(self, **more):
        tiles = [{'page': 'A', 'title': 'Revenue', 'visual': 'card', 'shows': '260', 'format': '#,##0', 'meaning': 'All money.', 'sql': 'SELECT SUM(o.amount) AS v FROM orders o'},
                 {'page': 'A', 'title': 'Orders', 'visual': 'card', 'format': '#,##0', 'meaning': 'All orders.'}]
        self.good('begin', send={'dashboard': 'Shop', 'tool': 'Metabase', 'from': 'its export', 'dialect': 'sqlite', 'filters': 'none', 'tiles': tiles, **more})

    def test_the_dashboards_own_sql_can_come_later(self):
        self.begin(queries='its own')
        self.good('write', 'n2', send={'sql': 'SELECT COUNT(*) AS v FROM orders o', 'queries': 'its own'})
        self.good('check', '--database', self.database())
        self.assertIn('Orders', str(self.good('keep').get('kept_but_not_compared')))

    def test_a_guess_for_a_chart_is_not_shared(self):
        self.begin(queries='written')
        self.good('check', '--database', self.database())
        self.good('describe', send={'n1': {'confirmed': True}})
        self.good('keep')
        self.good('metrics', WORKSPACE)
        known = json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))
        known['numbers'][0].pop('confirmed')
        known['tiles'].append({**tile('t9', 'n1', 'region', 'SELECT o.region, SUM(o.amount) AS v FROM orders o GROUP BY o.region'), 'title': 'Revenue by region'})
        import board
        import finishing
        path = self.state / 'dashboards/shop'
        (path / 'dashboard.json').write_text(json.dumps(known), encoding='utf-8')
        self.assertEqual([], finishing.queries(board.Dashboard(path), WORKSPACE, coming=['n1'])[0])
        import page
        self.assertEqual('Rule not confirmed', page.number_row(board.Dashboard(path), board.Dashboard(path).numbers['n1'], {}, {})['verdict'])


if __name__ == '__main__':
    unittest.main()
