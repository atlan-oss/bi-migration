"""Moving a dashboard, run the way an agent runs it: as commands that print one JSON object. What must never happen is that a number is
called moved and is not the dashboard's own number."""
from contextlib import closing
import csv
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/migrate/scripts'
FIXTURES = ROOT / 'tests/fixtures'
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
import board as boards  # noqa: E402
import checks  # noqa: E402
import power_bi_project as pbi  # noqa: E402
import shown  # noqa: E402
from test_dashboards import template  # noqa: E402

SHOP = """
    CREATE TABLE orders (id INTEGER, region TEXT, shipped_to TEXT, status TEXT, amount REAL);
    INSERT INTO orders VALUES (1,'North','South','paid',100),(2,'North','North','paid',50),(3,'South','North','refunded',80),(4,'South','South','paid',30);"""


def number(name, sql=None, **more):
    return {'id': name, 'name': name.upper(), 'formula': f'[{name}]', 'filters': [], 'in_model': True, 'notes': [], 'tables': ['shop.orders'],
            **({'sql': sql} if sql else {'why': 'no rule for this function'}), **more}


def tile(name, shows, by, sql):
    return {'id': name, 'page': 'Overview', 'title': f'{shows} by {by}', 'by': [by], 'by_tables': ['Orders'], 'numbers': [shows], 'values': {shows: 'v'},
            'sql': sql, 'part': by, 'notes': [], 'tables': ['shop.orders']}


def shop():
    """A dashboard as the reader leaves it: one right number, one that is only right in total, one that fails, a text, one not translated."""
    return {'dashboard': 'Shop', 'tool': 'powerbi', 'dialect': 'sqlite', 'source': '/shop.pbip', 'read_on': '2026-01-05', 'parameters': [],
            'tables': [{'name': 'shop.orders', 'called': 'Orders', 'columns': {'region': 'string', 'status': 'string'}}],
            'numbers': [number('n1', 'SELECT SUM(t.amount) AS v\nFROM shop.orders t', meaning='All money.'),
                        number('n2', 'SELECT SUM(t.amount) AS v\nFROM shop.orders t', meaning='Money by where it was shipped to.'),
                        number('n3', 'SELECT SUM(t.amont) AS v\nFROM shop.orders t'),
                        number('n4', "SELECT CASE WHEN SUM(t.amount) > 9 THEN 'High' END AS v\nFROM shop.orders t"), number('n5'),
                        number('n6', "SELECT COUNT(*) AS v\nFROM shop.orders t\nWHERE t.status = 'paid'", filters=[{'column': 'status', 'op': 'in', 'value': 'paid'}])],
            'tiles': [tile('t1', 'n1', 'region', 'SELECT t.region, SUM(t.amount) AS v\nFROM shop.orders t\nGROUP BY t.region\nHAVING (SUM(t.amount) IS NOT NULL)'),
                      tile('t2', 'n2', 'region', 'SELECT t.region, SUM(t.amount) AS v\nFROM shop.orders t\nGROUP BY t.region')]}


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.project = self.folder / 'project'
        self.project.mkdir()
        self.state = self.project / '.atlan-analytics'

    def run_it(self, *arguments, send=None):
        done = subprocess.run([sys.executable, str(SCRIPTS / 'migrate.py'), '--project', str(self.project), *map(str, arguments)],
                              input=send if isinstance(send, str) else json.dumps(send), capture_output=True, encoding='utf-8', timeout=300)
        self.assertEqual(1, done.stdout.count('\n'), done.stderr)
        return json.loads(done.stdout)

    def good(self, *arguments, **options):
        reply = self.run_it(*arguments, **options)
        self.assertTrue(reply['ok'], reply)
        return reply

    def bad(self, *arguments, **options):
        reply = self.run_it(*arguments, **options)
        self.assertFalse(reply['ok'], reply)
        return reply

    def database(self, script=SHOP):
        path = self.folder / 'data.sqlite'
        con = sqlite3.connect(path)
        con.executescript(script)
        con.close()
        return path

    def place(self, dashboard=None, name='shop'):
        path = self.state / 'dashboards' / name / 'dashboard.json'
        shutil.rmtree(path.parent, True)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dashboard or shop()), encoding='utf-8')

    def states(self):
        return {each['id']: each['is'] for each in self.good('numbers')['numbers']}

    def rules_after_keep(self):
        self.good('keep')
        return self.rules()

    def rules(self):
        return {each['name']: each for each in json.loads((self.state / 'definitions.json').read_text(encoding='utf-8'))['definitions']}


