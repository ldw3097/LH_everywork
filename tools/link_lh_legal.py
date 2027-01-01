"""Cross-index and connect the public law collections after source-specific imports."""

import re
from collections import Counter, defaultdict

from import_lh_statutes import (
    CITATIONS,
    DOC,
    REP,
    ROOT,
    cite_map,
    norm,
    read_front_matter,
    serialize,
    table,
    write_doc,
    write_tsv,
)
from lh_legal_scenarios import GUIDES
from lxml import html

FAMILIES = ("adm26_", "jur26_", "int26_", "min26_", "ext26_")
REPORT = REP / "법령-통합목록-20261225.tsv"


def load():
    docs = {}
    for cat in ["규정", "업무"]:
        for p in (DOC.parent / cat).glob("*.md"):
            m, lines = read_front_matter(p)
            docs[m["id"]] = (p, m, "\n".join(lines).strip())
    return docs


def update_links(p, m, targets):
    old = m.get("related", [])
    new = list(dict.fromkeys(old + targets))
    if old == new:
        return
    m["related"] = new
    s = p.read_text()
    entry = "related: " + serialize(new)
    if "\nrelated: " in s:
        s = re.sub(r"^related: .*$", lambda _: entry, s, flags=re.M, count=1)
    else:
        s = s.replace("\n---\n", "\n" + entry + "\n---\n", 1)
    p.write_text(s)


def getnames(registry):
    names = {}
    for r in registry:
        for x in [r[1], r[2]]:
            if x:
                names[norm(x)] = r[-3]
    return names


def link(docs, names):
    titles = names.copy()
    for i, (p, m, b) in docs.items():
        if i.startswith(("adm26_", "ext26_")):
            titles[norm(m["title"])] = i
    # Use delimiters and provision numbers. Plain substring searches confuse 주택법 with e.g. 임대주택법.
    pattern = re.compile(r"「([^「」\n]{2,85})」")
    bare = re.compile(
        r"(?<![가-힣0-9])("
        + "|".join(re.escape(t) for t in sorted(names, key=lambda x: (-len(x), x)))
        + r")(?=제[0-9]+조)"
    )
    idx = [["인용한 문서", "표시 인용명", "연결 문서", "대조한 명칭", "근거 형태"]]
    for i, (p, m, b) in sorted(docs.items()):
        if not i.startswith(FAMILIES):
            continue
        s = b.partition("## 각주")[0]
        s = re.sub(r"\[[^\]]*\]\(doc:[^)]+\)", "", s)
        if i.startswith(("adm26_", "ext26_", "int26_", "jur26_")):
            raw = ROOT / m["source_file"]
            if raw.suffix == ".html":
                tree = html.fromstring(raw.read_bytes().decode())
                query = (
                    '//div[@class="lawcon"]'
                    if i.startswith(("adm26_", "ext26_"))
                    else '//div[@class="tb_contents"] | //div[@id="conScroll"]'
                )
                s += "\n" + "\n".join(
                    " ".join(e.text_content().split()) for e in tree.xpath(query)
                )
        pairs = {}
        for name in pattern.findall(s):
            k = titles.get(norm(name))
            if k and i != k:
                pairs[k] = (name, "법령명 괄호")
        for name in bare.findall(re.sub(r"[\sㆍ·,]", "", s)):
            k = names.get(name)
            if k and i != k:
                pairs.setdefault(k, (name, "조문 인용"))
        for k, (txt, how) in pairs.items():
            idx.append([i, txt, k, docs[k][1]["title"], how])
        update_links(p, m, sorted(pairs))
    write_tsv(REP / "법령-인용연결-20261225.tsv", idx)
    print("직접인용 대조", len(idx) - 1, len({r[0] for r in idx[1:]}))
    candidates = [["인용명", "사규 수", "판정", "문서ID", "연결 대상", "사규 위치"]]
    cited = cite_map()
    for i, (p, m, b) in docs.items():
        if i.startswith(("adm26_", "ext26_")):
            key = norm(
                re.sub(
                    r"^\((국토교통부|계약예규|행정안전부|조달청)\)\s*", "", m["title"]
                )
            )
            titles.setdefault(key, i)
    for q, c, ref in table(CITATIONS)[1:]:
        key = norm(q)
        target = titles.get(key, "")
        status = "미대조"
        name = ""
        if target:
            p, m, _ = docs[target]
            name = m["title"]
            status = (
                "정식명 일치"
                if norm(name) == key
                else (
                    "약칭 일치"
                    if target.startswith(("law_", "leg26_"))
                    else "발령기관 등 접두사 제외"
                )
            )
            if target.startswith(("adm26_", "ext26_")):
                update_links(p, m, [x[0] for x in cited[key]])
        candidates.append([q, c, status, target, name, ref])
    write_tsv(REP / "법령-인용후보-대조결과-20261225.tsv", candidates)
    print("사규 인용명", Counter(r[2] for r in candidates[1:]))


