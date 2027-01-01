"""Observe all month/window counts and a reproducible cross-section before deep pagination."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from fetch_lh_record_search import BASE, fetch, months
import json
import math
import random
import sys

LOG = BASE / "windows.json"


def split(first, last):
    return [
        (first + timedelta(i), min(first + timedelta(i + 4), last))
        for i in range(0, (last - first).days + 1, 5)
    ]


def window(pair):
    s, e = pair
    d = fetch(s, e, False, 1)
    n = int(d["info"]["totalcount"])
    m = math.ceil(n / 50)
    if m > 999:
        mid = s + (e - s) // 2
        assert e != s
        return window((s, mid)) + window((mid + timedelta(1), e))
    return [
        dict(
            first=s.isoformat(),
            last=e.isoformat(),
            n=n,
            pages=m,
            sample=sorted(
                random.Random("LH26" + s.isoformat()).sample(range(1, m + 1), min(2, m))
            ),
        )
    ]


def read_page(args):
    row, p = args
    return len(
        fetch(
            date.fromisoformat(row["first"]), date.fromisoformat(row["last"]), False, p
        )["data"]
    )


def tasks(rows, full):
    for v in rows:
        for p in v["sample"]:
            yield v, p
    if full:
        for v in rows:
            for p in range(2, v["pages"] + 1):
                if p not in v["sample"]:
                    yield v, p


if __name__ == "__main__":
    with ThreadPoolExecutor(2) as pool:
        intervals = [p for s, e in months() for p in split(s, e)]
        random.Random(26).shuffle(intervals)
        rows = []
        for i, b in enumerate(pool.map(window, intervals)):
            rows += b
            if i % 30 == 0:
                print(i, len(intervals), len(rows), flush=True)
        rows.sort(key=lambda v: v["first"])
        LOG.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(len(rows), sum(v["n"] for v in rows), flush=True)
        for i, n in enumerate(pool.map(read_page, tasks(rows, "--full" in sys.argv))):
            if i % 50 == 0:
                print("loaded", i, flush=True)
