"""Extract traceable work candidates from LH personnel regulations, appendix 6."""

import argparse
from collections import Counter
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import unicodedata

import pymupdf

from build_preview_data import read_front_matter


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "sources/lh-public/rules/원본/735722-1.pdf"
DESTINATION = ROOT / "research/work-expansion/stage1.jsonl"
NUMBER = re.compile(r"^(\d{1,3})\.\s*(\S.*)$")
SUBITEM = re.compile(r"^([가-힣])\.\s*(\S.*)$")
DETAIL = re.compile(r"^(\(?\d{1,3}\)|[①-⑳])\s*(\S.*)$")
LABEL = re.compile(r"^[▷▶▸□○◦]\s*(\S.*)$")
NOTE = re.compile(r"^(?:※|\*|[-–])\s*")
START_PAGES = (29, 49, 68, 99, 141, 171, 186, 190, 192, 205, 207, 208, 261, 267, 274, 281)
GENERIC_CHAPTERS = {12, 13, 14}
# Some topic headings share a numbered list with duties outside their scope.
LAST_DUTY_IN_TOPIC = {
    (4, "도시정비기획팀", "재정비 촉진사업 업무"): 11,
    (4, "도시정비팀", "공공건축물리뉴얼사업(기 추진사업에 한함)"): 10,
    (4, "도심활력주택팀", "생활SOC사업"): 10,
    (16, "도심정비사업팀", "그 외 도시정비사업"): 13,
    (16, "신도시정비팀", "그 외 도시정비사업"): 3,
}


@dataclass(frozen=True)
class Line:
    page: int
    y: float
    x: float
    text: str


@dataclass
class Team:
    chapter: int
    chapter_name: str
    label: str
    lines: list[Line] = field(default_factory=list)
    department: str = ""


def normalize(value):
    value = value.replace("․", "·").replace("‧", "·").replace("･", "·")
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def drawing_rules(page):
    horizontal = set()
    vertical = []
    for drawing in page.get_drawings():
        for kind, *points in drawing["items"]:
            if kind != "l":
                continue
            first, second = points[:2]
            left, right = sorted((first.x, second.x))
            top, bottom = sorted((first.y, second.y))
            if bottom - top < 0.15 and 55 < left < 175 and right - left > 25:
                horizontal.add((round(top, 1), round(left, 1), right))
            if right - left < 0.15 and 80 < left < 175 and bottom - top > 9:
                vertical.append((round(left, 1), top, bottom))
    return sorted(horizontal), vertical


def page_glyphs(page):
    rows = {}
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for glyph in span["chars"]:
                    x, y = glyph["origin"]
                    rows.setdefault(round(y, 1), []).append((x, glyph["bbox"][2], glyph["c"]))
    # Superscript asterisks use a different baseline, typically 5.7 points above their text.
    # Merge those markers into the following textual line, preserving actual footnote lines.
    baselines = sorted(rows)
    for upper, lower in zip(baselines, baselines[1:]):
        marks = "".join(character for _, _, character in rows[upper]).strip()
        if 3 <= lower - upper <= 8 and marks and not marks.strip("*"):
            rows[lower].extend(rows.pop(upper))
    return {y: sorted(set(glyphs)) for y, glyphs in sorted(rows.items())}


def read_column(rows, number, left, right, top, bottom, join_words=True):
    result = []
    for baseline, glyphs in rows.items():
        if not top < baseline < bottom + 0.5:
            continue
        in_column = [glyph for glyph in glyphs if left - 0.05 <= glyph[0] < right - 0.05]
        if not in_column:
            continue
        text = ""
        previous_end = None
        for x, end, character in in_column:
            if join_words and previous_end is not None and x - previous_end > 1.4:
                text += " "
            text += character
            previous_end = end
        if text.strip():
            result.append(Line(number, baseline, in_column[0][0], text.strip()))
    return result


def get_table(page, number):
    horizontal, vertical = drawing_rules(page)
    rows = page_glyphs(page)
    header = next(
        line
        for line in read_column(rows, number, 95, 527, 80, 335)
        if "업무분장내역" in normalize(line.text)
    )
    body = [item for item in horizontal if item[0] >= header.y and item[2] > 500]
    top, _, right = body[0]
    bottom = body[-1][0]
    lengths = Counter()
    for x, y0, y1 in vertical:
        lengths[x] += max(0, min(bottom, y1) - max(top, y0))
    left_team = max((x for x in lengths if 82 <= x <= 103), key=lengths.get)
    left_work = max((x for x in lengths if 140 <= x <= 174), key=lengths.get)
    team_limits = sorted(set(y for y, _, _ in body))
    department_breaks = {
        y for y, x, end in horizontal if top <= y <= bottom and x < left_team - 2 and end >= left_team - 1
    }
    return rows, left_team, left_work, right, team_limits, department_breaks


