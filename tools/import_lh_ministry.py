#!/usr/bin/env python3
"""중앙부처 1차 해석을 업무 참고자료로 별도 정리한다. 프로젝트 루트에서 실행한다."""
import argparse
import concurrent.futures
from collections import Counter
import csv
import datetime as dt
from hashlib import sha256
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlencode

from lxml import html
import requests
from import_lh_interpretations import clean, tight, block, names, TOPICS, DOCS, INVENTORY
from build_preview_data import ROOT, read_front_matter, parse_body, verify_evidence

SOURCE = Path("sources/lh-public/legal-20261225-ministry")
QUERIES = "한국토지주택공사 공공주택 분양전환 공공임대주택 이주대책 토지보상 택지개발 매입임대 전세임대 주택공급 주거이전비 주거급여 토지수용 생활대책 도시개발사업 주택건설사업 산업단지 개발부담금 정비사업 공동주택관리법 건설사업관리 지구단위계획 개발행위허가 건설기술진흥법 하자보수 주택법".split()
QUERIES += "건설산업기본법 주택건설기준 공공임대 임대주택법 주택임대차보호법 감정평가 택지공급 임대사업자 하도급대금 아파트분양 공공분양 재해영향평가 입주자모집 입주자격 주거환경개선 지장물 영업손실 대토보상 보금자리주택 청년주택 신혼희망타운 주택관리업 보상평가".split()
AGENCIES = {"350102": "국토교통부", "350104": "행정안전부", "350134": "조달청"}
SESSION = threading.local()


def url(key):
    if key.startswith("q"):
        i, page = key[1:].split("_")
        return "https://www.law.go.kr/LSW/cgmExpcSc.do?" + urlencode(dict(query=QUERIES[int(i)], outmax=150, pg=page))
    code, seq = key.split("_")
    return f"https://www.law.go.kr/LSW/cgmExpcInfoP.do?cgmExpcDatSeq={seq}&ofiClsCd={code}"


def raw(key):
    return SOURCE / (key + ".html")


def page(key):
    return html.fromstring(raw(key).read_text())


def fetch(key):
    if raw(key).exists():
        return
    if not hasattr(SESSION, "s"):
        SESSION.s = requests.Session()
    for _ in range(3):
        try:
            response = SESSION.s.get(url(key), timeout=20)
            response.raise_for_status()
            if "중앙부처 1차 해석" not in response.content.decode():
                raise ValueError("원문 확인 필요")
            with raw(key).open("xb") as output:
                output.write(response.content)
            time.sleep(.25)
            return
        except Exception as exc:
            print(key, str(exc), flush=True)
            time.sleep(1)


def search_pages(i):
    values = page(f"q{i}_1").xpath('//button[@class="btnLast"]/text()')
    return int((values or ["1"])[0])


def index():
    entries = {}
    for i, query in enumerate(QUERIES):
        for j in range(1, min(search_pages(i), 12) + 1):
            for link in page(f"q{i}_{j}").xpath('//td[@class="tit"]/a[span]'):
                match = re.search(r"cgmExpcView\('(\d+)', '(\d+)'", link.get("onclick", ""))
                if not match or match[2] not in AGENCIES:
                    continue
                name = clean(link.text_content().rsplit(link.xpath("./span")[0].text_content(), 1)[0])
                entries.setdefault(match[2] + "_" + match[1], (name, query))
    return entries


def selected(records):
    for key, (title, query) in records.items():
        if key.startswith("350104") and query not in {"한국토지주택공사","공공주택","분양전환","이주대책","공공임대주택","토지보상","매입임대","전세임대"} and not re.search(
                "토지주택공사|주택공사|재건축|재개발|임대주택|시행자|이주대책|분양전환|도시개발|택지개발|주택건설|주택단지|주택공급|토지수용|주거환경|토지보상|재해영향|산업단지개발|정비사업|공동주택", tight(title)):
            continue
        yield key


def collect():
    SOURCE.mkdir(exist_ok=True, parents=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, [f"q{i}_1" for i in range(len(QUERIES))]))
        more = []
        for i, q in enumerate(QUERIES):
            count = search_pages(i)
            print(q, count, flush=True)
            more.extend(f"q{i}_{n}" for n in range(2, min(count, 12) + 1))
        list(pool.map(fetch, more))
        records = index()
        print(len(records), Counter(k.split("_")[0] for k in records), flush=True)
        list(pool.map(fetch, selected(records)))


