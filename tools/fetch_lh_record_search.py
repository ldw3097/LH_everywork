"""LH 홈페이지 연동 공개 목록 검색. 엑셀과 따로 보관하고 공개 검색 건수 단위로 검증한다."""

from pathlib import Path
from datetime import date
import calendar
import requests
import threading
import json
import time
import gzip
import urllib.parse
import random
from concurrent.futures import ThreadPoolExecutor

BASE = (
    Path(__file__).resolve().parents[1]
    / "sources/lh-public/open-records-20261226/search"
)
URL = "https://www.open.go.kr/search/service.do"
LIMIT = 50
ASOF = date(2026, 12, 26)
local = threading.local()


def query(start, end, original, page):
    custom = dict(pubopen="true", GVRNMAPCD="B552555")
    if original:
        custom.update(
            govmType="",
            dsclascd="",
            popularSearch="false",
            partopen="true",
            urtxtYn="Y",
            dlsrcd="1 OR 2 OR 4",
            urtxtFile="true",
        )
    pr = {
        "collection": "PDINFOLIST",
        "index": "PDINFOLIST_@yyyy_Q@",
        "keyword": "",
        "date": {
            "period": "",
            "field": "REGDATE",
            "from": start.strftime("%Y.%m.%d"),
            "to": end.strftime("%Y.%m.%d"),
        },
        "sort": [
            {"field": "REGDATE", "asc": "false"},
            {"field": "[SCORE]", "asc": "false"},
        ],
        "page": {"offset": str(page), "count": LIMIT},
        "fields": {
            "returnFields": "IDX_KEY/CLFPATH/DLSRCD/REGDATE/DEPTCD/DSCLASCD/GVRNCD/GVRNNM/GVRNPATH/DEPTNM/UNTBSNM/URTXT_YN",
            "mergedFields": "",
            "mergedReturnCharCount": 60,
            "returnHighlightFields": "TITLE",
            "facet": None,
        },
        "option": {"operator": "AND", "saveTotalcount": 1},
        "custom": custom,
        "debug": False,
    }
    data = json.dumps(
        dict(
            version="1.1",
            service="FTR",
            module="GvrnService",
            func="getResult",
            firstCall=False,
            param=pr,
        ),
        separators=(",", ":"),
    )
    return (
        URL
        + "?"
        + urllib.parse.quote(urllib.parse.quote(data, safe="~()*!.'-"), safe="*@_+-./")
    )


def fetch(start, end, original, page):
    assert end >= start and (end - start).days <= 31 and 1 <= page <= 999
    out = (
        BASE
        / ("original" if original else "general")
        / f"{start}_{end}"
        / f"{page:03}.json.gz"
    )
    if out.exists():
        return json.loads(gzip.decompress(out.read_bytes()))["resultData"]
    out.parent.mkdir(exist_ok=True, parents=True)
    if not hasattr(local, "s"):
        local.s = requests.Session()
    for trial in range(4):
        time.sleep(0.48 + random.random() * 0.16 + trial * 3)
        try:
            r = local.s.get(query(start, end, original, page), timeout=24)
            if r.status_code in (403, 429):
                raise RuntimeError("rate or access restriction")
            if r.status_code != 200:
                raise ValueError(r.status_code)
            res = json.loads(r.content.strip(b" \t\n\r();"))["resultData"]
            i = res["info"]
            n = int(i["totalcount"])
            if n and (int(i["pageOffset"]) != page or int(i["pagePerNumber"]) != LIMIT):
                raise ValueError(i)
            assert len(res["data"]) == min(LIMIT, max(0, n - LIMIT * (page - 1)))
            assert all(v["GVRNCD"] == "B552555" for v in res["data"])
            tmp = out.with_suffix(".part")
            tmp.write_bytes(
                gzip.compress(r.content.strip(b" \t\n\r();"), compresslevel=5, mtime=0)
            )
            tmp.replace(out)
            return res
        except (requests.RequestException, ValueError, KeyError, AssertionError) as ex:
            print(start, page, type(ex).__name__, str(ex)[:100], flush=True)
    raise RuntimeError((start, page))


def months():
    for y in (2024, 2025, 2026):
        for m in range(1, 13):
            yield (date(y, m, 1), min(ASOF, date(y, m, calendar.monthrange(y, m)[1])))


def get_month(job):
    first, last, orig = job
    d = fetch(first, last, orig, 1)
    print(
        "original" if orig else "general",
        first,
        d["info"]["totalcount"],
        len(d["data"]),
        flush=True,
    )
    return int(d["info"]["totalcount"])


def get_page(job):
    return len(fetch(*job)["data"])


def run():
    jobs = [(s, e, o) for s, e in months() for o in (True, False)]
    with ThreadPoolExecutor(2) as pool:
        counts = list(pool.map(get_month, jobs))
        tasks = [
            (*job, p)
            for job, num in zip(jobs, counts)
            if job[2]
            for p in range(2, 1 + (num + 49) // 50)
        ]
        print("pages", len(tasks), flush=True)
        for i, k in enumerate(pool.map(get_page, tasks), 1):
            if i % 50 == 0:
                print(i, len(tasks), flush=True)


if __name__ == "__main__":
    run()
