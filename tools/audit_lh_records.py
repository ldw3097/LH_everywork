"""Compare the public LH records against the work wiki. Outputs contain no individual names or raw titles."""

from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import json
import re
import unicodedata
import html
from argparse import ArgumentParser
import xlrd
from fetch_lh_record_search import BASE, months
from lh_record_collect import source

ROOT = BASE.parents[3]
DEST = ROOT / "research/open-records-20261226"
DATA = ROOT / "design/data/공통-배포본.js"


def write(name, obj):
    tmp = DEST / (name + ".new")
    tmp.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp.replace(DEST / name)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def norm(s):
    return re.sub("[^가-힣0-9a-z]", "", unicodedata.normalize("NFKC", s.lower()))


def textparts(d):
    yield d["title"]
    yield from d.get("aliases", [])
    yield d["intro"]
    for section in d["sections"]:
        yield section["title"]
        for b in section["blocks"]:
            for p in b.get("items", [b]):
                yield p["text"]


def fetch_data(path):
    d = json.loads(gzip.decompress(path.read_bytes()))["resultData"]
    assert all(r["GVRNCD"] == "B552555" for r in d["data"])
    return d


def record(r):
    return (r["REGDATE"][:8], r["TITLE"], r.get("UNTBSNM", "").strip())


def audit(mode="sample"):
    complete = mode == "full"
    release = json.loads(
        DATA.read_text(encoding="utf-8").strip().split(" = ", 1)[1].rstrip(";")
    )
    work = {
        k: v
        for k, v in release["documents"].items()
        if v["type"] == "업무" and not v.get("root")
    }
    title = {
        k: "|".join(map(norm, [v["title"], *v.get("aliases", [])]))
        for k, v in work.items()
    }
    body = {k: "|".join(map(norm, textparts(v))) for k, v in work.items()}
    rows = read(DEST / "review.json")
    assert len({r["name"] for r in rows}) == len(rows)
    for r in rows:
        r["related"] = work[r["id"]]["title"]
        r["wordHits"] = {
            t: {
                "title": sum(norm(t) in s for s in title.values()),
                "all": sum(norm(t) in s for s in body.values()),
            }
            for t in r["check"].split()
        }
    pats = [(re.compile(r["pattern"]), re.compile(r.get("requires", ""))) for r in rows]
    days = [Counter() for r in rows]
    counts = [Counter() for r in rows]
    refs = [{} for r in rows]
    monthcounts = defaultdict(Counter)
    units = Counter()
    unitMonths = defaultdict(set)
    unitExamples = {}
    unitSources = defaultdict(Counter)
    stats = Counter()
    matchSets = Counter()

    def match(dt, name, unit, category, loc):
        stats["unique"] += 1
        unit = unit.replace("？", "·")
        if unit:
            units[unit] += 1
            unitMonths[unit].add(dt[:6])
            unitSources[unit][category] += 1
            unitExamples.setdefault(unit, loc)
        else:
            stats["unitMissing"] += 1
        s = re.sub(r"\s+", "", html.unescape(name))
        if not s or re.search("출장비", s):
            stats["excluded"] += 1
            return
        hits = 0
        for i, (pat, scope) in enumerate(pats):
            if pat.search(s) and scope.search(unit + " " + s):
                hits |= 1 << i
                counts[i][category] += 1
                days[i][dt] += 1
                # Source locators for the developer, never copy titles or personal fields to the report.
                refs[i].setdefault(dt[:6], loc)
        if hits:
            matchSets[hits] += 1

    original = {}
    for start, end in months():
        key = str(start)[:7]
        prefix = f"{start}_{end}"
        for cat in ["original", "general"]:
            folder = BASE / cat / prefix
            n = int(fetch_data(folder / "001.json.gz")["info"]["totalcount"])
            monthcounts[key][cat] = n
            if cat == "original":
                prev = len(original)
                for p in range(1, 1 + (n + 49) // 50):
                    f = folder / f"{p:03}.json.gz"
                    res = fetch_data(f)
                    assert n == int(res["info"]["totalcount"])
                    for j, v in enumerate(res["data"], 1):
                        dt, name, unit = record(v)
                        assert dt.startswith(key.replace("-", ""))
                        anchor = v["PRDNNSTRGSTNO"]
                        assert anchor not in original
                        original[anchor] = v["IDX_KEY"]
                        match(
                            dt,
                            name,
                            unit,
                            "원문정보목록",
                            f"search/{cat}/{prefix}/{p:03}.json.gz · {j}행",
                        )
                assert len(original) - prev == n
    excel = BASE.parent / "original/original_2024.xls"
    sh = xlrd.open_workbook(str(excel)).sheet_by_index(0)
    assert [sh.cell_value(0, i) for i in (1, 2, 4, 6)] == [
        "생산일자",
        "생성번호",
        "원문공개여부",
        "문서제목",
    ]
    extra = Counter()
    extraIDs = set()
    for j in range(1, sh.nrows):
        if sh.cell_value(j, 2) not in original:
            extra[sh.cell_value(j, 4)] += 1
            extraIDs.add(sh.cell_value(j, 2))
            match(
                str(sh.cell_value(j, 1))[:8],
                sh.cell_value(j, 6),
                "",
                "엑셀 추가",
                f"original/original_2024.xls · {sh.name} {j + 1}행",
            )
    original_ids = set(original.values())
    windows = read(BASE / "windows.json")
    checked = Counter()
    for row in windows:
        key = row["first"][:7]
        checked[key] += row["n"]
        first = row["first"].replace("-", "")
        last = row["last"].replace("-", "")
        pages = (
            range(1, 1 + row["pages"])
            if mode != "sample"
            else sorted({1, *row["sample"]})
            if row["n"]
            else []
        )
        seen = set()
        for p in pages:
            f = source(row, p)
            if mode == "collected" and not f.exists():
                continue
            data = fetch_data(f)
            assert int(data["info"]["totalcount"]) == row["n"]
            assert int(data["info"]["pageOffset"]) == p
            assert len(data["data"]) == min(50, row["n"] - 50 * (p - 1))
            for j, v in enumerate(data["data"], 1):
                dt, name, unit = record(v)
                assert first <= dt <= last, (first, last, dt)
                uid = v["IDX_KEY"]
                monthcounts[key]["loaded"] += 1
                if uid in seen:
                    stats["duplicates"] += 1
                    continue
                seen.add(uid)
                if uid in original_ids or v["PRDNNSTRGSTNO"] in extraIDs:
                    stats["overlap"] += 1
                    continue
                cat = "일반 정보목록"
                match(dt, name, unit, cat, f"{f.relative_to(BASE.parent)} · {j}행")
        if complete:
            assert len(seen) == row["n"]
    for key, stat in monthcounts.items():
        assert checked[key] == stat["general"]
    for i, r in enumerate(rows):
        c = counts[i]
        dates = days[i]
        r.update(
            count=sum(c.values()),
            years={
                year: sum(n for dt, n in dates.items() if dt.startswith(year))
                for year in ("2024", "2025", "2026")
            },
            sources=dict(c),
            days=len(dates),
            months=len(refs[i]),
            first=min(dates, default=""),
            latest=max(dates, default=""),
            evidence=[refs[i][k] for k in sorted(refs[i])[:3]],
        )
        if r["months"] < 2:
            r["status"] = "판단보류"
    gapMask = sum(1 << i for i, row in enumerate(rows) if row["status"] == "누락후보")
    supplementMask = sum(
        1 << i for i, row in enumerate(rows) if row["status"] == "본문보강"
    )
    stats["gapRecords"] = sum(n for mask, n in matchSets.items() if mask & gapMask)
    stats["supplementRecords"] = sum(
        n for mask, n in matchSets.items() if mask & supplementMask
    )
    stats["both"] = sum(
        n for mask, n in matchSets.items() if mask & gapMask and mask & supplementMask
    )
    stats["allRules"] = sum(matchSets.values())
    sums = Counter()
    for c in monthcounts.values():
        sums.update(c)
    assert stats["unique"] + stats["overlap"] + stats["duplicates"] == sums[
        "loaded"
    ] + sums["original"] + sum(extra.values())
    unitlist = []
    mapping = DEST / "unit-review.json"
    mapping = read(mapping) if mapping.exists() else []
    maps = {r["name"]: r for r in mapping}
    assert len(maps) == len(mapping) and all(
        not r["id"] or r["id"] in work for r in mapping
    )
    if complete:
        assert not set(maps) - set(units)
    for name, n in units.most_common():
        token = norm(name)
        inTitle = [k for k, s in title.items() if token and token in s]
        inBody = [k for k, s in body.items() if token and token in s]
        link = maps.get(name, {"status": "미검토", "id": "", "reason": ""})
        unitlist.append(
            dict(
                **{**link, "name": name},
                n=n,
                months=len(unitMonths[name]),
                sources=unitSources[name],
                evidence=[unitExamples[name]],
                related=work[link["id"]]["title"] if link["id"] else "",
                titleCount=len(inTitle),
                bodyCount=len(inBody),
                examples=(inTitle or inBody)[:3],
            )
        )
    stats.update(sums)
    result = dict(
        release=release["release"]["id"],
        workCount=len(work),
        mode={"full": "전량", "sample": "표본", "collected": "확보분"}[mode],
        releaseHash=sha256(DATA.read_bytes()).hexdigest(),
        unitStatus=Counter(u["status"] for u in unitlist),
        raw2024=sh.nrows - 1,
        extra=extra,
        monthcounts=monthcounts,
        totals=stats,
        units=len(units),
        windows=len(windows),
        classification=Counter(r["status"] for r in rows),
        cases=rows,
    )
    assert sum(u["n"] for u in unitlist) + stats["unitMissing"] == stats["unique"]
    assert (
        stats["gapRecords"] + stats["supplementRecords"] - stats["both"]
        <= stats["allRules"]
        <= stats["unique"] - stats["excluded"]
    )
    assert all(sum(x["years"].values()) == x["count"] for x in rows)
    if complete:
        assert stats["loaded"] == stats["general"] and not stats["duplicates"]
    from lh_record_report import render

    render(result, unitlist, DEST)
    write("analysis.json", result)
    write("units.json", unitlist)
    print({k: v for k, v in result.items() if k not in ("monthcounts", "cases")})
    print(
        [(q["key"], q["count"], q["months"]) for q in rows if q["status"] == "판단보류"]
    )
    return result


if __name__ == "__main__":
    args = ArgumentParser(description=__doc__)
    m = args.add_mutually_exclusive_group()
    m.add_argument("--full", dest="mode", action="store_const", const="full")
    m.add_argument("--collected", dest="mode", action="store_const", const="collected")
    m.add_argument(
        "--watch",
        dest="mode",
        action="store_const",
        const="watch",
        help="Wait for the current collection, refreshing the local audit at 500,000-row intervals.",
    )
    args.set_defaults(mode="sample")
    mode = args.parse_args().mode
    if mode != "watch":
        audit(mode)
    else:
        from lh_record_collect import STATE
        import time
        from datetime import datetime

        milestone = -1
        while True:
            state = read(STATE)
            if state["state"] == "수집 완료":
                audit("full")
                break
            if (
                state["state"] != "수집 중"
                or time.time()
                - datetime.fromisoformat(state["last_update"]).timestamp()
                > 1200
            ):
                audit("collected")
                raise SystemExit("수집이 끝나지 않아 확보분만 분석함")
            current = state["stored_rows"] // 500000
            if current > milestone:
                audit("collected")
                milestone = current
            time.sleep(60)
