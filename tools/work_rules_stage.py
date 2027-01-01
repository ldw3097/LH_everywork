"""Extract source-backed work candidates from the effective LH rule register."""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
import html
import json
import re
import shutil
import subprocess
import unicodedata

import pymupdf

from build_preview_data import ROOT, read_front_matter
from lh_parsers import hancom
from parse_lh import Source, atomic_write, manifest_sources

MANIFEST = ROOT / "sources/lh-public/rules/현행검사/현행-사용목록.tsv"
COLLECTION = ROOT / "sources/lh-public/collection-2026-12-25"
OUTPUT = ROOT / "research/work-expansion/stage2.jsonl"

ARTICLE = re.compile(r"^제\s*(\d{1,3})\s*조(?:\s*의\s*(\d{1,2}))?\s*[（(]")
PART = re.compile(r"^제\s*(\d+)\s*([편장절])\s*(.*)")
END = re.compile(r"^\s*(?:부\s*칙(?:\s|[<(]|$)|[■□◆]?\s*[\[〔【(〈]\s*별\s*(?:표|지)\s*(?:제\s*)?\d)")
ENUM = re.compile(r"^\s*(?:\d{1,2}\.\s+|[가-하]\.\s+)")
PARAGRAPH = re.compile(r"^\s*([①-⑳⓵-⓾ⓛ➀-➉])\s*")
META = re.compile(r"<\s*(?:(?:개정|시행|신설|삭제|이동|전문개정|본조신설|개))[^>]{0,100}>")
OFFICIAL = re.compile(
    r"^\s*(?:개정|시행|제정)\s*[12][0-9]{3}(?:[.년/-]|\s)|^\s*(?:\[본조신설|\[전문개정|\[별표 개정)"
)
ACTIVE = re.compile(
    r"(?:접수|신청|신고|제출|수립|작성|기록|등록|통지|통보|보고|회부|의뢰|심사|심의|"
    r"승인|허가|결재|결정|선정|선발|조사|검토|확인|점검|검사|검증|평가|계약|"
    r"정산|납부|지급|반환|회수|환수|보관|편철|공개|공고|발급|교부|"
    r"협의|조정|변경|이관|폐기|지정|실시|교육|소집|추천|배정|편성|"
    r"의결|예치|이송|집행|취득|처분|해지|보상|재평가|청구|관리|운영|이행|설치|지명|"
    r"건강진단|검진|임용|갱신|감면|등기|대여|보조|의견서|의사록)"
)
PREDICATE = re.compile(
    r"(?:한다|아니한다|\s?있다|없다|된다|않는다|[해야]\s?한다|하여야|해야|"
    r"못한다|하도록|한다면|[처수]리한다|제출할|통보할|지급할|요청할)"
)
NON_WORK = re.compile(
    r"^(?:목적|정의|용어(?:의)?정의|적용(?:의)?범위|적용규정|다른규정과의관계|"
    r"다른법령과의관계|효력|시행일|준용|시행세칙|보칙|기본방향|인용조항|경과조치|"
    r"삭제|각종서식|기본원칙|해석|위임|위임사항|별표|별지|담당부서|상위규정|총칙|"
    r"감사의종류|감사구분|업무주관|조직의종류|공사의명칭|감사의효과|일상감사의효과|"
    r"업무의범위|사업의종류|임원의종류|정원의구분|문서의종류|자산의분류|사업시행의원칙|"
    r"일상감사기본원칙|일상감사범위및권한위임)$"
)
GENERIC = re.compile(
    r"^(?:절차|작성|의결|심의|심사|보고|대상|관리|지급|제출|접수|방법|"
    r"승인|교육|운영|협조|결정|회의|구성|권한|자격|임기|통지|확인|공고|평가|책임|기타사항|"
    r"처리기한|처리절차|요청절차|검토방법|감사방법|시행절차|조치결과의보고|기능|의사록)$"
)


