"""Independent count, duplicate and file integrity checks for the local LH snapshot."""

from collections import Counter
from pathlib import Path
import gzip
import json
import hashlib
import xlrd
import numpy as np
from lh_record_collect import ROOT, source
from fetch_lh_record_search import months


def main():
    base = ROOT.parent
    out = Path(__file__).resolve().parents[1] / "research/open-records-20261226"
    windows = json.loads((ROOT / "windows.json").read_text())
    capacity = sum(w["n"] for w in windows)
    idx = np.empty(capacity, dtype=np.int64)
    num = np.empty_like(idx)
    stats = Counter()
    merged = hashlib.sha256()
    originals = {}

    def rows(path):
        raw = path.read_bytes()
        merged.update(
            path.relative_to(base).as_posix().encode("utf8")
            + b"\0"
            + hashlib.sha256(raw).digest()
        )
        stats["files"] += 1
        stats["bytes"] += len(raw)
        return json.loads(gzip.decompress(raw))["resultData"]["data"]

    for path in sorted((ROOT / "original").glob("*/*.json.gz")):
        for v in rows(path):
            nid = v["PRDNNSTRGSTNO"]
            assert nid not in originals
            originals[nid] = v["IDX_KEY"]
    stats["portalOriginals"] = len(originals)
    xls = base / "original/original_2024.xls"
    book = xlrd.open_workbook(str(xls)).sheet_by_index(0)
    excel = set(book.col_values(2, 1))
    extra = excel - set(originals)
    stats["xlsAdditional"] = len(extra)
    stats["xlsMatches"] = len(excel) - len(extra)
    notfound = set(originals)
    years = Counter()
    perMonth = Counter()
    units = set()
    first = last = ""
    n = 0
    for w in windows:
        before = n
        for i in range(1, w["pages"] + 1):
            for v in rows(source(w, i)):
                dt = v["REGDATE"][:8]
                if dt != v["PRDNDT"][:8]:
                    stats["datesDiffer"] += 1
                if not first or first > dt:
                    first = dt
                if dt > last:
                    last = dt
                years[dt[:4]] += 1
                perMonth[dt[:6]] += 1
                uid = v["IDX_KEY"]
                nid = v["PRDNNSTRGSTNO"]
                assert uid and nid and v["GVRNCD"] == "B552555"
                # Distinct hashes prove distinct inputs. A collision would cause the check to fail.
                idx[n] = hash(uid)
                num[n] = hash(nid)
                n += 1
                if nid in originals:
                    assert uid == originals[nid]
                    stats["portalOverlap"] += 1
                    notfound.discard(nid)
                if nid in extra:
                    stats["xlsOverlap"] += 1
                units.add(v.get("UNTBSNM", "").strip().replace("？", "·"))
        assert n - before == w["n"]
    for begin, end in months():
        raw = ROOT / "general" / f"{begin}_{end}" / "001.json.gz"
        assert perMonth[begin.strftime("%Y%m")] == int(
            json.loads(gzip.decompress(raw.read_bytes()))["resultData"]["info"][
                "totalcount"
            ]
        )
    assert n == capacity
    for values in [idx, num]:
        values.sort()
        assert np.all(values[1:] != values[:-1])
    stats["generalDistinct"] = n
    stats["portalOriginalOnly"] = len(notfound)
    stats["union"] = n + len(notfound) + len(extra) - stats["xlsOverlap"]
    report = dict(
        checks="통과",
        counts=stats,
        generalByYear=years,
        first=first,
        last=last,
        monthCount=len(perMonth),
        generalUnits=len(units - {""}),
        portalFileSetSHA256=merged.hexdigest(),
        xls2024SHA256=hashlib.sha256(xls.read_bytes()).hexdigest(),
    )
    (out / "integrity.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(report)


if __name__ == "__main__":
    main()
