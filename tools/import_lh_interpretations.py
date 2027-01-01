#!/usr/bin/env python3
"""2026-12-25 법제처 해석례와 국가법령정보센터 일반행정심판례를 공개 원문에서 정리한다.

프로젝트 루트에서 python3 tools/import_lh_interpretations.py 실행 시 원본·목록과 생성할
내용을 검사한다. --write 는 비어 있는 경로에만 쓴다. 원본이 누락된 경우 --restore 로
목록에 지정한 원본만 두 공공기관에서 다시 내려받아 SHA-256을 확인할 수 있다.
"""
import argparse
from collections import Counter
import csv
import datetime as dt
from hashlib import sha256
import html
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from lxml import html as dom

from build_preview_data import ROOT, parse_body, read_front_matter, verify_evidence

SOURCE = Path("sources/lh-public/legal-20261225-interp")
DOCS = Path("design/문서")
INVENTORY = Path("research/lh-public-inventory")
MANIFEST = SOURCE / "sources.tsv"
INDEX = INVENTORY / "해석례-20261225.tsv"
REPORT = INDEX.with_suffix(".md")
MOLEG_FILTERS = [
    '공공주택|공공임대|공공분양|한국토지주택공사|대한주택공사|한국토지공사|공익사업을위한|토지보상|손실보상|이주대책|수용재결|택지개발|매입임대|전세임대|임대주택|주택공급|주거급여|전세사기|분양전환|주택임대차|보금자리주택',
    '주택법|주거환경정비|주거환경개선|도시개발|도시재생|도시정비|소규모주택정비|재개발|재건축|민간임대주택|공동주택|공공토지|입주자모집|단지형|주택단지|주택건설사업|주택분양|건설기술|건설산업기본법|국가를당사자로|부정당업자|입찰참가|정보공개|개인정보보호|부정청탁|공직자의이해충돌|산업안전보건|건설공사|감정평가|산업입지|산업단지|시설물의안전|장기수선|지구단위계획|주택도시기금|일반분양|산업집적활성화|국유재산|공유재산|주택조합|토지수용|주거기본법|개발부담금',
    '국토의계획|개발제한구역|도시관리계획|건축법|건축허가|건축물의분양|녹색건축|부동산투자회사|환경영향평가|교통영향|단지개발|주차장법|개발행위허가|도시공원|건축물의피난|건축물관리법|건설폐기물|건축물의에너지|기계설비법|건축사법|지적재조사|공간정보의구축|부동산가격공시|국가계약법|혁신도시|국토이용|하도급거래|공동구|광역교통|국토기본법|건설사업관리|주거안정|전세보증금|민간투자사업|도시계획시설|개발이익환수|공공기관의운영에관한|건축물의구조|기반시설부담|임대사업자',
]
QUERIES = ['한국토지주택공사', '대한주택공사', '한국토지공사', '이주대책대상자', '공공임대주택', '토지보상', '분양전환', '생활대책', '토지수용위원회', '공공주택사업', '주거이전비', '이주자택지', '국민임대주택', '택지개발사업', '매입임대주택', '주거급여', '영구임대주택', '행복주택', '공공분양주택']
DECISION = "이주|분양|임대|주택|입주|사업인정|손실보상|재결|택지|수용|주거|개발|지구지정|환지|사용승인|사용검사|대토|생활대책|협의양도|영업보상|보상금|도시계획|원상회복|개발부담금|건축|정보공개|환매|산업단지|변상금|토지매수|도시관리|건설업|부정당업자|국유재산|재건축|환경영향평가|재개발"
EXCLUDE = "보훈|국가유공자|산업재해|자동차|유족|장해|순직|운전면허|상이등급|의료급여|고용보험|영주자격"

