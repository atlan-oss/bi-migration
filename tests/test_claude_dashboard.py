"""The page as a dashboard inside Claude: the same numbers as on the HTML page, one address, and what someone edited there by hand stays."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from unittest.mock import patch

from test_rebuild import PageCase
import board as boards
import claude_dashboard
import drawn
import rebuild

ADDRESS, FILE = 'https://claude.ai/artifact/example', '/_blob/0123456789abcdef0123456789abcdef'


class Marks(HTMLParser):
    """What the page's HTML draws from the data, and the words that stand in it."""
    def __init__(self, page):
        super().__init__()
        self.marks, self.words, self.script, self.inside = [], [], '', None
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.inside = tag
        if 'data-draw' in dict(attrs):
            self.marks.append(dict(attrs))

    def handle_data(self, data):
        if self.inside == 'script':
            self.script += data
        elif self.inside != 'style':
            self.words.append(data)


class ClaudeDashboardTest(PageCase):
    def ready(self, **chart):
        database = self.chart('clusteredBarChart', **chart)
        self.good('check', '--database', database)
        return database

    def rebuilt(self, database, url=FILE, address=ADDRESS, confirm=True):
        first = self.good('rebuild', '--claude', '--database', database)
        second = self.good('rebuild', '--run', first['run'], '--address', address, '--uploaded', url)
        second['write'] = [{**each, 'text': Path(each['file']).read_text(encoding='utf-8')} for each in second['write']]
        first['rows'] = json.loads(Path(first['upload']).read_text(encoding='utf-8'))['rows']
        if confirm:
            self.good('rebuild', '--run', first['run'], '--written')
        return first, second

    def rows(self, reply):
        return reply['rows']

    def test_comparison_scope_is_said_once_and_the_reply_keeps_what_waits(self):
        database = self.ready()
        first, _ = self.rebuilt(database)
        rows = {row['key']: row for row in first['rows']}
        self.assertEqual('', rows['subtitle']['shown'])
        self.assertTrue(rows['footer']['shown'].startswith("The formulas are the ones from Power BI. The numbers haven't been compared"))
        self.assertEqual({'tiles': ['Revenue'], 'charts': ['n1 by region']}, first['still_to_compare'])
        self.good('compare', '--filters', 'none', send={'n1': '£190'})
        first, _ = self.rebuilt(database)
        rows = {row['key']: row for row in first['rows']}
        self.assertEqual('1 of these 2 numbers and charts were compared with Power BI and are the same.', rows['subtitle']['shown'])
        self.assertTrue(all(not row['state'] for row in rows.values()))
        self.assertEqual({'charts': ['n1 by region']}, first['still_to_compare'])

    def test_the_file_holds_every_number_exactly_with_its_text_and_its_query(self):
        first = self.good('rebuild', '--claude', '--database', self.ready())
        data = json.loads(Path(first['upload']).read_text(encoding='utf-8'))
        rows = {row['key']: row for row in data['rows']}
        self.assertEqual((190, '£190'), (rows['t1.n1']['value'], rows['t1.n1']['shown']))
        self.assertEqual([('North', 150, '£150'), ('East', 60, '£60'), ('South', -20, '-£20')], [(r['name'], r['value'], r['shown']) for r in data['rows'] if r['kind'] == 'part'])
        self.assertEqual(len(data['rows']), len(rows))
        self.assertEqual(['SELECT SUM(t.amount) AS v FROM shop.orders t', 'SELECT t.region, SUM(t.amount) AS v FROM shop.orders t GROUP BY t.region'], [each['value'] for each in data['meta']])
        self.assertTrue(all(each['type'] == 'code' and each['label'] for each in data['meta']))

    def test_the_page_holds_no_number_and_marks_the_row_of_each(self):
        first, second = self.rebuilt(self.ready())
        page = Marks(json.loads(second['write'][-1]['text'])['text'])
        self.assertNotRegex(' '.join(page.words), r'£|150|190')
        keys = {row['key'] for row in self.rows(first)}
        for mark in page.marks:
            self.assertIn(mark.get('data-key') or mark.get('data-part') or 'subtitle', keys)
        self.assertIn('Revenue', page.words)
        for name in {mark['data-draw'] for mark in page.marks}:
            self.assertIn(f"dash.draw('{name}'", page.script)

    def test_the_replies_name_files_and_hold_no_rows(self):
        first, second = self.rebuilt(self.ready())
        self.assertNotRegex(json.dumps([{**first, 'rows': 0}, [each['path'] for each in second['write']]]), 'North|150')
        self.assertEqual(['dash/meta', 'datasets/numbers', 'files/index.html'], [each['path'] for each in second['write']])
        self.assertEqual({'set'}, {each['op'] for each in second['write']})
        self.assertNotIn('address', first)
        dataset = json.loads(second['write'][1]['text'])
        self.assertEqual({'kind': 'file', 'url': FILE, 'name': 'numbers.json', 'format': 'json'}, dataset['source'])
        self.assertRegex(dataset['updated']['at'], r'T\d\d:\d\d:\d\d[+-]\d\d:\d\d$')
        self.assertFalse(list(self.project.glob('*.html')))

    def test_newer_numbers_go_to_the_same_address_and_leave_the_page_alone(self):
        database = self.ready()
        self.rebuilt(database)
        self.database("UPDATE orders SET amount = 175 WHERE region = 'North'; INSERT INTO orders VALUES ('West', 5);")
        self.good('check', '--fresh', '--database', database)
        first, second = self.rebuilt(database, '/_blob/fedcba9876543210fedcba9876543210')
        self.assertEqual((ADDRESS, [{'title': 'Revenue', 'before': '£190', 'now': '£220'}]), (first['address'], first['changed']))
        self.assertEqual([('update', 'datasets/numbers')], [(each['op'], each['path']) for each in second['write']])
        self.assertEqual('unchanged', second['page'])
        self.assertIn('West', [row['name'] for row in self.rows(first)])

    def test_a_page_that_was_a_file_becomes_a_dashboard_and_the_file_stays(self):
        database = self.ready()
        file = Path(self.good('rebuild', '--database', database)['file'])
        before = file.read_bytes()
        self.assertEqual(file.name, self.good('list')['dashboards'][0]['page'])
        first, _ = self.rebuilt(database)
        self.assertEqual((file.name, []), (first['html_page'], first['changed']))
        self.assertEqual(before, file.read_bytes())
        self.assertEqual(ADDRESS, self.good('list')['dashboards'][0]['page'])
        self.assertNotIn('html_page', self.rebuilt(database, '/_blob/fedcba9876543210fedcba9876543210')[0])

    def test_without_dashboards_the_same_page_becomes_an_artifact_with_one_address(self):
        """Claude can have artifacts and no type for dashboards. The person should still find the page in their account, and at the same place after a refresh."""
        database = self.ready()
        first = self.good('rebuild', '--database', database)
        self.assertNotIn('artifact', first)
        self.assertIn('https', self.bad('rebuild', '--published', 'my page')['error'])
        self.assertIn('link', self.good('rebuild', '--published', ADDRESS)['next'])
        again = self.good('rebuild', '--database', database)
        self.assertEqual((first['file'], ADDRESS), (again['file'], again['artifact']))
        self.assertIn(ADDRESS, again['next'])
        self.assertEqual(ADDRESS, json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))['artifact'])

    def test_nothing_is_published_before_there_is_a_page(self):
        self.ready()
        self.assertIn('rebuild', self.bad('rebuild', '--published', ADDRESS)['error'])

    def test_a_comparison_changes_the_file_and_not_the_page(self):
        database = self.ready()
        self.rebuilt(database)
        self.good('compare', '--filters', 'none', send={'n1': '£250'})
        first, second = self.rebuilt(database, '/_blob/fedcba9876543210fedcba9876543210')
        self.assertIn('Power BI shows £250', [row['state'] for row in self.rows(first)])
        self.assertEqual('unchanged', second['page'])

    def test_a_new_version_of_the_plugin_leaves_the_page_alone(self):
        spec = {'title': 'A', 'tiles': [{'title': 'T', 'text': '5', 'value': 5}]}
        before = claude_dashboard.shape_of(spec)
        with patch.object(claude_dashboard, 'STYLE', 'a new look'), patch.object(claude_dashboard, 'SCRIPT', 'another way to draw'):
            self.assertEqual(before, claude_dashboard.shape_of(spec))
        self.assertEqual(before, claude_dashboard.shape_of({'title': 'A', 'tiles': [{'title': 'T', 'text': '6', 'value': 6, 'status': 'The same as in Tableau'}]}))
        self.assertNotEqual(before, claude_dashboard.shape_of({'title': 'A', 'tiles': [{'title': 'T', 'text': '5', 'note': 'Only paid'}]}))

    def test_a_note_changes_the_page_and_the_reply_says_what_that_replaces(self):
        database = self.ready()
        self.rebuilt(database)
        self.good('describe', send={'n1': {'note': 'Paid orders only'}})
        _, second = self.rebuilt(database, '/_blob/fedcba9876543210fedcba9876543210')
        self.assertEqual(('written again', 3), (second['page'], len(second['write'])))
        self.assertIn('by hand', second['note'])

    def test_after_a_failed_write_the_same_call_gives_all_of_them_again(self):
        database = self.ready()
        first, second = self.rebuilt(database, confirm=False)
        again = self.good('rebuild', '--run', first['run'], '--address', ADDRESS, '--uploaded', FILE)
        self.assertEqual([each['path'] for each in second['write']], [each['path'] for each in again['write']])
        self.assertNotIn('note', again)

    def test_a_new_address_gets_the_whole_page(self):
        database = self.ready()
        self.rebuilt(database)
        _, second = self.rebuilt(database, '/_blob/fedcba9876543210fedcba9876543210', 'https://claude.ai/artifact/another')
        self.assertEqual(('new', 3), (second['page'], len(second['write'])))

    def test_the_second_call_needs_the_first_and_a_real_upload(self):
        self.ready()
        self.assertIn('rebuild --claude first', self.bad('rebuild', '--run', '0' * 12, '--address', ADDRESS, '--uploaded', FILE)['error'])
        run = self.good('rebuild', '--claude', '--database', self.folder / 'data.sqlite')['run']
        self.assertIn('--run', self.bad('rebuild', '--address', ADDRESS, '--uploaded', FILE)['error'])
        self.assertIn('/_blob/', self.bad('rebuild', '--run', run, '--address', ADDRESS, '--uploaded', 'https://example.com/a.json')['error'])
        self.assertIn('--address', self.bad('rebuild', '--run', run, '--uploaded', FILE)['error'])

    def test_the_address_stays_when_the_dashboard_is_read_again(self):
        self.rebuilt(self.ready())
        known = json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))
        new = {'numbers': [], 'tiles': []}
        boards.carry_over(new, known)
        self.assertEqual(ADDRESS, new['claude']['address'])

    def test_the_html_page_is_the_same_with_and_without_what_claude_needs(self):
        database = self.ready()
        board = boards.Dashboard(self.state / 'dashboards/shop')
        made, *_ = rebuild.spec(board, rebuild.parts_of(board, database=Path(database)))
        bare = json.loads(json.dumps(made))
        for page in bare['pages']:
            for each in (*page['tiles'], *page['charts']):
                for field in ('id', 'value', 'counts', 'sql'):
                    each.pop(field, None)
        self.assertEqual(drawn.page(bare), drawn.page(made))

    def test_text_from_the_data_never_becomes_part_of_the_page_there(self):
        evil = '</script><img src=x>'
        spec = {'title': evil, 'pages': [{'title': evil, 'tiles': [{'title': evil, 'text': evil, 'note': evil, 'id': 'a"b&c=1'}], 'charts': []}, {'title': 'B', 'tiles': [], 'charts': [{'title': 'C', 'parts': []}]}]}
        page = claude_dashboard.page_of(spec)
        self.assertNotIn('<img', page)
        self.assertEqual(1, page.count('</script>'))
        self.assertIn('data-where="key=a%22b%26c%3D1"', page)
        self.assertNotRegex(page, r'\son\w+=')

    def test_a_tile_links_only_to_a_web_address(self):
        page = lambda link: claude_dashboard.page_of({'title': 'A', 'tiles': [{'title': 'T', 'text': '5', 'link': link}]})   # noqa: E731
        self.assertIn('<h2><a href="https://example.com/a?b=1&amp;c=2">T</a></h2>', page('https://example.com/a?b=1&c=2'))
        for link in ('javascript:alert(1)', 'http://example.com', 'https://example.com/"onclick="x', None):
            self.assertIn('<h2>T</h2>', page(link))

    def test_what_cannot_be_drawn_is_no_number_in_the_file(self):
        spec = {'title': 'A', 'charts': [{'title': 'C', 'parts': [{'name': 'x', 'value': float('inf'), 'text': '∞'}]}]}
        self.assertIsNone([row for row in claude_dashboard.data_of(spec)['rows'] if row['kind'] == 'part'][0]['value'])
        self.assertTrue(re.search('∞', json.dumps(claude_dashboard.data_of(spec), ensure_ascii=False, allow_nan=False)))
