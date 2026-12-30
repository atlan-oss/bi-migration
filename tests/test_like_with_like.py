"""A number only counts as the same as on the dashboard when nobody had a filter on there, and someone said so."""
import json
from pathlib import Path
import unittest

from test_rebuild import PageCase
from test_migrate import Case, number, shop, tile
import board as boards
import rebuild


class LikeWithLikeTest(PageCase):
    def setUp(self):
        super().setUp()
        self.data = self.chart('clusteredBarChart')
        self.good('check', '--database', self.data)

    def said(self, place='total'):
        board = boards.Dashboard(self.state / 'dashboards/shop')
        return rebuild.says(board, board.numbers['n1'], place)

    def test_no_filter_is_the_same_as_the_dashboard(self):
        reply = self.good('compare', '--filters', 'none', send={'n1': '£190'})
        self.assertNotIn('filters_not_confirmed', reply)
        self.assertEqual('The same as in Power BI', self.said())

    def test_when_nobody_said_it_is_equal_and_not_the_same(self):
        reply = self.good('compare', send={'n1': '£190'})
        self.assertEqual(['N1'], reply['filters_not_confirmed'])
        self.assertEqual('Equal to Power BI, but filters are not confirmed', self.said())
        self.good('compare', '--filters', 'none', send={'n1': '£190'})   # they said it afterwards
        self.assertEqual('The same as in Power BI', self.said())

    def test_a_number_that_differs_differs_either_way(self):
        self.assertEqual(1, len(self.good('compare', send={'n1': '£250'})['differs']))
        self.assertEqual('Power BI shows £250', self.said())

    def test_with_a_filter_on_nothing_is_compared(self):
        error = self.bad('compare', '--filters', 'Region is North', send={'n1': '£190'})['error']
        self.assertIn('Region is North', error)
        self.assertEqual('Not compared with Power BI yet', self.said())

    def test_what_power_bi_answers_itself_has_no_filter_that_someone_clicked(self):
        self.good('compare', send=[{'id': 'n1', 'parts': 1, 'total': 190}])
        self.assertEqual('The same as in Power BI', self.said())

    def test_an_exported_chart_can_have_a_filter_too(self):
        rows = 'region,Revenue\nNorth,150\nEast,60\nSouth,-20\n'
        self.good('compare', '--tile', 't2', '--database', self.data, send=rows)
        self.assertIn('not confirmed', self.said('t2'))
        self.good('compare', '--tile', 't2', '--filters', 'none', '--database', self.data, send=rows)
        self.assertEqual('The same as in Power BI', self.said('t2'))

    def test_newer_data_gives_no_proof_to_what_was_never_confirmed(self):
        self.good('compare', send={'n1': '£190'})
        self.database("UPDATE orders SET amount = 160 WHERE region = 'North'")
        self.good('check', '--fresh', '--database', self.data)
        self.assertEqual('Not compared with Power BI yet', self.said())

    def test_the_lists_that_people_get_say_it_too(self):
        self.good('compare', send={'n1': '£190'})
        reply = self.good('keep')
        self.assertEqual((['N1'], None), (reply['equal_but_filters_not_confirmed'], reply.get('moved')), 'it moves when they have answered')
        self.assertNotIn('offer_to_share', reply)
        moved = (self.state / 'dashboards/shop/what-moved.md').read_text(encoding='utf-8')
        self.assertIn('filters on the dashboard were not confirmed', moved)
        self.assertIn('Equal in total only, filters not confirmed', Path(self.good('page', '--file')['file']).read_text(encoding='utf-8'))

    def test_equal_without_an_answer_is_counted_on_its_own(self):
        reply = self.good('compare', send={'n1': '£190'})
        self.assertEqual({'equal, filters not confirmed': 1}, reply['counts'])
        self.good('steps')
        said = next(each for each in self.good('steps')['steps'] if each['content'].startswith('Compare'))
        self.assertNotEqual('completed', said['status'], 'an answer is still missing')
        self.good('keep')
        moved = (self.state / 'dashboards/shop/what-moved.md').read_text(encoding='utf-8')
        self.assertIn('0 of 1 numbers moved', moved)
        self.assertIn('## Equal, but filters are not confirmed', moved)
        self.assertEqual({'right in total': 1}, self.good('compare', '--filters', 'none', send={'n1': '£190'})['counts'])


