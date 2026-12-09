"""Approximate autogas (TNG / LPG) price in Serbia -> the "lpg" list in gorivo/prices.json.

TNG is not price-capped, so there is no official notice: each chain sets its own price. The source is
cene-goriva.com (per-chain prices, updated by hand about once a week; robots.txt allows it, no terms of use
found). The app shows it as an approximate price with the source named and linked. We store the median over
the chains plus min/max, and add an entry only when the per-chain prices change.

Exit code 1 (the workflow then fails visibly) when the page cannot be read or looks wrong; the stored data
is never overwritten with something implausible.
"""
import datetime as dt
import html
import json
import os
import re
import statistics
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "gorivo", "prices.json")
SOURCE = "https://cene-goriva.com/"
UA = "Mozilla/5.0 (compatible; GorivoBot/1.0; +https://nikvladimirovich2.github.io/gorivo/)"
PRICE_RANGE = (80.0, 200.0)  # RSD per litre
MIN_CHAINS = 3
MAX_JUMP = 0.15  # against the last stored median; a bigger change is more likely a page error


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "sr,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")


def tokens(page):
    """Visible items in page order: 'IMG:<alt>' for images, the text of every paragraph / table cell."""
    out = []
    for alt, text in re.findall(r'<img[^>]*\balt="([^"]*)"|<(?:p|td)\b[^>]*>(.*?)</(?:p|td)>', page, re.S):
        t = "IMG:" + html.unescape(alt) if alt else re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()
        if t and t != "IMG:":
            out.append(t)
    return out


def parse(page):
    """{chain: TNG price} from the per-chain blocks (a '<chain> logo' image followed by 'fuel | price' pairs),
    and the page's last-modified date."""
    chains, chain = {}, None
    items = tokens(page)
    for i, t in enumerate(items):
        logo = re.fullmatch(r"(?i)IMG:(.+?)\s+logo", t)
        if logo:
            chain = logo.group(1).strip().upper()
        elif t.startswith("IMG:"):
            chain = None  # any other picture ends the per-chain blocks
        elif t.upper() == "TNG" and chain and i + 1 < len(items):
            value = re.fullmatch(r"(\d{2,3}(?:[.,]\d{1,2})?)", items[i + 1])
            if value:
                chains[chain] = float(value.group(1).replace(",", "."))
    modified = re.search(r'property="article:modified_time" content="(\d{4}-\d{2}-\d{2})', page)
    return chains, (modified.group(1) if modified else None)


def entry(chains, date):
    """The stored record, or ValueError when the data looks wrong."""
    bad = {c: p for c, p in chains.items() if not PRICE_RANGE[0] <= p <= PRICE_RANGE[1]}
    if bad:
        raise ValueError(f"implausible TNG prices: {bad}")
    if len(chains) < MIN_CHAINS:
        raise ValueError(f"only {len(chains)} chains with a TNG price found (layout changed?): {chains}")
    prices = list(chains.values())
    return {
        "date": date or dt.date.today().isoformat(),
        "price": round(statistics.median(prices), 2),
        "min": min(prices),
        "max": max(prices),
        "chains": dict(sorted(chains.items())),
        "source": SOURCE,
    }


def update(data, new):
    """Appends [new] when the per-chain prices changed. Returns True when [data] changed."""
    lpg = data.setdefault("lpg", [])
    if lpg:
        last = lpg[-1]
        if last["chains"] == new["chains"]:
            return False
        if abs(new["price"] - last["price"]) / last["price"] > MAX_JUMP:
            raise ValueError(f"TNG median jumped {last['price']} -> {new['price']}; check {SOURCE}")
        if new["date"] <= last["date"]:  # prices changed but the page kept its date: use today
            new = {**new, "date": max(dt.date.today().isoformat(), last["date"])}
    lpg.append(new)
    return True


def main(out=OUT, fetch=get):
    try:
        chains, date = parse(fetch(SOURCE))
        new = entry(chains, date)
        with open(out, encoding="utf-8") as f:
            data = json.load(f)
        if not update(data, new):
            print(f"TNG unchanged: {new['price']} ({len(chains)} chains)")
            return 0
    except Exception as e:  # noqa: BLE001
        print(f"::error::TNG: {e}")
        return 1
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"TNG {new['price']} (min {new['min']}, max {new['max']}, {len(chains)} chains) as of {new['date']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
