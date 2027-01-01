"""Build LH statute entries, provision index and provenance from the archived public viewer."""

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict

from build_preview_data import parse_body, read_front_matter, verify_evidence
from fetch_lh_statutes import BASE, DATE, OUT, REP, ROOT, norm
from lh_statute_topics import DESCRIPTIONS, ROUTES, TOPICS
from lxml import html

DOC = ROOT / "design/문서/규정"
CITATIONS = next(REP.glob("규정-인용명-대조후보*"))


def table(f):
    with f.open(encoding="utf-8-sig") as stream:
        return list(csv.reader(stream, delimiter="\t"))


def write_tsv(f, rows):
    with f.open("w", encoding="utf-8-sig") as stream:
        csv.writer(stream, delimiter="\t", lineterminator="\n").writerows(rows)


def flat(t):
    return " ".join(t.split())


def date(s):
    return f"{s[:4]}-{s[4:6]}-{s[6:]}"


def url(seq, ef):
    return BASE + f"/LSW/lsInfoR.do?lsiSeq={seq}&efYd={ef}&ancYnChk=0&chrClsCd=010202"


def serialize(x):
    return json.dumps(x, ensure_ascii=False)


def metadata(meta):
    return (
        "---\n" + "".join(f"{k}: {serialize(v)}\n" for k, v in meta.items()) + "---\n"
    )


def write_doc(p, m, body):
    text = metadata(m) + "\n" + body.strip() + "\n"
    _doc, notes = parse_body(p, body.strip().splitlines(), m["title"])
    if "evidence" in m:
        verify_evidence(p, m["evidence"], notes, ROOT)
    if not p.exists() or text != p.read_text():
        p.write_text(text)


def parse(p):
    data = p.read_bytes()
    h = html.fromstring(data.decode())
    meta = {x.get("id"): x.get("value", "") for x in h.xpath("//input[@id]")[:12]}
    title = meta["lsNm"]
    seq, ef = meta["lsiSeq"], meta["efYd"]
    assert p.stem == f"{seq}-{ef}" and ef <= DATE and meta["nwYnValue"] == "Y", p
    banner = flat(h.get_element_by_id("conTop").text_content())
    alias = re.search(r"약칭\s*[:：]\s*([^)]+)\)", banner)
    prom = banner[banner.find("[시행") :]
    auth = re.search(r"\]\s*\[([^ ]+)", prom)
    arts = []
    mentions = []
    for a in h.xpath('//div[@class="lawcon"]'):
        lab = a.find(".//label")
        if lab is None:
            continue
        heading = flat(lab.text_content())
        num = re.match(r"제\d+조(?:의\d+)?", heading)
        if not num:
            continue
        num = num[0]
        name = heading[len(num) :].strip()
        if name[:1] in ["(", "["] and name[-1:] in [")", "]"]:
            name = name[1:-1]
        if not num.startswith("제") or "삭제" in heading:
            continue
        paras = []
        for para in a.iter("p"):
            text = flat(para.text_content())
            if not text:
                continue
            text = flat(
                re.sub(
                    r"<(?:개정|신설|전문개정|제목개정)[^>]*>|\[(?:전문개정|본조신설|제목개정|조문이동)[^\]]*\]",
                    "",
                    text.removeprefix(heading),
                )
            )
            if text:
                paras.append(text)
        if not paras or paras[0].startswith(("삭제", "[")):
            continue
        for text in paras:
            if "한국토지주택공사" in text:
                mentions.append([num, name, text])
        # Keep an intact paragraph. Never combine a partial condition and its result.
        arts.append(
            [num.strip(), name, paras[0], any("한국토지주택공사" in x for x in paras)]
        )
    if not arts and seq == "264971":
        clause = next(
            flat(i.text_content())
            for i in h.xpath("//p")
            if "2024년 8월 20일을 말한다" in i.text_content()
        )
        arts = [["단일조문", "시행일", clause, False]]
    return dict(
        mentions=mentions,
        id="leg26_" + meta["lsId"],
        title=title,
        seq=seq,
        ef=ef,
        alias=alias[1].strip() if alias else "",
        prom=prom,
        auth=auth[1] if auth else "",
        articles=arts,
        file=str(p.relative_to(ROOT)),
        size=len(data),
        sha=hashlib.sha256(data).hexdigest(),
    )


