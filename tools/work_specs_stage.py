"""Extract work checks from complete, numbered LHCS sections in the retained snapshot."""

from collections import Counter, defaultdict
from pathlib import Path
import csv
import json
import re
from html import unescape

ROOT = Path(__file__).resolve().parents[1]
FILE = "sources/lh-public/collection-2026-12-25/lhcs.jsonl"
INDEX = ROOT / "research/lh-public-inventory/전문시방서-2026-12-25.tsv"
OUTPUT = ROOT / "research/work-expansion/stage3_specs.jsonl"
FAMILY = dict(
    zip(
        "10 11 14 21 24 27 31 34 41 44 51 57 61".split(),
        "공사일반 지반·기초 콘크리트·강구조 가설공사 교량 터널 설비 조경 건축 도로 하천 상수도 하수도".split(),
    )
)
FACILITIES = dict(
    zip(
        "20 25 30 35 45 50 55 60 65 70 75 80 85 90".split(),
        "배관·보온 열원·공조 위생·급수 자동제어 소방기계 가스·에너지 승강설비 수변전·전원 배관·배선 조명 통신·제어 피뢰·소방전기 옥외전기 환경설비".split(),
    )
)
CATEGORIES = {
    "제출물 검토": r"제출물|공사기록서류|제출서류",
    "현장 품질관리": r"현장품질관리|시공검사|시공품질관리|품질관리|현장시험|시공검측",
    "자재 품질관리": r"자재품질관리|재료품질관리|자재검사|공장검사",
    "시운전 확인": r"시운전|시운전및조정|시운전및검사|시운전및점검",
    "품질보증 검토": r"품질보증",
    "보수·재시공 확인": r"보수및재시공|보수및재시공방법",
    "시공조건 확인": r"시공조건확인",
    "발주자 교육 확인": r"발주자교육",
}


def norm(text):
    return re.sub(r"\s+", " ", unescape(text or "")).strip()


def extract(rows):
    """Omit clauses with detached tables, equations, images or mixed section boundaries."""
    blocks = []
    parent = None
    for row in rows:
        level = row["cont_level"]
        if level <= 2:
            parent = None
            key = norm(row["table_content"]).replace(" ", "")
            kind = next((k for k, v in CATEGORIES.items() if re.fullmatch(v, key)), None)
            if level == 2 and kind and re.match(r"^\d+\.\d+\s", norm(row["group_title"])):
                parent = dict(kind=kind, label=norm(row["group_title"]), parts={}, skip=False)
                blocks.append(parent)
                heading = parent["label"]
                stem = heading.split()[0]
            continue
        if parent is None:
            continue
        tag = (row["cont_type_cd"] or "")[-4:-2]
        html = row["full_content"] or ""
        if tag in ["TB", "PI", "SS", "E1"] or re.search(r"<(?:table|img|svg|math|sup|sub)\b", html, re.I):
            parent["skip"] = True
            continue
        line = norm(re.sub("<[^>]+>", " ", html))
        if not line or line in ["내용 없음", "내용없음", "해당 없음", "해당없음"]:
            continue
        if tag == "N1":
            heading = norm(row["group_title"])
            if not heading.startswith(stem + ".") or len(heading) > 66:
                parent["skip"] = True
        elif re.search("[가-힣a-zA-Z0-9]", line):
            if len(line) > 640 or re.search(
                r"[�\ue000-\uf8ff]|\(서명\)|\s\(인\)|\[\^|https?://|[<>]", line
            ):
                parent["skip"] = True
            parent["parts"].setdefault(heading, []).append(line)
    return blocks


def generate():
    with INDEX.open(encoding="utf-8-sig") as stream:
        info = {r["코드"]: r for r in csv.DictReader(stream, delimiter="\t")}
    names = Counter(row["명칭"] for row in info.values())
    items = []
    signatures = Counter()
    for pos, entry in enumerate(map(json.loads, (ROOT / FILE).open(encoding="utf-8")), 1):
        code = entry["payload"]["docCode"]
        name = info[code]["명칭"]
        date = info[code]["개정일"]
        if date == "미표기" or entry["payload"]["ymd"] != date:
            continue
        family = FAMILY[code.split()[1]]
        if family == "설비":
            family += "/" + FACILITIES[code.split()[2]]
        grouped = defaultdict(list)
        for block in extract(entry["data"]):
            if not block["skip"] and block["parts"]:
                grouped[block["kind"]].append(block)
        for kind, blocks in grouped.items():
            parts = {}
            for block in blocks:
                parts.update(block["parts"])
            text = " ".join(x for lines in parts.values() for x in lines)
            signature = re.sub(r"\s+", "", text)
            if len(signature) < 95 or len(text) > 5100 or len(parts) > 24:
                continue
            if not re.search(
                "검사|승인|검토|제출|시험|확인|검수|검측|보고|기록|공사감독|평가|입회|교육|시운전|재시공",
                text,
            ):
                continue
            if re.search(r"(?:다음과 같[다으]|다음과 같이|각 호의|아래와 같[다으]|[：:])\.?$", text):
                continue
            if any(re.search(r"(?: 및| 또는|에 관한)$", x) for lines in parts.values() for x in lines):
                continue
            signatures[signature] += 1
            labels = ", ".join(b["label"] for b in blocks)
            leaf = name + (" (" + code + ")" if names[name] > 1 else "")
            related = ["pub25_kc_" + code.replace(" ", "")]
            for word, target in [
                ("시공상세도|시공계획서", "work_cm_construction_plan"),
                ("자재공급원|공급원승인|자재승인", "work_cm_material_approval"),
                ("품질시험계획", "work_cm_quality_plan"),
                ("시운전계획", "work_cm_commissioning"),
            ]:
                if re.search(word, signature):
                    related.append(target)
            src = f"국가건설기준센터, 한국토지주택공사 전문시방서 「{name}」, {code}, {date} 개정판, {labels}."
            focus = list(
                dict.fromkeys(
                    re.sub(r"^[.\d]+\s*", "", h) for h in parts if h not in (b["label"] for b in blocks)
                )
            )
            focus = [v for v in focus if v and "일반사항" not in v and len(v) < 25]
            caption = " · ".join(focus[:4])
            intro = (
                f"「{name}」({date} 개정판) {labels}에 따른 "
                + (caption + " 관련 " if caption else "")
                + "확인 사항이다."
            )
            items.append(
                (
                    signature,
                    dict(
                        title=leaf + " " + kind,
                        group="건설·안전/" + kind + "/" + family,
                        intro=intro,
                        sections=parts,
                        file=FILE,
                        locator=f"{code}, {date}, {labels} · JSONL {pos}행",
                        citation=src,
                        related=related,
                        code=code,
                        aliases=[code + " " + kind],
                    ),
                )
            )
    for signature, row in items:
        # Reuse identical general clauses in their original reference pages.
        if signatures[signature] == 1:
            yield row


if __name__ == "__main__":
    data = list(generate())
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data), encoding="utf-8")
    print(len(data), Counter(r["group"].split("/")[1] for r in data), encoding="utf-8")
