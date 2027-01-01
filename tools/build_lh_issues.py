"""Rebuild the issue layer from preserved legal case notes. Dry run without --apply."""

from collections import Counter, defaultdict
import argparse
import csv
import json
import re
from uuid import uuid5, NAMESPACE_URL

from build_preview_data import ROOT, parse_body, read_front_matter, verify_evidence
from issue_appeals import refine
from issue_compensation import GROUPS
from issue_contract import TOPICS as CONTRACT
from issue_evidence import extract_case
from issue_housing import TOPICS as HOUSING
from issue_planning import RULES
from issue_topics import DOMAIN, MERGE, TOPICS, SPECIFIC, FACETS

DOCS = ROOT / "design/문서"
ACTIVE = DOCS / "규정"
ARCHIVE = DOCS / "보관/사례별-근거"
CASE = re.compile(r"\(((?:jur|int|min)26_\w+)\).md$")
SPECIAL = {
    "int26_393137": (
        "인사·임금",
        "국외훈련 가족 항공료와 동거 기간",
        "국외훈련의 기간과 가족이 실제 동거한 기간을 대조한다.",
    ),
}
KINDS = {
    "판례": "법원 판단",
    "법령해석례": "법제처 해석",
    "중앙부처 1차 해석": "중앙부처 회신",
    "행정심판재결례": "행정심판 재결",
}
LABEL = {
    "판례": "판단",
    "법령해석례": "회답 발췌",
    "중앙부처 1차 해석": "회신 발췌",
    "행정심판재결례": "재결",
}


def rules():
    groups = defaultdict(list)
    topic = ""
    for line in (
        SPECIFIC + "\n" + RULES + "\n" + TOPICS + "\n" + CONTRACT + "\n" + HOUSING
    ).splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            topic = line[1:].strip()
            continue
        fields = line.split("|")
        if len(fields) == 4:
            topic = fields.pop(0)
        title, pattern, check = fields
        groups[topic].append((re.compile(pattern.replace("~", "|")), title, check))
    for key, rows in groups.items():
        if rows[-1][0].pattern != ".*":
            raise ValueError(key)
    return groups


def classify(key, x, groups):
    if key in SPECIAL:
        return SPECIAL[key]
    topic = MERGE.get(x["topic"], x["topic"])
    q = re.sub(r"\s", "", x["question"])
    if "가맹" in q and "정보공개서" in q:
        return (
            topic,
            "가맹사업 정보공개서의 등록과 취소",
            "정보공개서의 작성·등록 주체와 등록 거부 또는 취소 사유를 구분한다.",
        )
    # Scope titles first. Only use the underlying facts if the headline is ambiguous.
    for field in [q, x["context"], x["decision"] if x["kind"] == "판례" else ""]:
        if not field:
            continue
        subject = re.sub(r"\s", "", field)
        for rx, title, check in groups[topic][:-1]:
            if rx.search(subject):
                return topic, title, check
    return topic, *groups[topic][-1][1:]


def assign(cases):
    groups = rules()
    issues, mapped = {}, set()
    for g in GROUPS:
        if mapped.intersection(g["ids"]) or set(g["ids"]) - cases.keys():
            raise ValueError(g["title"])
        mapped.update(g["ids"])
        issues[g["title"]] = dict(g, domain="보상과 이주")
    for key, x in cases.items():
        if key in mapped:
            continue
        topic, title, check = classify(key, x, groups)
        title, check = refine(title, x) or (title, check)
        domain = DOMAIN[topic.replace(" ", "")]
        issue = issues.setdefault(
            title,
            dict(
                domain=domain,
                topic=topic,
                title=title,
                summary=check,
                ids=[],
                checks=[],
            ),
        )
        if issue["topic"] != topic or issue["checks"]:
            raise ValueError((title, topic, issue["topic"]))
        issue["ids"].append(key)
    for title, g in issues.items():
        g["id"] = "issue_" + uuid5(NAMESPACE_URL, "lh/issue/" + title).hex[:12]
        g["ids"].sort(
            key=lambda k: (cases[k]["date"][:1].isdigit(), cases[k]["date"], k),
            reverse=True,
        )
    return issues