class CheckingTest(Case):
    def setUp(self):
        super().setUp()
        self.place()

    def power_bi(self, **changes):
        """What Power BI answers: N2 goes by where an order was shipped to."""
        rows = {'n1': (1, 260, None, None), 't1.n1': (2, 260, 110, 150, 'South', 'North'), 'n2': (1, 260, None, None), 't2.n2': (2, 260, 130, 130), 'n6': (1, 3, None, None), **changes}
        return [dict(zip(('[id]', '[parts]', '[total]', '[low]', '[high]', '[low_at]', '[high_at]'), (name, *row))) for name, row in rows.items()]

    def test_nothing_compared_is_not_called_moved(self):
        self.good('check', '--database', self.database())
        listed = Path(self.good('keep')['list']).read_text(encoding='utf-8')
        self.assertRegex(listed, r'\n0 of 5 numbers moved from Power BI\. Read on')

    def test_a_number_that_is_only_right_in_total_does_not_move(self):
        done = self.good('check', '--database', self.database())
        self.assertEqual(({'not compared': 3, 'fails': 1, 'text': 1, 'not translated': 1}, ['n3'], ['N4']),
                         (done['counts'], [each['id'] for each in done['fails']], done['texts']))
        reply = self.good('compare', '--filters', 'none', send=self.power_bi())
        self.assertEqual(['n2'], [each['id'] for each in reply['differs']])
        self.assertIn('The total is the same as on the dashboard, but not by region', reply['differs'][0]['how'])
        kept = self.good('keep')
        self.assertEqual((['N1', 'N6 (status is paid)'], 5, 1), (kept['moved'], kept['numbers'], kept['texts']))
        self.assertEqual(set(kept['moved']), set(self.rules()))
        listed = Path(kept['list']).read_text(encoding='utf-8')
        self.assertIn('2 of 5 numbers moved from Power BI. 1 gives the same everywhere it appears. 1 matches where compared', listed)
        for name, why in (('N2', 'not by region'), ('N3', 'Its query fails'), ('N5', 'no rule for this function')):
            self.assertRegex(listed.split('## Not moved')[1], rf'\| {name} \|.*{why}')
        self.assertIn('nothing to work out from the data: N4.', listed)

    def test_sql_in_a_dashboard_that_does_more_than_read_is_never_sent(self):
        """A dashboard can come from anyone, and its own SQL ends up inside the queries."""
        dashboard = shop()
        for at, sql in ((0, 'SELECT SUM(t.amount) AS v\nFROM (SELECT 1 AS amount) t; DROP TABLE orders; --'),
                        (5, 'SELECT SUM(t.amount) AS v\nFROM (DELETE FROM orders RETURNING amount) t')):
            dashboard['numbers'][at]['sql'] = sql
        dashboard['tiles'][1]['sql'] = "SELECT t.region, SUM(t.amount) AS v\nFROM (SELECT * INTO copied FROM orders) t\nGROUP BY t.region"
        shutil.rmtree(self.state / 'dashboards')
        self.place(dashboard)
        sent = json.dumps(self.good('check'))
        self.assertNotRegex(sent, 'DROP|DELETE')
        self.assertEqual(('fails', 'fails'), tuple(self.states()[name] for name in ('n1', 'n6')))
        self.assertNotIn('INTO', json.dumps(self.good('check', '--database', self.database())))
        self.assertIn('only reads', json.dumps(json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))['tiles'][1]['checked']))

    def test_kept_is_not_the_same_as_moved(self):
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'N1': '260'})
        kept = self.good('keep')
        self.assertEqual((['N1'], ['N2', 'N6 (status is paid)']), (kept['moved'], kept['kept_but_not_compared']))
        listed = Path(kept['list']).read_text(encoding='utf-8')
        self.assertIn('1 of 5 numbers moved', listed)
        self.assertRegex(listed.split('## Kept, but not compared')[1], r'\| N2 \|')

    def test_a_label_is_not_counted_as_a_number(self):
        self.good('describe', send={'N5': {'text': True}})
        self.good('check', '--database', self.database())
        self.assertEqual((4, 2), tuple(self.good('keep')[field] for field in ('numbers', 'texts')))

    def test_nothing_is_kept_before_it_ran(self):
        self.assertIn('check first', self.bad('keep')['error'])
        self.assertIn('check first', self.bad('compare', send={'N1': '260'})['error'])

    def test_a_rule_is_the_number_without_the_tile_around_it(self):
        self.good('check', '--database', self.database())
        self.good('keep')
        rule = self.rules()['N6 (status is paid)']
        self.assertEqual(["SELECT COUNT(*) AS n6_status_is_paid", "FROM shop.orders t", "WHERE t.status = 'paid'"], rule['sql'])
        self.assertEqual(('shop.orders', 'Power BI dashboard Shop, a formula on no tile'), (rule['source'], rule['came_from']))

    def test_a_rule_of_the_same_name_is_never_replaced_without_asking(self):
        self.state.joinpath('definitions.json').write_text(json.dumps({'definitions': [
            {'name': 'n1', 'meaning': 'Net money.', 'sql': 'SELECT 1', 'came_from': 'finance'}]}), encoding='utf-8')
        self.good('check', '--database', self.database())
        self.assertEqual(['n1'], [each['name'].lower() for each in self.good('keep')['has_another_rule']])
        self.assertEqual('Net money.', self.rules()['n1']['meaning'])

    def test_numbers_as_people_read_them(self):
        self.good('check', '--database', self.database())
        reply = self.good('compare', '--filters', 'none', send={'n1': '€0.26K', 'N6 (status is paid)': '4'})
        self.assertIn('€0.26K is rounded too far', reply['could_not_compare'][0])
        reply = self.good('compare', '--filters', 'none', send={'n1': '€0.2600K', 'N6 (status is paid)': '4'})
        self.assertEqual({'right in total': 1, 'differs': 1}, {name: reply['counts'].get(name) for name in ('right in total', 'differs')})
        self.assertIn('Gives 3 on the data, and 4 on the dashboard', reply['differs'][0]['how'])
        self.assertIn('There is no number', self.bad('compare', send={'Sales': '4'})['error'])

    def test_power_bi_keeps_money_with_four_decimals(self):
        """6130 / 7, as Power BI answered it. Anything further away is another number, and so is one that isn't rounded."""
        self.good('results', send=[{'id': 'n1', 'total': '875.714285714'}])
        for seen, state in ((875.7143, 'right in total'), ('875.7143', 'right in total'), (875.7144, 'differs'), (875.71431, 'differs'), (875, 'differs')):
            with self.subTest(seen=seen):
                self.good('compare', '--filters', 'none', send=[{'id': 'n1', 'total': seen}])
                self.assertEqual(state, self.states()['n1'])

    def test_a_share_is_not_taken_for_rounded_money(self):
        self.good('results', send=[{'id': 'n1', 'total': '0.00034'}])
        self.good('compare', '--filters', 'none', send=[{'id': 'n1', 'total': 0.0003}])
        self.assertEqual('differs', self.states()['n1'])

    def test_sql_server_gives_six_digits(self):
        self.good('results', send=[{'id': 'n1', 'total': '1.20346e+06'}])
        for seen, state in ((1203456.4, 'right in total'), (1203556.4, 'differs')):
            self.good('compare', '--filters', 'none', send=[{'id': 'n1', 'total': seen}])
            self.assertEqual(state, self.states()['n1'])

    def test_a_tiles_exported_data(self):
        self.good('check', '--database', self.database())
        for send in ('Region,Money\nNorth,150\nSouth,"110.0"\n', 'Region;Money\nNorth;150,0\nSouth;110,0\nGrand Total;260,0\n', 'Money\tRegion\tN1\n1\tNorth\t150\n1\tSouth\t110\n'):
            self.assertEqual(1, self.good('compare', '--filters', 'none', '--tile', 't1', send=send)['counts'].get('right where compared'), send)
        for encoding in ('utf-16', 'cp1252'):
            file = self.folder / 'sheet.csv'
            file.write_bytes('Région\tMoney\nNorth\t150\nSouth\t110\n'.encode(encoding))
            self.assertEqual(1, self.good('compare', '--filters', 'none', '--tile', 't1', file)['counts'].get('right where compared'), encoding)
        swapped = self.good('compare', '--filters', 'none', '--tile', 't1', send='Region,Money\nNorth,110\nSouth,150\n')
        self.assertEqual('Not the same by region (n1 by region): the lowest is South on the data, and North on the dashboard', swapped['differs'][0]['how'])
        reply = self.good('compare', '--filters', 'none', '--tile', 't2', send='Region\tMoney\nNorth\t130\nSouth\t130\n')
        self.assertIn('the lowest is 110 on the data, and 130 on the dashboard', next(each['how'] for each in reply['differs'] if each['id'] == 'n2'))

    def test_your_own_sql_counts_only_when_it_gives_the_dashboards_number(self):
        database = self.database()
        self.good('check', '--database', database)
        self.assertIn('translated already', self.bad('write', 'n1', send={'sql': 'SELECT 1 AS v FROM shop.orders'})['error'])
        for sql, word in (('DROP TABLE orders', 'only reads'), ('SELECT 1; SELECT 2', 'only reads'), ('SELECT 1', 'reads no table')):
            self.assertIn(word, self.bad('write', 'n5', send={'sql': sql})['error'])
        self.good('write', 'n3', send={'sql': 'SELECT SUM(amount) AS v FROM shop.orders'})   # its translation fails
        self.good('write', 'n5', send={'sql': 'SELECT AVG(amount) FROM shop.orders'})
        self.good('check', '--database', database)
        self.assertEqual('not compared', self.states()['n5'])
        self.assertNotIn('N5', self.rules_after_keep(), 'nobody has compared it')
        self.good('compare', '--filters', 'none', send={'N5': '65'})
        self.assertIn('N5', self.rules_after_keep())
        self.good('compare', '--filters', 'none', send={'N5': '66'})
        self.assertEqual(['N5'], self.good('keep')['no_longer_kept'])
        self.assertNotIn('N5', self.rules())

    def test_a_running_total_is_not_right_because_its_last_value_is(self):
        dashboard = shop()
        dashboard['tiles'].append({**tile('t3', 'n5', 'region', ''), 'why': 'no rule', 'numbers': ['n5']})
        del dashboard['tiles'][-1]['sql'], dashboard['tiles'][-1]['values']
        shutil.rmtree(self.state / 'dashboards')
        self.place(dashboard)
        database = self.database()
        self.good('check', '--database', database)
        reply = self.good('write', 'n5', send={'sql': 'SELECT SUM(amount) AS v FROM shop.orders'})
        self.assertEqual(['t3 n5 by region, by region'], reply['without_its_chart'])
        self.good('check', '--database', database)
        self.assertEqual(['n5 N5: the same in total, not compared by region'], self.good('compare', '--filters', 'none', send={'N5': '260'})['right_in_total_only'])
        self.assertEqual(['N5'], self.good('keep')['moved_in_total_only'])
        self.assertIn('AS v', self.bad('write', 'n5', send={'chart': 'SELECT region, SUM(amount) FROM shop.orders GROUP BY 1'})['error'])
        running = 'SELECT region, SUM(SUM(amount)) OVER (ORDER BY region) AS v FROM shop.orders GROUP BY region'
        self.good('write', 'n5', send={'chart': running})
        self.good('check', '--database', database)
        self.assertIn("SUMMARIZECOLUMNS('Orders'[region], \"@v\", [N5])", self.good('dashboard')['query'])
        self.good('compare', '--filters', 'none', send=[{'id': 't3.n5', 'parts': 2, 'total': 410, 'low': 150, 'high': 260}])
        self.assertEqual('right where compared', self.states()['n5'], 'nobody knows which region has which value')
        self.assertIn('N5', self.rules_after_keep())
        self.assertIn('stays a rule', self.good('metrics', 'workspace_01team')['left_out'][0]['why'])

    def test_a_share_is_compared_where_it_means_something(self):
        """All shares together are 100%, whatever each of them is."""
        dashboard = shop()
        dashboard['numbers'][4].update(sql='SELECT region, SUM(amount) / SUM(SUM(amount)) OVER () AS v FROM shop.orders GROUP BY region', by=['region'], tile='t3', format='0.0%')
        dashboard['tiles'].append(tile('t3', 'n5', 'region', dashboard['numbers'][4]['sql']))
        self.place(dashboard)
        self.good('check', '--database', self.database())
        reply = self.good('compare', '--filters', 'none', send={'N5': '100%', 'N1': '260'})
        self.assertIn('compare --tile t3', reply['could_not_compare'][0])
        self.assertEqual('not compared', self.states()['n5'])
        self.assertNotIn('value', next(each for each in self.good('numbers')['numbers'] if each['id'] == 'n5'))
        self.good('compare', '--filters', 'none', '--tile', 't3', send='Region,N5\nNorth,57.7%\nSouth,42.3%\n')
        self.assertEqual('right where compared', self.states()['n5'])

    def test_what_can_not_be_compared_stops_nothing_else(self):
        self.good('check', '--database', self.database())
        reply = self.good('compare', '--filters', 'none', send={'N1': '260', 'N3': '4', 'Sales': '9'})
        self.assertEqual((1, 2), (reply['counts']['right in total'], len(reply['could_not_compare'])))
        self.assertEqual(['n1 N1: the same in total, not compared by region'], reply['right_in_total_only'])

    def test_a_chart_whose_own_query_fails(self):
        dashboard = shop()
        dashboard['tiles'][0]['sql'] = 'SELECT t.region, SUM(t.amont) AS v FROM shop.orders t GROUP BY t.region'
        self.place(dashboard)
        self.assertEqual(['t1'], [each['id'] for each in self.good('check', '--database', self.database())['charts_that_fail']])
        self.assertIn("own query fails", self.bad('compare', '--tile', 't1', send='Region,N1\nNorth,150\nSouth,110\n')['error'])
        reply = self.good('compare', '--filters', 'none', send=self.power_bi())
        self.assertEqual('right in total', self.states()['n1'], reply)
        self.assertIn('N1 in n1 by region', reply['could_not_compare'][0])

    def test_a_list_of_rows_is_run_and_named_and_is_no_number(self):
        dashboard = {**shop(), 'lists': [{'id': 'l1', 'page': 'Overview', 'title': 'All orders', 'by': ['Region', 'Status'], 'by_tables': ['Orders', 'Orders'], 'numbers': [],
                                          'sql': 'SELECT t.region, t.status\nFROM shop.orders t\nGROUP BY t.region, t.status'},
                                         {'id': 'l2', 'page': 'Overview', 'title': 'Gone', 'by': ['Region'], 'numbers': [], 'sql': 'SELECT t.regio\nFROM shop.orders t'},
                                         {'id': 'l3', 'page': 'Overview', 'title': 'Odd', 'by': ['Region'], 'numbers': [], 'why': 'no rule for this'}]}
        self.place(dashboard)
        done = self.good('check', '--database', self.database())
        self.assertEqual((['Gone'], 6), ([each['title'] for each in done['lists_that_fail']], sum(done['counts'].values())))
        listed = Path(self.good('keep')['list']).read_text(encoding='utf-8')
        self.assertRegex(listed, r'All orders \| Region, Status \| all-orders.sql, 3 rows')
        self.assertRegex(listed, r'Gone \| Region \| fails: no such column')
        self.assertIn("Odd | Region | couldn't be translated: no rule for this", listed)
        self.assertIn('t.status', (self.state / 'dashboards/shop/lists/all-orders.sql').read_text(encoding='utf-8'))
        self.assertNotIn('All orders', self.rules())
        self.good('check', '--fresh')
        lists = json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))['lists']
        self.assertEqual([False] * 3, ['rows' in each or 'error' in each for each in lists], 'everything runs again')

    def test_two_numbers_on_one_chart(self):
        """Writing one of them by hand leaves the other as it was."""
        dashboard = shop()
        dashboard['tiles'][0].update(numbers=['n1', 'n5'])
        self.place(dashboard)
        self.good('write', 'n5', send={'chart': 'SELECT region, AVG(amount) AS v FROM shop.orders GROUP BY region'})
        self.good('check', '--database', self.database())
        reply = self.good('compare', '--filters', 'none', '--tile', 't1', send='Region,N1,N5\nNorth,150,75\nSouth,110,55\n')
        self.assertEqual(2, reply['counts']['right where compared'])
        self.assertIn('no column has its name', self.bad('compare', '--tile', 't1', send='Region,A,B\nNorth,150,75\n')['error'])

    def test_a_dashboard_is_read_again(self):
        """Both readings number things in their own order. What was found out stays with what it was about."""
        old, now = shop(), shop()
        old['numbers'][4].update(written=True, by=['region'], tile='t3', kept='N5', value='410', compared={'t3': True}, sql='SELECT mine', instead_of=None)
        old['numbers'][4].pop('why')
        old['numbers'][0].update(value='260', kept='N1', compared={'total': True, 't1': True})
        old['numbers'][1].update(value='260', kept='N2', compared={'total': True, 't2': True}, written=True, instead_of=old['numbers'][1]['sql'], sql='SELECT right_one')
        old['tiles'][0]['checked'], old['tiles'][1]['checked'] = {'n1': {'total': '260'}}, {'n2': {'total': '260'}}
        old['tiles'].append({'id': 't3', 'page': 'Overview', 'title': 'Running', 'by': ['region'], 'numbers': ['n5'], 'written': {'n5': 'SELECT mine'}, 'checked': {'n5': {'total': '410'}}})
        now['tiles'].append({'id': 't3', 'page': 'Overview', 'title': 'Running', 'by': ['region'], 'numbers': ['n5'], 'why': 'no rule'})
        new_ids = {'n1': 'n4', 'n2': 'n3', 'n3': 'n2', 'n4': 'n1', 'n5': 'n6', 'n6': 'n5', 't1': 't3', 't2': 't2', 't3': 't1'}
        now = json.loads(re.sub(r'"([nt][1-6])"', lambda found: f'"{new_ids[found[1]]}"', json.dumps(now)))
        for number in now['numbers']:
            number['name'] = next(each['name'] for each in old['numbers'] if new_ids[each['id']] == number['id'])
        now['tiles'] = [each for each in now['tiles'] if each['id'] != 't3']   # the first chart is gone
        self.assertEqual({}, boards.carry_over(now, old))
        found = {each['name']: each for each in now['numbers']}
        self.assertEqual(('SELECT mine', 't1', {'t1': True}, 'N5'), tuple(found['N5'][field] for field in ('sql', 'tile', 'compared', 'kept')))
        self.assertEqual(({'n6': 'SELECT mine'}, {'n6': {'total': '410'}}), tuple(now['tiles'][-1][field] for field in ('written', 'checked')))
        self.assertEqual(({'total': True}, 'N1'), (found['N1']['compared'], found['N1']['kept']))
        self.assertEqual(('SELECT right_one', {'total': True, 't2': True}), (found['N2']['sql'], found['N2']['compared']))
        now = shop()
        now['tiles'][0].update(by=['status'], sql='SELECT t.status, SUM(t.amount) AS v FROM shop.orders t GROUP BY t.status')
        now['numbers'][1]['formula'] = '[other]'
        self.assertEqual({'changed': [{'number': 'N2', 'before': '[n2]', 'now': '[other]'}], 'charts': ['Overview: n1 by region by status']}, boards.carry_over(now, old))
        self.assertEqual({'total': True}, now['numbers'][0]['compared'])
        self.assertEqual((None, 'N2'), (now['numbers'][1].get('compared'), now['numbers'][1]['kept']), 'so that keep takes the old rule away')

    def test_two_dashboards_with_almost_the_same_name(self):
        database = self.database()
        for name, sql in (('Shop EMEA', "SELECT SUM(t.amount) AS v\nFROM shop.orders t\nWHERE t.region = 'North'"), ('Shop', None)):
            dashboard = shop()
            dashboard['dashboard'] = name
            dashboard['numbers'][0]['sql'] = sql or dashboard['numbers'][0]['sql']
            self.place(dashboard, name.lower().replace(' ', '-'))
        for name in ('Shop EMEA', 'Shop'):
            self.good('check', '--database', database, '--dashboard', name)
        self.good('keep', '--dashboard', 'Shop EMEA')
        self.assertIn('N1', [each['name'] for each in self.good('keep', '--dashboard', 'Shop')['has_another_rule']])
        self.assertIn("WHERE t.region = 'North'", self.rules()['N1']['sql'])

    def test_what_someone_added_to_a_rule_stays(self):
        self.good('check', '--database', self.database())
        self.good('keep')
        path = self.state / 'definitions.json'
        kept = json.loads(path.read_text(encoding='utf-8'))
        next(each for each in kept['definitions'] if each['name'] == 'N6 (status is paid)').update(meaning='Paid orders.', rules={'exclusions': ['tests']}, trident='metric_01x', by=['month'], broken_down=[])
        path.write_text(json.dumps(kept), encoding='utf-8')
        self.good('describe', send={'n1': {'name': 'Money'}})
        self.good('keep')
        self.assertEqual({'Money', 'N2', 'N6 (status is paid)'}, set(self.rules()), 'the old name goes')
        self.assertEqual(('Paid orders.', {'exclusions': ['tests']}, 'metric_01x'), tuple(self.rules()['N6 (status is paid)'][field] for field in ('meaning', 'rules', 'trident')))
        self.assertFalse({'by', 'broken_down'} & set(self.rules()['N6 (status is paid)']), 'what it no longer is')
        left = self.good('metrics', 'workspace_01team')['left_out']
        self.assertIn(('N6 (status is paid)', 'It is in Trident already: someone shared this rule from here.'), [(each['name'], each['why']) for each in left])

    def test_a_no_to_sharing_one_rule_is_not_an_id(self):
        self.good('check', '--database', self.database())
        self.good('keep')
        path = self.state / 'definitions.json'
        kept = json.loads(path.read_text(encoding='utf-8'))
        for each in kept['definitions']:
            each['trident'] = 'no'   # what Analytics Agent notes when the person doesn't want to share it
        path.write_text(json.dumps(kept), encoding='utf-8')
        made = self.good('metrics', 'workspace_01team')
        self.assertIn('N6 (status is paid)', made['items'])
        self.assertNotIn('It is in Trident already: someone shared this rule from here.', [each['why'] for each in made['left_out']])

    def test_kept_although_it_differs_is_said_as_it_is(self):
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'N1': '900'})
        kept = self.good('keep', '--also', 'N1')
        self.assertEqual(['N1'], kept['kept_although_it_differs'])
        self.assertIn('although it differs', Path(kept['list']).read_text(encoding='utf-8'))

    def test_a_second_workspace(self):
        self.good('check', '--database', self.database())
        self.good('keep')
        made = self.good('metrics', 'workspace_01team')
        self.good('shared', 'workspace_01team', send={'N1': 'metric_01a', 'N2': 'metric_01b', 'N6 (status is paid)': 'metric_01c'})
        self.assertFalse(Path(made['file']).exists(), 'nobody has to tidy up')
        self.assertEqual(([], 2), (self.good('metrics', 'workspace_01team')['items'], len(self.good('metrics', 'workspace_01team')['queries'])), 'the metrics are there, the queries behind the charts are not')
        self.assertEqual(3, len(self.good('metrics', 'workspace_01other')['items']))

    def test_the_page_that_stays_says_that_the_metrics_are_shared(self):
        self.good('check', '--database', self.database())
        page = Path(self.good('keep')['file'])
        self.assertFalse('"step": "Shared"' in page.read_text(encoding='utf-8'))
        self.good('metrics', 'workspace_01team')
        self.good('shared', 'workspace_01team', send={'N1': 'metric_01a', 'N2': 'metric_01b', 'N6 (status is paid)': 'metric_01c'})
        self.assertTrue('"step": "Shared"' in page.read_text(encoding='utf-8'))

    def test_receipts_belong_to_the_workspace_that_prepared_them(self):
        self.good('check', '--database', self.database())
        self.good('keep')
        first = Path(self.good('metrics', 'workspace_first')['file'])
        second = Path(self.good('metrics', 'workspace_second', '--without', 'n2')['file'])
        self.assertEqual(('upload-workspace_first.json', 'upload-workspace_second.json'), (first.name, second.name))
        self.bad('shared', 'workspace_second', send={'N2': 'metric_01b'})
        self.bad('shared', '../other', send={'N1': 'metric_01a'})
        self.good('shared', 'workspace_first', send={'N1': 'metric_01a'})
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())
        self.good('shared', 'workspace_second', send={'N1': 'metric_01c'})

    def test_changed_metadata_is_sent_as_another_version(self):
        self.good('check', '--database', self.database())
        self.good('keep')
        self.good('metrics', 'workspace_team')
        self.good('shared', 'workspace_team', send={'N1': 'metric_01a'})
        self.good('describe', send={'n1': {'unit': 'USD', 'other_names': ['Sales']}})
        file = Path(self.good('metrics', 'workspace_team', '--without', 'n2', 'n6')['file'])
        item, = json.loads(file.read_text(encoding='utf-8'))['items']
        self.assertEqual(('Sales', 'USD', 2), (item['search_text'], item['definition']['output']['unit'], item['definition']['version']))

    def test_a_link_in_a_project_from_someone_else(self):
        outside = self.folder / 'outside.txt'
        outside.write_text('mine', encoding='utf-8')
        self.good('check', '--database', self.database())
        (self.state / 'dashboards/shop/what-moved.md').symlink_to(outside)
        self.good('keep')
        self.assertEqual('mine', outside.read_text(encoding='utf-8'))

    def test_a_long_list_comes_in_parts(self):
        dashboard = shop()
        dashboard['numbers'] += [number(f'n{at}', meaning='Something that takes a few words to say, as most of them do.') for at in range(10, 400)]
        self.place(dashboard)
        found, reply = [], self.good('numbers')
        while True:
            self.assertLess(len(json.dumps(reply)), 28_000)
            found += [each['id'] for each in reply['numbers']]
            if 'more' not in reply:
                break
            reply = self.good('numbers', *reply['more'].split('numbers ')[1].split())
        self.assertEqual([each['id'] for each in dashboard['numbers']], found)

    def test_a_query_for_power_bi(self):
        self.good('check', '--database', self.database())
        reply = self.good('dashboard')
        self.assertNotIn('not_in_it', reply)
        for part in ("VAR t1_n1 = SUMMARIZECOLUMNS('Orders'[region], \"@v\", [N1])", 'ROW("id", "n1", "parts", 1, "total", [N1], "low", BLANK(), "high", BLANK(), ',
                     '"high", MAXX(t1_n1, [@v])', "\"high_at\", IF(COUNTROWS(t1_n1_his) = 1, CONCATENATEX(t1_n1_his, 'Orders'[region]))", "CALCULATE([N6], 'Orders'[status] IN {\"paid\"})"):
            self.assertIn(part, reply['query'])
        self.assertNotIn('[N4]', reply['query'], 'a text has no number to compare')
        dashboard = shop()
        dashboard['tiles'][0]['some_parts'] = True   # the ten largest, or those over 100
        dashboard['numbers'][5]['filters'][0].update(op='top_n', value={'n': 10})
        self.place(dashboard)
        self.good('check', '--database', self.folder / 'data.sqlite')
        self.assertEqual(['t1 n1 by region', 'n6 N6 (top 10 status)'], self.good('dashboard')['not_in_it'])
        self.assertIn('Leave --fetch out', self.bad('dashboard', '--fetch')['error'])