@dataclass
class Line:
    count: int
    text: str


@dataclass
class Article:
    number: str
    heading: str
    hierarchy: tuple[str, ...]
    lines: list[Line] = field(default_factory=list)
    first: int = 0


@dataclass
class Clause:
    text: str
    first: int
    last: int
    label: str


HANDLING = re.compile(
    r"(?:([가-힣0-9·ㆍ/]+(?:\s+[가-힣0-9·ㆍ/]+){0,3})[을를]"
    r"\s+(?:(?:서면|전자문서|문서)로\s+|(?:지체\s*없이|사전에|별도로|즉시|신속히)\s+)?"
    r"(공고|통지|통보|제출|보고|등록|신청|교부|지급|작성|수립|검토|조사|승인|점검|접수|"
    r"평가|모집|교육|보관|공개|이관|폐기|기록|협의|수납|정산|선정|회수|청구|배정|추천|의결|"
    r"회부|시정|심사|의뢰|지정)(?:하고|한다|할|하여|해야|하여야|하도록|한\s*후))"
)
OBJECT_END = re.compile(
    r"(?:계획서|계획안|계획|보고서|결산서|의견서|확인서|신청서|검사서|요청서|결과서|안내문|통보서|"
    r"설계서|설계도|검토서|명세서|계약서|승인서|청구서|동의서|신고서|서약서|조사표|조서|"
    r"대장|회의록|명부|목록|명단|증명서|지침|공고문|기준표|결과|보상금|지원금|지급액|보증금|대금|"
    r"채용후보자|임원후보자|감정평가업자|사업자|업체|참여자|감사인|위탁기관|평가서|교부서|자료)$"
)
CONNECTOR = re.compile(
    r"(?:제\d+(?:호|항|조)|해당|다만|다음|경우|위한|위하여|관련|하여|따른|관한|따라|적절한|필요한|"
    r"[^ ]+(?:에서|에게|로부터|까지)|"
    r"[^ ]+(?:하여|하며|하고|하는|받은|따른|정한|되는|있어|이다|하려|위해|에는|에서는|포함한|반영한))$"
)


