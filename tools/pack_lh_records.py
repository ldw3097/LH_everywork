"""Write a private, local monthly ZIP of deduplicated LH list metadata for reuse."""

import json
import gzip
import hashlib
from zipfile import ZipFile, ZIP_DEFLATED
from itertools import groupby
from pathlib import Path
import xlrd
from lh_record_collect import ROOT, source


def main():
    p = ROOT.parent
    out = Path(__file__).resolve().parents[1] / "research/open-records-20261226"
    verify = json.loads((out / "integrity.json").read_text(encoding="utf-8"))

    def records(path):
        return json.loads(gzip.decompress(path.read_bytes()))["resultData"]["data"]

    original = {
        v["PRDNNSTRGSTNO"]
        for f in (ROOT / "original").glob("*/*.json.gz")
        for v in records(f)
    }
    sh = xlrd.open_workbook(str(p / "original/original_2024.xls")).sheet_by_index(0)
    extras = {
        sh.cell_value(j, 2): (str(sh.cell_value(j, 1))[:8], sh.cell_value(j, 6), j + 1)
        for j in range(1, sh.nrows)
        if sh.cell_value(j, 2) not in original
    }
    assert (
        len(original) == verify["counts"]["portalOverlap"]
        and len(extras) == verify["counts"]["xlsAdditional"]
    )
    windows = json.loads((ROOT / "windows.json").read_text())
    z = p / "LH_2024-2026_정보목록.zip"
    tmp = z.with_suffix(".zip.partial")
    assert (
        sum(f.stat().st_size for f in p.parents[1].rglob("*") if f.is_file())
        < 8_000_000_000
    )
    counts = {}
    with ZipFile(tmp, "w", ZIP_DEFLATED, compresslevel=4) as archive:
        for month, group in groupby(windows, key=lambda x: x["first"][:7]):
            n = org = 0
            with archive.open(month + ".jsonl", "w") as file:

                def add(dt, uid, title, unit, kind, ref, j):
                    nonlocal n, org
                    assert dt[:6] == month.replace("-", "")
                    obj = dict(
                        date=dt[:8],
                        number=uid,
                        title=title,
                        unit=unit,
                        original=kind,
                        source=ref,
                        row=j,
                    )
                    file.write(
                        (
                            json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
                            + "\n"
                        ).encode("utf8")
                    )
                    n += 1
                    org += int(kind)

                for w in group:
                    for i in range(1, w["pages"] + 1):
                        path = source(w, i)
                        ref = path.relative_to(p).as_posix()
                        for j, v in enumerate(records(path), 1):
                            uid = v["PRDNNSTRGSTNO"]
                            assert uid not in extras
                            add(
                                v["PRDNDT"],
                                uid,
                                v["TITLE"],
                                v.get("UNTBSNM", ""),
                                uid in original,
                                ref,
                                j,
                            )
                for uid, (dt, title, j) in extras.items():
                    if dt[:6] == month.replace("-", ""):
                        add(dt, uid, title, "", True, "original/original_2024.xls", j)
            counts[month] = dict(records=n, original=org)
        assert sum(x["records"] for x in counts.values()) == verify["counts"]["union"]
        assert sum(x["original"] for x in counts.values()) == len(original) + len(
            extras
        )
        archive.writestr("counts.json", json.dumps(counts, indent=2))
        archive.writestr(
            "README.txt",
            """한국토지주택공사 정보목록과 원문정보목록, 2024.01.01~2026.12.26
포털 공개 검색의 일반 정보목록과 원문정보목록을 중복 없이 합치고, 2024년 LH 연간 엑셀에만 있는 2건을 추가한 목록이다. 원문 본문은 포함하지 않는다.
각 월별 파일은 UTF-8 JSON Lines 형식이고 한 줄이 한 기록이다.
date 생산일, number 생성번호, title 문서제목, unit 단위업무명, original 원문정보목록 포함 여부, source 로컬 원본 상대경로, row 행 번호(1부터)
original이 true인 기록은 원문정보목록 포함을 뜻하며 본문 열람 가능 여부를 보증하지 않는다.
제목에 개인정보가 포함될 수 있으므로 개발용 원본으로 관리하고 앱에 그대로 배포하지 않는다.
""".encode("utf-8-sig"),
        )
    with ZipFile(tmp) as check:
        assert not check.testzip() and len(check.namelist()) == 38
    with tmp.open("rb") as stream:
        digest = hashlib.sha256()
        while data := stream.read(1024 * 1024):
            digest.update(data)
    result = dict(
        file=z.name, size=tmp.stat().st_size, sha256=digest.hexdigest(), months=counts
    )
    tmp.replace(z)
    (out / "monthly-files.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(z, result["size"], result["sha256"])


if __name__ == "__main__":
    main()
