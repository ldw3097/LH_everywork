"""Rebuild the 2026-12-25 public supplement from local snapshots (also needs lxml)."""

import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from collections import defaultdict, Counter
from bs4 import BeautifulSoup
from lxml import html
from lh_parsers import hancom
from build_preview_data import ROOT, read_front_matter, SECTION_FORMAT

D = ROOT / "sources/lh-public/collection-2026-12-25"
DOC = ROOT / "design/문서"

REPORT = ROOT / "research/lh-public-inventory"


def clean(s):
    s = re.sub(r"\s+", " ", unicodedata.normalize("NFC", s)).strip()
    s = re.sub(
        r"(?<!\d)0\d{1,2}-\d{3,4}-\d{4}(?!\d)|[\w.\-]+@[\w.\-]+", "(연락처 생략)", s
    )
    return s.replace("[^", "［^").replace("](doc:", "](doc：")


def txt(t):
    return clean(t.get_text(" ", strip=True))


def soup(k):
    return BeautifulSoup((D / (k + ".html")).read_bytes().decode("utf8"), "lxml")


def norm(s):
    return re.sub(r"\s+", "", s).upper()


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()[:14]


def path(p):
    return str(p.resolve().relative_to(ROOT))


def dump(x):
    return json.dumps(x, ensure_ascii=False)


def table(p, head, rows):
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(head)
        w.writerows(rows)


base = {}
byname = defaultdict(list)
for cat in ["업무", "규정", "조직", "사업", "용어", "외부기관"]:
    for p in sorted((DOC / cat).glob("*.md")):
        m, b = read_front_matter(p)
        if m["id"].startswith("pub25_"):
            continue
        base[m["id"]] = m, p, b
        byname[cat, norm(m["title"])].append(m["id"])


def exact(cat, title):
    ids = byname.get((cat, norm(title)), [])
    return ids[0] if len(ids) == 1 else None


# Use full district names or a unique district stem with a project-specific suffix.
stems = defaultdict(set)
for i, (m, p, b) in base.items():
    if m.get("project_role") != "대상":
        continue
    t = norm(m["title"])
    a = re.fullmatch(
        r"([가-힣0-9]{2,})(공공주택지구|택지개발지구|국가산업단지|도시개발지구|일반산업단지|도시첨단산업단지)(조성사업)?",
        t,
    )
    if a:
        stems[a[1] + a[2]].add(i)
        if len(a[1]) >= 4 and "산업단지" not in a[2]:
            stems[a[1]].add(i)
    if t in ["인천검단", "행정중심복합도시"]:
        stems[t].add(i)
    if t.endswith("블록") and len(t) > 6:
        stems[t].add(i)
strong = {s: next(iter(ids)) for s, ids in stems.items() if len(ids) == 1}
pattern = re.compile(
    "|".join(map(re.escape, sorted(strong, key=lambda s: (-len(s), s))))
)


def projects(title):
    t = norm(title)
    found = []
    for a in pattern.finditer(t):
        name = a[0]
        rest = t[a.end() :]
        if name.endswith(("지구", "산업단지", "블록", "복합도시")) or re.match(
            r"^(?:$|공공주택|지구|택지|도시개발|신도시|[A-Z]{1,2}-?\d|\d+블록|보상|\(공공주택)",
            rest,
        ):
            found.append(strong[name])
    return sorted(set(found))


pages = {}
inventory = []
totals = Counter()


def publish(
    key,
    title,
    source,
    locator,
    summary,
    links,
    sections=None,
    category="자료",
    extra=(),
    record_links=(),
):
    key = "pub25_" + key
    assert key not in pages and key not in base, key
    links = sorted(set(filter(None, links)))
    title = clean(title)
    evidence = {"원문": dict(file=path(D / source), locator=locator)}
    notes = ["[^원문]: 출처 — " + locator + " · 2026-12-25 수집."]
    for n, (file, loc) in enumerate(extra, 1):
        evidence["근거" + str(n)] = dict(file=path(D / file), locator=loc)
        notes.append(f"[^근거{n}]: 출처 — {loc}.")
    meta = dict(id=key, type=category, title=title, related=links, evidence=evidence)
    if record_links:
        meta["record_links"] = record_links

    def prose(s):
        # Keep links and trailing evidence markers inserted by this importer.
        # Text taken from the source itself still passes through clean().
        marker = re.search(r"\[\^근거(\d+)\]$", s)
        note = ""
        if marker and 1 <= int(marker[1]) <= len(extra):
            s, note = s[: marker.start()], marker[0]
        anchor = re.match(r"\[([^\[\]]+)\]\(doc:([a-zA-Z0-9_-]+)\)", s)
        if anchor and (anchor[2] in base or anchor[2] in pages):
            tail = clean(s[anchor.end() :])
            s = f"[{clean(anchor[1])}](doc:{anchor[2]})" + (" " + tail if tail else "")
        else:
            s = clean(s)
        s += note
        return "항목 · " + s if SECTION_FORMAT.search(s) else s

    body = [
        "---",
        *(f"{k}: {dump(v)}" for k, v in meta.items()),
        "---",
        "",
        f"# {title}",
        "",
        prose(summary) + "[^원문]",
    ]
    for heading, lines in sections or []:
        lines = list(filter(None, lines))
        if lines:
            body.extend(
                ["", "## " + clean(heading), "", *["- " + prose(x) for x in lines]]
            )
    body.extend(["", "## 각주", "", *notes, ""])
    name = re.sub(r'[/\\:*?"<>|\[\]]', "·", title)[:49]
    p = DOC / category / f"{name} ({key}).md"
    pages[key] = (p, "\n".join(body))
    inventory.append((key, category, title, len(links), source))
    return key


