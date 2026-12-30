"""The end of a move: a draft that never ran, metrics that say whether they were compared, saved queries with their links, a full reading back,
and jobs of the plugin that came before."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from test_migrate import Case, number, shop, tile
import finishing
import migrate

WORKSPACE = 'workspace_01abc'
SCHEMAS = Path(__file__).parent / 'fixtures/trident'


def wrong_in(value, rule, at='definition'):
    """What Trident's own schema refuses, as far as these definitions use it."""
    kinds = rule.get('type', [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    real = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None), 'integer': int, 'number': (int, float)}
    if kinds and not any(isinstance(value, real[kind]) for kind in kinds):
        return [f'{at} is no {kinds}']
    found = [f'{at} is not allowed: {value}'] if 'enum' in rule and value not in rule['enum'] or 'const' in rule and value != rule['const'] else []
    if isinstance(value, dict):
        known = rule.get('properties', {})
        found += [f'{at}.{key} is missing' for key in rule.get('required', []) if key not in value]
        found += [f'{at}.{key} is unknown' for key in value if key not in known and rule.get('additionalProperties') is False]
        for key in value.keys() & known.keys():
            found += wrong_in(value[key], known[key], f'{at}.{key}')
    if isinstance(value, list) and 'items' in rule:
        for each in value:
            found += wrong_in(each, rule['items'], f'{at}[]')
    return found


