"""Tests for gorivo_lpg.py (stdlib only)."""
import contextlib
import io
import json
import os
import tempfile
import unittest

import gorivo_lpg as l


def page(chains, modified="2026-12-02", extra=""):
    """Shaped like cene-goriva.com: a summary table, then a logo + 'fuel | price' pairs per chain."""
    blocks = "".join(
        f'<img src="x.png" alt="{name} logo"><p>BMB 95</p><p>201</p><p>Evro Dizel</p><p>233</p><p>TNG</p><p>{price}</p>'
        for name, price in chains.items()
    )
    return (
        f'<meta property="article:modified_time" content="{modified}T15:55:18+01:00" />'
        '<table><tr><td>TNG</td><td>118 dinara</td></tr></table>'
        f'{blocks}<img alt="nove cene goriva"><p>TNG</p><p>999</p>{extra}'
    )


CHAINS = {"MOL": "118.9", "OMV": "118", "AVIA": "118.9", "NIS petrol": "118.4", "EKO": "118.9", "Euro Petrol": "118.4"}


class Parse(unittest.TestCase):
    def test_per_chain_prices_and_date(self):
        chains, date = l.parse(page(CHAINS))
        self.assertEqual(chains, {"MOL": 118.9, "OMV": 118.0, "AVIA": 118.9, "NIS PETROL": 118.4, "EKO": 118.9, "EURO PETROL": 118.4})
        self.assertEqual(date, "2026-12-02")

    def test_entry_is_the_median_with_the_range(self):
        e = l.entry(*l.parse(page(CHAINS)))
        self.assertEqual((e["price"], e["min"], e["max"], e["date"]), (118.65, 118.0, 118.9, "2026-12-02"))

    def test_too_few_chains_or_odd_prices_are_rejected(self):
        with self.assertRaises(ValueError):
            l.entry({"MOL": 118.9, "OMV": 118.0}, "2026-12-02")
        with self.assertRaises(ValueError):
            l.entry({"MOL": 118.9, "OMV": 11.8, "EKO": 118.9}, "2026-12-02")


class Update(unittest.TestCase):
    def setUp(self):
        quiet = contextlib.redirect_stdout(io.StringIO())  # no ::error:: annotations from expected failures
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.dir = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.dir.name, "prices.json")
        with open(self.out, "w", encoding="utf-8") as f:
            json.dump({"prices": [{"id": 1}], "superseded": []}, f)

    def tearDown(self):
        self.dir.cleanup()

    def stored(self):
        with open(self.out, encoding="utf-8") as f:
            return json.load(f)

    def test_appends_only_when_prices_change_and_keeps_the_rest_of_the_file(self):
        self.assertEqual(l.main(self.out, lambda _: page(CHAINS)), 0)
        self.assertEqual(l.main(self.out, lambda _: page(CHAINS)), 0)
        self.assertEqual(len(self.stored()["lpg"]), 1)
        cheaper = {**CHAINS, "OMV": "117"}
        self.assertEqual(l.main(self.out, lambda _: page(cheaper, modified="2026-12-09")), 0)
        data = self.stored()
        self.assertEqual([e["date"] for e in data["lpg"]], ["2026-12-02", "2026-12-09"])
        self.assertEqual(data["prices"], [{"id": 1}])

    def test_a_broken_page_fails_and_keeps_the_data(self):
        l.main(self.out, lambda _: page(CHAINS))
        before = self.stored()
        self.assertEqual(l.main(self.out, lambda _: "<html>maintenance</html>"), 1)
        self.assertEqual(l.main(self.out, lambda _: page({k: "160" for k in CHAINS})), 1)  # +35 %: suspicious
        self.assertEqual(self.stored(), before)


if __name__ == "__main__":
    unittest.main()
