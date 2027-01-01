"""배포된 쟁점과 보관 원본을 대조한다. python3 tools/verify_lh_issues.py"""

import csv
import json
import re
from collections import Counter, defaultdict

from build_preview_data import DEFAULT_OUTPUT, RELEASE_PREFIX, ROOT, read_front_matter
from document_history import load_history


def verify():
    raw = DEFAULT_OUTPUT.read_text(encoding="utf-8-sig").strip()
    release = json.loads(raw.removeprefix(RELEASE_PREFIX).removesuffix(";"))
    redirects = release["caseRedirects"]
    docs = release["documents"]
    issues = {k for k, d in docs.items() if d.get("group", "").startswith("실무 쟁점/")}
    assert issues == set(redirects.values())
    assert not (docs.keys() & redirects.keys())
    assert not any(
        d.get("group", "").split("/")[0]
        in ("법령해석례", "중앙부처 1차 해석", "행정심판재결례", "판례")
        for d in docs.values()
    )
    folder = ROOT / "design/문서"
    history = load_history(folder)
    with (ROOT / "research/lh-public-inventory/실무쟁점-출처대응표.tsv").open(
        encoding="utf-8-sig"
    ) as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    assert len(rows) == len(redirects)
    assert {r["기존 ID"]: r["쟁점 ID"] for r in rows} == redirects
    assert {
        read_front_matter(p)[0]["id"]
        for p in (folder / "보관/사례별-근거").glob("*.md")
    } == set(redirects)
    case_types = defaultdict(set)
    numbers = Counter(redirects.values())
    anchors = {}
    edges = {frozenset(edge) for edge in release["references"]}
    for key in issues:
        doc = docs[key]
        anchors[key] = {
            item["ref"]
            for s in doc["sections"]
            for block in s["blocks"]
            for item in block.get("items", [])
            if not item.get("nested") and re.match(r"^\*\*.+ · .+?\*\*", item["text"])
        }
        assert len(anchors[key]) == numbers[key], key
    for row in rows:
        old, current = row["기존 ID"], row["쟁점 ID"]
        case_types[current].add(row["구분"])
        doc = docs[current]
        path = ROOT / row["보관 문서"]
        m = read_front_matter(path)[0]
        assert path == folder / history[old]["Markdown 경로"], old
        assert (
            m["id"] == old
            and m["title"] == row["종전 제목"]
            and doc["title"] == row["쟁점"]
        )
        assert (
            m["source_file"] == row["공개 원본"] and (ROOT / m["source_file"]).is_file()
        )
        assert (
            old in anchors[current] and release["sources"][old]["type"] == "source"
        ), old
        assert {old, row["번호"], m["title"]}.issubset(doc["case_aliases"]), old
        for other in m.get("related", []):
            target = redirects.get(other, other)
            assert current == target or frozenset([current, target]) in edges, (
                old,
                target,
            )
    print(
        release["release"]["id"],
        len(rows),
        "사례",
        len(issues),
        "쟁점",
        sum(n > 1 for n in numbers.values()),
        "복수 출처",
        sum(len(v) > 1 for v in case_types.values()),
        "복수 유형",
    )
    print(Counter(row["구분"] for row in rows))


if __name__ == "__main__":
    verify()
