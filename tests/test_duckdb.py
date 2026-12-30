"""A DuckDB file as the data behind a dashboard: opened to read only, with nothing else within reach, and only its reader needs a package."""
import json
import os
from pathlib import Path
import unittest
from unittest import mock

import duckdb

from test_migrate import Case, number, shop, tile
import board as boards
import runtime



def make(path):
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE orders (id INTEGER, region VARCHAR, status VARCHAR, amount DECIMAL(10,2), paid_on DATE)")
    con.execute("INSERT INTO orders VALUES (1,'North','paid',100.50,'2026-01-03'),(2,'North','paid',50,'2026-02-03'),(3,'South','refunded',80,'2026-02-04')")
    con.execute("CREATE SCHEMA mart")
    con.execute("CREATE TABLE mart.jobs AS SELECT 7 AS n")
    con.close()


class DuckDBTest(Case):
    def setUp(self):
        super().setUp()
        self.file = self.folder / "o'clock.duckdb"
        make(self.file)
        missing = runtime.locked_runtime.preflight() or runtime.locked_runtime.check_ready(['duckdb'])
        if missing and not os.environ.get('CI'):
            self.skipTest(missing)

    def ask(self, *queries, tables=('shop.orders',)):
        return runtime.ask_duckdb(self.file, list(queries), list(tables), self.folder / 'asking')

    def test_the_whole_way_from_the_numbers_to_the_page(self):
        board = {**shop(), 'dialect': 'duckdb', 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v FROM shop.orders t', meaning='x', format='£#,##0.00')]}
        board['tiles'] = [{'id': 't1', 'page': 'A', 'title': 'Revenue', 'by': [], 'numbers': ['n1'], 'sql': 'x'}, tile('t2', 'n1', 'region', 'SELECT t.region, SUM(t.amount) AS v FROM shop.orders t GROUP BY t.region')]
        self.place(board)
        self.assertEqual([], self.good('look', '--database', self.file)['tables_not_read'])
        self.assertTrue(self.good('check', '--database', self.file)['done'])
        self.assertEqual('right', self.compared())
        page = Path(self.good('rebuild', '--database', self.file)['file']).read_text(encoding='utf-8')
        for words in ('£230.50', 'North', '£150.50', '£80.00'):
            self.assertIn(words, page)

    def compared(self):
        self.good('compare', '--filters', 'none', send={'n1': '£230.50'})
        self.good('compare', '--filters', 'none', '--tile', 't2', '--database', self.file, send='region,v\nNorth,150.50\nSouth,80.00\n')
        return self.states()['n1']

    def test_each_query_has_its_own_answer(self):
        first, second = self.ask('SELECT COUNT(*) AS n FROM shop.orders', 'SELECT nothing FROM shop.orders')
        self.assertEqual([{'n': 3}], first['rows'])
        self.assertIn('nothing', second['error'])

    def test_a_schema_that_the_file_has_is_used_as_it_is(self):
        answer, = self.ask('SELECT n FROM mart.jobs', tables=('mart.jobs',))
        self.assertEqual([{'n': 7}], answer['rows'])

    def test_nothing_can_be_written_and_no_other_file_is_within_reach(self):
        other = self.folder / 'secret.csv'
        other.write_text('a\n1\n', encoding='utf-8')
        before = self.file.read_bytes()
        for sql in ('DROP TABLE shop.orders', f"SELECT * FROM read_csv('{other}')", f"COPY (SELECT 1) TO '{self.folder / 'out.csv'}'", 'SET enable_external_access = true', 'INSTALL httpfs',
                    f"ATTACH '{self.folder / 'new.duckdb'}'"):
            with self.subTest(sql):
                self.assertIn('error', self.ask(sql)[0])
        self.assertEqual(before, self.file.read_bytes())
        self.assertEqual([], list(self.folder.glob('out.csv')) + list(self.folder.glob('new.duckdb')))

    def test_without_the_package_it_says_how_to_get_it(self):
        with mock.patch.object(runtime.locked_runtime, 'check_ready', return_value='Prepare them.') as ready, self.assertRaises(boards.Problem) as problem:
            self.ask('SELECT 1')
        self.assertEqual(['duckdb'], ready.call_args[0][0])
        self.assertIn('--check duckdb', json.dumps(problem.exception.details))

    def test_another_file_is_neither(self):
        self.place()
        (self.folder / 'x.duckdb').write_text('hello', encoding='utf-8')
        self.assertIn('SQLite or DuckDB', self.bad('check', '--database', self.folder / 'x.duckdb')['error'])


if __name__ == '__main__':
    unittest.main()