# Each family inherits the nearest existing work node. The script derives group from that node.
PARENTS = {
    "감사기준 시행세칙": "work_audit_planning",
    "감사위원회 운영규정": "work_audit_planning",
    "개발사업규정": "work_site",
    "개발사업규정 시행세칙": "work_site",
    "경영계획 및 관리에 관한 규정": "work_hq_annual_management_plan",
    "경영심의회 운영규정": "work_board_management",
    "경영투자심사위원회 운영시행세칙": "work_investment_review",
    "계약사무 시행세칙": "work_bidding",
    "교육훈련규정": "work_training_plan",
    "교육훈련규정 시행세칙": "work_training_plan",
    "기록물관리규정": "work_official_documents",
    "데이터관리 규정": "work_open_data",
    "도시재생사업규정": "work_public_urban_redevelopment",
    "도시재생사업규정 시행세칙": "work_public_urban_redevelopment",
    "문서규정": "work_official_documents",
    "문서규정 시행세칙": "work_official_documents",
    "물품관리규정": "work_office_facilities",
    "민방위 및 예비군 운영 규정": "work_emergency_readiness",
    "민원 처리 및 정보공개 규정": "work_records_disclosure",
    "별정직원 관리 시행세칙": "work_human_resources",
    "보안업무 시행세칙": "work_security_center",
    "복지후생규정": "work_staff_welfare",
    "복지후생규정 시행세칙": "work_staff_welfare",
    "사규관리규정": "work_legal_review",
    "사옥관리규정": "work_office_facilities",
    "소송업무규정": "work_litigation_management",
    "안전보건관리규정": "work_safety_planning",
    "여비규정": "work_compensation_employee",
    "연구개발업무규정": "work_research_program",
    "연구개발업무규정 시행세칙": "work_research_program",
    "연구원 운영 시행세칙": "work_research_program",
    "용지규정": "compensation",
    "용지규정 시행세칙": "compensation",
    "위임전결 시행세칙": "work_org_staffing",
    "이사회운영규정": "work_board_management",
    "인사규정": "work_human_resources",
    "인사규정 시행세칙": "work_human_resources",
    "임금피크제 운영 시행세칙": "work_compensation_employee",
    "임원보수규정": "work_compensation_employee",
    "임원추천위원회 운영규정": "work_board_management",
    "자산관리수탁업무 규정": "work_asset_management_company",
    "재해보상 및 배상규정": "work_safety_planning",
    "정보화업무규정": "work_it_project_review",
    "제안규정": "work_open_innovation_management",
    "주거환경개선구역내 양여된 토지의 관리 및 처분에 관한 시행규정": "work_neighborhood_improvement",
    "주택관리규정": "work_model_bylaws",
    "주택관리규정 시행세칙": "work_model_bylaws",
    "주택분양규정": "work_housing_sales_policy",
    "주택분양규정 시행세칙": "work_housing_sales_policy",
    "주택임대규정": "work_public_housing_policy",
    "주택임대규정 시행세칙": "work_public_housing_policy",
    "지속가능경영규정": "work_esg_strategy",
    "지식재산권 관리규정": "work_employer_inventions",
    "직원보수규정": "work_compensation_employee",
    "직제규정": "work_org_staffing",
    "직제규정 시행세칙": "work_org_staffing",
    "채용시행세칙": "work_employee_recruitment",
    "출자회사관리규정": "work_subsidiary_management",
    "취업규칙": "work_human_resources",
    "토지공급기준": "work_land_supply_strategy",
    "토지업무규정": "work_public_land_registry",
    "토지업무규정 시행세칙": "work_public_land_registry",
    "토지은행업무규정": "work_land_bank",
    "한국토지주택공사 정관": "work_board_management",
    "해외근무직원의 복무 등에 관한 규정": "work_global_development",
    "해외사업규정": "work_global_development",
    "회계기준 시행세칙": "work_corporate_accounts",
    "일상감사 업무에 관한 지침": "work_audit_planning",
}

DOMAIN = {
    "감사기준": "감사",
    "개발사업": "개발사업",
    "감사위원회": "감사위원회",
    "이사회": "이사회",
    "경영심의회": "경영심의회",
    "경영투자심사": "경영투자심사",
    "임원추천위원회": "임원추천위원회",
    "계약사무": "계약",
    "채용": "채용",
    "직원보수": "직원 보수",
    "취업규칙": "직원 복무",
    "복지후생": "직원 복지후생",
    "토지은행": "토지은행",
    "주택관리": "주택 관리",
    "주택분양": "주택 분양",
    "주택임대": "임대주택",
    "용지규정": "용지 취득·보상",
    "토지업무": "토지 업무",
    "토지공급기준": "토지 공급",
    "한국토지주택공사 정관": "공사 정관",
    "도시재생": "도시재생사업",
    "회계기준": "회계",
    "직제": "조직·정원",
    "문서규정": "문서",
    "사옥관리": "사옥",
    "사규관리": "사규",
    "연구개발": "연구개발",
    "출자회사": "출자회사",
    "정보화": "정보화 사업",
    "교육훈련": "교육훈련",
    "보안업무": "보안",
    "일상감사": "일상감사",
}


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value)).strip()


def comparable(value: str) -> str:
    return re.sub(r"[\s·ㆍ․]", "", unicodedata.normalize("NFC", value))