class WarehouseTest(Case):
    """With a stand-in for a warehouse's command line tool, which reads the query on standard input and prints JSON."""

    def setUp(self):
        super().setUp()
        self.place()
        self.database()
        self.tool = self.folder / 'tool.py'
        self.tool.write_text(f'''import json, sqlite3, sys
open({str(self.folder / "calls")!r}, "a", encoding="utf-8").write("x")
con = sqlite3.connect("file::memory:", uri=True); con.execute("ATTACH {str(self.folder / "data.sqlite")!r} AS shop"); con.row_factory = sqlite3.Row
try: print(json.dumps([{{key.upper(): row[key] for key in row.keys()}} for row in con.execute(sys.stdin.read())]))
except sqlite3.Error as error: print(f"compilation error: {{error}}", file=sys.stderr); sys.exit(1)
''', encoding='utf-8')
        self.command = f'"{sys.executable}" "{self.tool}"'

    def test_one_bad_query_does_not_take_the_others_with_it(self):
        done = self.good('check', '--with', self.command)
        self.assertEqual({'not compared': 3, 'fails': 1, 'text': 1, 'not translated': 1}, done['counts'])
        self.assertIn('amont', done['fails'][0]['error'])
        self.assertLess(len((self.folder / 'calls').read_text(encoding='utf-8')), 12)

    def test_a_command_that_does_not_work_blames_no_number(self):
        self.assertIn('command itself', self.bad('check', '--with', f'"{sys.executable}" -c "import sys; sys.exit(3)"')['error'])
        self.assertIn('could not run', self.bad('check', '--with', 'no-such-tool --json')['error'])
        self.assertEqual('not run', self.states()['n3'])

    def test_a_tool_that_stops_working_halfway(self):
        """An expired sign-in says nothing about any number, and what had run is not lost."""
        script = self.tool.read_text(encoding='utf-8')
        self.tool.write_text(script.replace('con = ', f'if len(open({str(self.folder / "calls")!r}, encoding="utf-8").read()) > 4: print("sign in again", file=sys.stderr); sys.exit(1)\ncon = '), encoding='utf-8')
        self.assertIn('stopped working halfway', self.bad('check', '--with', self.command)['error'])
        self.assertNotIn('fails', self.states().values())
        self.tool.write_text(script, encoding='utf-8')
        self.assertEqual({'not compared': 3, 'fails': 1, 'text': 1, 'not translated': 1}, self.good('check', '--with', self.command)['counts'])

    def test_a_table_that_was_missing(self):
        con = sqlite3.connect(self.folder / 'data.sqlite')
        con.execute('ALTER TABLE orders RENAME TO away')
        con.commit()
        self.assertEqual(5, self.good('check', '--with', self.command)['counts']['fails'])
        con.execute('ALTER TABLE away RENAME TO orders')
        con.commit()
        con.close()
        self.assertEqual({'not compared': 3, 'fails': 1, 'text': 1, 'not translated': 1}, self.good('check', '--with', self.command, '--again')['counts'])

    def test_many_numbers_that_fail_cost_two_queries_each_at_most(self):
        dashboard = shop()
        dashboard['numbers'] = [number(f'n{n}', f'SELECT SUM(t.amount) + {n} AS v\nFROM shop.{"orders" if n % 10 == 0 else "gone"} t') for n in range(1, 41)]
        dashboard['tiles'] = []
        self.place(dashboard)
        self.assertEqual({'not compared': 4, 'fails': 36}, self.good('check', '--with', self.command)['counts'])
        self.assertLessEqual(len((self.folder / 'calls').read_text(encoding='utf-8')), 2 * 40)

    def test_a_warehouse_that_is_still_starting(self):
        """Databricks answers with an id first, and is asked again with that."""
        self.tool.write_text(self.tool.read_text(encoding='utf-8').split('try:')[0] + f'''
if "get" in sys.argv: request = open({str(self.folder / "asked")!r}, encoding="utf-8").read()
else:
    open({str(self.folder / "asked")!r}, "w", encoding="utf-8").write(open(sys.argv[-1][1:], encoding="utf-8").read())
    print(json.dumps({{"statement_id": "s1", "status": {{"state": "PENDING"}}}})); sys.exit()
assert sys.argv[-1].endswith("/statements/s1") and "--json" not in sys.argv, sys.argv
rows = con.execute(json.loads(request)["statement"])
print(json.dumps({{"status": {{"state": "SUCCEEDED"}}, "manifest": {{"schema": {{"columns": [{{"name": each[0]}} for each in rows.description]}}}}, "result": {{"data_array": [list(row) for row in rows]}}}}))
''', encoding='utf-8')
        dashboard = shop()
        dashboard['numbers'], dashboard['tiles'] = dashboard['numbers'][:1], []
        self.place(dashboard)
        self.assertEqual({'not compared': 1}, self.good('check', '--with', f'{self.command} api post /api/2.0/sql/statements --json @{{request:abc-1}}')['counts'])

    def test_with_a_connector_the_queries_go_back_and_forth(self):
        con = self.enterContext(closing(sqlite3.connect('file::memory:', uri=True)))
        con.execute('ATTACH ? AS shop', (str(self.folder / 'data.sqlite'),))
        con.row_factory = sqlite3.Row
        reply, asked = self.good('check'), 0
        while not reply.get('done'):
            for each in reply['run']:
                asked += 1
                try:
                    rows = [dict(row) for row in con.execute(each['sql'])]
                    reply = self.good('results', send=rows)
                except sqlite3.Error as error:
                    reply = self.good('results', send={'file': each['file'], 'error': str(error)})
                    break
            self.assertLess(asked, 15)
        self.assertEqual({'not compared': 3, 'fails': 1, 'text': 1, 'not translated': 1}, reply['counts'])
        con.close()

    def test_what_a_warehouse_tool_prints(self):
        rows = [{'id': 'n1', 'total': '5'}]
        for text in ('[{"ID": "n1", "TOTAL": "5"}]', 'Using warehouse WH\n[{"id": "n1", "total": "5"}]\nDone in 1 s', 'id;total\nn1;5\n', '{"columns": ["id", "total"], "rows": [["n1", "5"]]}', 'id,total\nn1,5\n', '[id]\t[total]\nn1\t5\n',
                     '{"status": {"state": "SUCCEEDED"}, "manifest": {"schema": {"columns": [{"name": "id"}, {"name": "total"}]}}, "result": {"data_array": [["n1", "5"]]}}'):
            self.assertEqual(rows, checks.rows_in(text), text)
        self.assertEqual({'error': 'no such table'}, checks.rows_in('{"status": {"state": "FAILED", "error": {"message": "no such table"}}}'))