TOP = [
    ("재해영향|사전재해", "재해영향평가", "work_urban_environment_impact", "개발사업 면적과 시행 단계, 토지 형질 변경 및 배수계획을 확인하고 협의·변경협의 여부를 구분한다."),
    ("취득세|재산세|등록면허세|지방세|비과세|분리과세|감면|과세표준|중과세", "지방세", "work_corporate_tax", "과세 대상과 납세의무자, 취득일·과세기준일, 직접 사용과 감면·추징 요건을 각각 확인한다."),
    ("설계변경|공사기간|계약금액|관급자재|계약조건|공사비|계약상대자|입찰금액|낙찰자|조달청", "공사계약", "work_bidding rule_214", "계약서·산출내역서와 현장 변경 기록을 대조하고 변경 지시 주체, 요청일과 계약금액 조정 근거를 확인한다."),
    ("잔여세대|우선분양|매각가격재산정", "분양전환", "work_rental_conversion rule_32", "최초 공고와 계약, 실제 입주와 전환 계약 및 소유권 이전 시점을 구분한다."),
    ("공원녹지|녹지점용|녹지관리", "공원·녹지", "work_urban_park_restoration", "도시계획시설 결정과 준공, 무상귀속 시점 및 점용허가 권한을 확인한다."),
    ("이주택지|철거민|세입자주거|이사비", "이주·생활대책", "work_compensation_relocation rule_310", "거주·영업 시작일과 고시일, 보상 대상 요건 및 공고상 이주대책 요건을 구분한다."),
    ("영업손실|지장물|보상평가|잔여지|협의취득|보상대상|편입토지", "취득·보상", "work_compensation_program compensation rule_310", "사업인정 고시 범위, 편입일과 이용 현황을 살펴 물건별 보상 근거 및 산정 시점을 확인한다."),
    ("개발비용|개발이익|개시시점지가|종료시점지가|정상지가상승분", "개발부담금", "work_land_cost_calculation rule_332", "부담금 대상과 산정 기간, 비용의 귀속 주체와 인정 요건을 검토하고 실제 지출 증빙을 비교한다."),
    ("체비지|청산금|환지|도시개발구역", "도시개발·환지", "permit rule_332", "도시개발구역 지정과 실시계획 인가, 환지계획과 환지처분 단계별 권리관계 및 정관을 확인한다."),
    ("한국토지주택공사와민간업체|공동사업주체", "공동사업", "work_public_private_housing permit", "공동사업 약정, 시행자 지위, 대지면적과 승인권자를 확인한다."),
] + TOPICS[:-1]

LEADS = {
    "350102_278306": "이 회신은 개정법 부칙상 분양전환 완료 여부를 판단할 때 소유권이전등기일을 기준으로 보았다. 제3자 매각에서도 등기 완료를 확인했다.",
    "350102_913899": "입주자대표회의가 판결에 따라 받은 금원이 하자보수비인지 손해배상금인지 구분하고, 이 사안의 손해배상금은 판결의 취지와 내용에 따라 사용하도록 안내했다.",
    "350102_5894": "녹지의 점용허가권자를 판단할 때 준공 여부뿐 아니라 도시계획시설 결정과 미집행 녹지의 관리 권한을 살폈다.",
    "350102_24106": "LH가 민간업체와 공동사업주체를 구성한 경우, 주택건설사업계획 승인권자를 대지면적 구분에 따라 판단했다.",
    "350102_278312": "감정평가 후 1년이 지난 경우 매각가격 재산정은 새 감정평가액을 반영하는 절차로 보았다. 사업자가 임의로 매각가격을 정할 수 있다는 뜻은 아니다.",
    "350102_278310": "선착순 입주자에게 안내된 주택 소유 기준과 실제 거주 기간을 토대로, 분양전환 때 계약자와 다른 세대원의 무주택 여부를 구분했다.",
    "350102_278308": "우선 분양전환 자격을 검토할 때 실제 입주일, 임대기간 만료 후 분양전환 계약 체결일, 양수 후 실제 입주일을 구분한 회신이다.",
}
PRIVATE = re.compile(r"(?<!\d)(?:\d{6}-[1-4]\d{6}|01[016789][ .-]\d{3,4}[ .-]\d{4})(?!\d)|\b[\w.-]+@[\w-]+\.[\w.-]+")


def redact(text):
    return PRIVATE.sub("[연락처 등 생략]", text)


def normalize(text):
    return re.sub("[^가-힣a-zA-Z0-9]", "", text).casefold()