# 주제별 업무 연결은 검색을 위한 참고 경로이다. LH 사규의 적용 근거로 표시하지 않는다.
TOPICS = [
    ("부동산투자회사", "리츠", "work_realestate_reit work_asset_management_company", "리츠의 업무 범위와 위탁 관계, 인가 요건, 자산 취득·운용 단계별 제한을 확인한다."),
    ("민간투자사업", "민간투자", "work_public_private_housing", "사업 방식과 대상 시설의 종류를 구분하고 주무관청 및 실시협약의 권리·의무를 확인한다."),
    ("이주대책|이주자|생활대책|이주정착|주거이전비|협의양도|이주비", "이주·생활대책", "work_compensation_relocation rule_310", "사업별 기준일과 실제 거주·영업 기간을 정리한 뒤, 등기·전입·보상 자료 사이에 차이가 있는지 살핀다."),
    ("대토보상", "대토보상", "work_land_replacement_compensation rule_310", "보상계획 공고, 대토 신청, 선정 통지 및 공급계약의 시점별 요건을 구분한다."),
    ("분양전환", "분양전환", "work_rental_conversion rule_32", "임대 유형, 임대의무기간과 전환 시점, 우선분양 자격 및 가격 산정에 쓰인 자료를 대조한다."),
    ("감정평가|부동산가격공시|공시지가", "감정평가", "work_land_price_appraisal estimate", "평가 대상과 목적, 가격시점, 평가업자 선정 방식과 재평가 사유를 확인한다."),
    ("사업인정|토지보상|공익사업을위한|토지수용|수용재결|수용토지|재결신청|손실보상|보상금|영업보상|환매|토지매수|재결변경", "취득·보상", "work_compensation_program compensation rule_310", "사업인정 고시, 협의 통지와 재결서의 일자를 나란히 적고, 보상 대상·권리자와 이의 절차를 확인한다."),
    ("정보공개|정보비공개|정보부존재", "정보공개", "work_records_disclosure rule_333", "청구 범위를 문서별로 나눈 뒤 보유 여부, 비공개 근거와 부분 공개가 가능한 범위를 검토한다."),
    ("개인정보|주민등록번호", "개인정보", "work_privacy_governance law_personal_information", "정보 항목과 처리 목적을 구분하고 수집·열람·제공 단계마다 권한과 동의 또는 법령상 근거를 확인한다."),
    ("부정청탁|이해충돌", "청렴·이해충돌", "work_corporate_internal_control", "당사자와 직무의 관계, 신고·회피 시점 및 예외를 뒷받침하는 자료를 확인한다."),
    ("부정당업자|입찰참가자격", "입찰 제재", "work_supplier_sanctions rule_214", "제재 주체와 위반행위 당시 기준을 확인하고 처분사유 통지, 소명 자료, 제한기간 산정을 대조한다."),
    ("하도급|하수급", "하도급", "work_illegal_subcontract rule_214", "실제 시공 주체와 계약 구조, 재하도급 여부, 승인·통보 내역과 대금 지급 자료를 대조한다."),
    ("국가를당사자로|국가계약법|입찰참가|계약금액조정", "입찰·계약", "work_bidding rule_214", "발주기관에 적용되는 계약 기준을 특정하고 공고일·계약일별 입찰 조건과 특약을 대조한다."),
    ("건설폐기물", "건설폐기물", "work_cm_environment", "배출 주체와 처리 위탁 범위, 예상 물량 및 실제 반출·인계 기록을 구분한다."),
    ("산업안전보건|시설물의안전|안전점검|안전진단", "안전·시설물", "work_safety_planning rule_301", "대상 시설과 공사 규모, 발주자·도급인·관리주체별 의무 및 점검 기록을 대조한다."),
    ("건설기술|건설산업기본법|건설공사|건설사업관리|건설업", "건설·사업관리", "work_cm_delivery_mode work_cm_staffing_plan", "공사 종류, 도급 단계와 발주 방식을 특정한 뒤 등록 업종 및 기술인 배치 요건을 검토한다."),
    ("개발부담금|개발이익환수|기반시설부담", "개발부담금", "work_land_cost_calculation rule_332", "부과 대상 사업과 납부의무자, 사업 개시·종료 시점과 비용 인정 자료를 확인한다."),
    ("환경영향평가", "환경영향평가", "work_urban_environment_impact", "대상 사업과 누적 면적, 최초 협의 및 변경 내역과 승인 일자를 확인한다."),
    ("교통영향|광역교통", "교통", "work_urban_transport_impact work_transport", "사업 규모·권역, 교통 개선대책 및 심의·변경 절차를 비교한다."),
    ("산업입지|산업단지|산업집적활성화|지식산업센터|공장설립", "산업단지", "work_industrial_sites rule_332", "단지 유형과 관리기본계획, 입주 업종, 처분 제한과 승인 권한을 확인한다."),
    ("공유재산|국유재산|국공유지|변상금", "국공유재산", "work_public_land_development work_public_housing_property", "재산의 구분과 관리·처분 권한을 확인하고 사용허가, 대부계약 및 점유 기간을 대조한다."),
    ("토지비축|공공토지", "토지비축", "work_land_bank rule_27", "비축 목적과 매입·관리·공급 단계별 권한 및 계획을 확인한다."),
    ("지적재조사|공간정보의구축|지목변경|토지분할", "지적·등기", "work_public_land_registry rule_310", "지적공부와 등기상의 소유권, 지목, 경계 및 변동 이력을 비교한다."),
    ("도시공원|공원녹지", "공원·녹지", "work_urban_park_restoration", "공원 결정과 조성계획, 설치 가능한 시설 및 점용허가 여부를 대조한다."),
    ("소규모주택정비|가로주택정비|소규모재건축", "소규모 정비", "work_small_urban_renewal rule_35", "정비 유형과 구역 면적, 소유자·동의자 산정 기준 및 조합설립인가일을 확인한다."),
    ("재건축|재개발|주거환경정비|도시정비|정비사업|정비구역|조합원분양", "재개발·재건축", "work_public_urban_redevelopment rule_35", "정비구역 지정, 조합설립인가, 사업시행계획인가와 관리처분계획인가의 시점별 권리관계를 대조한다."),
    ("주거환경개선|도시재생", "도시재생", "work_neighborhood_improvement rule_35", "사업 유형과 시행 주체, 구역 지정과 사업계획 승인 내역을 대조한다."),
    ("주택도시기금", "주택도시기금", "work_housing_fund_finance", "자금의 용도와 지원 주체, 약정 시점과 대출·상환 조건을 확인한다."),
    ("전세사기", "전세사기 피해지원", "work_lease_fraud_support law_rental_fraud_victim", "피해자 결정일, 임대차 목적물과 권리 변동, 경·공매 절차와 지원 신청 이력을 비교한다."),
    ("주거급여|주거기본법", "주거복지", "work_housing_counseling", "신청 가구의 구성, 소득·자산 기준일, 임대차와 실제 거주 상태를 확인한다."),
    ("장기수선|특별수선충당금", "장기수선", "work_rental_longterm_repair rule_337", "계획 수립과 조정 시점, 적립 주체, 의결 절차 및 실제 지출 내역을 확인한다."),
    ("하자담보|하자보수", "하자보수", "work_housing_defect_policy rule_337", "하자 부위와 공종, 인도·사용검사일, 접수와 보수 이력을 대조한다."),
    ("공동주택관리|입주자대표회의|동별대표자|관리사무소장|관리규약|주택관리업|주택관리사", "공동주택 관리", "work_common_housing_advice rule_337", "의무관리 대상 여부, 관리 주체와 입주자대표회의의 권한 및 관리규약의 의결 요건을 확인한다."),
    ("민간임대|임대사업자", "민간임대", "work_private_rental_zone", "등록 유형과 등록일, 임대의무기간, 임대료 및 양도·말소 이력을 확인한다."),
    ("매입임대|기존주택매입", "매입임대", "buy work_purchase_lease_supply rule_32", "매입 심의와 입주자 선정 단계를 구분하고 대상 주택 요건 및 공고별 신청 자격을 확인한다."),
    ("행복주택", "행복주택", "work_happy_housing_recruitment rule_32", "공급 계층, 공고 기준일과 자격 검증일, 재계약 시점별 요건을 확인한다."),
    ("주택임대차|전세임대|전세보증금", "임대차·전세", "work_lease_rental_ops rule_32", "계약 당사자와 임대차 기간, 전입·확정일자, 갱신 통지 및 보증금 반환 자료를 대조한다."),
    ("임대주택|공공임대|임대차|임대료", "임대주택", "work_integrated_rental rule_32", "해당 임대 유형과 공급 공고를 확인하고 최초 계약과 갱신 시점의 적용 요건을 비교한다."),
    ("주택공급|입주자모집|분양가|주택분양|일반분양|공공분양|입주자격|특별공급|청약|주택당첨", "주택공급·청약", "work_housing_sales_policy rule_328", "공급 유형, 모집공고일 및 당첨자 선정일을 확인하고 무주택 등 자격 판정 자료와 소명 내역을 대조한다."),
    ("택지개발|혁신도시|택지공급|택지분양", "택지개발", "work_regional_housing_sites rule_332", "지구 지정과 개발·실시계획 승인일, 택지 용도와 공급 방식 및 전매 제한을 확인한다."),
    ("공공주택|보금자리주택|한국토지주택공사", "공공주택사업", "work_public_housing_policy rule_332", "사업 유형과 시행자 지위, 지구 지정·계획 승인·공급 단계별 적용 조문을 확인한다."),
    ("도시개발|도시관리계획|지구단위계획|도시계획|국토의계획|개발제한구역|개발행위|환지|단지개발|국토이용|국토기본법", "도시계획·개발행위", "permit rule_332", "지구 경계와 용도지역·지구, 고시된 계획, 허가 또는 인가 의제 대상 및 실제 협의 내역을 대조한다."),
    ("기계설비법", "기계설비", "work_housing_mechanical_design", "대상 건축물 용도와 연면적, 관리 주체 및 유지관리자 선임·점검 기록을 확인한다."),
    ("건축물의피난|방화구획", "피난·방화", "work_housing_fire_design permit", "층별 용도와 면적, 피난 동선, 방화구획 및 허가도면의 변경 내역을 확인한다."),
    ("건축|주차장법|사용승인|사용검사|공동구", "건축 인허가", "permit work_architecture_design_review", "대지·건축물의 용도와 규모를 특정하고 허가·신고 당시 도면, 변경 사항 및 관할 조례를 대조한다."),
    ("주택법|주택조합|주택단지|주택건설|공동주택|단지형", "주택건설", "work_sale_approval_design permit", "사업계획 승인 대상과 사업주체, 대지권원 확보 시점 및 승인 조건을 확인한다."),
    ("공공기관의운영에관한", "공공기관 운영", "work_legal_review law_public_institutions", "기관 유형과 지정 시점, 의사결정 권한 및 별도 법률의 특례를 확인한다."),
    ("분양|토지공급", "공급계약", "work_land_supply_strategy rule_321", "공급 대상과 계약 조건, 자격 확인 및 계약 해제 통지의 경위를 확인한다."),
    ("원상회복", "원상회복", "permit work_legal_review", "허가·점용 범위와 현장 상태를 대조한 뒤 원상회복 명령의 상대방, 대상과 이행기한을 확인한다."),
    (".", "사업·법무", "work_legal_review", "사건의 당사자와 행위의 법적 성격, 쟁점이 된 조문의 문언과 개정 이력을 확인한다."),
]