def clean(value: str) -> str:
    value = html.unescape(value)
    value = (
        value.replace("\uf000", "“")
        .replace("\uf001", "”")
        .replace("\uf002", "'")
        .replace("\uf003", "'")
        .replace("年", "년")
    )
    value = META.sub("", value)
    value = re.sub(r"\s*\u200b|\s*\ufeff", "", value)
    value = re.sub(r"(?<!\d)0\d{1,2}-\d{3,4}-\d{4}(?!\d)|[\w.\-]+@[\w.\-]+", "", value)
    value = re.sub(r"\s+([,.)」])", r"\1", value)
    value = re.sub(r"([「(])\s+", r"\1", value)
    return normalize(value)


def pdf_lines(source: Source) -> list[Line]:
    selections = []
    with pymupdf.open(source.path) as document:
        first, last = source.selection or (1, None)
        last = last or len(document)
        flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
        for page_number in range(first, last + 1):
            page = document[page_number - 1]
            for block in page.get_text("rawdict", flags=flags)["blocks"]:
                if block["bbox"][1] > page.rect.height * 0.95:
                    continue
                for line in block["lines"]:
                    chars = []
                    previous = None
                    for span in line["spans"]:
                        for glyph in span["chars"]:
                            ch = glyph["c"]
                            if (
                                previous
                                and not chars[-1].isspace()
                                and not ch.isspace()
                                and glyph["bbox"][0] - previous["bbox"][2] >= max(1.5, span["size"] * 0.11)
                            ):
                                chars.append(" ")
                            if (
                                not ch.isascii()
                                and unicodedata.category(ch) == "Co"
                                and ch not in "\uf000\uf001\uf002\uf003"
                            ):
                                ch = " "
                            chars.append(ch)
                            previous = glyph
                    text = normalize("".join(chars))
                    if text:
                        selections.append(Line(page_number, text))
    return selections


def body_lines(source: Source) -> list[Line]:
    if source.path.suffix == ".pdf":
        return pdf_lines(source)
    sections = hancom.parse(source.path, source.selection)
    result = []
    for label, body in sections:
        number = int(label.split()[-1])
        body = re.sub(r"<table(?:\s|>).*?</table>", "", body, flags=re.DOTALL)
        result.extend(Line(number, normalize(line)) for line in body.splitlines() if line.strip())
    return result


def scan_lines(source: Source) -> list[Line]:
    executable = shutil.which("tesseract")
    if not executable:
        raise ValueError("Tesseract와 한국어 언어 데이터가 필요하다.")
    lines = []
    first, last = source.selection or (1, None)
    layout = "6" if source.title == "복지후생규정" else "4"
    with pymupdf.open(source.path) as document:
        for number in range(first, (last or len(document)) + 1):
            page = document[number - 1]
            bitmap = page.get_pixmap(matrix=pymupdf.Matrix(3.8, 3.8), colorspace=pymupdf.csGRAY)
            result = subprocess.run(
                [executable, "stdin", "stdout", "-l", "kor", "--psm", layout, "--dpi", "274"],
                input=bitmap.tobytes("png"),
                capture_output=True,
                timeout=45,
                check=False,
            )
            if result.returncode:
                warning = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
                print(f"{source.title}, {number}쪽 OCR 실패 · {' '.join(warning[-2:])}")
                continue
            body = result.stdout.decode("utf-8", errors="replace")
            for value in body.splitlines():
                value = normalize(value)
                if value:
                    value = re.sub(r"^제\s+([0-9])", r"제\1", value)
                    lines.append(Line(number, value))
    return lines


def balanced_heading(text: str, start: int) -> tuple[str, str] | None:
    balance = 1
    for pos in range(start, min(len(text), start + 140)):
        if text[pos] in "（(":
            balance += 1
        elif text[pos] in "）)":
            balance -= 1
            if balance == 0:
                return clean(text[start:pos]), text[pos + 1 :]
    return None


