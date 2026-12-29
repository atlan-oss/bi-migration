"""A whole dashboard, read as the plugin reads it, offline: every tile becomes a query, and each query gives the number
worked out here without SQL."""
from collections import defaultdict
import csv
from datetime import date
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/migrate/scripts'))
import locked_runtime  # noqa: E402
import runtime  # noqa: E402

FIXTURES = ROOT / 'tests/fixtures'


def template(target):
    """A .pbit is a zip. The fixture holds its parts, so that a change to it can be read."""
    parts = FIXTURES / 'powerbi/site-performance.pbit.parts'
    with zipfile.ZipFile(target, 'w') as archive:
        for part in sorted(parts.rglob('*')):
            if part.is_file():
                archive.write(part, part.relative_to(parts).as_posix())
    return target


def rows(name):
    with (FIXTURES / f'powerbi/{name}.csv').open(encoding='utf-8', newline='') as handle:
        return [{key: float(value) if value.replace('.', '', 1).isdigit() else value or None for key, value in row.items()}
                for row in csv.DictReader(handle)]


def database(schema, tables):
    con = sqlite3.connect(':memory:')
    con.execute(f"ATTACH ':memory:' AS {schema}")
    for name, found in tables.items():
        columns = list(found[0])
        con.execute(f'CREATE TABLE {schema}.{name} ({", ".join(columns)})')
        con.executemany(f'INSERT INTO {schema}.{name} VALUES ({", ".join("?" * len(columns))})',
                        [tuple(row[column] for column in columns) for row in found])
    return con


