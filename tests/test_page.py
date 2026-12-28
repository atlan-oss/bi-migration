"""The migration page as a person opens it, live and from the saved file."""
import http.client
import json
import re
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from test_migrate import Case, shop
import migrate


def content(html):
    return json.loads(re.search(r'<script type="application/json" id="report">(.*?)</script>', html, re.S)[1])


def get(address, path=None, host=None):
    url = urlsplit(address)
    conn = http.client.HTTPConnection(url.hostname, url.port, timeout=4)
    try:
        conn.request("GET", path or url.path, headers={"Host": host or url.netloc})
        response = conn.getresponse()
        return response.status, response.read().decode(), response.getheader("Content-Security-Policy")
    finally:
        conn.close()


class PageTest(Case):
    def test_kept_file_shows_the_checks_and_treats_dashboard_text_as_text(self):
        report = shop()
        hostile = '</script><b title="sample">&'
        report['numbers'][0].update(name=hostile, meaning="Counts " + hostile, formula="SUM " + hostile,
                                    format='c"$"#,##0.00')
        report['lists'] = [{'id': 'l1', 'page': 'Orders', 'title': 'Order list', 'by': ['region'],
                            'sql': 'SELECT region FROM shop.orders'}]
        self.place(report)
        self.good('check', '--database', self.database())
        self.good('compare', send={'n1': '$260.00', 'n2': 280})
        kept = self.good('keep')
        path = Path(kept['list']).with_suffix('.html')
        self.assertTrue(path.is_file(), 'keep must write the HTML beside the Markdown')
        html = path.read_text(encoding='utf-8')
        self.assertNotIn(hostile, html)
        data = content(html)
        self.assertEqual('Kept', data['step'])
        self.assertEqual(['Matches', 'Differs', "Didn't move", "Didn't move", 'Not compared'],
                         [r['state'] for r in data['numbers']])
        first = data['numbers'][0]
        self.assertEqual((hostile, "Counts " + hostile, "SUM " + hostile, '$260.00', '$260.00'),
                         tuple(first[k] for k in ('name', 'meaning', 'formula', 'ours', 'dashboard')))
        self.assertIn('total only', first['verdict'])
        self.assertIn('North', str(first['charts']))
        self.assertEqual('Order list', data['lists'][0]['title'])
        self.assertEqual('4', str(data['lists'][0]['rows']))
        self.assertIn('20', data['numbers'][1]['difference'])
        self.assertTrue(all(r['help'] for r in data['numbers'] if r['state'] == "Didn't move"))
        self.assertEqual(data, content(Path(self.good('page', '--file')['file']).read_text(encoding='utf-8')))

    def test_live_and_saved_pages_follow_the_selected_dashboard_through_a_reread(self):
        self.place()
        self.place({**shop(), 'dashboard': 'Second'}, 'second')
        self.bad('page')
        first = self.good('page', '--dashboard', 'shop')['url']
        second = self.good('page', '--dashboard', 'second')['url']
        self.assertEqual(urlsplit(first).port, urlsplit(second).port)
        self.assertTrue(first == self.good('page', '--dashboard', 'shop')['url'])
        status, live, policy = get(first)
        self.assertEqual(200, status)
        self.assertIn("default-src 'none'", policy)
        self.assertNotIn("'unsafe-inline'", policy)
        self.assertEqual(421, get(first, host='example.invalid')[0])
        self.assertEqual(404, get(first, path='/incorrect/shop/')[0])
        self.assertEqual('Second', content(get(second)[1])['name'])
        report = shop()
        report['numbers'][0]['formula'] = 'SUM([other])'
        source = self.folder / 'shop.pbip'
        source.touch()
        options = migrate.parse(['read', str(source), '--dashboard', 'shop'])
        with patch.object(migrate.runtime, 'translate', return_value=report):
            options.run(self.project, options)
        refreshed = content(get(first)[1])
        self.assertEqual('Read', refreshed['step'])
        self.assertEqual('SUM([other])', refreshed['numbers'][0]['formula'])
        self.assertNotEqual(content(live), refreshed)
        saved = self.good('page', '--file', '--dashboard', 'shop')
        self.assertIn('SQL', saved['notice'])
        html = Path(saved['file']).read_text(encoding='utf-8')
        self.assertEqual(refreshed, content(html))
        self.assertFalse(urlsplit(first).path in html)

    def test_rounding_and_a_chart_only_number_do_not_create_false_totals(self):
        dashboard = shop()
        first, second = dashboard["numbers"][:2]
        first.update(format="p0.0%", value=0.2392857, seen="23.9%", agrees=True, compared={"total": True})
        second.update(by=["region"], tile="t2", value=240, seen=240)
        self.place(dashboard)
        saved = self.good("page", "--file")
        a, b = content(Path(saved["file"]).read_text(encoding="utf-8"))["numbers"][:2]
        self.assertEqual(("23.9%", "Same at the precision shown"), (a["ours"], a["difference"]))
        self.assertEqual(("By region", "", ""), (b["ours"], b["dashboard"], b["difference"]))

    def test_export_reads_and_writes_only_the_project_dashboard(self):
        self.place()
        actual = self.state / "dashboards/shop"
        elsewhere = self.folder / "other-dashboard"
        actual.rename(elsewhere)
        actual.symlink_to(elsewhere, target_is_directory=True)
        self.assertFalse(self.run_it("page", "--file")["ok"])
        self.assertFalse((elsewhere / "what-moved.html").exists())

    def test_new_meaning_appears_before_keeping_again(self):
        self.place()
        self.good("check", "--database", self.database())
        self.good("keep")
        self.good("describe", send={"n1": {"meaning": "Paid orders only."}})
        saved = self.good("page", "--file")
        data = content(Path(saved["file"]).read_text(encoding="utf-8"))
        self.assertEqual("Paid orders only.", data["numbers"][0]["meaning"])

    def test_the_file_stays_available_when_the_server_cannot_start(self):
        self.place()
        with patch("page_server.address", return_value=None):
            options = migrate.parse(["page"])
            reply = options.run(self.project, options)
        self.assertTrue(Path(reply["file"]).is_file())
        self.assertIn("SQL", reply["notice"])