def articles(lines: list[Line]) -> list[Article]:
    result = []
    current = None
    hierarchy = []
    for index, line in enumerate(lines):
        text = line.text
        next_line = lines[index + 1].text if index + 1 < len(lines) else ""
        split_end = text == "부" and bool(re.match(r"^칙(?:\s|[(<]|$)", next_line))
        if (END.match(text) or split_end) and result:
            break
        if OFFICIAL.match(text) or re.fullmatch(r"[-– ]*\d+[-– ]*", text):
            continue
        part = PART.match(text)
        if part:
            levels = {"편": 0, "장": 1, "절": 2}
            level = levels[part[2]]
            hierarchy = [(k, v) for k, v in hierarchy if k < level]
            hierarchy.append((level, f"제{part[1]}{part[2]} {clean(part[3])}".strip()))
            continue
        match = ARTICLE.match(text)
        if match:
            named = balanced_heading(text, match.end())
            if named:
                heading, body = named
                number = f"제{match[1]}조" + (f"의{match[2]}" if match[2] else "")
                current = Article(number, heading, tuple(v for _, v in hierarchy), first=line.count)
                result.append(current)
                if body.strip():
                    current.lines.append(Line(line.count, body.strip()))
                continue
        if current:
            current.lines.append(line)
    return result


def combined_paragraphs(article: Article, vocabulary: Counter) -> list[Clause]:
    units = []
    lines = []
    for line in article.lines:
        text = clean(line.text)
        if not text or text.startswith(("개정 ", "[전문개정 ", "[본조신설 ")):
            continue
        if PARAGRAPH.match(text) and lines:
            units.append(lines)
            lines = []
        lines.append(Line(line.count, text))
    if lines:
        units.append(lines)

    result = []
    for index, unit in enumerate(units, 1):
        merged = ""
        for line in unit:
            text = line.text
            if not merged:
                merged = text
                continue
            last = re.search(r"([가-힣]{1,12})$", merged)
            first = re.match(r"([가-힣]{1,12})(?![가-힣])", text)
            if (
                last
                and first
                and vocabulary[last[1] + first[1]] > 0
                and (vocabulary[last[1]] < 4 or vocabulary[first[1]] < 4)
            ):
                merged += text
            elif ENUM.match(text):
                merged += "\n" + text
            else:
                merged += " " + text
        marker = PARAGRAPH.match(merged)
        merged = META.sub("", PARAGRAPH.sub("", merged))
        if merged:
            number = ord(marker[1]) - ord("①") + 1 if marker and "①" <= marker[1] <= "⑳" else index
            result.append(Clause(merged, unit[0].count, unit[-1].count, f" 제{number}항" if marker else ""))
    return result


def evidence_for(
    source: Source, article: Article, first: int, last: int, clause: str = ""
) -> tuple[str, str]:
    milestone = str(first) if first == last else f"{first}~{last}"
    pages = f"PDF {milestone}쪽" if source.path.suffix == ".pdf" else f"본문 섹션 {milestone}"
    reference = " › ".join((*article.hierarchy, article.number + clause))
    locator = f"{reference}, {pages}"
    start = f"한국토지주택공사, 「{source.title}」"
    edition = " · ".join(
        filter(None, [source.rule_number, source.effective_date and f"{source.effective_date} 시행"])
    )
    file = source.path.name
    if source.path.parent.name == "ALIO 원본":
        entry = f"ALIO 홈페이지 › 한국토지주택공사 › 내부규정, 공개 원본 「{file}」"
    elif source.path.parent == COLLECTION:
        entry = "LH 홈페이지 › 정보공개 › 사전정보공표, 게시물 654624 첨부 「일상감사 업무에 관한 지침(게시용).hwpx」"
    else:
        match = re.fullmatch(r"(\d+)-(\d+)\.[a-z]+", file)
        entry = (
            f"LH 홈페이지 › 정보공개 › 규정·시행세칙, 게시물 {match[1]} 첨부 {match[2]} 「{file}」"
            if match
            else f"LH 홈페이지 › 정보공개 › 규정·시행세칙, 공개 원본 「{file}」"
        )
    return locator, f"{start}{', ' + edition if edition else ''}. {entry}, {locator}."


