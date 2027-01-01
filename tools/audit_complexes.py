"""Audit the registered 2026-12-24 LH complex links against the retained snapshots."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from functools import lru_cache
import re
from xml.etree import ElementTree
from zipfile import ZipFile

from build_preview_data import ROOT, read_front_matter
from import_lh_complexes_notices import (
    NATIONAL_FILE, RENTAL_FILE, metadata_text, read_csv, store,
)
from migrate_project_tree import ABBREV, HQ, PROVINCES, block_key

SNAPSHOT = ROOT / "sources/lh-public/complex-notice-2026-12-24"
DOCUMENTS = ROOT / "design/문서"
AUDIT = ROOT / "research/lh-public-inventory/단지검수-20.tsv"
INCHEON = PROVINCES["인천"]
ADMIN_HQ = re.compile(r"지역본부|특별본부|시청|군청|구청|도청")
NONHOUSING = {"업무시설(임대)", "임대상가", "아파트형공장(임대)+지원시설(임대)"}
ADMIN_TENURE = ("기존주택전세임대", "신혼부부전세임대", "대학생전세임대")
SHORT_CITY_ALIASES = {
    "부산광역시": {"진구": "부산진구"},
    "경상남도": {"마산시": "창원시", "진해시": "창원시"},
    "충청북도": {"청원군": "청주시"},
    "충청남도": {"당진군": "당진시"},
}
MOVES = {
    ("충청남도", "연기군"): "세종특별자치시",
    ("경상북도", "군위군"): "대구광역시/군위군",
}
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SPACE = re.compile(r"\s+")


def metadata():
    entries = {}
    for category in ("조직", "사업", "자료"):
        for path in (DOCUMENTS / category).glob("*.md"):
            fields, body = read_front_matter(path)
            entries[fields["id"]] = (path, fields, body)
    return entries


def area_vocabulary(national):
    catalog = defaultdict(set)
    aliases = {}
    for code, (_, row) in national.items():
        name = re.fullmatch(r"전세\((.+)\)", row["단지명"])
        if not code.startswith("L") or not name:
            continue
        location = name[1]
        for prefix in sorted(ABBREV, key=len, reverse=True):
            if not location.startswith(prefix):
                continue
            province = ABBREV[prefix]
            city = location[len(prefix):]
            if city:
                catalog[province].add(city)
                aliases[location] = f"{province}/{city}"
            break
    catalog[INCHEON].update(("서구", "동구", "중구", "남구"))
    catalog["전남광주통합특별시"].add("함평군")
    catalog["대구광역시"].add("군위군")
    catalog["경기도"].update(("김포시", "구리시"))
    return catalog, aliases


def municipality(rest, province, catalog):
    if province == "세종특별자치시":
        return province
    options = {city: city for city in catalog[province]}
    options.update(SHORT_CITY_ALIASES.get(province, {}))
    for government, alias in MOVES:
        if government == province:
            options[alias] = alias
    for label in sorted(options, key=len, reverse=True):
        if rest.startswith(label):
            return MOVES.get((province, label), f"{province}/{options[label]}")
        if label.endswith(("군", "시")) and re.match(rf"^{re.escape(label[:-1])}(?:\s|$)", rest):
            return f"{province}/{options[label]}"
    return province


def office_name(value):
    return value.replace("지사", "지역본부")


def address_route(address, hq, catalog):
    if not address or ADMIN_HQ.search(address):
        return None
    for prefix in sorted(ABBREV, key=len, reverse=True):
        if address.startswith(prefix):
            result = municipality(address[len(prefix):].strip(), ABBREV[prefix], catalog)
            if "/" in result or result == PROVINCES["세종"]:
                return result
    possible = HQ.get(re.sub(r"(지역|특별)본부$", "", hq), "").split()
    city = address.split()[0]
    exact_cities = {f"{PROVINCES[place]}/{city}" for place in possible if city in catalog[PROVINCES[place]]}
    return exact_cities.pop() if len(exact_cities) == 1 else None


def title_route(title, aliases):
    compact = re.sub(r"\s+", "", title)
    return aliases.get(re.sub(r"^전세\((.+)\)$", r"\1", compact)) or next(
        (aliases[loc] for loc in sorted(aliases, key=len, reverse=True) if f"({loc})" in compact),
        None,
    )


def write(path, fields, body):
    store(path, metadata_text(fields) + "\n\n" + "\n".join(body).strip() + "\n")


def changed_category(national, rental):
    if national and national.get("주택유형") in NONHOUSING:
        return None
    if (not national or national.get("주택유형") in {"", "분양단지"}) and rental and all(
        row["구분"] == "건설(매입)" for _, row in rental
    ):
        return "주거복지"
    if national and national.get("주택유형") == "장기전세" and national.get("임대유형") == "건설임대":
        return "공공주택"
    return None


@lru_cache
def housing_rows(file):
    return re.findall(r'<tr class="detailView"\s+data-bzdtCd="(\d+)"\s+data-hcBlkCd="([^"]+)"',
                      (ROOT / file).read_text(encoding="utf-8"))


@lru_cache
def word_tables(file):
    with ZipFile(ROOT / file) as archive:
        document = ElementTree.fromstring(archive.read("word/document.xml"))
    return [[[
        "".join(node.text or "" for node in cell.iter(WORD + "t")) for cell in row.findall(WORD + "tc")
    ] for row in table.findall(WORD + "tr")] for table in document.iter(WORD + "tbl")]


def check_buildings(entries):
    confirmed, warnings = 0, []
    for key, (_, document, _) in sorted(entries.items()):
        if not key.startswith("house_"):
            continue
        parents = document.get("project_parents", [])
        if len(parents) != 1 or parents[0]["target"] != "site_" + key:
            warnings.append((key, "대상 ID 불일치"))
            continue
        site = entries["site_" + key][1]
        ref = parents[0]["ref"]
        evidence = document["evidence"][ref]
        source, location = evidence["file"], evidence["locator"]
        if site.get("evidence", {}).get(ref) != evidence:
            warnings.append((key, "대상과 사업의 원본 위치 불일치"))
            continue
        coded = re.fullmatch(r"house_(\d+)_(\d+)", key)
        monthly = re.fullmatch(r"DOCX 표 (\d+), 제목행 포함 (\d+)행, (.+)", location)
        if coded and tuple(coded.groups()) in housing_rows(source):
            confirmed += 1
        elif monthly:
            table, row, label = monthly.groups()
            available = word_tables(source)
            if int(table) <= len(available) and int(row) <= len(available[int(table) - 1]):
                cells = available[int(table) - 1][int(row) - 1]
                if len(cells) > 4 and SPACE.sub("", cells[4] + cells[3]) == SPACE.sub("", label):
                    confirmed += 1
                    continue
            warnings.append((key, "인용 위치의 월간 현황 원본명 확인 필요"))
        else:
            warnings.append((key, "인용 위치의 공사현황 원본 코드 확인 필요"))
    return confirmed, warnings


def check_record_refs(fields, code, national_line, rental_rows):
    expected = {NATIONAL_FILE: [national_line]} if national_line else {}
    if rental_rows:
        expected[RENTAL_FILE] = [row for row, _ in rental_rows]
    for item in fields.get("evidence", {}).values():
        file = item["file"].rsplit("/", 1)[-1]
        if file not in expected:
            continue
        rows = expected.pop(file)
        span = str(rows[0]) if len(rows) == 1 else f"{rows[0]}~{rows[-1]}"
        if f"원본 CSV {span}행(제목행 포함), 단지코드 {code}" != item["locator"]:
            return False
    return not expected


def inspect(apply=False):
    entries = metadata()
    national = {r["단지코드"]: (line, r) for line, r in read_csv(SNAPSHOT / NATIONAL_FILE)}
    rental = defaultdict(list)
    for line, row in read_csv(SNAPSHOT / RENTAL_FILE):
        rental[row["단지코드"]].append((line, row))
    codes = sorted((national.keys() | rental.keys()) - {"XXXXXX"})
    catalog, aliases = area_vocabulary(national)
    organized = {m["title"]: k for k, (_, m, _) in entries.items() if m["type"] == "조직"}
    building_confirmed, building_warnings = check_buildings(entries)
    by_site = defaultdict(list)
    for code in codes:
        cid = "complex_" + code.lower()
        links = entries[cid][1].get("record_links", [])
        if links and links[0]["kind"] == "단지등록":
            by_site[links[0]["target"]].append(code)
    rows, counts = [], Counter()
    site_updates = {}
    for code in codes:
        cid = "complex_" + code.lower()
        fp, fields, body = entries[cid]
        natline, nat = national.get(code, (0, {}))
        rents = rental[code]
        r = rents[0][1] if rents else {}
        name = nat.get("단지명") or r.get("단지명", "")
        hq = office_name(nat.get("지역본부") or r.get("지역본부명", ""))
        registered_hqs = {office_name(row.get("지역본부") or row.get("지역본부명", ""))
                          for row in [nat, *(entry[1] for entry in rents)]} - {""}
        links = fields.get("record_links", [])
        target = links[0]["target"] if links else ""
        site = entries.get(target)
        original = " | ".join(site[1].get("regions", [])) if site else ""
        typ = nat.get("주택유형", "")
        address = title_route(name, aliases)
        candidates = {a for row in [nat, *(entry[1] for entry in rents)]
                      if (a := address_route(row.get("주소", ""), hq, catalog))}
        is_admin = code.startswith(("L", "P")) or typ.startswith(ADMIN_TENURE) or (
            not nat.get("주소") and "전세임대" in name
        )
        if not is_admin and len(candidates) == 1:
            address = candidates.pop()
        result = []
        if not check_record_refs(fields, code, natline, rents):
            result.append("단지 원본 각주 위치 대조 필요")
        if not links:
            result.append("식별 불충분·테스트·미사용 원본 자료만 유지")
        office = office_name(r.get("지역본부명", ""))
        if len(registered_hqs) > 1 and not (site and any(
            line.startswith(f"- 건설임대 단지정보의 등록본부 · {office} [^") for line in site[2]
        )):
            result.append("원본별 등록본부 병기")
            if target.startswith("site_"):
                site_updates.setdefault(target, {})["rental_office"] = office
        if len(candidates) > 1:
            result.append("주소 후보 상충")
        if links and links[0]["kind"] == "등록본부" and organized.get(hq) != target:
            if hq in organized:
                links[0]["target"] = organized[hq]
                result.append("등록본부 정정")
                if apply:
                    write(fp, fields, body)
            else:
                result.append("등록본부 확인 보류")
        if links and links[0]["kind"] == "단지등록" and site:
            _, m, _ = site
            if m["id"].startswith(("site_house_", "block_", "project_")) or len(by_site[target]) > 1:
                if address and all(not (region == address or address.startswith(region + "/") or
                                        region.startswith(address + "/")) for region in m["regions"]):
                    if not address.startswith(INCHEON):
                        result.append("건설 대상과 등록 행정구역 대조 필요")
                base_title = re.sub(r" 주택 블록$", "", m["title"])
                registered_block, target_block = block_key(name), block_key(base_title)
                if registered_block and target_block and registered_block != target_block:
                    result.append("건설 대상과 명시 블록 대조 필요")
                if re.fullmatch(r"site_house_\d{6}_\d{2}", target) and code.startswith("B"):
                    if target != f"site_house_{code[1:7]}_{code[7:]}":
                        result.append("건설 대상과 등록 코드 대조 필요")
            if len(by_site[target]) == 1 and target.startswith("site_") and not target.startswith("site_house_"):
                category = changed_category(nat, rents)
                if address and len(m["regions"]) == 1 and address != original and not (
                    address.startswith(INCHEON) or original.startswith(INCHEON)
                ):
                    site_updates.setdefault(target, {})["regions"] = [address]
                    result.append("시·군·구 경로 및 소재지 보정")
                if category and category != m["project_type"]:
                    site_updates.setdefault(target, {}).update(project_type=category, code=code)
                    result.append("단지유형 보정")
                if typ in NONHOUSING and m["project_type"] == "공공주택" and (
                    any("로 등록된 주택 자료이다." in line for line in body)
                    or any("의 주택 등록 대상이다." in line or line.startswith("- 등록 세대수 ·")
                           for line in site[2])
                ):
                    result.append("비주거 등록 항목 표시")
                    site_updates.setdefault(target, {})["nonhousing"] = True
                    if apply:
                        updated = [line.replace("로 등록된 주택 자료이다.", "로 등록된 비주거 자료이다.") for line in body]
                        if updated != body:
                            write(fp, fields, updated)
        if not result:
            result.append("대조 완료")
        counts.update(result)
        rows.append([cid, name, hq, target, original, address or "", typ, " · ".join(result)])
    if apply:
        for id, changes in site_updates.items():
            path, fields, body = entries[id]
            old_location = " ".join(fields["regions"][0].split("/"))
            if "regions" in changes:
                fields["regions"] = changes["regions"]
                body = [line.replace(old_location + "의", " ".join(fields["regions"][0].split("/")) + "의")
                        if line.startswith(old_location + "의") else line for line in body]
            if "project_type" in changes:
                fields["project_type"] = changes["project_type"]
                if fields["project_type"] == "공공주택":
                    body = [line.replace("의 지역 단위 등록 항목이다.", "의 주택 등록 대상이다.") for line in body]
                elif fields["project_type"] == "주거복지":
                    note = f"단지등록-complex_{changes['code'].lower()}-건설임대"
                    if note in fields["evidence"]:
                        for i, line in enumerate(body):
                            if "의 주택 등록 대상이다." in line:
                                updated = line.replace("의 주택 등록 대상이다.", "의 매입 방식으로 등록된 주택이다.")
                                body[i] = updated if f"[^{note}]" in updated else f"{updated} [^{note}]"
            if changes.get("nonhousing"):
                body = [line.replace("의 주택 등록 대상이다.", "의 비주거 등록 대상이다.") for line in body]
                body = [line.replace("- 등록 세대수 ·", "- 원본 세대수 열의 값 ·").replace("세대 [^", " [^").replace("  [^", " [^")
                        if line.startswith("- 등록 세대수 ·") else line for line in body]
            if "rental_office" in changes:
                note = f"단지등록-complex_{id.removeprefix('site_')}-건설임대"
                if note in fields["evidence"]:
                    line = f"- 건설임대 단지정보의 등록본부 · {changes['rental_office']} [^{note}]"
                    if line not in body:
                        position = next(i for i, text in enumerate(body) if text.startswith("- 지역본부 ·"))
                        body.insert(position + 1, line)
            write(path, fields, body)
    print(f"단지 {len(codes)}개, 공유 대상 {sum(len(codes) > 1 for codes in by_site.values())}개, 변경 대상 문서 {len(site_updates)}개")
    print(counts)
    print(f"건설사업 공식 원본 대조 {building_confirmed}개, 확인 필요 {len(building_warnings)}개")
    for warning in building_warnings:
        print(*warning, sep="\t")
    if apply and site_updates:
        with AUDIT.open("w", encoding="utf-8-sig", newline="") as stream:
            w = csv.writer(stream, delimiter="\t", lineterminator="\n")
            w.writerow(["자료 ID", "단지명", "등록본부", "기존 연결 ID", "기존 경로", "원본 확인 경로", "원본 주택유형", "처리"])
            w.writerows(rows)
            w.writerows([key, "", "", "site_" + key, "", "", "", status] for key, status in building_warnings)
    else:
        for row in rows:
            if row[-1] != "대조 완료":
                print("\t".join(row))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    inspect(parser.parse_args().apply)
