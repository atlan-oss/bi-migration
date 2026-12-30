"""Ways into a move for people who don't have everything: a report without its model, data only as CSV files, no Snowflake connection, no right to
query Power BI, and a job of the plugin that came before."""
import csv
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import unittest
import unittest.mock
import zipfile

from test_dashboards import FIXTURES, template
from test_migrate import Case, number, shop, tile
import locked_runtime
import migrate
import runtime
import snowflake_connection
import thin_report

PARTS = FIXTURES / 'powerbi/site-performance.pbit.parts'


def thin(target):
    """The same report with a live connection: Power BI leaves the model out of such a file."""
    with zipfile.ZipFile(target, 'w') as archive:
        for part in sorted((PARTS / 'Report').rglob('*')):
            if part.is_file():
                archive.write(part, part.relative_to(PARTS).as_posix())
        archive.writestr('Connections', '{}')
    return target


class AReportWithoutItsModel(Case):
    def model(self):
        folder = self.folder / 'model'
        folder.mkdir(exist_ok=True)
        raw = (PARTS / 'DataModelSchema').read_bytes()
        (folder / 'model.bim').write_text(raw.decode('utf-16-le' if raw[1:2] == b'\0' else 'utf-8').lstrip('\ufeff'), encoding='utf-8')
        return folder

    def test_together_they_give_what_the_whole_file_gives(self):
        if problem := locked_runtime.check_ready(()):
            self.skipTest(problem)
        whole = self.good('read', template(self.folder / 'site.pbit'), '--dialect', 'sqlite', '--dashboard', 'whole')
        parts = self.good('read', thin(self.folder / 'site.pbix'), '--model', self.model(), '--dialect', 'sqlite', '--dashboard', 'parts')
        self.assertEqual((whole['numbers'], whole['translated'], whole['pages']), (parts['numbers'], parts['translated'], parts['pages']))
        self.assertGreater(len(parts['pages']), 0)

    def test_formulas_copied_table_by_table_are_a_model_too(self):
        folder = self.folder / 'copied'
        folder.mkdir()
        (folder / 'Jobs.tmdl').write_text('table Jobs\n', encoding='utf-8')
        made = thin_report.together(thin(self.folder / 'site.pbix'), folder, self.folder / 'work')
        self.assertTrue((made / 'site.SemanticModel/definition/Jobs.tmdl').is_file())
        self.assertEqual({'byPath': {'path': '../site.SemanticModel'}}, json.loads((made / 'site.Report/definition.pbir').read_text(encoding='utf-8'))['datasetReference'])

    def test_what_is_no_report_or_no_model_is_named(self):
        empty = self.folder / 'empty'
        empty.mkdir()
        self.assertIn('.tmdl', self.bad('read', thin(self.folder / 'site.pbix'), '--model', empty)['error'])
        (self.folder / 'other.pbix').write_bytes(b'no zip')
        self.assertIn('other.pbix', self.bad('read', self.folder / 'other.pbix', '--model', self.model())['error'])

    def test_a_file_that_wants_out_of_its_folder_is_refused(self):
        with zipfile.ZipFile(self.folder / 'bad.pbix', 'w') as archive:
            archive.writestr('Report/definition/../../../../out.json', '{}')
        self.assertIn('outside', self.bad('read', self.folder / 'bad.pbix', '--model', self.model())['error'])
        self.assertFalse((self.folder / 'out.json').exists())


