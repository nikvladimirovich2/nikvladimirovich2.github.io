"""Tests for gorivo_fetch.py (stdlib only): python3 -m unittest discover -s tools -p "test_*.py" """
import contextlib
import io
import json
import os
import tempfile
import unittest
import datetime as dt

import gorivo_fetch as g

SLUG = "obavestenje-o-najvisoj-maloprodajnoj-ceni-derivata-nafte-evro-dizel-i-evro-premijum-bmb-95.php"


def notice(published, start, end, diesel="233,00", bmb="198,00"):
    """A notice page shaped like the ministry's (title, publication date, body)."""
    return (
        "<html><body><h1>ОБАВЕШТЕЊЕ О НАЈВИШОЈ МАЛОПРОДАЈНОЈ ЦЕНИ ДЕРИВАТА НАФТЕ EVRO DIZEL И EVRO PREMIJUM BMB 95</h1>"
        f"<p>{published}</p><p>У складу са чланом 3. став 4. Уредбе, утврђује се највиша малопродајна цена деривата "
        f"нафте за период од 15 часова {start} године до 15 часова {end} године, и то за: EVRO DIZEL, у износу "
        f"{diesel} динара за један литар и EVRO PREMIJUM BMB 95 у износу {bmb} динара за један литар.</p></body></html>"
    )


def listing(*ids):
    return "".join(f'<a href="/vest/{i}/{SLUG}">x</a>' for i in ids)


class Parse(unittest.TestCase):
    def test_regular_notice(self):
        p = g.parse(notice("5. децембар 2025.", "05. децембра 2025.", "12. децембра 2025."), f"/vest/1/{SLUG}", 1)
        self.assertEqual((p["from"], p["to"], p["diesel"], p["bmb95"]), ("2025-12-05T15:00", "2025-12-12T15:00", 233.0, 198.0))

    def test_wrong_year_is_rejected(self):  # like notice 11754
        with self.assertRaises(ValueError):
            g.parse(notice("3. јануар 2025.", "03. јануара 2024.", "10. јануара 2025."), f"/vest/2/{SLUG}", 2)

    def test_period_of_another_week_is_rejected(self):  # like notice 17350
        with self.assertRaises(ValueError):
            g.parse(notice("19. децембар 2025.", "26. децембра 2025.", "31. децембра 2025."), f"/vest/3/{SLUG}", 3)

    def test_override_fixes_a_known_typo(self):
        p = g.parse(notice("19. децембар 2025.", "26. децембра 2025.", "31. децембра 2025.", "196,00", "179,00"),
                    f"/vest/17350/{SLUG}", 17350)
        self.assertEqual((p["from"], p["to"]), ("2025-12-19T15:00", "2025-12-26T15:00"))

    def test_implausible_price_is_rejected(self):
        with self.assertRaises(ValueError):
            g.parse(notice("5. децембар 2025.", "05. децембра 2025.", "12. децембра 2025.", diesel="23,00"), f"/vest/4/{SLUG}", 4)

    def test_without_publication_date_only_the_period_is_checked(self):
        page = notice("", "05. децембра 2025.", "12. децембра 2025.")
        self.assertEqual(g.parse(page, f"/vest/5/{SLUG}", 5)["from"], "2025-12-05T15:00")


