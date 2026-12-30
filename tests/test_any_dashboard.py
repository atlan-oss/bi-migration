"""A dashboard of any tool, given tile by tile: its own queries, or a screenshot and SQL written for it. What must never happen is that such a
number looks compared and isn't."""
import json
import shutil
import unittest
from contextlib import closing
from html import unescape
from pathlib import Path
import sqlite3

from test_migrate import Case, shop
import by_hand


def tiles(*more, revenue="260", **about):
    return {"dashboard": "Shop floor", "tool": "Metabase", "from": "a screenshot of 28 December", "dialect": "sqlite", "filters": "none", "queries": "written", "tiles": [
        {"page": "Today", "title": "Revenue", "visual": "card", "format": "$#,##0", "shows": revenue, "meaning": "All money.", "sql": "SELECT SUM(o.amount) AS v FROM shop.orders o"},
        {"page": "Today", "title": "Revenue by region", "number": "Revenue", "visual": "bar", "by": {"Region": "text"},
         "sql": "SELECT o.region AS region, SUM(o.amount) AS v FROM shop.orders o GROUP BY o.region"}, *more], **about}


class AnyDashboard(Case):
    def begin(self, **given):
        return self.good("begin", send=tiles(**given) if "tiles" not in given else {**tiles(), **given})

    def numbers(self):
        return {each["name"]: each for each in self.good("numbers")["numbers"]}

    def test_from_the_tiles_to_kept_rules_and_a_page(self):
        begun = self.begin()
        self.assertEqual(("Metabase", 1, 1, [{"page": "Today", "tiles": 2, "translated": 2}]), (begun["tool"], begun["numbers"], begun["translated"], begun["pages"]))
        done = self.good("check", "--database", self.database())
        self.assertEqual({"right in total": 1}, done["counts"], "the number they saw is compared as soon as it has run")
        page = self.good("rebuild", "--database", self.folder / "data.sqlite")
        self.assertEqual((1, 1), (page["tiles"], page["charts"]))
        html = (self.project / "shop-floor-dashboard.html").read_text(encoding="utf-8")
        for words in ("Rule not confirmed", "Some rules were worked out from a picture. They can give another number when new data comes in.", "$260", "South"):
            self.assertIn(words, html)
        self.good("compare", "--filters", "none", "--tile", "t2", "--database", self.folder / "data.sqlite", send="Region,Revenue\nNorth,150\nSouth,110\n")
        self.good("describe", send={"n1": {"confirmed": True}})
        kept = self.good("keep")
        self.assertEqual(["Revenue"], kept["moved"])
        rule, = json.loads((self.state / "definitions.json").read_text(encoding="utf-8"))["definitions"]
        self.assertEqual("Metabase dashboard Shop floor, Today: Revenue", rule["came_from"])
        self.assertIn("moved from Metabase", (self.state / "dashboards/shop-floor/what-moved.md").read_text(encoding="utf-8"))
        self.assertIn("Metabase", self.good("page", "--file")["file"] and (self.state / "dashboards/shop-floor/what-moved.html").read_text(encoding="utf-8"))

    def test_sql_has_to_say_where_it_came_from(self):
        given = tiles()
        del given["queries"]
        for payload in (given, {**given, "queries": "unknown"}):
            with self.subTest(payload=payload.get("queries")):
                self.assertRegex(self.bad("begin", send=payload)["error"], r'its own.*export.*written.*picture')
        self.good("begin", send={**given, "tiles": [{"title": "Revenue"}]})

    def test_its_own_sql_is_kept_without_comparison(self):
        given = tiles(queries="its own")
        given["from"] = "a Metabase export"
        del given["tiles"][0]["shows"]
        self.good("begin", send=given)
        database = self.database()
        self.good("check", "--database", database)
        kept = self.good("keep")
        self.assertEqual(["Revenue"], kept["kept_but_not_compared"])
        self.assertTrue(kept["offer_to_share"])
        self.assertEqual("Never compared with Metabase.", self.rules()["Revenue"]["checked"])
        page = unescape(Path(self.good("rebuild", "--database", database)["file"]).read_text(encoding="utf-8"))
        self.assertIn("<footer>The formulas are the ones from Metabase.", page)
        self.assertNotIn("worked out from a picture", page)

    def test_a_matching_rule_from_a_picture_needs_confirmation_again_after_write(self):
        self.begin()
        database = self.database()
        self.good("check", "--database", database)
        why = "Revenue: The number fits, but it was worked out from a picture and nobody has confirmed the rule. A number can fit by chance."
        for args in ((), ("--also", "n1")):
            self.assertEqual([why], self.good("keep", *args)["not_kept"])
            self.assertEqual({}, self.rules())
        self.good("describe", send={"n1": {"confirmed": True}})
        self.assertEqual(["Revenue"], self.good("keep")["moved"])
        self.begin()
        self.assertEqual(["Revenue"], self.good("keep")["moved"])
        self.good("write", "n1", send={"sql": "SELECT SUM(o.amount) + COUNT(*) - 4 AS v FROM shop.orders o"})
        self.good("check", "--database", database)
        self.assertEqual([why], self.good("keep")["not_kept"])
        self.assertEqual({}, self.rules())
        with closing(sqlite3.connect(database)) as con:
            con.execute("INSERT INTO orders (region, amount) VALUES ('South', 10)")
            con.commit()
        self.good("check", "--fresh", "--database", database)
        self.assertEqual({"differs": 1}, self.good("compare", "--filters", "none", send={"n1": "270"})["counts"])

    def test_a_number_nobody_compared_is_never_kept_as_moved(self):
        self.good("begin", send={**tiles(), "tiles": [{key: value for key, value in each.items() if key != "shows"} for each in tiles()["tiles"]]})
        self.assertEqual({"not compared": 1}, self.good("check", "--database", self.database())["counts"])
        kept = self.good("keep")
        self.assertNotIn("moved", kept)
        self.assertNotIn("kept_but_not_compared", kept)
        self.assertEqual(["Revenue: not compared with the dashboard yet, so it is no rule"], kept["not_kept"])
        self.assertIn("written by hand, and not compared", (self.state / "dashboards/shop-floor/what-moved.md").read_text(encoding="utf-8"))

    def test_a_number_that_differs_is_not_kept(self):
        self.begin(revenue="$259")
        done = self.good("check", "--database", self.database())
        self.assertEqual({"differs": 1}, done["counts"])
        self.assertIn("260 on the data, and 259 on the dashboard", done["differs"][0]["how"].replace("$", ""))
        kept = self.good("keep")
        self.assertNotIn("moved", kept)
        self.assertEqual(["Revenue: it differs from the dashboard"], kept["not_kept"])

    def test_a_rounded_number_proves_nothing(self):
        """0.3K fits everything from 250 to 350."""
        database = self.database()
        for seen in ("0.3K", "$0.26K"):
            with self.subTest(seen):
                self.begin(revenue=seen)
                done = self.good("check", "--database", database, "--fresh")
                self.assertEqual({"not compared": 1}, done["counts"])
                self.assertIn("rounded", done["could_not_compare"][0])
        self.assertIn("rounded", self.good("compare", "--filters", "none", send={"Revenue": "0.3K"})["could_not_compare"][0])
        self.assertEqual({"right in total": 1}, self.good("compare", "--filters", "none", send={"Revenue": "260"})["counts"])
        self.assertEqual({"differs": 1}, self.good("compare", "--filters", "none", send={"Revenue": "0.9K"})["counts"], "a rounded number can still show that it is wrong")

    def test_a_rounded_number_that_fits_still_waits_for_comparison(self):
        database = self.database()
        self.begin(revenue="0.26K")
        self.good("check", "--database", database)
        page = self.good("rebuild", "--database", database)
        html = (self.project / "shop-floor-dashboard.html").read_text(encoding="utf-8")
        self.assertNotIn("Fits the 0.26K", html)
        self.assertIn("Revenue", page["still_to_compare"]["tiles"], "it still waits for the exact number")
        self.database("UPDATE orders SET amount = amount * 3")
        self.good("check", "--fresh", "--database", database)
        self.good("rebuild", "--database", database)
        self.assertNotIn("Fits the 0.26K", (self.project / "shop-floor-dashboard.html").read_text(encoding="utf-8"), "newer data may not fit any more")

    def test_how_many_digits_are_enough(self):
        database = self.database("CREATE TABLE orders (region TEXT, amount REAL); INSERT INTO orders VALUES ('N', 174201.4);")
        for seen, state in (("£174K", "not compared"), ("0.17M", "not compared"), ("174.2K", "right in total"), ("£174,201", "right in total"), ("174201.40", "right in total")):
            with self.subTest(seen):
                self.begin(revenue=seen)
                self.assertEqual({state: 1}, self.good("check", "--database", database, "--fresh")["counts"])

    def test_new_sql_is_compared_with_the_same_number(self):
        self.begin(revenue="$180")
        database = self.database()
        self.assertEqual({"differs": 1}, self.good("check", "--database", database)["counts"])
        self.good("write", "n1", send={"sql": "SELECT SUM(o.amount) AS v FROM shop.orders o WHERE o.status = 'paid'"})
        self.assertEqual({"right in total": 1}, self.good("check", "--database", database)["counts"])
        self.good("write", "n1", send={"sql": "SELECT SUM(o.amount) + 1 AS v FROM shop.orders o WHERE o.status = 'paid'"})
        self.assertEqual({"differs": 1}, self.good("check", "--database", database)["counts"])

    def test_what_our_own_check_returned_is_not_the_dashboards_number(self):
        self.good("begin", send={**tiles(), "tiles": tiles()["tiles"][1:]})
        self.good("check", "--database", self.database())
        said = self.bad("compare", send=[{"id": "t1.n1", "parts": 2, "total": 260, "low": 110, "high": 150}])
        self.assertIn("as they stand on the dashboard", said["error"])

    def test_a_number_without_sql_waits_for_it(self):
        begun = self.good("begin", send={**tiles(), "tiles": [{"title": "Paid orders", "shows": "3"}]})
        self.assertEqual("Paid orders", begun["not_translated"][0]["name"])
        self.good("write", "n1", send={"sql": "SELECT COUNT(*) AS v FROM shop.orders o WHERE o.status = 'paid'"})
        self.assertEqual({"right": 1}, self.good("check", "--database", self.database())["counts"])

    def test_two_numbers_in_one_chart(self):
        by = {"page": "Today", "title": "By region", "by": {"Region": "text"}}
        self.good("begin", send={**tiles(), "tiles": [
            {**by, "number": "Revenue", "sql": "SELECT o.region AS region, SUM(o.amount) AS v FROM shop.orders o GROUP BY o.region"},
            {**by, "number": "Orders", "sql": "SELECT o.region AS region, COUNT(*) AS v FROM shop.orders o GROUP BY o.region"}]})
        self.good("check", "--database", self.database())
        done = self.good("compare", "--filters", "none", "--tile", "t1", "--database", self.folder / "data.sqlite", send="Region,Revenue,Orders\nNorth,150,2\nSouth,110,2\n")
        self.assertEqual({"right": 2}, done["counts"])

    def test_the_same_dashboard_again_keeps_what_is_the_same(self):
        self.begin()
        self.good("check", "--database", self.database())
        again = self.good("begin", send=tiles({"title": "Orders", "sql": "SELECT COUNT(*) AS v FROM shop.orders o"}))
        self.assertEqual({"new": ["Orders"]}, again["since_last_time"])
        self.assertEqual({"right in total": 1, "not compared": 1}, self.good("check", "--database", self.folder / "data.sqlite")["counts"])
        changed = tiles()
        changed["tiles"][0]["sql"] += " WHERE o.status = 'paid'"
        self.assertEqual(["Revenue"], self.good("begin", send=changed)["since_last_time"]["translated_anew"])
        self.assertEqual("not run", self.numbers()["Revenue"]["is"])

    def test_it_never_takes_the_place_of_a_dashboard_that_was_read(self):
        self.place({**shop(), "dashboard": "Shop floor"}, "shop-floor")
        before = (self.state / "dashboards/shop-floor/dashboard.json").read_bytes()
        self.assertIn("Power BI", self.bad("begin", send=tiles())["error"])
        self.assertEqual(before, (self.state / "dashboards/shop-floor/dashboard.json").read_bytes())

    def test_what_is_refused(self):
        good = tiles()["tiles"][0]
        for wrong, word in (({"tiles": []}, "tiles"), ({"tool": ""}, "tool"), ({"tool": "x" * 60}, "tool"), ({"from": None}, "from"), ({"dialect": None}, "dialect"), ({"checked": True}, "checked"),
                            ({"tiles": [{**good, "title": ""}]}, "title"), ({"tiles": [{**good, "agrees": True}]}, "agrees"), ({"tiles": [{**good, "sql": "DELETE FROM orders"}]}, "only reads"),
                            ({"tiles": [{**good, "sql": "SELECT SUM(o.amount) FROM shop.orders o"}]}, "AS v"), ({"tiles": [{**good, "by": ["Region"]}]}, "by"),
                            ({"tiles": [{**good, "by": {"Region": "colour"}}]}, "by"), ({"tiles": [{**good, "shows": 260}]}, "shows"), ({"tiles": [{**good, "by": {"Region": "text"}}]}, "compare --tile"),
                            ({"tiles": [good, {**good, "title": "Again", "number": "Revenue", "sql": "SELECT 1 AS v FROM shop.orders o"}]}, "Revenue")):
            with self.subTest(wrong=str(wrong)[:90]):
                self.assertIn(word, self.bad("begin", send={**tiles(), **wrong})["error"])
        self.assertFalse((self.state / "dashboards").exists() and any((self.state / "dashboards").iterdir()))

    def test_nobody_has_to_know_the_tool(self):
        given = tiles()
        for word in ("unknown", "Unknown (a screenshot)", "screenshot", "picture", "N/A"):
            self.assertEqual("the dashboard", self.good("begin", send={**given, "tool": word})["tool"], word)
        self.assertEqual("Picturesque BI", self.good("begin", "--dashboard", "other", send={**given, "tool": "Picturesque BI"})["tool"])
        shutil.rmtree(self.state / "dashboards")
        del given["tool"]
        self.good("begin", send=given)
        self.good("check", "--database", self.database())
        self.good("describe", send={"n1": {"confirmed": True}})
        self.good("keep")
        self.good("rebuild", "--database", self.folder / "data.sqlite")
        self.assertIn("1 of these 2 numbers and charts were compared with the dashboard and are the same.", (self.project / "shop-floor-dashboard.html").read_text(encoding="utf-8"))
        rule, = json.loads((self.state / "definitions.json").read_text(encoding="utf-8"))["definitions"]
        self.assertEqual("Dashboard Shop floor, Today: Revenue", rule["came_from"])

    def test_power_bis_query_is_not_for_it(self):
        self.begin()
        self.assertIn("Metabase", self.bad("dashboard")["error"])

    def test_an_export_with_rounded_numbers_proves_nothing_either(self):
        self.begin()
        database = self.database()
        self.good("check", "--database", database)
        done = self.good("compare", "--filters", "none", "--tile", "t2", "--database", database, send="Region,Revenue\nNorth,0.2K\nSouth,0.1K\n")
        self.assertIn("rounded", done["could_not_compare"][0])
        self.assertEqual({"right in total": 1}, done["counts"])

    def test_a_rank_or_a_top_ten_stays_with_its_chart(self):
        for sql in ("SELECT o.region AS region, RANK() OVER (ORDER BY SUM(o.amount)) AS v FROM shop.orders o GROUP BY o.region",):
            self.good("begin", send={**tiles(), "tiles": [{"title": "Rank", "by": {"Region": "text"}, "sql": sql}]})
            done = self.good("check", "--database", self.database())
            self.assertEqual({"not compared": 1}, done["counts"])
            self.assertEqual(["Region"], self.numbers()["Rank"]["by"])

    def test_a_format_has_to_give_the_number_again(self):
        """£#,##0K writes 174201 as £174,201K, which is a thousand times too much. The K is only a letter there."""
        for pattern, value, seen, fits in (
                ("£#,##0K", 174201, None, False), ("£#,##0K", 174201, "£174K", False), ("£#,##0,K", 174201, "£174K", True), ("£0,K", "174201.0", None, True),
                ("$0.0M", 1204310, "$1.2M", False), ("$0.0,,M", 1204310, "$1.2M", True), ("#,##0 Tsd.", 174201, None, False), ('£#,##0"K"', 174201, None, False), ("#,##0 lakh", 174201, "174 lakh", False),
                ("0%", 34.1, None, False), ("0%", 34.1, "34.1%", False), ("0%", 0.341, None, True), ("0.0%", 0.341, "34.1%", True), ("0%", 34.1, "3410%", True), ('0.0"%"', 34.1, "34.1%", True),
                ('0.0"%"', 0.341, "34.1%", False), ("£#,##0", 174201.4, "£174K", True), ("#,##0", 744, None, True), ("#,##0 days", 12, "12 days", True), ("#,##0 days", 12, None, False),
                ("CHF #,##0", 1200, None, True), ("#,##0.00", -12.345, None, True), ("#,##0", 0, None, True), (None, 5, None, True), ("0%", None, None, True)):
            with self.subTest(pattern, value=value, seen=seen):
                self.assertEqual(fits, by_hand.fits(value, pattern, seen))

    def test_a_wrong_format_shows_nowhere(self):
        database = self.database("CREATE TABLE orders (region TEXT, amount REAL); INSERT INTO orders VALUES ('North', 150000), ('South', 24201);")
        given = tiles(revenue="£174K")
        given["tiles"][0]["format"] = "£#,##0K"
        self.good("begin", send=given)
        done = self.good("check", "--database", database)
        self.assertEqual(["Revenue: £#,##0K would show 174,201 as £174,201K. It shows the plain number now."], done["formats_left_out"])
        self.assertEqual({"not compared": 1}, done["counts"])
        self.good("rebuild", "--database", database)
        self.good("compare", "--filters", "none", send={"Revenue": "£174,201"})
        self.good("compare", "--filters", "none", "--tile", "t2", "--database", database, send="Region,Revenue\nNorth,150000\nSouth,24201\n")
        self.good("describe", send={"n1": {"confirmed": True}})
        self.good("keep")
        self.good("rebuild", "--database", database)
        items = Path(self.good("metrics", "workspace_01team")["file"])
        home = self.state / "dashboards/shop-floor"
        everything = [items, self.project / "shop-floor-dashboard.html", *(path for path in home.rglob("*") if path.is_file()), self.state / "definitions.json"]
        for path in everything:
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"\dK\b", path.name)
        self.assertIn("174,201", everything[1].read_text(encoding="utf-8"))
        self.assertIn("GBP", items.read_text(encoding="utf-8"), "the currency isn't lost with the format")
        self.good("begin", send=given)
        self.assertNotRegex(json.dumps(self.good("rebuild", "--database", database), ensure_ascii=False), r"\dK\b")
        self.assertNotRegex(everything[1].read_text(encoding="utf-8"), r"\dK\b", "given again with the same wrong format, before another check")

    def test_a_share_that_is_a_percentage_already(self):
        database = self.database("CREATE TABLE orders (region TEXT, amount REAL); INSERT INTO orders VALUES ('North', 34.1);")
        given = tiles(revenue="34.1%")
        given["tiles"][0]["format"] = "0%"
        self.good("begin", send=given)
        done = self.good("check", "--database", database)
        self.assertEqual({"right in total": 1}, done["counts"], "the format is left out before the comparison, which would read it as a share")
        self.assertIn("3410%", done["formats_left_out"][0])

    def test_the_tables_are_those_of_the_sql(self):
        for sql, tables in (("SELECT SUM(o.a) AS v FROM s.orders o LEFT JOIN s.customers c ON c.id = o.c", ["s.orders", "s.customers"]),
                            ('SELECT EXTRACT(YEAR FROM o.day) AS y, COUNT(*) AS v FROM "S"."Orders" o -- from nothing.here\nGROUP BY 1', ["S.Orders"]),
                            ("WITH paid AS (SELECT * FROM s.orders WHERE note <> 'from x.y') SELECT COUNT(*) AS v FROM paid", ["s.orders"]),
                            ("SELECT COUNT(*) AS v FROM orders o WHERE o.a IS DISTINCT FROM o.b", ["orders"])):
            with self.subTest(sql):
                self.assertEqual(tables, by_hand.tables_of(sql))

    def test_months_stand_in_their_order(self):
        database = self.database("CREATE TABLE orders (month TEXT, amount REAL); INSERT INTO orders VALUES ('2026-02-01', 5), ('2026-01-01', 9), ('2026-03-01', 7);")
        self.good("begin", send={**tiles(), "tiles": [{"title": "By month", "number": "Revenue", "visual": "line", "by": {"Month": "date"},
                                                       "sql": "SELECT o.month AS month, SUM(o.amount) AS v FROM shop.orders o GROUP BY o.month"}]})
        self.good("check", "--database", database)
        self.good("rebuild", "--database", database)
        html = (self.project / "shop-floor-dashboard.html").read_text(encoding="utf-8")
        self.assertLess(html.index("January 2026"), html.index("February 2026"))


if __name__ == "__main__":
    unittest.main()