def sentences(value: str) -> list[str]:
    result = []
    depth, last = 0, 0
    for index, character in enumerate(value):
        if character in "(（":
            depth += 1
        elif character in ")）":
            depth = max(0, depth - 1)
        elif character == "." and depth == 0 and index and value[index - 1] in "다됨함음임":
            if value[index + 1 : index + 2] == " ":
                result.append(value[last : index + 1].strip())
                last = index + 1
    if last < len(value):
        result.append(value[last:].strip())
    return result


def statements(value: str) -> list[str]:
    result = []
    for line in value.splitlines():
        text = ENUM.sub("", line)
        for part in sentences(text):
            part = clean(part)
            if len(part) >= 7 and not re.fullmatch(r"삭제\s*.*|\[(?:전문|개정|신설).*\]", part):
                result.append(part if part.endswith((".", "?", "다")) else part + ".")
    return result


def heading_for(source: Source, article: Article, parent_title: str) -> str:
    heading = re.sub(r"\s+(?:등|에\s+관한\s+사항)$", "", article.heading)
    heading = re.sub(
        r"^(.+?)의\s+(접수|심사|심의|제출|지급|수립|결정|평가|선정|조사|교부|처리|관리|변경)$",
        r"\1 \2",
        heading,
    )
    if GENERIC.fullmatch(comparable(heading)):
        prefix = next(
            (label for name, label in DOMAIN.items() if source.title.startswith(name)), parent_title
        )
        heading = f"{prefix} {heading}"
    substitutions = {
        "사후 일상감사": "사후 일상감사 의뢰와 승인",
        "감사시기": "일상감사 의뢰 시점 확인"
        if source.path.parent == COLLECTION
        else "감사 의뢰 시점 확인",
        "감사절차": "일상감사 접수와 검토" if source.path.parent == COLLECTION else "감사 접수와 검토",
        "감사의견서": "감사의견서 작성과 통보",
        "감사조서": "감사조서 작성과 보관",
        "기술자문위원회": "기술자문위원회 구성과 운영",
        "광역적 사업추진계획": "광역 사업추진계획 수립과 조정",
        "개발용지 수급계획": "개발용지 수급계획 수립과 통보",
        "기능": "안건 결정과 조정",
    }
    heading = substitutions.get(heading, heading)
    if heading.endswith("계획"):
        heading += " 수립"
    if heading.endswith("위원회"):
        heading += " 운영"
    if heading.endswith(("서류", "문서", "계약서", "조서")):
        heading += " 작성과 확인"
    if heading.endswith(("기준", "요건", "조건", "대상", "기한", "시기", "한도")):
        heading += " 확인"
    return heading


def linked_work(source: Source, article: Article) -> str:
    title = comparable(article.heading)
    if source.title.startswith("용지규정"):
        for words, work in (
            (("대토보상",), "work_land_replacement_compensation"),
            (("이주대책", "생활대책"), "work_compensation_relocation"),
            (("감정평가",), "work_land_price_appraisal"),
            (("수용재결",), "work_compensation_program"),
            (("소유권이전", "등기"), "work_public_land_registry"),
            (
                ("공급토지", "용지공급", "공급가격", "공급대금", "수의계약", "매각대금"),
                "work_land_supply_strategy",
            ),
        ):
            if any(word in title for word in words):
                return work
    if source.title.startswith("개발사업규정"):
        for words, work in (
            (("설계VE", "설계경제성"), "work_site_design_ve"),
            (("매장유산", "문화재조사"), "work_archaeological_review"),
            (("준공검사",), "work_cm_final_inspection"),
            (("기성검사",), "work_cm_progress_inspection"),
            (("설계변경",), "work_cm_field_change"),
            (("시공계획", "시공상세"), "work_cm_construction_plan"),
            (("착공", "공정", "진도"), "work_cm_schedule"),
            (("공사발주",), "work_bidding"),
            (("교통영향",), "work_urban_transport_impact"),
            (("환경영향", "재해영향", "환경관리"), "work_urban_environment_impact"),
            (("인수인계", "인계인수"), "handover"),
        ):
            if any(word in title for word in words):
                return work
    if source.title.startswith("주택임대"):
        if "분양전환" in title:
            return "work_rental_conversion"
        if "전세" in title:
            return "work_lease_rental_ops"
        if "상가" in title:
            return "work_rental_shop"
    return PARENTS[source.title]


