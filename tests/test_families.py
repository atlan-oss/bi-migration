"""Numbers that share a formula, and those that must stay on their own."""
from contextlib import closing
import sqlite3
import unittest

from test_migrate import number
import families


def measure(name, expression, source='orders t', where='', **more):
    return number(name, f'SELECT {expression} AS v FROM {source}' + (f' WHERE {where}' if where else ''), **more)


class FamiliesTest(unittest.TestCase):
    def test_a_filtered_number_never_repeats_what_is_only_true_without_the_filter(self):
        """Seen in a real save: Paid Net Sales said "refunded and pending orders count too"."""
        family = families.Family("n1", (families.Condition("t.status", "'PAID'", "t.status = 'PAID'", "Paid"),), False)
        told = families.meaning_of({"called": "Net Sales", "meaning": "Gross sales minus discounts. Refunded and pending orders count too."}, family)
        self.assertEqual("Gross sales minus discounts, only where status is Paid. Otherwise as Net Sales.", told)
        self.assertEqual("Money from orders, only where status is Paid.", families.meaning_of({"meaning": "Money from orders."}, family))
        self.assertEqual("Orders over 1.5 kg, only where status is Paid.", families.meaning_of({"meaning": "Orders over 1.5 kg"}, family))

    def test_every_copy_gives_the_filtered_value_with_empty_sets_and_nulls(self):
        base = {
            'sales': 'SUM(t.amount)',
            'orders': 'NULLIF(COUNT(*), 0)',
            'customers': 'NULLIF(COUNT(DISTINCT t.customer_id) + MAX(CASE WHEN t.customer_id IS NULL THEN 1 ELSE 0 END), 0)',
            'net': 'CASE WHEN SUM(t.amount) IS NULL AND SUM(t.discount) IS NULL THEN NULL ELSE COALESCE(SUM(t.amount), 0) - COALESCE(SUM(t.discount), 0) END',
            'average': 'CAST(SUM(t.amount) AS REAL) / NULLIF(NULLIF(COUNT(*), 0), 0)',
        }
        numbers = [measure(name, sql) for name, sql in base.items()]
        copies = []
        for region in ('NORTH', 'MISSING'):
            condition = f"UPPER(RTRIM(t.region)) = '{region}'"
            amount = f'SUM(CASE WHEN {condition} THEN t.amount END)'
            discount = f'SUM(CASE WHEN {condition} THEN t.discount END)'
            count = f'COUNT(CASE WHEN {condition} THEN 1 END)'
            formulas = {
                'sales': f'(({amount}))',
                'orders': f'NULLIF({count}, 0)',
                'customers': f'NULLIF(COUNT(DISTINCT CASE WHEN {condition} THEN t.customer_id END) + MAX(CASE WHEN ({condition}) AND t.customer_id IS NULL THEN 1 ELSE 0 END), 0)',
                'net': f'CASE WHEN {amount} IS NULL AND {discount} IS NULL THEN NULL ELSE COALESCE({amount}, 0) - COALESCE({discount}, 0) END',
                'average': f'CAST({amount} AS REAL) / (NULLIF(NULLIF({count}, 0), 0))',
                'share': f'CAST(({amount}) AS REAL) / (NULLIF((SUM(t.amount)), 0))',
            }
            copies.extend((measure(f'{name}-{region}', sql), name if name != 'share' else 'sales', condition, name == 'share') for name, sql in formulas.items())
        numbers.extend(n for n, _, _, _ in copies)
        found = families.find(numbers)
        self.assertEqual({n['id'] for n, _, _, _ in copies}, set(found))
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("""CREATE TABLE orders (region, amount, discount, customer_id);
                INSERT INTO orders VALUES ('North ', 10, NULL, NULL), ('North', NULL, 3, 5), ('North', 20, 4, 5),
                    ('South', 70, 6, 9), (NULL, 5, NULL, NULL);""")
            for n, parent, condition, share in copies:
                with self.subTest(number=n['id']):
                    family = found[n['id']]
                    self.assertEqual((parent, share), (family.base, family.share))
                    self.assertEqual([('t.region', condition.split("'")[1])], [(c.column, c.value) for c in family.conditions])
                    expected = db.execute(f'SELECT {base[parent]} FROM orders t WHERE {condition}').fetchone()[0]
                    if share and expected is not None:
                        expected /= db.execute('SELECT SUM(t.amount) FROM orders t').fetchone()[0]
                    self.assertEqual(expected, db.execute(n['sql']).fetchone()[0])

    def test_every_warehouse_writes_a_division_in_its_own_way(self):
        north = "SUM(CASE WHEN UPPER(RTRIM(t.region)) = 'NORTH' THEN t.amount END)"
        count = "COUNT(CASE WHEN UPPER(RTRIM(t.region)) = 'NORTH' THEN 1 END)"
        for kind in ('REAL', 'FLOAT', 'DOUBLE', 'DOUBLE PRECISION', 'FLOAT64', 'DECIMAL(38, 10)', '* 1.0', None):
            with self.subTest(kind=kind):
                over = (lambda value, by: f'({value}) * 1.0 / (NULLIF({by}, 0))') if kind == '* 1.0' else (lambda value, by: f'CAST({value} AS {kind}) / (NULLIF({by}, 0))') if kind else (lambda value, by: f'{value} / NULLIF({by}, 0)')   # noqa: E731
                found = families.find([measure('sales', 'SUM(t.amount)'), measure('average', over('SUM(t.amount)', 'NULLIF(COUNT(*), 0)')),
                                       measure('north average', f'(({over(north, f"NULLIF({count}, 0)")}))'), measure('north share', over(f'(({north}))', '(SUM(t.amount))'))])
                self.assertEqual({'north average': ('average', False), 'north share': ('sales', True)}, {name: (each.base, each.share) for name, each in found.items()})

    def test_a_rank_and_a_running_total_mean_nothing_without_their_chart(self):
        for sql in ('SELECT 1 + COUNT(CASE WHEN b.rank_value > s.rank_value THEN 1 END) AS v FROM b', 'SELECT v.value_up_to_the_row AS v FROM v', 'SELECT MAX(x.n) AS v FROM (SELECT SUM(t.a) OVER (ORDER BY t.d) AS n FROM t) x'):
            self.assertTrue(families.only_in_its_chart({'sql': sql}), sql)
        self.assertFalse(families.only_in_its_chart({'sql': "SELECT SUM(t.amount) AS v FROM t WHERE t.name = 'over (all)'"}))
        self.assertFalse(families.only_in_its_chart({}))
        for formula in ('RANKX(ALL(Orders[region]), [Gross Sales])', 'RUNNING_SUM(SUM([Sales]))', 'WINDOW_AVG(SUM([Sales]), -2, 0)', 'INDEX()'):
            self.assertTrue(families.only_in_its_chart({'sql': 'WITH a AS (SELECT 1 AS v) SELECT v FROM a', 'formula': formula}), formula)
        self.assertFalse(families.only_in_its_chart({'formula': 'SUMX(Orders, LOOKUPVALUE(Rates[rate], Rates[id], Orders[id]))'}))

    def test_a_chain_keeps_its_conditions_on_the_plain_base(self):
        total = measure('total', 'sum((t.amount))', where="t.status = 'paid'")
        north = measure('north', 'SUM(t.amount)', where="(t.region = 'North') AND t.status = 'paid'")
        web = measure('web', 'sum(case when t.channel = 2 THEN t.amount end)', where="t.status = 'paid' AND t.region = 'North'")
        found = families.find([web, north, total])
        self.assertEqual('total', found['web'].base)
        self.assertEqual({('t.region', 'North'), ('t.channel', '2')}, {(c.column, c.value) for c in found['web'].conditions})

    def test_a_number_without_a_base_stays_its_own(self):
        self.assertEqual({}, families.find([measure('rework', "SUM(CASE WHEN t.kind = 'REWORK' THEN t.amount END)")]))

    def test_a_share_meaning_uses_the_values_written_on_the_dashboard(self):
        base = measure('sales', 'SUM(t.amount)')
        share = measure('share', "CAST(SUM(CASE WHEN UPPER(RTRIM(t.region)) = 'NORTH' AND UPPER(RTRIM(t.channel)) = 'WEB' THEN t.amount END) AS REAL) / NULLIF(SUM(t.amount), 0)",
                        formula='DIVIDE(CALCULATE([Sales], Orders[region] = "North", Orders[channel] = "Web"), [Sales])')
        family = families.find([base, share])['share']
        self.assertEqual('Share of SALES where region is North and channel is Web.', families.meaning_of(base, family))

    def test_unsupported_sql_stays_its_own(self):
        eq = "t.region = 'North'"
        base = measure('sales', 'SUM(t.amount)')
        formula = f'SUM(CASE WHEN {eq} THEN t.amount END)'
        cases = {
            'or': measure('or', f"SUM(CASE WHEN {eq} OR t.region = 'South' THEN t.amount END)"),
            'not': measure('not', f'SUM(CASE WHEN NOT ({eq}) THEN t.amount END)'),
            'range': measure('range', 'SUM(CASE WHEN t.amount BETWEEN 1 AND 9 THEN t.amount END)'),
            'date': measure('date', "SUM(CASE WHEN t.day = '2026-01-01' THEN t.amount END)"),
            'by': measure('by', formula, by=['region']),
            'in_another_way': measure('in_another_way', formula, in_another_way='tile'),
            'with': number('with', f'WITH a AS (SELECT 1) SELECT {formula} AS v FROM orders t'),
            'source': measure('source', formula, source='other_orders t'),
            'formula': measure('formula', f'{formula} + 1'),
            'else': measure('else', f'SUM(CASE WHEN {eq} THEN t.amount ELSE 0 END)'),
            'where': measure('where', formula, where='t.amount > 5'),
            'share': measure('share', f'CAST({formula} AS REAL) / NULLIF(SUM(t.discount), 0)'),
            'mixed': measure('mixed', f'{formula} + SUM(t.discount)'),
            'different': measure('different', f"{formula} + SUM(CASE WHEN t.region = 'South' THEN t.discount END)"),
            'date_column': measure('date_column', 'SUM(CASE WHEN t.day = 20260101 THEN t.amount END)'),
        }
        for kind, candidate in cases.items():
            with self.subTest(kind=kind):
                self.assertEqual({}, families.find([base, candidate], {'day'}))

    def test_an_unaggregated_column_can_change_when_rows_are_removed(self):
        base = measure('sales', 'SUM(t.amount) + discount')
        copy = measure('north', "SUM(CASE WHEN t.region = 'North' THEN t.amount END) + discount")
        self.assertEqual({}, families.find([base, copy]))

    def test_a_share_with_a_filtered_denominator_stays_its_own(self):
        base = measure('sales', 'SUM(t.amount)')
        north = measure('north', 'SUM(t.amount)', where="t.region = 'North'")
        share = measure('web_share', "CAST(SUM(CASE WHEN t.channel = 'Web' THEN t.amount END) AS REAL) / NULLIF(SUM(t.amount), 0)",
                        where="t.region = 'North'")
        self.assertEqual({'north'}, set(families.find([base, north, share])))

    def test_case_and_parentheses_inside_literals_are_significant(self):
        base = measure('base', "SUM(CASE WHEN t.status = 'p(A)' THEN t.amount END)")
        copy = measure('copy', "SUM(CASE WHEN t.status = 'pa' THEN t.amount END)", where="t.region = 'North'")
        self.assertEqual({}, families.find([base, copy]))