class FinishingTest(Case):
    def setUp(self):
        super().setUp()
        numbers = [number('n1', 'SELECT SUM(t.amount) AS v\nFROM shop.orders t', meaning='All money.'), number('n2', 'SELECT COUNT(*) AS v\nFROM shop.orders t', meaning='All orders.'), number('n5', meaning='x')]
        for each, called in zip(numbers, ('Revenue', 'Orders', 'Rank')):
            each['name'] = called
        board = {**shop(), 'numbers': numbers}
        board['tiles'] = [{'id': 't1', 'page': 'Overview', 'title': 'Revenue', 'by': [], 'numbers': ['n1'], 'sql': 'x'},
                          {**tile('t2', 'n1', 'region', 'SELECT t.region, SUM(t.amount) AS v\nFROM shop.orders t\nGROUP BY t.region'), 'title': 'Revenue by region'}]
        self.place(board)

    def ready(self, *compared):
        self.good('check', '--database', self.database())
        if compared:
            self.good('compare', *compared, send={'n1': 260})
        self.good('keep')

    def items(self, *more):
        return {each['display_name']: each for each in json.loads(Path(self.good('metrics', WORKSPACE, *more)['file']).read_text(encoding='utf-8'))['items']}

    def parity(self, item):
        return item['definition']['extensions']['atlan_analytics']['dashboard_validation']

    def fits(self, kind, definition):
        self.assertEqual([], wrong_in(definition, json.loads((SCHEMAS / f'{kind}-definition.schema.json').read_text(encoding='utf-8'))))

    # a draft

    def test_a_draft_names_everything_and_says_that_nothing_ran(self):
        self.assertIn('draft', self.bad('keep')['error'])
        reply = self.good('draft')
        text = Path(reply['file']).read_text(encoding='utf-8')
        self.assertEqual((2, 1), (reply['translated'], reply['not_translated']))
        for words in ('never ran', 'Revenue', 'All money.', 'SUM(t.amount)', 'Rank'):
            self.assertIn(words, text)
        self.assertFalse((self.state / 'definitions.json').exists(), 'a draft is no rule')

    def test_no_draft_once_something_ran(self):
        self.good('check', '--database', self.database())
        self.assertIn('keep', self.bad('draft')['error'])

    # the metrics

    def test_a_metric_says_that_it_was_never_compared(self):
        self.ready()
        item = self.items()['Revenue']
        self.assertEqual(('unmeasured', ['independent_reference_not_compared']), (self.parity(item)['parity'], self.parity(item)['reasons']))
        self.fits('metric', item['definition'])

    def test_a_metric_that_was_compared_says_where_and_when(self):
        self.ready('--filters', 'none')
        made = self.items()
        self.assertEqual(('matched', 'Power BI'), (self.parity(made['Revenue'])['parity'], self.parity(made['Revenue'])['compared_with']))
        self.assertEqual('unmeasured', self.parity(made['Orders'])['parity'])

    def test_equal_without_a_word_about_filters_is_not_matched(self):
        self.ready('--filters', 'none')
        self.good('compare', send={'n1': 260})
        self.assertEqual(('unmeasured', ['filters_not_confirmed']), (self.parity(self.items()['Revenue'])['parity'], self.parity(self.items()['Revenue'])['reasons']))

    def with_copy(self):
        board = shop()
        source = '(SELECT region, status, id, amount FROM shop.orders) t'
        board['numbers'] = [
            {**number('n1', f'SELECT SUM(t.amount) AS v FROM {source}'), 'name': 'Revenue'},
            number('n2', f"SELECT SUM(CASE WHEN UPPER(RTRIM(t.region)) = 'NORTH' THEN t.amount END) AS v FROM {source}",
                   called='North Revenue', formula='CALCULATE([Revenue], Orders[region] = "North")'),
        ]
        board['tiles'] = [tile('t1', 'n1', 'region', f'SELECT t.region, SUM(t.amount) AS v FROM {source} GROUP BY t.region')]
        self.place(board)
        self.ready()

    def test_metrics_fold_copies_and_include_dimensions_examples_and_population(self):
        self.with_copy()
        reply = self.good('describe', send={'n1': {'meaning': 'All sales.', 'rows': 'One row per order.', 'other_names': ['Sales']}})
        self.assertEqual([], reply['without_meaning'])
        self.good('keep')
        reply = self.good('metrics', WORKSPACE)
        self.assertEqual([{'into': 'Revenue', 'names': ['North Revenue']}], reply['folded'])
        item, = self.file(reply)
        definition = item['definition']
        self.assertEqual(['region', 'status'], [d['name'] for d in definition['dimensions']])
        self.assertEqual('One row per order.', definition['population'])
        self.assertEqual('Sales, North Revenue', item['search_text'])
        self.assertEqual(['What is our Revenue?', 'What is our Revenue by region?', 'What is our North Revenue?'],
                         [e['question'] for e in definition['examples']])
        self.assertEqual(['region'], definition['examples'][1]['group_by'])
        self.fits('metric', definition)

    def test_a_copy_can_go_alone_by_request_or_when_its_base_is_left_out(self):
        self.with_copy()
        for own in ('n2', 'North Revenue', 'all'):
            self.assertEqual({'Revenue', 'North Revenue'}, set(self.items('--own', own)))
        self.assertEqual({'North Revenue'}, set(self.items('--without', 'n1')))

    def test_saved_copies_and_metrics_keep_their_addresses_when_enriched(self):
        self.with_copy()
        old = self.items('--own', 'all')
        self.good('shared', WORKSPACE, send={'Revenue': 'metric_1', 'North Revenue': 'metric_2'})
        self.good('describe', send={'n1': {'rows': 'One row per order.'}})
        reply = self.good('metrics', WORKSPACE)
        self.assertEqual([], reply['new'])
        self.assertEqual([{'name': 'Revenue', 'what': ['population']}], reply['changes'])
        item, = self.file(reply)
        self.assertEqual(old['Revenue']['source_id'], item['source_id'])
        self.assertEqual(2, item['definition']['version'])
        self.assertEqual(['North Revenue'], reply['there_already'])

    def test_inherited_meaning_follows_the_base_and_an_explicit_meaning_stays(self):
        self.with_copy()
        self.assertEqual(['n1'], self.good('describe', send={'n1': {'rows': 'One row per order.'}})['without_meaning'])
        self.good('describe', send={'n1': {'meaning': 'All sales.'}})
        self.good('describe', send={'n1': {'meaning': 'Recognized sales.'}})
        self.assertEqual('Recognized sales, only where region is North.', self.good('numbers', 'n2')['numbers'][0]['meaning'])
        kept = json.loads((self.state / 'definitions.json').read_text(encoding='utf-8'))['definitions']
        self.assertEqual('Recognized sales, only where region is North.', next(r['meaning'] for r in kept if r['name'] == 'North Revenue'))
        self.good('describe', send={'n2': {'meaning': 'Sales reported in the North.'}})
        self.good('describe', send={'n1': {'meaning': 'All sales.'}})
        self.assertEqual('Sales reported in the North.', self.good('numbers', 'n2')['numbers'][0]['meaning'])

    def test_read_only_asks_for_the_base_meaning(self):
        self.with_copy()
        dashboard = json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))
        report = self.folder / 'shop.pbip'
        report.touch()
        options = migrate.parse(['read', str(report)])
        with patch.object(migrate.runtime, 'translate', return_value=dashboard):
            reply = migrate.command_read(self.project, options)
        self.assertEqual(['n1'], reply['without_meaning'])

    def test_a_meaning_edited_in_the_kept_rule_stays(self):
        self.with_copy()
        path = self.state / 'definitions.json'
        kept = json.loads(path.read_text(encoding='utf-8'))
        next(rule for rule in kept['definitions'] if rule['name'] == 'North Revenue')['meaning'] = 'Sales reported in the North.'
        path.write_text(json.dumps(kept), encoding='utf-8')
        self.good('describe', send={'n1': {'meaning': 'All sales.'}})
        self.assertEqual('Sales reported in the North.', self.rules_after_keep()['North Revenue']['meaning'])

    # the saved queries

    def share(self):
        self.ready('--filters', 'none')
        self.items()
        self.good('shared', WORKSPACE, send={'Revenue': 'metric_1', 'Orders': 'metric_2'})

    def test_each_chart_of_a_saved_metric_becomes_a_saved_query(self):
        self.assertIn('metrics first', self.bad('queries', WORKSPACE)['error'])
        self.share()
        reply = self.good('queries', WORKSPACE)
        item, = json.loads(Path(reply['file']).read_text(encoding='utf-8'))['items']
        self.assertEqual(('Revenue by region', WORKSPACE, 'bi-migration/shop/query/shop-revenue-by-region'), (item['display_name'], item['workspace_id'], item['source_id']))
        self.assertEqual('What is our Revenue by region?', item['definition']['question'])
        self.assertIn('GROUP BY t.region', item['definition']['sql'])
        self.assertEqual(('sqlite', 'unreviewed'), (item['definition']['dialect'], item['definition']['review_status']))
        self.fits('sql-query', item['definition'])

    def linked(self):
        """Trident says that each link stands."""
        self.good('shared', WORKSPACE, '--linked', send={'failed': 0, 'items': [{'index': 0, 'ok': True}], 'related': 1})

    def file(self, reply):
        return json.loads(Path(reply['file']).read_text(encoding='utf-8'))['items']

    def test_a_query_is_not_called_like_its_metric(self):
        """A chart of orders by region is often titled only "Orders", and then a team sees "Orders" twice."""
        path = self.state / 'dashboards/shop/dashboard.json'
        dashboard = json.loads(path.read_text(encoding='utf-8'))
        dashboard['tiles'][-1].update(title='Revenue', by=['sales_region'])
        self.place(dashboard)
        self.share()
        self.assertEqual(['Revenue by sales region'], self.good('queries', WORKSPACE)['items'])

    def test_two_charts_with_the_same_sql_are_saved_once(self):
        path = self.state / 'dashboards/shop/dashboard.json'
        dashboard = json.loads(path.read_text(encoding='utf-8'))
        dashboard['tiles'].append({**dashboard['tiles'][-1], 'id': 't3', 'title': 'Regional revenue'})
        self.place(dashboard)
        self.share()
        self.assertEqual(['Revenue by region'], self.good('queries', WORKSPACE)['items'])

    def test_a_query_speaks_for_its_own_chart(self):
        """The total of Revenue is the same as on the dashboard. Nobody compared this chart."""
        self.share()
        self.assertEqual('unmeasured', self.parity(self.file(self.good('queries', WORKSPACE))[0])['parity'])
        self.good('compare', '--tile', 't2', '--filters', 'none', '--database', self.folder / 'data.sqlite', send='region,Revenue\nNorth,150\nSouth,110\n')
        self.assertEqual('matched', self.parity(self.file(self.good('queries', WORKSPACE))[0])['parity'])

    def test_a_query_carries_its_dashboard_in_its_address(self):
        """Every second dashboard has a "Revenue by month", and Trident takes each name once in a workspace."""
        self.share()
        self.assertEqual(('shop-revenue-by-region', 'Revenue by region'), tuple(self.file(self.good('queries', WORKSPACE))[0][field] for field in ('name', 'display_name')))

    def test_a_name_that_something_archived_still_holds(self):
        """Trident keeps the name of what was archived, and lists it nowhere. People go on seeing the name that they know."""
        self.ready('--filters', 'none')
        self.items()
        self.good('shared', WORKSPACE, send={'Orders': 'metric_2'})   # the only one that Trident took
        again, = self.items('--taken', 'Revenue').values()
        self.assertEqual(('revenue-2', 'Revenue', 'bi-migration/shop/revenue-2'), (again['name'], again['display_name'], again['source_id']))
        self.assertEqual('revenue-3', self.items('--taken', 'Revenue')['Revenue']['name'], 'archived twice')
        self.assertEqual('revenue-3', self.items()['Revenue']['name'], 'and it stays, or the next save would make another metric')
        self.good('shared', WORKSPACE, send={'Revenue': 'metric_1'})
        self.assertIn('saved there', self.bad('metrics', WORKSPACE, '--taken', 'Revenue')['error'])
        self.good('queries', WORKSPACE)
        query, = self.file(self.good('queries', WORKSPACE, '--taken', 'Revenue by region'))
        self.assertEqual(('shop-revenue-by-region-2', 'Revenue by region'), (query['name'], query['display_name']))
        self.assertIn('Revenue by region', str(self.bad('queries', WORKSPACE, '--taken', 'Nonsense')))
        self.good('shared', WORKSPACE, '--queries', send={'Revenue by region': 'sql_query_1'})
        self.linked()
        self.assertIn('already', self.bad('queries', WORKSPACE)['error'])

    def test_the_links_use_the_ids_that_trident_gave(self):
        self.share()
        self.good('queries', WORKSPACE)
        self.assertIn('id', self.bad('shared', WORKSPACE, '--queries', send={'Revenue by region': 'metric_9'})['error'])
        reply = self.good('shared', WORKSPACE, '--queries', send={'Revenue by region': 'sql_query_7'})
        self.assertEqual([('sql_query_7', 'metric_1', 'uses_metric')], [(each['artifact_id'], each['subject_id'], each['rel_type']) for each in reply['links']])
        self.linked()
        self.assertIn('already', self.bad('queries', WORKSPACE)['error'])

    def test_a_query_with_an_email_address_stays_here(self):
        board = json.loads((self.state / 'dashboards/shop/dashboard.json').read_text(encoding='utf-8'))
        board['tiles'][1]['sql'] = board['tiles'][1]['sql'].replace('GROUP BY', "WHERE t.region <> 'rob@example.com'\nGROUP BY")
        self.place(board)
        self.share()
        self.assertIn('email', json.dumps(self.bad('queries', WORKSPACE)))

    # what the agent reads

    def test_a_long_list_of_names_is_counted_and_not_read_out(self):
        """Hundreds of names in three replies cost more than the rest of the conversation, and nobody reads them."""
        self.assertEqual(['a', 'b', 'c'], migrate.few(['a', 'b', 'c']))
        self.assertEqual(['1', '2', '3', '4', '5', 'and 169 more'], migrate.few([str(n) for n in range(1, 175)]))

    def test_what_a_shell_refuses_can_come_from_a_file(self):
        """Claude's own check stops a command that holds JSON with quotes and braces in it."""
        own = self.state / 'given.json'
        own.write_text('{"n5": {"meaning": "The place in the list."}}', encoding='utf-8')
        self.good('describe', send='')
        self.assertIn('The place in the list.', str(self.good('numbers', 'n5')))
        self.assertFalse(own.exists(), 'read once, and gone')
        self.assertIn('given.json', self.bad('describe', send='')['error'], 'and it says where to put it')
        own.write_text('{"n5": {"meaning": "Another."}}', encoding='utf-8')
        self.good('describe', send={'n5': {'meaning': 'From the command.'}})
        self.assertIn('From the command.', str(self.good('numbers', 'n5')))
        self.assertFalse(own.exists(), 'and then the file is settled too: it must not speak for a later command')

    # all of it in one go

    def test_metrics_and_their_queries_are_saved_together(self):
        self.ready('--filters', 'none')
        self.assertIn('metrics', self.bad('save', WORKSPACE)['error'], 'only after they saw what would be saved')
        self.good('metrics', WORKSPACE)
        uploads = self.good('save', WORKSPACE)['uploads']
        self.assertEqual([('metric', 2), ('sql_query', 1)], [(each['kind'], each['items']) for each in uploads])
        for each in uploads:
            self.assertEqual({'workspace_id', 'size_bytes', 'sha256', 'upload_token_sha256'}, set(each['request']))
            self.assertRegex(each['upload'], r'^atlan-upload-\w+$')
        reply = self.good('shared', WORKSPACE, '--all', send={'metrics': {'Revenue': 'metric_1', 'Orders': 'metric_2'}, 'queries': {'Revenue by region': 'sql_query_7'}})
        self.assertEqual([('sql_query_7', 'metric_1')], [(each['artifact_id'], each['subject_id']) for each in reply['links']])
        self.assertEqual([['metric_1', 'metric_2', 'sql_query_7']], reply['read'])
        codes = {there: finishing.fingerprint(item['definition']) for there, item in self.sent().items()}
        short = {there: code[:12] for there, code in codes.items()}
        self.assertEqual((['Orders'], ['Revenue by region']), tuple(self.good('readback', WORKSPACE, send={'codes': {**short, 'metric_2': 'ffffffffffff'}, 'released': False})[field] if field == 'not_linked' else
                         [each['name'] for each in self.good('readback', WORKSPACE, send={'codes': {**short, 'metric_2': 'ffffffffffff'}, 'released': False})[field]] for field in ('differs', 'not_linked')))
        done = self.good('readback', WORKSPACE, send={'linked': {'items': [{'index': 0, 'ok': True}]}, 'codes': short, 'released': True, 'not_released': ['metric_2']})
        self.assertEqual((3, [], ['Orders'], []), (len(done['as_sent']), done['not_linked'], done['not_released'], done['differs']))
        self.assertEqual(3, len(self.good('readback', WORKSPACE, send={'codes': codes, 'released': True})['as_sent']), 'the whole code is as good')
        self.assertEqual(3, len(self.good('readback', WORKSPACE, send={'codes': {there: code[:6] for there, code in codes.items()}, 'released': True})['not_read']), 'too short to prove anything')

    def test_a_metric_that_trident_refused_takes_no_link(self):
        self.ready('--filters', 'none')
        self.good('metrics', WORKSPACE)
        self.good('save', WORKSPACE)
        reply = self.good('shared', WORKSPACE, '--all', send={'metrics': {'Orders': 'metric_2'}, 'queries': {'Revenue by region': 'sql_query_7'}})
        self.assertEqual([], reply['links'])
        self.assertEqual(['Revenue'], self.good('metrics', WORKSPACE)['new'], 'it can be saved later')

    # reading back

    def replies(self, **change):
        sent = json.loads((self.state / 'dashboards/shop' / f'sent-{WORKSPACE}.json').read_text(encoding='utf-8'))
        return [{'artifact': {'id': there, 'name': item['name'], 'is_released': True, 'metadata': {'definition': {**item['definition'], 'depends_on': [], 'grain': None, **change}}}} for there, item in sent.items()]

    def sent(self):
        return json.loads((self.state / f'dashboards/shop/sent-{WORKSPACE}.json').read_text(encoding='utf-8'))

    def test_what_trident_holds_is_compared_field_by_field(self):
        self.share()
        reply = self.good('readback', WORKSPACE, send=self.replies())
        self.assertEqual((['Orders', 'Revenue'], [], [], []), (sorted(reply['as_sent']), reply['differs'], reply['not_read'], reply['not_released']))

    def test_a_changed_formula_is_named(self):
        self.share()
        reply = self.good('readback', WORKSPACE, send=self.replies(formula='SUM(t.amount) * 2')[:1])
        self.assertEqual([['formula']], [each['fields'] for each in reply['differs']])
        self.assertEqual(1, len(reply['not_read']))

    def test_what_was_read_back_comes_with_its_link(self):
        """The person opens it with one click. Without the company's name in the address nobody guesses one."""
        self.share()
        self.assertEqual([], self.good('readback', WORKSPACE, send=self.replies())['links'])
        reply = self.good('readback', WORKSPACE, '--company', 'acme', send=self.replies()[:1])
        link, = reply['links']
        self.assertEqual(reply['as_sent'], [link['name']])
        self.assertTrue(link['link'].startswith('https://app.atlan.com/acme/apps/metric?'), link)
        (self.project / '.atlan').mkdir()
        (self.project / '.atlan/share.json').write_text(json.dumps({'org': 'acme'}), encoding='utf-8')
        self.assertEqual(2, len(self.good('readback', WORKSPACE, send=self.replies())['links']))
        self.assertEqual([], [path.name for path in self.state.iterdir() if 'link' in path.name], 'nothing stays behind')

    def test_the_fingerprint_is_the_one_that_trident_makes(self):
        """Two definitions that Trident stored, with the fingerprint that it gave each."""
        for stored in json.loads((SCHEMAS / 'fingerprints.json').read_text(encoding='utf-8')):
            self.assertEqual(stored['definition_sha256'], finishing.fingerprint(stored['definition']))
        self.assertEqual(finishing.fingerprint({'a': 0.5, 'b': 100}), finishing.fingerprint({'b': 1e2, 'a': 0.50}))

    def small(self, **change):
        return [{'id': there, 'is_released': True, 'metadata': {'definition_sha256': finishing.fingerprint(item['definition'])}, **change} for there, item in self.sent().items()]

    def test_the_fingerprint_stands_for_everything(self):
        self.share()
        self.assertEqual(2, len(self.good('readback', WORKSPACE, send=self.small())['as_sent']))
        reply = self.good('readback', WORKSPACE, send=self.small(metadata={'definition_sha256': 'f' * 64}))
        self.assertEqual(([], 2), (reply['as_sent'], len(reply['differs'])))
        self.assertIn('whole', reply['next'], 'the whole definition says what differs')

    def test_one_field_says_nothing_about_the_others(self):
        """A saved query whose question came back, and whose SQL didn't, was counted as checked."""
        self.share()
        self.good('queries', WORKSPACE)
        self.good('shared', WORKSPACE, '--queries', send={'Revenue by region': 'sql_query_1'})
        for field in ('question', 'formula', 'dialect'):
            some = [{'id': there, 'is_released': True, 'metadata': {'definition': {field: item['definition'].get(field)}}} for there, item in self.sent().items()]
            reply = self.good('readback', WORKSPACE, send=some)
            self.assertEqual(([], 3), (reply['as_sent'], len(reply['not_read'])), field)

    def test_a_release_that_nobody_named_is_not_known(self):
        self.share()
        silent = [{key: value for key, value in each.items() if key != 'is_released'} for each in self.small()]
        reply = self.good('readback', WORKSPACE, send=silent)
        self.assertEqual((2, []), (len(reply['release_not_known']), reply['not_released']))

    def test_a_query_that_is_not_linked_yet_is_named_until_it_is(self):
        """The save went through, and then the linking failed. The next run said "They are there already"."""
        self.share()
        self.good('queries', WORKSPACE)
        links = self.good('shared', WORKSPACE, '--queries', send={'Revenue by region': 'sql_query_1'})['links']
        self.assertEqual(['Revenue by region'], self.good('readback', WORKSPACE, send=self.small())['not_linked'])
        again = self.good('queries', WORKSPACE)
        self.assertEqual((links, []), (again['links'], again['items']))
        self.linked()
        self.assertEqual([], self.good('readback', WORKSPACE, send=self.small())['not_linked'])
        self.assertIn('already', self.bad('queries', WORKSPACE)['error'])

    def test_a_chart_that_changed_is_sent_again(self):
        self.share()
        self.good('queries', WORKSPACE)
        self.good('shared', WORKSPACE, '--queries', send={'Revenue by region': 'sql_query_1'})
        self.linked()
        path = self.state / 'dashboards/shop/dashboard.json'
        board = json.loads(path.read_text(encoding='utf-8'))
        board['tiles'][1]['sql'] = board['tiles'][1]['sql'].replace('SUM(t.amount)', 'SUM(t.amount * 2)')
        path.write_text(json.dumps(board), encoding='utf-8')
        item, = self.file(self.good('queries', WORKSPACE))
        self.assertIn('t.amount * 2', item['definition']['sql'])
        self.assertEqual('bi-migration/shop/query/shop-revenue-by-region', item['source_id'], 'the same one, in a newer version')
        self.good('shared', WORKSPACE, '--queries', send={'Revenue by region': 'sql_query_1'})
        self.assertEqual(3, len(self.sent()))

    def test_what_will_happen_is_said_before_the_yes(self):
        """New ones, changed ones with what changes, what stays here and why, and the queries that go along."""
        self.ready('--filters', 'none')
        reply = self.good('metrics', WORKSPACE)
        self.assertEqual((['Orders', 'Revenue'], [], ['Revenue by region'], ['Orders']), (sorted(reply['new']), reply['changes'], reply['queries'], reply['not_compared']))
        self.good('shared', WORKSPACE, send={'Revenue': 'metric_1', 'Orders': 'metric_2'})
        self.good('describe', send={'n2': {'meaning': 'All orders, returned ones too.'}})
        self.good('keep')
        reply = self.good('metrics', WORKSPACE)
        self.assertEqual(([], [{'name': 'Orders', 'what': ['description']}]), (reply['new'], reply['changes']))
        self.assertIn('Nothing is sent yet', reply['next'])

    # the rules in the project

    def rule(self, name):
        return next(each for each in json.loads((self.state / 'definitions.json').read_text(encoding='utf-8'))['definitions'] if each['name'] == name)

    def test_a_rule_says_itself_whether_it_was_compared(self):
        """Another AI tool reads only this file."""
        self.ready()
        self.assertEqual('Never compared with Power BI.', self.rule('Revenue')['checked'])
        self.good('compare', send={'n1': 260})
        self.assertIn('whether a filter was on', self.rule('Revenue')['checked'])
        self.good('compare', '--filters', 'none', send={'n1': 260})
        self.assertRegex(self.rule('Revenue')['checked'], r'^Compared with Power BI on \d+ \w+ \d{4}: the same in total, not compared by region\. Nobody said when the dashboard was refreshed last\.$')
        self.good('compare', '--filters', 'none', send={'n1': 999})
        self.assertIn('Differs from Power BI', self.rule('Revenue')['checked'])

    def test_the_file_for_reading_back_is_gone_afterwards(self):
        self.share()
        file, other = self.state / 'readback.json', self.folder / 'mine.json'
        for path in (file, other):
            path.write_text(json.dumps(self.replies()), encoding='utf-8')
            self.assertEqual(2, len(self.good('readback', WORKSPACE, path)['as_sent']))
        self.assertEqual((False, True), (file.exists(), other.exists()))
        file.write_text(json.dumps(self.replies()), encoding='utf-8')
        self.assertEqual(2, len(self.good('readback', WORKSPACE, send='')['as_sent']), 'it finds the file in its own place')
        self.assertFalse(file.exists())

    def test_one_that_is_not_released_is_named(self):
        self.share()
        there = self.replies()
        there[0]['artifact']['is_released'] = False
        self.assertEqual(1, len(self.good('readback', WORKSPACE, send=there)['not_released']))

    # jobs of the plugin that came before

    def test_an_earlier_job_is_found_with_its_original_file(self):
        original = self.folder / 'Sales.pbit'
        original.write_text('x', encoding='utf-8')
        for name, source in (('sales', original), ('gone', self.folder / 'no.pbix')):
            engine = self.state / name / 'engine'
            engine.mkdir(parents=True)
            (engine / 'bi_facts.json').write_text(json.dumps({'source_file': str(source), 'model_name': name.title()}), encoding='utf-8')
        self.assertEqual([{'folder': 'gone', 'dashboard': 'Gone'}, {'folder': 'sales', 'dashboard': 'Sales', 'original': str(original)}], self.good('list')['earlier_jobs'])


if __name__ == '__main__':
    unittest.main()
