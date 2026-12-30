"""Nothing is called done, the same or saved before that is proven. Each of these was said too early once."""
from datetime import date
import json
import os
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import Mock

from test_claude_dashboard import ADDRESS, FILE
from test_migrate import Case, number, shop, tile
from test_rebuild import PageCase
import board as boards
import before_moving
import migrate
import page

OTHER = '/_blob/fedcba9876543210fedcba9876543210'
WORKSPACE = 'workspace_01abc'


class AnotherDatabaseTest(PageCase):
    def setUp(self):
        super().setUp()
        self.data = self.chart('clusteredBarChart')
        self.good('check', '--database', self.data)
        self.good('compare', '--filters', 'none', '--tile', 't2', '--database', self.data, send='region,Revenue\nNorth,150\nEast,60\nSouth,-20\n')

    def other(self):
        path = self.folder / 'other.sqlite'
        with sqlite3.connect(path) as con:
            con.executescript("DROP TABLE IF EXISTS orders; CREATE TABLE orders (region TEXT, amount REAL); INSERT INTO orders VALUES ('North', 999);")
        return path

    def test_a_page_never_mixes_two_databases(self):
        for command in (('rebuild',), ('rebuild', '--claude'), ('compare', '--filters', 'none', '--tile', 't2')):
            error = self.bad(*command, '--database', self.other(), send='region,Revenue\nNorth,999\n')['error']
            self.assertIn('another database', error)
        self.assertFalse(list(self.project.glob('*.html')))

    def test_a_chart_whose_data_changed_since_is_not_the_same(self):
        self.assertIn('1 of these 2 numbers and charts were compared with Power BI and are the same.', self.page())
        self.database("UPDATE orders SET amount = 999 WHERE region = 'North'")
        page = self.page()
        self.assertIn('The same rule as in Power BI, compared on', page)
        self.assertNotIn('The same as in Power BI', page)

    def page(self):
        return Path(self.good('rebuild', '--database', self.data)['file']).read_text(encoding='utf-8')


class TheDateOfADashboardTest(PageCase):
    def setUp(self):
        super().setUp()
        self.data = self.chart('clusteredBarChart')
        self.good('check', '--database', self.data)

    def sentence(self):
        self.good('keep')
        return json.loads((self.state / 'definitions.json').read_text(encoding='utf-8'))['definitions'][0]['checked']

    def page(self):
        return Path(self.good('rebuild', '--database', self.data)['file']).read_text(encoding='utf-8')

    def test_no_filter_says_nothing_about_the_date(self):
        self.good('compare', '--filters', 'none', send={'n1': '£190'})
        self.assertIn('Nobody said when the dashboard was refreshed last', self.sentence())
        self.assertIn('Nobody said when Power BI was refreshed last', self.page())
        self.good('compare', '--filters', 'none', '--refreshed', date.today().isoformat(), send={'n1': '£190'})
        self.assertIn(f'refreshed last on {date.today().day} ', self.sentence())
        self.assertNotIn('Nobody said', self.page())
        self.assertIn('2026-12-29', self.bad('compare', '--filters', 'none', '--refreshed', 'yesterday', send={'n1': '£190'})['error'])

    def test_what_an_earlier_version_compared_was_never_asked_about_a_filter(self):
        self.good('compare', '--filters', 'none', send={'n1': '£190'})
        path = self.state / 'dashboards/shop/dashboard.json'
        known = json.loads(path.read_text(encoding='utf-8'))
        known.pop('asks_about_filters')
        path.write_text(json.dumps(known), encoding='utf-8')
        self.assertIn('filters are not confirmed', self.page())
        self.assertNotIn('The same', self.page())
        self.good('compare', '--filters', 'none', send={'n1': '£190'})
        self.assertIn('1 of these 2 numbers and charts were compared with Power BI and are the same.', self.page())