def load_organizations():
    return {
        data["id"]: data
        for path in sorted((ROOT / "design/문서/조직").glob("*.md"))
        for data, _ in [read_front_matter(path)]
        if data.get("id")
    }


def extract_teams(document, names):
    chapter = 0
    all_teams = []
    departments = []
    department = []
    members = []
    active = None
    trailing = []
    for number in range(START_PAGES[0], document.page_count + 1):
        if number == 260:  # Section 12's notes continue here without a table.
            continue
        page = document[number - 1]
        new_chapter = number in START_PAGES
        if new_chapter:
            chapter += 1
            heading = next(line for line in page.get_text().splitlines() if line.startswith(f"{chapter}. "))
            chapter_name = heading.split(". ", 1)[1].strip()
        rows, left_team, left_work, right, limits, department_breaks = get_table(page, number)
        for index, (top, bottom) in enumerate(zip(limits, limits[1:])):
            left_labels = read_column(rows, number, 59, left_team - 0.45, top, bottom, False)
            center_labels = read_column(rows, number, left_team + 0.3, left_work - 0.45, top, bottom, False)
            main_lines = read_column(rows, number, left_work - 0.4, right + 0.7, top, bottom)
            left_label = "".join(line.text for line in left_labels)
            center_label = "".join(line.text for line in center_labels)
            if not (left_label or center_label or main_lines):
                continue
            is_new_dept = (
                new_chapter
                and index == 0
                or index > 0
                and top in department_breaks
                or index == 0
                and left_label
                and center_label
                and normalize(left_label) in names
            )
            if is_new_dept:
                departments.append((department, members))
                department, members, active = [], [], None
            if left_label:
                department.append(left_label)
            if center_label or active is None:
                deferred = trailing if index == 0 and not new_chapter and main_lines else []
                if deferred and not center_label:
                    deferred = []
                restart = NUMBER.match(deferred[0].text) if deferred else None
                continuation = NUMBER.match(main_lines[0].text) if main_lines else None
                if not (restart and restart[1] == "1" and (not continuation or continuation[1] != "1")):
                    deferred = []
                if deferred and all_teams:
                    del all_teams[-1].lines[-len(deferred) :]
                active = Team(chapter, chapter_name, center_label)
                all_teams.append(active)
                members.append(active)
                active.lines.extend(deferred)
            active.lines.extend(main_lines)
            trailing = main_lines if index == len(limits) - 2 and index > 0 and not center_label else []
    departments.append((department, members))
    for labels, teams in departments:
        for team in teams:
            team.department = "".join(labels).strip()
    return all_teams


def org_chain(organizations, item):
    chain = [item["title"]]
    visited = {item["id"]}
    while item.get("parent") in organizations and item["parent"] not in visited:
        item = organizations[item["parent"]]
        visited.add(item["id"])
        chain.append(item["title"])
    group = item.get("group")
    if group:
        chain.extend(group.split("/"))
    return {normalize(part) for part in chain}


def resolve_org(team, organizations):
    exact_name = normalize(team.label or team.department or team.chapter_name).strip("()")
    department = normalize(team.department)
    chapter = normalize(team.chapter_name)
    plausible = [
        item
        for item in organizations.values()
        if normalize(item["title"]) == exact_name
        or team.chapter == 14
        and item["title"].endswith("주거복지지사")
        or team.chapter == 14
        and item["title"].endswith("권")
    ]
    if team.chapter in GENERIC_CHAPTERS:
        candidates = [item["id"] for item in plausible if "지역본부" in org_chain(organizations, item)]
        return "", candidates
    in_chapter = [item for item in plausible if chapter in org_chain(organizations, item)]
    in_dept = [item for item in in_chapter if department in org_chain(organizations, item)]
    if len(in_dept) == 1:
        return in_dept[0]["id"], []
    if len(in_chapter) == 1 and not in_dept:
        return in_chapter[0]["id"], []
    if len(in_chapter) > 1:
        return "", [item["id"] for item in in_chapter]
    if not in_chapter and department:
        grouped = re.fullmatch(r"(\D+)(\d+(?:·\d+)+)(팀)", exact_name)
        if grouped:
            labels = {f"{grouped[1]}{number}{grouped[3]}" for number in grouped[2].split("·")}
            members = [
                item["id"]
                for item in organizations.values()
                if normalize(item["title"]) in labels
                and {chapter, department} <= org_chain(organizations, item)
            ]
            if len(members) == len(labels):
                return "", members
        parent_matches = [
            item
            for item in organizations.values()
            if normalize(item["title"]) == department and chapter in org_chain(organizations, item)
        ]
        if len(parent_matches) == 1:
            return parent_matches[0]["id"], []
    if team.chapter in {10, 11} and len(plausible) == 1:
        return plausible[0]["id"], []
    return "", []