def index():
    molit = table(OUT / "molit-list.tsv")
    members = {(s, e) for a, s, e, n in molit if e <= DATE}
    old = {
        norm(m["title"]): (m["id"], p)
        for p in DOC.glob("*(law_*.md")
        for m, _ in [read_front_matter(p)]
    }
    rows = []
    for p in sorted(OUT.glob("[0-9]*-*.html")):
        row = parse(p)
        key = norm(row["title"])
        if key in old:
            row["id"] = old[key][0]
        row["molit"] = (row["seq"], row["ef"]) in members
        rows.append(row)
    print(
        len(rows),
        len(members),
        sum(i["molit"] for i in rows),
        [i["title"] for i in rows if not i["articles"]],
        Counter(i["auth"] for i in rows),
    )
    print("기존 미일치", set(old) - {norm(i["title"]) for i in rows})
    print("중복", [x for x, c in Counter(r["id"] for r in rows).items() if c > 1])
    rows.sort(key=lambda row: row["title"])
    return rows


def topic_rules():
    for block in (TOPICS, ROUTES):
        for line in block.strip().splitlines():
            if not line.strip():
                continue
            items = line.split("|")
            n = next(i for i, x in enumerate(items) if re.match("[a-z_]", x))
            yield (
                re.compile("|".join(items[1:n])),
                (
                    items[0],
                    ["work_" + x for x in items[n].split()],
                    items[n + 1],
                    items[n + 2 :],
                ),
            )


MATCH = list(topic_rules())


def classify(row):
    key = norm(row["title"])
    if re.search(
        "항공기|항공운수|조종|이륜자동차|구급차|운항시각|철도차량|자동차부품|택시운송|검사에관한규칙|철도경찰|교통안전공단|도시철도운전|직제|여객기참사",
        key,
    ):
        return (
            "국토부 기타 소관",
            [],
            "해당 기관·업종의 소관 규정이다. 관련 부대시설이나 위탁사업과 연관되는 경우 적용 대상부터 확인한다.",
            [],
        )
    for regex, data in MATCH:
        if regex.search(key):
            return data
    if row["molit"]:
        return (
            "국토부 기타 소관",
            [],
            "연계 시설이나 개별 사업에서 이 법령이 인용되면 소관기관, 행위자와 적용 구역을 확인한다.",
            [],
        )
    return (
        "관련 제도와 인용법령",
        [],
        "개별 사업·사규에서 인용한 용어와 대상자의 자격을 확인한다. 기관이나 직종이 한정된 조문은 공사와의 관계를 먼저 살핀다.",
        [],
    )


def relevant(arts, pref):
    # One result per editorial search term. Prefer named LH provisions and avoid repetitive sanctions.
    topics = [
        "적용범위",
        "적용대상",
        "지원대상",
        "시행자",
        "절차",
        "신청",
        "기준",
        "방법",
        "신고",
        "승인",
        "의무",
        "금지",
        "지급",
        "결정",
        "등록",
        "기간",
        "검사",
        "권리",
        "관리",
        "사업",
    ]
    pool = [
        a
        for a in arts
        if a[1]
        and not re.match(
            r"^(목적|정의|용어의 정의|벌칙|과태료|양벌규정|규제의 재검토|권한의 위임|권한의 위탁|재검토기한|고유식별정보|민감정보|과징금|삭제)",
            a[1],
        )
    ]
    picked = []

    def add(a):
        if a not in picked:
            picked.append(a)

    for a in pool:
        if a[3] and len(picked) < 2:
            add(a)
    for word in pref + topics:
        for a in pool:
            if word in norm(a[1]) and a not in picked:
                add(a)
                break
    seen = {a[0] for a in picked}
    picked.extend(a for a in pool if a[0] not in seen)
    return picked or arts


