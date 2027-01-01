"""Reconcile the office field of each registered complex with the two LH CSVs."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import json
import re

from audit_complexes import SNAPSHOT, NATIONAL_FILE, RENTAL_FILE, office_name, read_csv
from build_preview_data import ROOT, read_front_matter


def reconcile(apply=False):
    docs = ROOT / "design/문서"
    offices = {}
    for path in (docs / "조직").glob("*.md"):
        meta, _ = read_front_matter(path)
        if meta.get("group") in ("지역본부", "특별본부"):
            assert meta["title"] not in offices
            offices[meta["title"]] = meta["id"]
    records = defaultdict(dict)
    for filename in (NATIONAL_FILE, RENTAL_FILE):
        for line, row in read_csv(SNAPSHOT / filename):
            code = row["단지코드"].strip()
            if code == "XXXXXX":
                continue
            label = row.get("지역본부") or row.get("지역본부명")
            records[code.lower()][filename, line] = office_name(label.strip())
    counts = Counter()
    changes = []
    seen = set()
    for path in (docs / "자료").glob("* (complex_*).md"):
        m, _ = read_front_matter(path)
        code = m["id"].removeprefix("complex_")
        if code not in records:
            continue
        assert code not in seen
        seen.add(code)
        by_source = records[code]
        labels = set(by_source.values())
        links = m.get("record_links", [])
        if not links:
            counts["기존 보류 유지"] += 1
            continue
        existing = [x for x in links if x["kind"] == "등록본부"]
        if len(labels) != 1:
            counts["판본 간 불일치"] += 1
            assert not existing, path
            continue
        office = offices.get(next(iter(labels)))
        if not office:
            counts["현행 명칭 불일치"] += 1
            continue
        # Prefer the nationwide file. Keep the original row-specific footnote.
        filename, line = next(iter(by_source))
        ref = next(k for k, e in m["evidence"].items() if Path(e["file"]).name == filename
                   and e["locator"].startswith((f"원본 CSV {line}행", f"원본 CSV {line}~"))
                   and e["locator"].endswith(f"단지코드 {code.upper()}"))
        if existing:
            assert len(existing) == 1 and existing[0]["target"] == office, path
            counts["이미 연결"] += 1
            continue
        links.append(dict(target=office, kind="등록본부", ref=ref))
        assert "record_links" in m, path
        source = path.read_text(encoding="utf-8")
        new, n = re.subn("^record_links: .+$", lambda _: "record_links: " +
                        json.dumps(links, ensure_ascii=False), source, flags=re.M)
        assert n == 1, path
        changes.append((path, new))
        counts["추가 대상"] += 1
    assert seen == records.keys()
    print(counts)
    if apply:
        for path, text in changes:
            path.write_text(text, encoding="utf-8")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    reconcile(parser.parse_args().apply)
