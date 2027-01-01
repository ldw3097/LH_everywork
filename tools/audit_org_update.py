"""Compare the two archived releases, counting unique organization connections.

Run python3 tools/audit_org_update.py [--write] to verify the December 27 snapshot.
The historical report is derived from the releases. The editor uses only Markdown.
"""
import argparse
import csv
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from build_preview_data import ROOT, RELEASE_PREFIX


def snapshot(version):
    archive = ROOT / f"design/data/배포/{version}.js.zst"
    raw = subprocess.check_output(["zstd", "-dc", str(archive)]).decode("utf-8")
    data = json.loads(raw.removeprefix(RELEASE_PREFIX).strip().removesuffix(";"))
    assert data["release"]["id"] == version
    docs = data["documents"]
    offices = {i: d for i, d in docs.items() if d["type"] == "조직" and not d.get("root")}
    edges = defaultdict(lambda: defaultdict(set))
    for channel in ("links", "references", "recordLinks"):
        for left, right, *fields in data[channel]:
            if channel == "links":
                assert fields[-1] in data["sources"]
            if channel == "recordLinks":
                if fields[0] == "등록본부":
                    assert left.startswith("complex_") and right in offices
                    assert fields[1] in data["sources"]
                    edges[right]["등록 단지"].add(left)
                continue
            for a, b in ((left, right), (right, left)):
                if a in offices and docs[b]["type"] in ("업무", "사업", "규정"):
                    edges[a][docs[b]["type"]].add(b)
    return docs, offices, edges


def audit(write):
    old_docs, old, before = snapshot("2026-12-26.1")
    docs, offices, now = snapshot("2026-12-27.1")
    assert not old_docs.keys() - docs.keys()
    assert len(docs.keys() - old_docs.keys()) == 20
    assert len(offices) == 742 and len(old) == 724
    moved = old.keys() - offices.keys()
    assert {docs[i]["type"] for i in moved} == {"자료"} and len(moved) == 2
    children = defaultdict(set)
    for i, d in offices.items():
        if d.get("parent"):
            assert d["parent"] in offices
            children[d["parent"]].add(i)

    def route(i):
        d = offices[i]
        prefix = route(d["parent"]) if d.get("parent") else d["group"].replace("/", " > ")
        return prefix + " > " + d["title"]

    keys = ["업무", "사업", "규정", "등록 단지"]
    rows = [["배포판", "문서 ID", "조직 경로", "이전 판과 비교", "추가된 검색명",
             "직속 하위 조직 수", "하위 조직 중 사업·업무 직접 연결 수", "추가된 본문 절",
             *[col for k in keys for col in (k+" 이전", k+" 현재")],
             "새 업무 연결 ID", "새 사업 연결 ID", "새 규정 연결 ID", "직접 연결 검수"]]
    counts = Counter()
    for i in sorted(offices, key=route):
        d, prior = offices[i], old.get(i, {})
        aliases = sorted(set(d.get("aliases", [])) - set(prior.get("aliases", [])))
        new_titles = [s["title"] for s in d["sections"] if s not in prior.get("sections", [])]
        changed = d != prior or any(before[i][key] != now[i][key] for key in keys)
        state = "신규" if not prior else "변경" if changed else "유지"
        area = route(i).split(" > ")[0]
        counts[state] += 1
        counts["검색명"] += len(aliases)
        counts["지역·특별본부 기존 검수"] += int(bool(prior) and area != "본사")
        new_work = now[i]["업무"] - before[i]["업무"]
        if prior and area != "본사" and new_work:
            counts["지역·특별본부 업무 추가 조직"] += 1
            counts["지역·특별본부 새 업무"] += len(new_work)
        direct = [k for k in keys[:2] if now[i][k]]
        if not direct:
            counts["직접 연결 없음"] += 1
            counts["직접 연결 없는 말단"] += int(not children[i])
        rows.append(["2026-12-27.1", i, route(i), state, " · ".join(aliases), len(children[i]),
                     sum(bool(now[c]["사업"] or now[c]["업무"]) for c in children[i]),
                     " · ".join(new_titles),
                     *[len(s[i][key]) for key in keys for s in (before, now)],
                     *[" ".join(sorted(now[i][k] - before[i][k])) for k in keys[:3]],
                     "·".join(direct) if direct else "업무·사업 직접 연결 없음"])
    print(counts)
    for k in keys:
        for offices_in_version, index in ((old, before), (offices, now)):
            print(k, len(offices_in_version), sum(bool(index[i][k]) for i in offices_in_version),
                  sum(len(index[i][k]) for i in offices_in_version))
    assert counts["지역·특별본부 기존 검수"] == 465
    assert counts["지역·특별본부 새 업무"] == 638
    assert sum(len(now[i]["등록 단지"]) for i in offices) == 6225
    assert "work_industrial_regeneration" not in now["org_0035945"]["업무"]
    assert "project_731474" in now["org_daegu_gyeongbuk_housing_quality2"]["사업"]
    assert "주택품질처" in offices["org_0037224"]["aliases"]
    assert not {d["title"] for d in offices.values()} & {"위례사업본부", "밀양사업단"}
    report = ROOT / "research/lh-public-inventory/조직-반영결과-2026-12-27.tsv"
    if write:
        with report.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f, delimiter="\t", lineterminator="\n").writerows(rows)
    with report.open(encoding="utf-8-sig", newline="") as f:
        assert list(csv.reader(f, delimiter="\t")) == [list(map(str, r)) for r in rows]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    audit(parser.parse_args().write)