def action_name(value: str, existing: str) -> str | None:
    for match in HANDLING.finditer(value):
        obj, action = match.groups()
        obj = obj.rsplit("의 ", maxsplit=1)[-1].strip()
        tokens = obj.split()
        if not tokens or re.search(r"[0-9]", tokens[-1]) or not OBJECT_END.search(tokens[-1]):
            continue
        segment = [tokens[-1]]
        for token in reversed(tokens[-3:-1]):
            if len(token) < 2 or CONNECTOR.fullmatch(token) or re.search(r"[0-9]", token):
                break
            if token.endswith(("을", "를", "에", "는", "은", "가", "와", "과", "도", "로", "며")):
                break
            segment.append(token)
        obj = " ".join(reversed(segment))
        if not (4 <= len(obj) <= 24):
            continue
        result = f"{obj} {action}"
        if comparable(result) in comparable(existing) or comparable(existing) in comparable(result):
            continue
        if re.fullmatch(
            r"(?:해당|그|각|관계\s*|해당\s*|필요한\s*)?(?:사항|문서|서류|자료|결과|내역|내용|신청서|계획|조치|의견|기준)",
            obj,
        ):
            continue
        if obj.endswith(("한", "된", "하는", "되는", "하여", "있", "없", "까지", "등")):
            continue
        return result
    return None


def object_particle(noun: str) -> str:
    character = ord(noun[-1])
    return "을" if 0xAC00 <= character <= 0xD7A3 and (character - 0xAC00) % 28 else "를"


def article_candidates(
    source: Source, article: Article, rules: dict, works: dict, vocabulary: Counter
) -> list[dict]:
    title = article.heading
    normalized_title = comparable(title)
    if (
        not title
        or NON_WORK.fullmatch(normalized_title)
        or normalized_title.endswith(("의정의", "의범위", "기본원칙", "적용례", "시행일"))
    ):
        return []
    paragraphs = combined_paragraphs(article, vocabulary)
    if not paragraphs:
        return []
    value = " ".join(clause.text for clause in paragraphs)
    if len(value) < 37 or not ACTIVE.search(value) or not PREDICATE.search(value):
        return []
    if not ACTIVE.search(title) and len(value) < 86:
        return []
    lines = [line for clause in paragraphs for line in statements(clause.text)]
    if not lines:
        return []
    title_rule = "감사기준 시행세칙" if source.path.parent == COLLECTION else source.title
    rule = rules[comparable(title_rule)]["id"]
    parent = linked_work(source, article)
    parent_definition = works[parent]
    title = heading_for(source, article, parent_definition["title"])
    if not 4 <= len(title) <= 70:
        return []
    first, last = article.first, paragraphs[-1].last
    locator, citation = evidence_for(source, article, first, last)
    label = "처리 절차" if any(word in value for word in ("접수", "의뢰", "제출", "조치")) else "처리 기준"
    result = {
        "title": title,
        "group": parent_definition.get("group", "경영지원"),
        "intro": f"{title}{object_particle(title)} 수행하는 업무이다.",
        "sections": {label: lines},
        "file": source.path.relative_to(ROOT).as_posix(),
        "locator": locator,
        "citation": citation,
        "rule": rule,
        "related": [parent],
        "parent": parent,
        "source_title": source.title,
        "article": article.number,
        "source_revision": source.revision_date,
        "source_effective": source.effective_date,
        "source_url": source.urls[0] if source.urls else "",
        "source_kind": "지침" if source.path.parent == COLLECTION else "사규",
    }
    found = [result]
    if len(paragraphs) < 2:
        return found
    used = set()
    for clause in paragraphs:
        if not clause.label or len(clause.text) < 64:
            continue
        action = action_name(clause.text, title)
        if not action or action in used:
            continue
        used.add(action)
        domain = next((label for name, label in DOMAIN.items() if source.title.startswith(name)), "")
        clause_title = f"{domain} {action}" if domain and domain not in action else action
        if len(clause_title) > 70:
            continue
        clause_location, clause_citation = evidence_for(
            source, article, clause.first, clause.last, clause.label
        )
        found.append(
            {
                **result,
                "title": clause_title,
                "intro": f"{title}에 필요한 {action}{object_particle(action)} 수행하는 업무이다.",
                "sections": {label: statements(clause.text)},
                "locator": clause_location,
                "citation": clause_citation,
                "parent_candidate": title,
                "article": article.number + clause.label,
            }
        )
    return found