series = {
    "order": ("발주계획", "work_bidding rule_214 org_0036232"),
    "ctr": ("계약정보공개", "work_bidding rule_214 law_public_contract_rules"),
    "free": ("전자수의계약", "work_bidding rule_214 work_contract_committee"),
    "manual": ("수기수의계약", "work_bidding rule_214 work_contract_committee"),
    "comp": (
        "보상공고",
        "compensation work_compensation_program rule_248 law_land_compensation",
    ),
    "apply": (
        "청약플러스 자료실",
        "work_housing_sales_policy work_lease_rental_ops work_land_supply_strategy",
    ),
    "gosi": ("사업지구 고시", "permit rule_332"),
    "43005": ("이사회 회의록", "rule_319 work_board_management work_alio_disclosure"),
    "43006": ("내부·외부 감사결과", "rule_284 work_audit_planning org_0030005"),
    "B1210": ("국회 지적사항", "work_public_assembly_cooperation work_alio_disclosure"),
    "B1220-P2200": (
        "감사원 지적사항",
        "work_audit_planning work_audit_financial rule_284",
    ),
    "B1220-P2300": ("주무부처 지적사항", "work_audit_planning ministry rule_284"),
}
organization_record_kinds = {"order": "발주의뢰부서", "free": "발주의뢰부서", "apply": "담당부서"}
records = defaultdict(dict)


def record(k, num, date, title, details, src, loc, dept=""):
    title = clean(title)
    ids = projects(title)
    org = exact("조직", dept) if dept else None
    row = [k, num, date, title, clean(details), src, loc, ",".join(ids), org or ""]
    if num in records[k]:
        assert records[k][num][2:4] == row[2:4], (row, records[k][num])
        # Multiple contractors can be listed for the same manual contract.
        if k == "manual":
            original = records[k][num]
            original[4] += " / " + row[4]
            original[6] += " · " + src + " " + loc
    else:
        records[k][num] = row