class ShownNumbersTest(unittest.TestCase):
    def test_a_number_is_right_as_far_as_it_is_shown(self):
        cases = ((1187432, '1.2M', True), (1287432, '1.2M', False), (.6341, '63.4%', True), (63.41, '63.4 %', True), (.6441, '63.4%', False),
                 ('118681.0', '£118,681', True), (118682, '£118,681', False), (-80.2, '(80)', True), (80, '(80)', False), (1234.5, '1.234,50 €', True),
                 (1234, '1.234', None), (1.2341, '1.234', True), (1234, '1,234', True), (1.234, '1,234', None), (33800, '£33.8K', True), (-.031, '−3.1%', True), (1200, "CHF 1'200", True),
                 (None, '(Blank)', True), (5, '(Blank)', False), (None, '5', False), (1.5e9, '$1.5bn', True), (12345.6, '12 345,6 zł', True),
                 ('High', 'High', None), (5, 'n/a', None), (.1 + .2, .3, True), (118.681, '£118,681', False), ('25431876', '25,431,890', False),
                 (.37, '0%', None), (.63, '1%', None), (.5, '0.5%', None), (0, '0%', True), ('Infinity', '5', False), ('Infinity', 'Infinity', True),
                 ('1.186810005e+05', 118681.00049, True), ('12.5', 12.46, False), (1234567, '1,234,567', True),
                 (1200000, '1.2M', True), (1140000, '1.2M', False), (33900, '£33.8K', False),
                 (33845, '£33.8K', True), (1498000000, '$1.5bn', True), (1551000000, '$1.5bn', False),
                 (-.033, '−3.1%', False), (-.03104, '−3.1%', True), (.424, '42.4 %', True), (42.41, '42.4 %', True),
                 (.441, '42.4 %', False), (0.01, '1%', True), (.503, '0.50%', None), (0.007, '0.50%', False),
                 (0, 'Blank', False), (None, 'n/a', None), ('null', None, True), (18, '--', False),
                 (None, '∞', None), ('Infinity', '∞', True), (12345.59, '12 345,6 zł', True),
                 (12345.67, '12 345,6 zł', False), (1234.49, '1.234,50 €', False), (1234.504, '1.234,50 €', True),
                 (1201, "CHF 1'200", False), (1200.325, "CHF 1'200", True), (1235, '1.234', False),
                 (1.235, '1.234', False), (80.2, '80', True), (-80.6, '(80)', False), (.3, .1 + .2, True),
                 ('1.186810005e+05', 118681.0007, False))
        for ours, seen, same in cases:
            self.assertIs(same, shown.agrees(ours, seen), (ours, seen))
        self.assertIs(True, shown.agrees(.005, '0.5%', share=True))
        self.assertIs(False, shown.agrees(.5, '0.5%', share=True))
        self.assertIs(True, shown.agrees(.5, '0.5%', share=False))
        self.assertEqual([True, False, None], [shown.is_share(form) for form in ('0.0%;-0.0%', '0.0"%"', '#,0')])

    def test_numbers_are_written_for_people(self):
        for value, form, text in ((.37444444444444447, '0.0%', '37.4%'), ('113412.0', None, '113,412'), (126.01333333333334, '#,0', '126.01'), (.0034567, None, '0.003457'), (-1234567.891, None, '-1,234,567.89'),
                                  ('High', None, 'High'), (None, None, 'nothing'), (0, None, '0'), (1.5e15, None, '1,500,000,000,000,000'), ('40.4%', '0.0%', '40.4%'), (12, '0.0%', '1,200%')):
            self.assertEqual(text, shown.plainly(value, form), value)
        self.assertEqual(('0.12345', '0.12346'), shown.side_by_side(.12345, .12346))
        self.assertEqual([('37.4%', '40.4%')] * 3 + [('37.4%', '40.4')], [shown.side_by_side('0.374', seen, '0.0%') for seen in (.404, '0.404', '40.4%', '40.4')])
        self.assertEqual(('126.013', '126.0131'), shown.side_by_side(126.013, 126.0131), 'a difference must be seen')

    def test_the_other_numbers_say_which_mark_is_the_decimal_one(self):
        self.assertEqual([',', '.', None, '.', ','], [shown.decimal_mark(texts) for texts in (['1.234', '34,1 %'], ['1,234', '5.5'], ['1.234', '2.000'], ['1,234,567'], ['1.234.567'])])
        self.assertIs(True, shown.agrees(1234, '1.234', mark=','))
        self.assertIs(False, shown.agrees(1.234, '1.234', mark=','))


