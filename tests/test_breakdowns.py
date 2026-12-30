"""The ways that a metric can be broken down come from the dashboard's own charts and lists. What must never happen is that adding one
changes the number, or gives other parts than the chart shows."""
from pathlib import Path
import sqlite3
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/migrate/scripts'
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
import board as boards  # noqa: E402
import breakdowns  # noqa: E402
import checks  # noqa: E402

DATA = """
    CREATE TABLE orders (id INTEGER, product_id INTEGER, place_id INTEGER, status TEXT, amount REAL);
    INSERT INTO orders VALUES (1,1,1,'paid',100),(2,1,2,'open',50),(3,2,1,'paid',80),(4,9,2,'paid',30);
    CREATE TABLE products (id INTEGER, category TEXT, area TEXT);
    INSERT INTO products VALUES (1,'Bikes','Italy'),(2,'Gear','Spain');
    CREATE TABLE places (id INTEGER, area TEXT);
    INSERT INTO places VALUES (1,'North'),(2,'South');
    CREATE TABLE twice (id INTEGER, label TEXT);
    INSERT INTO twice VALUES (1,'a'),(1,'b'),(2,'c');"""
PRODUCTS, PLACES, TWICE = ('LEFT JOIN products {0} ON {0}.id = t.product_id', 'LEFT JOIN places {0} ON {0}.id = t.place_id', 'LEFT JOIN twice {0} ON {0}.id = t.product_id')
TABLES = [{'name': 'orders', 'called': 'Orders', 'columns': {'Status': 'string', 'Id': 'int64'}}, {'name': 'products', 'called': 'Products', 'columns': {'Category': 'string', 'Area': 'string'}},
          {'name': 'places', 'called': 'Places', 'columns': {'Area': 'string'}}, {'name': 'twice', 'called': 'Twice', 'columns': {'Label': 'string'}}]


class Board:
    """As much of a dashboard as the breakdowns need."""

    def __init__(self, formula='SUM(t.amount)', where='', joins=()):
        self.con = sqlite3.connect(':memory:')
        self.con.executescript(DATA)
        self.known, self.tiles = {'tables': TABLES, 'lists': []}, {}
        tables = '\n'.join(['orders t', *(join.format(f'j{n}') for n, join in enumerate(joins, 1))])
        self.number = {'id': 'n1', 'name': 'Revenue', 'sql': f'SELECT {formula} AS v\nFROM {tables}' + (f'\nWHERE {where}' if where else '')}
        self.number['value'] = self.con.execute(self.number['sql']).fetchone()[0]
        self.numbers = {'n1': self.number, 'n2': {'id': 'n2', 'name': 'Orders', 'sql': 'SELECT COUNT(*) AS v\nFROM orders t', 'value': 4}}

    def __del__(self):
        self.con.close()

    def chart(self, by, column, joins=(), number='n1', formula='SUM(t.amount)', where='', **more):
        tables = '\n'.join(['orders t', *(join.format(f'j{n}') for n, join in enumerate(joins, 1))])
        sql = (f'SELECT MIN(RTRIM({column})) AS part,\n       {formula} AS v\nFROM   {tables}' + (f'\nWHERE {where}' if where else '')
               + f'\nGROUP BY UPPER(RTRIM({column}))\nHAVING ({formula} IS NOT NULL)')
        name, called = f't{len(self.tiles) + 1}', [by] if isinstance(by[0], str) else by
        total = sum(row[1] or 0 for row in self.con.execute(sql))
        self.tiles[name] = {'id': name, 'title': name, 'by': [each[1] for each in called], 'by_tables': [each[0] for each in called], 'numbers': [number], 'values': {number: 'v'},
                            'sql': sql, 'checked': {number: {'parts': 2, 'total': str(total)}}, **more}
        return self

    def count_rows(self):
        for name, tables in breakdowns.joins_used(self).items():
            cursor = self.con.execute(checks.query_for_joins(name, tables, 'sqlite'))
            checks.record(self, dict(zip((each[0] for each in cursor.description), cursor.fetchone())))

    def ways(self):
        self.tables, found = breakdowns.ways(self, self.number)
        return {each['name']: each['sql'] for each in found}

    def by(self, name):
        """The metric, broken down in this way."""
        column, parts = self.ways()[name], breakdowns.metric.split(self.number['sql'])
        return dict(self.con.execute(breakdowns.metric.statement({**parts, 'tables': self.tables, 'group': column, 'selected': [(column, 'part'), *parts['selected']]})).fetchall())