class OnlyWhatWasComparedTest(PageCase):
    def setUp(self):
        super().setUp()
        self.data = self.chart('clusteredBarChart', rows=(('North', 100), ('East', 60), ('South', 40), ('West', 10)))
        self.good('check', '--database', self.data)

    def page(self):
        return Path(self.good('rebuild', '--database', self.data)['file']).read_text(encoding='utf-8')

    def test_equal_on_two_days_is_not_the_same(self):
        reply = self.good('compare', '--filters', 'none', '--refreshed', '2026-01-05', send={'n1': '£210'})
        self.assertEqual({'equal, from different days': 1}, reply['counts'])
        self.assertEqual(['N1'], reply['from_different_days'])
        self.assertIn('Equal to Power BI, but from different days', self.page())
        kept = self.good('keep')
        self.assertEqual((['N1'], None), (kept['equal_but_from_different_days'], kept.get('moved')))
        self.assertIn('5 January 2026', json.loads((self.state / 'definitions.json').read_text(encoding='utf-8'))['definitions'][0]['checked'])
        self.good('compare', '--filters', 'none', '--refreshed', date.today().isoformat(), send={'n1': '£210'})
        self.assertEqual(['N1'], self.good('keep')['moved'])

    def test_the_same_holds_for_the_rows_that_were_compared(self):
        self.good('compare', '--filters', 'none', '--tile', 't2', '--database', self.data, send='region,Revenue\nNorth,100\nEast,60\nSouth,40\nWest,10\n')
        self.assertEqual(1, self.page().count('1 of these 2 numbers and charts were compared with Power BI and are the same.'))
        self.database("UPDATE orders SET amount = 100 - amount WHERE region IN ('East', 'South')")   # they change places: total, lowest and highest stay
        page = self.page()
        self.assertNotIn('are compared with Power BI and the same', page)
        self.assertIn('The same rule as in Power BI, compared on', page)

    def test_a_rounded_number_fits_whatever_the_dashboard_was_made_with(self):
        self.database('UPDATE orders SET amount = amount * 5904.76')
        self.good('check', '--fresh', '--database', self.data)
        reply = self.good('compare', '--filters', 'none', send={'n1': '£1.2M'})
        self.assertEqual({'not compared': 1}, reply['counts'])
        self.assertNotIn('Fits the £1.2M in Power BI', self.page())
        self.assertIn('The formulas are the ones from Power BI.', self.page())

    def test_switching_off_is_said_by_the_script(self):
        today = date.today().isoformat()
        self.good('compare', '--filters', 'none', '--refreshed', today, send={'n1': '£210'})
        advice = 'Before Power BI is switched off, compare the numbers that matter most: a screenshot is enough.'
        self.assertEqual(advice, self.good('keep')['before_switching_off'])
        rows = 'region,Revenue\nNorth,100\nEast,60\nSouth,40\nWest,10\n'
        self.good('compare', '--filters', 'none', '--tile', 't2', '--database', self.data, send=rows)
        self.assertEqual(advice, self.good('keep')['before_switching_off'], 'nobody said when the chart was refreshed')
        self.good('compare', '--filters', 'none', '--refreshed', today, '--tile', 't2', '--database', self.data, send=rows)
        self.assertNotIn('before_switching_off', self.good('keep'))


class AFilterThatWasInViewTest(Case):
    def test_the_same_view_can_give_the_exact_number_later(self):
        tiles = [{'page': 'A', 'title': 'Revenue', 'visual': 'card', 'format': '#,##0', 'shows': '0.2K', 'meaning': 'All money in the North.', 'sql': "SELECT SUM(o.amount) AS v FROM orders o WHERE o.region = 'North'"}]
        self.good('begin', send={'dashboard': 'Shop', 'tool': 'Looker', 'from': 'a screenshot', 'dialect': 'sqlite', 'filters': 'Region is North', 'queries': 'written', 'tiles': tiles})
        self.good('check', '--database', self.database())
        self.assertEqual({'right': 1}, self.good('compare', '--filters', 'region is  North', send={'Revenue': '150'})['counts'])
        self.assertIn('Region is South', self.bad('compare', '--filters', 'Region is South', send={'Revenue': '150'})['error'])