class WholeCase(Case):
    """From the file to metrics for Trident, with the engine. Skips where its packages are not in uv's cache."""

    def setUp(self):
        super().setUp()
        self.report = template(self.folder / 'Site performance.pbit')
        path = self.folder / 'site.sqlite'
        con = sqlite3.connect(path)
        for file in (FIXTURES / 'powerbi').glob('*.csv'):
            with file.open(encoding='utf-8', newline='') as handle:
                names, *rows = csv.reader(handle)
            con.execute(f'CREATE TABLE {file.stem} ({", ".join(f"{name} NUMERIC" for name in names)})')
            con.executemany(f'INSERT INTO {file.stem} VALUES ({", ".join("?" * len(names))})', [[value or None for value in row] for row in rows])
        con.commit()
        con.close()
        self.data = path

    def read(self, *arguments, **options):
        reply = self.run_it('read', *arguments, '--dialect', 'sqlite', **options)
        if '--check' in reply.get('next', ''):
            self.skipTest(reply['error'])
        self.assertTrue(reply['ok'], reply)
        return reply


class WholeDashboardTest(WholeCase):
    def test_a_power_bi_report(self):
        reply = self.read(self.report)
        self.assertEqual((4, 4, [{'page': 'Site Performance', 'tiles': 6, 'translated': 6}]), (reply['numbers'], reply['translated'], reply['pages']))
        self.good('describe', send={'Rework Cost': {'name': 'Rework', 'other_names': ['snagging cost'], 'unit': 'GBP'}})
        self.assertTrue(self.good('check', '--database', self.data)['done'])
        compared = self.good('compare', '--filters', 'none', send={'Gross Margin': '£118,681', 'Rework': '£33,800', 'Material Waste': '7,646.50', 'Late Jobs': '2'})
        self.assertEqual({'right': 2, 'right in total': 2}, compared['counts'])
        self.assertEqual(4, len(self.good('keep')['moved']))
        made = self.good('metrics', 'workspace_01team')
        self.assertEqual(4, len(made['items']))
        rework = next(each for each in json.loads(Path(made['file']).read_text(encoding='utf-8'))['items'] if each['name'] == 'rework')
        self.assertEqual(('Rework', 'workspace_01team', 'snagging cost', 'GBP', 1), (rework['display_name'], rework['workspace_id'], rework['search_text'],
                                                                                   rework['definition']['output']['unit'], rework['definition']['version']))
        self.assertTrue(rework['source_id'].startswith('bi-migration/'))
        items = {each['name']: each['definition'] for each in json.loads(Path(made['file']).read_text(encoding='utf-8'))['items']}
        self.assertEqual({'crew_name': 'string', 'crew_type': 'string', 'project_id': 'string', 'work_date': 'timestamp'}, {each['name']: each['datatype'] for each in items['rework']['dimensions']}, 'not the row itself, and not the task type that the number fixes')
        self.assertEqual(('GBP', None), (items['gross-margin']['output'].get('unit'), items['late-jobs']['output'].get('unit')), 'what the format says')
        self.assertEqual('t.work_date', rework['definition']['source']['timeframe_column'])
        self.good('shared', 'workspace_01team', send={'Rework': 'metric_01abc', 'Late Jobs': 'metric_01abd'})
        self.assertEqual('metric_01abc', self.rules()['Rework']['trident'])
        self.assertEqual({'Rework', 'Late Jobs'}, set(self.good('metrics', 'workspace_01team')['there_already']))

    def test_a_number_that_only_means_something_in_its_chart(self):
        """A running total on its own is the total, and everyone's rank together is 1. The rule is what the chart shows. A number that is
        on a card too, or that a chart only breaks down, stays a number of its own."""
        running = 'CALCULATE([Revenue], FILTER(ALLSELECTED(Dates[date]), Dates[date] <= MAX(Dates[date])))'
        report = pbi.project(self.folder / 'shop', [
            pbi.visual(['Revenue', 'Running'], 'month', table='Dates'), pbi.visual('Rank', 'month', table='Dates'), pbi.visual('Paid', 'region'), pbi.visual('Revenue', 'region'),
            pbi.visual('To date'), pbi.visual('To date', 'month', table='Dates')],
            {'region': 'string', 'status': 'string', 'amount': 'double', 'order_date': 'dateTime'},
            {'Revenue': 'SUM(Orders[amount])', 'Running': running, 'To date': running, 'Rank': 'RANKX(ALL(Dates[month]), [Revenue])',
             'Paid': 'CALCULATE([Revenue], ALL(Orders[status]), Orders[status] = "paid")'},
            dates={'date': 'dateTime', 'month': 'string'}, typed=False)
        reply = self.run_it('read', report, '--dialect', 'snowflake')
        if '--check' in reply.get('next', ''):
            self.skipTest(reply['error'])
        numbers = {each['name']: each for each in self.good('numbers')['numbers']}
        self.assertEqual({'Revenue': None, 'Running': ['month'], 'Rank': ['month'], 'Paid': None, 'To date': None}, {name: each.get('by') for name, each in numbers.items()}, reply)
        reply = self.good('check')
        while not reply.get('done'):
            asked = [name for each in reply['run'] for name in re.findall(r"SELECT '([\w.-]+)' (?:AS )?id", Path(each['file']).read_text(encoding='utf-8'))]
            reply = self.good('results', send=[{'id': name, 'parts': 2, 'total': '9', 'low': '4', 'high': '5'} for name in asked])
        self.good('keep')
        rule = self.rules()['Running']
        self.assertEqual(['month'], rule['by'])
        self.assertIn(rule['column'], '\n'.join(rule['sql']))
        self.assertRegex('\n'.join(rule['sql']), r'(?i)over|<=')
        left = self.good('metrics', 'workspace_01team')
        self.assertEqual(({'Revenue', 'To date'}, {'Running', 'Rank'}, [{'into': 'Revenue', 'names': ['Paid']}]), (set(left['items']), {each['name'] for each in left['left_out']}, left['folded']))
        chart, = self.rules()['To date']['broken_down']
        self.assertEqual((['month'], True), (chart['by'], 'month' in '\n'.join(chart['sql']).lower()))
        self.assertNotIn('broken_down', self.rules()['Paid'], 'anyone can break that one down')
        saved = next(each for each in json.loads(Path(left['file']).read_text(encoding='utf-8'))['items'] if each['display_name'] == 'To date')
        self.assertIn("by month the dashboard works it out in another way, so don't group it", saved['description'])

    def test_a_query_with_comments_and_the_largest_few(self):
        """SQL that people type has notes in it, with any sign. And a chart of the largest two regions is about revenue, not about those two."""
        with closing(sqlite3.connect(self.data)) as con:
            con.executescript("CREATE TABLE orders (region TEXT, amount REAL); INSERT INTO orders VALUES ('N', 5), ('S', 3), ('W', 1), ('W', 1);")
        typed = """-- the team's orders; don't edit (see "orders")
SELECT o.region AS "Region", -- where it's shipped
       o.amount AS amount /* what's paid; not `asked` */
FROM site.orders o"""
        report = pbi.project(self.folder / 'shop', [pbi.visual('Revenue', 'Region', [pbi.top(2, 'Region', 'Revenue')])], {'Region': 'string', 'amount': 'double'},
                             {'Revenue': 'SUM(Orders[amount])'}, typed=typed)
        self.read(report)
        done = self.good('check', '--database', self.data)
        self.assertEqual(({'not compared': 1}, None), (done['counts'], done.get('charts_that_fail')))
        revenue, = self.good('numbers', 'n1')['numbers']
        self.assertEqual(('Revenue', 10), (revenue['name'], float(revenue['value'])))
        self.assertNotIn('--', revenue['sql'])
        self.good('keep')
        made, = json.loads(Path(self.good('metrics', 'workspace_01team')['file']).read_text(encoding='utf-8'))['items']
        self.assertEqual(['Region'], [each['name'] for each in made['definition']['dimensions']])

    def test_a_measure_that_is_named_with_its_table(self):
        """Orders[Revenue] is the measure, in quotes or not. Orders[amount] stays the column, and a text stays a text."""
        report = pbi.project(self.folder / 'shop', [pbi.visual('Per order'), pbi.visual('Said')], {'region': 'string', 'amount': 'double'}, {
            'Revenue': 'SUM(Orders[amount])', 'Orders': 'COUNTROWS(Orders)', 'Per order': "DIVIDE('Orders'[Revenue], Orders[Orders])", 'Said': '"Orders[Revenue]"'})
        self.read(report)
        numbers = {each['name']: each for each in self.good('numbers')['numbers']}
        self.assertEqual('DIVIDE([Revenue], [Orders])', numbers['Per order']['formula'])
        self.assertEqual('"Orders[Revenue]"', numbers['Said']['formula'])
        self.assertRegex(self.good('numbers', numbers['Per order']['id'])['numbers'][0]['sql'], r'(?is)sum\(t\.amount\).*/.*count\(\*\)')

    def test_a_filter_that_does_not_reach_a_number_is_not_in_its_name(self):
        """A choice on a table that nothing links to the orders changes nothing on the dashboard. One that the formula reads does."""
        choice = pbi.limit('month', pbi.is_in('month', "'May'"), table='Dates')
        report = pbi.project(self.folder / 'shop', [pbi.visual('Revenue', filters=[choice]), pbi.visual('Revenue', 'region')], {'region': 'string', 'amount': 'double', 'order_date': 'dateTime'},
                             {'Revenue': 'SUM(Orders[amount])'}, dates={'date': 'dateTime', 'month': 'string'}, typed=False, linked=False)
        self.read(report)
        self.assertEqual(['Revenue'], [each['name'] for each in self.good('numbers')['numbers']])

    def test_the_dashboard_changed(self):
        self.read(self.report)
        self.good('describe', send={'Rework Cost': {'name': 'Rework'}, 'Late Jobs': {'meaning': 'More than a week late.'}})
        self.good('check', '--database', self.data)
        self.assertEqual('nothing changed', self.read(self.report)['since_last_time'])
        self.assertEqual({'not compared': 4}, self.good('list')['dashboards'][0]['counts'], 'what ran stays')
        parts = self.folder / 'parts'
        shutil.copytree(FIXTURES / 'powerbi/site-performance.pbit.parts', parts)
        model = next(path for path in parts.rglob('*') if path.is_file() and b'wasted_value_gbp' in path.read_bytes())
        encoding = 'utf-16-le' if b'\x00' in model.read_bytes()[:40] else 'utf-8'
        text = model.read_text(encoding=encoding)
        self.assertIn('SUM(DELIVERED_MATERIALS[wasted_value_gbp])', text)
        model.write_text(text.replace('SUM(DELIVERED_MATERIALS[wasted_value_gbp])', 'SUM(DELIVERED_MATERIALS[delivered_value_gbp])'), encoding=encoding)
        shutil.make_archive(str(self.folder / 'new'), 'zip', parts)
        os.replace(self.folder / 'new.zip', self.report)
        since = self.read(self.report)['since_last_time']
        self.assertEqual(['Material Waste'], [each['number'] for each in since['changed']])
        self.assertEqual({'n': 1, 'kept_names': True}, {'n': list(self.states().values()).count('not run'), 'kept_names': 'Rework' in json.dumps(self.good('numbers'))})