def append_text(current, line):
    text, pages = current
    pages.append(line.page)
    if text.endswith("소규") and line.text.startswith("모주택정비"):
        return (text + line.text, pages)
    return (f"{text} {line.text}".strip(), pages)


def topic_applies(team, context, number):
    explicit = re.search(r"제\s*(\d+)호부터\s*제\s*(\d+)호까지", context)
    if explicit:
        return int(explicit[1]) <= number <= int(explicit[2])
    end = LAST_DUTY_IN_TOPIC.get((team.chapter, team.label, context))
    return end is None or number <= end


def parse_team(team):
    context = ""
    context_lines = []
    outside_item = []
    item = None
    previous_target = None
    last_indent = 0.0
    for line in team.lines:
        text = line.text
        label = LABEL.match(text)
        number = NUMBER.match(text)
        nested = SUBITEM.match(text) or DETAIL.match(text)
        if label:
            if item:
                yield item
            if outside_item:
                yield make_note(outside_item)
                outside_item = []
            item = None
            previous_target = None
            context = label[1]
            context_lines = [line]
            last_indent = line.x
        elif number and (not item or line.x <= last_indent + 17):
            if item:
                yield item
            if outside_item:
                yield make_note(outside_item)
                outside_item = []
            if not topic_applies(team, context, int(number[1])):
                context = ""
                context_lines = []
            item = {
                "number": number[1],
                "body": (number[2], [line.page]),
                "context": context,
                "context_lines": context_lines,
                "children": [],
                "notes": [],
                "source": [line],
            }
            last_indent = line.x
            previous_target = ("body", None)
        elif item:
            item["source"].append(line)
            if nested:
                item["children"].append((nested[1], (nested[2], [line.page]), line.x))
                previous_target = ("children", len(item["children"]) - 1)
            elif NOTE.match(text):
                item["notes"].append((text, [line.page]))
                previous_target = ("notes", len(item["notes"]) - 1)
            elif previous_target[0] == "children":
                index = previous_target[1]
                marker, current, indent = item["children"][index]
                item["children"][index] = marker, append_text(current, line), indent
            elif previous_target[0] == "notes":
                index = previous_target[1]
                item["notes"][index] = append_text(item["notes"][index], line)
            else:
                item["body"] = append_text(item["body"], line)
        elif context and not outside_item and not NOTE.match(text) and not nested:
            context = f"{context} {text}"
            context_lines.append(line)
        else:
            if outside_item and NOTE.match(text):
                yield make_note(outside_item)
                outside_item = []
            outside_item.append(line)
    if item:
        yield item
    if outside_item:
        yield make_note(outside_item)