class OneTitleForAMetricAndAQueryTest(Case):
    def test_each_is_told_by_its_id(self):
        board = {**shop(), 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v\nFROM shop.orders t', meaning='All money.')]}
        board['tiles'] = [{**tile('t1', 'n1', 'region', 'SELECT t.region, 2 * SUM(t.amount) AS v\nFROM shop.orders t\nGROUP BY t.region'), 'title': ''}]
        board['numbers'][0]['name'] = board['tiles'][0]['title'] = 'Money by region'
        self.place(board)
        self.good('check', '--database', self.database())
        self.good('keep')
        self.good('metrics', WORKSPACE)
        self.good('shared', WORKSPACE, send={'Money by region': 'metric_1'})
        self.good('queries', WORKSPACE)
        self.good('shared', WORKSPACE, '--queries', send={'Money by region': 'sql_query_1'})
        sent = json.loads((self.state / f'dashboards/shop/sent-{WORKSPACE}.json').read_text(encoding='utf-8'))
        back = [{'id': 'metric_1', 'is_released': True, 'metadata': {'definition': sent['metric_1']['definition']}}]
        reply = self.good('readback', WORKSPACE, '--company', 'acme', send=back)
        self.assertEqual((['Money by region'], ['Money by region (the query behind the chart)']), (reply['as_sent'], reply['not_read']))
        self.assertEqual(['metric_1'], ['metric_1' for each in reply['links'] if 'metric_1' in each['link']])
        self.assertEqual(1, len(reply['links']))
        # The preview names what changes in a query, also when no metric changes.
        path = self.state / 'dashboards/shop/dashboard.json'
        known = json.loads(path.read_text(encoding='utf-8'))
        known['tiles'][0]['sql'] = known['tiles'][0]['sql'].replace('2 * SUM', '3 * SUM')
        path.write_text(json.dumps(known), encoding='utf-8')
        reply = self.good('metrics', WORKSPACE)
        self.assertEqual(([], [{'name': 'Money by region', 'what': ['sql']}]), (reply['items'], reply['queries_that_change']))
        self.assertNotIn('file', reply)
        self.assertIn('queries', reply['next'])


class WhatWasStoppedHalfwayTest(Case):
    def test_a_page_waits_until_a_refresh_is_through(self):
        self.place()
        self.good('check', '--database', self.database())
        run = self.good('check', '--fresh')['run']   # with a connector, and only the first answer comes back
        self.assertTrue(run)
        self.good('results', send=[{'id': 'n1', 'parts': 1, 'total': 999, 'low': None, 'high': None}])
        for command in (('rebuild',), ('rebuild', '--claude')):
            self.assertIn("isn't finished", self.bad(*command)['error'])
        self.good('check', '--database', self.folder / 'data.sqlite')
        self.good('rebuild', '--database', self.folder / 'data.sqlite')

    def test_a_page_is_left_out_after_it_was_compared(self):
        board = {**shop(), 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v\nFROM shop.orders t')]}
        chart = 'SELECT t.region, SUM(t.amount) AS v\nFROM shop.orders t\nGROUP BY t.region'
        board['tiles'] = [{'id': 't1', 'page': 'A', 'title': 'Revenue', 'by': [], 'numbers': ['n1'], 'sql': 'x'}, {**tile('t2', 'n1', 'region', chart), 'page': 'B'}]
        self.place(board)
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'n1': 260})
        self.good('compare', '--filters', 'none', '--tile', 't2', send='region,N1\nNorth,1\nSouth,259\n')
        self.good('pages', 'A')
        self.assertEqual(['N1'], self.good('keep')['moved'], 'its other page is left out, with what was found there')
        self.good('pages', '--all')
        self.assertEqual({'n1': 'differs'}, self.states())