def guides(docs, names, arts):
    landing = [
        "# LH 법령·판례 실무 길잡이",
        "업무의 판단 순서에 따라 법령과 사규, 국토교통부 훈령·고시, 판결 및 해석·재결 사례를 함께 읽는 안내서다. 업무를 선택하면 우선 확인할 조문과 관련 사례로 이동할 수 있다.",
    ]
    related = []
    number = 0
    for line in GUIDES.strip().splitlines():
        if "|" not in line:
            landing += ["## " + line]
            continue
        number += 1
        title, intro, keys = line.split("|")
        doc_id = f"legal26_{number:02}"
        title = "실무 검토 · " + title
        if "입찰과 계약 변경" in title:
            keys += "".join(
                " " + k
                for k, (_, m, _) in docs.items()
                if k.startswith("ext26_")
                and norm(m["title"]).endswith(
                    ("공사계약일반조건", "정부입찰계약집행기준")
                )
            )
        extras = {
            9: "min26_350102_24220",
            10: "min26_350102_48340",
            11: "min26_350104_423796",
            14: "min26_350102_278310 min26_350102_278306",
            20: "min26_350102_5626",
            22: "min26_350134_2959409",
        }
        if number in extras:
            keys += " " + extras[number]
        landing += ["- [" + title.split(" · ")[1] + "](doc:" + doc_id + ")"]
        related.append(doc_id)
        blocks = ["# " + title, intro]
        refs = []
        sections = defaultdict(list)
        for token in keys.split():
            key, _, numbers = token.partition("@")
            ref = names.get(key, key)
            other = docs[ref][1]
            refs.append(ref)
            label = other["title"].replace("[", "〔").replace("]", "〕")
            text = f"- [{label}](doc:{ref})"
            if numbers:
                nums = [
                    "제" + q.replace("의", "조의") + ("조" if "의" not in q else "")
                    for q in numbers.split(",")
                ]
                text += " — " + " · ".join(n + " " + arts[ref][n] for n in nums)
            heading = (
                "법령과 확인할 조문"
                if ref.startswith(("leg26_", "law_"))
                else "훈령·고시와 예규"
                if ref.startswith(("adm26_", "ext26_"))
                else "법원 판단"
                if ref.startswith("jur26_")
                else "행정심판 재결"
                if ref.startswith("int26_d")
                else "법제처 해석"
                if ref.startswith("int26_")
                else "중앙부처 회신"
                if ref.startswith("min26_")
                else "사규와 담당 업무"
            )
            sections[heading].append(text)
        for h, li in sections.items():
            blocks += ["## " + h, "\n".join(li)]
        blocks += [
            "## 적용 전에",
            "개별 사건의 처분일·공고일·계약일과 적용 법령의 시행일을 대조한다. 각 문서에서 판본과 근거를 확인하고 유사 사례는 당사자 지위, 사실관계, 경과조치가 일치하는 범위에서 참고한다.",
        ]
        meta = dict(
            id=doc_id, type="규정", title=title, parent="legal26_guide", related=refs
        )
        write_doc(DOC / f"{title} ({doc_id}).md", meta, "\n\n".join(blocks))
    landing += [
        "## 자료의 성격과 적용 시점",
        "- 법령과 행정규칙의 수록 기준일은 2026년 12월 25일이다. 사업에 적용할 판본은 처분·공고·계약 당시의 시행일과 부칙으로 정한다.\n- 훈령·예규·고시는 발령기관과 적용 대상, 상위법 위임, 입찰·계약문서 편입 여부를 살핀다. LH가 본문에 언급되더라도 의무·예외·위탁 등 역할은 조문마다 다르다.\n- 판례는 법원과 선고일·사건번호를 확인한다. 법제처 해석과 부처 회신은 당시 질의의 전제에 한정해 읽는다. 행정심판은 각하·기각·인용과 주문의 범위를 구분한다.\n- 법령명이 일치한 문서는 관련 문서에서 서로 찾을 수 있다. 인용된 옛 조문의 내용이 그대로 유효한지는 별도 검토한다.",
    ]
    landing += [
        "## 검색 예시",
        "검색창에 토지보상법 시행규칙, 2025다219022, 공공주택 업무처리지침처럼 법령 약칭·사건번호·지침명을 입력하면 해당 문서로 이동할 수 있다.",
    ]
    title = "LH 법령·판례 실무 길잡이"
    body = "\n\n".join(landing).replace(")\n\n- [", ")\n- [")
    write_doc(
        DOC / f"{title} (legal26_guide).md",
        dict(
            id="legal26_guide",
            type="규정",
            title=title,
            group="법령 안내",
            aliases=["법령 길잡이", "법령 모음", "법령 판례 해석례"],
            related=related,
        ),
        body,
    )
    root = docs["category_rule"][0]
    s = root.read_text()
    if "doc:legal26_guide" not in s:
        s = s.replace(
            "## 기준과 세부 절차",
            "## 업무별 법령과 사례\n\n[LH 법령·판례 실무 길잡이](doc:legal26_guide)에서 주택 공급, 토지 보상, 설계·시공, 계약 등 업무별 조문과 유사 사례를 함께 살펴볼 수 있다.\n\n## 기준과 세부 절차",
        )
        s = s.replace(
            "표시된 판본은 화면 상단의 자료 기준일에 효력이 확인된 판이다.",
            "법령과 사규는 자료 기준일의 수록 판본을 표시한다. 판례·해석례·재결례는 각 사건 당시의 판단을 담고 있다.",
        )
        root.write_text(s)
    print("업무별 안내", number)


def run():
    registry = table(REP / "법령-20261225.tsv")[1:]
    names = getnames(registry)
    docs = load()
    arts = defaultdict(dict)
    for i, _, _, n, t, *_ in table(REP / "법령-조문색인-20261225.tsv")[1:]:
        arts[i][n] = t
    guides(docs, names, arts)
    link(docs, names)


if __name__ == "__main__":
    run()
