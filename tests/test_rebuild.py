"""What goes into the page that stands in for the dashboard: its tiles and charts, each as the dashboard has it."""
from contextlib import closing
from datetime import date, timedelta
from html import unescape
import json
from pathlib import Path
import sqlite3

from test_migrate import Case, number, shop, tile
import board as boards
import rebuild


class PageCase(Case):
    def chart(self, visual=None, by='region', kind='string', rows=(('North', 150), ('South', -20), ('East', 60)), sql=None):
        dashboard = {**shop(), 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v FROM shop.orders t', format='£#,##0')]}
        dashboard['tables'][0]['columns'] = {by: kind}
        dashboard['tiles'] = [{'id': 't1', 'page': 'Overview', 'title': 'Revenue', 'by': [], 'numbers': ['n1'], 'visual': 'card', 'subtitle': 'All money we took'},
                              {**tile('t2', 'n1', by, sql or f'SELECT t.{by}, SUM(t.amount) AS v FROM shop.orders t GROUP BY t.{by}'), **({'visual': visual} if visual else {})}]
        self.place(dashboard)
        values = ', '.join(f"('{name}', {value})" for name, value in rows)
        return self.database(f'DROP TABLE IF EXISTS orders; CREATE TABLE orders ({by} TEXT, amount REAL); INSERT INTO orders VALUES {values};')

    def spec(self, database):
        self.good('check', '--database', database)
        board = boards.Dashboard(self.state / 'dashboards/shop')
        made, *_ = rebuild.spec(board, rebuild.parts_of(board, database=Path(database)))
        return made['pages'][0]


class RebuildTest(PageCase):
    def test_each_tile_and_every_part_of_each_chart_in_the_dashboards_own_format(self):
        page = self.spec(self.chart('clusteredBarChart', rows=(('North', 7646.5), ('South', -20), ('East', 60))))
        self.assertEqual({'id': 't1.n1', 'title': 'Revenue', 'value': 7686.5, 'text': '£7,687', 'exact': '£7,686.50', 'note': 'All money we took', 'status': '',
                          'counts': '', 'sql': 'SELECT SUM(t.amount) AS v FROM shop.orders t'}, page['tiles'][0])
        chart, = page['charts']
        self.assertEqual(('n1 by region', 'bar'), (chart['title'], chart['kind']))
        self.assertEqual([('North', 7646.5, '£7,647'), ('East', 60.0, '£60'), ('South', -20.0, '-£20')], [(p['name'], p['value'], p['text']) for p in chart['parts']])

    def test_what_is_drawn_in_another_way_says_so(self):
        for visual, said in (('pieChart', 'a pie'), ('map', 'a map'), ('scatterChart', 'a scatter chart'), ('waterfallChart', 'a waterfall chart'), ('clusteredBarChart', '')):
            with self.subTest(visual):
                note = self.spec(self.chart(visual))['charts'][0]['note']
                self.assertEqual(f'The dashboard shows this as {said}.' if said else '', note)

    def test_the_kind_of_chart_is_the_dashboards_own(self):
        for visual, by, kind, expected in (('clusteredColumnChart', 'region', 'string', 'column'), ('barChart', 'region', 'string', 'bar'), ('lineChart', 'month', 'date', 'line'),
                                           ('areaChart', 'month', 'date', 'line'), ('Line', 'month', 'date', 'line'), ('Bar', 'month', 'date', 'column'), ('Bar', 'region', 'string', 'bar'),
                                           ('tableEx', 'region', 'string', 'table'), ('pivotTable', 'region', 'string', 'table'), (None, 'month', 'date', 'line'), (None, 'region', 'string', 'bar')):
            with self.subTest(visual=visual, by=by):
                self.assertEqual(expected, rebuild.kind_of(visual, [by], kind))
        self.assertEqual('table', rebuild.kind_of('clusteredBarChart', ['region', 'year'], None))
        page = self.spec(self.chart('pieChart'))
        self.assertEqual(('bar', 'The dashboard shows this as a pie.'), (page['charts'][0]['kind'], page['charts'][0]['note']))

    def test_the_exact_number_keeps_the_dashboards_own_form(self):
        for value, pattern, expected in ((7646.5, '£#,##0', '£7,646.50'), (1550066.18, 'c"$"#,##0;-"$"#,##0', '$1,550,066.18'), (-1550066.18, 'c"$"#,##0;-"$"#,##0', '-$1,550,066.18'),
                                         (1234567, '$0.0,,"M"', '$1,234,567'), (2.297, 'n#,##0.0', ''), (12.5, '0 "days"', '12.5 days'), (118681.0, '£#,##0', ''), (0.8150, 'p0%', ''), (7.5, None, '')):
            with self.subTest(value=value, pattern=pattern):
                self.assertEqual(expected, rebuild.exact(value, pattern))

    def test_a_state_that_everything_shares_is_said_once(self):
        database = self.chart('clusteredBarChart')
        self.good('check', '--database', database)
        def made():
            board = boards.Dashboard(self.state / 'dashboards/shop')
            spec, *_ = rebuild.spec(board, rebuild.parts_of(board, database=Path(database)))
            return spec.get('subtitle'), [each['status'] for kind in ('tiles', 'charts') for each in spec['pages'][0][kind]]
        self.assertEqual((None, ['', '']), made())
        self.assertEqual({'tiles': ['Revenue'], 'charts': ['n1 by region']}, self.good('rebuild', '--database', database)['still_to_compare'])
        self.good('compare', '--filters', 'none', send={'n1': '£190'})
        self.assertEqual(('1 of these 2 numbers and charts were compared with Power BI and are the same.', ['', '']), made())
        self.good('compare', '--filters', 'none', '--tile', 't2', '--database', database, send='region,N1\nNorth,150\nEast,60\nSouth,-20')
        self.assertEqual(('Every number here is the same as in Power BI.', ['', '']), made())

    def days_ago(self, days):
        """As if everything so far had happened some days ago."""
        path = self.state / 'dashboards/shop/dashboard.json'
        known, then = json.loads(path.read_text(encoding='utf-8')), (date.today() - timedelta(days=days)).isoformat()
        known['ran_day'] = then
        for each in known['numbers']:
            each.update({'proved': {place: then for place in each['proved']}} if each.get('proved') else {})
        path.write_text(json.dumps(known), encoding='utf-8')
        return rebuild.day(then)

    def test_the_page_says_from_which_day_it_is(self):
        database = self.chart('clusteredBarChart')
        self.good('check', '--database', database)
        html = Path(self.good('rebuild', '--database', database)['file']).read_text(encoding='utf-8')
        self.assertIn(f"The numbers are from {rebuild.day(date.today().isoformat())}. This page doesn't update by itself.", unescape(html))

    def test_tiles_and_charts_are_from_the_same_day(self):
        """The tiles come from the last run and the charts from now. Days apart, they would contradict each other."""
        database = self.chart('clusteredBarChart')
        self.good('check', '--database', database)
        before = self.days_ago(3)
        refused = self.bad('rebuild', '--database', database)['error']
        self.assertIn(before, refused)
        self.assertIn('check --fresh', refused)
        self.good('check', '--fresh', '--database', database)
        self.good('rebuild', '--database', database)

    def test_a_rule_that_was_compared_keeps_its_proof_when_newer_data_comes_in(self):
        """The dashboard may be switched off by then, so nobody can compare the new number."""
        database = self.chart('clusteredBarChart')
        self.good('check', '--database', database)
        self.good('compare', '--filters', 'none', send={'n1': '£190'})
        before = self.days_ago(3)
        with closing(sqlite3.connect(database)) as con:
            con.execute("INSERT INTO orders VALUES ('North', 10)")
            con.commit()
        path = self.state / 'dashboards/shop/dashboard.json'
        path.write_text(json.dumps({**json.loads(path.read_text(encoding='utf-8')), 'on_the_page': {'Overview: Revenue': '£190'}}), encoding='utf-8')   # its last page
        self.good('check', '--fresh', '--database', database)
        page = self.good('rebuild', '--database', database)
        self.assertEqual({'charts': ['n1 by region']}, page['still_to_compare'], 'the number was')
        self.assertEqual([{'title': 'Revenue', 'before': '£190', 'now': '£200'}], page['changed'])
        self.assertEqual([], self.good('rebuild', '--database', database)['changed'])
        html = Path(page['file']).read_text(encoding='utf-8')
        self.assertIn('£200', html)
        self.assertIn(f'The same rule as in Power BI, compared on {before}', html)
        self.good('compare', '--filters', 'none', send={'n1': '£250'})
        self.assertIn('Power BI shows £250', Path(self.good('rebuild', '--database', database)['file']).read_text(encoding='utf-8'))

    def test_the_page_stays_ours_when_the_dashboard_is_read_again(self):
        database = self.chart('clusteredBarChart')
        self.good('check', '--database', database)
        self.good('rebuild', '--database', database)
        board = boards.Dashboard(self.state / 'dashboards/shop')
        known = {**shop(), 'numbers': board.known['numbers'], 'tiles': board.known['tiles']}
        boards.carry_over(known, board.known)
        self.assertEqual(('shop-dashboard.html', date.today().isoformat()), (known['rebuilt'], known['ran_day']))

    def test_months_stand_in_their_order(self):
        page = self.spec(self.chart('lineChart', 'month', 'date', (('2026-03-01', 5), ('2026-01-01', 9), ('2026-02-01', 7))))
        self.assertEqual(['January 2026', 'February 2026', 'March 2026'], [each['name'] for each in page['charts'][0]['parts']])

        page = self.spec(self.chart('Line', 'order_date', 'date', (('2026-03-01', 5), ('2026-01-01', 9))))   # how Tableau's months arrive
        self.assertEqual(['January 2026', 'March 2026'], [each['name'] for each in page['charts'][0]['parts']])
        page = self.spec(self.chart('Line', 'order_date', 'date', (('2026-03-01', 5), ('2026-03-02', 9))))
        self.assertEqual(['2026-03-01', '2026-03-02'], [each['name'] for each in page['charts'][0]['parts']])

    def test_the_dashboards_own_words_stay_until_someone_corrects_them(self):
        """A card can say "after the planned end date" while its formula gives a week more. Only a reader notices."""
        database = self.chart('clusteredBarChart')
        self.good('describe', send={'n1': {'meaning': 'Money from paid orders only.'}})
        self.good('check', '--database', database)
        reply = self.good('rebuild', '--database', database)
        self.assertEqual([{'id': 'n1', 'title': 'Revenue', 'says': 'All money we took', 'counts': 'Money from paid orders only.'}], reply['words_to_check'])
        self.good('describe', send={'n1': {'note': 'Paid orders only'}})
        reply = self.good('rebuild', '--database', database)
        self.assertNotIn('words_to_check', reply)
        self.assertIn('Paid orders only', Path(reply['file']).read_text(encoding='utf-8'))

    def test_the_page_lies_in_the_project_and_its_data_is_in_no_reply(self):
        database = self.chart('clusteredBarChart')
        self.good('check', '--database', database)
        mine = self.project / 'shop-dashboard.html'
        mine.write_text('someone else wrote this', encoding='utf-8')
        self.assertIn("isn't from here", self.bad('rebuild', '--database', database)['error'])
        self.assertEqual('someone else wrote this', mine.read_text(encoding='utf-8'))
        mine.unlink()
        reply = self.good('rebuild', '--database', database)
        self.assertEqual((str(mine), 1, 1), (reply['file'], reply['tiles'], reply['charts']))
        self.assertNotIn('North', json.dumps(reply))
        html = mine.read_text(encoding='utf-8')
        for text in ('Revenue', 'North', '£150', '-£20', "<footer>The formulas are the ones from Power BI. The numbers haven't been compared with what Power BI shows."):
            self.assertIn(text, unescape(html))
        self.assertNotIn('Not compared', html)
        self.good('rebuild', '--database', database)   # its own file, again

    def test_a_new_chat_can_find_the_skill_from_the_page_or_dashboard(self):
        database = self.chart()
        self.good('check', '--database', database)
        page = Path(self.good('rebuild', '--database', database)['file']).read_text(encoding='utf-8')
        message = 'Made by the BI Migration plugin. To refresh or change it, use its skill "migrate" (bi-migration:migrate) in this project. An edit by hand is lost at the next refresh.'
        self.assertTrue(page.startswith(f'<!doctype html>\n<!-- {message} -->\n'))
        known = json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))
        self.assertEqual(('about', message.replace('change it', 'change this dashboard')), next(iter(known.items())))

    def test_a_chart_title_says_what_it_is_broken_down_by(self):
        database = self.chart(by='project_name')
        path = self.state / 'dashboards/shop/dashboard.json'
        for title, expected in (('Gross margin', 'Gross margin by project name'), ('Gross margin per project', 'Gross margin per project'),
                                ('Gross margin over time', 'Gross margin over time'), ('Project name totals', 'Project name totals'),
                                ('Gross margin by project', 'Gross margin by project')):
            with self.subTest(title=title):
                known = json.loads(path.read_text(encoding='utf-8'))
                known['tiles'][1]['title'] = title
                path.write_text(json.dumps(known), encoding='utf-8')
                self.assertEqual(expected, self.spec(database)['charts'][0]['title'])

    def test_text_from_the_data_is_never_part_of_the_page(self):
        database = self.chart('clusteredBarChart', rows=(('<script>alert(1)</script>', 5), ('B', 3)))
        self.good('check', '--database', database)
        self.assertNotIn('<script>alert(1)', Path(self.good('rebuild', '--database', database)['file']).read_text(encoding='utf-8'))

    def test_a_number_that_is_shown_in_full_needs_no_second_form(self):
        self.assertEqual('', self.spec(self.chart('clusteredBarChart'))['tiles'][0]['exact'])

    def test_it_says_what_was_compared_and_what_the_dashboard_shows(self):
        database = self.chart('clusteredBarChart')
        self.good('check', '--database', database)
        self.good('compare', '--filters', 'none', send=[{'id': 'n1', 'parts': 1, 'total': 190}, {'id': 't2.n1', 'parts': 3, 'total': 190, 'low': -20, 'high': 150, 'low_at': 'South', 'high_at': 'North'}])
        page = Path(self.good('rebuild', '--database', database)['file']).read_text(encoding='utf-8')
        self.assertIn('The numbers here are the same as in Power BI. For 1 chart, only the total, lowest and highest were compared.', page)
        self.assertNotIn('Every number here is the same', page, 'two parts of the chart could be swapped')
        self.assertNotIn('class="status"', page)
        self.good('compare', '--filters', 'none', send={'n1': '£250'})
        self.assertEqual('Power BI shows £250', self.spec(database)['tiles'][0]['status'])

    def test_a_tile_whose_answer_is_a_name_is_on_the_page(self):
        """The cheapest crew is an answer like any other. A title that someone declared as a text is none."""
        dashboard = {**shop(), 'numbers': [number('n1', 'SELECT MIN(t.region) AS v FROM shop.orders t', meaning='First region.'), number('n2', 'SELECT MAX(t.region) AS v FROM shop.orders t', meaning='x')]}
        dashboard['tiles'] = [{'id': f't{n}', 'page': 'Overview', 'title': f'Region {n}', 'by': [], 'numbers': [f'n{n}'], 'sql': 'x'} for n in (1, 2)]
        self.place(dashboard)
        self.good('describe', send={'n2': {'text': True}})
        page = self.spec(self.database())
        self.assertEqual([('Region 1', 'North', None, '')], [(each['title'], each['text'], each['value'], each['exact']) for each in page['tiles']])
        self.good('compare', '--filters', 'none', send={'n1': ' north '})
        board = boards.Dashboard(self.state / 'dashboards/shop')
        self.assertEqual('The same as in Power BI', rebuild.says(board, board.numbers['n1'], 'total'))
        self.good('compare', '--filters', 'none', send={'n1': 'East'})
        board = boards.Dashboard(self.state / 'dashboards/shop')
        self.assertEqual('Power BI shows East', rebuild.says(board, board.numbers['n1'], 'total'))
        self.assertNotIn('kept', board.numbers['n1'])

    def test_what_cannot_be_shown_is_named_and_never_left_out(self):
        database = self.chart('clusteredBarChart', sql='SELECT t.regio, SUM(t.amount) AS v FROM shop.orders t GROUP BY t.regio')
        page = self.spec(database)
        self.assertEqual([], page['charts'][0]['parts'])
        self.assertIn("couldn't be worked out", page['charts'][0]['status'])

    def test_with_a_connector_the_charts_queries_go_out_and_their_rows_come_back(self):
        self.good('check', '--database', self.chart('clusteredBarChart'))
        reply = self.good('rebuild')
        self.assertEqual(['t2'], [each['id'] for each in reply['run']])
        self.assertIn('part_0', reply['run'][0]['sql'])
        back = self.folder / 'rows.json'
        back.write_text(json.dumps({'t2': [{'ID': 'chart', 'PART_COUNT': 2, 'PART_0': 'North', 'VALUE_0': 150}, {'ID': 'chart', 'PART_COUNT': 2, 'PART_0': 'South', 'VALUE_0': '-20'}]}), encoding='utf-8')
        self.assertIn('South', Path(self.good('rebuild', back)['file']).read_text(encoding='utf-8'))