def source_url(key):
    if key == "e329773":
        return "https://www.law.go.kr/LSW/expcInfoP.do?expcSeq=329773"
    if key.startswith("list"):
        return ("https://moleg.go.kr/lawinfo/nwLwAnList.mo?currentPage=" + key[4:] +
                "&keyField=&keyWord=&mid=a10106020000&pageCnt=100&sort=no")
    if key.isdecimal():
        return "https://moleg.go.kr/lawinfo/nwLwAnInfo.mo?mid=a10106020000&cs_seq=" + key
    if key.startswith("q"):
        query, page = key[1:].split("_")
        return "https://www.law.go.kr/LSW/deccSc.do?" + urlencode(
            dict(query=QUERIES[int(query)], outmax=150, pg=page))
    return "https://www.law.go.kr/LSW/deccInfoP.do?deccSeq=" + key[1:]


def raw(key):
    return SOURCE / (key + ".html")


def document(key):
    return dom.fromstring(raw(key).read_text(encoding="utf-8"))


def clean(value):
    value = re.sub(r"</?(?:br|p|div|span|strong|b|sup)\b[^>]*>", " ", html.unescape(value), flags=re.I)
    return " ".join(value.replace("\u200b", "").replace("\ufeff", "").split())


def tight(value):
    return "".join(value.split())


