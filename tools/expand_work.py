"""Compile the reviewed work inventory into individually editable Markdown.

The inventory is a staging area. Existing user edits are never replaced when
replaying the import. A dry run writes nothing into the live document folder.
"""

from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from build_preview_data import ROOT, read_front_matter, parse_body, verify_evidence, SECTION_FORMAT

BASE = ROOT / "design/문서"
STAGE = ROOT / "research/work-expansion"
SRC = ROOT / "sources/lh-public"
FAMILIES = {"건설·안전", "국토·도시", "경영지원", "주택·주거복지"}
PREFIX = "wk25_"


def norm(s):
    return re.sub(r"[^가-힣A-Z0-9]", "", s.upper())


def tag(s):
    return sha256(unicodedata.normalize("NFC", s).encode()).hexdigest()[:14]


def load(name):
    return [
        json.loads(x)
        for x in (STAGE / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()
        if x.strip()
    ]


def dump(x):
    return json.dumps(x, ensure_ascii=False)


def clean(x):
    x = re.sub(r"[\x00-\x1f\u200b\ufeff]|\s+", " ", x).strip().replace("․", "·").replace("‧", "·")
    return x.replace("누리집", "홈페이지").replace("[^", "［^")


def short(s):
    return clean(s).strip(" ·.…,")


def heading(s):
    return short(re.sub(r"^제\d+[편장절]\s*", "", s))


def particle(word, a="은", b="는"):
    k = word.rstrip(")」")[-1]
    return a if "가" <= k <= "힣" and (ord(k) - ord("가")) % 28 else b


def unitkey(v):
    return v["chapter"], v["department_name"], v["team_name"]


def label(text):
    text = short(text)
    text = re.sub(
        r"\s*(?:관련|에 관한|에 대한|과 관련한|와 관련한|관련한)?\s*(?:다음(?: 각 호| 각 목)?의? |아래의? )?업무$",
        "",
        text,
    )
    text = re.sub(r"(?:과|와) 관련한$|에 대한$|에 관한$|의 다음$", "", text)
    if text.endswith("의"):
        text = text[:-1]
    return text.strip()


def key_name(v):
    title = label(v["title"])
    if len(title) > 33:
        title = label(re.sub(r"\([^()]+\)", "", title))
    return title


class Page:
    def __init__(self, key, name, group, parent, stage):
        self.key, self.name, self.group, self.parent, self.stage = key, name, group, parent, stage
        self.intro = ""
        self.sections = {}
        self.notes = {}
        self.related = set()
        self.edges = {}
        self.aliases = set()
        self.existing = None

    def source(self, entry):
        row = (entry["file"], entry["locator"], entry["citation"])
        note = "근거-" + tag("|".join(row))[:10]
        self.notes[note] = row
        return note

    def refs(self, row):
        return [self.source(e) for e in [row, *row.get("extra", [])]]

    def marker(self, refs):
        return " " + " ".join("[^" + k + "]" for k in refs)

    def body(self, title, lines, refs):
        output = self.sections.setdefault(clean(title), [])
        for s in lines:
            s = clean(s)
            if not re.search("[가-힣A-Za-z0-9]", s):
                continue
            if SECTION_FORMAT.search(s):
                s = "항목 · " + s
            line = "- " + s + self.marker(refs)
            if line not in output:
                output.append(line)

    def chart(self, title, s):
        self.sections[title] = ["```mermaid\n" + s + "\n```"]

    def edge(self, key, rel, rev, ref):
        if key and key != self.key and key != self.parent:
            self.edges.setdefault(key, dict(target=key, label=rel, reverse=rev, ref=ref))

    def org(self, k, ref):
        self.edge(k, "에서 담당함", particle(self.name, "을", "를") + " 담당함", ref)

    def render(self, store):
        meta = dict(id=self.key, type="업무", title=self.name)
        if self.parent:
            meta["parent"] = self.parent
        else:
            meta["group"] = self.group
        aliases = {"".join(a.casefold().split()): a for a in sorted(self.aliases) if a.strip()}
        aliases.pop("".join(self.name.casefold().split()), None)
        if aliases:
            meta["aliases"] = sorted(aliases.values())
        intro = ["", "# " + self.name, "", self.intro]
        notes = []
        if self.existing:
            meta, lines = read_front_matter(self.existing)
            cut = lines.index("## 각주") if "## 각주" in lines else len(lines)
            intro = lines[:cut]
            notes = lines[cut + 1 :]
            while notes and not notes[0].strip():
                notes.pop(0)
            while intro and not intro[-1]:
                intro.pop()
        for h, bullets in self.sections.items():
            if bullets and "## " + h not in intro:
                intro += ["", "## " + h, "", *bullets]
        evidence = meta.setdefault("evidence", {})
        for id, (file, loc, citation) in self.notes.items():
            evidence[id] = dict(file=file, locator=loc)
            line = f"[^{id}]: 출처 — " + clean(citation)
            if line not in notes:
                notes.append(line)
        if not self.existing:
            meta["source_file"] = next(iter(evidence.values()))["file"]
        previous = {v["target"] for v in meta.get("relations", [])}
        for k, rel in self.edges.items():
            if k not in previous:
                meta.setdefault("relations", []).append(rel)
        excludes = set(self.edges) | previous | {meta.get("parent"), self.key}
        more = sorted(self.related - excludes - set(meta.get("related", [])))
        if more:
            meta.setdefault("related", []).extend(more)
        path = store / (
            self.existing.name
            if self.existing
            else re.sub(r'[\\/:*?"<>|\[\]]', "·", self.name)[:52] + " (" + self.key + ").md"
        )
        content = [
            "---",
            *(k + ": " + dump(v) for k, v in meta.items()),
            "---",
            *intro,
            "",
            "## 각주",
            "",
            *notes,
        ]
        path.write_bytes(("\n".join(content).rstrip() + "\n").encode("utf-8"))
        return path


class Catalog:
    def __init__(self):
        self.pages = {}
        self.old = {}
        self.source = {}
        self.titles = {}
        self.skip = []
        self.events = []
        self.old_edges = set()
        self.same_org = defaultdict(list)
        self.case_meta = {}
        for g in ["업무", "규정", "조직", "자료", "사업", "용어", "외부기관"]:
            for path in sorted((BASE / g).glob("*.md")):
                if "(" + PREFIX in path.name:
                    continue
                m, _ = read_front_matter(path)
                k = m["id"]
                self.old[k] = m
                self.source[k] = path
                if g == "업무":
                    self.titles[norm(m["title"])] = k
                    for edge in m.get("relations", []):
                        self.same_org[edge["target"]].append(k)
                if k.startswith("notice_"):
                    self.case_meta[k] = m
                for e in m.get("relations", []):
                    self.old_edges.add(frozenset((k, e["target"])))

    def reject(self, stage, row, why):
        self.skip.append([stage, row["title"], why, row["file"], row["locator"]])

    def new(self, stage, identity, title, group, parent="", suffix=""):
        k = PREFIX + stage + "_" + tag(identity)
        if k in self.pages:
            raise ValueError(("duplicate identity", k, identity))
        title = short(title)
        if norm(title) in self.titles and suffix:
            title += " · " + suffix
        if not title or norm(title) in self.titles:
            raise ValueError(("duplicate title", title, identity))
        if group.split("/")[0] not in FAMILIES:
            raise ValueError(group)
        self.titles[norm(title)] = k
        page = self.pages[k] = Page(k, title, group, parent, stage)
        return page

    def existing(self, k):
        if k in self.pages:
            return self.pages[k]
        m = self.old[k]
        assert m["type"] == "업무" and not m.get("root")
        page = self.pages[k] = Page(k, m["title"], m.get("group", ""), m.get("parent", ""), "보강")
        page.existing = self.source[k]
        return page

    def record(self, row, stage, page, action):
        self.events.append([stage, page.key, page.name, action, row["file"], row["locator"]])


def cite_unit(rows):
    start = rows[0]
    pp = sorted(set(k for v in rows for k in v["pdf_pages"] + v.get("scope_pdf_pages", [])))
    name = " › ".join(
        dict.fromkeys(
            x for x in (start["chapter_title"], start["department_name"], start["team_name"]) if x
        )
    )
    loc = (
        f"별표 6 제{start['chapter']}절 {name}, PDF "
        + str(pp[0])
        + ("~" + str(pp[-1]) if pp[-1] != pp[0] else "")
        + "쪽"
    )
    return dict(
        file=start["file"],
        locator=loc,
        citation="한국토지주택공사, 「직제규정 시행세칙」 제286호, 2026년 12월 18일 시행. LH 홈페이지 › 규정·시행세칙, 게시물 735722 첨부 1, "
        + loc
        + ".",
    )


def org_stage(cat, preview=False):
    grouped = defaultdict(list)
    for row in load("stage1"):
        grouped[unitkey(row)].append(row)
    units = {unitkey(x): x for x in load("units")} if (STAGE / "units.jsonl").is_file() else {}
    for uid, rows in grouped.items():
        first = rows[0]
        ch, dept, team = uid
        owner = team or dept or first["chapter_title"]
        if not units.get(uid) and not preview:
            raise ValueError(("unit missing", uid))
        unit = units.get(uid) or dict(
            title=owner + " 업무분장", intro=owner + " 업무이다.", group=first["group"]
        )
        area = unit["group"]
        origin = " / ".join(dict.fromkeys(x for x in (first["chapter_title"], dept, team) if x))
        name = short(unit["title"])
        if norm(name) in cat.titles:
            name += " · " + (owner if ch < 12 else first["chapter_title"] + " " + owner)
        unitpage = cat.new("role", str(uid), name, area, suffix=first["chapter_title"])
        org = first["org"]
        origin_row = cite_unit(rows)
        cat.record(origin_row, 1, unitpage, "업무분장 단위")
        unitref = unitpage.source(origin_row)
        unitpage.related.add("annex")
        unitpage.intro = clean(unit["intro"]) + unitpage.marker([unitref])
        if org:
            unitpage.org(org, unitref)
            unitpage.related.update(cat.same_org[org])
        unitpage.body(
            "담당 범위",
            ["[직제규정 시행세칙](doc:rule) 별표 6 · " + origin.replace(" / ", " › ")],
            [unitref],
        )
        seen = set()
        for v in rows:
            sections = v["sections"]
            details = sections.get("세부 업무", [])
            notes = sections.get("적용 조건과 예외", [])
            topic = short(v["scope_heading"])
            title = key_name(v).replace("[", "［").replace("]", "］")
            main = short(v["raw_items"][0]["text"])
            marker = v["raw_items"][0]["marker"]
            number = f"제{marker}호 · " if marker.isdecimal() else ""

            def link_delegation(line):
                if "같음" not in line:
                    return line
                chapter = 12 if "지역본부" in line else ch
                for recipient in grouped:
                    team_name = recipient[2]
                    if recipient[0] == chapter and team_name and team_name in line and recipient != uid:
                        target = PREFIX + "role_" + tag(str(recipient))
                        line = line.replace(team_name, f"[{team_name}](doc:{target})")
                        unitpage.related.add(target)
                return line

            main = link_delegation(main)
            notes = [link_delegation(note) for note in notes]
            # Keep qualifications with the task. Never create nodes for one-line instructions.
            valid = (
                v["candidate_kind"] == "numbered_duty"
                and len(details) >= 2
                and len(norm("".join(details))) >= 36
                and 4 <= len(norm(title))
                and len(title) <= 40
                and title.count("(") == title.count(")")
                and not re.search(
                    r"(다음|아래|각 목|사업단에서|제외$|관련한$|따른$| 및$|명시한|제[0-9]+조|업무분장|그 밖|기타|^각 |^그 |^공통|[①-⑳])",
                    title,
                )
                and norm(title) not in seen
                and norm(title) != norm(name)
                and not (norm(title) in cat.titles and cat.titles[norm(title)] in cat.old)
            )
            if valid:
                if norm(title) in cat.titles:
                    title += " · " + (owner if ch < 12 else first["chapter_title"] + " " + owner)
                valid = norm(title) not in cat.titles
            if valid:
                seen.add(norm(key_name(v)))
                child = cat.new("duty", str(uid) + ":" + norm(title), title, area, unitpage.key)
                ref = child.source(v)
                topic_text = re.sub(r"다음(?:의)? 업무", "업무", main)
                if "업무" not in topic_text:
                    topic_text += " 업무"
                child.intro = (
                    f"{owner}{particle(owner, '이', '가')} 담당하는 "
                    + topic_text
                    + "이다."
                    + child.marker([ref])
                )
                if topic:
                    child.body("적용 범위", [topic], [ref])
                child.body("세부 업무", details, [ref])
                if notes:
                    child.body("조건과 예외", notes, [ref])
                if org:
                    child.org(org, ref)
                child.related.add("annex")
                link = f"[{title}](doc:{child.key})"
                summary = link if norm(label(main)) == norm(title.split(" · ")[0]) else link + " · " + main
                unitpage.body("세부 업무", [number + summary], [unitref])
                cat.record(v, 1, child, "세부 업무")
            else:
                h = topic if 2 <= len(topic) <= 38 and "다음" not in topic else "업무 내용"
                content = [main] + details + notes
                if topic and h != topic:
                    content[0] = topic + " · " + main
                if details and 3 < len(title) < 49:
                    h = title
                if v["candidate_kind"] == "scope_note":
                    h = "공통사항과 적용 범위"
                content[0] = number + content[0]
                unitpage.body(h, content, [unitref])
                cat.record(v, 1, unitpage, "통합 업무")


# Rule subjects and work navigation are different hierarchies.
TOPICS = {
    "경영지원/감사와 내부통제": {
        "감사기준": "자체감사",
        "감사위원회": "감사위원회",
        "일상감사": "일상감사",
    },
    "경영지원/의사결정과 경영계획": {
        "한국토지주택공사 정관": "공사 운영",
        "경영계획": "경영계획",
        "경영심의회": "경영심의회",
        "경영투자": "경영투자심사",
        "이사회": "이사회",
        "위임전결": "위임전결",
        "직제": "조직 관리",
        "지속가능경영": "지속가능경영",
        "출자회사": "출자회사 관리",
    },
    "경영지원/인사·노무·교육": {
        "임원추천": "임원추천위원회",
        "교육훈련": "교육훈련",
        "별정직원": "별정직원 관리",
        "채용": "직원 채용",
        "인사": "인사 관리",
        "임금피크": "임금피크제",
        "임원보수": "임원 보수",
        "직원보수": "직원 보수",
        "취업규칙": "직원 복무",
        "복지후생": "복지후생",
        "여비": "출장여비",
        "연구원 운영": "연구원 인사",
        "해외근무": "해외근무",
    },
    "경영지원/기록과 민원": {"기록물": "기록물 관리", "민원 처리": "민원과 정보공개", "문서": "문서 처리"},
    "경영지원/회계와 자산": {"물품": "물품 관리", "사옥": "사옥 관리", "회계기준": "회계 처리"},
    "경영지원/계약·법무": {
        "소송": "소송 수행",
        "사규관리": "사규 관리",
        "계약사무": "계약 사무",
        "재해보상": "재해보상 및 배상",
    },
    "경영지원/연구와 혁신": {"지식재산권": "지식재산권", "연구개발": "연구개발", "제안규정": "제안제도"},
    "경영지원/정보화·정보보호": {
        "데이터관리": "데이터 관리",
        "정보화": "정보화 사업",
        "보안업무": "보안 관리",
        "민방위": "민방위와 예비군",
    },
    "국토·도시/토지·금융·해외": {
        "토지업무": "토지 매매·관리",
        "용지규정": "용지 관리",
        "토지공급": "토지 공급",
        "해외사업": "해외사업",
    },
    "국토·도시/도시·택지 계획": {"개발사업": "개발사업"},
    "국토·도시/지역개발과 도시정비": {"도시재생": "도시재생"},
    "주택·주거복지/임대자산·공동주택 관리": {"주택관리": "주택 관리"},
    "주택·주거복지/공공주택 기획·공급": {"주택분양": "주택 분양"},
    "주택·주거복지/건설임대 운영": {"주택임대": "주택 임대"},
    "건설·안전/품질과 현장 안전": {"안전보건": "안전보건"},
}


def rule_path(row):
    name = row["source_title"]
    pair = next(((g, t) for g, v in TOPICS.items() for key, t in v.items() if name.startswith(key)), None)
    g, t = pair or (row["group"], name.removesuffix(" 시행세칙").removesuffix("규정"))
    chapters = [heading(x) for x in row["locator"].split(" › ") if re.match(r"^제\d+[편장절]\s+", x)]
    chapters = [
        h
        for h in chapters
        if 1 < len(h) <= 32
        and h not in ("총칙", "보칙", "통칙", "일반사항", "공통사항", "기타사항")
        and not h.endswith((" 및", " 관한", " 의"))
    ]
    if t == "개발사업" and "주택건설사업" in chapters:
        g = "주택·주거복지/공공주택 기획·공급"
    if t == "개발사업" and any("공사관리" in h for h in chapters):
        g = "건설·안전/건설사업관리"
    if t == "용지 관리" and any("용지의 취득" in h for h in chapters):
        g = "국토·도시/보상과 취득"
    return g, t, chapters


def rule_subject(row):
    g, t, chapters = rule_path(row)
    name = short(row["title"])
    if t == "계약 사무":
        name = {
            "발주계획서": "발주계획서 작성",
            "계약 구성": "계약심의위원회 구성",
            "계약 회의": "계약심의위원회 회의 운영",
            "심의요청": "계약심의 요청",
            "계약의뢰": "계약 의뢰",
            "계약체결": "계약 체결",
            "계약변경": "계약 변경 요청",
            "수당지급": "계약심의 수당 지급",
        }.get(name, name)
    if name.endswith("의 설치 및 기능"):
        name = name[: -len("의 설치 및 기능")] + " 설치와 운영"
    return name


def procedure_text(line):
    # Printed amendment notes and repealed neighbouring articles aren't steps.
    text = clean(line)
    if "제63조 ∼ 제67조 삭제" in text:
        return text.split(" 제 <2023.")[0] + "."
    if text.startswith("제84조 삭제 <2023."):
        return ""
    text = re.sub(r"\[(?:조의 제목개정|제목개정|본조|제\d+조[^\]]*이동)[^\]]*\]", "", text)
    text = re.sub(
        r"(?:(?:제\d+조(?:의\d+)?|[가-하]\.|1\.∼\s*4\.)\s*)?〈?삭\s*제(?:〉|\s*(?:<[^>]{1,40}>|〈[^〉]{1,40}〉|\(개정 [^)]+\)))?(?=\s*\.?$|\s+제\d+조)",
        "",
        text,
    )
    text = re.sub(r"<[^>]*\d{4}[^>]*>", "", text)
    text = re.sub(r"^[ⓛ①]\s*", "", text.strip())
    text = re.sub(r"\s+\.$", ".", text).strip()
    if re.fullmatch(r"(?:제\d+조(?:의\d+)?)+(?:\([^)]+\))?\.?", text):
        return ""
    return text if re.search(r"[가-힣A-Za-z0-9]", text) else ""


def prepare_rule(row):
    for key in ("locator", "citation"):
        for src, dst in [
            ("제2절 관", "제2절 관리"),
            ("제8장 보", "제8장 보칙"),
            ("제1편 총", "제1편 총칙"),
            ("제1장 총", "제1장 총칙"),
        ]:
            row[key] = row[key].replace(src + " ›", dst + " ›")
    sections = {}
    for h, items in row["sections"].items():
        clean_items = list(filter(None, map(procedure_text, items)))
        if clean_items:
            sections[h] = clean_items
    row["sections"] = sections


def rule_stage(cat, source):
    entries = defaultdict(list)
    for v in source:
        if v.get("source_quality") == "ocr":
            cat.reject(2, v, "문자 인식 결과 원문 육안 대조 필요")
            continue
        if v.get("parent_candidate"):
            cat.reject(2, v, "같은 조문에 포함된 세부항")
            continue
        if v["source_title"] == "일상감사 업무에 관한 지침":
            cat.reject(2, v, "실무 단계의 일상감사 절차에 통합")
            continue
        prepare_rule(v)
        title = rule_subject(v)
        g, t, chapters = rule_path(v)
        text = " ".join(x for block in v["sections"].values() for x in block)
        if (
            len(norm(text)) < 41
            or len(title) > 54
            or len(norm(title)) < 3
            or re.search(r"�|[\ue000-\uf8ff]|^부칙|^삭제|<표|<그림|<!|\[별지.*서식\].{50}", text)
            or title.count("(") != title.count(")")
            or title.endswith((" 및", " 관한", "에서", " 따른", " 이외의"))
            or re.search(
                "^(목적|시행일|적용범위|경과조치|용어의 정의|다른 규정과의 관계|적용 범위|적용대상|용어정의|제정이유)$",
                title,
            )
        ):
            cat.reject(2, v, "단독 절차의 범위·분량 또는 원문 재확인")
            continue
        if v["rule"] not in cat.old:
            cat.reject(2, v, "대상 규정 문서 확인 필요")
            continue
        if len(text) > 6300 or re.search("제[0-9]+조[ (]*부칙|[\n\s]부\s*칙\s*[<(]", text):
            cat.reject(2, v, "본문 경계 보류")
            continue
        scope = chapters[:1] if t in ("개발사업", "토지 매매·관리", "용지 관리", "주택 관리") else []
        entries[g, t, tuple(scope), norm(title)].append(v)
    rule_work = json.loads((STAGE / "rule-work.json").read_text(encoding="utf-8"))
    for (g, t, scope, stem), items in entries.items():
        v = items[0]
        _, _, chapters = rule_path(v)
        title = rule_subject(v)
        sub = chapters[-1] if chapters else t
        folders = [g, t]
        if (
            len(chapters)
            and sub != t
            and Counter(x["source_title"] for x in source)[v["source_title"]] > 22
        ):
            if len(chapters) > 1 and chapters[0] != sub and t in ("토지 매매·관리", "개발사업"):
                folders.append(chapters[0])
            folders.append(sub)
        if len(stem) <= 7 and norm(t) not in stem or norm(title) in cat.titles:
            context = scope[0] if scope else t
            if norm(context) not in stem:
                title = context + " · " + title
        if norm(title) in cat.titles:
            title += " · " + sub
        page = cat.new("proc", str((g, t, scope, stem)), title, "/".join(dict.fromkeys(folders)), suffix=t)
        page.aliases.add(rule_subject(v))
        for i, x in enumerate(items):
            ref = page.source(x)
            rule = x["rule"]
            page.edge(rule, "에 근거함", "의 근거가 됨", ref)
            source_name = cat.old[rule]["title"]
            for h, part in x["sections"].items():
                lines = list(part)
                if not page.intro:
                    first = clean(lines[0])
                    if (
                        sum(len(line) for line in lines[1:]) > 28
                        and 35 <= len(first) <= 230
                        and first.endswith("다.")
                        and not re.search("다음|각 호|각 목|아래|각호|다만,?$", first)
                        and not SECTION_FORMAT.search(first)
                    ):
                        page.intro = first + page.marker([ref])
                        lines.pop(0)
                    else:
                        page.intro = (
                            f"[{source_name}](doc:{rule}) "
                            + x["article"]
                            + "에서 정한 "
                            + rule_subject(x)
                            + " 관련 업무이다."
                            + page.marker([ref])
                        )
                head = h if len(items) == 1 else source_name + " " + x["article"]
                page.body(head, lines, [ref])
            page.related.update(rule_work.get(rule, []))
            cat.record(x, 2, page, "사규 절차")


def apply_review(cat):
    review = json.loads((STAGE / "review.json").read_text(encoding="utf-8"))
    approved = []
    for event in cat.events:
        stage, k, name, action, file, where = event
        if k in review:
            if not review[k]:
                assert cat.pages[k].stage == "proc"
                cat.skip.append([stage, name, "독립 업무 제외 · 정의·분류·준용 등", file, where])
                continue
            event[2] = review[k]
        approved.append(event)
    cat.events = approved
    unused = review.keys() - cat.pages.keys()
    if unused:
        raise ValueError(f"제목 교정 대상을 다시 대조한다. {unused}")
    for k, name in review.items():
        page = cat.pages[k]
        if not name:
            del cat.pages[k]
            continue
        if page.stage == "duty":
            parent = cat.pages[page.parent]
            for lines in parent.sections.values():
                for i, line in enumerate(lines):
                    lines[i] = line.replace(f"[{page.name}](doc:{k})", f"[{name}](doc:{k})")
        page.name = name
    # Correct known column-wrap artefacts without changing source locators or IDs.
    for p in cat.pages.values():
        if p.stage not in ("role", "duty"):
            continue

        def repair(text):
            for split in [
                "지 원",
                "업 무",
                "관 리",
                "운 영",
                "시 행",
                "계 획",
                "계 약",
                "다 음",
                "사 항",
                "건 설",
                "제 도",
                "개 선",
                "부 터",
                "지구지 정",
            ]:
                text = text.replace(split, split.replace(" ", ""))
            return re.sub("사 업(?!무)", "사업", text)

        p.intro = repair(p.intro)
        for section in p.sections.values():
            section[:] = [repair(line) for line in section]
    for key, related in json.loads((STAGE / "work-links.json").read_text(encoding="utf-8")).items():
        for other in related:
            assert other in cat.pages and key != other, (key, other)
            cat.pages[key].related.add(other)
    titles = Counter(norm(p.name) for p in cat.pages.values())
    titles.update(
        norm(v["title"]) for k, v in cat.old.items() if v["type"] == "업무" and k not in cat.pages
    )
    assert max(titles.values()) == 1, [t for t, n in titles.items() if n > 1]


CHARTS = {
    "주거급여 주택조사": """flowchart TD
A["읍·면·동 신청 접수"] --> B["시·군·구 소득·재산 조사"]
A --> C["LH 조사 안내와 방문 협의"]
C --> D["임차가구 · 계약과 실제 거주"]
C --> E["자가가구 · 소유와 노후도"]
D --> F["시·군·구 보장결정"]
E --> F
B --> F""",
    "공공주택지구 지정 단계별 환경·재해 협의": """flowchart TD
A["전략환경영향평가 준비서"] --> B["협의회 심의와 항목 공개"]
B --> C["평가서 초안"]
C --> D["공람과 설명회"]
D --> E["본안 제출과 협의"]""",
    "일상감사 접수·연장과 의견 회보": """flowchart TD
A["일상감사함 접수와 담당자 지정"] --> B{"감사 실시"}
B -->|아니요| C["사유 기록과 반송 등"]
B -->|예| D["검토와 의견 회보"]
D --> E["조치결과 관리"]""",
}


def practice_stage(cat):
    for name, stage in [("stage3_examples", "case"), ("stage3", "field"), ("stage3_specs", "spec")]:
        for x in load(name):
            title = short(x["title"])
            parent = x.get("parent", "")
            group = x["group"]
            attach = x.get("attach")
            if parent == "work_purchase_lease_supply" and "매입임대" not in title:
                parent = ""
                group = "주택·주거복지/건설임대 운영/계약과 관리"
                x["related"] = [k for k in x["related"] if k != "work_purchase_lease_supply"]
            if title.startswith("임대주택 입주 전 잔금"):
                attach = None
                group = "주택·주거복지/건설임대 운영/계약과 관리"
                x["related"] = [k for k in x["related"] if k != "work_purchase_lease_supply"]
            if title.startswith(("영구임대 거주자의 국민임대", "건설임대 입주 단계별")):
                parent = ""
                group = "주택·주거복지/건설임대 운영/입주자격과 선정"
            if parent == "work_housing_counseling":
                group = "주택·주거복지/건설임대 운영/신청과 계약"
                parent = ""
            if title == "신도시 최초 입주 전 기반시설 점검":
                group = "국토·도시/기반시설과 환경"
                parent = ""
            if title == "보상 감정평가법인 추천 동의서 접수":
                parent = "compensation"
            if attach:
                page = cat.existing(attach)
            else:
                page = cat.new(stage, x.get("code", "") + ":" + title, title, group, parent)
            refs = page.refs(x)
            if attach:
                if not x["intro"]:
                    for h, ls in x["sections"].items():
                        page.body(title if "구별" in h else title + " · 공고", ls, refs)
                else:
                    page.body(
                        title, [x["intro"]] + [s for part in x["sections"].values() for s in part], refs
                    )
            else:
                page.intro = clean(x["intro"]) + page.marker(refs)
                if stage == "spec":
                    doc = x["related"][0]
                    page.intro = "[" + x["code"] + "](doc:" + doc + ") " + page.intro
                if x.get("chart") or title in CHARTS:
                    page.chart("처리 흐름", x.get("chart") or CHARTS[title])
                for h, ls in x["sections"].items():
                    page.body(h, ls, refs)
            page.aliases.update(x.get("aliases", []))
            page.related.update(x.get("related", []))
            if x.get("org"):
                page.org(x["org"], refs[0])
            for notice, target in x.get("examples", []):
                if frozenset((target, page.key)) in cat.old_edges:
                    continue
                m = cat.case_meta[notice]
                rec = m["record_links"][0]
                assert (
                    rec["target"] == target
                    and rec["kind"] == "공고"
                    and cat.old[target]["project_role"] == "과업"
                )
                e = m["evidence"][rec["ref"]]
                ref = page.source(
                    dict(
                        **e,
                        citation="한국토지주택공사, 「분양임대공고문 조회 서비스」, 공개자료 15058530, 2026.12.24. "
                        + e["locator"]
                        + ".",
                    )
                )
                page.edge(target, "의 공고를 사례로 다룸", "의 공고 사례임", ref)
            cat.record(x, 3, page, "기존 문서 보강" if attach else "실무")


def schema_checks(cat, folder):
    folder.mkdir(exist_ok=True, parents=True)
    all_ids = cat.old.keys() | cat.pages.keys()
    assert {r[1] for r in cat.events} == cat.pages.keys(), "등록근거와 문서 ID 불일치"
    registry = SRC / "rules/현행검사/현행-사용목록.tsv"
    with registry.open(encoding="utf-8-sig") as stream:
        allowed = {
            (registry.parent / r["원본 파일"]).resolve()
            for r in csv.DictReader(stream, delimiter="\t")
            if r["시행일"] <= "2026-12-25"
            and (not r["현재 판 사용 종료일"] or r["현재 판 사용 종료일"] >= "2026-12-25")
        }
    for k, p in cat.pages.items():
        f = p.render(folder)
        m, lines = read_front_matter(f)
        doc, notes = parse_body(f, lines, m["title"])
        verify_evidence(f, m["evidence"], notes, SRC)
        if p.parent:
            assert p.parent in all_ids, (p.name, p.parent)
        for t in (
            list(m.get("related", []))
            + [v["target"] for v in m.get("relations", [])]
            + re.findall(r"\]\(doc:([\w-]+)\)", f.read_text(encoding="utf-8"))
        ):
            assert t in all_ids and t != k, (k, p.name, t)
        assert doc["sections"], k
        if p.stage in ("role", "duty", "proc"):
            for row in m["evidence"].values():
                if (ROOT / row["file"]).resolve() not in allowed:
                    raise ValueError(f"현행 사규 목록 재확인 · {row}")
        if not p.existing:
            assert doc.get("ref") and all(s["blocks"] for s in doc["sections"]), k
        yield p, f


def report(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def main():
    import tempfile

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.apply and (args.draft or args.output):
        parser.error("--apply는 단독으로 사용한다.")
    if args.output and args.output.resolve().is_relative_to(BASE.resolve()):
        parser.error("검토 경로는 문서 폴더 밖으로 지정한다.")
    cat = Catalog()
    practice_stage(cat)
    org_stage(cat, args.draft)
    rule_stage(cat, load("stage2"))
    apply_review(cat)
    with tempfile.TemporaryDirectory() as temp:
        folder = args.output or Path(temp)
        generated = list(schema_checks(cat, folder))
        print("문서", Counter(p.stage for p, f in generated), "보류·통합", Counter(r[2] for r in cat.skip))
        if args.apply:
            manifest = STAGE / "manifest.tsv"
            previous = {}
            if manifest.exists():
                with manifest.open(encoding="utf-8-sig") as stream:
                    previous = {row["문서 ID"]: row for row in csv.DictReader(stream, delimiter="\t")}
            if previous.keys() - cat.pages.keys():
                raise ValueError("기존판에서 제외되는 문서가 있다. 이력과 수동 편집 내용을 먼저 대조한다.")
            edits = []
            records = []
            for p, f in generated:
                target = p.existing or BASE / "업무" / f.name
                checksum = sha256(f.read_bytes()).hexdigest()
                if p.key in previous and (not target.is_file() or ROOT / previous[p.key]["파일"] != target):
                    raise ValueError(f"문서 이동·삭제 여부 확인 · {target}")
                if target.is_file():
                    current = sha256(target.read_bytes()).hexdigest()
                    if current != checksum and (
                        p.key in previous
                        and previous[p.key]["SHA256"] != current
                        or p.key not in previous
                        and not p.existing
                    ):
                        raise ValueError(f"기존 수정본 보존 · {target}")
                if not target.exists() or current != checksum:
                    edits.append((target, f))
                records.append(
                    (
                        p.key,
                        p.stage,
                        p.name,
                        p.parent or p.group,
                        target.relative_to(ROOT).as_posix(),
                        checksum,
                    )
                )
            for target, f in edits:
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
                    handle.write(f.read_bytes())
                    tmp = Path(handle.name)
                tmp.chmod(0o644)
                tmp.replace(target)
            report(manifest, ["문서 ID", "구분", "업무명", "상위 ID 또는 경로", "파일", "SHA256"], records)
            report(
                STAGE / "등록근거.tsv", ["단계", "문서 ID", "업무명", "처리", "원본", "위치"], cat.events
            )
            report(STAGE / "보류와통합.tsv", ["단계", "후보", "사유", "원본", "위치"], cat.skip)
            print("변경", len(edits))


if __name__ == "__main__":
    main()