class TheMiddleOfAChartTest(Case):
    """Four regions. Two in the middle have changed places: the total, the lowest and the highest are the same."""
    RIGHT, SWAPPED = 'North,100\nEast,60\nSouth,40\nWest,10\n', 'North,100\nEast,40\nSouth,60\nWest,10\n'

    def setUp(self):
        super().setUp()
        board = shop()
        board['numbers'] = [number('n1', 'SELECT SUM(t.amount) AS v FROM shop.orders t')]
        board['tiles'] = [tile('t1', 'n1', 'region', 'SELECT t.region, SUM(t.amount) AS v FROM shop.orders t GROUP BY t.region')]
        self.place(board)
        self.data = self.database("CREATE TABLE orders (region TEXT, amount REAL); INSERT INTO orders VALUES ('North', 100), ('East', 60), ('South', 40), ('West', 10);")
        self.good('check', '--database', self.data)

    def compare(self, rows, *more):
        return self.good('compare', '--filters', 'none', '--tile', 't1', *more, send='region,N1\n' + rows)

    def test_the_edges_alone_are_a_part(self):
        for rows in (self.RIGHT, self.SWAPPED):
            reply = self.compare(rows)
            self.assertEqual({'right where compared': 1}, reply['counts'], 'nobody looked at East and South')
        self.assertEqual({'right': 1}, self.compare(self.RIGHT, '--database', self.data)['counts'])
        self.assertEqual({'differs': 1}, self.compare(self.SWAPPED, '--database', self.data)['counts'])

    def test_a_connector_compares_every_value_too(self):
        ask = self.compare(self.RIGHT)['every_value']
        self.assertIn('SELECT', ask['run'][0]['sql'])
        file = self.folder / 'rows.json'
        came = [{'ID': 'chart', 'PART_COUNT': 4, 'PART_0': name, 'VALUE_0': value} for name, value in (('North', 100), ('East', 60), ('South', 40), ('West', 10))]
        file.write_text(json.dumps({ask['run'][0]['id']: came}), encoding='utf-8')
        self.assertEqual({'differs': 1}, self.compare(self.SWAPPED, '--rows', file)['counts'])
        reply = self.compare(self.RIGHT, '--rows', file)
        self.assertEqual({'right': 1}, reply['counts'])
        self.assertNotIn('every_value', reply)

    def test_the_same_is_only_said_when_every_value_was_compared(self):
        """Also with an order that fits, or with so few parts that the rest could be worked out: that rule had a counterexample, and nobody could explain it."""
        self.database("DELETE FROM orders WHERE region = 'East'")
        self.good('check', '--fresh', '--database', self.data)
        self.assertEqual({'right where compared': 1}, self.compare('North,100\nSouth,40\nWest,10\n')['counts'])


class GivenByHandTest(Case):
    def begin(self, **more):
        self.good('begin', send={'dashboard': 'Shop', 'tool': 'Looker', 'from': 'a screenshot', 'dialect': 'sqlite', **more, 'tiles': [
            {'page': 'A', 'title': 'Revenue', 'visual': 'card', 'shows': '260', 'meaning': 'All money.', 'sql': 'SELECT SUM(o.amount) AS v FROM orders o'}]})
        self.good('check', '--database', self.database())
        board = boards.Dashboard(self.state / 'dashboards/shop')
        return rebuild.says(board, board.numbers['n1'], 'total')

    def test_a_screenshot_that_shows_no_filter(self):
        self.assertEqual('The same as in Looker', self.begin(filters='none'))

    def test_a_screenshot_that_does_not_say(self):
        self.assertEqual('Equal to Looker, but filters are not confirmed', self.begin())
        self.assertNotIn('unsure', json.dumps(self.good('numbers')))


if __name__ == '__main__':
    unittest.main()