class DataAsCsvFiles(Case):
    def files(self, **files):
        folder = self.folder / 'extracts'
        folder.mkdir(exist_ok=True)
        for name, text in files.items():
            (folder / f'{name}.csv').write_text(text, encoding='utf-8')
        return folder

    def ready(self, columns=None):
        board = {**shop(), 'numbers': [number('n1', 'SELECT SUM(t.amount) AS v FROM shop.orders t', tables=['shop.orders'])], 'tiles': [tile('t1', 'n1', 'region', 'SELECT t.region, SUM(t.amount) AS v FROM shop.orders t GROUP BY t.region')]}
        if columns:
            board['tables'][0]['columns'] = columns
        self.place(board)

    def test_the_numbers_run_on_a_database_made_from_them(self):
        self.ready()
        reply = self.good('data', self.files(orders='id,region,amount\n007,North,150\n2,South,110.5\n', notes='a\nb\n'))
        self.assertEqual(({'orders.csv': 'orders'}, ['notes.csv'], [2]), (reply['tables'], reply['not_used'], [each['rows'] for each in reply['made']]))
        with sqlite3.connect(reply['file']) as con:
            self.assertEqual([('007', 'North', 150.0), ('2', 'South', 110.5)], con.execute('SELECT * FROM orders').fetchall(), 'an id with a zero in front stays a text')
        self.assertEqual((self.state, '*\n!definitions.json\n'), (Path(reply['file']).parents[2], (self.state / '.gitignore').read_text(encoding='utf-8')), 'rows stay out of the project that people share')
        self.good('check', '--database', reply['file'])
        self.assertEqual({'right in total': 1}, self.good('compare', '--filters', 'none', send={'n1': '260.5'})['counts'])
        self.assertIn('is there already', self.bad('data', self.folder / 'extracts')['error'], 'it replaces nothing')

    @unittest.skipUnless(shutil.which('git'), 'needs git')
    def test_git_leaves_the_rows_out_whatever_the_project_ignores(self):
        self.ready()
        self.state.mkdir(exist_ok=True)
        (self.state / '.gitignore').write_text('*.log\n', encoding='utf-8')
        file = self.good('data', self.files(orders='region,amount\nNorth,1\n'))['file']
        subprocess.run(['git', 'init', '-q', str(self.project)], check=True)
        self.assertEqual(0, subprocess.run(['git', '-C', str(self.project), 'check-ignore', '-q', file]).returncode)
        self.assertEqual('*.log\n', (self.state / '.gitignore').read_text(encoding='utf-8'), 'theirs stays as it is')

    def test_a_table_without_a_file_is_named_and_can_be_given(self):
        self.ready()
        folder = self.files(export_2026='region,amount\nNorth,1\n')
        self.assertEqual(['orders'], self.bad('data', folder)['tables_without_a_file'])
        self.assertEqual({'export_2026.csv': 'orders'}, self.good('data', folder, '--table', 'export_2026.csv=orders')['tables'])

    def test_a_number_that_sqlite_would_read_wrong_is_refused(self):
        """SQLite adds "1.234,50" up as 1.234, without a word."""
        self.ready({'region': 'string', 'amount': 'double'})
        error = self.bad('data', self.files(orders='region;amount\nNorth;1.234,50\n'))['error']
        self.assertIn('amount', error)
        self.assertIn('1.234,50', error)
        self.ready()   # and when the dashboard says nothing about the column
        self.assertIn('amount', self.bad('data', self.files(orders='region;amount\nNorth;1.234,50\nSouth;£7\n'))['error'])
        self.good('data', self.files(orders='region,amount,phone,day\nNorth,1,030 1234,2026-01-05\nSouth,2,+49 30/99,2026-01-06\n'))

    def test_long_ids_keep_every_digit(self):
        self.ready()
        file = self.good('data', self.files(orders='id,region,amount\n9223372036854775808,North,1\n9223372036854775809,South,2\n'))['file']
        with sqlite3.connect(file) as con:
            self.assertEqual([('9223372036854775808',), ('9223372036854775809',)], con.execute('SELECT id FROM orders').fetchall())

    def test_lines_of_another_length_and_other_encodings(self):
        self.ready()
        self.assertIn('line 3', self.bad('data', self.files(orders='region,amount\nNorth,1\nSouth\n'))['error'])
        folder = self.files()
        (folder / 'orders.csv').write_bytes('region,amount\nKöln,1\n'.encode('latin-1'))
        self.assertIn('UTF-8', self.bad('data', folder)['error'])

    def test_a_whole_dashboard_on_its_own_files(self):
        if problem := locked_runtime.check_ready(()):
            self.skipTest(problem)
        self.good('read', template(self.folder / 'site.pbit'), '--dialect', 'sqlite')
        reply = self.good('data', FIXTURES / 'powerbi')
        self.assertEqual({'crew.csv', 'material_orders.csv', 'projects.csv', 'work_logs.csv'}, set(reply['tables']))
        self.assertNotIn('fails', self.good('check', '--database', reply['file'])['counts'])
        with (FIXTURES / 'powerbi/projects.csv').open(encoding='utf-8', newline='') as handle, sqlite3.connect(reply['file']) as con:
            self.assertEqual(len(list(csv.DictReader(handle))), con.execute('SELECT COUNT(*) FROM projects').fetchone()[0])