def cite_map():
    titles = {
        norm(m["title"]): (m["id"], m["title"])
        for p in DOC.glob("*.md")
        if re.search(r"\((?:rule(?:_\w+)?|lh_charter)\)", p.stem)
        for m, _ in [read_front_matter(p)]
    }
    allrefs = defaultdict(list)
    for name, count, cites in table(CITATIONS)[1:]:
        for cite in cites.split(" / "):
            title, _, pg = cite.partition(".pdf ")
            if norm(title) in titles:
                reg, title = titles[norm(title)]
                allrefs[norm(name)].append((reg, title, pg))
    return allrefs


def article_title(a):
    return a[0] + ("(" + a[1] + ")" if a[1] else "")


def summary(row):
    topic, works, note, pref = classify(row)
    arts = row["articles"]
    selected = relevant(arts, pref)
    kind = row["auth"]

    def particle(t):
        return "을" if "가" <= t[-1] <= "힣" and (ord(t[-1]) - 44032) % 28 else "를"

    def marked(t):
        return "‘" + t + "’" + particle(t.strip("」)0123456789 ") or t)

    names = list(dict.fromkeys(a[1] for a in selected if a[1]))[:3]
    if norm(row["title"]) in DESCRIPTIONS:
        return DESCRIPTIONS[norm(row["title"])], selected
    if kind == "헌법":
        return (
            "국가의 기본질서와 국민의 기본권, 통치구조를 정한다. 토지 취득·사용과 보상에서는 제23조의 재산권 보장과 공공필요에 따른 수용·사용·제한의 근거를 확인한다.",
            selected,
        )
    if not names:
        return arts[0][2], selected
    title = " · ".join(names[:-1])
    core = (title + " · " if title else "") + names[-1]
    intro = f"{marked(core)} 다루는 {kind}이다."
    purpose = arts[0][2]
    if (
        arts[0][1] == "목적"
        and kind == "법률"
        and purpose.startswith("이 법은 ")
        and purpose.endswith("목적으로 한다.")
        and len(purpose) < 240
    ):
        intro = (
            purpose.removeprefix("이 법은 ").removesuffix("함을 목적으로 한다.")
            + "하기 위한 법률이다."
            if purpose.endswith("함을 목적으로 한다.")
            else purpose
        )
    elif row["title"].endswith(("시행규칙", "시행령")) and len(names) >= 2:
        intro = f"상위 법령의 위임에 따라 {marked(core)} 구체화한다."
    return intro, selected


def labels(row):
    ans = [row["alias"]]
    if row["title"].endswith((" 시행령", " 시행규칙")):
        if row["alias"] and "시행" not in row["alias"]:
            ans = []
    return [x for x in ans if x and norm(x) != norm(row["title"])]


