"""Tests for gorivo_cng.py (stdlib only). The fixture is the real metansrbija.rs page saved on 2026-12-17."""
import contextlib
import datetime as dt
import io
import json
import os
import tempfile
import unittest

import gorivo_cng as c

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "metansrbija-2026-12-17.html"), encoding="utf-8") as f:
    REAL = f.read()

EXPECTED = {"price": 190.0, "min": 180.0, "max": 195.0, "unit": "kg", "date": "2026-12-11", "source": c.SOURCE}


def edited(price="190", span="180-195", modified="2026-12-11"):
    """The real page with the average, the range sentence and the date replaced (as the site owner edits it)."""
    page = REAL.replace("<strong>190 RSD/kg</strong>", f"<strong>{price} RSD/kg</strong>")
    page = page.replace("oko 180-195 RSD/kg", f"oko {span} RSD/kg")
    return page.replace('content="2026-12-11T08:15:39+00:00"', f'content="{modified}T08:15:39+00:00"')


class Parse(unittest.TestCase):
    def setUp(self):
        quiet = contextlib.redirect_stdout(io.StringIO())  # no ::warning:: annotations from expected cases
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def test_real_page(self):
        self.assertEqual(c.parse(REAL), (190.0, (180.0, 195.0), "2026-12-11"))
        self.assertEqual(c.entry(*c.parse(REAL)), EXPECTED)

    def test_decimal_comma_and_en_dash(self):
        self.assertEqual(c.parse(edited(price="165,5", span="130–168"))[:2], (165.5, (130.0, 168.0)))

    def test_no_price_bar_is_an_error(self):
        with self.assertRaises(ValueError):
            c.parse("<html><body>maintenance</body></html>")
        with self.assertRaises(ValueError):
            c.parse(REAL.replace('id="ms-cena-bar"', 'id="other"'))

    def test_implausible_price_is_rejected(self):
        for bad in ("19", "990"):
            with self.assertRaises(ValueError):
                c.entry(*c.parse(edited(price=bad)))

    def test_range_that_does_not_fit_is_dropped_not_the_price(self):
        e = c.entry(*c.parse(edited(price="190", span="130-160")))
        self.assertEqual((e["price"], "min" in e, "max" in e), (190.0, False, False))

    def test_missing_range_and_date(self):
        page = REAL.replace("Raspon cene metana u Srbiji", "Nešto drugo").replace("article:modified_time", "x")
        e = c.entry(*c.parse(page), today=dt.date(2026, 12, 17))
        self.assertEqual(e, {"price": 190.0, "unit": "kg", "date": "2026-12-17", "source": c.SOURCE})


class Main(unittest.TestCase):
    def setUp(self):
        quiet = contextlib.redirect_stdout(io.StringIO())  # no ::error:: annotations from expected failures
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.out = os.path.join(self.dir.name, "prices.json")
        self.other = {"prices": [{"id": 1, "diesel": 232.0}], "superseded": [], "lpg": [{"date": "2026-12-02", "price": 118.65}]}
        self.write(self.other)

    def write(self, data):
        with open(self.out, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def stored(self):
        with open(self.out, encoding="utf-8") as f:
            return json.load(f)

    def test_adds_the_key_and_keeps_everything_else(self):
        self.assertEqual(c.main(self.out, lambda _: REAL), 0)
        self.assertEqual(self.stored(), {**self.other, "cng": EXPECTED})

    def test_unchanged_value_does_not_rewrite_the_file(self):
        c.main(self.out, lambda _: REAL)
        before = os.path.getmtime(self.out)
        os.utime(self.out, (before - 100, before - 100))
        self.assertEqual(c.main(self.out, lambda _: REAL), 0)
        self.assertEqual(os.path.getmtime(self.out), before - 100)

    def test_new_value_replaces_the_old_one(self):
        c.main(self.out, lambda _: edited(price="165", span="130-168", modified="2026-12-09"))
        self.assertEqual(c.main(self.out, lambda _: REAL), 0)  # +15 %: a warning, still stored
        self.assertEqual(self.stored()["cng"], EXPECTED)

    def test_failures_keep_the_last_value_and_the_rest_of_the_file(self):
        c.main(self.out, lambda _: REAL)
        before = self.stored()

        def offline(_):
            raise OSError("timed out")

        self.assertEqual(c.main(self.out, offline), 1)
        self.assertEqual(c.main(self.out, lambda _: "<html>maintenance</html>"), 1)
        self.assertEqual(c.main(self.out, lambda _: edited(price="290")), 1)  # +53 %: suspicious
        self.assertEqual(c.main(self.out, lambda _: edited(price="50")), 1)  # out of range
        self.assertEqual(self.stored(), before)

    def test_broken_stored_value_is_replaced(self):
        self.write({**self.other, "cng": {"price": "n/a"}})
        self.assertEqual(c.main(self.out, lambda _: REAL), 0)
        self.assertEqual(self.stored()["cng"], EXPECTED)


if __name__ == "__main__":
    unittest.main()