def moleg_index():
    rows = {}
    for page in range(1, 92):
        for row in document(f"list{page}").xpath("//tbody/tr[td/a or td/div/a]"):
            cols = [clean(cell.text_content()) for cell in row.xpath("./td")]
            if len(cols) != 4:
                continue
            _, number, title, date = cols
            key = re.search(r"cs_seq=(\d+)", row.xpath(".//a/@href")[0])[1]
            if key in rows:
                raise ValueError(f"중복 안건 {key}")
            rows[key] = (number, title, date)
    if len(rows) != 9002:
        raise ValueError("2026년 12월 25일 목록 수량 불일치")
    return {key: row for key, row in rows.items()
            if any(re.search(pattern, tight(row[1])) for pattern in MOLEG_FILTERS)}


def decision_index():
    rows = {}
    for i, query in enumerate(QUERIES):
        pages = document(f"q{i}_1").xpath('//button[@class="btnLast"]/text()')
        for page in range(1, 1 + int((pages or ["1"])[0])):
            for link in document(f"q{i}_{page}").xpath('//td[@class="tit"]/a[span]'):
                match = re.search("'([0-9]+)','',", link.get("onclick", ""))
                if not match:  # 특별행정심판 제외
                    continue
                name = tight(link.text_content().split("[")[0])
                if re.search(DECISION, name) and not re.search(EXCLUDE, name):
                    rows.setdefault("d" + match[1], (query, name))
    return rows


def moleg(key, expected):
    tree = document(key)
    number, title, date = expected
    if tree.xpath('//li[@class="write"]/span/text()')[0].strip() != number:
        raise ValueError("안건번호 불일치")
    if tree.xpath('//li[@class="date"]/span/text()')[0].strip() != date:
        raise ValueError("회신일자 불일치")
    parts = [clean(x.text_content()) for x in tree.xpath('//div[@class="tb_contents"]')]
    if key == "402994" and not parts[0]:
        tree = document("e329773")
        assert tree.xpath('//*[@id="expcNo"]/@value') == [number]
        assert tight(tree.xpath("//h2")[0].text_content()) == tight(title)
        parts = ["1. 질의요지 " + " ".join(block(tree, "sa")), "2. 회답 " + " ".join(block(tree, "yo"))]
    if not parts[0].startswith("1. 질의요지") or not parts[1].startswith("2. 회답"):
        raise ValueError("질의·회답 표제 확인 필요")
    question = parts[0].removeprefix("1. 질의요지").strip()
    answer = parts[1].removeprefix("2. 회답").strip()
    topic = re.sub(r"^[^-]{1,32} - ", "", title)
    topic = re.sub(r"\s*\(「[^()]+관련\)\s*$", "", topic).strip() or title
    if len(topic) < 12:
        topic = title
    return dict(kind="법령해석례", number=number, title=title, date=date, subject=topic,
                issue=question, conclusion=answer, reason="", agency="법제처", result="")


