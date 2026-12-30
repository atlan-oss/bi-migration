"""Verdicts and reports through the commands people run."""
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from unittest.mock import patch

from test_migrate import Case, ROOT, SCRIPTS, number, shop, tile
from test_page import content
import breakdowns
import checks
import migrate


class VerdictTest(Case):
    def setUp(self):
        super().setUp()
        self.place()

    def through_main(self, *args):
        with patch.object(sys, 'argv', ['migrate.py', '--project', str(self.project), *map(str, args)]), \
                patch.object(sys, 'stdin', io.TextIOWrapper(io.BytesIO(), encoding='utf-8')), \
                contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding='utf-8')) as output:
            migrate.main()
            return json.loads(output.buffer.getvalue())

    def read_copy(self, dashboard):
        copy = self.folder / 'shop.pbip'
        copy.touch()
        with patch.object(migrate.runtime, 'translate', return_value=dashboard):
            return self.through_main('read', copy)

    def test_keep_goes_on_after_it_was_stopped_between_its_two_files(self):
        """The rules were saved and the dashboard's own file wasn't. They are still this dashboard's rules, and nobody else's."""
        self.good('check', '--database', self.database())
        kept, path = self.good('keep'), self.state / 'dashboards/shop/dashboard.json'
        board = json.loads(path.read_text(encoding='utf-8'))
        for each in board['numbers']:
            each.pop('kept', None)
        path.write_text(json.dumps(board), encoding='utf-8')
        self.assertEqual(kept, self.good('keep'))

    def test_a_changed_kept_number_is_not_exported(self):
        self.good('check', '--database', self.database())
        self.good('keep')
        changed = shop()
        changed['numbers'][0].update(formula='[Revenue] * 2', sql='SELECT SUM(t.amount) * 2 AS v FROM shop.orders t')
        self.assertTrue(self.read_copy(changed)['ok'])
        for when in ('before running', 'before keeping'):
            with self.subTest(when=when):
                reply = self.bad('metrics', 'workspace_team', '--without', 'n2', 'n6')
                self.assertEqual([{'name': 'N1', 'why': 'It changed since it was kept. Check, compare and keep it again.'}], reply['left_out'])
            if when == 'before running':
                self.good('check', '--database', self.folder / 'data.sqlite')

    def test_a_check_runs_again_on_another_database(self):
        data = self.database()
        self.good('check', '--database', data)
        other = data.rename(self.folder / 'other.sqlite')
        with contextlib.closing(sqlite3.connect(other)) as con, con:
            con.execute('UPDATE orders SET amount = amount * 2')
        reply = self.good('check', '--database', other)
        self.assertEqual('This is another database than last time, so everything runs again.', reply.get('note'))
        self.assertEqual(520, float(self.good('numbers', 'n1')['numbers'][0]['value']))
        self.assertEqual(str(other), json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))['ran_on'])

    def test_state_writes_require_a_directory_inside_the_project(self):
        destination = self.project / 'other'
        destination.mkdir()
        dashboard = self.state / 'dashboards/shop'
        (dashboard / 'check').symlink_to(destination, target_is_directory=True)
        self.bad('check')
        self.assertEqual([], list(destination.iterdir()))
        self.good('check', '--database', self.database())
        (dashboard / 'lists').symlink_to(destination, target_is_directory=True)
        known = shop()
        known['numbers'][0]['value'] = 260
        known['lists'] = [{'id': 'l1', 'title': 'Orders', 'sql': 'SELECT id FROM shop.orders'}]
        (dashboard / 'dashboard.json').write_text(json.dumps(known), encoding='utf-8')
        self.bad('keep')
        self.assertEqual([], list(destination.iterdir()))
        (dashboard / 'engine').symlink_to(destination, target_is_directory=True)
        with patch.object(migrate.runtime, 'empty', side_effect=AssertionError('engine replacement started')) as empty:
            self.assertFalse(self.read_copy(shop())['ok'])
            empty.assert_not_called()

    def test_metrics_parses_each_chart_once_and_only_marks_the_items_in_the_file(self):
        dashboard = shop()
        sql = dashboard['numbers'][0]['sql']
        dashboard['numbers'] = [number(f'n{i}', sql, value=260) for i in range(1, 103)]
        dashboard['tiles'] = dashboard['tiles'][:1]
        dashboard['tiles'][0]['checked'] = {'n1': {'parts': 2, 'total': 260}}
        self.place(dashboard)
        self.good('keep')
        with patch.object(breakdowns, 'query_of', wraps=breakdowns.query_of) as parse, \
                patch.object(migrate.metric, 'build', wraps=migrate.metric.build) as build:
            reply = self.through_main('metrics', 'workspace_team')
            self.assertTrue(reply['ok'], reply)
            self.assertEqual(100, len(reply['items']))
            self.assertIn('Run this again', reply['note'])
            self.assertEqual(1, parse.call_count)
            self.assertEqual(100, build.call_count)
        self.bad('shared', 'workspace_team', send={'N102': 'metric_abc'})

    def test_a_comparison_names_the_charts_that_are_still_open(self):
        """--tile wants their id, and nothing else in the conversation says it."""
        self.good('check', '--database', self.database())
        reply = self.good('compare', '--filters', 'none', send={'n1': '260.00'})
        board = json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))
        charts = [f"{tile['id']} {tile['page']}: {tile['title']}" for tile in board['tiles'] if tile['by'] and 'error' not in tile['checked'].get('n1', {'error': 1})]
        self.assertTrue(charts)
        self.assertLessEqual(set(charts), set(reply['charts_not_compared']))

    def test_currency_conflicts_need_clarification(self):
        self.good('check', '--database', self.database())
        self.good('describe', send={'n1': {'unit': 'USD'}})
        reply = self.good('compare', '--filters', 'none', send={'n1': 'EUR 260.00'})
        self.assertEqual(['N1: This is in EUR on the dashboard and in USD here. Which one is it?'], reply['could_not_compare'])
        self.assertEqual('not compared', self.states()['n1'])
        self.good('compare', '--filters', 'none', send={'n1': '$260.00'})
        self.assertEqual('right in total', self.states()['n1'])

    def report(self):
        return content(Path(self.good('page', '--file')['file']).read_text(encoding='utf-8'))

    def test_replacing_a_total_or_chart_clears_only_its_comparison(self):
        total = {'id': 'n1', 'total': 1550066.18}
        chart = {'id': 't1.n1', 'total': 10, 'parts': 2, 'low': 2, 'high': 8}
        self.good('results', send=[total, chart])
        self.good('compare', '--filters', 'none', send=[total, chart])
        self.good('results', send=[dict(total, total=str(total['total'])), chart])
        self.assertEqual('right where compared', self.states()['n1'])
        self.good('results', send=[dict(total, total=42)])
        row = next(row for row in self.report()['numbers'] if row['id'] == 'n1')
        self.assertEqual(('', 'Matches'), (row['dashboard'], row['charts'][0]['state']))
        self.good('results', send=[dict(chart, high_at='South')])
        self.assertEqual('not compared', self.states()['n1'])
        self.assertNotIn('N1', self.good('keep').get('moved', []))

    def test_check_again_preserves_the_same_results_and_updates_changed_ones(self):
        path = self.database()
        self.good('check', '--database', path)
        self.good('compare', '--filters', 'none', send={'N1': 260})
        self.good('check', '--fresh', '--database', path)
        self.assertEqual('right in total', self.states()['n1'])
        with contextlib.closing(sqlite3.connect(path)) as con, con:
            con.execute('UPDATE orders SET amount = amount + 1')
        self.good('check', '--fresh')
        self.good('results', send=[{'id': 'n1', 'total': 264}])
        self.good('check', '--database', path)
        self.assertEqual('not compared', self.states()['n1'])

    def test_keep_and_both_reports_count_incomplete_matches_for_both_kinds_of_sql(self):
        dashboard = shop()
        refused = tile('t3', 'n5', 'region', '')
        refused.pop('sql')
        refused.pop('values')
        dashboard['tiles'].append(refused)
        self.place(dashboard)
        self.good('write', 'n5', send={'sql': 'SELECT SUM(amount) AS v FROM shop.orders'})
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'N1': 260, 'N5': 260, 'n6': 3})
        kept = self.good('keep')
        self.assertEqual(['N1', 'N5', 'N6 (status is paid)'], kept['moved'])
        self.assertEqual(['N1', 'N5'], kept['moved_in_total_only'])
        sentence = "1 gives the same everywhere it appears. 2 give the same in total. Their charts still need comparison."
        self.assertEqual(sentence, kept['comparison_scope'])
        self.assertIn(sentence, Path(kept['list']).read_text(encoding='utf-8'))
        self.assertIn(sentence, self.report()['comparison_scope'])

    def test_metrics_only_shares_a_difference_that_the_person_accepted(self):
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'N1': 260})
        self.good('keep')
        self.good('compare', '--filters', 'none', send={'N1': 900})
        reply = self.good('metrics', 'workspace_01team')
        self.assertNotIn('N1', reply['items'])
        self.assertIn('differs', next(item['why'] for item in reply['left_out'] if item['name'] == 'N1'))
        self.good('keep', '--also', 'N1')
        self.good('compare', '--filters', 'none', send={'N1': 900})
        self.assertIn('N1', self.good('metrics', 'workspace_01team')['items'])
        self.good('compare', '--filters', 'none', send={'N1': 901})
        self.assertNotIn('N1', self.good('metrics', 'workspace_01team')['items'])

    def test_choosing_another_date_keeps_other_rule_fields(self):
        dashboard = shop()
        dashboard['numbers'][0]['dates'] = ['placed', 'shipped']
        self.place(dashboard)
        self.good('describe', send={'N1': {'date': 'placed'}})
        self.good('results', send=[{'id': 'n1', 'total': 260}])
        self.good('keep')
        path = self.state / 'definitions.json'
        existing = json.loads(path.read_text(encoding='utf-8'))
        existing['definitions'][0]['rules']['exclusions'] = ['cancelled']
        path.write_text(json.dumps(existing), encoding='utf-8')
        self.good('describe', send={'N1': {'date': 'shipped'}})
        self.good('keep')
        self.assertEqual({'date_column': 'shipped', 'exclusions': ['cancelled']}, self.rules()['N1']['rules'])

    def test_metrics_rechecks_consent_when_a_chart_difference_changes(self):
        self.good('check', '--database', self.database())
        chart = {'id': 't1.n1', 'total': 260, 'parts': 2, 'low': 130, 'high': 130}
        self.good('compare', '--filters', 'none', send=[chart])
        self.good('keep', '--also', 'N1')
        self.good('compare', '--filters', 'none', send=[chart])
        self.assertIn('N1', self.good('metrics', 'workspace_01team')['items'])
        self.good('compare', '--filters', 'none', send=[dict(chart, high=140)])
        self.assertNotIn('N1', self.good('metrics', 'workspace_01team')['items'])

    def test_keep_lists_a_gone_rule_until_the_person_drops_it(self):
        self.good('results', send=[{'id': 'n6', 'total': 3}])
        self.good('keep')
        dashboard = shop()
        dashboard['numbers'].pop()
        first = self.read_copy(dashboard)
        name = 'N6 (status is paid)'
        self.assertEqual([name], first['since_last_time']['gone'])
        self.assertEqual([name], self.good('keep')['still_kept_but_gone'])
        self.assertIn(name, self.rules())
        self.read_copy(dashboard)
        self.assertEqual([name], self.good('keep')['still_kept_but_gone'])
        self.assertEqual([name], self.good('keep', '--drop', name)['no_longer_kept'])
        self.assertNotIn(name, self.rules())

    def test_reading_from_another_place_says_what_it_kept(self):
        self.good('results', send=[{'id': 'n6', 'total': 3}])
        self.good('compare', '--filters', 'none', send={'n6': 3})
        reply = self.read_copy(shop())
        self.assertEqual('nothing changed', reply['since_last_time'])
        self.assertEqual('/shop.pbip', reply['previous_source'])
        self.assertIn('Nothing was compared anew.', reply['note'])
        self.assertEqual('right', self.states()['n6'])

    def test_another_dashboard_of_the_same_name_is_not_read_over_the_first(self):
        other = shop()
        for each in other['numbers']:
            each['name'] = 'Other ' + each['name']
        reply = self.read_copy(other)
        self.assertFalse(reply['ok'], reply)
        self.assertIn('Another dashboard here has this name too: /shop.pbip', reply['error'])
        self.assertEqual({'n1', 'n2', 'n3', 'n4', 'n5', 'n6'}, set(self.states()))

    def test_a_number_is_compared_where_the_dashboard_shows_it(self):
        """One that only a chart shows has no total there, so its chart is all there is to compare. One on a card too still has its card."""
        self.good('check', '--database', self.database())
        export = 'Region,N1\nNorth,150\nSouth,110\n'
        self.good('compare', '--filters', 'none', '--tile', 't1', '--database', self.folder / 'data.sqlite', send=export)
        self.assertEqual('right', self.states()['n1'])
        path = self.state / 'dashboards/shop/dashboard.json'
        known = json.loads(path.read_text(encoding='utf-8'))
        known['tiles'].append({**known['tiles'][0], 'id': 't9', 'title': 'All money', 'by': [], 'by_tables': [], 'part': None, 'checked': {}})
        path.write_text(json.dumps(known), encoding='utf-8')
        self.good('compare', '--filters', 'none', '--tile', 't1', '--database', self.folder / 'data.sqlite', send=export)
        self.assertEqual('right where compared', self.states()['n1'])
        self.good('compare', '--filters', 'none', send={'n1': 260})
        self.assertEqual('right', self.states()['n1'])

    def test_an_interrupted_local_check_saves_the_finished_batch(self):
        path = self.database()
        record = checks.record

        def interrupted(board, row):
            if '.' in row['id']:
                raise InterruptedError('stopped during the charts')
            record(board, row)

        with patch.object(checks, 'record', side_effect=interrupted):
            self.assertIn('stopped during the charts', self.through_main('check', '--database', path)['error'])
        self.assertEqual('not compared', self.states()['n1'])

    def test_one_project_lock_waits_then_releases_when_the_holder_dies(self):
        with subprocess.Popen([sys.executable, str(SCRIPTS / 'migrate.py'), '--project', str(self.project), 'results'],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as holder:
            try:
                deadline = time.monotonic() + 2
                while not (self.state / '.migration.lock').exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue((self.state / '.migration.lock').is_file())
                start = time.monotonic()
                self.assertIn('Another chat is working on this project', self.bad('keep')['error'])
                self.assertLess(time.monotonic() - start, 11)
            finally:
                holder.kill()
        self.good('results', send=[{'id': 'n1', 'total': 42}])

    def test_a_name_with_many_underscores_in_a_warehouse_message_is_read_at_once(self):
        """A pattern that can split a name in many ways takes twice as long with each underscore."""
        name = 'a_' * 40 + 'x'
        code = 'import sys, board; print(board.warehouse_message(sys.argv[1]))'
        for message in (f'no such column: {name}', '_' * 60, 'x-' * 60):
            done = subprocess.run([sys.executable, '-c', code, message], cwd=SCRIPTS, capture_output=True, encoding='utf-8', timeout=10)
            self.assertEqual(message, done.stdout.strip(), done.stderr)
        for key in ('password', 'my__password', '_token', '--db-password', 'SNOWFLAKE_PRIVATE_KEY'):
            self.assertNotIn('sample', migrate.boards.warehouse_message(f'{key}=sample'), key)

    def test_warehouse_messages_keep_query_errors_without_connection_details(self):
        self.place({**shop(), 'numbers': [shop()['numbers'][0]], 'tiles': []})
        asked, = self.good('check')['run']
        message = ('Unknown column amount. postgres://sample_user:sample_pass@example.invalid/shop '
                   'user=sample_login password="sample pass" pwd: sample_pwd token=sample_token '
                   'secret=sample_secret api_key=sample_key')
        reply = self.good('results', send={'file': asked['file'], 'error': message})
        self.assertIn('Unknown column amount', reply['fails'][0]['error'])
        self.assertNotIn('sample_', json.dumps(reply))
        self.assertNotIn('sample_', (self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))
        self.assertIn('Unknown column amount', self.bad('check', '--with', self.error_command(message))['error'])
        self.assertNotIn('sample_', json.dumps(self.bad('check', '--with', self.error_command(message))))

    def error_command(self, message):
        tool = self.folder / 'message.py'
        tool.write_text(f'import sys\nprint({message!r}, file=sys.stderr)\nsys.exit(1)\n', encoding='utf-8')
        return f'"{sys.executable}" "{tool}"'

    def test_page_marks_compare_done_only_when_all_comparisons_are_finished(self):
        dashboard = shop()
        dashboard['numbers'] = dashboard['numbers'][:2]
        self.place(dashboard)
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'N1': 260})
        self.good('keep')
        data = self.report()
        self.assertEqual('Kept', data['step'])
        self.assertNotIn('Compared', data['done'])
        self.good('compare', '--filters', 'none', send=[{'id': 'n2', 'total': 260},
                                   {'id': 't1.n1', 'total': 260, 'parts': 2, 'low': 110, 'high': 150},
                                   {'id': 't2.n2', 'total': 260, 'parts': 2, 'low': 130, 'high': 130}])
        self.assertIn('Compared', self.report()['done'])

    def test_page_parses_each_chart_once_per_snapshot(self):
        dashboard = shop()
        dashboard['numbers'] = [dict(number(f'n{i}', 'SELECT SUM(t.amount) AS v FROM shop.orders t'), value=10) for i in range(200)]
        dashboard['tiles'] = [tile(f't{i}', 'n0', 'region',
                                   f'SELECT t.region, SUM(t.amount) + {i} AS v FROM shop.orders t GROUP BY t.region') for i in range(60)]
        for chart in dashboard['tiles']:
            chart['checked'] = {'n0': {'total': 10}}
        self.place(dashboard)
        with patch.object(breakdowns, 'query_of', wraps=breakdowns.query_of) as parse:
            self.assertTrue(self.through_main('page', '--file')['ok'])
        self.assertEqual(60, parse.call_count)

    def test_check_sets_default_pgoptions_for_psql_and_respects_an_existing_value(self):
        tool = self.folder / 'psql.py'
        tool.write_text('import os, sys\nprint(os.environ.get("PGOPTIONS"), file=sys.stderr)\nsys.exit(1)\n', encoding='utf-8')
        command = f'"{sys.executable}" "{tool}"'
        with patch.dict(os.environ):
            os.environ.pop('PGOPTIONS', None)
            self.assertIn('-c default_transaction_read_only=on', self.bad('check', '--with', command)['error'])
            os.environ['PGOPTIONS'] = '-c statement_timeout=5000'
            self.assertIn('-c statement_timeout=5000', self.bad('check', '--with', command)['error'])
        self.assertNotIn('env PGOPTIONS=', (SCRIPTS.parent / 'references/warehouses.md').read_text(encoding='utf-8'))

    def test_comparison_never_rounds_two_whole_numbers_and_asks_about_an_unclear_comma(self):
        totals = [{'id': 'n1', 'total': 1000000001}, {'id': 'n2', 'total': 1.234}, {'id': 'n6', 'total': 1234}]
        self.good('results', send=totals)
        self.good('compare', '--filters', 'none', send={'n1': '1,000,000,000'})
        reply = self.good('compare', '--filters', 'none', send={'n2': '1,234', 'n6': '1,234'})
        self.assertIn('1,234 can be 1,234 or 1.234, depending on the country. Ask which one it is', ' '.join(reply['could_not_compare']))
        result = self.states()
        self.assertEqual(('differs', 'not compared', 'right'), tuple(result[key] for key in ('n1', 'n2', 'n6')))
        self.good('compare', '--filters', 'none', send={'n2': 1.234})
        self.assertEqual('right in total', self.states()['n2'])
        self.good('compare', '--filters', 'none', send=[{'id': 'n1', 'total': 1000000000}])
        self.assertEqual('differs', self.states()['n1'])
        self.good('results', send=[{'id': 'n1', 'total': 9007199254740993},
                                   {'id': 't1.n1', 'total': 1000000001, 'parts': 2, 'low': 1, 'high': 1000000000}])
        self.assertEqual('n1', self.good('compare', '--filters', 'none', send={'n1': '9007199254740992'})['differs'][0]['id'])
        self.good('compare', '--filters', 'none', send={'n1': 9007199254740993})
        self.good('compare', '--filters', 'none', '--tile', 't1', send='Region,N1\nNorth,1\nSouth,999999999\n')
        self.assertEqual('differs', self.states()['n1'])

    def test_instructions_fix_missing_sql_before_asking_and_treat_refresh_as_a_clue(self):
        skill = (ROOT / 'skills/migrate/SKILL.md').read_text(encoding='utf-8')
        self.assertLess(skill.index("couldn't be translated"),
                        skill.index('asks Power BI for its own numbers'))
        self.assertNotIn('it is the refresh', skill)
        self.assertRegex(skill, r'(?m)^.*gone.*ask once.*keep --drop')