# 실무 길잡이에서 직접 인용한 사례 중 짧은 사건명만으로 분류되지 않는 질문.
SPECIAL.update(
    {
        "jur26_622009": (
            "분양전환",
            "우선분양전환 자격과 거주 이력",
            "임차권 취득 경위와 입주 및 분양전환 당시의 주택 소유 이력을 대조한다.",
        ),
        "jur26_599609": (
            "주택공급·청약",
            "분양 후 설계변경과 일조·조망",
            "분양 당시 제시된 배치도와 설계변경 이후 세대별 일조·조망의 차이를 확인한다.",
        ),
        "jur26_623715": (
            "지방세",
            "재산세 분리과세와 과세 구분",
            "과세기준일의 토지 이용 현황과 소유 주체를 확인한다.",
        ),
        "jur26_221965": (
            "감정평가",
            "사업 공고와 보상평가의 기준 시점",
            "사업의 공고 내용과 토지 가격에 영향을 준 시점을 대조한다.",
        ),
        "jur26_612843": (
            "하자보수",
            "하자 표본시험과 보수비 산정",
            "표본의 선정 기준과 시험 결과를 적용한 범위를 대조한다.",
        ),
        "jur26_630303": (
            "안전·시설물",
            "안전 전담 임원과 경영책임자의 구별",
            "임원의 직책과 실질적인 안전보건 권한 및 예산 집행 구조를 대조한다.",
        ),
        "jur26_237883": (
            "공사계약",
            "기성금과 공사대금 청구",
            "공사 중단 시점까지의 기성고와 정산 약정을 확인한다.",
        ),
        "int26_428029": (
            "안전·시설물",
            "소규모안전관리계획 수립 대상",
            "공사의 종류와 규모를 계획 수립 대상 범위와 대조한다.",
        ),
        "int26_352521": (
            "임대주택",
            "영구임대 예비입주자 선정",
            "예비입주자 모집 방식과 공급 순위를 확인한다.",
        ),
        "int26_428641": (
            "취득·보상",
            "사업인정 후 재협의와 보상액 재산정",
            "종전의 보상액 산정 및 협의 절차와 사업인정 후 진행한 절차를 대조한다.",
        ),
        "min26_350102_5626": (
            "장기수선",
            "장기수선계획 위반과 과태료",
            "계획에 반영된 공사와 실제 집행 내역, 위반 시점을 대조한다.",
        ),
        "min26_350102_278306": (
            "분양전환",
            "잔여세대 분양전환과 개정법 적용",
            "건설 및 최초 공급 시기, 잔여세대 계약일을 법령의 시행일과 대조한다.",
        ),
        "min26_350134_2959409": (
            "하도급",
            "특허공법의 하도급대금 산정",
            "기술 사용에 관한 협약과 하도급계약의 공사 범위를 대조한다.",
        ),
    }
)
COMPARISONS = {
    "int26_429037": "공람공고 뒤 재개발과 무관한 이유로 구역 밖으로 이사했다가 인가 고시 전에 돌아온 사안이다. 법제처는 해당 세입자를 보상 대상에 포함하지 않았다.",
    "jur26_236817": "대법원은 구 시행규칙상 무상거주자도 세입자에 포함된다고 보았다. 이주 원인의 증명과 관련해 인가 고시일까지 계속 거주했는지를 살폈다.",
    "int26_107555": "협의가 결렬된 뒤 사업인정 고시가 이어진 사안에서 법제처는 먼저 있었던 보상계획 공고일을 기준으로 보았다.",
    "min26_350102_48070": "사업인정 실효 후 시행자가 바뀐 사안에서 국토교통부는 변경고시의 유효성을 전제로 변경고시일을 제시했다.",
    "int26_450377": "재정비촉진사업으로 시행한 재개발에 대해 법제처는 재정비촉진계획 수립을 위한 주민공람 공고일을 기준으로 보았다.",
    "jur26_620455": "구 임대주택법이 적용된 개별계약 입주 사건에서 대법원은 입주 당시 다른 주택을 소유했던 사실과 이후 소유권을 잃은 경위를 구분했다.",
    "jur26_622009": "공공주택 특별법 제50조의3제1항제1호라목이 적용된 사건에서 대법원은 입주 당시 정한 주택 소유 기준을 실제 분양전환 시점에 충족하는지 판단했다.",
}


def clean(s):
    return (
        " ".join(s.split())
        .replace("**", "")
        .replace("[^", "［^")
        .replace("누리집", "홈페이지")
    )


def mark(ids):
    return "".join(f"[^{k}]" for k in ids)