def block(tree, name):
    nodes = tree.xpath(f'//h4[@id="{name}"]')
    if not nodes:
        return []
    items = []
    for el in nodes[0].itersiblings():
        if el.tag == "h4":
            break
        if el.tag == "p":
            value = clean(el.text_content())
            if value:
                items.append(value)
    return items


def decision(key, expected):
    tree = document(key)
    title = clean(tree.xpath('//div[@id="conTop"]/h2')[0].text_content())
    if tight(title).split("[")[0] != expected[1]:
        raise ValueError("사건명 불일치")
    number = clean(tree.xpath('//*[@id="deccNo"]/@value')[0])
    when = tree.xpath('//*[@id="rlsYd"]/@value')[0]
    if not when:
        match = re.search(r"재결일자[:：]?(\d{4})[./-](\d{1,2})[./-](\d{1,2})", tight(" ".join(block(tree, "decGst"))))
        if match:
            when = "%04d%02d%02d" % tuple(map(int, match.groups()))
    date = dt.datetime.strptime(when, "%Y%m%d").date().isoformat() if when else "일자 미표시"
    head = clean(tree.xpath('//div[@class="ct_sub"]/span')[0].text_content()).strip("[] ")
    agency = head.split(",")[0].replace(number, "").strip()
    result = head.rsplit(",", 1)[-1].strip()
    if any(i.isdigit() for i in result):
        result = ""
    order = " ".join(block(tree, "toj"))
    demand = " ".join(block(tree, "dmnMen"))
    if (result in ("기각", "각하") and result not in tight(order)) or (
        result == "인용" and ("기각" in order or "각하" in order) and "취소" not in order
    ):
        raise ValueError("표제 결과와 주문의 일치 여부 또는 일부 인용 범위 검토 필요")
    reasons = block(tree, "rsn")
    # 재결요지에는 사건 메타데이터만 있는 경우가 많아 이유 중 결론 직전 판단 문단만 표시한다.
    reason = ""
    for i, line in enumerate(reasons):
        if i and re.fullmatch(r"(?:\d+\.?)?결론", tight(line)):
            candidate = reasons[i - 1]
            if 45 <= len(candidate) <= 650 and candidate.endswith(("다.", "다")):
                reason = candidate
            break
    if not reason:
        synopsis = [x for x in block(tree, "decGst") if 70 <= len(x) <= 600 and not tight(x).startswith(("사건", "재결일자", "재결결과", "청구인성명"))]
        if len(synopsis) == 1 and synopsis[0].endswith(("다.", "다")):
            reason = synopsis[0]
    return dict(kind="행정심판재결례", number=number, title=title, date=date, subject=title,
                issue=demand, conclusion=order, reason=reason, agency=agency, result=result)


def names(category):
    titles = {}
    for path in (DOCS / category).glob("*.md"):
        match = re.search(r" \(([\w-]+)\)\.md$", path.name)
        if match and not match[1].startswith("int26_"):
            titles[match[1]] = path.name[:match.start()]
    return titles


def archive_key(key):
    return "e329773" if key == "402994" else key


HIGHLIGHTS = {
    "452663": "최초 감정평가를 전체 세대에 했다면 재평가 범위도 해당 공공임대주택 전체 세대라는 회답이다.",
    "444722": "질의 당시 규정상 사용권원 증명에 토지사용 승낙서가 포함될 수 있다. 택지 개발·분양 예정 토지의 범위를 분양 공고 전으로만 한정하지 않았다.",
    "442260": "이 해석에서는 공공주택 특별법상 공공임대주택을 민간투자법상 사회기반시설에 포함했다.",
    "402994": "정비사업 설계자 입찰이 2018년 2월 9일 전에 시작됐더라도 시행 후 계약을 맺는 사안에는 개정된 선정 절차를 적용한다는 회답이다.",
    "1": "사업시행자가 이미 취득한 토지를 장기간 대부한 뒤 사업 시행을 위해 계약을 해지한 사안에서 영농손실액 보상 대상에 해당하지 않는다고 보았다.",
    "d273385": "LH의 공공분양 입주 부적격 통보가 이 사건에서는 권리·의무를 직접 바꾸지 않는 사실 통지로 판단돼 무효확인 청구가 각하됐다. 무주택 요건을 충족했는지에 대한 결론은 아니다.",
    "d273261": "LH가 기존주택 매입 심의 결과를 알린 행위를 사법상 매매계약 과정의 의사표시로 보아 행정심판 청구를 각하했다.",
    "d256771": "신청인을 생활대책 대상에서 제외한 처분에 재량권 일탈·남용이 있었다고 보기 어렵다는 이유로 청구를 기각했다.",
    "d261319": "공공기관이 취득해 관리한 재건축 도면의 공개를 거부한 사건이다. 직접 작성한 자료만 공개 대상인 것은 아니며 이 사건 정보에 비공개 사유를 인정하기 어렵다고 보았다.",
    "d243539": "기준일 이후 등기에도 실제 거주, 공과금과 재산세 납부, 보상금 수령 등에서 실질적인 처분권을 인정해 이주대책 부적격처분을 취소했다.",
    "d274131": "국유재산 변상금 처분서를 송달한 날을 기준으로 소멸시효가 지난 기간에 대해서만 부과처분을 취소했다.",
}