def article(key, item):
    name, query = item
    code, seq = key.split("_")
    tree = page(key)
    title = clean(tree.xpath('//div[@id="conTop"]/h2')[0].text_content())
    agency = AGENCIES[code]
    label = clean(tree.xpath('//*[@id="conTop"]//span')[0].text_content()).strip("[] ")
    if not label.startswith(agency) or tight(title) != tight(name):
        raise ValueError("기관 또는 제목 확인 필요")
    if tree.xpath('//*[@id="cgmExpcDatSeq"]/@value')[0] != seq:
        raise ValueError("원문 식별번호 불일치")
    number = clean(tree.xpath('//*[@id="cgmExpcNo"]/@value')[0])
    ymd = tree.xpath('//*[@id="cgmExpcYd"]/@value')[0]
    date = dt.datetime.strptime(ymd, "%Y%m%d").date().isoformat() if ymd else "회신일 미표시"
    issue = " ".join(block(tree,"inqGst"))
    reply = " ".join(block(tree,"rpl"))
    reason = " ".join(block(tree,"rsn"))
    if not issue or not reply or not title or not normalize(reply):
        raise ValueError("제목·질의·회답 중 누락")
    return dict(key=key, number=number, title=redact(title), agency=agency, seq=seq, query=query,
                issue=redact(issue), reply=redact(reply), reason=redact(reason), date=date,
                hidden=bool(PRIVATE.search(title+issue+reply+reason)))


def topic(row):
    title, issue, reply = row["title"], row["issue"], row["reply"]
    if row["agency"] == "조달청":
        return TOP[2][1:]
    if row["agency"] == "행정안전부" and re.search(TOP[1][0], tight(title+issue+reply)):
        return TOP[1][1:]
    if row["query"] == "개발부담금" and "개발부담금" in tight(issue + reply):
        return TOP[7][1:]
    for text in [title, title + " " + issue, row["query"], reply]:
        for pattern, field, targets, advice in TOP:
            if re.search(pattern, tight(text)):
                return field, targets, advice
    return TOPICS[-1][1:]