class BreakdownsTest(unittest.TestCase):
    def test_only_certain_subquery_output_names_are_dimensions(self):
        for source, expected in [
            ('(SELECT category, d AS day FROM orders UNION ALL SELECT c, d FROM refunds) t',
             {'category': ('category', 't.category'), 'day': ('day', 't.day')}),
            ('(SELECT category FROM orders)', {'category': ('category', 'category')}),
            ('(SELECT * FROM orders) t', {}),
            ('(SELECT o.* FROM orders o) t', {}),
            ('(SELECT UPPER(category) FROM orders UNION ALL SELECT c FROM refunds) t', {}),
            ('orders t', {}),
        ]:
            with self.subTest(source=source):
                self.assertEqual(expected, breakdowns.source_columns(source))

    def test_a_column_of_its_own_table_and_one_of_another(self):
        board = Board().chart(('Orders', 'Status'), 't.status').chart(('Products', 'Category'), 'j1.category', [PRODUCTS])
        self.assertEqual({'Status', 'Category'}, set(board.ways()))
        self.assertEqual({'paid': 210, 'open': 50}, board.by('Status'))
        self.assertEqual({'Bikes': 150, 'Gear': 80, None: 30}, board.by('Category'))
        self.assertEqual(board.number['value'], sum(board.by('Category').values()))

    def test_tableau_date_breakdowns_get_the_name_that_people_use(self):
        """Tableau's own MONTH-TRUNC(order_date) would become the name of a breakdown in the team's metric."""
        known = {'tool': 'tableau', 'tables': [{'name': 'Orders', 'called': 'Orders', 'columns': {
                    'order_date': 'date', 'MONTH-TRUNC(order_date)': None, 'YEAR(Order Date (UTC))': None, 'WEEKDAY(order_date)': None}}],
                 'tiles': [{'by': ['MONTH-TRUNC(order_date)', 'region']}, {'by': ['YEAR(Order Date (UTC))']}, {'by': ['WEEKDAY(order_date)']}],
                 'lists': [{'by': ['MONTH(order_date)']}], 'numbers': []}
        boards.name_date_parts(known)
        self.assertEqual([['order_date month', 'region'], ['Order Date (UTC) year'], ['order_date day of the week'], ['order_date month of the year']],
                         [each['by'] for each in known['tiles'] + known['lists']])
        self.assertEqual({'order_date': 'date', 'order_date month': 'date', 'Order Date (UTC) year': 'date', 'order_date day of the week': 'int64'},
                         known['tables'][0]['columns'])
        power_bi = {'tool': 'powerbi', 'tables': [], 'tiles': [{'by': ['YEAR(x)']}]}
        boards.name_date_parts(power_bi)
        self.assertEqual(['YEAR(x)'], power_bi['tiles'][0]['by'], 'a column of the model can have any name')

    def test_tables_that_moved_are_renamed_in_every_query_and_nowhere_else(self):
        def known():
            return {'numbers': [{'sql': 'SELECT SUM(t.x) FROM "OLD_DB".sales.orders t WHERE t.note = \'OLD_DB.sales.orders\'', 'tables': ['OLD_DB.sales.orders']}, {'why': 'no'}],
                    'tiles': [{'sql': 'SELECT s.sales FROM (SELECT * FROM old_db . SALES.items) s JOIN other.sales.orders o ON 1=1', 'tables': ['OLD_DB.sales.items', 'other.sales.orders']}],
                    'lists': [{'sql': 'SELECT a FROM OLD_DB.sales2.orders'}]}
        moved = known()
        boards.rename_tables(moved, {'old_db.sales': 'NEW.mart'})
        self.assertEqual('SELECT SUM(t.x) FROM NEW.mart.orders t WHERE t.note = \'OLD_DB.sales.orders\'', moved['numbers'][0]['sql'])
        self.assertEqual('SELECT s.sales FROM (SELECT * FROM NEW.mart.items) s JOIN other.sales.orders o ON 1=1', moved['tiles'][0]['sql'])
        self.assertEqual(('SELECT a FROM OLD_DB.sales2.orders', ['NEW.mart.items', 'other.sales.orders']), (moved['lists'][0]['sql'], moved['tiles'][0]['tables']))
        one = known()
        boards.rename_tables(one, {'OLD_DB.sales.orders': 'NEW.mart.orders_v2'})
        self.assertIn('FROM NEW.mart.orders_v2 t', one['numbers'][0]['sql'])
        alias = {'numbers': [{'sql': 'SELECT SUM(shop.amount) FROM shop.orders shop', 'tables': ['shop.orders']}], 'tiles': []}
        boards.rename_tables(alias, {'shop': 'mart'})
        self.assertEqual('SELECT SUM(shop.amount) FROM mart.orders shop', alias['numbers'][0]['sql'], 'a table can be called like the place it is in')
        boards.rename_tables(known(), {'gone.sales': 'x.y'}, asked=())   # said before, and the dashboard names the new place itself by now
        with self.assertRaisesRegex(boards.Problem, 'No table') as problem:
            boards.rename_tables(known(), {'sales.orders': 'x.y'})
        self.assertIn('OLD_DB.sales.orders', problem.exception.details['tables'])

    def test_each_chart_calls_its_joined_table_j1(self):
        board = Board().chart(('Products', 'Area'), 'j1.area', [PRODUCTS]).chart(('Places', 'Area'), 'j1.area', [PLACES]).chart(('Products', 'Category'), 'j2.category', [PLACES, PRODUCTS])
        self.assertEqual({'Products Area', 'Places Area', 'Category'}, set(board.ways()))
        self.assertEqual(2, board.tables.count('JOIN'), 'each table once')
        self.assertEqual({'Italy': 150, 'Spain': 80, None: 30}, board.by('Products Area'))
        self.assertEqual({'North': 180, 'South': 80}, board.by('Places Area'))
        self.assertEqual({'Bikes': 150, 'Gear': 80, None: 30}, board.by('Category'))

    def test_a_join_that_the_number_has_already(self):
        board = Board(where="j1.area = 'North'", joins=[PLACES]).chart(('Products', 'Category'), 'j1.category', [PRODUCTS, PLACES], where="j2.area = 'North'")
        self.assertEqual({'Bikes': 100, 'Gear': 80}, board.by('Category'))
        self.assertEqual(180, board.number['value'])

    def test_a_join_that_counts_rows_twice_is_left_out(self):
        board = Board().chart(('Twice', 'Label'), 'j1.label', [TWICE]).chart(('Orders', 'Status'), 't.status')
        self.assertEqual({'Status'}, set(board.ways()))

    def test_a_filtered_count_does_not_prove_a_join_for_other_rows(self):
        board = Board()
        board.numbers['n2'].update(sql='SELECT COUNT(*) AS v FROM orders t WHERE t.product_id = 2', value=1)
        board.chart(('Twice', 'Label'), 'j1.label', [TWICE], number='n2', formula='COUNT(*)', where='t.product_id = 2')
        tables, ways = breakdowns.ways(board, board.number)
        parts = breakdowns.metric.split(board.number['sql'])
        total = board.con.execute(breakdowns.metric.statement({**parts, 'tables': tables})).fetchone()[0]
        self.assertEqual(board.number['value'], total)
        self.assertEqual([], ways)

    def test_a_join_that_finds_one_row_each_serves_every_number_of_the_table(self):
        """No count on the dashboard has to prove it: the rows are counted with the join and without."""
        board = Board(where="t.status = 'paid'").chart(('Products', 'Category'), 'j1.category', [PRODUCTS], number='n2', formula='NULLIF(COUNT(*), 0)', where="t.status = 'open'")
        board.chart(('Twice', 'Label'), 'j1.label', [TWICE], number='n2', formula='SUM(0)')
        self.assertEqual({}, board.ways(), 'nothing is known yet')
        board.count_rows()
        self.assertEqual({'Category'}, set(board.ways()))
        self.assertEqual({'Bikes': 100, 'Gear': 80, None: 30}, board.by('Category'))
        self.assertEqual(board.number['value'], sum(board.by('Category').values()))

    def test_counting_rows_never_proves_a_join_that_can_lose_some(self):
        """Order 4 finds no product and is lost, order 3 finds two: four rows before and after, and another total."""
        inner = 'JOIN twice_minus_one {0} ON {0}.id = t.product_id'
        board = Board()
        board.con.executescript("CREATE TABLE twice_minus_one (id INTEGER, label TEXT); INSERT INTO twice_minus_one VALUES (1,'a'),(2,'c'),(2,'d');")
        rows = 'SELECT COUNT(*), SUM(t.amount) FROM orders t '
        self.assertEqual([(4, 260)], board.con.execute(rows).fetchall())
        self.assertEqual([(4, 310)], board.con.execute(rows + inner.format('j1')).fetchall())
        board.chart(('Twice', 'Label'), 'j1.label', [inner], number='n2', formula='COUNT(*)')
        self.assertEqual({}, breakdowns.joins_used(board))
        self.assertEqual({}, board.ways())
        board.known['one_row_each'] = {breakdowns.joins_name(breakdowns.query_of(board.tiles['t1']).tables): True}
        self.assertEqual({}, board.ways(), 'also when someone says that it was proven')

    def test_a_chart_with_mixed_spellings_uses_its_grouping_key(self):
        board = Board()
        board.con.execute("UPDATE orders SET status = 'PAID ' WHERE id = 3")
        board.chart(('Orders', 'Status'), 't.status')
        chart = board.tiles['t1']
        query = checks.query_for_chart('t1.n1', chart['sql'], 'v', 'part', 'sqlite')
        cursor = board.con.execute(query)
        facts = dict(zip((each[0] for each in cursor.description), cursor.fetchone()))
        self.assertEqual('1', facts.get('mixed'))
        chart['checked']['n1'].update(facts)
        self.assertEqual({'PAID': 210, 'OPEN': 50}, board.by('Status'))

    def test_removing_empty_rows_test_preserves_other_having_conditions(self):
        board = Board()
        start = 'SELECT status, SUM(amount) FROM orders GROUP BY status HAVING '
        for having in ('SUM(amount) > 100 AND SUM(amount) IS NOT NULL',
                       '((SUM(amount) > 100) AND (SUM(amount) IS NOT NULL OR MAX(amount) IS NOT NULL))',
                       'SUM(amount) > 100 OR SUM(amount) IS NOT NULL AND SUM(amount) < 100'):
            with self.subTest(having=having):
                sql = start + having
                self.assertEqual(board.con.execute(sql).fetchall(), board.con.execute(boards.without_empty_rows_clause(sql)).fetchall())

    def test_a_join_that_only_a_rate_uses_needs_the_dashboards_own_parts(self):
        rate = dict(formula='AVG(t.amount)')
        board = Board(**rate).chart(('Products', 'Category'), 'j1.category', [PRODUCTS], **rate)
        self.assertEqual(set(), set(board.ways()), 'nothing shows that this join is right')
        board.number['compared'] = {'t1': True}
        self.assertEqual({'Category'}, set(board.ways()))

    def test_what_another_number_of_the_same_table_is_broken_down_by(self):
        board = Board().chart(('Products', 'Category'), 'j1.category', [PRODUCTS], number='n2', formula='COUNT(*)')
        board.count_rows()
        self.assertEqual({'Bikes': 150, 'Gear': 80, None: 30}, board.by('Category'))

    def test_a_chart_that_works_the_number_out_in_another_way(self):
        """The formula takes the category's filter off, so every category shows the bikes. Grouping the metric would show them once."""
        board = Board(formula="SUM(CASE WHEN t.status = 'paid' THEN t.amount END)").chart(('Orders', 'Status'), 't.status', formula="MAX((SELECT SUM(amount) FROM orders WHERE status = 'paid'))")
        self.assertEqual({}, board.ways())
        board.chart(('Orders', 'Status'), 't.status', number='n2', formula='COUNT(*)')
        self.assertEqual({}, board.ways(), 'not from another number either')

    def test_a_list_of_rows(self):
        board = Board()
        board.known['lists'] = [{'by': ['Status', 'Id'], 'by_tables': ['Orders', 'Orders'], 'rows': 4, 'sql': 'SELECT MIN(RTRIM(t.status)) AS status, t.id\nFROM orders t\nGROUP BY UPPER(RTRIM(t.status)), t.id'}]
        self.assertEqual({'Status': 't.status'}, board.ways(), 'nobody asks for revenue by the id of an order')
        del board.known['lists'][0]['rows']
        self.assertEqual({}, board.ways(), 'it never ran')

    def test_what_has_no_breakdown_stays_as_it_is(self):
        self.assertEqual({}, Board().ways())
        failing = Board().chart(('Orders', 'Status'), 't.status', checked={'n1': {'error': 'no such column'}})
        self.assertEqual({}, failing.ways())
        steps = Board()
        steps.number['sql'] = 'WITH x AS (SELECT 1 AS v) SELECT v FROM x'
        self.assertEqual({}, steps.chart(('Orders', 'Status'), 't.status').ways())

    def test_a_formula_that_is_written_in_another_way_in_the_chart(self):
        self.assertEqual({'paid': 210, 'open': 50}, Board().chart(('Orders', 'Status'), 't.status', formula='NULLIF(SUM(t.amount), 0)').by('Status'))

    def test_types(self):
        board = Board().chart(('Orders', 'Status'), 't.status')
        self.assertEqual([('categorical', 'string')], [(each['kind'], each['datatype']) for each in breakdowns.ways(board, board.number)[1]])
        self.assertEqual([('time', 'date'), ('time', 'timestamp'), ('categorical', 'integer'), ('categorical', 'decimal'), ('categorical', 'boolean'), ('categorical', 'string')],
                         [breakdowns.kind_of(each) for each in ('date', 'dateTime', 'int64', 'double', 'boolean', None)])


if __name__ == '__main__':
    unittest.main()