def summarize(key, row, works, rules):
    administrative = key.startswith("d")
    subject, title, issue, answer = (row[x] for x in ("subject", "title", "issue", "conclusion"))
    number, agency, date, result = (row[x] for x in ("number", "agency", "date", "result"))
    if not (title and number and agency and (answer or (administrative and result and row["reason"]))):
        raise ValueError("사건번호·기관·결론 확인 필요")
    if not administrative and not issue:
        raise ValueError("질의 확인 필요")
    text = tight(subject)
    for pattern, field, targets, advice in TOPICS:
        if re.search(pattern, text):
            break
    if field == "사업·법무":
        for pattern, field, targets, advice in TOPICS:
            if re.search(pattern, tight(title)):
                break
    related = targets.split()
    if key == "452663":
        related.extend(["work_rental_conversion", "rule_32"])
    cited = tight(title + issue + answer + row["reason"])
    for law, name in rules.items():
        if (law.startswith("law_") and tight(name) in cited and law not in related
                and re.search(r"(?<![가-힣])" + re.escape(tight(name)), cited)):
            related.append(law)
    works_here = [f"[{works[x]}](doc:{x})" for x in related if x in works]
    if not works_here or set(related) - set(works) - set(rules):
        raise ValueError(f"업무·규정 ID 확인 필요 {related}")
    result_hint = (" · " + result) if result else ""
    doc_title = f"{subject} · {agency} {number}{result_hint}"
    doc_id = "int26_" + key
    filename = re.sub(r'[/\\:*?"<>|]', " ", doc_title[:60]).rstrip(" ·")
    path = DOCS / "규정" / (filename + ("…" if len(doc_title) > 60 else "") + " (" + doc_id + ").md")
    locator = "사건 정보 및 공개된 청구취지·주문·재결요지·이유" if administrative else "질의요지·회답·법령해석의 효력 등에 대한 안내"
    src = archive_key(key)
    meta = dict(id=doc_id, type="규정", title=doc_title, group=f"{row['kind']}/{field}",
                related=related, source_file=str(raw(src)),
                evidence={"원문": dict(file=str(raw(src)), locator=f"{agency} {number} · {date} · {locator}")})
    blocks = ["---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in meta.items()) + "---",
              "# " + doc_title]
    if administrative:
        intro = HIGHLIGHTS.get(key, f"{title} 사건의 재결 결과는 ‘{result}’이다." if result else f"{title} 사건의 판단 범위는 아래 주문에서 확인할 수 있다.")
        blocks.append(f"{agency} {date} 재결. {intro}[^원문]")
        if answer:
            blocks.extend(["## 재결 주문", f"“{answer}”[^원문]"])
        else:
            blocks.extend(["## 재결 결과", f"원문 상단에 ‘{result}’으로 표시되어 있다. 공개 본문에 주문이 따로 표시되지 않아 세부 범위는 별도 확인이 필요하다.[^원문]"])
        if issue and issue not in ("주문과 같다.", "주문과 같다", "주문과 같음."):
            blocks.extend(["## 청구인이 요청한 내용", f"청구취지 발췌 — “{issue}”[^원문]"])
        if row["reason"]:
            blocks.extend(["## 판단 이유 중 발췌", f"“{row['reason']}”[^원문]"])
        warning = ("각하 사유를 먼저 확인한다. 각하만으로 본안에서 청구인의 주장이 배척됐다고 볼 수 없다."
                   if result == "각하" else
                   "청구별 인용 범위와 나머지 청구에 관한 주문을 구분한다." if "일부" in result else
                   "해당 사건의 주문 범위와 판단 이유를 구분하고, 후속 소송 결과와 적용 시점의 법령을 별도로 확인한다.")
        source_type = "국가법령정보센터 행정심판례"
    else:
        if key in HIGHLIGHTS or len(answer) > 250:
            intro = HIGHLIGHTS.get(key, f"법제처에 접수된 안건은 ‘{title}’이다.")
            blocks.extend([f"법제처 {date} 회신. {intro}[^원문]", "## 법제처 회답", f"“{answer}”[^원문]"])
        else:
            blocks.append(f"법제처 {date} 회답 — “{answer}”[^원문]")
        blocks.extend(["## 질의의 전제와 범위", f"“{issue}”[^원문]"])
        warning = "회신 당시 법령에 관한 행정부의 해석이다. 법원의 확정판결과 같은 기속력은 없으므로 적용 시점의 조문·부칙과 관련 판결을 대조한다.[^원문]"
        source_type = "법제처 법령해석 사례" if src == key else "국가법령정보센터 법령해석례"
    blocks.extend(["## LH 업무에서 확인할 사항", advice, warning, "관련 업무 — " + ", ".join(works_here),
                   "## 각주", f"[^원문]: 출처 — {source_type}, {agency} {number}, {date}, {title}, {locator}. {source_url(src)}"])
    return path, "\n\n".join(blocks) + "\n", meta