class OtherDashboardsTest(WholeCase):
    def test_a_tableau_workbook_with_formulas_on_no_sheet(self):
        reply = self.read(FIXTURES / 'tableau/box-office-pulse.twb')
        self.assertEqual((7, {'Total Fees', 'Avg Ticket Price', 'Tickets per Order'}), (reply['numbers'], set(reply['on_no_tile'])))
        self.assertEqual((7, None), (reply['translated'], reply.get('not_translated')), 'the average over orders too, which counts at another level')
        sales = next(each for each in self.good('numbers')['numbers'] if each['name'] == 'Gross Sales')
        self.assertEqual(['t.event_date', 't.order_date', 't.order_ts'], sales['dates'])
        self.assertIn(sales['id'], reply['which_date'])
        self.assertIn('one of these', self.bad('describe', send={'Gross Sales': {'date': 't.paid_on'}})['error'])
        self.good('describe', send={'Gross Sales': {'date': 't.order_date'}})

    def test_every_filter_is_named_for_what_it_does(self):
        """A number that leaves cancelled orders out must never be called cancelled orders."""
        month = {'And': {'Left': pbi.compares('order_date', 2, "datetime'2026-01-01T00:00:00'"), 'Right': pbi.compares('order_date', 3, "datetime'2026-04-01T00:00:00'")}}
        begins = {'Or': {'Left': pbi.is_in('region', "'N'"), 'Right': {'StartsWith': {'Left': pbi.there('region'), 'Right': {'Literal': {'Value': "'S'"}}}}}}
        over = pbi.compares('', 1, '100D', {'Measure': {'Expression': {'SourceRef': {'Source': 'o'}}, 'Property': 'Revenue'}})
        report = pbi.project(self.folder / 'shop', [
            pbi.visual('Revenue'), pbi.visual('Revenue', 'region', [pbi.limit('region'), pbi.limit('status')]),
            pbi.visual('Revenue', filters=[pbi.limit('status', {'Not': {'Expression': pbi.is_in('status', "'cancelled'")}})]),
            *(pbi.visual('Orders', filters=[pbi.limit('amount', pbi.compares('amount', kind, '60D'))]) for kind in (1, 2, 3, 4)),
            pbi.visual('Revenue', filters=[pbi.limit('order_date', month)]), pbi.visual('Revenue', filters=[pbi.limit('region', begins)]),
            pbi.visual('Revenue', filters=[pbi.limit('region', pbi.is_in('region', 'null'))]), pbi.visual('Revenue', filters=[pbi.limit('year', pbi.is_in('year', '2026L'))]),
            pbi.visual('Revenue', filters=[pbi.limit('is_new', pbi.is_in('is_new', 'true'))]),
            pbi.visual('Revenue', 'status', [pbi.limit('Revenue', over, pbi.measure('Revenue'))]), pbi.visual('Target'), pbi.visual('Title')],
            {'region': 'string', 'status': 'string', 'amount': 'double', 'year': 'int64', 'is_new': 'boolean', 'order_date': 'dateTime'},
            {'Revenue': {'expression': 'SUM(Orders[amount])', 'description': 'All money we took.'}, 'Orders': 'COUNTROWS(Orders)', 'Target': '1000000', 'Title': '"Sales overview"', 'Nothing': 'BLANK()'})
        reply = self.read(report)
        self.assertEqual({'Target', 'Title', 'Nothing'}, set(reply['fixed_or_text']))
        numbers = {each['name']: each for each in self.good('numbers')['numbers']}
        self.assertEqual({'Target', 'Title', 'Nothing', 'Revenue', 'Revenue (status is not cancelled)', 'Orders (amount is more than 60)', 'Orders (amount is at least 60)',
                          'Orders (amount is less than 60)', 'Orders (amount is at most 60)', 'Revenue (order_date is at least 2026-01-01 and order_date is less than 2026-04-01)',
                          'Revenue (region is N or region starts with S)', 'Revenue (region is empty)', 'Revenue (year is 2026)', 'Revenue (is_new is true)'}, set(numbers))
        self.assertEqual(('All money we took.', None), (numbers['Revenue']['meaning'], numbers['Revenue (year is 2026)'].get('meaning')))
        con = sqlite3.connect(self.data)
        con.execute('CREATE TABLE orders (region TEXT, status TEXT, amount REAL, year INTEGER, is_new TEXT, order_date TEXT)')
        con.executemany('INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)', [('N', 'paid', 70, 2026, 'true', '2026-02-01'), ('S', 'cancelled', 60, 2025, 'false', '2025-02-01')])
        con.commit()
        con.close()
        done = self.good('check', '--database', self.data)
        self.assertEqual({'not compared': 10, 'not translated': 1, 'text': 3}, done['counts'], done)
        self.assertEqual(['Revenue (region is N or region starts with S)'], [each['name'] for each in reply['not_translated']], 'the engine has no such test for SQLite')
        asked = self.good('dashboard')
        for part in ("NOT 'Orders'[status] IN {\"cancelled\"}", "'Orders'[amount] > 60)", "'Orders'[amount] <= 60)", "'Orders'[year] IN {2026}", "'Orders'[is_new] IN {TRUE()}",
                     "[Revenue], 'Orders'[order_date] >= DATE(2026, 1, 1), 'Orders'[order_date] < DATE(2026, 4, 1))", "ISBLANK('Orders'[region])"):
            self.assertIn(part, asked['query'])
        self.assertEqual(1, len(asked['not_in_it']), 'only the chart that shows some of its parts')
        self.assertRegex(asked['not_in_it'][0], r'^t\d+ Revenue$')
        self.assertNotIn('is 2026', self.good('dashboard', '--without', 'Revenue (year is 2026)')['query'])

    def test_a_paginated_report(self):
        reply = self.read(FIXTURES / 'powerbi/Sales.rdl')
        self.assertEqual((1, 1), (reply['numbers'], reply['translated']))
        made, = self.good('numbers', 'n1')['numbers']
        self.assertIn("status = 'Paid'", made['sql'], 'with the choice the report is saved with')
        self.assertIn('no model that can be asked', self.bad('dashboard')['error'])

    def test_the_tables_are_somewhere_else_now(self):
        """The queries name the new place, also when the dashboard is read again, and what was found stays."""
        self.read(self.report)
        reply = self.good('read', self.report, '--dialect', 'sqlite', '--moved', 'site=main')
        self.assertNotIn('site.', json.dumps([each.get('sql') for each in self.good('numbers', 'n1', 'n2')['numbers']]))
        again = self.good('read', self.report, '--dialect', 'sqlite')
        self.assertEqual((reply['numbers'], 'nothing changed'), (again['numbers'], again['since_last_time']))
        self.assertIn('OLD=NEW', self.bad('read', self.report, '--moved', 'site')['error'])

    def test_what_cannot_be_read(self):
        (self.folder / 'notes.txt').write_text('x', encoding='utf-8')
        for where, word in ((self.folder / 'notes.txt', "can't be read"), (self.folder / 'none.pbix', 'no file'), (self.project, 'no Power BI or Tableau file'),
                            ('https://app.powerbi.com/groups/me/reports/0a1b2c3d-0000-4000-8000-000000000001', 'My workspace'),
                            ('https://app.powerbi.com/groups/0a1b2c3d-0000-4000-8000-000000000001/dashboards/0a1b2c3d-0000-4000-8000-000000000002', 'Open one report'), ('https://example.com/report', 'not the address'),
                            ('https://public.tableau.com/app/profile/someone/viz/Sales/Overview', 'Tableau Public'), ('https://public.tableau.com/views/Sales/Overview', 'Tableau Public')):
            self.assertIn(word, self.bad('read', where)['error'], where)
        self.assertIn('Read one at a time', self.bad('read', self.two_reports())['error'])

    def two_reports(self):
        folder = self.folder / 'two'
        folder.mkdir()
        for name in ('a.twb', 'b.twb'):
            (folder / name).write_text('<workbook/>', encoding='utf-8')
        return folder


if __name__ == '__main__':
    unittest.main()