def metadata(category: str) -> dict[str, dict]:
    keyed = {}
    for path in (ROOT / "design/문서" / category).glob("*.md"):
        value, _ = read_front_matter(path)
        keyed[value["id"] if category == "업무" else comparable(value["title"])] = value
    return keyed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--only", action="append", help="Process only the named instrument; repeat as needed"
    )
    parser.add_argument(
        "--ocr-jobs", type=int, default=6, help="Parallel Tesseract processes for image-only documents"
    )
    parser.add_argument(
        "--no-ocr", action="store_true", help="Skip image-only documents for a quick exploratory run"
    )
    args = parser.parse_args()
    sources = manifest_sources(MANIFEST)
    sources.append(
        Source(
            COLLECTION / "att322_4.hwpx",
            "일상감사 업무에 관한 지침",
            ("https://www.lh.or.kr/boardDownload.es?bid=0007&list_no=654624&seq=4",),
            rule_number="지침 제3457호",
            effective_date="2025-12-03",
        )
    )
    rules, works = metadata("규정"), metadata("업무")
    corpus = []
    vocabulary = Counter()
    scans = []
    for source in sources:
        if args.only and source.title not in args.only:
            continue
        lines = body_lines(source)
        if not lines and source.path.suffix == ".pdf" and not args.no_ocr:
            scans.append(source)
            continue
        entries = articles(lines)
        corpus.append((source, entries))
        vocabulary.update(re.findall(r"[가-힣]{2,16}", " ".join(line.text for line in lines)))
        print(f"{source.title}\t{len(lines)}줄\t{len(entries)}조문")
    if scans:
        with ProcessPoolExecutor(max_workers=max(1, min(args.ocr_jobs, len(scans)))) as worker:
            results = [worker.submit(scan_lines, source) for source in scans]
            for source, result in zip(scans, results):
                try:
                    lines = result.result()
                except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                    print(f"{source.title}\tOCR 추출 실패\t{error}")
                    continue
                entries = articles(lines)
                corpus.append((source, entries))
                vocabulary.update(re.findall(r"[가-힣]{2,16}", " ".join(line.text for line in lines)))
                print(f"{source.title}\tOCR {len(lines)}줄\t{len(entries)}조문")
    candidates = []
    scanned_paths = {source.path for source in scans}
    for source, entries in corpus:
        for article in entries:
            found = article_candidates(source, article, rules, works, vocabulary)
            if source.path in scanned_paths:
                found = [entry for entry in found if not re.search(r"[A-Za-z\[\]©@]", entry["title"])]
                for entry in found:
                    entry["source_quality"] = "ocr"
            candidates.extend(found)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(args.output, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in candidates))
    print(f"{len(corpus)}개 원본 · 업무 {len(candidates)}개 · {args.output}")


if __name__ == "__main__":
    main()
