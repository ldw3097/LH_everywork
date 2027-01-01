"""One-time, offline migration of the 2026-12-24.18 Markdown snapshot to schema 4.

Run without --apply for an audit only. Never re-import the old snapshot onto edited pages.
"""

from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import csv
import json
import re

from build_preview_data import ROOT, make_release, read_front_matter
from import_lh_complexes_notices import (
    DOCUMENTS,
    NATIONAL_FILE,
    RENTAL_FILE,
    MATCH_FILE,
    NOTICE_FILE,
    read_csv,
    doc_link,
    metadata_text,
    store,
    tidy,
)

BASE = ROOT / "sources/lh-public/complex-notice-2026-12-24"
AUDIT = ROOT / "research/lh-public-inventory/단지-공고-연결-2026-12-24.19.tsv"
A5 = "house_104881_05"
RENT = "2015122300021238"
PROVINCES = dict(
    zip(
        "서울 부산 대구 인천 광주 대전 울산 세종 경기 강원 충북 충남 전북 전남 경북 경남 제주".split(),
        "서울특별시 부산광역시 대구광역시 인천광역시 전남광주통합특별시 대전광역시 울산광역시 세종특별자치시 경기도 강원특별자치도 충청북도 충청남도 전북특별자치도 전남광주통합특별시 경상북도 경상남도 제주특별자치도".split(),
    )
)
ABBREV = {
    **PROVINCES,
    **{p: p for p in PROVINCES.values()},
    "광주광역시": PROVINCES["광주"],
    "전라남도": PROVINCES["전남"],
    "강원도": PROVINCES["강원"],
    "전라북도": PROVINCES["전북"],
    "제주도": PROVINCES["제주"],
}
ABBREV.update(
    {a + "시": PROVINCES[a] for a in "서울 부산 대구 인천 대전 울산 세종".split()}
)
HQ = {
    "서울": "서울 경기",
    "인천": "인천 경기",
    "경기남부": "경기",
    "경기북부": "경기",
    "경남": "경남",
    "대구경북": "대구 경북",
    "전북": "전북",
    "광주전남": "광주 전남",
    "부산울산": "부산 울산",
    "강원": "강원",
    "제주": "제주",
    "대전충남": "대전 충남",
    "충북": "충북",
    "세종": "세종",
}
CHANGE = re.compile(r"^(?:\s*\[(?:\d차\s*)?(정정|취소|중단)공고\]\s*)+")


def compact(v):
    return re.sub(r"\s+", "", v).upper()


def block_key(v):
    """Only match an explicit letter/number block. Keep A2-7 distinct from A27."""
    v = re.sub(r"\((공공주택|복합개발)\)", "", compact(v))
    m = re.match(
        r"^([가-힣0-9]+?)([A-Z]{1,2})-?0*(\d+(?:-\d+)?)(?:BL|블록|블럭|단지|$)", v
    )
    return "".join(m.groups()) if m else ""


def projection(routes, category, role="대상"):
    return dict(project_role=role, regions=routes, project_type=category)


def under(parents, note, role):
    return dict(
        project_role=role, project_parents=[dict(target=p, ref=note) for p in parents]
    )


def clean_file(title):
    return re.sub(r'[<>:"/\\|?*]', "·", title)[:56].strip(" .")