def validate(path, meta):
    actual, lines = read_front_matter(path)
    if actual["id"] != meta["id"] or not set(meta["related"]) <= set(actual["related"]):
        raise ValueError(f"{path} 메타데이터 확인 필요")
    _, notes = parse_body(path, lines, actual["title"])
    verify_evidence(path, actual["evidence"], notes, ROOT / "sources/lh-public")
    if not notes.get("원문"):
        raise ValueError("출처 각주 누락")


def manifest(restore=False):
    if MANIFEST.exists():
        for key, size, digest, url in list(csv.reader(MANIFEST.open(), delimiter="\t"))[1:]:
            if not re.fullmatch(r"(?:list\d+|q\d+_\d+|d?\d+|e329773)", key) or url != source_url(key):
                raise ValueError(f"원본 주소 확인 필요 {key}")
            path = raw(key)
            if not path.exists() and restore:
                with urlopen(url, timeout=20) as response:
                    data = response.read()
                if sha256(data).hexdigest() != digest:
                    raise ValueError(f"원본 변경 확인 필요 {key}")
                with path.open("xb") as out:
                    out.write(data)
                time.sleep(.4)
            if not path.exists() or sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f"원본 누락 또는 불일치 {key}")
    else:
        with MANIFEST.open("x", encoding="utf-8") as out:
            writer = csv.writer(out, delimiter="\t")
            writer.writerow(["원본키", "바이트", "SHA256", "공개 원문 주소"])
            for path in sorted(SOURCE.glob("*.html")):
                writer.writerow([path.stem, path.stat().st_size, sha256(path.read_bytes()).hexdigest(), source_url(path.stem)])


