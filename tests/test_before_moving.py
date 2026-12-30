"""Before a dashboard moves: its workspace's reports, the pages that matter, and what can't be moved or read."""
import json
import os
from pathlib import Path
import unittest
import unittest.mock

from packages import run_probe
from test_migrate import Case, number, shop, tile
import before_moving
import migrate
import runtime
import snowflake_connection

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/migrate/scripts'
WORKSPACE, SALES, COSTS = ('0a1b2c3d-0000-4000-8000-00000000000%d' % each for each in (1, 2, 3))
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
    sent.append([request.get_method(), request.full_url])
    status, body = answers[request.full_url.split("?")[0].rsplit("{WORKSPACE}", 1)[1]]
    if status != 200:
        raise urllib.error.HTTPError(request.full_url, status, "", {{}}, io.BytesIO(json.dumps(body).encode()))
    return Reply(json.dumps(body).encode())

power_bi._open = stand_in
try:
    got = numbers.reports(power_bi.FabricClient("the-token"), "{WORKSPACE}")
except power_bi.ApiError as error:
    got = error.status
print(json.dumps([got, sent]))
'''


class TheReportsOfAWorkspace(unittest.TestCase):
    def reports(self, answers):
        done = run_probe(PROGRAM, json.dumps(answers), text=True)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def test_names_and_pages_and_no_definition(self):
        got, sent = self.reports({'/items': [200, {'value': [{'id': SALES, 'displayName': 'Sales'}, {'id': COSTS, 'displayName': 'Costs'}]}],
                                  f'/reports/{SALES}/pages': [200, {'value': [{'displayName': 'Overview'}, {'displayName': 'Detail'}]}],
                                  f'/reports/{COSTS}/pages': [403, {'error': {'code': 'Forbidden'}}]})
        self.assertEqual([{'report': 'Costs', 'link': f'https://app.powerbi.com/groups/{WORKSPACE}/reports/{COSTS}'},
                          {'report': 'Sales', 'link': f'https://app.powerbi.com/groups/{WORKSPACE}/reports/{SALES}', 'pages': ['Overview', 'Detail']}], got)
        self.assertEqual({'GET'}, {method for method, _ in sent})
        self.assertFalse([url for _, url in sent if 'getDefinition' in url or 'Export' in url])

    def test_a_workspace_they_may_not_see(self):
        self.assertEqual(403, self.reports({'/items': [403, {'errorCode': 'InsufficientPrivileges'}]})[0])


class TheLink(unittest.TestCase):
    def test_a_workspace_is_told_from_a_report(self):
        for link in (f'https://app.powerbi.com/groups/{WORKSPACE}', f'https://app.powerbi.com/groups/{WORKSPACE}/list?experience=power-bi'):
            self.assertEqual({'workspace': WORKSPACE, 'tool': 'powerbi'}, migrate.from_link(link))
        self.assertIn('link', migrate.from_link(f'https://app.powerbi.com/groups/{WORKSPACE}/reports/{SALES}/ReportSection1'))
        with self.assertRaisesRegex(migrate.Problem, 'My workspace'):
            migrate.from_link('https://app.powerbi.com/groups/me/list')

    def test_a_dashboard_in_a_workspace_is_not_taken_for_the_workspace(self):
        with self.assertRaisesRegex(migrate.Problem, 'report'):
            migrate.from_link(f'https://app.powerbi.com/groups/{WORKSPACE}/dashboards/{SALES}')


def three_pages():
    """Overview opens Detail with a button, and a tile there shows Tip as its tooltip. Costs stands alone."""
    board = {**shop(), 'numbers': [number(f'n{n}', f'SELECT SUM(t.amount) + {n} AS v FROM shop.orders t', meaning='m') for n in range(1, 5)] + [number('n5')],
             'page_links': {'Overview': ['Detail'], 'Detail': ['Tip']}, 'lists': [{'id': 'l1', 'page': 'Costs', 'title': 'Orders', 'by': ['id'], 'numbers': []}]}
    board['tiles'] = [{**tile(f't{n}', f'n{n}', 'region', f'SELECT t.region, SUM(t.amount) + {n} AS v FROM shop.orders t GROUP BY t.region'), 'page': page}
                      for n, page in enumerate(('Overview', 'Detail', 'Tip', 'Costs'), 1)]
    board['tiles'].append({'id': 't5', 'page': 'Costs', 'title': 'Best rank', 'by': [], 'numbers': ['n5'], 'why': 'no rule for this function'})
    return board


class ThePagesThatMatter(Case):
    def setUp(self):
        super().setUp()
        self.place(three_pages())

    def known(self):
        return json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))

    def test_the_list_says_what_can_be_moved_on_each(self):
        reply = self.good('pages')
        self.assertEqual([{'page': 'Overview', 'tiles': 1, 'can_move': 1, 'opens': ['Detail']}, {'page': 'Detail', 'tiles': 1, 'can_move': 1, 'opens': ['Tip']},
                          {'page': 'Tip', 'tiles': 1, 'can_move': 1}, {'page': 'Costs', 'tiles': 2, 'can_move': 1}], reply['pages'])

    def test_the_pages_that_a_chosen_one_opens_come_along(self):
        reply = self.good('pages', ' overview')
        self.assertEqual((['Overview'], [{'page': 'Detail', 'for': 'Overview'}, {'page': 'Tip', 'for': 'Detail'}], ['Costs']), (reply['chosen'], reply['come_along'], reply['left_out']))
        self.assertEqual({'n1', 'n2', 'n3'}, set(self.states()))
        self.assertEqual([], self.known()['lists'])

    def test_someone_can_want_exactly_these(self):
        reply = self.good('pages', 'Overview', '--only')
        self.assertEqual(([], ['Detail', 'Tip', 'Costs']), (reply['come_along'], reply['left_out']))
        fresh = three_pages()
        before_moving.choose_as_before(fresh, self.known())
        self.assertEqual(['t1'], [each['id'] for each in fresh['tiles']])

    def test_another_choice_brings_everything_back_with_what_was_known(self):
        self.good('check', '--database', self.database())
        self.good('pages', 'Costs')
        self.good('pages', '--all')
        self.assertEqual(['n1', 'n2', 'n3', 'n4', 'n5'], [each['id'] for each in self.known()['numbers']])
        self.assertEqual(['t1', 't2', 't3', 't4', 't5'], [each['id'] for each in self.known()['tiles']])
        self.assertTrue(all('value' in each for each in self.known()['numbers'][:4]))
        self.assertNotIn('set_aside', self.known())

    def test_a_name_that_is_no_page_changes_nothing(self):
        reply = self.bad('pages', 'Overview', 'Profit')
        self.assertEqual((['Profit'], ['Overview', 'Detail', 'Tip', 'Costs']), (reply['no_such_page'], reply['pages']))
        self.assertEqual(5, len(self.known()['numbers']))

    def test_a_kept_number_on_a_page_left_out_is_not_gone(self):
        self.good('check', '--database', self.database())
        self.good('keep')
        self.good('pages', 'Costs')
        self.assertNotIn('still_kept_but_gone', self.good('keep'))

    def test_the_choice_holds_when_the_dashboard_is_read_again(self):
        self.good('pages', 'Costs')
        fresh = three_pages()
        before_moving.choose_as_before(fresh, self.known())
        self.assertEqual((['t4', 't5'], ['Costs']), ([each['id'] for each in fresh['tiles']], fresh['pages_chosen']))
        gone = {**three_pages(), 'tiles': three_pages()['tiles'][:3], 'lists': []}
        before_moving.choose_as_before(gone, self.known())   # the page isn't there any more, so all of them count again
        self.assertEqual(3, len(gone['tiles']))

    def test_the_rebuilt_page_names_what_was_left_out(self):
        self.good('pages', 'Overview')
        database = self.database()
        self.good('check', '--database', database)
        page = Path(self.good('rebuild', '--database', database)['file']).read_text(encoding='utf-8')
        self.assertIn('Costs', page)
        self.assertIn('a page that you left out', page)


class WhatCanBeMoved(Case):
    def known_board(self):
        return json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))

    def setUp(self):
        super().setUp()
        board = three_pages()
        board['tables'] = [{'name': 'shop.orders', 'called': 'Orders', 'columns': {'region': 'string', 'status': 'string'}}]
        for each, filters in ((0, [{'column': 'region', 'table': 'Orders', 'op': 'in', 'value': ['North', 'South', 'West']}]), (1, [{'column': 'status', 'table': 'Orders', 'op': 'in', 'value': 'paid'}])):
            board['numbers'][each].update(filters=filters, sql=f"SELECT SUM(t.amount) AS v FROM shop.orders t WHERE t.{filters[0]['column']} <> ''")
        self.place(board)

    def test_it_names_each_tile_that_stays_out_and_why_before_anything_runs(self):
        reply = self.good('look')
        self.assertEqual((5, 4), (reply['tiles'], reply['can_move']))
        self.assertEqual([('Costs', 'Best rank')], [(each['page'], each['tile']) for each in reply['stay_out']])
        self.assertTrue(reply['stay_out'][0]['why'])
        self.assertEqual((['shop.orders'], 2), (reply['tables'], reply['fixed_values']))
        self.assertNotIn('run', reply)

    def test_tables_and_fixed_values_are_looked_up_on_a_yes(self):
        reply = self.good('look', '--database', self.database())
        self.assertEqual([], reply['tables_not_read'])
        self.assertEqual([{'column': 'region', 'on': ['N1 (region is North, South, West)'], 'not_in_the_data': ['West']}], reply['values_that_differ'])

    def test_a_new_value_is_named_only_where_the_filter_lists_nearly_all(self):
        rows = [(n, region) for n, region in enumerate(('North', 'South', 'East'), 1)]
        few = self.database('DROP TABLE IF EXISTS orders; CREATE TABLE orders (id INTEGER, region TEXT, status TEXT, amount REAL);' + ''.join(f"INSERT INTO orders VALUES ({n}, '{region}', 'paid', 1);" for n, region in rows))
        self.assertEqual(['East'], self.good('look', '--database', few)['values_that_differ'][0]['only_in_the_data'])
        rows += [(n, f'Region {n}') for n in range(4, 9)]
        many = self.database('DROP TABLE orders; CREATE TABLE orders (id INTEGER, region TEXT, status TEXT, amount REAL);' + ''.join(f"INSERT INTO orders VALUES ({n}, '{region}', 'paid', 1);" for n, region in rows))
        self.assertNotIn('only_in_the_data', self.good('look', '--database', many)['values_that_differ'][0])

    def test_one_value_alone_says_nothing_about_the_others(self):
        """A number of the paid orders is no list of all states, so refunded isn't missing from it."""
        self.assertNotIn('refunded', json.dumps(self.good('look', '--database', self.database())))

    def test_a_table_that_is_a_query_itself(self):
        """Power BI's tables often are. The column is asked for from outside, not by the name it has inside."""
        board = self.known_board()
        board['numbers'][0]['sql'] = "SELECT SUM(CASE WHEN t.region <> '' THEN t.amount END) AS v FROM (\n  SELECT o.region, o.amount FROM shop.orders o\n) t"
        self.place(board)
        sql = self.good('look', '--connector')['run'][1]['sql']
        self.assertTrue(sql.startswith("SELECT DISTINCT 'v' AS id, t.region AS found FROM ("), sql)
        self.assertEqual(['West'], self.good('look', '--database', self.database())['values_that_differ'][0]['not_in_the_data'])

    def test_a_table_that_cannot_be_read_is_named_with_its_tiles(self):
        reply = self.good('look', '--database', self.database('CREATE TABLE other (id INTEGER);'))
        self.assertEqual([{'table': 'shop.orders', 'tiles': 4}], reply['tables_not_read'])
        self.assertEqual(0, reply['can_move'])

    def test_with_a_connector_the_queries_go_out_and_their_rows_come_back(self):
        run = self.good('look', '--connector')['run']
        self.assertEqual(3, len(run))
        self.assertTrue(all(each['sql'].startswith('SELECT') for each in run))
        rows = {run[0]['id']: [{'ID': 't', 'FOUND': 1}], run[1]['id']: [{'ID': 'v', 'FOUND': 'North '}, {'ID': 'v', 'FOUND': 'west'}, {'ID': 'v', 'FOUND': 'SOUTH'}], run[2]['id']: 'no permission'}
        reply = self.good('look', '--connector', '--results', send=rows)   # both words together is what an agent wrote
        self.assertEqual({'North': 'North ', 'South': 'SOUTH', 'West': 'west'}, reply['values_that_differ'][0]['written_otherwise'], 'the query would find none of them')
        self.assertEqual(['status'], reply['values_not_read'])


@unittest.skipIf(os.name == 'nt', 'the stand-in for the Snowflake CLI runs in a shell')
class TheSnowflakeConnection(Case):
    ROWS = [{'connection_name': 'old', 'parameters': {'account': 'other-account', 'user': 'someone'}, 'is_default': True},
            {'connection_name': 'yard', 'parameters': {'account': 'ACME-YARD', 'warehouse': 'REPORTING', 'role': 'READER', 'user': 'rob@example.com', 'password': '****', 'token_file_path': '/secret'}, 'is_default': False},
            {'connection_name': 'yard-admin', 'parameters': {'account': 'acme-yard.snowflakecomputing.com', 'warehouse': 'ADMIN'}, 'is_default': False}]

    def ask(self, wanted, rows=None):
        self.place({**shop(), 'dialect': 'snowflake', 'snowflake': wanted})
        folder = self.folder / 'bin'
        folder.mkdir(exist_ok=True)
        (folder / 'rows.json').write_text(json.dumps(self.ROWS if rows is None else rows), encoding='utf-8')
        (folder / 'snow').write_text(f'#!/bin/sh\necho "$@" >> "{folder}/asked"\ncat "{folder}/rows.json"\n', encoding='utf-8')
        (folder / 'snow').chmod(0o700)
        with unittest.mock.patch.dict(os.environ, {'PATH': f'{folder}{os.pathsep}/usr/bin{os.pathsep}/bin'}):
            reply = self.run_it('connection')
        self.assertLessEqual(set((folder / 'asked').read_text(encoding='utf-8').splitlines()), {'connection list --all --format JSON', 'auth login --help'}, 'it never signs in')
        return reply

    def test_the_one_that_fits_is_used_and_nothing_private_comes_out(self):
        reply = self.ask({'account': 'acme-yard', 'warehouse': 'reporting'})
        self.assertEqual(('yard', 'snow sql -c yard --format json --enable-templating NONE -i'), (reply['connection'], reply['with']))
        for private in ('rob@example.com', '****', 'secret', 'someone'):
            self.assertNotIn(private, json.dumps(reply))

    def test_several_are_a_choice_and_a_wrong_account_is_never_taken(self):
        self.assertEqual(['yard', 'yard-admin'], [each['connection'] for each in self.ask({'account': 'acme-yard'})['choose_from']])
        self.assertIn('None of the connections', self.ask({'account': 'nobody'})['error'])

    def test_a_name_that_could_be_a_command_is_left_out(self):
        self.assertFalse(self.ask({'account': 'acme-yard'}, [{'connection_name': 'a; rm -rf x', 'parameters': {'account': 'acme-yard'}}])['ok'])

    def test_the_account_comes_from_the_dashboard(self):
        lineage = lambda text: {'tables': [{'source_lineage': {'raw_expression': text}}]}   # noqa: E731
        self.assertEqual({'account': 'acme-yard', 'warehouse': 'REPORTING'}, snowflake_connection.named_in(lineage('let S = Snowflake.Databases("acme-yard.snowflakecomputing.com", "REPORTING") in S')))
        self.assertEqual({'account': 'xy123.eu-central-1'}, snowflake_connection.named_in(lineage('server=xy123.eu-central-1.snowflakecomputing.com')))
        self.assertEqual({}, snowflake_connection.named_in(lineage('Sql.Database("localhost", "x")')))


class OtherWaysToSignIn(unittest.TestCase):
    def test_a_workspace_uses_the_same_sign_in(self):
        with unittest.mock.patch.object(runtime, 'start', return_value={'reports': []}) as start:
            runtime.reports_of(WORKSPACE, Path('nowhere'))
        self.assertEqual(({'workspace': WORKSPACE}, 'power_bi_numbers.py', True), (start.call_args[0][0], start.call_args[1]['script'], start.call_args[1]['aloud']))


if __name__ == '__main__':
    unittest.main()