class Migration:
    def __init__(self):
        self.files, self.meta, self.body = {}, {}, {}
        for p in DOCUMENTS.glob("*/*.md"):
            m, lines = read_front_matter(p)
            k = m["id"]
            if "record_links" in m or "project_role" in m:
                raise ValueError(
                    "이미 전환한 문서가 있다. 기존 문서를 덮어쓰지 않는다."
                )
            self.files[k], self.meta[k], self.body[k] = p, m, "\n".join(lines).strip()
        self.old = set(self.files)
        self.org = {m["title"]: k for k, m in self.meta.items() if m["type"] == "조직"}
        self.audit = {}
        self.matches = defaultdict(list)
        with (BASE / MATCH_FILE).open(encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                self.matches[row["원천 ID"]].append(row["사업 ID"])
        self.nat = {r["단지코드"]: r for _, r in read_csv(BASE / NATIONAL_FILE)}
        self.rent = {r["단지코드"]: r for _, r in read_csv(BASE / RENTAL_FILE)}
        self.codes = sorted((self.nat.keys() | self.rent.keys()) - {"XXXXXX"})
        self.notices = json.loads((BASE / NOTICE_FILE).read_text())[1]["dsList"]
        self.cities = defaultdict(set)
        self.by_name = {}
        # The snapshot's own county-level registers supply the place vocabulary.
        for k in self.codes:
            if k.startswith("L"):
                name = self.nat[k]["단지명"][3:-1]
                if name.startswith("세종"):
                    self.by_name[name] = PROVINCES["세종"]
                else:
                    p, city = PROVINCES[name[:2]], name[2:]
                    self.cities[p].add(city)
                    self.by_name[name] = p + "/" + city
        self.cities["인천광역시"].update(["서구", "동구", "중구"])
        self.cities["대구광역시"].add("군위군")
        for short, cities in [
            ("인천", ["동구", "서구", "중구", "남구"]),
            ("대구", ["군위군"]),
        ]:
            for city in cities:
                self.by_name[short + city] = PROVINCES[short] + "/" + city
        self.sites = defaultdict(list)
        self.block_index = defaultdict(set)
        self.by_project = {}
        self.direct = {}
        self.names = Counter(self.name(k) for k in self.codes)

    def name(self, k):
        return self.nat.get(k, {}).get("단지명") or self.rent.get(k, {}).get(
            "단지명", ""
        )

    def source(self, k, ref):
        line = next(
            x for x in self.body[k].splitlines() if x.startswith(f"[^{ref}]: 출처")
        )
        return line, self.meta[k].get("evidence", {}).get(ref)

    def create(self, k, title, fields, text, sources, short=None, related=()):
        if k in self.files:
            raise ValueError(k)
        m = dict(id=k, type="사업", title=title, **fields)
        if short and short != title:
            m["tree_title"] = short
        if related:
            m["related"] = list(dict.fromkeys(related))
        defs = {}
        for origin, ref in sources:
            line, evidence = self.source(origin, ref)
            defs[ref] = line
            if evidence:
                m.setdefault("evidence", {})[ref] = evidence
        self.files[k] = DOCUMENTS / "사업" / f"{clean_file(title)} ({k}).md"
        self.meta[k] = m
        self.body[k] = f"# {title}\n\n{text}\n\n## 각주\n\n" + "\n".join(defs.values())

    def connect(self, key, raw, target, kind, ref, reason):
        m = self.meta[raw]
        m.setdefault("record_links", []).append(dict(target=target, kind=kind, ref=ref))
        self.audit[key] = [
            raw,
            key,
            m["title"],
            kind,
            target,
            self.meta[target]["title"],
            reason,
        ]

    def locate(self, k):
        n, r = self.nat.get(k, {}), self.rent.get(k, {})
        name = compact(self.name(k))
        hq = re.sub("(지역|특별)본부$", "", n.get("지역본부") or r["지역본부명"])
        possible = {PROVINCES[p] for p in HQ[hq].split()}
        # Administrative codes can carry a government office's address, not housing.
        if (
            name.startswith(
                ("마산삼계", "마산회원", "마산대내", "마산현동", "진해자은", "진해석동")
            )
            and hq == "경남"
            and not (r.get("주소") or n.get("주소"))
        ):
            return "경상남도/창원시", "단지명과 지역본부 대조"
        if (
            name.startswith(("행정중심복합도시", "행복도시첫마을", "조치원"))
            and hq == "세종"
        ):
            return PROVINCES["세종"], "단지명과 세종특별본부"
        if (
            k.startswith(("L", "P", "H"))
            or "전세" in name
            or n.get("주택유형") == "기존주택전세임대"
        ):
            for label, route in self.by_name.items():
                if label in name:
                    return route, "단지명에 명시된 관리 지역"
            if "부천" in name and any(
                g in name for g in ("소사구", "원미구", "오정구")
            ):
                return "경기도/부천시", "단지명에 명시된 관리 지역"
            for p in sorted(possible):
                for city in sorted(self.cities[p]):
                    if (
                        len(city) > 2
                        and city in name
                        and city not in ("광주시", "고성군")
                    ):
                        return p + "/" + city, "단지명 시군구와 지역본부"
            for abbr, p in PROVINCES.items():
                if p in possible and "(" + abbr + ")" in name:
                    return p, "단지명 시도와 지역본부"
        elif not k.startswith(("L", "P")) and "전세" not in name:
            for row in [r, n]:
                address = row.get("주소", "")
                if not address or re.search(
                    "지역본부|특별본부|시청|군청|구청|도청", address
                ):
                    continue
                first = address.split()[0]
                province = ABBREV.get(first) or next(
                    (p for p in PROVINCES.values() if address.startswith(p)), None
                )
                if province:
                    rest = compact(
                        address[len(first if first in ABBREV else province) :]
                    )
                    city = next(
                        (
                            c
                            for c in sorted(
                                self.cities[province], key=len, reverse=True
                            )
                            if rest.startswith(c)
                        ),
                        "",
                    )
                    return province + ("/" + city if city else ""), "등록 주소"
                cities = [p + "/" + first for p in possible if first in self.cities[p]]
                if len(cities) == 1:
                    return cities[0], "주소 시군구와 지역본부"
        choices = set()
        for p in possible:
            for c in self.cities[p]:
                if (
                    len(c) > 2
                    and (name.startswith(c) or "(" + c + ")" in name)
                    and not name.startswith(("광주시청", "광주광역", "광주전남"))
                ):
                    choices.add(p + "/" + c)
                if (
                    c.endswith(("시", "군"))
                    and len(c) >= 3
                    and not c.startswith(
                        (
                            "광주",
                            "연기",
                            "고성",
                            "광역",
                            "남해",
                            "영광",
                            "신안",
                            "강진",
                            "청양",
                            "가평군청",
                        )
                    )
                ):
                    if (
                        name.startswith(c[:-1])
                        and not name.startswith(
                            (
                                "하남미사도시가스",
                                "광주전남",
                                "서울산",
                                "대구광역",
                                "청주택",
                                "인천광역",
                                "광역시",
                                "경산업",
                                "공주택",
                                "목포항",
                            )
                        )
                    ) or "(" + c[:-1] + ")" in name:
                        choices.add(p + "/" + c)
        if len(choices) == 1:
            return choices.pop(), "단지명 지명과 지역본부"
        for abbr, p in PROVINCES.items():
            if (
                p in possible
                and name.startswith(abbr)
                and abbr != "경기"
                and not name.startswith(
                    ("서울산", "부산면", "광주전남", "대전충남", "대구경북", "부산울산")
                )
            ):
                return p, "단지명 시도와 지역본부"
        return "", "소재지 미확인"

    def prepare(self):
        for k in sorted(self.old):
            m = self.meta[k]
            if k.startswith(("notice_", "complex_")):
                if "related" in m:
                    keep = [v for v in m["related"] if self.meta[v]["type"] != "사업"]
                    if keep:
                        m["related"] = keep
                    else:
                        del m["related"]
            if m["type"] != "사업" or m.get("root"):
                continue
            if k.startswith(("project_welfare_", "project_senior_")):
                m["project_role"] = "과업"
            elif k.startswith(
                ("block_", "project_janghang_", "project_changneung_")
            ) or m["project_type"] in ("택지조성", "산업단지"):
                m["project_role"] = "대상"
            else:
                m["project_role"] = "사업"
            if k.startswith("house_"):
                self.by_project[k] = "site_" + k
            if m["project_type"] == "공공주택":
                label = re.sub(" 공동주택 건설$| 주택 블록$|블록 .*$", "", m["title"])
                key = block_key(label)
                if key:
                    self.block_index[key].add(self.by_project.get(k, k))
            if not k.startswith(("project_welfare_", "project_senior_")):
                # Replace old denormalized supply lists with source-side relations.
                self.body[k] = re.sub(
                    r"\n\n## (단지 등록 자료|공급·모집 공고|관련 상가 공급 공고)\n.*?(?=\n\n## )",
                    "",
                    self.body[k],
                    flags=re.S,
                )
                self.body[k] = re.sub(
                    r"\n\[\^(?:공고등록|단지등록)-[^\n]+", "", self.body[k]
                )
                if "evidence" in m:
                    m["evidence"] = {
                        r: v
                        for r, v in m["evidence"].items()
                        if not r.startswith(("공고등록-", "단지등록-"))
                    }
            if k == A5:
                m["related"].remove("complex_c02983")

    def assign(self):
        for code in self.codes:
            raw = "complex_" + code.lower()
            m = self.meta[raw]
            name = self.name(code)
            ref = next(iter(m["evidence"]))
            main = self.nat.get(code, {})
            hq = main.get("지역본부") or self.rent[code]["지역본부명"]
            if (
                not name
                or name.isdecimal()
                or re.search("테스트|사용금지|미사용|사용중지|TEST", name, re.I)
            ):
                self.audit[code] = [
                    raw,
                    code,
                    m["title"],
                    "보류",
                    "",
                    "",
                    "테스트·사용금지·미사용 또는 식별명 부재",
                ]
                continue
            routes, reason = self.locate(code)
            if reason in ("등록 주소", "주소 시군구와 지역본부") and self.rent.get(
                code, {}
            ).get("주소"):
                ref = "단지등록-" + raw + "-건설임대"
            target = None
            if self.matches[code]:
                target = self.by_project[self.matches[code][0]]
                reason = "기존 지구·블록 코드 대조"
            elif code == "C02983":
                target = "site_" + A5
                reason = "공고문 2쪽과 단지명·주택유형 대조"
            else:
                key = block_key(name)
                candidates = self.block_index[key] if key else set()
                if len(candidates) == 1:
                    candidate = next(iter(candidates))
                    org = candidate.removeprefix("site_")
                    if not routes or any(
                        x == routes
                        or x.startswith(routes + "/")
                        or routes.startswith(x + "/")
                        for x in self.meta[org]["regions"]
                    ):
                        target = candidate
                        reason = "공식 지구명과 블록 기호 일치"
            if not target and not routes:
                self.connect(
                    code,
                    raw,
                    self.org[hq],
                    "등록본부",
                    ref,
                    reason + " · 원본 지역본부만 연결",
                )
                continue
            if not target:
                target = "site_" + code.lower()
            self.sites[target].append((code, raw, ref, routes, reason))
        # Combine records only where the explicit block and municipality both agree.
        same = defaultdict(list)
        for target, rows in self.sites.items():
            if not target.startswith(("site_b", "site_c")):
                continue
            code, raw, ref, route, reason = rows[0]
            key = block_key(self.name(code))
            if (
                key
                and "/" in route
                and len(key) >= 5
                and not re.search(r"동|아파트|임대|주택|단지|분양", key)
            ):
                same[route, key].append(target)
        for ids in same.values():
            if len(ids) < 2:
                continue
            for extra in ids[1:]:
                self.sites[ids[0]].extend(self.sites.pop(extra))
        # Create block parents for current construction work, including sites without a registry match.
        for house, site in self.by_project.items():
            self.sites.setdefault(site, [])
        for site, rows in sorted(self.sites.items()):
            if site.startswith("site_house_"):
                house = site[5:]
                m = self.meta[house]
                regions = m.pop("regions")
                category = m.pop("project_type")
                label = m["title"].removesuffix(" 공동주택 건설")
                name = label + ("블록" if not label.endswith(("블록", "BL")) else "")
                if "BL " in label:
                    name = label.split("BL ")[0] + "블록"
                if label.endswith(" 00"):
                    name = label[:-3] + " 공동주택"
                if house == "house_monthly_a925483ca571":
                    name = "평택고덕 A-56블록"
                ref = next(
                    k
                    for k in ("월간현장상세", "공사현황", "월간현황")
                    if f"[^{k}]: 출처" in self.body[house]
                )
                notes = [(house, ref)]
                m.update(under([site], ref, "사업"), tree_title="공동주택 건설")
                intro = f"{regions[0].split('/')[-1]}의 {doc_link(m['title'], house)} 대상 블록이다. [^{ref}]"
                if house == A5:
                    notes.append((house, "공고문-단지구성"))
                    intro += "\n\n## 주택 구성\n\n- 전체 726호 중 공공분양은 484호, 행복주택은 242호이다. [^공고문-단지구성]\n- 두 단지코드는 같은 블록의 서로 다른 등록 자료이다. 블록 전체 규모는 모집공고의 공급대상 표를 따른다. [^공고문-단지구성]"
                district = [
                    x
                    for x in m.get("related", [])
                    if self.meta[x].get("project_type") == "택지조성"
                ]
                self.create(
                    site,
                    name,
                    projection(regions, category),
                    intro,
                    notes,
                    related=district,
                )
            elif site not in self.files:
                code, raw, ref, route, _ = rows[0]
                row = self.nat.get(code, {})
                name = self.name(code)
                admin = (
                    code.startswith(("P", "L"))
                    or "전세" in name
                    or "전세임대" in row.get("주택유형", "")
                )
                welfare = (
                    admin
                    or row.get("임대유형") == "매입임대"
                    or re.search("집주인|매입임대", name + row.get("주택유형", ""))
                )
                category = "주거복지" if welfare else "공공주택"
                title = name + (" · " + code if self.names[name] > 1 else "")
                where = " ".join(route.split("/"))
                kind = "지역 단위 등록 항목" if admin else "주택 등록 대상"
                text = f"{where}의 {kind}이다. LH 단지정보의 등록명은 {doc_link(name, raw)}이며 단지코드는 {code}이다. [^{ref}]"
                facts = []
                for label, field in [
                    ("주택유형", "주택유형"),
                    ("임대유형", "임대유형"),
                    ("지역본부", "지역본부"),
                ]:
                    if row.get(field):
                        facts.append(f"- {label} · {row[field]} [^{ref}]")
                if (
                    not admin
                    and row.get("세대수", "").isdigit()
                    and int(row["세대수"]) > 1
                ):
                    facts.append(f"- 등록 세대수 · {int(row['세대수']):,}세대 [^{ref}]")
                if facts:
                    text += "\n\n## 등록 현황\n\n" + "\n".join(facts)
                if len(rows) > 1:
                    title = block_key(name) + "블록"
                    text = (
                        f"{where}에서 같은 지구명과 블록 기호로 등록된 주택의 묶음이다. 각 코드의 주택유형과 세대수는 해당 등록 자료를 따른다. "
                        + " ".join(f"[^{r[2]}]" for r in rows)
                    )
                notes = [(r[1], r[2]) for r in rows]
                if row and len(rows) == 1:
                    main = "단지등록-" + raw + "-전국"
                    facts = [line.replace(f"[^{ref}]", f"[^{main}]") for line in facts]
                    if facts:
                        text = (
                            text.split("\n\n## 등록 현황")[0]
                            + "\n\n## 등록 현황\n\n"
                            + "\n".join(facts)
                        )
                    notes.append((raw, main))
                self.create(site, title, projection([route], category), text, notes)
            if rows:
                self.meta[site]["aliases"] = list(
                    dict.fromkeys(
                        self.meta[site].get("aliases", []) + [r[0] for r in rows]
                    )
                )
            for code, raw, ref, route, reason in rows:
                self.direct[code] = site
                self.connect(code, raw, site, "단지등록", ref, reason)

    def routes_for(self, row):
        code, area, title = (row[k] for k in ("PAN_ID", "CNP_CD_NM", "PAN_NM"))
        # These API rows use '전국' even when the heading names one or more locations.
        named = {
            "2015122300021086": [
                "서울특별시/" + g
                for g in "강동구 강서구 금천구 노원구 동대문구 서대문구 서초구 성북구 은평구".split()
            ],
            "2015122300021127": [
                "전남광주통합특별시/" + g for g in "동구 서구 남구 북구 광산구".split()
            ],
            "2015122300021113": ["경기도/수원시"],
            "2015122300021114": ["경기도/안성시"],
            "BN-0001360": ["경기도/고양시", "경기도/파주시"],
            "BN-0001358": ["경기도/양주시"],
            "BN-0001355": ["인천광역시/계양구"],
            "BN-0008189": ["경기도/남양주시"],
            "BN-0001354": ["경기도/성남시"],
            "BN-0008166": ["경상북도/포항시"],
            "BN-0008158": ["경기도/부천시"],
            "BN-0001340": ["경기도/과천시"],
            "BN-0008122": ["경기도/의왕시"],
            "BN-0008121": ["경기도/의왕시"],
            "BN-0008120": ["경기도/의왕시"],
            "2015122300021213": ["경기도/김포시"],
            "2015122300021186": ["대전광역시", "충청남도"],
            "2015122300021018": ["대구광역시", "경상북도/경산시"],
            "2015122300020933": ["경상남도/거창군"],
            "2015122300020928": ["경상남도/의령군"],
        }
        if code in named:
            return named[code]
        if area not in self.cities:
            return []
        places = set()
        text = CHANGE.sub("", title)
        for city in self.cities[area]:
            if len(city) > 2 and city in text:
                places.add(area + "/" + city)
            elif len(city) == 2 and re.search(
                r"(?:^|[ (\[]|" + area + ")" + city + r"(?:지역|[ )\],]|$)", text
            ):
                places.add(area + "/" + city)
            elif (
                city.endswith(("시", "군"))
                and len(city) >= 3
                and text.startswith(city[:-1])
                and not city.startswith(("광주", "고성", "남해", "신안", "영광"))
            ):
                places.add(area + "/" + city)
        return sorted(places) or [area]

    def targets(self, rows):
        row = rows[0]
        id = row["PAN_ID"]
        known = list(
            dict.fromkeys(
                self.by_project.get(x, x)
                for r in rows
                for x in self.matches[r["PAN_ID"]]
            )
        )
        if row["UPP_AIS_TP_NM"] == "토지":
            return known or (["industry_aebad77a53e5"] if id == "BN-0008166" else [])
        # Multiple named sites in a single heading are one task, even across cities.
        manual = {
            "0000061199": [
                "project_janghang_a2",
                "project_janghang_a4",
                "project_janghang_a5",
            ],
            "BN-0001359": ["project_janghang_a2", "C03022", "C02996"],
            "BN-0001360": ["C02723", "project_janghang_a5", "C02898", "B10082522"],
            "BN-0001358": ["C02654", "C02892", "C02870", "C02923", "C02831"],
            "BN-0001354": ["site_house_105466_01"],
            "BN-0001355": ["site_house_105130_01"],
            "BN-0001340": ["C02956"],
            "2015122300021230": ["C00307"],
            "2015122300020605": ["C02691"],
            "2015122300020964": ["C00313"],
            "2015122300021108": ["C02712", "C02816"],
            "2015122300020947": ["C02475"],
            "2015122300020953": ["C02475"],
            "2015122300020948": ["C02623"],
            "2015122300020989": ["C02906", "C02908"],
            "2015122300021001": ["C02807"],
            "2015122300020992": [],
            "2015122300020954": ["C02769"],
            "2015122300020950": ["C02769"],
            "2015122300020955": ["C02768"],
            "2015122300020949": ["C02768"],
            "2015122300020956": ["C02666"],
            "2015122300020951": ["C02666"],
            "2015122300020946": ["C02299"],
            "0000061200": ["B10045414"],
            "2015122300021189": ["C02443"],
            "2015122300021190": ["C02408"],
            "2015122300021196": ["C02408"],
            "2015122300021197": ["C02384"],
            "2015122300021193": ["C02987"],
            "2015122300021194": ["C02767"],
            "2015122300021220": ["C02627", "C02818"],
        }
        if id in manual:
            return list(dict.fromkeys(self.direct.get(k, k) for k in manual[id]))
        if known:
            if all(self.meta[t].get("project_type") == "택지조성" for t in known):
                return []
            return known
        if row["UPP_AIS_TP_NM"] == "주거복지":
            return []
        title = re.sub(
            r"([A-Z])-0?(?=\d)", r"\1", compact(CHANGE.sub("", row["PAN_NM"]))
        )
        province = row["CNP_CD_NM"]
        found = set()
        for name, items in self.match_index.items():
            if len(items) != 1 or name not in title:
                continue
            site = next(iter(items))
            if not any(s.split("/")[0] == province for s in self.meta[site]["regions"]):
                continue
            if re.search(
                re.escape(name)
                + r"(?:단지|블록|BL|주공|영구|임대|국민|행복|공공|예비|아파트|LH|희망|입주|상가|어린이집|[,(·)]|$)",
                title,
            ):
                found.add(site)
        return sorted(found)

    def supply(self, site, label, row, raw, ref):
        sid = "supply_" + site + "_" + row["AIS_TP_CD"]
        if sid in self.files:
            return sid
        parent = self.meta[site]["title"]
        name = parent.removesuffix(" 행복주택") + " " + label
        text = f"{doc_link(parent, site)}의 {label} 사업이다. [^{ref}]"
        notes = [(raw, ref)]
        if row["PAN_ID"] == RENT:
            name = "수원당수 A5 행복주택 공급"
            text += "\n\n## 공급 범위\n\n- A5블록 726호 중 행복주택 242호가 대상이다. 공공분양 484호는 제외된다. [^공고문-단지구성]\n- 행복주택 주택형별 공급면적과 세대수는 [건설임대 단지정보](doc:complex_c02983)에 수록돼 있다. [^단지등록-complex_c02983-건설임대]"
            notes.extend(
                [
                    (raw, "공고문-단지구성"),
                    ("complex_c02983", "단지등록-complex_c02983-건설임대"),
                ]
            )
        self.create(sid, name, under([site], ref, "사업"), text, notes, short=label)
        return sid

    def process(self, rows):
        row = rows[0]
        code = row["PAN_ID"]
        raw = "notice_" + code.lower()
        ref = "공고등록-" + raw
        headline = tidy(row["PAN_NM"])
        change = CHANGE.match(headline)
        title = CHANGE.sub("", headline)
        category = row["UPP_AIS_TP_NM"]
        detail = row["AIS_TP_CD_NM"]
        sites = self.targets(rows)
        routes = self.routes_for(row)
        districts = [
            d
            for d in self.matches[code]
            if self.meta[d].get("project_type") == "택지조성" and d not in sites
        ]
        if districts and not sites:
            routes = list(
                dict.fromkeys(s for d in districts for s in self.meta[d]["regions"])
            )
        old = next((s for s in sites if self.meta[s]["project_role"] == "과업"), None)
        if old:
            target = old
            reason = "기존 모집 과업과 공고 ID 대조"
        elif change and sites:
            # No original in the API window. Do not invent an independent correction task.
            target = sites[0]
            reason = "원공고 미확인 · 공고명 대상"
        elif not routes and not sites:
            for r in rows:
                key = r["PAN_ID"]
                self.audit[key] = [
                    "notice_" + key.lower(),
                    key,
                    r["PAN_NM"],
                    "보류",
                    "",
                    "",
                    "전국 표기 · 공급 지역과 대상 미확인",
                ]
            return
        else:
            group = (
                "택지조성"
                if category == "토지"
                else "주거복지"
                if category == "주거복지"
                else "공공주택"
            )
            if category == "토지" and re.search("산업단지|산단", title):
                group = "산업단지"
            parents = sites
            if (
                sites
                and category in ("분양주택", "임대주택", "공공분양(신혼희망)")
                and "어린이집" not in title
            ):
                supply = (
                    "행복주택 공급"
                    if "행복주택" in detail
                    else "공공분양주택 공급"
                    if "공공분양" in title
                    else ""
                )
                if supply:
                    parents = [
                        self.supply(site, supply, row, raw, ref) for site in sites
                    ]
            role = "사업" if change else "과업"
            fields = (
                under(parents, ref, role)
                if parents
                else projection(routes, group, role)
            )
            target = ("scope_" if change else "task_") + code.lower()
            reason = "대상 일치" if sites else "공고명·공급지역 기준 독립 과업"
            short = None
            name = re.sub(r"\s*(?:모집공고문|모집\s*공고)$", " 모집", title)
            name = re.sub(r"\s*공고$", "", name).strip()
            name = tidy(name)
            date = row["PAN_NT_ST_DT"]
            notes = [(raw, ref)]
            if change:
                reason = "원공고 미확인 · 변경 공고로 확인된 범위"
                # Group scope-only notices by area and service, never by amendment ID.
                label = "토지 공급" if category == "토지" else detail + " 공급"
                name = " · ".join(r.split("/")[-1] for r in routes) + " " + label
                scope = (tuple(routes), label, group)
                if scope in self.scopes:
                    target = self.scopes[scope]
                else:
                    self.scopes[scope] = target
                text = f"{name}에 관한 변경 이력이다. 이 자료판에 원공고가 확인되지 않아 최초 일정과 변경 전 조건은 표시하지 않는다. [^{ref}]"
            else:
                text = f"{date}에 공고된 {name} 건이다. [^{ref}]"
                if code == RENT:
                    name = "수원당수 A5 행복주택 2026년 12월 예비입주자 모집"
                    short = "2026년 12월 예비입주자 모집"
                    text = "수원당수 A5블록 행복주택 242호 중 미계약 잔여세대에 대비해 예비입주자를 모집하는 과업이다. [^공고문-단지구성]\n\n## 접수\n\n우편 서류 접수 부서는 경기남부지역본부 [임대공급운영1팀](doc:org_0036375)이다. [^공고문-접수처]"
                    notes.extend([(raw, "공고문-단지구성"), (raw, "공고문-접수처")])
                elif code == "BN-0001353":
                    short = "단지내상가 분양"
                elif code == "0000061235":
                    short = "2026년 12월 입주자 모집"
                text += f"\n\n## 공급 정보\n\n- 공고 세부 유형 · {detail} [^{ref}]\n- API 공급 지역 · {row['CNP_CD_NM']} [^{ref}]"
                text += "\n\n## 공고 이력\n"
                for r in rows:
                    record = "notice_" + r["PAN_ID"].lower()
                    mark = "공고등록-" + record
                    if record != raw:
                        notes.append((record, mark))
                    stamp = r["PAN_NT_ST_DT"]
                    status = CHANGE.match(tidy(r["PAN_NM"]))
                    action = (status.group(1) if status else "") + "공고"
                    closing = r["CLSG_DT"]
                    end = (
                        " · API 마감일 " + closing
                        if closing
                        and closing >= stamp
                        and action not in ("취소공고", "중단공고")
                        else ""
                    )
                    text += f"\n- {stamp} · {doc_link(action, record)}{end} [^{mark}]"
            if target not in self.files:
                if code in ("2015122300021086", "2015122300021127", "2015122300021108"):
                    loc = (
                        "공급정보의 블록별 소재지"
                        if code.endswith("1108")
                        else "모집지역"
                    )
                    self.meta[raw]["evidence"]["모집지역"] = {
                        "file": f"sources/lh-public/welfare-expansion/lh-apply-{code}.html",
                        "locator": loc,
                    }
                    self.body[raw] += (
                        f"\n[^모집지역]: 출처 — 한국토지주택공사, 「{headline}」, {date}. LH청약플러스 홈페이지 › 임대주택 › 공고문, 공고 ID {code}, {loc}."
                    )
                    notes.append((raw, "모집지역"))
                    areas = (
                        "수원당수 A-1블록과 A-2블록"
                        if code.endswith("1108")
                        else routes[0].split("/")[0]
                        + " "
                        + ", ".join(r.split("/")[-1] for r in routes)
                    )
                    text += f"\n\n## 모집 지역\n\n공고 상세에 명시된 모집 지역은 {areas}이다. [^모집지역]"
                    reason = "청약플러스 상세 모집지역 대조"
                self.create(
                    target, name, fields, text, notes, short=short, related=districts
                )
                m = self.meta[target]
                if code == RENT:
                    m["relations"] = [
                        dict(
                            target="org_0036375",
                            label="에서 우편 서류를 접수함",
                            reverse="의 우편 서류를 접수함",
                            ref="공고문-접수처",
                        )
                    ]
                if detail == "매입임대" and "모집" in title:
                    m["relations"] = [
                        dict(
                            target="work_purchase_lease_supply",
                            label="의 시행 사례임",
                            reverse="에 적용됨",
                            ref=ref,
                        )
                    ]
        for r in rows:
            key = r["PAN_ID"]
            record = "notice_" + key.lower()
            status = CHANGE.match(tidy(r["PAN_NM"]))
            kind = status.group(1) if status else "공고"
            why = "원공고와 제목·유형·지역 대조" if status and not change else reason
            self.connect(key, record, target, kind, "공고등록-" + record, why)

    def announcements(self):
        self.scopes = {}
        self.match_index = defaultdict(set)
        for code, site in self.direct.items():
            if (
                not code.startswith(("B", "C", "D"))
                or self.meta[site]["project_type"] != "공공주택"
            ):
                continue
            name = compact(self.name(code))
            key = block_key(name)
            if key:
                self.match_index[key].add(site)
                continue
            name = re.split(r"\(|영구임대|국민임대|행복주택|임대상가|공공임대", name)[
                0
            ].removesuffix("단지")
            if len(name) >= 4 and not name.isdigit():
                self.match_index[name].add(site)
        grouped = defaultdict(list)
        for r in sorted(
            self.notices, key=lambda r: (r["PAN_NT_ST_DT"], -int(r["RNUM"]))
        ):
            title = CHANGE.sub("", tidy(r["PAN_NM"]))
            title = title.replace("[대상토지 변경]", "").replace("(11/17 정정)", "")
            if r["PAN_ID"] in ("BN-0008273", "BN-0008268"):
                # Same named district and subject, despite the API scope changing to/from 전국.
                province = {"BN-0008273": "경기도", "BN-0008268": "전국"}[r["PAN_ID"]]
            else:
                province = r["CNP_CD_NM"]
            key = (compact(title), province, r["AIS_TP_CD"])
            grouped[key].append(r)
        for group in grouped.values():
            original = [r for r in group if not CHANGE.match(tidy(r["PAN_NM"]))]
            if len(original) == 1 and all(
                r["PAN_NT_ST_DT"] >= original[0]["PAN_NT_ST_DT"] for r in group
            ):
                self.process(original + [r for r in group if r != original[0]])
            elif not original:
                self.process(group)
            else:
                for r in group:
                    self.process([r])
        titles = Counter(
            self.meta[k]["title"] for k in self.meta if k.startswith("task_")
        )
        for k, values in self.audit.items():
            if not values[4].startswith("task_") or values[3] != "공고":
                continue
            target = values[4]
            title = self.meta[target]["title"]
            if titles[title] > 1:
                date = next(r["PAN_NT_ST_DT"] for r in self.notices if r["PAN_ID"] == k)
                full = f"{title} ({date})"
                self.body[target] = self.body[target].replace(
                    "# " + title + "\n", "# " + full + "\n", 1
                )
                self.meta[target]["title"] = full
                self.files[target] = (
                    DOCUMENTS / "사업" / f"{clean_file(full)} ({target}).md"
                )
        for values in self.audit.values():
            if values[4]:
                values[5] = self.meta[values[4]]["title"]

    def examples(self):
        # Separate the scope of the two forms of supply from the construction contract.
        self.create(
            "supply_dangsu_a5_sale",
            "수원당수 A5 공공분양주택 공급",
            under(["site_" + A5], "공고문-단지구성", "사업"),
            "수원당수 A5블록의 공공분양 물량은 전체 726호 중 484호이다. 나머지 242호는 [행복주택 공급](doc:supply_site_house_104881_05_42) 물량이다. [^공고문-단지구성]\n\n## 공급 규모와 등록 정보\n\n[공공분양 단지 등록 자료](doc:complex_b10488105)의 코드 B10488105는 A5블록의 분양 기록을 식별한다. 단지정보의 세대수 열과 블록의 실제 공급 규모는 집계 기준이 다르다. [^단지등록-complex_b10488105-전국] [^공고문-단지구성]",
            [
                (A5, "공고문-단지구성"),
                ("complex_b10488105", "단지등록-complex_b10488105-전국"),
            ],
            short="공공분양주택 공급",
        )
        work = "work_happy_housing_recruitment"
        source = "notice_" + RENT
        self.create(
            work,
            "행복주택 입주자 모집",
            {"group": "주택·주거복지/건설임대 운영"},
            "행복주택에 입주할 사람이나 빈집이 발생했을 때 입주할 예비자를 모집하는 업무이다. 모집 범위와 일정은 회차별 공고에서 확인할 수 있다. [^공고문-단지구성] [^모집사례]\n\n## 모집 규모\n\n- 단지 전체 주택 수와 행복주택 물량, 해당 회차의 모집 범위는 구별된다. [^공고문-단지구성]\n- [수원당수 A5 예비입주자 모집](doc:task_2015122300021238)은 행복주택 전체 242호 가운데 미계약 잔여세대에 대비한 모집이다. [^공고문-단지구성]\n\n## 접수 창구\n\n공고에 기재된 서류 접수처는 해당 모집 회차의 접수 창구이다. 수원당수 A5의 2026년 12월 공고는 [경기남부지역본부 임대공급운영1팀](doc:org_0036375)을 우편 서류 접수처로 명시했다. [^공고문-접수처]",
            [
                (source, "공고문-단지구성"),
                (source, "공고문-접수처"),
                ("notice_2015122300021137", "공고등록-notice_2015122300021137"),
            ],
        )
        self.body[work] = self.body[work].replace(
            "[^모집사례]", "[^공고등록-notice_2015122300021137]"
        )
        self.files[work] = DOCUMENTS / "업무" / self.files[work].name
        self.meta[work]["type"] = "업무"
        for row in self.notices:
            code = row["PAN_ID"]
            if CHANGE.match(tidy(row["PAN_NM"])) or "모집" not in row["PAN_NM"]:
                continue
            detail = row["AIS_TP_CD_NM"]
            job = (
                work
                if detail.startswith("행복주택")
                else "work_purchase_lease_supply"
                if detail == "매입임대"
                else None
            )
            if not job:
                continue
            target = self.audit[code][4]
            m = self.meta[target]
            mark = "공고등록-notice_" + code.lower()
            if (
                m["project_role"] == "과업"
                and mark in m.get("evidence", {})
                and not any(edge["target"] == job for edge in m.get("relations", []))
            ):
                m.setdefault("relations", []).append(
                    dict(
                        target=job,
                        label="의 시행 사례임",
                        reverse="에서 수행됨",
                        ref=mark,
                    )
                )

    def save(self, apply):
        if len(self.audit) != 6763:
            raise ValueError("단지·공고 전수 대조 실패")
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            changed = {}
            for key, path in self.files.items():
                dest = folder / path.relative_to(DOCUMENTS)
                dest.parent.mkdir(exist_ok=True)
                if (
                    key in self.old
                    and self.meta[key] == read_front_matter(path)[0]
                    and self.meta[key]["type"] != "사업"
                ):
                    dest.symlink_to(path)
                    continue
                text = metadata_text(self.meta[key]) + "\n\n" + self.body[key] + "\n"
                dest.write_text(text, encoding="utf-8")
                if key not in self.old or text != path.read_text():
                    changed[path] = text
            release = make_release(folder, "2026-12-24.19", "2026-12-24", "team")
            print(
                len(release["documents"]),
                Counter(m.get("projectRole") for m in release["documents"].values()),
            )
            print(Counter(a[6] for a in self.audit.values()))
            if apply:
                for path, text in changed.items():
                    store(path, text)
                with AUDIT.open("w", encoding="utf-8-sig", newline="") as stream:
                    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
                    writer.writerow(
                        [
                            "자료 ID",
                            "원천 ID",
                            "자료명",
                            "관계",
                            "직접 연결 ID",
                            "연결 문서명",
                            "대조 기준",
                        ]
                    )
                    writer.writerows(sorted(self.audit.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    migration = Migration()
    migration.prepare()
    migration.assign()
    migration.announcements()
    migration.examples()
    migration.save(parser.parse_args().apply)
