"""The migration page as a person opens it, live and from the saved file."""
import http.client
import json
import re
import subprocess
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from test_migrate import Case, shop
import migrate
import page
import page_server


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
    def test_half_a_unit_is_rounded_as_the_dashboard_rounds_it(self):
        """Power BI and Tableau show 7646.5 as 7,647, and 0.125 as 12.5% or 13%. Rounding to the even digit would look like a difference."""
        for value, pattern, text in ((7646.5, '£#,##0', '£7,647'), ('2.5', '0', '3'), (-2.5, '0', '-3'), (0.125, '0%', '13%'), (1.005, '0.00', '1.01'),
                                     (1500, '#,##0,', '2'), (118681, '£#,##0', '£118,681')):
            self.assertEqual(text, page.formatted(value, pattern), (value, pattern))

    def test_a_number_that_power_bi_returned_looks_like_the_dashboards(self):
        report = shop()
        report['numbers'][0]['format'] = 'c"$"#,##0.00'
        self.place(report)
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send='[id]\t[parts]\t[total]\t[low]\t[high]\nn1\t1\t260\t\t\n')
        shown = {row['id']: row for row in content(Path(self.good('page', '--file')['file']).read_text(encoding='utf-8'))['numbers']}['n1']
        self.assertEqual(('$260.00', '$260.00'), (shown['ours'], shown['dashboard']))

    def test_kept_file_shows_the_checks_and_treats_dashboard_text_as_text(self):
        report = shop()
        hostile = '</script><b title="sample">&'
        report['numbers'][0].update(name=hostile, meaning="Counts " + hostile, formula="SUM " + hostile,
                                    format='c"$"#,##0.00')
        report['lists'] = [{'id': 'l1', 'page': 'Orders', 'title': 'Order list', 'by': ['region'],
                            'sql': 'SELECT region FROM shop.orders'}]
        self.place(report)
        self.good('check', '--database', self.database())
        self.good('compare', '--filters', 'none', send={'n1': '$260.00', 'n2': 280})
        kept = self.good('keep')
        path = Path(kept['list']).with_suffix('.html')
        self.assertTrue(path.is_file(), 'keep must write the HTML beside the Markdown')
        html = path.read_text(encoding='utf-8')
        self.assertNotIn(hostile, html)
        data = content(html)
        self.assertEqual('Kept', data['step'])
        self.assertEqual(['Differs', "Didn't move", "Didn't move", 'Not compared', 'Matches'],
                         [r['state'] for r in data['numbers']])
        first = data['numbers'][-1]
        self.assertEqual((hostile, "Counts " + hostile, "SUM " + hostile, '$260.00', '$260.00'),
                         tuple(first[k] for k in ('name', 'meaning', 'formula', 'ours', 'dashboard')))
        self.assertIn('total only', first['verdict'])
        self.assertIn('North', str(first['charts']))
        self.assertEqual('Order list', data['lists'][0]['title'])
        self.assertEqual('4', str(data['lists'][0]['rows']))
        self.assertIn('7.1%', data['numbers'][0]['difference'])
        self.assertIn('region', first['remaining'])
        self.assertTrue(all(r['help'] for r in data['numbers'] if r['state'] == "Didn't move"))
        self.assertEqual(data, content(Path(self.good('page', '--file')['file']).read_text(encoding='utf-8')))

    def test_saved_rows_use_dashboard_order_within_each_verdict(self):
        report = shop()
        first, second, third, _, refused, waiting = report['numbers']
        first.update(value=100, agrees=True, compared={'total': True})
        second.update(value=100, agrees=True, compared={'total': True}, open_charts=['t2'])
        third.update(value=100, seen=120, agrees=False, compared={'total': False})
        report['numbers'] = [first, second, waiting, refused, third, dict(waiting, id='n7'), dict(third, id='n8')]
        self.place(report)
        data = content(Path(self.good('page', '--file')['file']).read_text(encoding='utf-8'))
        self.assertEqual([row['id'] for row in data['numbers']], ['n3', 'n8', 'n5', 'n6', 'n7', 'n2', 'n1'])

    def test_the_page_starts_without_asking_the_network_for_this_computers_name(self):
        """Behind some VPNs that question takes many seconds, and nobody waits that long for the page."""
        with patch('socket.getfqdn', side_effect=AssertionError('asked for the name')), \
                page_server.Server(('127.0.0.1', 0), page_server.Handler) as server:
            self.assertEqual(('127.0.0.1', server.socket.getsockname()[1]), (server.server_name, server.server_port))

    def test_live_and_saved_pages_follow_the_selected_dashboard_through_a_reread(self):
        self.place()
        self.place({**shop(), 'dashboard': 'Second'}, 'second')
        self.bad('page')
        start = subprocess.Popen

        def stop(child):
            (self.state / '.page-address').unlink(missing_ok=True)
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

        def track(*args, **kwargs):
            child = start(*args, **kwargs)
            self.addCleanup(stop, child)
            return child

        options = migrate.parse(['page', '--dashboard', 'shop'])
        with patch.object(page_server.subprocess, 'Popen', side_effect=track):
            first = options.run(self.project, options)['url']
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
        self.assertEqual('SUM([other])', next(row['formula'] for row in refreshed['numbers'] if row['id'] == 'n1'))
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
        rows = {r["id"]: r for r in content(Path(saved["file"]).read_text(encoding='utf-8'))["numbers"]}
        a, b = rows["n1"], rows["n2"]
        self.assertEqual(("23.9%", "Same at the precision shown"), (a["ours"], a["difference"]))
        self.assertEqual(("By region", "", ""), (b["ours"], b["dashboard"], b["difference"]))

    def test_saved_review_explains_refusals_and_keeps_sql_for_copying(self):
        examples = [
            ("a FIXED LOD computes at a grain this statement does not have", "group"),
            ("the run names no viewer", "viewer"),
            ("an analytics extension computes it outside the warehouse", "outside"),
            ("pass-through SQL the author wrote in the calc", "custom SQL"),
            ("changes a relationship's filter direction", "tables"),
            ("time intelligence needs a date table", "dates"),
            ("PREVIOUS_VALUE is a table calculation", "chart"),
            ("it reads a wider context than the row's", "filters"),
            ("fixed-decimal division: no exact result", "precision"),
            ("is neither a source column nor a calc", "column"),
            ("the compiled expression is too large to run", "large"),
            ("no rule for DAX function EXAMPLE", "function"),
            ("an unfamiliar refusal", "exact translation"),
        ]
        report = shop()
        seed = report["numbers"][4]
        sql = " UNION ALL ".join(["SELECT ' FROM here' FROM orders"] * 8)
        report["numbers"] = [dict(seed, id=str(i), name=str(i), why=why)
                             for i, (why, _) in enumerate(examples)] + [dict(report["numbers"][0], sql=sql)]
        self.place(report)
        rows = content(Path(self.good("page", "--file")["file"]).read_text(encoding='utf-8'))["numbers"]
        for row, (why, plain) in zip(rows, examples):
            with self.subTest(why=why):
                self.assertIn(plain, row["help"])
                self.assertEqual(why, row["why"])
        self.assertFalse(rows[-1]["date"])
        self.assertEqual(sql, rows[-1]["sql"])
        display = "".join(token for token, _ in rows[-1]["sql_display"])
        self.assertGreater(len(display.splitlines()), 12)
        self.assertEqual(8, display.count("' FROM here'"))

    def test_saved_page_shows_the_engines_refusal_once(self):
        refusals = [
            "Sales is loaded in several parts and only one could be read.",
            "This formula needs a true/false value inside the query, and SQL Server has no true/false value.",
            "The model does not say whether Calendar is marked as a date table on Date.",
        ]
        report = shop()
        report['numbers'] = [dict(report['numbers'][4], id=f'n{index}', why=reason)
                             for index, reason in enumerate(refusals, 1)]
        report['tiles'] = []
        self.place(report)
        rows = content(Path(self.good('page', '--file')['file']).read_text(encoding='utf-8'))['numbers']
        self.assertEqual([(reason, '') for reason in refusals], [(row['help'], row['why']) for row in rows])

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
        self.assertEqual("Paid orders only.", next(row["meaning"] for row in data["numbers"] if row["id"] == "n1"))

    def test_the_file_stays_available_when_the_server_cannot_start(self):
        self.place()
        with patch("page_server.address", return_value=None):
            options = migrate.parse(["page"])
            reply = options.run(self.project, options)
        self.assertTrue(Path(reply["file"]).is_file())
        self.assertIn("SQL", reply["notice"])