def render(g, cases, metadata, lookup):
    ids = g["ids"]
    aliases, related, evidence, notes = {}, Counter(), {}, []
    summary = g["summary"] + (mark(ids) if g["checks"] else "")
    body = [f"# {g['title']}", "", summary]
    if g["checks"]:
        body += ["", "## 확인할 사항", ""] + ["- " + item for item in g["checks"]]
    compare = [f"- {COMPARISONS[k]}[^{k}]" for k in ids if k in COMPARISONS]
    if compare:
        body += ["", "## 판단이 갈리는 조건", "", *compare]
    rows = defaultdict(list)
    shared = {}
    facets = FACETS.get(g["title"], [])
    for k in ids:
        m, x = metadata[k], cases[k]
        for name in [x["number"], m["title"], x["question"], k]:
            aliases[name] = None
        related.update(
            dict.fromkeys((lookup.get(t, t) for t in m.get("related", [])), 1)
        )
        src = next(iter(m["evidence"].values())).copy()
        if x["basis"] and x["kind"] in ("법령해석례", "판례"):
            src["locator"] = x["citation"].rsplit(", ", 1)[-1].rstrip(".")
        evidence[k] = src
        notes.append(f"[^{k}]: 출처 — {clean(x['citation'])}")
        heading = f"**{x['authority']} {x['number']} · {x['date']}**"
        question = clean(x["question"])
        context, decision, basis = (
            clean(x[n]) for n in ("context", "decision", "basis")
        )
        if k in COMPARISONS:
            question = clean(x["question"])
        elif x["kind"] == "판례" and context:
            question = context
        elif context and (
            "이 사안" in decision
            or "이 경우" in decision
            or len(question) < 25
            or len(context) < len(question) * 2
        ):
            question = context
        row = [
            f"- {heading}  {question}[^{k}]",
            f"  - **{LABEL[x['kind']]}** {decision}[^{k}]",
        ]
        if basis and basis not in decision and x["kind"] in ("판례", "행정심판재결례"):
            row.append(f"  - **이유 발췌** {basis}[^{k}]")
        section = KINDS[x["kind"]]
        if k in WITHDRAWN:
            row[1] = row[1].replace("**회신 발췌**", "**처리 결과**")
        if facets:
            key = re.sub(
                r"\s",
                "",
                " ".join(
                    [x["question"], x["basis"] if x["kind"] == "행정심판재결례" else ""]
                ),
            )
            section = next(
                (name for name, rx in facets if re.search(rx, key)), "그 밖의 적용 사례"
            )
        elif x["kind"] == "행정심판재결례" and len(ids) > 12:
            # Use only the explicit disposition in the case title, never infer success from keywords.
            outcome = m["title"].rsplit(" · ", 1)[-1]
            if outcome in ("인용", "일부인용", "기각", "각하", "일부 인용"):
                section += " · " + outcome
        if k in WITHDRAWN:
            section = "취하로 종결된 질의"
        # 동일한 사건명·주문·이유가 반복되는 재결은 이유를 한 번만 싣는다.
        same = (section, question, decision, basis)
        if x["kind"] == "행정심판재결례" and basis:
            if same in shared:
                first = shared[same]
                rows[section].append(row[0])
                rows[section].append(
                    f"  - **재결** {decision} 같은 이유는 {first['number']} 재결에 함께 실었다.[^{k}]"
                )
                continue
            shared[same] = x
        rows[section].extend(row)
    if "그 밖의 적용 사례" in rows:
        rows["그 밖의 적용 사례"] = rows.pop("그 밖의 적용 사례")
    for section, lines in rows.items():
        body += ["", "## " + section, "", *lines]
    body += ["", "## 각주", "", *notes, ""]
    meta = dict(
        id=g["id"],
        type="규정",
        title=g["title"],
        group=f"실무 쟁점/{g['domain']}/{g['topic']}",
        related=[k for k, n in related.most_common() if k != g["id"]],
        case_ids=ids,
        case_aliases=list(aliases),
        evidence=evidence,
    )
    p = ACTIVE / f"{g['title']} ({g['id']}).md"
    if p.parent != ACTIVE or re.search(r'[<>:"/\\|?*]', p.name):
        raise ValueError(p)
    _, local = parse_body(p, body, g["title"])
    verify_evidence(p, evidence, local, (ROOT / "sources/lh-public").resolve())
    return p, "\n".join(
        ["---", *[f"{k}: {dump(v)}" for k, v in meta.items()], "---", "", *body]
    )


WITHDRAWN = {"min26_350134_" + n for n in ["435978", "2661011", "2686069", "452056"]}


def dump(v):
    return json.dumps(v, ensure_ascii=False)