@unittest.skipIf(os.name == 'nt', 'the stand-in for the Snowflake CLI runs in a shell')
class SnowflakeWithARole(Case):
    ROWS = [{'connection_name': name, 'parameters': {'account': 'acme-yard', 'warehouse': 'WH', 'role': role}, 'is_default': name == 'admin'} for name, role in (('admin', 'SYSADMIN'), ('reader', 'READER'))]

    def ask(self, wanted, *more, rows=None, login=True):
        self.place({**shop(), 'dialect': 'snowflake', 'snowflake': wanted})
        folder = self.folder / 'bin'
        folder.mkdir(exist_ok=True)
        (folder / 'rows.json').write_text(json.dumps(self.ROWS if rows is None else rows), encoding='utf-8')
        (folder / 'snow').write_text(f'#!/bin/sh\n[ "$1" = auth ] && exit {0 if login else 2}\ncat "{folder}/rows.json"\n', encoding='utf-8')
        (folder / 'snow').chmod(0o700)
        with unittest.mock.patch.dict(os.environ, {'PATH': f'{folder}{os.pathsep}/usr/bin{os.pathsep}/bin'}):
            return self.run_it('connection', *more)

    def test_the_role_decides_before_the_default(self):
        self.assertEqual('reader', self.ask({'account': 'acme-yard', 'role': 'READER'})['connection'])
        self.assertEqual('reader', self.ask({'account': 'acme-yard'}, '--role', 'reader')['connection'], 'they named it')

    def test_a_role_that_no_connection_has_is_never_replaced_in_silence(self):
        reply = self.ask({'account': 'acme-yard', 'role': 'FINANCE'})
        self.assertEqual(['admin', 'reader'], [each['connection'] for each in reply['choose_from']])
        self.assertIn('FINANCE', reply['note'])

    def test_the_role_comes_from_the_dashboard(self):
        lineage = {'tables': [{'source_lineage': {'raw_expression': 'Snowflake.Databases("acme-yard.snowflakecomputing.com", "REPORTING", [Role="READER", CreateNavigationProperties=null])'}}]}
        self.assertEqual({'account': 'acme-yard', 'warehouse': 'REPORTING', 'role': 'READER'}, snowflake_connection.named_in(lineage))

    def test_without_any_connection_there_is_a_way_on(self):
        reply = self.ask({'account': 'acme-yard', 'role': 'READER', 'warehouse': 'WH'}, rows=[])
        self.assertEqual('snow auth login acme-yard --role READER --warehouse WH', reply['sign_in'])
        self.assertIn('snow connection add', self.ask({'account': 'acme-yard'}, rows=[], login=False)['sign_in'])
        self.assertEqual(3, len(reply['other_ways']))

    def test_a_name_that_could_be_a_command_never_reaches_one(self):
        self.assertNotIn('rm', self.ask({'account': 'acme-yard', 'role': 'X; rm -rf ~'}, rows=[]).get('sign_in', ''))


class WhatPowerBiDoesNotSay(Case):
    def test_the_rest_is_read_on_the_dashboard(self):
        self.place({**shop(), 'source': 'https://app.powerbi.com/groups/a/reports/b'})
        self.good('check', '--database', self.database())
        whole, one = {'error': 'x'}, {'rows': [{'[id]': 'n1', '[parts]': 1, '[total]': 260}]}

        def answers(link, queries, folder):
            return [whole] if len(queries) == 1 else [one, *[{'error': 'may not'}] * (len(queries) - 1)]
        with unittest.mock.patch.object(runtime, 'ask_power_bi', side_effect=answers):
            reply = migrate.command_dashboard(self.project, unittest.mock.Mock(dashboard=None, without=[], fetch=True))
        self.assertNotIn('N1', reply['read_on_the_dashboard'])
        self.assertTrue(reply['read_on_the_dashboard'])
        self.assertIn('screenshot', reply['next'])

    def test_no_permission_names_the_other_way(self):
        self.assertIn('screenshot', (Path(migrate.__file__).with_name('power_bi_numbers.py')).read_text(encoding='utf-8').split('WHY = ')[1].split('\n')[0])

    def test_a_tableau_link_names_every_way_to_sign_in(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(runtime.Problem) as caught:
            runtime.can_sign_in({'tool': 'tableau', 'link': 'x'})
        for way in ('personal access token', 'name and password', 'connected app', 'download'):
            self.assertIn(way, str(caught.exception).lower().replace('tableau ', ''))


class AJobOfTheDashboardHelper(Case):
    def test_it_is_found_with_the_link_of_its_report(self):
        link = 'https://app.powerbi.com/groups/0a1b2c3d-0000-4000-8000-000000000001/reports/0a1b2c3d-0000-4000-8000-000000000002'
        run = self.state / 'sales-run'
        (run / 'jobs/job_1').mkdir(parents=True)
        source = {'vendor': 'powerbi', 'url': link}
        (run / 'run.json').write_text(json.dumps({'version': 1, 'source': source, 'job_id': 'job_1', 'stages': {}}), encoding='utf-8')
        (run / 'jobs/job_1/state.json').write_text(json.dumps({'job_id': 'job_1', 'source': source, 'title': 'Sales Overview', 'status': 'definitions_ready'}), encoding='utf-8')
        self.assertEqual([{'folder': 'sales-run', 'dashboard': 'Sales Overview', 'original': link}], self.good('list')['earlier_jobs'])

    def test_one_that_stopped_before_its_index_was_written(self):
        job = self.state / 'jobs/job_9'
        job.mkdir(parents=True)
        (job / 'state.json').write_text(json.dumps({'job_id': 'job_9', 'source': {'url': 'javascript:alert(1)'}, 'status': 'needs_capture'}), encoding='utf-8')
        self.assertEqual([{'folder': 'jobs/job_9', 'dashboard': 'A Power BI report'}], self.good('list')['earlier_jobs'], 'only a real address is passed on')


if __name__ == '__main__':
    unittest.main()