def save_inventory(records, held, works, rules):
    groups = Counter((row["kind"], meta["group"].split("/")[1]) for row, _, meta in records)
    totals = Counter(row["kind"] for row, _, _ in records)
    fields = sorted({field for _, field in groups})
    dates = {kind: sorted(row["date"] for row, _, _ in records
                         if row["kind"] == kind and row["date"] != "일자 미표시") for kind in totals}
    targets = Counter(target for _, _, meta in records for target in meta["related"])
    decisions = [row for row, _, _ in records if row["kind"] == "행정심판재결례"]
    with INDEX.open("x", encoding="utf-8-sig") as output:
        writer = csv.writer(output, delimiter="\t")
        writer.writerow(["문서ID", "유형", "업무분야", "기관", "안건·사건번호", "일자", "안건·사건명", "표제 결과",
                         "회답 또는 주문", "참고 업무·규정", "원문 URL", "원문 파일", "Markdown 경로"])
        for row, path, meta in records:
            writer.writerow([meta["id"], row["kind"], meta["group"].split("/")[1], row["agency"], row["number"],
                             row["date"], row["title"], row["result"], row["conclusion"], " ".join(meta["related"]),
                             source_url(Path(meta["source_file"]).stem), meta["source_file"], path])
    lines = [
        "# LH 업무 관련 법령해석례·행정심판 재결례",
        "",
        f"2026년 12월 25일 기준 공개 원문에서 {len(records):,}건을 분야별 규정 문서로 정리했다. "
        f"초기 연결은 기존 업무 {len(set(works) & set(targets))}개, 규정 {len(set(rules) & set(targets))}개로 총 {sum(targets.values()):,}건이다. "
        "연결은 업무 관련성을 찾기 위한 편집상 분류이며, 해당 사규가 적용된다거나 LH가 사건 당사자라는 뜻은 아니다.",
        "",
        "[전체 사건과 회답·주문 목록](해석례-20261225.tsv) · "
        "[원문 주소·용량·SHA-256](../../sources/lh-public/legal-20261225-interp/sources.tsv) · "
        "[선별·생성 도구](../../tools/import_lh_interpretations.py)",
        "",
        "## 수집 범위와 읽는 법",
        "",
        f"- [법제처 법령해석 사례]({source_url('list1')}) 총 91쪽 9,002건의 안건명과 인용 법령을 검색했다. "
        f"주택·보상·도시계획·건축·건설·계약·공공행정 등과 관련된 {totals['법령해석례']:,}건을 정리했다. "
        "18-0369는 법제처 상세 화면의 본문이 비어 같은 안건을 [국가법령정보센터](https://www.law.go.kr/LSW/expcInfoP.do?expcSeq=329773)에서 보강했다.",
        f"- [국가법령정보센터 행정심판례]({source_url('q0_1')})에서 일반행정심판을 대상으로 아래 {len(QUERIES)}개 검색어와 사건명 조건을 적용하고 원문 식별번호로 중복을 제거했다. "
        f"후보 {len(decisions)+len(held):,}건 중 {len(decisions):,}건을 등록했다. 특별행정심판과 연구보고서는 포함하지 않았다.",
        "- " + " · ".join(QUERIES),
        "- 각 문서는 안건명·사건명, 회답 또는 주문을 중심으로 정리했다. 조건과 예외가 사라지지 않도록 질의와 회답, 청구취지와 주문은 공개 본문에서 발췌했다. "
        "읽기 쉽게 공백과 서식을 정리했다. 업무 확인 사항은 주제별 편집 메모이며 법제처·재결기관의 의견과 구분했다.",
        f"- 행정심판 중 {sum(bool(x['reason']) for x in decisions):,}건에는 재결 이유의 판단 문단이나 재결요지를 추가로 발췌했다. "
        f"주문이 따로 표시되지 않은 {sum(not x['conclusion'] for x in decisions)}건은 원문이 제공하는 결과와 판단을 기재했다. "
        f"재결일을 원문에서 찾지 못한 {sum(x['date']=='일자 미표시' for x in decisions)}건의 일자는 추정하지 않았다.",
        "- 공개된 목록을 키워드로 선별한 자료로서 관련 안건 전체를 보장하지 않는다. 해석 시점의 조문, 경과조치, 관련 판결 및 사안별 사실 차이를 확인해야 한다.",
        "",
        "## 주요 쟁점",
        "",
        *[f"- [원문 {key}]({source_url(archive_key(key))}) · {summary}" for key, summary in HIGHLIGHTS.items()],
        "",
        "## 업무 분야별 수록량",
        "",
        "| 업무 분야 | 법령해석례 | 행정심판재결례 |",
        "|---|---:|---:|",
    ]
    lines += [f"| {field} | {groups['법령해석례', field]:,} | {groups['행정심판재결례', field]:,} |" for field in fields]
    lines += [f"| 합계 | {totals['법령해석례']:,} | {totals['행정심판재결례']:,} |", ""]
    lines += [f"- {kind} 수록 일자는 {values[0]}부터 {values[-1]}까지다." for kind, values in dates.items()]
    lines += ["", "## 재결 결과를 별도로 확인할 사건", "",
              f"아래 {len(held)}건은 원문은 보존하고 업무백과 등록은 보류했다. 제목을 누르면 공개 원문으로 이동한다.", ""]
    lines += [f"- [{name} ({key[1:]})]({source_url(key)}) — {why}" for key, name, why in held]
    with REPORT.open("x", encoding="utf-8") as out:
        out.write("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    if Path.cwd() != ROOT:
        parser.error("프로젝트 루트에서 실행해야 한다.")
    if MANIFEST.exists():
        manifest(args.restore)
    works, rules = names("업무"), names("규정")
    records, held, seen = [], [], set()
    for convert, index in ((moleg, moleg_index()), (decision, decision_index())):
        print(convert.__name__, len(index), flush=True)
        for key, expected in index.items():
            try:
                row = convert(key, expected)
                path, content, meta = summarize(key, row, works, rules)
            except ValueError as exc:
                if convert is moleg:
                    raise
                held.append((key, expected[1], str(exc)))
                continue
            if meta["id"] in seen or (args.write and path.exists() and path.read_text() != content):
                raise ValueError(f"중복 문서 {key}")
            if args.write and not path.exists():
                with path.open("x", encoding="utf-8") as out:
                    out.write(content)
            validate(path, meta)
            seen.add(meta["id"])
            records.append((row, path, meta))
    if args.write:
        if not MANIFEST.exists():
            manifest()
        save_inventory(records, held, works, rules)
    print("verified", len(records), "held", len(held), "references", sum(len(meta["related"]) for _, _, meta in records))


if __name__ == "__main__":
    main()
