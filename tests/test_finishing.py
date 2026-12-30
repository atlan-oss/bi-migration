"""The end of a move: a draft that never ran, metrics that say whether they were compared, saved queries with their links, a full reading back,
and jobs of the plugin that came before."""
import json
from pathlib import Path
import unittest

from test_migrate import Case, number, shop, tile
import finishing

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
