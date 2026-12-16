"""Average methane (CNG) price in Serbia -> the optional "cng" object in gorivo/prices.json (gorivo#8).

Methane is sold per KILOGRAM and is not price-capped (the government's weekly cap covers only Evro dizel and
BMB 95), so there is no official number. The source is metansrbija.rs/cena-metana-u-srbiji: a hand-edited page
with a "current average price" bar (<div id="ms-cena-bar">... <strong>190 RSD/kg</strong>) and a range sentence
("Raspon cene metana u Srbiji: oko 180-195 RSD/kg"). The page's article:modified_time is used as the date.

TERMS: metansrbija.rs/uslovi-koriscenja (09.03.2026) forbids "automatizovano scraping sadržaja bez prethodne
saglasnosti" and mass republishing without permission. The workflow therefore runs this step only when the
repository variable GORIVO_CNG_ENABLED is "true" (set it once the site owner agreed). Until then the "cng" key
is simply absent and the app shows no methane price.

Failure isolation: own workflow step after the official notices and the autogas step; on any problem it prints
an ::error:: line, exits 1 and leaves the file (and the last stored "cng" value) untouched. The file is
written only when the stored value changes; every other key is kept as it is.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "gorivo", "prices.json")
SOURCE = "https://metansrbija.rs/cena-metana-u-srbiji/"
UA = "Mozilla/5.0 (compatible; GorivoBot/1.0; +https://nikvladimirovich2.github.io/gorivo/)"
PRICE_RANGE = (100.0, 300.0)  # RSD per kg (Dec 2026: 130-195 seen); outside it is a parse error or a typo
MAX_JUMP = 0.30  # against the last stored value: a bigger change is more likely a page error -> rejected
JUMP_WARNING = 0.10  # reported, still stored (the page is edited by hand, steps of 10-25 RSD happen)

NUMBER = r"(\d{2,3}(?:[.,]\d{1,2})?)"
BAR = re.compile(r'id="ms-cena-bar".{0,600}?<strong>\s*' + NUMBER + r"\s*RSD\s*/\s*kg", re.S | re.I)
SPAN = re.compile(r"Raspon cene metana u Srbiji:\s*(?:oko\s*)?" + NUMBER + r"\s*[-–]\s*" + NUMBER + r"\s*RSD\s*/\s*kg", re.I)
MODIFIED = re.compile(r'property="article:modified_time" content="(\d{4}-\d{2}-\d{2})')


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "sr,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")


def number(s):
    return float(s.replace(",", "."))


def text_of(page):
    page = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def parse(page):
    """(average, (min, max) or None, page date or None). ValueError when the average price is not on the page."""
    bar = BAR.search(page)
    if not bar:
        raise ValueError("no average price bar (ms-cena-bar) on the page (layout changed?)")
    span = SPAN.search(text_of(page))
    modified = MODIFIED.search(page)
    return (number(bar.group(1)), (number(span.group(1)), number(span.group(2))) if span else None,
            modified.group(1) if modified else None)


def entry(price, span, date, today=None):
    """The stored object, or ValueError when the data looks wrong. A range that does not fit the average (the
    page was half edited) is dropped with a warning; the average is the value the site itself headlines."""
    lo, hi = PRICE_RANGE
    if not lo <= price <= hi:
        raise ValueError(f"implausible methane price {price} RSD/kg (expected {lo:g}-{hi:g})")
    if span is not None:
        a, b = span
        if not (lo <= a <= b <= hi and a <= price <= b):
            print(f"::warning::CNG: range {a:g}-{b:g} does not fit the average {price:g}; range not stored")
            span = None
    out = {"price": price}
    if span is not None:
        out["min"], out["max"] = span
    out.update({
        "unit": "kg",
        "date": date or (today or dt.date.today()).isoformat(),
        "source": SOURCE,
    })
    return out


def update(data, new):
    """Stores [new] as data["cng"] when it differs from the stored one. Returns True when [data] changed."""
    last = data.get("cng")
    if isinstance(last, dict) and isinstance(last.get("price"), (int, float)) and last["price"] > 0:
        if last == new:
            return False
        jump = abs(new["price"] - last["price"]) / last["price"]
        if jump > MAX_JUMP:
            raise ValueError(f"methane price jumped {last['price']} -> {new['price']} RSD/kg; check {SOURCE}")
        if jump > JUMP_WARNING:
            print(f"::warning::CNG: big change {last['price']} -> {new['price']} RSD/kg")
    data["cng"] = new
    return True


def main(out=OUT, fetch=get):
    try:
        new = entry(*parse(fetch(SOURCE)))
        with open(out, encoding="utf-8") as f:
            data = json.load(f)
        if not update(data, new):
            print(f"CNG unchanged: {new['price']} RSD/kg as of {new['date']}")
            return 0
    except Exception as e:  # noqa: BLE001 — never touch the file on a failure: the last value stays
        print(f"::error::CNG: {e}")
        return 1
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    span = f" (range {new['min']:g}-{new['max']:g})" if "min" in new else ""
    print(f"CNG {new['price']:g} RSD/kg{span} as of {new['date']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
