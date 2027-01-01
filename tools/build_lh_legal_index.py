"""Build a standalone searchable index with provision headings and source permalinks."""

from collections import defaultdict, Counter
from pathlib import Path
import re
import json
from import_lh_statutes import ROOT, REP, OUT, table, write_tsv
from link_lh_legal import load, REPORT, read_front_matter


def master():
    meta = {}
    for x in table(REP / "법령-20261225.tsv")[1:]:
        meta[x[-3]] = [
            "법령",
            x[3],
            x[4],
            x[0],
            x[-2].replace("lsInfoR.do", "lsInfoP.do") + "&efGubun=Y",
        ]
    for x in table(OUT.parent / "legal-20261225-admin/inventory.tsv")[1:]:
        if x[9]:
            meta[x[9]] = ["국토부 행정규칙", x[2] + " " + x[3], x[5], x[7], x[10]]
    for x in table(OUT.parent / "legal-20261225-extras/rules.tsv")[1:]:
        meta[x[0]] = [
            "타 기관 행정규칙",
            x[3],
            x[4].split("]")[0].lstrip("["),
            x[1],
            "https://www.law.go.kr/LSW/admRulLsInfoP.do?admRulSeq=" + x[5],
        ]
    for x in table(OUT.parent / "legal-20261225-cases/cases.tsv")[1:]:
        meta[x[0]] = ["판례", x[3].split()[0], x[3], x[1], x[6]]
    for x in table(REP / "해석례-20261225.tsv")[1:]:
        meta[x[0]] = [
            "행정심판" if x[0].startswith("int26_d") else "법제처 해석례",
            x[3] + " " + x[4],
            x[5],
            x[2],
            x[10],
        ]
    for x in table(REP / "부처해석-20261225.tsv")[1:]:
        meta[x[0]] = ["중앙부처 회신", x[1] + " " + x[3], x[2], x[4], x[8]]
    return meta


def clean(t):
    return re.sub(
        r"\[\^[^\]]+\]", "", re.sub(r"\[([^\]]+)\]\(doc:[^)]+\)", r"\1", t)
    ).strip()


def build():
    docs = load()
    # 원문 검색은 실무 쟁점으로 통합하기 전의 사건번호와 제목을 유지한다.
    for path in (ROOT / "design/문서/보관/사례별-근거").glob("*.md"):
        m, lines = read_front_matter(path)
        docs[m["id"]] = (path, m, "\n".join(lines).strip())
    meta = master()
    assert set(meta) == {
        i
        for i in docs
        if i.startswith(
            ("law_", "leg26_", "adm26_", "jur26_", "ext26_", "int26_", "min26_")
        )
    }
    assert all(
        v[-1].startswith(
            (
                "https://www.law.go.kr/",
                "https://moleg.go.kr/",
                "https://www.moleg.go.kr/",
            )
        )
        for v in meta.values()
    )
    headings = defaultdict(list)
    for i, t, d, n, caption, lh, _ in table(REP / "법령-조문색인-20261225.tsv")[1:]:
        headings[i].append(n + " " + caption + (" 〔LH〕" if lh else ""))
    lhset = {x[5] for x in table(REP / "한국토지주택공사-명시조문-20261225.tsv")[1:]}
    guides = sorted(i for i in docs if re.fullmatch(r"legal26_\d+", i))
    listing = [
        [
            "종류",
            "기관·형식",
            "시행·판단·회신 시점",
            "주제",
            "제목",
            "요약·주요 판단",
            "공식 원문",
            "문서ID",
            "연결 문서ID",
            "업무백과 경로",
        ]
    ]
    data = []
    for i in guides + list(meta):
        p, m, b = docs[i]
        cat, issuer, when, subject, url = meta.get(
            i, ("업무별 안내", "LH 업무백과", "", "실무 검토", "")
        )
        intro = clean(b.split("\n\n")[1])
        if i.startswith("jur26_"):
            intro = clean(b.split("\n\n")[3])
        if i.startswith("int26_d") and "## 재결 주문\n" in b:
            intro += " " + clean(b.split("## 재결 주문\n")[1].strip().split("\n\n")[0])
        if (
            i.startswith("min26_")
            and "## 부처 회답\n" in b
            and not intro.endswith("다.")
        ):
            intro += " " + clean(b.split("## 부처 회답\n")[1].strip().split("\n\n")[0])
        title = m["title"]
        related = m.get("related", [])
        if i in meta:
            listing.append(
                [
                    cat,
                    issuer,
                    when,
                    subject,
                    title,
                    intro,
                    url,
                    i,
                    " ".join(related),
                    str(p.relative_to(ROOT)),
                ]
            )
        data.append(
            [
                i,
                cat,
                issuer,
                when,
                subject,
                title,
                intro if len(intro) <= 620 else intro[:619] + "…",
                url,
                " ".join(m.get("aliases", [])),
                headings.get(i, []),
                int(i in lhset),
            ]
        )
    write_tsv(REPORT, listing)
    template = Path(__file__).with_name("lh_legal_index.html").read_text()
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    out = ROOT / "design/법령-찾기.html"
    out.write_text(
        template.replace("/*INDEX*/", payload)
        .replace("@@COUNT@@", f"{len(meta):,}")
        .replace("@@ART@@", f"{sum(map(len, headings.values())):,}")
    )
    print(len(meta), Counter(x[0] for x in meta.values()), len(lhset), len(guides))


if __name__ == "__main__":
    build()