GROUP_RULES = (
    (
        r"집단에너지|에너지공급|열배관|열요금|공공지원건축물.*설계|광역교통|환경영향|생태|상하수|폐기물|조경|BRT",
        "국토·도시/기반시설과 환경",
    ),
    (
        r"국유재산|토지비축|리츠|투자유치|공공토지|비축토지|부동산금융|해외|대금회수|토지판매|용지공급|토지공급|토지사용승낙",
        "국토·도시/토지·금융·해외",
    ),
    (r"보상|수용재결|감정평가|지적|명의변경", "국토·도시/토지·금융·해외"),
    (
        r"건설자재|하도급|안전점검|안전관리|산업안전|위험성평가|중대재해|품질시험|자재시험|산재|품질검사|품질점검|품질관리",
        "건설·안전/품질과 현장 안전",
    ),
    (r"회계|세무|법인세|부가가치세|채권발행|종합예산|재무|결산|자금", "경영지원/재무·예산"),
    (r"소송|법률|소청|계약심사|조달|계약체결|계약변경|계약관리|기술자문|하자소송", "경영지원/계약·법무"),
    (r"채용|직원교육|노무|노사|인사|직무교육|교육훈련|연수|급여|후생|퇴직", "경영지원/인사·노무·교육"),
    (r"정보보호|데이터|정보화|시스템|정보자원|전산|AI|디지털|보안|ICT", "경영지원/정보화·정보보호"),
    (
        r"감사|청렴|행동강령|국회|경영평가|경영공시|기록|홍보|언론|사회공헌|나눔펀드|비서|고객만족|총무|경영전략|이사회",
        "경영지원/총무·조직",
    ),
    (r"광역교통|지구계획|택지|개발계획|스마트도시|신도시|도시계획|단지계획", "국토·도시/도시·택지 계획"),
    (
        r"재개발|재건축|도시정비|도시재생|도심복합|도심공공주택복합|가로주택|자율주택|공공기획|소규모정비",
        "국토·도시/지역개발과 도시정비",
    ),
    (r"산업단지|국가산단|산업입지|물류단지|물류기본", "국토·도시/산업·물류 입지"),
    (
        r"장기수선|시설물인계|유지보수|임대자산|주택관리|공동주택관리|건설품질보증|하자관리",
        "주택·주거복지/임대자산·공동주택 관리",
    ),
    (
        r"지원건축물.*임대|입주민|수납|분양전환|임대보증금|건설임대|임대운영|체납|임대료|임대상가",
        "주택·주거복지/건설임대 운영",
    ),
    (
        r"주거급여|마이홈|생활돌봄|마음건강|주거지원|주거서비스|주거복지|매입임대|전세임대|공공전세|매입약정",
        "주택·주거복지/주거복지 지원",
    ),
    (
        r"공공주택.*설계|설계검증|구조설계|설계공모|설계기준|실시설계|BIM",
        "주택·주거복지/공공주택 설계·검증",
    ),
    (r"엘리베이터|승강기|설비|전기|소방|냉난방|신재생|제로에너지", "주택·주거복지/공공주택 설비·전기"),
    (r"공공분양|공공주택|주택공급|분양가격|견본주택|입주자", "주택·주거복지/공공주택 기획·공급"),
    (r"건설|공사|공법|발주|준공|현장|건설기술", "건설·안전/건설사업관리"),
)
DEFAULT_GROUPS = {
    1: "주택·주거복지/주거복지 지원",
    2: "국토·도시/도시·택지 계획",
    3: "주택·주거복지/공공주택 기획·공급",
    4: "국토·도시/지역개발과 도시정비",
    5: "건설·안전/기술과 지원",
    10: "건설·안전/기술과 지원",
    11: "경영지원/인사·노무·교육",
    12: "경영지원/총무·조직",
    13: "국토·도시/도시·택지 계획",
    14: "주택·주거복지/주거복지 지원",
    15: "국토·도시/도시·택지 계획",
    16: "국토·도시/지역개발과 도시정비",
}


def work_group(title, context, team):
    for term in (title, context, team.label, team.department):
        for expression, group in GROUP_RULES:
            if re.search(expression, normalize(term), re.IGNORECASE):
                return group
    return DEFAULT_GROUPS.get(team.chapter, "경영지원/총무·조직")


def clean_title(title):
    title = re.sub(r"[\u00ad\u200b]", "", title)
    title = re.sub(r"\s+", " ", title).strip(" ※*-")
    title = re.sub(
        r"\s*(?:에 대한|에 관한|관련)?\s*(?:다음의|아래의|다음|아래)\s*(?:의)?\s*(?:업무|사항)\s*$",
        "",
        title,
    )
    if len(title) > 110:
        title = title[:108].rsplit(" ", 1)[0].rstrip("·,․‧-")
    return title.rstrip("·,․‧- ")


def heading_context(title, context, team):
    generic = re.match(
        r"^(?:기타|각종|부서|전반|총괄|관련|사업관리|관할|본부 내|자료|정책지원|사업 추진)", title
    )
    subject = clean_title(context)
    if generic and subject and len(subject) < 45 and normalize(subject) not in normalize(title):
        return f"{subject}의 {title}"
    if generic and not subject and team.label and len(title) < 18:
        return f"{team.label}의 {title}"
    return title


def sentence(value):
    value = value.strip()
    return value if value.endswith(("다.", ".", "함", "됨")) else f"{value}."


def division_label(team, organizations, org):
    if org and team.label and normalize(organizations[org]["title"]) == normalize(team.label).strip("()"):
        parent = organizations.get(organizations[org].get("parent"), {})
        return parent.get("title") or team.department
    return team.department


