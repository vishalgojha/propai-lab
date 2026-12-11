"""Time broker_market_search_with_contacts per criteria count, read-only.

Run it before and after 20261211131000_broker_market_search_index_usable_like.sql
to see the effect on the shape that was timing out. Nothing here writes: it only
calls the read function with the same parameters the API sends.

    SUPABASE_URL=... SUPABASE_SERVICE_KEY=... python ops/broker-market/bench_search.py
"""
import datetime
import os
import statistics
import sys
import time

import httpx

PROPERTY_PATTERN = (
    r"\m(bhk|bedroom|bedrooms|flat|flats|apartment|apartments|penthouse|villa|bungalow|"
    r"office|offices|shop|shops|warehouse|plot|carpet|sqft|sq[ .]?ft|sq[ .]?m|lease|rent|"
    r"rental|sale|resale|possession|furnished|unfurnished|crore|cr|lakh|lac)\M"
)

# One entry per criterion count, in the order a real request builds them:
# locality, property type, transaction, bedrooms.
CASES = {
    1: [["bandra"]],
    2: [["bandra"], ["apartment", "flat", "bhk", "bedroom"]],
    3: [["bandra"], ["apartment", "flat", "bhk", "bedroom"], ["sale", "resale", "sell", "selling"]],
    4: [["bandra"], ["apartment", "flat", "bhk", "bedroom"], ["sale", "resale", "sell", "selling"], ["3", "three"]],
    5: [["bandra"], ["apartment", "flat", "bhk", "bedroom"], ["sale", "resale", "sell", "selling"],
        ["3", "three"], ["lodha"]],
}


def call(client, url, key, terms, days, limit=21):
    now = datetime.datetime.now(datetime.timezone.utc)
    payload = {
        "p_terms": terms,
        "p_property_pattern": PROPERTY_PATTERN,
        "p_since": (now - datetime.timedelta(days=days)).isoformat(),
        "p_until": now.isoformat(),
        "p_limit": limit,
        "p_last_id": None,
        "p_last_at": None,
    }
    started = time.perf_counter()
    response = client.post(url + "/rest/v1/rpc/broker_market_search_with_contacts",
                           headers={"apikey": key, "Content-Type": "application/json"}, json=payload)
    elapsed = time.perf_counter() - started
    return elapsed, response


def main():
    url = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SERVICE_KEY"]
    repeats = int(os.environ.get("REPEATS", "3"))
    days = int(os.environ.get("DAYS", "30"))
    rows = []
    with httpx.Client(timeout=90) as client:
        for count, terms in CASES.items():
            times, codes, last = [], [], ""
            for _ in range(repeats):
                elapsed, response = call(client, url, key, terms, days)
                times.append(round(elapsed, 2))
                codes.append(response.status_code)
                if response.status_code != 200:
                    last = response.text[:80]
            outcome = "ok" if set(codes) == {200} else "FAIL %s %s" % (sorted(set(codes)), last)
            rows.append((count, times, round(statistics.median(times), 2), outcome))
    print("days=%s repeats=%s" % (days, repeats))
    for count, times, median, outcome in rows:
        print("%d criteria  %-28s median %5.2fs  %s" % (count, times, median, outcome))
    if any(row[3] != "ok" for row in rows):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