def guides(lookup, titles):
    for path in ACTIVE.glob("* (legal26_*.md"):
        text = path.read_text(encoding="utf-8")
        changed = re.findall(r"doc:((?:jur|int|min)26_\w+)", text)
        if not changed:
            continue
        ids = dict.fromkeys(lookup[k] for k in changed)
        section = (
            "## 실무 쟁점\n\n"
            + "\n".join(f"- [{titles[i]}](doc:{i})" for i in ids)
            + "\n\n"
        )
        pattern = (
            r"^## (?:법제처 해석|법원 판단|행정심판 재결|중앙부처 회신)\n.*?(?=^## |\Z)"
        )
        text = re.sub(pattern, "", text, flags=re.S | re.M)
        text = text.replace("## 사규와 담당 업무", section + "## 사규와 담당 업무")
        related = read_front_matter(path)[0]["related"]
        text = re.sub(
            "^related: .*$",
            "related: " + dump(list(dict.fromkeys(lookup.get(i, i) for i in related))),
            text,
            flags=re.M,
        )
        yield path, text


def main(apply):
    paths, metadata, cases = {}, {}, {}
    for folder in (ARCHIVE, ACTIVE):
        for p in sorted(folder.glob("*.md")):
            match = CASE.search(p.name)
            if not match:
                continue
            k = match[1]
            m = read_front_matter(p)[0]
            if m["id"] != k or k in paths:
                raise ValueError(p)
            metadata[k], paths[k] = m, p
            cases[k] = dict(**extract_case(p), topic=m["group"].split("/")[-1])
    issues = assign(cases)
    lookup = {k: g["id"] for g in issues.values() for k in g["ids"]}
    titles = {g["id"]: title for title, g in issues.items()}
    if (
        len(titles) != len(issues)
        or set(lookup) != set(paths)
        or sum(len(g["ids"]) for g in issues.values()) != len(paths)
    ):
        raise ValueError("쟁점별 원본 대응 오류")
    output = dict(render(g, cases, metadata, lookup) for g in issues.values())
    output.update(guides(lookup, titles))
    print(
        len(lookup),
        "sources,",
        len(issues),
        "issues,",
        sum(len(g["ids"]) > 1 for g in issues.values()),
        "multi-source,",
        sum(len({cases[k]["kind"] for k in g["ids"]}) > 1 for g in issues.values()),
        "multi-kind",
    )
    print(Counter(x["kind"] for x in cases.values()))
    if not apply:
        return
    previous = set(ACTIVE.glob("* (issue_*.md")) - output.keys()
    if previous:
        raise ValueError(f"기존 쟁점의 연결을 먼저 확인한다. {previous}")
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for p in paths.values():
        if p.parent == ACTIVE:
            p.rename(ARCHIVE / p.name)
    for p, text in output.items():
        p.write_text(text, encoding="utf-8")
    report = ROOT / "research/lh-public-inventory/실무쟁점-출처대응표.tsv"
    with report.open("w", encoding="utf-8-sig", newline="") as fp:
        w = csv.writer(fp, delimiter="\t", lineterminator="\n")
        w.writerow(
            [
                "분야",
                "주제",
                "쟁점",
                "쟁점 ID",
                "구분",
                "기존 ID",
                "기관",
                "번호",
                "일자",
                "종전 제목",
                "공개 원본",
                "보관 문서",
            ]
        )
        for title, g in sorted(issues.items()):
            for k in g["ids"]:
                x = cases[k]
                w.writerow(
                    [
                        g["domain"],
                        g["topic"],
                        title,
                        g["id"],
                        x["kind"],
                        k,
                        x["authority"],
                        x["number"],
                        x["date"],
                        metadata[k]["title"],
                        metadata[k]["source_file"],
                        (ARCHIVE / paths[k].name).relative_to(ROOT),
                    ]
                )
    index = DOCS / "목록.md"
    files = sorted(ACTIVE.glob("*.md"))
    block = [
        f"## 규정 {len(files):,}건",
        "",
        f"법령해석례·중앙부처 1차 해석·행정심판재결례·판례 {len(paths):,}건을 실무 쟁점 {len(issues):,}건으로 묶었다. "
        "[출처 대응표](../../research/lh-public-inventory/실무쟁점-출처대응표.tsv)에서 기존 문서별 연결을 확인할 수 있다.",
        "",
    ] + [f"- [{read_front_matter(p)[0]['title']}](<규정/{p.name}>)" for p in files]
    index.write_text(
        re.sub(
            "^## 규정 .*?(?=^## )",
            lambda _: "\n".join(block) + "\n\n",
            index.read_text(),
            flags=re.M | re.S,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    main(parser.parse_args().apply)