def record(team, item, org, alternatives, department):
    body, _ = item["body"]
    label = item["context"]
    title = (
        heading_context(clean_title(body), label, team)
        or f"{team.label or team.chapter_name} 업무분장 비고"
    )
    source = item["source"]
    first, last = source[0].page, source[-1].page
    scope = " › ".join(dict.fromkeys(part for part in (team.chapter_name, department, team.label) if part))
    pages = f"{first}쪽" if first == last else f"{first}~{last}쪽"
    printed = f"{first - 1}쪽" if first == last else f"{first - 1}~{last - 1}쪽"
    locator = f"별표 6 제{team.chapter}절 {scope}, 항목 {item['number']}, PDF {pages}"
    candidate_kind = "numbered_duty" if item["number"] != "비고" else "scope_note"
    if "같음" in body and (candidate_kind == "scope_note" or len(body) < 60):
        candidate_kind = "delegated_duty_reference"
    role = team.label or department or team.chapter_name
    if candidate_kind == "numbered_duty":
        intro = f"{role}가 담당하는 {title.removesuffix(' 업무')} 업무이다."
    else:
        intro = f"{role}에 적용되는 업무분장의 범위와 조건을 정한 사항이다."
    sections = {"담당업무": [sentence(body)]}
    if label:
        sections["업무 범위"] = [sentence(label)]
    if item["children"]:
        sections["세부 업무"] = [
            f"{mark}{'.' if len(mark) == 1 and '가' <= mark <= '힣' else ''} {sentence(child)}"
            for mark, (child, _), _x in item["children"]
        ]
    if item["notes"]:
        sections["적용 조건과 예외"] = [sentence(value) for value, _ in item["notes"]]
    return {
        "title": title,
        "group": work_group(title, label, team),
        "intro": intro,
        "sections": sections,
        "file": SOURCE,
        "locator": locator,
        "citation": f"한국토지주택공사, 「직제규정 시행세칙」(제286호, 2026.12.18. 시행), {locator} (인쇄 {printed}).",
        "org": org,
        "related": ["rule"],
        "candidate_kind": candidate_kind,
        "chapter": team.chapter,
        "chapter_title": team.chapter_name,
        "department_name": department,
        "team_name": team.label,
        "scope_heading": label,
        "source_number": item["number"],
        "scope_pdf_pages": sorted({line.page for line in item["context_lines"]}),
        "org_candidates": alternatives,
        "pdf_pages": list(sorted({line.page for line in source})),
        "source_text": "\n".join(line.text for line in source),
        "raw_items": [{"marker": item["number"], "text": body, "pages": sorted(set(item["body"][1]))}]
        + [
            {"marker": marker, "text": child, "pages": sorted(set(pages_)), "indent": round(x, 1)}
            for marker, (child, pages_), x in item["children"]
        ]
        + [
            {"marker": "비고", "text": note, "pages": sorted(set(pages_))} for note, pages_ in item["notes"]
        ],
    }


def outside_table_notes(document):
    for chapter, district, pages, intervals in (
        (1, "업무분장 조정 공통사항", (29,), ((189, 242),)),
        (12, "지역본부별 업무 통합·조정", (259, 260), ((472.6, 760), (80, 760))),
        (16, "본사 및 지역본부 공통", (297,), ((245.1, 330),)),
    ):
        team = Team(chapter, district, "")
        for number, (top, bottom) in zip(pages, intervals):
            team.lines.extend(read_column(page_glyphs(document[number - 1]), number, 55, 546, top, bottom))
        current = []
        for line in team.lines:
            if line.text.startswith("※") and current:
                yield team, make_note(current)
                current = []
            current.append(line)
        if current:
            yield team, make_note(current)


def make_note(lines):
    return {
        "number": "비고",
        "body": (" ".join(line.text for line in lines), [line.page for line in lines]),
        "context": "",
        "context_lines": [],
        "children": [],
        "notes": [],
        "source": lines,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DESTINATION)
    args = parser.parse_args()
    organizations = load_organizations()
    names = {normalize(item["title"]) for item in organizations.values()}
    rows = []
    with pymupdf.open(ROOT / SOURCE) as document:
        teams = extract_teams(document, names)
        for team in teams:
            org, alternatives = resolve_org(team, organizations)
            division = division_label(team, organizations, org)
            rows.extend(record(team, item, org, alternatives, division) for item in parse_team(team))
        rows.extend(record(team, item, "", [], "") for team, item in outside_table_notes(document))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(
        f"{len(teams)}개 업무분장 행, {len(rows)}개 업무 후보·비고, {sum(bool(row['org']) for row in rows)}개 조직 연결"
    )
    print(dict(sorted(Counter(row["chapter"] for row in rows).items())))


if __name__ == "__main__":
    main()