class TwoDashboardsInOneProjectTest(Case):
    def test_each_keeps_its_own_queries(self):
        chart = 'SELECT t.region, SUM(t.amount){0} AS v\nFROM shop.orders t\nGROUP BY t.region'
        for name, more in (('one', ''), ('two', ' * 2')):
            self.place({**shop(), 'dashboard': name, 'numbers': [number('n1', f'SELECT SUM(t.amount){more} AS v\nFROM shop.orders t', meaning='x', called=f'Money {name}')],
                        'tiles': [{**tile('t1', 'n1', 'region', chart.format(more)), 'title': 'Revenue by region'}]}, name)
            self.good('check', '--database', self.database() if name == 'one' else self.folder / 'data.sqlite', '--dashboard', name)
            self.good('keep', '--dashboard', name)
            self.good('metrics', WORKSPACE, '--dashboard', name)
            self.good('shared', WORKSPACE, '--dashboard', name, send={f'Money {name}': f'metric_{name}'})
        for name in ('one', 'two'):
            self.good('queries', WORKSPACE, '--dashboard', name)   # both are on their way
        links = self.good('shared', WORKSPACE, '--queries', '--dashboard', 'one', send={'Revenue by region': 'sql_query_1'})['links']
        self.assertEqual(['metric_one'], [each['subject_id'] for each in links])
        self.assertEqual('metric_two', self.good('shared', WORKSPACE, '--queries', '--dashboard', 'two', send={'Revenue by region': 'sql_query_2'})['links'][0]['subject_id'])