def procurement():
    detail = {
        r["id"]: r["fields"] for r in map(json.loads, (D / "procurement.jsonl").open())
    }
    for k, count in [("order", 4130), ("ctr", 5764), ("free", 854), ("manual", 7750)]:
        for n in range(1, (count + 9) // 10 + 1):
            file = k + (str(n) if n > 1 else "") + ".html"
            s = html.fromstring((D / file).read_bytes().decode())
            for j, r in enumerate(s.xpath("//table")[-1].xpath(".//tr[td]"), 1):
                v = [clean(x.text_content()) for x in r.xpath("./td")]
                a = re.findall("'([^']*)'", r.get("onclick", ""))
                if v == [""]:
                    continue
                num = (
                    a[0] + "_" + a[1]
                    if k in ("free", "ctr")
                    else a[0]
                    if k == "order"
                    else v[0]
                )
                f = detail.get(k + "_" + num, {})
                dep = f.get("발주의뢰부서", "")
                if k == "order":
                    typ, y, m, title, date = v
                    info = [typ, f"예정 {y}년 {m}월"]
                    info.extend(
                        key + " " + val
                        for key, val in f.items()
                        if key.endswith("설계금액") and val
                    )
                else:
                    bid, typ, title, vendor = v[:4]
                    info = [typ, vendor]
                    if k == "manual":
                        date = v[7]
                        info.extend(
                            [
                                "계약금액 " + v[4] + "원",
                                "착공일자 " + v[5],
                                "준공일자 " + v[6],
                            ]
                        )
                    else:
                        assert a[0] == bid and f.get("공고번호", bid) == bid
                        date = v[4]
                        if k == "free":
                            dep = v[5]
                        info.extend(
                            key + " " + f[key]
                            for key in ["계약금액", "계약기간", "낙찰방법"]
                            if f.get(key)
                        )
                if dep:
                    info.append("발주의뢰 " + dep)
                if f.get("계약방법"):
                    info.append(f["계약방법"])
                if f:
                    totals[k + "_detail"] += 1
                record(
                    k,
                    num,
                    date.replace("/", "-"),
                    title,
                    " · ".join(info),
                    file,
                    f"{n}쪽 {j}행",
                    dep,
                )
        assert len(records[k]) == (7682 if k == "manual" else count), (
            k,
            len(records[k]),
        )


def notices():
    for n in range(1, 169):
        k = "55" if n == 1 else "55p" + str(n)
        for row in soup(k).select("tbody tr"):
            v = [txt(td) for td in row.select("td")]
            num = re.search(
                r"goView\d*\(\D*(\d+)", row.select_one("td.txt_left a")["onclick"]
            )[1]
            record(
                "comp",
                num,
                v[3],
                v[2].removeprefix("새글 "),
                v[1],
                k + ".html",
                v[0] + "번",
            )
    for n in range(1, 35):
        k = "234" if n == 1 else "apply" + str(n)
        for row in soup(k).select("table tbody tr"):
            v = [txt(td) for td in row.select("td")]
            record(
                "apply",
                row.select_one("a")["data-id1"],
                v[5].replace(".", "-"),
                v[2],
                v[1] + " · " + v[3],
                k + ".html",
                v[0] + "번",
                v[3],
            )
    for group in ("housing", "land", "industry", "city"):
        for file in sorted(D.glob(group + "[0-9]*.html")):
            doc = html.fromstring(file.read_bytes().decode("cp949"))
            for row in doc.xpath("//tbody/tr[td/a]"):
                date, no, title, org = [
                    clean(td.text_content()) for td in row.xpath("./td")
                ]
                a = row.xpath("./td/a")[0]
                seq = re.search("seq=(\\d+)", a.get("href"))[1]
                record(
                    "gosi",
                    seq,
                    date,
                    a.get("title") or title,
                    no + " · " + org,
                    file.name,
                    "고시번호 " + no,
                )
    assert len(records["comp"]) == 1672 and len(records["apply"]) == 498


def alio():
    files = {
        x["file"].split("_")[1]: x
        for x in json.loads((D / "alio_files.json").read_text())
    }
    findings = {
        x["id"]: x["items"] for x in map(json.loads, (D / "findings.jsonl").open())
    }
    for row in json.loads((D / "alio.json").read_text()):
        code = row["code"]
        no = row["submissionNo"]
        dno = row["disclosureNo"]
        title = row["title"]
        date = row["idate"].replace(".", "-")
        info = ["사유발생일 " + str(row["stDate"] or "미표기")]
        src = "alio.json"
        if dno in files:
            src = files[dno]["file"]
            info.append("공시 " + dno)
            if code == "43005":
                s = BeautifulSoup(
                    "\n".join(v for _, v in hancom.parse(D / src)), "lxml"
                )
                for t in s.select("table"):
                    if "의안" not in norm(txt(t)) or "부서" not in norm(txt(t)):
                        continue
                    for tr in t.select("tr")[1:]:
                        cells = [txt(c) for c in tr.select("td")]
                        if (
                            len(cells) >= 2
                            and re.search(r"\d", cells[0])
                            and len(cells[0]) < 18
                        ):
                            info.append(" / ".join(cells[:3]))
                            totals["안건"] += 1
                    break
            else:
                import fitz

                with fitz.open(D / src) as pdf:
                    info.append(f"감사 원문 {len(pdf)}쪽")
                    for page in pdf:
                        text = page.get_text()
                        hit = re.search(r"제\s*목\s*[:：]?\s*([^\n]{5,95})", text)
                        if hit and "기관" not in hit[1]:
                            info.append(f"{page.number + 1}쪽 " + hit[1])
                            totals["감사제목"] += 1
        elif no in findings:
            src = "findings.jsonl"
            info.extend(x for x in findings[no] if "첨부파일" not in x and len(x) > 6)
        record(code, no, date, title, " · ".join(info), src, "제출번호 " + no)
    totals["상세지적"] = len(findings)


def bundle():
    rows = []
    for k, items in records.items():
        name, related = series[k]
        groups = defaultdict(list)
        for row in items.values():
            typ, num, date, title, details, src, loc, sites, org = row
            scope = sites.split(",")[0] or org or ""
            if (
                k == "gosi" and not scope
            ):  # nationwide reference only, no LH attribution
                rows.append(row + [""])
                continue
            period = (
                date[:4]
                if scope or k not in ("ctr", "free", "order", "manual")
                else date[:7]
            )
            groups[scope, period].append(row)
        indexes = defaultdict(list)
        for (scope, period), group in sorted(groups.items()):
            group.sort(key=lambda r: (r[2], r[1]), reverse=True)
            size = 6 if k.startswith("B") or k == "43005" else 28
            for j in range(0, len(group), size):
                batch = group[j : j + size]
                place = base[scope][0]["title"] + " · " if scope else ""
                caption = (
                    place
                    + name
                    + " · "
                    + period
                    + (" · " + str(1 + j // size) if len(group) > size else "")
                )
                year = period[:4]
                index = "pub25_idx_" + k + "_" + year
                links = {index}
                lines = []
                files = []
                department_links = {}
                for i, (
                    _,
                    num,
                    date,
                    title,
                    details,
                    src,
                    loc,
                    sites,
                    org,
                ) in enumerate(batch, 1):
                    targets = list(filter(None, sites.split(",")))
                    if org and k in organization_record_kinds:
                        department_links.setdefault(org, dict(
                            target=org, kind=organization_record_kinds[k], ref=f"근거{i}"
                        ))
                    elif org:
                        targets.append(org)
                    links.update(targets)
                    if k.startswith(("B", "4")):
                        links.update(topics(title + " " + details))
                    if k == "gosi":
                        agency = authority(details)
                        if agency:
                            links.add(agency)
                    if k == "43005":
                        for dep in details.split(" · "):
                            if " / " in dep:
                                oid = exact("조직", dep.split(" / ")[-1])
                                if oid:
                                    links.add(oid)
                    srcname = (
                        "LH 전자조달"
                        if k in ("ctr", "order", "free", "manual")
                        else "국토교통부 토지이음"
                        if k == "gosi"
                        else "ALIO 한국토지주택공사"
                        if k.startswith(("4", "B"))
                        else "LH"
                    )
                    files.append((src, f"{srcname} {name} · {loc} · {num}"))
                    lines.append(f"{date} · {title} — {details} · {num}[^근거{i}]")
                intro = (
                    f"{srcname} {name} {len(batch)}건을 "
                    + (
                        "등록일"
                        if k == "order"
                        else "계약일"
                        if k in ["free", "manual", "ctr"]
                        else "게시일 또는 고시일"
                    )
                    + " 내림차순으로 정리했다."
                )
                if k == "order":
                    intro += " 예정월과 설계금액은 발주계획 기준이다."
                if k == "manual":
                    intro += " 같은 번호의 업체별 표기는 한 항목에 병기했다. 착공·준공일자는 계약 목록의 기재값이다."
                if k == "gosi":
                    intro += " 제목에 지구명이 나오는 고시이며 시행자나 사업 완료 여부는 개별 고시에서 확인한다."
                if k == "43005":
                    intro += " 부서와 안건은 상정 목록 기준이며 의결 결과와 구분한다."
                if k.startswith("B"):
                    intro += " 지적 내용과 이행 상태는 각 공시 시점 기준이다."
                source = (
                    "procurement.jsonl"
                    if k in ("order", "ctr", "free")
                    else "alio.json"
                    if k.startswith(("4", "B"))
                    else files[0][0]
                )
                key = publish(
                    k + "_" + digest(str((scope, period, j))),
                    caption,
                    source,
                    f"{srcname} {name} · {period} · 아래 각주 식별번호 기준",
                    intro,
                    links,
                    [("내역", lines)],
                    extra=files,
                    record_links=list(department_links.values()),
                )
                indexes[year].append((caption, key, len(batch)))
                for row in batch:
                    rows.append(row + [key])
        for year, entries in indexes.items():
            total = sum(e[2] for e in entries)
            index_links = related.split()
            if k == "order":
                index_links.append("work_annual_procurement_plan")
            if k == "gosi" and any(
                caption.startswith(("남양주왕숙", "하남교산", "고양창릉", "부천대장", "인천계양"))
                for caption, _, _ in entries
            ):
                index_links.append("work_third_newtown_plan")
            publish(
                "idx_" + k + "_" + year,
                f"{year}년 {name} 목록",
                next(iter(items.values()))[5]
                if not k.startswith(("4", "B"))
                else "alio.json",
                f"{srcname} {name} · {year}년 목록과 각 연결 문서의 출처",
                f"{year}년 {name} {total:,}건. 항목을 누르면 날짜, 식별번호와 근거를 확인할 수 있다.",
                index_links,
                [
                    (
                        "자료별 보기",
                        [f"[{t}](doc:{i}) · {n}건" for t, i, n in sorted(entries)],
                    )
                ],
            )
    table(
        REPORT / "공개기록-연결-2026-12-25.tsv",
        "구분 번호 일자 제목 내용 원본 위치 사업ID 조직ID 문서ID".split(),
        rows,
    )


def glossary():
    seen = set()
    laws = [
        (i, norm(m["title"])) for i, (m, _, _) in base.items() if m["type"] == "규정"
    ]
    for p in sorted(D.glob("dict*.html")):
        s = BeautifulSoup(p.read_bytes().decode("cp949"), "lxml")
        for x in s.select("p.number"):
            a = x.parent
            num = re.search(r"termsNo=(\d+)", a["href"])[1]
            title = txt(a.select_one("p.title"))
            body = txt(a.select_one("p.text"))
            if norm(title) in seen or exact("용어", title) or not body:
                continue
            seen.add(norm(title))
            excerpt = re.split(r"(?<=다\.)", body)[0]
            excerpt = excerpt.lstrip("- ") or body
            if len(excerpt) > 550:
                excerpt = excerpt[:540] + "…"
            links = ["pub25_glossary"]
            for i, law in laws:
                if "「" + law + "」" in norm(body):
                    links.append(i)
            publish(
                "term_" + num + "_" + digest(title),
                title,
                p.name,
                "국토교통부 토지이음 용어사전 · " + num + " · " + title,
                excerpt,
                links,
                [("분류", [txt(x.span)])],
                "용어",
            )
    publish(
        "glossary",
        "토지이음 용어사전 이용 안내",
        "dict1.html",
        "국토교통부 토지이음 · 용어사전 전체 목록",
        f"토지이용·건축·도시계획 용어 {len(seen):,}개의 설명 첫 부분을 수록했다. 검색창에서 용어명으로 찾는다. 기존 용어는 원래 문서를 유지했다.",
        "permit law_land_planning work_site term_district_unit_plan".split(),
    )


def criteria():
    data = {
        x["payload"]["docCode"]: x["data"]
        for x in map(json.loads, (D / "lhcs.jsonl").open())
    }
    codes = []
    for p in sorted(D.glob("kc*.json")):
        for x in json.loads(p.read_text())["result"]["tree"]:
            if x["groupType"] != "D":
                continue
            code = x["kcscCd"]
            title = x["groupNm"]
            date = x["rvsnYmd"] or "미표기"
            headings = [
                r["group_title"]
                for r in data.get(code, [])
                if r.get("group_title") and r["cont_level"] == 2
            ]
            links = ["pub25_spec"]
            for word, work in [
                ("콘크리트", "work_site_concrete_inspection"),
                ("토공", "work_site_earthwork_inspection"),
                ("조경", "work_housing_site_landscape"),
                ("안전", "work_safety_planning"),
                ("전기", "work_housing_electric_design"),
                ("품질", "work_cm_quality_plan"),
                ("준공", "work_cm_final_inspection"),
                ("설계변경", "work_cm_field_change"),
                ("소방", "work_housing_fire_design"),
            ]:
                if word in title and not (word == "콘크리트" and "아스팔트콘크리트" in norm(title)):
                    links.append(work)
            codes.append((code, title, date, len(data.get(code, []))))
            publish(
                "kc_" + code.replace(" ", ""),
                code + " · " + title,
                p.name,
                "국가건설기준센터 LHCS · " + code + " · " + date,
                f"LH 전문시방서 {title}. 기준 코드 {code}, 개정일 {date}.",
                links,
                [("주요 항목", [h + "[^근거1]" for h in headings])],
                extra=[("lhcs.jsonl", "국가건설기준센터 본문 · " + code + " · " + date)]
                if headings
                else [],
            )
    table(
        REPORT / "전문시방서-2026-12-25.tsv",
        ["코드", "명칭", "개정일", "본문항목수"],
        sorted(codes),
    )
    publish(
        "spec",
        "LH 전문시방서 코드 찾기",
        "kc80.json",
        "국가건설기준센터 · LH 한국토지주택공사 전문시방서",
        f"국가건설기준센터 LHCS {len(codes)}개 코드를 명칭과 개정일로 찾을 수 있다. 개별 문서에 표시한 항목은 시방서 목차다.",
        "work_quality work_cm_quality_plan work_design_review law_construction_technology".split(),
    )


TOPICS = {
    "기존주택매입": "buy",
    "매입임대": "project",
    "전세임대": "work_lease_rental_ops",
    "매입약정": "work_buy_new_agreement",
    "토지보상": "compensation",
    "용지보상": "compensation",
    "수용재결": "work_compensation_program",
    "대토보상": "work_land_replacement_compensation",
    "수선유지급여": "fix",
    "정보공개": "work_records_disclosure",
    "설계변경": "work_cm_field_change",
    "계약심의": "work_contract_committee",
    "수의계약": "work_bidding",
    "입찰": "work_bidding",
    "준공검사": "work_cm_final_inspection",
    "품질시험": "work_cm_quality_plan",
    "하자보수": "work_housing_defect_policy",
    "분양전환": "work_rental_conversion",
    "경영공시": "work_alio_disclosure",
    "공사감독": "work_cm_supervisor_coordination",
    "전세사기": "work_lease_fraud_support",
    "경영평가": "work_external_performance_assessment",
    "산업단지": "work_industrial_sites",
    "도심복합": "work_downtown_complex",
    "안전보건": "work_safety_planning",
    "임대주택유지보수": "work_rental_repair_contracts",
    "감정평가": "work_land_price_appraisal",
    "주거급여": "term_housing_benefit",
    "주거복지상담": "work_housing_counseling",
    "회계처리": "rule_public_accounting_standard",
    "토지공급": "work_land_supply_strategy",
    "공공분양": "work_housing_sales_policy",
}


def topics(text):
    t = norm(text)
    return {i for word, i in TOPICS.items() if word in t}


agencies = defaultdict(list)


def city_name(name):
    if name in "고양시 과천시 광명시 군포시 남양주시 시흥시 의정부시".split():
        return "경기도 " + name
    return {
        "아산시": "충청남도 아산시",
        "전라북도 전주시": "전북특별자치도 전주시",
    }.get(name, name)


def issuing_city(details):
    name = details.split(" · ")[-1]
    # In a historical notice the issuing gu/gun and the metropolitan city
    # have separate identities. Preserve the name in effect on the notice.
    m = re.match(r"([가-힣]+광역시 [가-힣]+(?:구|군))(?= |$)", name)
    if m:
        return m[1]
    m = re.match(r"((?:[가-힣]+도 )?[가-힣]{2,}(?:시|군|구))(?= |$)", name)
    if m and "지구" not in m[1] and "사업" not in m[1]:
        return city_name(m[1])


def authority(details):
    if details.split(" · ")[-1] == "국토교통부":
        return "ministry"
    if name := issuing_city(details):
        return "pub25_gov_" + digest(name)


def institutions():
    for _, num, date, title, details, src, loc, sites, org in records["gosi"].values():
        if not sites:
            continue
        i = authority(details)
        if i and i != "ministry":
            agencies[i].append((date, title, details, src, num, sites))
    for i, rows in agencies.items():
        dt, t, d, s, n, sites = max(rows)
        name = issuing_city(d)
        publish(
            i[6:],
            city_name(name),
            s,
            "토지이음 고시 목록 · " + n + " · 담당기관",
            f"토지이음의 「{t}」({dt})에 기재된 담당기관은 {d.split(' · ')[-1]}이다. 해당 지구에 관한 고시를 아래 관련 문서에서 확인할 수 있다.",
            ["permit", *sites.split(",")],
            category="외부기관",
        )
    for k, t, b, links in [
        (
            "443",
            "LH주거복지정보",
            "분양·임대주택 신청, 맞춤형 주거지원, 전세임대 및 건설임대 계약·운영 상담을 사업 분야로 안내한다.",
            "work_housing_counseling work_lease_rental_ops work_subsidiary_management",
        ),
        (
            "458",
            "LH E&S",
            "사옥과 부대시설의 기계·전기·방재·건축·조경 시설을 점검·유지관리하며 미화·보안·안내 서비스를 제공한다.",
            "work_office_facilities rule_362 work_subsidiary_management",
        ),
    ]:
        publish(
            "ext_" + k,
            t,
            k + ".html",
            t + " · 사업소개",
            b,
            links.split(),
            category="외부기관",
        )


def duties():
    # Department table has four columns. Never include position or contact.
    directory = ROOT / "sources/lh-public/organization/html"
    evidence = defaultdict(list)
    for i, (m, p, b) in base.items():
        if m["type"] != "조직":
            continue
        files = {x["file"] for x in m.get("evidence", {}).values()} | {
            m.get("source_file", "")
        }
        for file in sorted(files):
            if not file or (ROOT / file).parent != directory:
                continue
            source = ROOT / file
            s = html.fromstring(source.read_bytes().decode("utf8"))
            for tab in s.xpath("//table"):
                if "담당업무" not in tab.text_content():
                    continue
                for n, row in enumerate(tab.xpath(".//tr[td]"), 1):
                    cells = [clean(c.text_content()) for c in row.xpath("./td")]
                    if len(cells) != 4 or norm(cells[0].split("/")[-1]) != norm(
                        m["title"]
                    ):
                        continue
                    duty = cells[2]
                    if not duty or re.search(
                        r"@|\d{2,4}-\d{3,4}-|연락처|휴직|파견중|[가-힣]{2,4}\s*님", duty
                    ):
                        continue
                    for target in sorted(topics(duty)):
                        if base[target][0]["type"] == "업무":
                            evidence[target].append((i, duty, n, file))
    for target, rows in evidence.items():
        # One source per team and function. The text documents the match, not ownership of the whole function.
        byorg = defaultdict(list)
        for i, duty, n, file in rows:
            byorg[i, file].append((duty, n))
        items = []
        extras = []
        for (i, file), v in sorted(byorg.items()):
            m = base[i][0]
            name = m["title"]
            if m.get("parent"):
                name = base[m["parent"]][0]["title"] + " › " + name
            extras.append(
                (
                    "../organization/html/" + Path(file).name,
                    "LH 조직도 · "
                    + name
                    + " · 담당업무 표 "
                    + ", ".join(str(n) for _, n in v)
                    + "행",
                )
            )
            items.append(
                f"[{name}](doc:{i}) — "
                + " / ".join(dict.fromkeys(duty for duty, n in v))
                + f"[^근거{len(extras)}]"
            )
            totals["분장행"] += len(v)
        title = base[target][0]["title"]
        publish(
            "duty_" + target,
            "공개 업무분장 · " + title,
            extras[0][0],
            extras[0][1],
            f"{title} 관련 표현이 나오는 LH 공개 담당업무를 부서별로 묶었다. 표시한 업무 범위는 각 행의 문구에 한정된다.",
            [target, "rule", *[k[0] for k in byorg]],
            [("부서별 담당 범위", items)],
            extra=extras,
        )


def public_guides():
    for k, t, refs in [
        ("0101", "손실보상 개요와 절차", "compensation law_land_compensation"),
        ("0201", "이주자택지 공급", "work_compensation_relocation"),
        ("0202", "주거이전비와 이사비", "work_compensation_relocation"),
        ("0203", "협의양도인", "work_compensation_relocation"),
        ("0204", "생활대책", "work_compensation_relocation"),
        ("0300", "보상 관련 제세금", "compensation"),
        ("0401", "보상 유형별 구비서류", "compensation rule_248"),
    ]:
        s = soup("comp" + k).select_one("#contents_body")
        for tag in s.select("script,style,.tabmenu,form,caption"):
            tag.decompose()
        rows = [txt(r) for r in s.select("tr") if txt(r)]
        for tag in s.select("table"):
            tag.decompose()
        other = txt(s).split("보상상담예약")[-1].split("처리중입니다")[0].strip()
        publish(
            "loss_" + k,
            "LH 보상 안내 · " + t,
            "comp" + k + ".html",
            "LH 손실보상 · " + t,
            "LH 공개 안내의 "
            + t
            + " 항목이다. 개별 사업은 해당 공고의 기준일과 적용 조건을 확인한다.",
            refs.split(),
            [("안내문", [other]), ("구분별 내용", rows)],
        )
    for k in ["comp0402", "comp0402p2"]:
        for a in soup(k).select("a[href*=boardDownload]"):
            n = re.search(r"list_no=(\d+)", a["href"])[1]
            file = "lh" + n + "_" + a["href"].split("seq=")[-1] + ".hwp"
            v = [txt(c) for c in a.find_parent("tr").select("td")]
            publish(
                "form_" + n,
                "보상 서식 · " + v[1],
                file,
                "LH 보상 구비서류 및 양식 · " + v[1] + " · " + n,
                f"{v[2]} 게시된 {v[1]} 한글 서식이다. LH 손실보상 메뉴의 구비서류 및 양식에서 서식명으로 찾는다.",
                ["compensation", "pub25_loss_0401", "rule_248"],
            )
    for k in ["15", "54", "54p2", "54p3"]:
        for a in soup(k).select("#contents_body a.label"):
            q = txt(a)
            answer = txt(a.parent.select_one(".item"))
            links = (
                ["work_records_disclosure", "rule_333"]
                if k == "15"
                else [
                    "compensation",
                    "law_land_compensation",
                    "work_compensation_relocation" if "이주" in q else "rule_248",
                ]
            )
            publish(
                "faq_" + digest(q),
                q,
                k + ".html",
                "LH "
                + ("정보공개" if k == "15" else "손실보상")
                + " 자주 묻는 질문 · "
                + q,
                "LH 답변 — " + answer,
                links,
            )
    for file in D.glob("faq*.html"):
        tr = soup(file.stem).select("table tr")
        q = txt(tr[1]).removeprefix("질의 ")
        publish(
            file.stem,
            "전자조달 FAQ · " + q,
            file.name,
            "LH 전자조달 · " + q,
            "게시 당시 안내("
            + txt(tr[2]).split("등록일시")[-1].split("조회수")[0].strip()
            + ") — "
            + txt(tr[-1]),
            ["work_bidding"],
        )
    for k in range(464, 480):
        title = txt(soup(str(k)).title).split("-LH")[0]
        s = soup(str(k)).select_one("#cntntsView")
        if k in (464, 478):
            refs = ["work_old_newtown_renewal"]
        elif 469 <= k <= 471:
            refs = ["work_downtown_complex", "law_public_housing"]
        elif 472 <= k <= 476:
            refs = ["work_small_urban_renewal"]
        else:
            refs = ["work_neighborhood_improvement" if k == 468 else "work_public_urban_redevelopment", "rule_35"]
            if 465 <= k <= 468:
                refs.append("law_urban_improvement")
        lines = [txt(x) for x in s.select("h3,h4") if txt(x)]
        excerpt = txt(s).split("콘텐츠 만족도")[0]
        if len(excerpt) > 450:
            excerpt = excerpt[:450].rsplit(" ", 1)[0] + "…"
        publish(
            "urban_" + str(k),
            "정비통통 · " + title,
            str(k) + ".html",
            "LH 정비통통 · " + title,
            "안내 발췌 — " + excerpt,
            refs,
            [("안내 항목", lines)],
        )


def jobs():
    import fitz

    work = {
        "경영사무": "work_hq_annual_management_plan work_human_resources",
        "사업관리": "compensation work_lease_policy work_land_price_appraisal",
        "재무/회계": "work_integrated_budget rule_public_accounting_standard",
        "회계": "work_integrated_budget rule_public_accounting_standard",
        "법률": "work_litigation_management",
        "토목": "work_housing_site_landscape work_cm_delivery_mode",
        "도시계획": "work_urban_landscape_policy work_site",
        "조경": "work_landscape work_housing_site_landscape",
        "환경": "work_urban_environment_impact",
        "교통": "work_urban_transport_impact",
        "건축": "work_architecture_design_review work_cm_schedule work_quality",
        "기계": "work_housing_mechanical_design",
        "전기": "work_housing_electric_design",
        "화공": "",
    }
    for a in soup("35").select("a[href*=boardDownload]"):
        n = int(a["href"].split("seq=")[1])
        file = f"file35_571702_{n}.pdf"
        field = txt(a)
        with fitz.open(D / file) as pdf:
            raw = clean(pdf[0].get_text())
        names = list(
            dict.fromkeys(
                x.strip() for x in re.findall(r"○\s*([가-힣· ]{2,20})\s*\(", raw)
            )
        )
        if n == 4:
            names = ["법무지원", "송무"]
        assert names
        label = ("5급 " if n <= 14 else "6급 ") + field
        publish(
            f"job_{n}",
            "직무설명서 · " + label,
            file,
            "LH 채용 직무설명서 · " + label + " · 첫 쪽",
            label
            + " 직무설명서에서 다루는 분야다. 부서의 실제 담당 범위는 조직도와 업무분장에서 확인한다.",
            ["work_employee_recruitment", "pub25_catalog_35", *work[field].split()],
            [("직무 분야", names)],
        )


def resources():
    jobs()

    def page(k, t, summary, refs, sections=None):
        publish(
            "info_" + k, t, k + ".html", "LH · " + t, summary, refs.split(), sections
        )

    page(
        "goal",
        "전사 경영목표 2026~2035",
        "2026년 10월 30일 기준 LH 전사 목표와 중기 전략과제다.",
        "work_hq_annual_management_plan rule_326 work_board_management",
        [
            (
                "전사 목표와 중기 과제",
                [
                    txt(soup("goal").select_one("#contents_body")).split(
                        "처리중입니다"
                    )[0]
                ],
            )
        ],
    )
    page(
        "20",
        "2026년 LH 사업 운영계획",
        "토지 취득 22,230천㎡, 개발 10,797천㎡, 공급 5,435천㎡를 계획했다. 주택 착공 계획은 51,783호다.",
        "work_hq_annual_management_plan work_land_supply_strategy work_housing_sales_policy",
        [
            (
                "주택 공급계획",
                [
                    "영구임대 352호",
                    "행복주택 1,152호",
                    "통합임대 17,092호",
                    "공공분양 33,187호",
                ],
            )
        ],
    )
    page(
        "131",
        "2026년 LH 예산",
        "2026년 1월 2일 게시한 예산이다. 매출액 14,532,113백만원, 영업손실 253,116백만원을 추정했다. 아래 금액의 단위는 백만원이다.",
        "work_integrated_budget work_alio_disclosure work_board_management rule_326",
        [
            (
                t,
                [
                    " · ".join(txt(c) for c in row.select("td,th"))
                    for row in tab.select("tr")[1:]
                ],
            )
            for t, tab in zip(
                ["추정포괄손익계산서", "추정재무상태표", "추정현금흐름표"],
                soup("131").select("table"),
            )
        ],
    )
    page(
        "28",
        "감사위원회 운영과 개최 실적",
        "2025년 감사위원회는 6회 열렸으며 의결안건은 6건, 보고안건은 12건이었다.",
        "work_audit_planning work_board_management rule_349 rule_319",
        [
            (
                "연도 · 개최 횟수 · 의결안건 · 보고안건",
                [
                    " · ".join(txt(c) for c in r.select("th,td"))
                    for r in soup("28").select_one("table").select("tr")[1:]
                ],
            )
        ],
    )
    page(
        "esg",
        "LH 경영공시 항목",
        "LH가 안내하는 공시 항목을 모았다. 기관별 공시에서 한국토지주택공사로 조회할 수 있다.",
        "work_alio_disclosure law_public_institutions org_0036176",
        [
            (
                "공시 항목",
                [
                    txt(a)
                    for a in soup("esg").select("#contents_body a[href*=alio]")
                    if txt(a) and "연구" not in txt(a)
                ],
            )
        ],
    )
    page(
        "90",
        "공공주택 업무처리지침 시행 정보",
        "국토교통부훈령 제1966호의 일부개정일과 시행일은 2026년 7월 3일이다. 국가법령정보센터의 판본 정보다.",
        "ministry work_public_housing_policy law_public_housing permit",
    )
    page(
        "245",
        "아파트 분양 절차 안내",
        "LH청약플러스가 안내하는 분양 절차다.",
        "work_housing_sales_policy work_housing_move_in rule_328",
        [
            (
                "진행 순서",
                [
                    "주택 선택",
                    "입주자저축 가입과 청약 신청자격 확인",
                    "입주자 모집공고 확인",
                    "청약 신청",
                    "입주자 선정",
                    "당첨자 조회",
                    "계약",
                    "입주",
                ],
            )
        ],
    )
    for k, title, source, refs in [
        (
            "44",
            "BIM 적용지침 단지분야",
            "file44_654856_2.hwpx",
            "org_0036988 work_housing_site_landscape work_design_review",
        ),
        (
            "45",
            "공동주택 BIM 적용지침",
            "file45_720539_1.hwpx",
            "org_0036207 work_housing_design_innovation",
        ),
        (
            "322",
            "일상감사 업무에 관한 지침",
            "att322_4.hwpx",
            "org_0030005 work_audit_planning rule_284",
        ),
        (
            "323",
            "2026년도 연간 자체감사계획",
            "att323_5.hwpx",
            "work_audit_planning work_audit_construction work_audit_financial",
        ),
        (
            "248",
            "2026년 지반조사 시방서",
            "att248_3.hwpx",
            "work_design_review work_quality pub25_spec",
        ),
        (
            "140",
            "공공주택지구 지정 절차",
            "att140_1.hwpx",
            "permit law_public_housing term_public_housing_district",
        ),
        (
            "212",
            "개발사업 교통계획 수립 절차",
            "att212_1.hwpx",
            "work_urban_transport_impact permit",
        ),
        (
            "214",
            "신도시 입주 대비 단계별 점검 절차",
            "att214_20915.hwpx",
            "work_housing_move_in handover",
        ),
        (
            "252",
            "경쟁에 의한 건축설계공모 운영지침",
            "att252_20981.hwpx",
            "work_architecture_design_review work_bidding",
        ),
        (
            "202",
            "2026년 공공건축물 공사 발주현황",
            "att202_60771.hwpx",
            "work_bidding work_annual_procurement_plan",
        ),
        (
            "203",
            "2026년 공공건축물 설계 발주정보",
            "att203_21055.hwpx",
            "work_bidding work_architecture_design_review",
        ),
    ]:
        raw = "\n".join(b for _, b in hancom.parse(D / source))
        s = BeautifulSoup(raw, "lxml")
        lines = [
            txt(tr)
            for tr in s.select("tr")
            if txt(tr)
            and not re.search(
                "연락처|담당자|전화번호|@|[0-9]{2,3}-[0-9]{3,4}-|차장|과장|대리 |사원",
                txt(tr),
            )
        ]
        if k in ["44", "45", "248", "252", "322"]:
            lines = list(
                dict.fromkeys(
                    clean(x)
                    for x in s.get_text("\n").splitlines()
                    if re.match(r"^\s*(?:제\s*\d+\s*[장조]|\d+\.\d+\s+)", x)
                    and len(x) < 80
                )
            )[:36]
        if not lines:
            lines = [txt(s)]
        publish(
            "guide_" + k,
            title,
            source,
            "LH 사전정보공표 · " + title,
            "LH가 공개한 " + title + " 원문에서 추린 항목이다.",
            refs.split(),
            [("원문 항목", lines[:50])],
        )
    file = "att289_21102.hwpx"
    raw = "\n".join(b for _, b in hancom.parse(D / file))
    for j, part in enumerate(re.split(r"(?m)(?=^Q\d+[.])", raw)[1:], 1):
        q, _, rest = part.partition("\n")
        s = BeautifulSoup(rest, "lxml")
        answer = txt(s.select_one("table") or s)
        # Sequence of questions in the March 2026 attachment, across sections.
        refs = topics(q)
        if j <= 24:
            refs.add("work_housing_counseling")
            if j in (1, 3, 4, 6, 7, 9, 10):
                refs.add("law_housing_supply_rules")
            if j in (14, 16):
                refs.add("work_rental_conversion")
            if 17 <= j <= 24:
                refs.add("law_housing_benefit")
            if j in (22, 24):
                refs.add("fix")
        else:
            refs.add("compensation")
            if "이주대책" in q:
                refs.add("work_compensation_relocation")
        publish(
            "qa_" + str(j),
            "민원 Q&A · " + q,
            file,
            "LH 유관 민원 주요 Q&A · 2026년 3월 기준 · " + q,
            "LH 답변 — " + answer,
            refs,
        )
    for k in [
        "319",
        "289",
        "322",
        "323",
        "248",
        "252",
        "202",
        "203",
        "43",
        "35",
        "board",
    ]:
        links = {
            "319": "work_records_disclosure",
            "289": "work_housing_counseling",
            "43": "work_quality work_housing_design_innovation work_ready_mix_factory",
            "35": "work_employee_recruitment work_human_resources",
            "board": "work_alio_disclosure rule_270",
        }.get(k, "pub25_guide_" + k)
        name = {
            "319": "고충 및 다수 민원 조사·처리결과",
            "289": "유관 민원 주요 Q&A",
            "43": "주택 기술·품질 매뉴얼과 BIM 도면",
            "35": "채용 분야별 직무설명서",
            "board": "임원추천위원회 회의록",
        }.get(k)
        if not name:
            name = pages["pub25_guide_" + k][0].stem.split(" (pub25_")[0]
        links = links.split()
        lines = []
        files = []
        for j in range(1, 9 if k == "board" else 2):
            for a in soup(k + (str(j) if j > 1 else "")).select(
                "a[href*=boardDownload]"
            ):
                no, seq = re.search(r"list_no=(\d+)&seq=(\d+)", a["href"]).groups()
                prefix = (
                    "lh" + no + "_" + seq
                    if k == "board"
                    else "file" + k + "_" + no + "_" + seq
                    if k in ("35", "43")
                    else "att" + k + "_" + seq
                )
                file = next(D.glob(prefix + ".*"), None)
                if not file:
                    continue
                label = (
                    (("5급" if int(seq) <= 14 else "6급") + " " + txt(a))
                    if k == "35"
                    else a.get("title", txt(a)).removesuffix(" 다운로드")
                )
                files.append(
                    (
                        file.name,
                        "LH · "
                        + name
                        + " · "
                        + label
                        + " · 게시물 "
                        + no
                        + " 첨부 "
                        + seq,
                    )
                )
                lines.append(label + f"[^근거{len(files)}]")
        publish(
            "catalog_" + k,
            name + " 자료 목록",
            k + ".html",
            "LH · " + name,
            f"LH 공개자료에서 확보한 {len(files)}개 첨부의 목록이다.",
            links,
            [("첨부 자료", lines)],
            extra=files,
        )
    tasks = json.loads((D / "guide-files.json").read_text())
    for p in sorted(D.glob("ref*.html")):
        s = soup(p.stem)
        heading = txt(s.select_one("tr")).lstrip("◆ ")
        files = []
        lines = []
        for n, a in enumerate(s.select("a[onclick*=fn_attach_dnload]"), 1):
            prefix = p.stem + "_" + str(n) + "."
            f = next(x for x in tasks if x.startswith(prefix))
            assert (D / f).exists(), f
            label = txt(a) or tasks[f]["download.filename"]
            files.append((f, "LH 전자조달 자료실 · " + heading + " · " + label))
            lines.append(label + f"[^근거{len(files)}]")
        publish(
            p.stem,
            heading,
            p.name,
            "LH 전자조달 자료실 · " + heading,
            "전자조달 자료실의 등록 자료다. 과거 판본은 해당 입찰의 공고일과 적용 기준을 확인한 뒤 참고한다.",
            ["work_bidding", "rule_214", *topics(heading)],
            [("등록 자료", lines)],
            extra=files,
        )


def build(write=False):
    for func in [
        procurement,
        notices,
        alio,
        bundle,
        institutions,
        glossary,
        criteria,
        duties,
        public_guides,
        resources,
    ]:
        func()
        print(func.__name__, len(pages), totals, flush=True)
    anchors = [
        (k, v[0].stem.split(" (pub25_")[0])
        for k, v in pages.items()
        if k.startswith(
            (
                "pub25_idx_",
                "pub25_catalog_",
                "pub25_duty_",
                "pub25_info_",
                "pub25_guide_",
            )
        )
        or k in ("pub25_spec", "pub25_glossary")
    ]
    publish(
        "start",
        "LH 공개자료 길잡이",
        "sources.tsv",
        "LH·ALIO·토지이음·국가건설기준센터 · 2026년 12월 25일 수집 출처표",
        "업무에 필요한 자료를 종류별로 찾을 수 있다. 검색창에 계약번호, 지구명, 고시번호, 감사 제목이나 시방서 코드를 입력해 개별 내역을 찾을 수도 있다.",
        [
            "work_alio_disclosure",
            "work_bidding",
            "compensation",
            "permit",
            "work_audit_planning",
            "work_board_management",
        ],
        [
            (
                label,
                [
                    "[" + t.replace("[", "［").replace("]", "］") + "](doc:" + i + ")"
                    for i, t in sorted(anchors, key=lambda a: a[1])
                    if i.startswith("pub25_" + prefix)
                ],
            )
            for prefix, label in [
                ("duty_", "부서별 업무분장"),
                ("guide_", "지침과 절차"),
                ("catalog_", "서식과 첨부 자료"),
                ("info_", "경영공시와 사업 안내"),
                ("idx_", "연도별 기록"),
                ("spec", "건설기준"),
                ("glossary", "용어"),
            ]
        ],
    )
    import tempfile
    from build_preview_data import parse_body, verify_evidence

    with tempfile.TemporaryDirectory() as temp:
        for i, (p, s) in pages.items():
            f = Path(temp) / p.name
            f.write_text(s)
            m, b = read_front_matter(f)
            if "](doc：" in s or "［^근거" in s:
                raise ValueError(
                    f"{i} 문서 링크 또는 각주가 일반 텍스트로 변환되었습니다."
                )
            _, notes = parse_body(f, b, m["title"])
            verify_evidence(f, m["evidence"], notes, ROOT / "sources/lh-public")
            for target in m["related"]:
                assert target in base or target in pages, (i, target)
    if write:
        assert totals["상세지적"] == 841
        assert sum(totals[k + "_detail"] for k in ["order", "free", "ctr"]) == 10748
        for p, s in pages.values():
            if not p.exists() or p.read_text() != s:
                p.write_text(s)
        table(
            REPORT / "공개자료-등록-2026-12-25.tsv",
            ["문서ID", "구분", "제목", "관련문서수", "대표출처"],
            sorted(inventory),
        )
    print(Counter(row[1] for row in inventory))


if __name__ == "__main__":
    import sys

    build("--write" in sys.argv)