def content(row, works, rules):
    field, targets, advice = topic(row)
    title, agency, date = row["title"], row["agency"], row["date"]
    question, answer, reason = row["issue"], row["reply"], row["reason"]
    key, seq = row["key"], row["seq"]
    header = f"{agency} {row['number']} · {date}" if row["number"] else f"{agency} · {date}"
    short = title if len(title) <= 100 else title[:94].rstrip() + "…"
    doc_title = f"{short} · {agency} 1차 해석 {seq}"
    doc_id = "min26_" + key
    filename = re.sub(r'[/\\:*?"<>|]', " ", title[:53]).strip()
    path = DOCS / "규정" / (filename + ("…" if len(title)>53 else "") + " ("+ doc_id + ").md")
    related = targets.split()
    cited = tight(title + question + answer)
    for law, name in rules.items():
        if (law.startswith("law_") and tight(name) in cited and law not in related
                and re.search(r"(?<![가-힣])" + re.escape(tight(name)), cited)):
            related.append(law)
    if row["agency"] == "행정안전부" and re.search("주택공급|분양전환|도시개발|토지수용", tight(title)):
        for pattern, _, target, _ in TOPICS:
            if re.search(pattern, tight(title)):
                related = list(dict.fromkeys(related + target.split()))
                break
    links = [f"[{works[k]}](doc:{k})" for k in related if k in works]
    if not links or set(related) - set(works) - set(rules):
        raise ValueError(f"업무·규정 연결 확인 필요 {related}")
    locator = header + " · 질의요지·회답 및 중앙부처 1차 해석 안내"
    meta = dict(id=doc_id, type="규정", title=doc_title, group=f"중앙부처 1차 해석/{agency}/{field}",
                related=related, source_file=str(raw(key)),
                evidence={"부처":dict(file=str(raw(key)), locator=locator)})
    blocks = ["---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k,v in meta.items()) + "---", "# " + doc_title]
    if key in LEADS:
        intro = f"{header} · {LEADS[key]}"
    elif len(answer) <= 235:
        intro = f"{header} · 회답 발췌 — “{answer}”"
    elif len(question) <= 235 and tight(question) != tight(title):
        intro = f"{header} · 질의요지 — “{question}”"
    else:
        intro = f"{header} · {field} 업무에서 참고할 수 있는 ‘{short}’ 관련 질의회신이다."
    blocks.append(intro + "[^부처]")
    if answer not in intro:
        blocks.extend(["## 부처 회답", f"“{answer}”[^부처]"])
    if question not in intro and tight(question) != tight(title):
        blocks.extend(["## 질의의 전제와 범위", f"“{question}”[^부처]"])
    if reason and len(reason) <= 950 and reason != answer:
        blocks.extend(["## 회신 이유", f"“{reason}”[^부처]"])
    blocks.extend(["## LH 업무에서 확인할 사항", advice,
                   f"{agency}의 1차 해석이다. 회신 이후 법령이나 해석이 달라졌을 수 있으므로 적용 시점의 조문·부칙과 소관 기관의 후속 해석을 확인한다.[^부처]",
                   "관련 업무 — " + ", ".join(links), "## 각주",
                   f"[^부처]: 출처 — 국가법령정보센터 중앙부처 1차 해석, {header}, {title}, 자료번호 {seq}. {url(key)}"])
    return path, "\n\n".join(blocks) + "\n", meta


def distinct(records):
    from difflib import SequenceMatcher
    held, rows = [], []
    previous = INVENTORY / "해석례-20261225.tsv"
    earlier = {normalize(r[8]):r[0] for r in list(csv.reader(previous.open(encoding="utf-8-sig"), delimiter="\t"))[1:]
               if r[1] == "법령해석례" and len(normalize(r[8])) >= 40}
    for key in selected(records):
        try:
            row = article(key, records[key])
        except ValueError as error:
            held.append((key,str(error),""))
            continue
        rows.append(row)
    seen = {}
    groups = {}
    keep = []
    # 같은 질의·회답 재수록과 같은 날 회신한 같은 제목의 표기 차이를 별도로 확인한다.
    for row in sorted(rows, key=lambda r:(r["key"] not in LEADS, r["date"] == "회신일 미표시", not r["number"], -len(r["reply"]), r["key"])):
        q, a, name = map(normalize, (row["issue"],row["reply"],row["title"]))
        group = (row["agency"],name,row["date"])
        duplicate = earlier.get(a) or seen.get((q,a))
        if not duplicate:
            for oldq, olda, oldid in groups.get(group, []):
                if a == olda or (
                    min(len(a),len(olda))>50 and
                    re.findall(r"\d+", a) == re.findall(r"\d+", olda) and
                    SequenceMatcher(None, q, oldq, autojunk=False).ratio()>=.88 and
                    SequenceMatcher(None, a, olda, autojunk=False).ratio()>=.9):
                    duplicate = oldid
                    break
        if duplicate:
            held.append((row["key"], "기존 회답과 중복" if duplicate.startswith("int26_") else "동일·유사 회신 통합", duplicate))
            continue
        doc_id = "min26_" + row["key"]
        groups.setdefault(group, []).append((q,a,doc_id))
        seen[q,a]=doc_id
        keep.append(row)
    return keep, held


def write_tsv(path, rows):
    if path.exists():
        raise ValueError(f"기존 파일 보존 {path}")
    with path.open("x", encoding="utf-8-sig") as output:
        writer = csv.writer(output, delimiter="\t")
        for row in rows:
            writer.writerow([("'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value)
                             for value in row])


def report(records, results, held):
    base = INVENTORY / "부처해석-20261225"
    write_tsv(base.with_suffix(".tsv"), [["문서ID","회신기관","회신일","회신번호","분야","제목","회답","연결","원문 URL","원문 파일","규정 경로"]]+[
        [m["id"], row["agency"], row["date"], row["number"], m["group"].split("/")[-1],row["title"],row["reply"],
         " ".join(m["related"]),url(row["key"]),m["source_file"],path] for row,path,m in results])
    write_tsv(base.with_name(base.name+"-미등록.tsv"), [["원문 키","제목","사유","대표 문서","원문 URL"]]+[
        [key, redact(records[key][0]), why, target, url(key)] for key,why,target in held])
    write_tsv(SOURCE / "sources.tsv", [["파일", "바이트","SHA256","출처"]]+[
        [path.name,path.stat().st_size,sha256(path.read_bytes()).hexdigest(),url(path.stem)] for path in sorted(SOURCE.glob("*.html"))])
    targets = Counter(target for _,_,m in results for target in m["related"])
    counts = Counter(row["agency"] for row,_,_ in results)
    missing = Counter(row["agency"] for row,_,_ in results if row["date"]=="회신일 미표시")
    fields = Counter(m["group"].split("/")[-1] for _,_,m in results)
    old = sum(key.startswith("int26_") for _,_,key in held)
    duplicates = sum(key.startswith("min26_") for _,_,key in held)
    lines = [
        "# LH 업무에 참고할 중앙부처 1차 해석",
        "",
        f"2026년 12월 25일 [국가법령정보센터 중앙부처 1차 해석]({url('q0_1')})에서 주택·보상·도시개발·건설 관련 공개 질의회신 {len(results):,}건을 정리했다. "
        f"업무백과의 규정 문서에서 기관과 업무 분야별로 찾아볼 수 있다. 초기 업무·규정 연결은 {sum(targets.values()):,}건이다.",
        "",
        "[회답·원문·연결 목록](부처해석-20261225.tsv) · [중복·누락 대조표](부처해석-20261225-미등록.tsv) · "
        "[공식 출처와 원본 해시](../../sources/lh-public/legal-20261225-ministry/sources.tsv) · [수집 도구](../../tools/import_lh_ministry.py)",
        "",
        "## 기관별 등록 건수",
        "",
        "| 기관 | 전체 | 회신일 미표시 |",
        "|---|---:|---:|",
        *[f"| {agency} | {counts[agency]:,} | {missing[agency]:,} |" for agency in AGENCIES.values()],
        f"| 합계 | {len(results):,} | {sum(missing.values()):,} |",
        "",
        "## 업무별 주요 질의",
        "",
        *[f"- [{row['title']}]({url(row['key'])}) — {LEADS[row['key']]}" for row, _, _ in results if row["key"] in LEADS],
        "",
        "## 업무별 분류",
        "",
        "| 분야 | 건수 |",
        "|---|---:|",
        *[f"| {field} | {count:,} |" for field,count in fields.most_common()],
        "",
        "## 해석 범위와 선별 기준",
        "",
        "- 각 부처가 당시 규정을 바탕으로 답한 자료다. 소관 부처의 현행 해석과 적용 시점의 법령·부칙, 관련 판결을 별도로 확인한다.",
        "- 기관별 질의·회답을 중심으로 요약한 자료다. 예외와 전제를 보존하기 위해 회답 본문을 발췌하고 공백·줄바꿈을 정리했다. "
        "업무 확인 사항은 주제별로 편집한 참고사항이다. 발췌문에서 휴대전화 번호와 이메일 등 일부 연락처를 가렸다.",
        f"- 검색어 {len(QUERIES)}개를 사용했다. 검색 결과 중 국토교통부·행정안전부·조달청 원문 식별번호로 중복을 제거한 {len(records):,}건에서 "
        "국토교통부·조달청 회신과 LH·공공주택·보상·도시개발 등에 관련된 행정안전부 회신을 선별했다. 관련 사례 전체를 보장하지 않는다.",
        f"- 선별한 {len(results)+len(held):,}건 중 질의·회답 또는 같은 제목·일자의 회신이 동일하거나 유사한 {duplicates:,}건, "
        f"기존 법제처 회답과 중복되는 {old:,}건, 질의·회답 등 본문 확인이 필요한 {len(held)-duplicates-old:,}건은 별도 대조표에 남겼다.",
        "- 검색어는 " + " · ".join(QUERIES) + " 등이다.", ""
    ]
    with base.with_suffix(".md").open("x",encoding="utf-8") as output:
        output.write("\n".join(lines))


def main():
    if Path.cwd()!=ROOT:
        raise ValueError("프로젝트 루트에서 실행한다.")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download",action="store_true")
    parser.add_argument("--write",action="store_true")
    args=parser.parse_args()
    if args.download:
        collect()
    records=index()
    rows,held=distinct(records)
    results=[]
    works, rules = names("업무"), names("규정")
    seen=set()
    for row in rows:
        path, body, meta = content(row,works,rules)
        if meta["id"] in seen:
            raise ValueError(f"중복 ID {path}")
        if args.write and not path.exists():
            with path.open("x", encoding="utf-8") as out:
                out.write(body)
        actual, lines = read_front_matter(path)
        if actual["id"]!=meta["id"] or not set(meta["related"])<=set(actual["related"]):
            raise ValueError(f"문서 연결 확인 필요 {path}")
        _, notes = parse_body(path,lines,actual["title"])
        verify_evidence(path, actual["evidence"],notes,ROOT / "sources/lh-public")
        results.append((row,path,meta))
        seen.add(meta["id"])
    if args.write:
        report(records,results,held)
    else:
        manifest = SOURCE / "sources.tsv"
        for name,size,digest,source in list(csv.reader(manifest.open(encoding="utf-8-sig"),delimiter="\t"))[1:]:
            path=SOURCE/name
            if source!=url(path.stem) or sha256(path.read_bytes()).hexdigest()!=digest:
                raise ValueError(f"원문 대조 실패 {path}")
    print("verified",len(results),Counter(row["agency"] for row in rows),"held",len(held),
          "references",sum(len(m["related"]) for _,_,m in results))


if __name__=="__main__":
    main()