class Dashboards(unittest.TestCase):
    maxDiff = None

    def tiles(self, dashboard, vendor):
        """Read one dashboard: each tile's title and its SQL."""
        problem = locked_runtime.check_ready(())
        if problem:
            self.skipTest(problem)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            read = folder / 'read'
            read.mkdir()
            got = runtime.translate({'path': str(dashboard(folder)), 'tool': vendor, 'dialect': 'sqlite'}, read)
            report = json.loads((read / 'a3_compile_report.json').read_text(encoding='utf-8'))
            self.assertEqual((report['partial'], report['gaps']), (0, []))
            # The numbers are also asked without their breakdown. Those are number::1 and so on, and are not tiles.
            # SQLite alone tells É from é. Nothing else may be said about these samples.
            self.assertEqual([tile for tile in report['quality']['widgets'] if '::number::' not in tile['unit_id'] and tile['grade'] != 'exact' and 'SQLite tells an accented small letter' not in tile['reason']], [])
            self.assertEqual([tile['title'] for tile in got['tiles'] if 'sql' not in tile], [])
            return {tile['title']: tile['sql'] for tile in got['tiles']}

    def answers(self, tiles, con):
        """One value for a card, one value per group for a chart."""
        self.addCleanup(con.close)
        found = {}
        for title, sql in tiles.items():
            got = con.execute(sql).fetchall()
            found[title] = {group: round(value, 6) for group, value in got} if len(got[0]) == 2 else round(got[0][0], 6)
        return found

    def test_a_power_bi_template(self):
        tables = {name: rows(name) for name in ('crew', 'material_orders', 'projects', 'work_logs')}
        got = self.answers(self.tiles(lambda folder: template(folder / 'report.pbit'), 'powerbi'), database('site', tables))

        crew = {member['crew_id']: member for member in tables['crew']}
        running = {job['project_id']: job for job in tables['projects'] if job['status'] != 'cancelled'}
        margin, rework = defaultdict(float), defaultdict(float)
        for job in running.values():
            margin[job['project_name']] += job['contract_value_gbp']
        for log in tables['work_logs']:
            cost = log['hours'] * crew[log['crew_id']]['hourly_rate_gbp']
            if log['project_id'] in running:
                margin[running[log['project_id']]['project_name']] -= cost
            if log['task_type'] == 'rework':
                rework[crew[log['crew_id']]['crew_name']] += cost
        delivered = [order for order in tables['material_orders'] if order['order_status'] == 'delivered']
        for order in delivered:
            if order['project_id'] in running:
                margin[running[order['project_id']]['project_name']] -= order['quantity'] * order['unit_cost_gbp']
        late = [job for job in running.values() if job['status'] == 'complete' and (
            date.fromisoformat(job['actual_end_date']) - date.fromisoformat(job['planned_end_date'])).days > 7]
        self.assertEqual(got, {
            'Gross margin': round(sum(margin.values()), 6),
            'Gross margin by job': {job: round(value, 6) for job, value in margin.items()},
            'Late jobs': len(late),
            'Material waste': round(sum(order['wasted_quantity'] * order['unit_cost_gbp'] for order in delivered), 6),
            'Rework cost': round(sum(rework.values()), 6),
            'Rework cost by crew member': {member: round(value, 6) for member, value in rework.items()}})
        self.assertEqual([got[card] for card in ('Gross margin', 'Late jobs', 'Material waste', 'Rework cost')],
                         [118681, 2, 7646.5, 33800])

    def test_a_tableau_workbook(self):
        def table(columns, *found):
            return [dict(zip(columns.split(), row)) for row in found]

        con = database('tix', {
            'venues': table('venue_id venue_name venue_type', ('V1', 'Hall', 'arena'), ('V99', 'Try-out', 'test')),
            'events': table('event_id event_name event_date status venue_id capacity',
                            ('E1', 'Opening Night', '2026-07-10', 'completed', 'V1', 4),
                            ('E2', 'Late Show', '2026-08-20', 'completed', 'V1', 5),
                            ('E3', 'Next Year', '2027-01-05', 'scheduled', 'V1', 100),
                            ('E9', 'Try-out', '2026-07-11', 'completed', 'V99', 10)),
            'orders': table('order_id event_id order_ts status channel order_processing_fee delivery_fee',
                            ('O1', 'E1', '2026-07-01 10:00:00', 'paid', 'Web', 3, 1),
                            ('O2', 'E1', '2026-07-02 10:00:00', 'chargeback', 'Web', 3, 0),
                            ('O3', 'E2', '2026-08-03 10:00:00', 'paid', 'Box Office', 2, 0),
                            ('O9', 'E9', '2026-07-03 10:00:00', 'paid', 'Web', 5, 5)),
            'tickets': table('ticket_id order_id event_id ticket_type tier is_comp face_value service_fee facility_fee '
                             'demand_fee seller_fee',
                             ('T1', 'O1', 'E1', 'primary', 'A', 0, 100, 10, 5, 0, 0),
                             ('T2', 'O1', 'E1', 'primary', 'A', 0, 100, 10, 5, 20, 0),
                             ('T3', 'O2', 'E1', 'primary', 'A', 0, 50, 5, 5, 0, 0),
                             ('T4', 'O3', 'E2', 'primary', 'B', 0, 80, 8, 4, 0, 0),
                             ('T5', 'O3', 'E2', 'resale', 'B', 0, 90, 9, 0, 0, 7),
                             ('T9', 'O9', 'E9', 'primary', 'A', 0, 1000, 100, 50, 0, 0)),
            'refunds': table('order_id refund_ts service_fee_refunded demand_fee_refunded order_fees_refunded',
                             ('O1', '2026-07-05 09:00:00', 10, 0, 2))})
        workbook = FIXTURES / 'tableau/box-office-pulse.twb'
        got = self.answers(self.tiles(lambda folder: workbook, 'tableau'), con)
        # Sales leave out resale, charged back orders and the test venue: T1 117, T2 137 and T4 93, each with its
        # share of its order's fees. Fee income counts every order at a real venue, less what was refunded.
        self.assertEqual(got, {
            'Gross Sales': 347, 'Gross Sales by Month': {'2026-07-01': 254, '2026-08-01': 93},
            'Fees as % of what fans paid': round(67 / 280, 6),
            'Net Fee Revenue': 66, 'Fee Income by Type': {
                'service': 33, 'resale_buyer': 9, 'demand': 20, 'resale_seller': 7, 'order_processing': 8, 'delivery': 1,
                'refunded': -12},
            'Sell-Through': round(3 / 9, 6), 'Sell-Through by Event': {'Opening Night': 0.5, 'Late Show': 0.2}})


if __name__ == '__main__':
    unittest.main()
