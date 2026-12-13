"""Collects the weekly maximum fuel prices published by the Serbian Ministry of Internal and Foreign Trade
(must.gov.rs, «Обавештење о највишој малопродајној цени деривата нафте») into gorivo/prices.json.

Run by .github/workflows/gorivo.yml. Only new notices are fetched. One bad notice does not block the others:
every notice that can be read is saved, the bad ones are reported and the exit code is 1 (the workflow then
fails visibly). With GORIVO_POLL=true it keeps checking every few minutes until this week's notice is in
(GitHub starts scheduled runs late, so the Friday run waits for the notice instead of relying on the cron).
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.request
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "gorivo", "prices.json")
BASE = "https://www.must.gov.rs"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
LINK = re.compile(r'href="(/vest/(\d+)/obavestenje-o-najvisoj-maloprodajnoj-ceni-derivata-nafte[^"]*)"')
# The news listing: about 10 notices per page; 3 pages survive ~30 weeks of the workflow not running.
LISTING_PAGES = ["/vesti/", "/vesti/2", "/vesti/3"]
BELGRADE = ZoneInfo("Europe/Belgrade")
MONTHS = {
    # Standard genitive forms, plus a defensive "-ара"/"-ara" alternate genitive for the four months whose
    # stem ends in "р" (септембар/октобар/новембар/децембар) — the ministry's own notices are not always
    # grammatically consistent (seen: "12. септембара" and "19. септембра" in the SAME sentence, ids 15066/15210).
    "јануара": 1, "фебруара": 2, "марта": 3, "априла": 4, "маја": 5, "јуна": 6, "јула": 7, "августа": 8,
    "септембра": 9, "септембара": 9, "октобра": 10, "октобара": 10, "новембра": 11, "новембара": 11,
    "децембра": 12, "децембара": 12,
    "januara": 1, "februara": 2, "marta": 3, "aprila": 4, "maja": 5, "juna": 6, "jula": 7, "avgusta": 8,
    "septembra": 9, "septembara": 9, "oktobra": 10, "oktobara": 10, "novembra": 11, "novembara": 11,
    "decembra": 12, "decembara": 12,
}
# Nominative forms, used in the publication date under the title ("19. децембар 2025.").
MONTHS_NOMINATIVE = {
    "јануар": 1, "фебруар": 2, "март": 3, "април": 4, "мај": 5, "јун": 6, "јул": 7, "август": 8,
    "септембар": 9, "октобар": 10, "новембар": 11, "децембар": 12,
    "januar": 1, "februar": 2, "mart": 3, "april": 4, "maj": 5, "jun": 6, "jul": 7, "avgust": 8,
    "septembar": 9, "oktobar": 10, "novembar": 11, "decembar": 12,
}
MONTH_RE = "|".join(MONTHS)
DATE = rf"(\d{{1,2}})\.\s*({MONTH_RE})\s*(\d{{4}})"
PERIOD = re.compile(rf"(?:од|od)\s+(?:(\d{{1,2}})\s*(?:часова|časova)\s+)?{DATE}.{{0,40}}?(?:до|do)\s+(?:(\d{{1,2}})\s*(?:часова|časova)\s+)?{DATE}", re.I | re.S)
DIESEL = re.compile(r"EVRO\s*DIZEL[^0-9]{0,40}?(\d{2,3}(?:[.,]\d{1,2})?)\s*(?:динара|dinara)", re.I)
BMB = re.compile(r"BMB\s*95[^0-9]{0,40}?(\d{2,3}(?:[.,]\d{1,2})?)\s*(?:динара|dinara)", re.I)
PUBLISHED = re.compile(rf"BMB\s*95\s+(\d{{1,2}})\.\s*({'|'.join(MONTHS_NOMINATIVE)})\s+(\d{{4}})\.", re.I)

# Manual corrections of mistakes in the ministry's own notice text (applied to new and already stored entries).
OVERRIDES = {
    # Published 3 Jan 2025, but the text says "од 15 часова 03. јануара 2024. године до 10. јануара 2025."
    11754: {"from": "2025-01-03T15:00", "to": "2025-01-10T15:00"},
    # Published 19 Dec 2025, but the text says "од 15 часова 26. децембра 2025. године до 31. децембра 2025."
    # (the period of the next notice, 17521), so it was dropped as a duplicate and 19-26 Dec was missing.
    17350: {"from": "2025-12-19T15:00", "to": "2025-12-26T15:00"},
}
# Notices that cannot be parsed from the ministry page (listed here instead of failing every run).
SKIP_IDS = {
    15952: "no price text on the ministry's own page",
}
# Entries added by hand for notices whose page has no usable text (cross-checked in several news sources).
MANUAL = [
    # 15952: the ministry page has the title only. RTS, Danas, K1 (31 Oct 2025): Eurodiesel 196, BMB 95 180
    # until Friday 7 Nov 15:00, both +3 against the week before (193/177 in notice 15829 — consistent).
    {"id": 15952, "from": "2025-10-31T15:00", "to": "2025-11-07T15:00", "diesel": 196.0, "bmb95": 180.0,
     "url": BASE + "/vest/15952/obavestenje-o-najvisoj-maloprodajnoj-ceni-derivata-nafte-evro-dizel-i-evro-premijum-bmb-95.php",
     "note": "price from news reports (RTS 5817748), the ministry page has no price text"},
]
MAX_DAYS = 10  # a notice covers about a week; anything much longer is a typo in a date
PRICE_RANGE = (100.0, 400.0)  # RSD per litre; outside it is a parsing error or a typo
JUMP_WARNING = 0.15  # week-to-week change worth a look (reported, not rejected)


def corrected(p):
    return {**p, **OVERRIDES.get(p["id"], {})}


def check(p, published=None):
    """Raises ValueError for an implausible notice (a typo in a date or a price)."""
    start = dt.datetime.fromisoformat(p["from"])
    end = dt.datetime.fromisoformat(p["to"])
    hint = "(add it to OVERRIDES in tools/gorivo_fetch.py)"
    if not start < end <= start + dt.timedelta(days=MAX_DAYS):
        raise ValueError(f"implausible period in notice {p['id']}: {p['from']} .. {p['to']} {hint}")
    # a notice takes effect the day it is published (Friday), at most a day earlier or a few days later
    if published and not published - dt.timedelta(days=1) <= start.date() <= published + dt.timedelta(days=4):
        raise ValueError(f"notice {p['id']} published {published} but its period starts {p['from']} {hint}")
    for fuel in ("diesel", "bmb95"):
        if not PRICE_RANGE[0] <= p[fuel] <= PRICE_RANGE[1]:
            raise ValueError(f"implausible {fuel} price in notice {p['id']}: {p[fuel]} {hint}")
    return p


def get(url):
    err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "sr,en;q=0.8"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"{url}: {err}")


def text_of(page):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s)


def stamp(day, month, year, hour):
    d = dt.datetime(int(year), MONTHS[month.lower()], int(day), int(hour) if hour else 15)
    return d.strftime("%Y-%m-%dT%H:%M")  # Serbian local time (Europe/Belgrade)


def published_on(text, before):
    """The publication date shown under the notice title (the last one before the notice body), or None."""
    found = list(PUBLISHED.finditer(text, 0, before if before >= 0 else len(text)))
    if not found:
        return None
    day, month, year = found[-1].groups()
    return dt.date(int(year), MONTHS_NOMINATIVE[month.lower()], int(day))


def parse(page, url, nid):
    s = text_of(page)
    i = s.find("утврђује се")
    if i < 0:
        i = s.find("utvrđuje se")
    body = s[i:i + 900] if i >= 0 else s
    p, d, b = PERIOD.search(body), DIESEL.search(body), BMB.search(body)
    if not (p and d and b):
        raise ValueError(f"cannot parse {url}: period={bool(p)} diesel={bool(d)} bmb={bool(b)}")
    h1, d1, m1, y1, h2, d2, m2, y2 = p.groups()
    num = lambda x: float(x.replace(",", "."))  # noqa: E731
    notice = corrected({"id": int(nid), "from": stamp(d1, m1, y1, h1), "to": stamp(d2, m2, y2, h2),
                        "diesel": num(d.group(1)), "bmb95": num(b.group(1)), "url": BASE + url})
    return check(notice, None if int(nid) in OVERRIDES else published_on(s, i))


def one_per_period(prices):
    """One entry per start time: a later notice (higher id) for the same period replaces the earlier one.
    Returns (kept entries sorted by start, ids of the replaced ones)."""
    by_from = {}
    for p in prices:
        if p["from"] not in by_from or p["id"] > by_from[p["from"]]["id"]:
            by_from[p["from"]] = p
    kept = sorted(by_from.values(), key=lambda p: p["from"])
    kept_ids = {p["id"] for p in kept}
    return kept, sorted(p["id"] for p in prices if p["id"] not in kept_ids)


def jumps(prices):
    """(id, description) of week-to-week changes above JUMP_WARNING."""
    out = []
    for a, b in zip(prices, prices[1:]):
        for fuel in ("diesel", "bmb95"):
            if abs(b[fuel] - a[fuel]) / a[fuel] > JUMP_WARNING:
                out.append((b["id"], f"{fuel} {a[fuel]} -> {b[fuel]} at {b['from']} (notice {b['id']})"))
    return out


def run_once(out=OUT, fetch=get, extra_ids=(), pause=1.0):
    """One pass over the listing. Returns the list of problems; the file is written only when its data changed,
    and everything that could be read is kept even when some notices fail."""
    data = {"source": BASE + "/vesti/", "prices": []}
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            data = json.load(f)
    before = data["prices"]
    superseded_before = sorted(data.get("superseded", []))
    prices = [corrected(p) for p in before]
    superseded = set(superseded_before)
    known = {p["id"] for p in prices} | superseded | set(SKIP_IDS)
    errors = []

    links = {}
    for n, path in enumerate(LISTING_PAGES):
        try:
            links.update({int(i): u for u, i in LINK.findall(fetch(BASE + path))})
        except Exception as e:  # noqa: BLE001
            errors.append(f"listing {path}: {e}")
        if n == 0 and not links:
            errors.append("no notices found on the first listing page (layout changed or blocked)")
            return errors

    new = []
    for nid in sorted(set(links) | set(extra_ids)):
        if nid in known:
            continue
        url = links.get(nid, f"/vest/{nid}/obavestenje-o-najvisoj-maloprodajnoj-ceni-derivata-nafte-evro-dizel-i-evro-premijum-bmb-95.php")
        try:
            new.append(parse(fetch(BASE + url), url, nid))
        except Exception as e:  # noqa: BLE001 — one bad notice must not block the newer ones
            errors.append(f"notice {nid}: {e}")
        time.sleep(pause)

    stored_ids = {p["id"] for p in prices}
    prices, dropped = one_per_period(prices + new + [m for m in MANUAL if m["id"] not in stored_ids])
    for nid in dropped:
        if nid not in superseded:
            print(f"::warning::notice {nid} was replaced by a later notice for the same period")
    superseded |= set(dropped)
    new_ids = {p["id"] for p in new}
    for nid, line in jumps(prices):
        if nid in new_ids:
            print(f"::warning::big weekly change: {line}")

    if prices != before or sorted(superseded) != superseded_before:
        data["prices"] = prices
        data["superseded"] = sorted(superseded)
        data["updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data["schema"] = 1
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write("\n")
        last = prices[-1]
        print(f"{len(new)} new; latest {last['from']}..{last['to']}: diesel {last['diesel']}, BMB95 {last['bmb95']}")
    else:
        print("no new notices")
    return errors


def has_this_weeks_notice(out=OUT, now=None):
    """True when this week's notice is already stored: the newest notice starts no earlier than 2 days before the
    latest Friday (on or before today). On a Friday morning that is still last week's notice -> False (keep
    polling); from Friday's notice until next Friday -> True, so a manual or external run with polling on a
    weekend or mid-week stops at once instead of polling for hours. The 2 days allow an early (holiday) notice."""
    now = now or dt.datetime.now(BELGRADE).replace(tzinfo=None)
    if not os.path.exists(out):
        return False
    with open(out, encoding="utf-8") as f:
        prices = json.load(f)["prices"]
    if not prices:
        return False
    last_friday = now.date() - dt.timedelta(days=(now.weekday() - 4) % 7)
    return dt.datetime.fromisoformat(prices[-1]["from"]).date() >= last_friday - dt.timedelta(days=2)


def main():
    extra = [int(x) for x in os.environ.get("GORIVO_EXTRA_IDS", "").split(",") if x.strip()]
    poll = os.environ.get("GORIVO_POLL", "").lower() == "true"
    deadline = time.monotonic() + 60 * int(os.environ.get("GORIVO_POLL_MINUTES", "300"))
    every = 60 * int(os.environ.get("GORIVO_POLL_EVERY", "5"))
    while True:
        errors = run_once(extra_ids=extra)
        for e in errors:
            print(f"::error::{e}")
        if not poll or has_this_weeks_notice():
            return 1 if errors else 0
        if time.monotonic() + every > deadline:
            print("::warning::this week's notice is not published yet; stopped polling")
            return 1 if errors else 0
        print(f"this week's notice is not in yet; next check in {every // 60} min")
        time.sleep(every)


if __name__ == "__main__":
    sys.exit(main())