class AfterAnUpdateTest(Case):
    def test_what_1_1_0_saved_is_known(self):
        self.place({**shop(), 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v\nFROM shop.orders t', meaning='x')], 'tiles': []})
        self.good('check', '--database', self.database())
        self.good('keep')
        self.good('metrics', WORKSPACE)
        self.good('shared', WORKSPACE, send={'N1': 'metric_1'})
        (self.state / f'dashboards/shop/sent-{WORKSPACE}.json').unlink()   # 1.1.0 had none
        path = self.state / 'dashboards/shop/dashboard.json'
        known = json.loads(path.read_text(encoding='utf-8'))
        known['numbers'][0]['in_trident'][WORKSPACE]['digest'] = 'what 1.1.0 made'
        path.write_text(json.dumps(known), encoding='utf-8')
        self.assertIn('earlier version', self.bad('readback', WORKSPACE, send=[])['error'])
        reply = self.good('metrics', WORKSPACE)
        self.assertEqual(([], ['N1']), (reply['new'], [each['name'] for each in reply['changes']]))
        self.assertIn('earlier version', reply['changes'][0]['what'][0])


class UpperAndLowerCaseTest(Case):
    def look(self, sql, value='Active', data='ACTIVE', dialect='sqlite'):
        board = {**shop(), 'dialect': dialect, 'numbers': [number('n1', sql, filters=[{'column': 'status', 'op': 'in', 'value': value, 'table': 'Orders'}])], 'tiles': [{**tile('t1', 'n1', 'region', sql), 'by': [], 'tables': ['shop.orders']}]}
        self.place(board)
        found = boards.Dashboard(self.state / 'dashboards/shop')
        return before_moving.look(found, {'table-1.sql': [{'id': 't', 'found': 1}], 'values-1.sql': [{'id': 'v', 'found': data}]}).get('values_that_differ')

    def test_it_compares_as_the_query_does(self):
        exact, folded = ("SELECT SUM(t.amount) AS v\nFROM shop.orders t\nWHERE " + where for where in ("t.status = 'Active'", "UPPER(RTRIM(t.status)) = 'ACTIVE'"))
        self.assertEqual({'Active': 'ACTIVE'}, self.look(exact)[0]['written_otherwise'])
        self.assertIsNone(self.look(folded))
        self.assertIsNone(self.look(exact, data='Active'))
        self.assertIsNone(self.look(exact, dialect='tsql'), 'SQL Server takes both as the same')


class ANumberThatOnlyItsChartsShowTest(Case):
    def test_it_goes_on_with_the_chart_that_stays(self):
        running = 'SELECT t.region, SUM(SUM(t.amount)) OVER (ORDER BY t.region) AS v FROM shop.orders t GROUP BY t.region'
        charts = [{**tile(name, 'n1', 'region', running), 'page': page, 'notes': []} for name, page in (('t1', 'A'), ('t2', 'B'))]
        self.place({**shop(), 'numbers': [{**number('n1', running), 'by': ['region'], 'tile': 't1'}], 'tiles': charts})
        self.good('pages', 'B')
        self.good('check', '--database', self.database())
        self.assertNotIn('not run', self.good('compare', '--filters', 'none', '--tile', 't2', send='region,N1\nNorth,150\nSouth,260\n')['counts'])
        self.good('pages', 'A')
        self.good('check', '--database', self.folder / 'data.sqlite')
        self.assertNotIn('not run', self.good('compare', '--filters', 'none', '--tile', 't1', send='region,N1\nNorth,150\nSouth,260\n')['counts'])


class ADashboardInClaudeTest(PageCase):
    def setUp(self):
        super().setUp()
        self.data = self.chart('clusteredBarChart')
        self.good('check', '--database', self.data)

    def first(self):
        return self.good('rebuild', '--claude', '--database', self.data)

    def second(self, first, url=FILE):
        return self.good('rebuild', '--run', first['run'], '--address', ADDRESS, '--uploaded', url)

    def test_until_the_writes_are_confirmed_the_page_is_not_there(self):
        self.second(self.first())   # and then the app was closed
        self.assertNotIn('completed', [each['status'] for each in self.good('steps', '--rebuild')['steps'] if each['content'].startswith('Build')])
        again = self.first()
        self.assertEqual(ADDRESS, again['address'], 'it makes no second one')
        self.assertIn('never confirmed', again['not_confirmed'])
        self.assertNotIn('--written', again['not_confirmed'], 'a page that still opens can be the one from before')
        whole = self.second(again, OTHER)
        self.assertEqual(3, len(whole['write']))
        self.good('rebuild', '--run', again['run'], '--written')
        self.assertIn('Build your new page: it is there', [each['content'] for each in self.good('steps')['steps']])
        self.assertEqual(['datasets/numbers'], [each['path'] for each in self.second(self.first(), FILE)['write']])

    def test_two_at_a_time_never_share_a_file(self):
        one = self.first()
        self.good('describe', send={'n1': {'note': 'Another page'}})
        two = self.first()
        self.assertNotEqual((one['run'], one['upload']), (two['run'], two['upload']))
        page = Path(self.second(one)['write'][-1]['file']).read_text(encoding='utf-8')
        self.assertNotIn('Another page', page)
        self.assertIn('Another page', Path(self.second(two, OTHER)['write'][-1]['file']).read_text(encoding='utf-8'))
        self.assertIn('later', self.bad('rebuild', '--run', one['run'], '--written')['error'], 'the newer one is on its way')

    @unittest.skipIf(os.name == 'nt', 'links need rights there')
    def test_a_folder_that_leads_outside_is_refused(self):
        outside = self.folder / 'outside'
        outside.mkdir()
        (self.state / 'dashboards/shop/claude').symlink_to(outside)
        self.assertIn('outside', self.bad('rebuild', '--claude', '--database', self.data)['error'])
        self.assertEqual([], list(outside.iterdir()))


class TwoChartsWithOneTitleTest(Case):
    def test_both_are_saved_and_linked(self):
        board = {**shop(), 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v\nFROM shop.orders t', meaning='All money.')]}
        sql = 'SELECT t.{0}, SUM(t.amount) AS v\nFROM shop.orders t\nGROUP BY t.{0}'
        board['tiles'] = [{**tile(name, 'n1', by, sql.format(by)), 'page': page, 'title': 'Revenue by place'} for name, by, page in (('t1', 'region', 'Sales'), ('t2', 'shipped_to', 'Delivery'))]
        self.place(board)
        self.good('check', '--database', self.database())
        self.good('keep')
        self.good('metrics', WORKSPACE)
        self.good('shared', WORKSPACE, send={'N1': 'metric_1'})
        reply = self.good('queries', WORKSPACE)
        self.assertEqual(['Revenue by place (Delivery)', 'Revenue by place (Sales)'], sorted(reply['items']))
        links = self.good('shared', WORKSPACE, '--queries', send={name: f'sql_query_{at}' for at, name in enumerate(reply['items'])})['links']
        self.assertEqual(2, len(links))
        sent = json.loads((self.state / f'dashboards/shop/sent-{WORKSPACE}.json').read_text(encoding='utf-8'))
        self.assertEqual(3, len(sent))
        # Linking is done for those of which Trident says so.
        answer = {'failed': 1, 'items': [{'index': 0, 'ok': True}, {'index': 1, 'ok': False, 'code': 'not_found'}], 'related': 1}
        self.assertEqual(1, len(self.good('shared', WORKSPACE, '--linked', send=answer)['still_to_link']))
        self.assertEqual(links[1:], self.good('queries', WORKSPACE)['links'])
        self.assertIn('returned', self.bad('shared', WORKSPACE, '--linked', send={'done': True})['error'])


class TheReportAndTheEventTest(Case):
    def test_an_answer_that_is_missing_is_no_comparison(self):
        self.place({**shop(), 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v FROM shop.orders t')], 'tiles': [{'id': 't1', 'page': 'A', 'title': 'N1', 'by': [], 'numbers': ['n1'], 'sql': 'x'}]})
        self.good('check', '--database', self.database())
        reply = self.good('compare', send={'n1': 260})
        self.assertIsNone(migrate.step_reached(Mock(command='compare'), reply))
        board = boards.Dashboard(self.state / 'dashboards/shop')
        self.assertNotIn('Compared', page.snapshot(board)['done'])
        reply = self.good('compare', '--filters', 'none', send={'n1': 260})
        self.assertEqual('compared', migrate.step_reached(Mock(command='compare'), reply))
        self.assertIn('Compared', page.snapshot(boards.Dashboard(self.state / 'dashboards/shop'))['done'])


class WhatStaysOutOfTheConversationTest(Case):
    def test_a_name_that_changed_is_not_said(self):
        self.place({**shop(), 'numbers': [number('n1', "SELECT MAX(t.region) AS v FROM shop.orders t")],
                    'tiles': [{'id': 't1', 'page': 'A', 'title': 'Top customer', 'by': [], 'numbers': ['n1'], 'visual': 'card', 'sql': 'x'}, tile('t2', 'n1', 'region', 'SELECT t.region, 1 AS v FROM shop.orders t GROUP BY t.region')]})
        data = self.database()
        self.good('check', '--database', data)
        self.good('rebuild', '--database', data)
        self.database("INSERT INTO orders VALUES (9, 'Zebra Ltd', 'x', 'paid', 1)")
        self.good('check', '--fresh', '--database', data)
        reply = self.good('rebuild', '--database', data)
        self.assertEqual([{'title': 'Top customer', 'changed': True}], reply['changed'])
        self.assertNotIn('Zebra', json.dumps(reply))
        for command, send in ((('compare', '--filters', 'none'), {'n1': 'Acme'}), (('numbers',), None), (('numbers', 'n1'), None), (('keep',), None), (('check',), None), (('list',), None), (('steps',), None), (('compare', '--filters', 'none'), {'n1': 'Zebra Ltd'}), (('numbers', 'n1'), None)):
            with self.subTest(command):
                self.assertNotRegex(json.dumps(self.good(*command, send=send)), 'Zebra|Acme')

    def test_a_list_of_reports_is_no_dashboard_that_was_read(self):
        self.assertIsNone(migrate.step_reached(Mock(command='read', read_tool='powerbi'), {'ok': True, 'reports': []}))


class TheListsTellTheSameTest(Case):
    def setUp(self):
        super().setUp()
        self.place()

    def steps(self):
        return [each['content'] for each in self.good('steps')['steps']]

    def test_a_query_that_failed_did_not_run(self):
        self.good('describe', send={each: {'meaning': 'x'} for each in ('n1', 'n2', 'n3', 'n5', 'n6')})
        self.good('check', '--database', self.database())
        self.assertIn('Run every number on your data: 3 of 4 ran, 1 failed', self.steps())

    def test_a_page_that_was_deleted_is_not_there(self):
        data = self.database()
        self.good('check', '--database', data)
        Path(self.good('rebuild', '--database', data)['file']).unlink()
        self.assertNotIn('Build your new page: it is there', self.steps())

    def test_the_list_to_hand_on_follows_a_later_comparison(self):
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'n1': 260})
        listed = Path(self.good('keep')['list'])
        self.assertIn('1 of 5 numbers moved', listed.read_text(encoding='utf-8'))
        self.good('compare', '--filters', 'none', send={'n1': 999})
        self.assertIn('0 of 5 numbers moved', listed.read_text(encoding='utf-8'))
        self.assertIn('Differs', listed.with_suffix('.html').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