def build(rows):
    names = {norm(i["title"]): i for i in rows}
    assert len(names) == len(rows) == len(set(i["id"] for i in rows))
    assert all(i["articles"] and i["auth"] and "폐지" not in i["prom"] for i in rows)
    old = {read_front_matter(p)[0]["id"]: p for p in DOC.glob("*(law_*.md")}
    works = {
        m["id"]: m["title"]
        for p in (DOC.parent / "업무").glob("*.md")
        for m, _ in [read_front_matter(p)]
    }
    citations = cite_map()
    lookups = table(OUT / "lookups.tsv")
    other = defaultdict(set)
    for q, status, s, e, t in lookups:
        if status == "확보" and norm(q) != norm(t):
            other[norm(t)].add(q)
    seen = Counter()
    src = [
        [
            "문서ID",
            "법령명",
            "국토부 소관",
            "종류",
            "시행일",
            "판본",
            "저장 파일",
            "크기",
            "SHA256",
            "공식 원문",
        ]
    ]
    mentioned = [
        [
            "법령명",
            "시행일",
            "조문",
            "조문명",
            "한국토지주택공사 명칭이 나오는 문단(일부 열거 항목은 상위 항·호와 함께 읽을 것)",
            "문서ID",
            "원문",
        ]
    ]
    articles = [
        [
            "문서ID",
            "법령명",
            "시행일",
            "조문",
            "조문제목",
            "LH 정식명칭 포함",
            "공식 원문",
        ]
    ]
    register = [
        [
            "분야",
            "법령명",
            "약칭",
            "종류",
            "시행일",
            "조문 수",
            "한국토지주택공사 명시 조문",
            "요약",
            "검토 사항",
            "주요 조문",
            "사규 인용 후보",
            "문서ID",
            "공식 원문",
            "업무백과 경로",
        ]
    ]
    by_topic = Counter()
    for row in rows:
        key = norm(row["title"])
        topic, work, note, pref = classify(row)
        by_topic[topic] += 1
        title, doc_id = row["title"], row["id"]
        ef = date(row["ef"])
        source = url(row["seq"], row["ef"])
        src.append(
            [
                doc_id,
                title,
                "국토교통부" if row["molit"] else "",
                row["auth"],
                ef,
                row["seq"],
                row["file"],
                row["size"],
                row["sha"],
                source,
            ]
        )
        for n, t, p, flag in row["articles"]:
            articles.append([doc_id, title, ef, n, t, "명시" if flag else "", source])
        parent = names.get(re.sub("시행(?:령|규칙)$", "", key))
        if parent is row:
            parent = None
        intro, selected = summary(row)
        aliases = labels(row)
        matches = list(
            dict.fromkeys(
                x
                for q in [key] + [norm(t) for t in aliases] + sorted(other[key])
                for x in citations[q]
            )
        )
        lh = [a for a in row["articles"] if a[3]]
        for num, caption, para in row["mentions"]:
            mentioned.append([title, ef, num, caption, para, doc_id, source])
        headings = " · ".join(article_title(a) for a in selected[:8])
        if doc_id in old:
            path = old[doc_id]
            meta, lines = read_front_matter(path)
            base = "\n".join(lines)
            base = re.sub(
                r"\n## 업무별 조문 찾기\n.*?\n## 각주\n",
                "\n## 각주\n",
                base,
                flags=re.S,
            )
            lead, foot = base.split("## 각주")
            foot = foot.split("[^현행조문]:")[0].strip() + "\n"
            intro = lead.strip().split("\n\n")[1].split("[^")[0]
        else:
            path = DOC / (title[:57] + " (" + doc_id + ").md")
            meta = dict(id=doc_id, type="규정", title=title, source_file=row["file"])
            if parent:
                meta["parent"] = parent["id"]
            lead = "# " + title + "\n\n" + intro + "[^현행조문]\n"
            foot = ""
        if "parent" not in meta:
            meta["group"] = "법령/" + topic
        if aliases:
            meta["aliases"] = list(dict.fromkeys(meta.get("aliases", []) + aliases))
        rel = list(
            dict.fromkeys(meta.get("related", []) + work + [x[0] for x in matches])
        )
        if rel:
            meta["related"] = rel
        locator = " · ".join(a[0] for a in selected[:8])
        meta.setdefault("evidence", {})["현행조문"] = dict(
            file=row["file"], locator="시행일 및 본문 " + locator + " 등"
        )
        contents = ["## 업무별 조문 찾기", note]
        if norm(title) in DESCRIPTIONS and intro != DESCRIPTIONS[norm(title)]:
            contents.append(DESCRIPTIONS[norm(title)] + "[^현행조문]")
        if parent:
            contents.append(
                f"같은 법령 체계의 [{parent['title']}](doc:{parent['id']})에서 위임 범위와 적용 대상을 확인한다."
            )
        if work:
            contents.append(
                "관련 업무는 "
                + ", ".join(f"[{works[w]}](doc:{w})" for w in work)
                + "에서 살펴볼 수 있다."
            )
        if lh:
            contents += [
                "## 한국토지주택공사를 명시한 조문",
                "본문에서 공사 명칭이 나오는 조문은 다음과 같다. 인용·정의·특례의 문맥을 함께 확인한다.[^현행조문]",
                "\n".join("- " + article_title(a) + "[^현행조문]" for a in lh),
            ]
        if lh:
            evidence = [
                a
                for a in row["mentions"]
                if len(a[2]) <= 550 and not a[2].startswith("[")
            ]
            if evidence:
                contents += [
                    "## 공사 명칭이 나오는 문단",
                    "열거 항목 하나만 인용된 경우 그 항목을 지배하는 상위 문장과 단서를 함께 읽어야 한다.",
                    "\n".join(
                        "- " + a[0] + " 발췌 — " + a[2] + "[^현행조문]"
                        for a in evidence[:3]
                    ),
                ]
        contents += [
            "## 주요 조문",
            "\n".join(
                "- " + article_title(a) + "[^현행조문]"
                for a in sorted(selected[:8], key=row["articles"].index)
            ),
        ]
        paras = [
            a
            for a in selected
            if 14 <= len(a[2]) <= 285
            and a[2].endswith(("다.", "이다."))
            and not re.search(
                r"다음 (?:각|어느)|다음과 같|다음 중|각 호와 같|\[|ㆍㆍㆍ|\.\.\.", a[2]
            )
            and not a[2].startswith(("②", "③", "④", "1."))
        ]
        if paras:
            contents += [
                "## 조문 발췌",
                "아래는 각 조문의 첫 문단이다. 적용 전에는 이어지는 항·호, 관련 별표와 부칙을 확인한다.",
                "\n".join(
                    "- " + article_title(a) + " — " + a[2] + "[^현행조문]"
                    for a in paras[:2]
                ),
            ]
        if matches:
            contents += [
                "## 사규에서 인용명을 찾은 위치",
                "인용명으로 대조한 후보이다. 인용 당시 조문과 현재 조문의 내용이 같은지는 원문에서 확인한다.",
                "\n".join(f"- [{t}](doc:{i}) PDF {pg}" for i, t, pg in matches),
            ]
        body = (
            lead.strip()
            + "\n\n"
            + "\n\n".join(contents)
            + "\n\n## 각주\n\n"
            + foot
            + f"[^현행조문]: 출처 — 국가법령정보센터, 「{title}」 {row['prom']} 판본 {row['seq']}, 본문 {locator} 등."
        )
        register.append(
            [
                topic,
                title,
                " / ".join(aliases),
                row["auth"],
                ef,
                len(row["articles"]),
                " · ".join(article_title(a) for a in lh),
                intro,
                note,
                headings,
                " / ".join(t + " " + pg for _, t, pg in matches),
                doc_id,
                source,
                str(path.relative_to(ROOT)),
            ]
        )
        write_doc(path, meta, body)
        seen["발췌"] += bool(paras)
        seen["LH 명시 법령"] += bool(lh)
        seen["사규 연결"] += len(matches)
    write_tsv(REP / "한국토지주택공사-명시조문-20261225.tsv", mentioned)
    write_tsv(OUT / "sources.tsv", src)
    write_tsv(REP / "법령-조문색인-20261225.tsv", articles)
    write_tsv(REP / "법령-20261225.tsv", register)
    print(seen, len(articles) - 1, by_topic.most_common(5))
    molit = table(OUT / "molit-list.tsv")
    write_tsv(
        REP / "국토부-시행예정-20261225.tsv",
        [["공포 후 시행예정 법령", "시행예정일", "구분", "판본", "공식 원문"]]
        + sorted(
            [[t, date(e), k, s, url(s, e)] for t, s, e, k in molit if e > DATE],
            key=lambda x: x[1],
        ),
    )


if __name__ == "__main__":
    build(index())
