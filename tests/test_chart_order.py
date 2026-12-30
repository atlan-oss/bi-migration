"""Chart comparisons through the commands a person runs."""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import sys

from test_migrate import Case, number, shop, tile
import checks


class ChartOrderTest(Case):
    def chart(self, labels, rows, kind='date', by='month', dialect='sqlite'):
        dashboard = shop()
        dashboard['dialect'] = dialect
        dashboard['tables'][0]['columns'][by] = kind
        dashboard['numbers'] = [number('n1', 'SELECT SUM(t.amount) AS v FROM shop.orders t')]
        dashboard['tiles'] = [tile('t1', 'n1', by, f'SELECT t.{by}, SUM(t.amount) AS v FROM shop.orders t GROUP BY t.{by}')]
        self.place(dashboard)
        path = self.database(f'CREATE TABLE orders ({by} {kind}, amount REAL);')
        with closing(sqlite3.connect(path)) as con, con:
            con.executemany('INSERT INTO orders VALUES (?, ?)', rows)
        self.labels, self.path = labels, path

    def export(self, values, labels=None):
        return self.good('compare', '--filters', 'none', '--tile', 't1', send='Axis,N1\n' + '\n'.join(f'{name},{value}' for name, value in zip(labels or self.labels, values)))

    def test_export_compares_each_month_even_when_the_facts_match(self):
        self.chart(['July 2025', 'August 2025', 'September 2025', 'October 2025', 'November 2025'],
                   [('2025-07-01', 1), ('2025-08-01', 100), ('2025-09-01', 50), ('2025-10-01', 60), ('2025-11-01', 70)])
        self.good('check', '--database', self.path)
        self.assertEqual(1, self.export([1, 100, 60, 40, 80])['counts']['right where compared'])
        export = self.folder / 'chart.csv'
        export.write_text('Month,N1\nJuly 2025,1\nAugust 2025,100\nSeptember 2025,60\nOctober 2025,40\nNovember 2025,80\n', encoding='utf-8')
        reply = self.good('compare', '--filters', 'none', '--tile', 't1', export, '--database', self.path)
        self.assertIn('3 of 5 months differ, such as September 2025: 50 on the data, 60 on the dashboard.', reply['differs'][0]['how'])
        export.write_text('Month,N1\nNovember 2025,70\nOctober 2025,60\nSeptember 2025,50\nAugust 2025,100\nJuly 2025,1\n', encoding='utf-8')
        self.assertEqual(1, self.good('compare', '--filters', 'none', '--tile', 't1', export, '--database', self.path)['counts']['right'])
        self.assertEqual(['t1'], self.good('numbers', 'n1')['numbers'][0]['every_part'])
        self.assertIn('every value matches', Path(self.good('keep')['list']).read_text(encoding='utf-8'))
        self.good('check', '--fresh', '--database', self.path)
        self.assertNotIn('every_part', self.good('numbers', 'n1')['numbers'][0])

    def test_months_swapped_shifted_and_unchanged(self):
        self.chart(['June 2024', 'July 2024'], [('2024-06-01', 6), ('2024-07-01', 3)])
        self.good('check', '--database', self.path)
        self.assertEqual([], self.export([6, 3])['differs'])
        self.assertIn('The same total, but not in the same months: the lowest is in July 2024 on the data, and in June 2024 on the dashboard.',
                      self.export([3, 6])['differs'][0]['how'])
        self.assertIn('the lowest is in July 2024 on the data, and in August 2024 on the dashboard.',
                      self.export([6, 3], ['July 2024', 'August 2024'])['differs'][0]['how'])
        report = Path(self.good('keep')['list'])
        page = Path(self.good('page', '--file')['file'])
        for path in (report, page):
            text = path.read_text(encoding='utf-8')
            self.assertEqual(1, text.count('For each chart we compare how many parts'))
            self.assertIn('The same total, but not in the same months', text)
            self.assertNotIn('in_order', text)

    def test_date_labels_and_a_month_without_a_value(self):
        self.chart(['June 2024', 'July 2024'], [('2024-06-01', 6), ('2024-07-01', 3), ('2024-08-01', None)])
        self.good('check', '--database', self.path)
        for labels in [('June 2024', 'July 2024'), ('Jun 24', 'Jul 24'), ('2024-06', '2024-07'),
                       ('6/1/2024', '7/1/2024'), ('1.6.2024', '1.7.2024'), ('June 2024', '7/1/2024')]:
            with self.subTest(labels=labels):
                reply = self.export([6, 3], labels)
                self.assertEqual(([], [], {'right where compared': 1}),
                                 (reply['differs'], reply['could_not_compare'], reply['counts']))
        for labels in [('June 2024', 'unreadable'), ('June 2024', 'June 2024')]:
            self.assertIn("the dates weren't compared", self.export([6, 3], labels)['could_not_compare'][0])

    def test_quarters_and_text(self):
        self.chart(['Q2 2024', 'Q3 2024'], [('2024-04-01', 6), ('2024-07-01', 3)], by='quarter')
        self.good('check', '--database', self.path)
        self.assertEqual([], self.export([6, 3])['could_not_compare'])
        self.assertIn('same quarters', self.export([3, 6])['differs'][0]['how'])

    def test_text_has_no_order_fact(self):
        self.chart(['North', 'South'], [('North', 6), ('South', 3)], kind='string', by='region')
        self.good('check', '--database', self.path)
        query = self.good('dashboard')['query']
        self.assertNotIn('RANKX', query)
        self.assertIn('the lowest is South on the data, and North on the dashboard', self.export([3, 6])['differs'][0]['how'])

    def test_numeric_places_and_blank_axis(self):
        self.chart(['2', '10', '20', '30', ''], [(2, 0), (10, 20), (20, 30), (30, 60), (None, 100)], kind='integer', by='score')
        self.good('check', '--database', self.path)
        self.assertEqual([], self.export([0, 20, 30, 60, 100])['differs'])
        self.assertEqual('The same total, lowest and highest, but they stand in other places.',
                         self.export([0, 30, 20, 60, 100])['differs'][0]['how'])

    def test_a_month_that_is_a_number_is_named_as_one(self):
        self.chart(['6', '7', '8'], [(6, 60), (7, 30), (8, 90)], kind='integer')
        self.good('check', '--database', self.path)
        self.assertEqual([], self.export([60, 30, 90])['differs'])
        self.assertIn('the lowest is in 7 on the data, and in 6 on the dashboard', self.export([30, 60, 90])['differs'][0]['how'])

    def test_the_order_needs_nothing_that_a_warehouse_lacks(self):
        """Redshift refuses a running count without a frame. Blank parts sort first in some warehouses and last in others."""
        for dialect in ('sqlite', 'tsql', 'redshift', 'snowflake'):
            sql = checks.query_for_chart('t1.n1', 'SELECT m, v FROM t', 'v', 'm', dialect, 'date')
            self.assertNotRegex(sql, r'(?:COUNT|SUM|MIN|MAX)\([^()]*\) ?OVER ?\(ORDER BY')
            self.assertIn('RANK() OVER(PARTITION BY CASE WHEN p.m IS NULL', sql)

    def test_old_project_checks_again_without_losing_the_verdict(self):
        self.chart(['June 2024', 'July 2024'], [('2024-06-01', 6), ('2024-07-01', 3)])
        self.good('check', '--database', self.path)
        self.export([6, 3])
        saved = self.state / 'dashboards/shop/dashboard.json'
        board = json.loads(saved.read_text(encoding='utf-8'))
        found = board['tiles'][0]['checked']['n1']
        found.pop('in_order', None)
        found['low_at'] = '2024-07-01 00:00:00'
        saved.write_text(json.dumps(board), encoding='utf-8')
        self.assertEqual({'n1': 'right where compared'}, self.states())
        self.good('check', '--database', self.path)
        self.assertEqual({'n1': 'right where compared'}, self.states())
        self.assertEqual(12, float(json.loads(saved.read_text(encoding='utf-8'))['tiles'][0]['checked']['n1']['in_order']))

    def test_power_bi_order_for_sql_server_rounding_and_five_thousand_days(self):
        self.chart([], [], by='day', dialect='tsql')
        rank_sum = 5000 * 5001 // 2
        ours = {'id': 't1.n1', 'parts': 5000, 'total': '4.37857e+06', 'low': '875.714', 'high': '875.714',
                'low_at': '2020-01-01', 'high_at': '2020-01-01', 'in_order': '1.09486e+10'}
        self.good('results', send=[{'id': 'n1', 'parts': 1, 'total': ours['total']}, ours])
        query = self.good('dashboard')['query']
        self.assertIn('RANKX', query)
        self.assertIn('NOT ISBLANK', query)
        self.assertIn('"yyyy-mm-dd"', query)
        seen = {**ours, 'total': 5000 * 875.7143, 'low': 875.7143, 'high': 875.7143, 'in_order': round(rank_sum * 875.7143, 4)}
        self.assertEqual([], self.good('compare', '--filters', 'none', send=[seen])['differs'])
        self.assertEqual([], self.good('compare', '--filters', 'none', send=[seen])['could_not_compare'])

    def test_money_rounding_on_a_chart_with_five_thousand_days(self):
        days = [str(date(2010, 1, 1) + timedelta(days=i)) for i in range(5000)]
        amount, displayed = 6130 / 7, 875.7143
        self.chart(days, [(day, amount) for day in days], by='day')
        self.good('check', '--database', self.path)
        self.assertEqual([], self.export([displayed] * len(days))['differs'])
        seen = {'id': 't1.n1', 'parts': len(days), 'total': round(displayed * len(days), 4),
                'low': displayed, 'high': displayed, 'in_order': round(displayed * len(days) * (len(days) + 1) / 2, 4)}
        self.assertEqual([], self.good('compare', '--filters', 'none', send=[seen])['differs'])

    def test_connector_and_command_line_tool_return_the_order_fact(self):
        self.chart(['2024-06', '2024-07'], [('2024-06-01', 6), ('2024-07-01', 3)])
        tool = self.folder / 'tool.py'
        tool.write_text('import json, sqlite3, sys\n'
                        'with sqlite3.connect(sys.argv[1]) as db:\n'
                        '    db.execute("ATTACH ? AS shop", [sys.argv[1]])\n'
                        '    db.row_factory = sqlite3.Row\n'
                        '    print(json.dumps([dict(row) for row in db.execute(sys.stdin.read())]))\n', encoding='utf-8')
        with closing(sqlite3.connect(self.path)) as con:
            con.execute('ATTACH ? AS shop', (str(self.path),))
            con.row_factory = sqlite3.Row
            reply = self.good('check')
            for _ in range(2):
                self.assertEqual(1, len(reply['run']))
                rows = [dict(row) for row in con.execute(reply['run'][0]['sql'])]
                reply = self.good('results', send={'1.sql': rows})   # by file, as the queries came
            self.assertTrue(reply['done'])
            self.assertEqual(12, float(rows[0]['in_order']))
        command = f'"{sys.executable}" "{tool}" "{self.path}"'
        self.assertTrue(self.good('check', '--fresh', '--with', command)['done'])
        self.assertIn('same months', self.export([3, 6])['differs'][0]['how'])
        reply = self.good('compare', '--filters', 'none', '--tile', 't1', '--with', command, send='Month,N1\n2024-07,3\nJune 2024,6')
        self.assertEqual(1, reply['counts']['right'])
        self.assertEqual(['t1'], self.good('numbers', 'n1')['numbers'][0]['every_part'])
        reply = self.good('check', '--with', command + ' another')
        self.assertIn('everything runs again', reply['note'])
        self.assertEqual(64, len(json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))['ran_on']))

    def test_sixty_months_with_two_neighbours_swapped(self):
        labels = [f'{2020 + i // 12}-{i % 12 + 1:02d}-01' for i in range(60)]
        values = [10000 + 20 * i for i in range(60)]
        self.chart(labels, list(zip(labels, values)))
        self.good('check', '--database', self.path)
        values[29], values[30] = values[30], values[29]
        self.assertEqual('The same total, lowest and highest, but they stand in other months.', self.export([f'{v:.2f}' for v in values])['differs'][0]['how'])