class RunOnce(unittest.TestCase):
    def setUp(self):
        quiet = contextlib.redirect_stdout(io.StringIO())  # no ::warning:: annotations from the fakes
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.dir = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.dir.name, "prices.json")
        self.calls = []

    def tearDown(self):
        self.dir.cleanup()

    def site(self, pages):
        def fetch(url):
            self.calls.append(url)
            path = url.replace(g.BASE, "")
            if path in pages:
                return pages[path]
            if path.startswith("/vesti/"):
                return ""
            raise RuntimeError(f"404 {path}")
        return fetch

    def stored(self):
        with open(self.out, encoding="utf-8") as f:
            return json.load(f)

    def test_a_bad_notice_does_not_block_newer_ones(self):
        fetch = self.site({
            "/vesti/": listing(100, 101),
            f"/vest/100/{SLUG}": "<html>layout changed</html>",
            f"/vest/101/{SLUG}": notice("5. децембар 2025.", "05. децембра 2025.", "12. децембра 2025."),
        })
        errors = g.run_once(self.out, fetch, pause=0)
        self.assertEqual(len(errors), 1)
        self.assertIn("notice 100", errors[0])
        self.assertIn(101, [p["id"] for p in self.stored()["prices"]])

    def test_a_later_notice_for_the_same_period_wins_and_the_old_one_is_not_fetched_again(self):
        page = notice("5. децембар 2025.", "05. децембра 2025.", "12. децембра 2025.")
        fetch = self.site({"/vesti/": listing(200, 201), f"/vest/200/{SLUG}": page,
                           f"/vest/201/{SLUG}": page.replace("233,00", "230,00")})
        self.assertEqual(g.run_once(self.out, fetch, pause=0), [])
        data = self.stored()
        week = [p for p in data["prices"] if p["from"] == "2025-12-05T15:00"]
        self.assertEqual([(p["id"], p["diesel"]) for p in week], [(201, 230.0)])
        self.assertEqual(data["superseded"], [200])
        self.calls.clear()
        g.run_once(self.out, fetch, pause=0)
        self.assertFalse([c for c in self.calls if "/vest/" in c])

    def test_nothing_new_leaves_the_file_untouched(self):
        fetch = self.site({"/vesti/": listing(300),
                           f"/vest/300/{SLUG}": notice("5. децембар 2025.", "05. децембра 2025.", "12. децембра 2025.")})
        g.run_once(self.out, fetch, pause=0)
        before = os.path.getmtime(self.out), self.stored()
        os.utime(self.out, (0, 0))
        g.run_once(self.out, fetch, pause=0)
        self.assertEqual(os.path.getmtime(self.out), 0)
        self.assertEqual(self.stored(), before[1])

    def test_blocked_listing_is_an_error(self):
        self.assertTrue(g.run_once(self.out, self.site({}), pause=0))

    def test_manual_entries_fill_known_holes(self):
        fetch = self.site({"/vesti/": listing(300),
                           f"/vest/300/{SLUG}": notice("5. децембар 2025.", "05. децембра 2025.", "12. децембра 2025.")})
        g.run_once(self.out, fetch, pause=0)
        manual = [p for p in self.stored()["prices"] if p["id"] == 15952]
        self.assertEqual([(p["from"], p["diesel"], p["bmb95"]) for p in manual], [("2025-10-31T15:00", 196.0, 180.0)])


class Polling(unittest.TestCase):
    def test_this_weeks_notice(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "prices.json")
            with open(out, "w", encoding="utf-8") as f:
                json.dump({"prices": [{"id": 1, "from": "2026-12-04T15:00"}]}, f)
            friday_morning = dt.datetime(2026, 12, 11, 10, 0)
            self.assertFalse(g.has_this_weeks_notice(out, friday_morning))
            self.assertTrue(g.has_this_weeks_notice(out, dt.datetime(2026, 12, 5, 9, 0)))
            # Up to the next Friday the stored notice counts as this week's (no hours of polling mid-week).
            self.assertTrue(g.has_this_weeks_notice(out, dt.datetime(2026, 12, 6, 23, 0)))  # Sunday, 2 days 8 h later
            self.assertTrue(g.has_this_weeks_notice(out, dt.datetime(2026, 12, 10, 20, 0)))  # Thursday evening
            self.assertFalse(g.has_this_weeks_notice(os.path.join(d, "missing.json")))

    def test_has_this_weeks_notice_early_holiday_notice_counts(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "prices.json")
            with open(out, "w", encoding="utf-8") as f:
                json.dump({"prices": [{"id": 1, "from": "2026-12-10T15:00"}]}, f)  # published a day early
            self.assertTrue(g.has_this_weeks_notice(out, dt.datetime(2026, 12, 11, 10, 0)))

    def test_has_this_weeks_notice_empty_list(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "prices.json")
            with open(out, "w", encoding="utf-8") as f:
                json.dump({"prices": []}, f)
            self.assertFalse(g.has_this_weeks_notice(out, dt.datetime(2026, 12, 11, 10, 0)))


if __name__ == "__main__":
    unittest.main()
