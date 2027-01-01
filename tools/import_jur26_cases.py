import hashlib
from lxml import html
from build_preview_data import ROOT, read_front_matter, parse_body, verify_evidence
import json
import re
import csv
import collections
from pathlib import Path

D = ROOT / Path("sources/lh-public/legal-20261225-cases")


def txt(x):
    return " ".join("".join(x.itertext()).replace("\u200b", "").split())


def extract(p):
    n = p.stem
    d = html.fromstring(p.read_bytes().decode())
    for br in d.xpath("//br"):
        br.tail = " " + (br.tail or "")

    def one(q):
        x = d.xpath(q)
        return txt(x[0]) if x else ""

    def byid(name):
        x = d.xpath('//h4[@id="%s-%s"]' % (name, n))
        return txt(x[0].getnext()) if x and x[0].getnext() is not None else ""

    def val(name):
        return next(iter(d.xpath(f'//input[@id="{name}"]/@value')), "")

    sc = one('//*[@id="conTop"]/*[@class="ct_sub"]').strip("[]")
    title = val("precNm")
    no = val("precNo")
    date = val("precYd")
    order = ""
    for h in d.xpath('//*[@id="conScroll02"]/h5'):
        if "주문" in txt(h).replace(" ", ""):
            order = txt(h.getnext())
            break
    return dict(
        n=n,
        sc=sc,
        title=title,
        no=no,
        date=date,
        issue=byid("sa"),
        gist=byid("yo"),
        law=byid("conLsJo"),
        other=byid("conPrec"),
        order=order,
    )


def cases():
    for p in sorted(D.glob("[0-9]*.html")):
        yield extract(p)


# Fields: section, keywords, work, comparator, practical question (editorial, not a holding).
rules = """
보상·이주|이주대책|주거이전비|이주정착금|이주자택지|이사비|생활기본시설|생활대책;work_compensation_relocation rule_310;기준일의 소유·거주·영업 자료와 사업시행자의 선정 공고를 대조한다. 이주대책 대상 선정, 주거비 지급, 택지 공급조건 중 다투는 범위를 구별한다.
보상·환매|환매권|환매대금|환매기간;work_public_land_registry rule_310;당초 취득일, 사업의 폐지·변경일, 토지가 실제 필요 없게 된 시점과 통지 내역을 필지별로 확인한다.
보상·잔여지|잔여지|잔여건축물|잔여토지;work_compensation_program rule_310;편입 전후 지적도와 진출입로, 잔여 부분의 이용 가능성을 비교한다. 매수·수용 청구와 가치 하락에 따른 보상 청구를 구별한다.
보상·영업과 영농|영업손실|영업보상|영업의폐지|폐업보상|휴업보상|영농손실|농업손실|농업의손실|농작물보상|영업상의손실;work_compensation_program rule_248;실제 영업자나 경작자를 특정하고 기준일 당시의 인허가, 매출·경작 자료와 사업 편입 후 계속 가능성을 확인한다.
보상·평가|감정평가|비교표준지|표준지공시지가|손실보상액|보상액의산정|보상금산정|사실상의사도|보상평가|구분지상권;work_land_price_appraisal rule_248;가격시점과 실제 이용상황을 확인하고 비교 대상, 보정 근거, 사업으로 인한 가격변동의 반영 여부를 평가서별로 대조한다.
보상·수용과 재결|지장물|수용재결|보상금증감|재결신청|토지수용|토지보상법|손실보상|수용보상|협의취득|토지등의취득및보상|사업인정고시|수용개시일|보상금의공탁|수용토지|토지수용위원회;work_compensation_program rule_310;물건별 권리자와 보상항목을 조서에서 확인한다. 협의·재결·송달·공탁 일자를 순서대로 놓고 다툴 수 있는 처분과 상대방을 확인한다.
임대·분양전환|분양전환|우선분양권|우선분양대상;work_rental_conversion rule_32;모집과 계약 당시의 적용 법령을 확인하고 최초 입주, 세대 구성, 거주 이력과 분양전환 승인·가격 산정 자료를 대조한다.
임대·상가|상가건물임대차|권리금회수|상가임차인|상가임대차;work_rental_shop rule_32;임대차 종료와 신규 임차인 주선 시점, 임대인이 제시한 조건과 거절 사유가 남은 문서를 확인한다.
임대·보증금과 대항력|전세임대|전세사기|임차권등기|전입신고|임대차보증금|전세보증금|대항력|우선변제권|임대보증금|전세권설정;work_lease_rental_ops rule_32;계약상 임차인과 실제 입주자를 구분하고 등기사항, 주택 인도·전입·확정일자, 담보권 설정과 보증금 반환 내역을 시간순으로 대조한다.
임대·주택계약|임대주택|주택임대차|임대차계약|공공임대|공공주택특별법|임차인의계약갱신|임차주택;work_integrated_rental rule_32;공공·민간 구분과 계약 유형에 따라 적용 조항을 확인한다. 갱신·해지 의사표시의 사유와 도달 시점을 계약서·통지서와 대조한다.
주택분양·가격|분양가상한|분양가격|분양원가|분양가심사|분양대금;work_housing_sale_price rule_328;모집공고와 계약서의 가격 항목을 대조한다. 가격 심사자료와 실제 수납액을 구분하고 산정 근거가 바뀐 시점을 확인한다.
주택분양·공급|주택공급|부정청약|청약통장|입주자모집|분양광고|분양계약|아파트분양|분양권|전매제한|주택의공급|주택청약;work_housing_sales_policy rule_328;모집공고와 계약 당시 자격요건을 구분하고 신청서, 설명·광고 자료, 계약 특약, 변경·양도 내역을 확인한다.
주택관리·하자|하자보수보증|하자보수|하자담보|아파트의하자|공동주택의하자|하자로인한;work_housing_defect_policy rule_337;인도·사용검사일과 하자 발생·통지일을 정리하고 보수 청구, 손해배상, 보증금 청구별 주체·기간·대상을 대조한다.
주택관리·공용부분|입주자대표회의|공동주택관리|장기수선충당금|공용부분|집합건물|관리규약|아파트관리비;work_common_housing_advice rule_337;공용·전유 부분을 도면에서 구별하고 관리규약, 의결 정족수, 대표 권한과 비용부담의 근거를 확인한다.
계약·참가제한|부정당업자|입찰참가자격|입찰참가제한;work_supplier_sanctions rule_214;발주기관의 지위와 처분·계약의 근거를 먼저 구별하고 위반일, 사전 통지, 의견제출, 제한 범위와 기간을 확인한다.
계약·입찰|입찰담합|입찰방해|건설공사입찰|설계보상비|낙찰자|입찰공고|입찰보증|입찰절차|부당한공동행위|국가를당사자로하는계약|국가계약법;work_bidding rule_214;발주기관에 적용되는 계약 규정과 공고·입찰유의서를 대조한다. 입찰, 낙찰, 계약 체결 단계에서 문제된 행위를 구별한다.
건설·하도급|하도급대금|하수급인|하도급|하청업체;work_illegal_subcontract rule_214;도급·하도급 계약과 실제 시공 범위를 대조한다. 기성액, 직접지급 요청·합의와 채권압류 통지의 순서를 기록한다.
건설·공사계약|지체상금|공사대금|장기계속공사|공사도급|공사기간|공사계약|공사금액|선급금|계약금액의조정|설계변경|공사비증액;work_cm_contract_change rule_214;차수별 계약기간과 변경계약을 구분하고 공정표, 지시·통지, 준공검사, 기성 지급 및 추가비용 청구의 시점을 대조한다.
안전·현장관리|산업안전보건|중대재해|안전조치의무|안전보건조치|건설기술진흥법|책임감리|안전관리자;work_safety_planning rule_301;계약상 역할과 현장 지휘·통제 관계를 구별한다. 작업별 위험 요인, 담당자, 조치 시점과 점검기록을 대조한다.
환경·인접지|일조권|일조방해|일조침해|수인한도|토양오염|토양환경보전법|환경영향평가|폐기물처리|소음·진동|공사소음;work_urban_environment_impact rule_332;사업 전후 현장자료와 조사·측정 결과를 구별하고 영향의 발생 시점, 원인과 조치 주체를 확인한다.
도시개발·부담금|부담금|학교용지|원인자부담|광역교통시설|개발비용|개발이익환수;work_land_cost_calculation rule_332;부과 근거별로 사업구역, 부담 주체, 기준일과 정산·공제 항목을 확인하고 부과서와 실제 지출증빙을 대조한다.
도시개발·산업단지|산업단지|산업입지|산업용지;work_industrial_sites rule_332;단지 지정, 실시계획, 조성·분양 및 사용 시점과 필지별 용도·공급 조건을 대조한다.
도시개발·정비|재건축|재개발|관리처분계획|현금청산|정비사업|주거환경개선|정비구역|조합설립인가|도시및주거환경정비법;work_public_urban_redevelopment rule_35;사업 유형과 시행자, 조합원·소유자 권리관계를 확인한다. 사업시행계획·분양신청·관리처분 단계별 통지와 인가 자료를 대조한다.
도시개발·계획과 허가|건축허가|국토의계획및이용|도시계획시설|개발행위허가|지구단위계획|건축신고|건축법|사업계획승인|개발행위|도시관리계획;permit rule_332;대상 필지의 용도지역과 당시 계획·고시를 대조한다. 신청·보완·허가·착공 단계별 법령과 의제 처리된 인허가를 구별한다.
도시개발·택지와 환지|택지개발|택지공급|택지조성|택지분양|도시개발|환지처분|환지계획|무상귀속|무상양도|토지구획정리|택지의공급;work_land_supply_strategy rule_332;사업구역의 지정·변경 및 준공 고시를 확인한다. 공급·환지·귀속의 근거와 실제 토지 이용·인계 내역을 필지별로 대조한다.
자산·조세|취득세|법인세|재산세|등록세|부가가치세|지방세법|종합부동산세|취득시기;work_corporate_tax rule_259;납세의무자, 거래 형태, 과세기준일과 실제 사용 내역을 확인한다. 감면·추징 여부는 해당 과세기간의 법령으로 다시 검토한다.
자산·토지권리|지상권|등기부취득시효|점유취득시효|소유권이전등기|토지의점유|국유재산|공유재산|지적공부|토지매매계약|토지인도;work_public_land_registry rule_310;권리 취득과 처분 경위를 등기·대장·계약서에서 확인하고 실제 점유 범위와 변동일을 대조한다.
정보공개|정보공개|비공개대상정보|공개청구|정보의공개;work_records_disclosure rule_333;보유 문서를 항목별로 특정하고 비공개 근거, 공개 시 구체적 위험, 분리·부분공개 가능성을 확인한다.
개인정보|개인정보|개인위치정보;work_privacy_governance law_personal_information;정보의 유형과 처리 주체를 확인하고 수집·이용·제공 단계별 목적, 동의 범위와 법령상 근거를 구별한다.
인사·임금|통상임금|평균임금|근로기준법|정기상여금|퇴직금|임금피크제;work_compensation_employee rule_360;적용 기간의 보수 규정과 단체협약을 확인하고 각 항목의 지급 요건, 실제 지급 내역과 소정근로 조건을 대조한다.
인사·노무|부당해고|징계해고|징계처분|근로자파견|취업규칙|단체협약|노동조합;work_human_resources rule_356;고용관계와 대상자의 지위를 확인하고 행위 당시 취업규칙, 단체협약, 통지 내역 및 절차기록을 대조한다.
"""


def topics():
    for row in rules.strip().splitlines():
        keys, links, todo = row.split(";")
        group, *words = keys.split("|")
        yield group, words, links.split(), todo


# New prose checks against the corresponding captured decision; retained across offline rebuilds.
briefs = """
630237|주택분양·가격|분양가 상한 초과 여부를 판단할 금액|구 주택법상 정당한 분양가 상한을 넘은 부분은 무효다. 택지비나 건축비 한 항목이 기준을 넘더라도 실제 공급가격 총액이 정당하게 산출한 상한 이내라면 상한제를 지킨 것으로 본다.
622959|보상·수용과 재결|지장물 보상과 항목별 재결 절차|토지보상법 제75조 보상은 항목별로 재결을 거쳐야 한다. 보상대상이나 권리자를 잘못 판단한 재결에는 사업시행자를 상대로 증감소송을 제기할 수 있다. 하나의 재결 안에서 소송 중 항목을 추가·변경한 경우 제소기간은 최초 제소 시점을 기준으로 본다.
626219|보상·평가|송전선용 구분지상권의 보상평가|통상 양도되지 않는 송전선용 구분지상권은 설정 전후의 토지가치 차이와 설정계약에 따른 지료 일시금을 가격시점으로 조정하는 방식 중 해당 권리에 적절한 기준을 골라 평가한다.
624319|보상·환매|환매권 발생기간과 행사기간의 구별|구 토지보상법의 환매권 발생기간을 제한한 부분에 대한 헌법불합치결정과 후속 입법의 소급효는 권리를 행사할 기간에 관한 부분에까지는 원칙적으로 미치지 않는다.
606497|보상·잔여지|편입지와 가치가 다른 잔여지의 가격|일단의 토지 중 편입지와 잔여지의 이용상황이나 공법상 제한 차이로 가치가 명확히 갈리면 편입 전 잔여지 가격도 부분별로 평가한다. 전체 평균 단가를 잔여지에 일률 적용할 수 없다.
614047|보상·영업과 영농|가설건축물의 존치기간과 영업손실|도시계획시설 부지의 적법한 허가 대상 가설건축물에서 계속 영업하다 다른 공익사업으로 영업을 못 하게 된 경우, 허가기간 중이라면 영업손실을 원칙적으로 청구할 수 있다. 만료 뒤에는 원칙적으로 어렵고, 계속 영업을 기대할 정당한 사정이 있는지 살펴야 한다.
609467|보상·수용과 재결|수용개시일 이후 인도 거부와 정당행위|인도 거부가 형법상 정당행위인지는 생활 기반의 상실 정도, 이주대책과 이주정착금, 보유기간과 이주 여건, 사업에 미친 영향 등을 함께 따진다. 사회통념상 용인할 수 있는 사정이 있으면 위법성이 조각될 수 있다.
236817|보상·이주|무상거주자의 주거이전비 청구|구 토지보상법 시행규칙상 세입자에는 무상거주자도 포함된다. 정비사업으로 인한 이주임은 청구인이 증명하며, 사업시행계획 인가고시일까지 계속 살았다면 원칙적으로 이를 인정한다.
618661|보상·이주|이주자택지 공급가격과 생활기본시설 비용|이주대책 대상자가 부담한 생활기본시설 설치비는 부당이득이 된다. 특별공급 면적에서는 분양대금이 조성원가에서 해당 비용을 뺀 금액을 넘는지가 원칙적 판단 기준이다. 내부지침상 감정가격으로 분양해도 같다.
236795|보상·이주|정비사업의 지장물 인도와 주거이전비|정비사업에서 법이 정한 사유로 지장물의 가격을 보상받은 소유자는 원칙적으로 지장물을 인도해야 한다. 별도로 도시정비법상 손실보상을 마치려면 협의·재결 등에 따른 주거이전비 등도 지급해야 한다.
618185|임대·보증금과 대항력|전세임대 입주자가 집을 매수한 경우의 대항력|입주자의 주택 인도와 주민등록으로 법인 임차인이 대항력을 취득했더라도 그 입주자가 해당 주택을 양수하면 소유권을 취득하는 시점에 법인의 대항력이 소멸한다.
620455|임대·분양전환|개별계약 당시 유주택자의 우선 분양전환|종전 입주자가 나간 임대주택에 개별계약으로 들어갈 당시 다른 주택을 보유했다면 구 임대주택법상 해당 우선 분양전환 자격은 원칙적으로 없다. 이후 합의해제로 다른 주택의 소유권을 잃어도 자격은 회복되지 않는다.
622009|임대·분양전환|입주 당시 기준과 분양전환 시점의 주택 소유|공공주택 특별법 제50조의3 제1항 제1호 라목에 따른 주택소유기준은 입주 당시 공고나 계약에서 정한 기준이다. 이를 충족하는지는 실제 분양전환 시점에서 판단한다.
177480|임대·분양전환|공공건설임대 분양전환가격의 건축비와 택지비|구 임대주택법 시행규칙상 건축비는 표준건축비 한도 안에서 실제로 쓴 비용이다. LH가 스스로 택지를 개발한 이 주거환경개선사업에서는 부지 매수와 택지 조성에 실제 지출한 금액을 택지비로 인정했다.
609461|임대·주택계약|주택공급규칙 개정 전 모집승인 신청과 분양권|2018년 12월 11일 개정 규칙 시행 전에 입주자모집승인을 신청한 임대주택이라면, 임차인이 규칙 시행 뒤 다른 주택 분양권을 취득했다는 이유만으로 해제·해지나 갱신 거절을 할 수 없다.
625903|임대·주택계약|실거주 갱신거절 뒤 제3자에게 다시 임대한 경우|실거주를 이유로 갱신을 거절한 뒤 갱신됐을 기간 안에 다시 임대했다면 정당한 사유는 임대인이 증명한다. 이 사건에서 다른 부동산의 보증금 반환 요구는 그러한 사유로 인정되지 않았다.
624307|임대·상가|신규 임차인에 대한 고액 차임 요구와 권리금|권리금 회수 방해가 문제될 때 차임·보증금이 지나치게 높은지는 주변 상가 조건과 세금, 이전 임차조건과의 차이, 시세와 적정 임료, 거래관행 및 경제상황 등을 종합해 판단한다.
599609|주택분양·공급|분양 후 설계변경에 따른 일조·조망 변화|관계 기준을 충족하고 일조·조망 등이 분양 당시 알려진 기본 설계에서 예측할 범위라면 분양자의 계약 위반이나 하자담보책임은 원칙적으로 인정되지 않는다. 이후 설계변경으로 구조물이 추가된 때에도 이 기준을 적용한다.
612843|주택관리·하자|방화문 표본시험과 하자율 산정|방화문 양면의 성능을 따로 집계해 전체 불량 비율을 산정한 원심에는 오류가 있었다. 양면이 하나의 문을 이룬다는 점에서 각 면의 합격률을 곱한 뒤 전체에서 빼는 방법을 고려할 수 있다고 보았다.
615659|주택관리·하자|수급인과 하수급인의 하자 손해배상채무|도급인에게 수급인이 지는 하자보수에 갈음하는 배상채무와 건설산업기본법에 따라 하수급인이 지는 같은 채무는 중첩되는 범위에서 부진정연대채무 관계에 놓인다.
619471|건설·하도급|발주자의 하도급대금 직접지급 범위|건설산업기본법 제35조 제2항 제3호에 따른 직접지급 의무는 원칙적으로 발주자가 수급인에게 지급할 대금 범위 안에 있다. 직접지급 범위에는 하도급법 제14조 제1항과 같은 법리를 적용한다.
241987|안전·현장관리|건설공사발주자와 도급인의 형사책임 구별|관계수급인 근로자 사망과 관련한 산업안전보건법 제167조의 도급인 책임은 공사 시공을 주도해 총괄·관리한 사업주에게 적용된다. 그 역할을 하지 않은 건설공사발주자는 이 조항의 도급인 책임을 지지 않는다.
630303|안전·현장관리|안전 전담 임원과 경영책임자의 지위|안전보건관리책임자나 안전 전담 임원으로 임명한 사실만으로 중대재해처벌법상 안전보건업무책임자가 되지는 않는다. 해당 책임자가 있어도 사업총괄책임자가 경영책임자에서 자동으로 제외되지는 않는다.
240941|계약·참가제한|납품물 품질 미달과 부정 제조 제재|공인기관의 원단 시험성적서를 제출한 업체가 납품한 운동복이 일부 완제품 기준에 미달한 사안에서, 그 업체를 곧바로 부정 제조자로 보아 입찰을 제한한 판단에 잘못이 있다고 보았다.
227227|계약·입찰|일괄입찰의 설계보상비와 수요기관의 손해|조달청이 수요기관의 요청으로 체결한 계약은 제3자를 위한 계약이다. 낙찰되지 않은 참가자에게 수요기관이 자기 명의와 자금으로 설계보상비를 지급했다면, 그 손해를 불법행위자에게 원칙적으로 청구할 수 있다.
623077|도시개발·부담금|지상권을 설정한 개발사업과 부담금 납부 주체|개발이익 환수에 관한 법률 제6조 제1항 제2호에서 말하는 타인의 토지를 임차해 개발한 경우에는 지상권을 설정하고 개발한 경우도 들어간다.
237899|도시개발·산업단지|산업단지에서 용도 폐지된 국유지의 유상 취득|이 사업에서 국유지를 유상으로 사들인 계약은 기업활동 규제완화에 관한 특별조치법 제25조의 강행규정에 어긋나 무효였다. 국가는 매매대금 상당의 부당이득과 이자·지연손해금을 반환해야 했다.
623715|자산·조세|산업단지 조성토지의 공급 완료일과 분리과세|구 지방세법 시행령상 공급 완료일은 분양이면 매수자의 취득일, 임대이면 임대차 개시일, 자체 사용이면 착공 등 실제 사용일이다. 별도로 건축 중인 건축물로 인정되려면 허가·신고 후 실제 공사에 착수해야 한다.
630209|도시개발·계획과 허가|환경 훼손 우려가 있는 개발행위와 증명책임|개발행위 허가를 둘러싸고 행정청이 재량권의 범위를 벗어나거나 남용했다고 주장하는 경우 그 사정은 처분의 효력을 다투는 쪽이 주장하고 증명한다.
620451|환경·인접지|지목 변경으로 늘어난 오염토 정화비용|구 토양환경보전법상 선순위 정화책임자가 비용을 최종 부담하는 것이 원칙이나 예외적으로 구상이 가능하다. 사업에 따른 지목 변경으로 오염기준이 엄격해져 비용이 늘었다면 부담액을 정할 때 그 사정도 고려한다.
630341|정보공개|인사 관련 조사자료의 비공개와 부분공개|공개로 공정한 업무수행에 현저한 지장이 생길 고도의 개연성이 있어야 이 비공개 사유가 인정된다. 비공개 내용을 지운 뒤에도 공개할 가치가 남고 청구 취지에 맞으면 공개 가능한 부분을 분리해야 한다.
625211|개인정보|소송과 수사에 개인정보가 담긴 자료를 제출할 때|구 개인정보 보호법이 적용된 사안에서 주장 입증이나 방어권 행사 등을 위한 법원·수사기관 자료 제출이 사회상규에 부합하면 형법상 정당행위가 될 수 있다고 보았다. 개별 사정에 따른 판단이다.
609507|인사·임금|재직·근무일수 조건과 통상임금|지급일에 재직하거나 일정한 근무일수를 채워야 지급한다는 조건만으로는 해당 임금의 통상임금성을 부정할 수 없다.
"""
manual = {
    n: (g, title, body)
    for n, g, title, body in (r.split("|") for r in briefs.strip().splitlines())
}
topics_by_key = {g: (words, links, todo) for g, words, links, todo in topics()}
exclude = re.compile(
    "상관모욕|개인택시|공직선거|노인장기요양|난민|사문서위조|대통령|도박|보건범죄|군인|수사기관의압수|고용보험료|부동산실명법|교통사고처리특례|총장임용|위자료청구|병역법|압수수색|기탁금|상속세|증여세|양도소득세|과세전적부|원천징수"
)


# Omit passing references to the topic (e.g. a contract mentioned in an unrelated criminal matter).
def compact(s):
    return re.sub(r"\s+", "", s)


def rank(x):
    if not x["issue"]:
        return None
    n = x["n"]
    if n in manual:
        group, title, body = manual[n]
        return (group, title, "직접 요약", body)
    title = compact(x["title"].split("[")[0])
    if exclude.search(title):
        return None
    candidates = []
    for z in re.split(r"(?=\[\d+\])", x["issue"]):
        z = z.strip()
        if not z:
            continue
        key = re.match(r"\[\d+\]", z)
        loc = "판시사항" + (" " + key[0] if key else "")
        z = z[key.end() :].strip() if key else z
        if len(z) < 15 or len(z) > 810:
            continue
        result = re.search(
            r"\((?:(?:원칙적|한정|일부)\s*)?(?:적극|소극)\)|\(=.+?\)|사례[.]?$|판시한 (?:사례|예)$",
            z,
        )
        for idx, (group, (words, _, _)) in enumerate(topics_by_key.items()):
            clean = compact(z)
            matches = [(w, clean.count(w)) for w in words if w in clean]
            if not matches:
                continue
            if group == "자산·조세" and not re.search(
                "토지|주택|건축|공사|수용|분양|부동산|택지|임대|공공기관|산업단지|지방세|시설물|기부채납|아파트|청사|정비",
                clean,
            ):
                continue
            if group == "도시개발·부담금" and not re.search(
                "개발|주택|수도|도시|학교용지|교통|택지|공사|정비|원인자", clean
            ):
                continue
            if group == "임대·보증금과 대항력" and not re.search(
                "임대|임차|전세|주택|아파트", clean
            ):
                continue
            if (
                group == "주택분양·공급"
                and ("택지" in clean or "토지분양" in clean)
                and not re.search("주택|아파트|부정청약", clean)
            ):
                continue
            if group == "자산·토지권리" and re.search("상속|이혼", clean):
                continue
            w = max(
                matches,
                key=lambda m: (
                    int(m[0] in title) * 5 + min(4, m[1]) * 2 + len(m[0]) * 0.6
                ),
            )[0]
            sc = sum(min(4, c) * 1.4 for _, c in matches) + len(w) * 0.45
            sc += min(6, 4 * sum(k in title for k in words))
            if w in [
                "분양전환",
                "지체상금",
                "재건축",
                "재개발",
                "토지보상법",
                "전세임대",
                "주거이전비",
                "지장물",
                "영업손실",
                "하도급대금",
                "하자보수",
                "계약금액의조정",
                "하자담보",
                "이주대책",
                "입찰참가자격",
                "정보공개",
                "부정당업자",
                "통상임금",
                "공공임대",
                "임대주택",
                "재결신청",
                "분양가격",
                "입주자대표회의",
                "대항력",
                "영농손실",
                "분양가상한",
                "잔여지",
                "이주자택지",
                "입찰담합",
                "개인정보",
                "재산세",
                "취득세",
                "수용재결",
                "산업안전보건",
            ]:
                sc += 2.2
            if w in [
                "토지등의취득및보상",
                "소유권이전등기",
                "주택공급",
                "사업계획승인",
                "공공주택특별법",
                "건축법",
                "임대차계약",
                "국토의계획및이용",
                "전입신고",
                "국가를당사자로하는계약",
                "대항력",
                "보상금산정",
                "건설기술진흥법",
                "계약금액의조정",
                "도시개발",
                "주택의공급",
                "선급금",
            ]:
                sc -= 1.7
            if group == "임대·상가":
                sc += 3.5
            if "관리처분계획" in clean and group == "도시개발·정비":
                sc += 1.5
            if group == "안전·현장관리" and "산업안전보건" in clean:
                sc += 5
            if group == "보상·수용과 재결" and any(
                t in clean
                for t in [
                    "이주대책",
                    "주거이전비",
                    "잔여지",
                    "영업손실",
                    "영농손실",
                    "환매권",
                    "이주자택지",
                    "비교표준지",
                    "생활기본시설",
                ]
            ):
                sc -= 10
            if group == "임대·분양전환" and "분양전환" in clean:
                sc += 12
            if w in [
                "이주대책",
                "이주자택지",
                "생활기본시설",
                "환매권",
                "영업손실",
                "주거이전비",
                "잔여지",
            ]:
                sc += 8
            if group == "도시개발·부담금" and "부담금" in title:
                sc += 8
            if group == "자산·조세" and "세" in title:
                sc += 5
            if (
                w in ["택지개발", "산업단지", "택지공급"]
                and group.startswith("도시개발")
                and "세" not in title
            ):
                sc += 2
            if not result:
                if not x["order"] or len(x["order"]) > 300 or not x["gist"]:
                    continue
                sc -= 2
            else:
                sc += 3
            if sc < 2.5:
                continue
            candidates.append((sc - idx / 200 - len(z) / 2000, group, w, loc, z))
    if not candidates:
        return None
    _, g, w, loc, z = max(candidates)
    return g, w, loc, z


more = """
203883|계약·참가제한|공기업 입찰참가 제한이 처분인지 구별하는 방법|법령과 계약 중 어느 근거로도 제한할 수 있다면 상대방에게 보낸 문서와 조치 경위를 종합한다. 그래도 성격이 모호하면 불복방법을 선택해야 하는 상대방이 이를 어떻게 인식·예측할 수 있었는지 중요하게 고려한다.
193378|임대·주택계약|임대차 의무 위반과 계약 해지의 한계|구 임대주택법상 계약 위반으로 해제·해지하려면 주된 채무의 불이행 등으로 당시 시행령·표준계약서의 다른 해지 사유에 견줄 정도의 중대한 사정이 필요하다.
194240|보상·잔여지|잔여지 보상금의 지연손해금 기산일|잔여지 손실보상금은 이행기가 정해지지 않은 채무다. 현실적인 손실이 생긴 뒤 소유자가 사업시행자에게 지급을 청구한 날의 다음 날부터 지연손해금이 발생한다.
214361|도시개발·택지와 환지|택지개발사업에서 무상귀속되는 공공시설|구 택지개발촉진법에서 무상귀속 대상이 되려면 구 국토계획법령에 열거된 공공시설에 해당해야 한다. 기반시설이나 공공시설용지 대상이라는 사정만으로는 부족하다.
218183|보상·환매|사업인정 전 협의취득한 토지의 환매|구 토지보상법상 취득한 토지가 더 이상 필요한지 판단할 대상은 취득 목적이 된 구체적 공익사업이다. 사업인정 전 협의취득이라면 당시 사정을 종합해 해당 사업이 구체적으로 특정됐는지 확인한다.
221869|임대·상가|비영리 사용과 신규 임대차 거절 사유|임대차 종료 시 비영리 사용을 이유로 계약 체결을 거절하고 실제 그 용도를 유지해야 한다. 판결이 제시한 처분 조건과 사용의 연속성이 인정되면 종전·신규 소유자의 비영리 사용기간을 합쳐 1년 6개월 요건을 충족할 수 있다.
221965|보상·평가|보상평가에 영향을 주는 사업 공고의 형식|공익사업의 근거 법령에 공고·고시 절차가 있으면 원칙적으로 따른다. 별도로 정하지 않은 경우 공고문에 준하는 형식으로 사업계획이나 시행 내용을 일반에게 알린 것도 토지보상법 제70조 제5항의 공고·고시가 될 수 있다.
232879|계약·참가제한|무승인 하도급과 입찰참가자격 제한|국가계약법상 무승인 하도급에는 법령이나 계약이 요구하는 승인을 받지 않은 경우가 포함된다. 법률상 하도급 제한 위반과 승인받은 조건의 변경도 구별하며, 단순 통지의무 위반은 해당 제한규정 위반에서 제외한다.
237883|건설·공사계약|공사 중단 후 기성고에 따른 계약대금 정산|미완성 상태에서 계약이 해제되면 기성 부분 비용이 기성비용과 잔여공사 필요비용의 합계에서 차지하는 비율을 약정금액에 곱한다. 설계변경 시 금액을 조정하는 특약에 따라 변경 시공했다면 변경된 대금에 적용한다.
242137|건설·하도급|일방적인 저가 하도급대금 결정의 판단|원사업자가 우월적 지위를 이용해 상대의 실질적 동의 없이 단가를 낮게 정했는지가 쟁점이다. 단가 수준은 종전 거래와 비교 거래의 금액·시점·규모, 시장 상황 등을 함께 고려한다.
614351|도시개발·정비|관리처분계획 총회 전 개별 통지의 범위|구 도시정비법에 따른 분양예정자산 추산액, 종전자산 명세와 가격의 사전 통지 범위는 통지받는 조합원 본인에 관한 사항이다. 다른 조합원이나 분양대상자의 내역까지 통지할 의무는 없다.
626229|도시개발·부담금|하수도 원인자부담금과 관로 비용의 구분|구 창원시 조례에서 차집관거 설치비는 공공하수처리시설의 단위단가에 반영된다. 그 밖의 관거는 해당 부지 경계부터 기존 관로까지 잇는 비용을 부과하며 이때 기존 사업비는 고려하지 않는다.
175104|정보공개|법인의 영업상 비밀과 공개 거부의 정당한 이익|구 정보공개법상 영업상 비밀에는 외부에 알려지지 않는 것이 유리한 사업정보가 폭넓게 포함된다. 비공개로 보호할 정당한 이익이 있는지는 정보와 법인의 성격, 경쟁상 이익 및 행정과의 관계 등을 종합해 판단한다.
187506|도시개발·정비|재개발 방식 전환 시 공동환지와 분양대상|당시 법령과 서울시 조례상 환지를 기준으로 분양대상을 정하는 경우 공동환지에 한 채를 공급하는 것이 원칙이다. 다만 환지의 크기나 공동환지 여부에 관계없이 지정받은 사람을 각각 단독 분양대상으로 정할 여지도 인정했다.
152072|건설·하도급|원사업자의 지급불능을 판단할 시점|직접지급 요청이 발주자에게 도달한 때를 기준으로 판단한다. 지급불능은 변제능력 부족으로 즉시 갚아야 할 채무를 일반적이고 지속적으로 이행하기 어려운 객관적 상태를 뜻한다.
146164|보상·영업과 영농|영업손실 보상 요건의 판단 시점|당시 토지보상법 시행규칙상 적법한 장소에서 인적·물적 설비를 갖추고 계속 영업했는지는 협의가 성립한 때나 수용·사용재결 때를 기준으로 판단한다.
153120|주택분양·공급|타 지역 이주와 무주택 간주 요건|당시 주택공급에 관한 규칙상 다른 지역으로 이주한 소유자의 예외는 해당 주택을 소유하면서 그 지역에 거주하다 다른 지역으로 옮긴 경우를 가리킨다.
123386|도시개발·택지와 환지|택지공급방법 결정의 법적 성질|이 사건에서 택지개발사업 시행자의 택지공급방법 결정은 계약을 준비하는 사실행위로 보았다. 항고소송으로 다툴 수 있는 행정처분에는 해당하지 않았다.
"""
manual.update(
    {
        n: (g, t, b)
        for n, g, t, b in (row.split("|") for row in more.strip().splitlines())
    }
)
skip = {
    "618701",
    "625313",
    "618305",
    "185620",
    "625333",
    "168075",
    "201483",
    "196854",
    "238197",
    "613257",
}


def select(a):
    selected = {}
    for x in sorted(
        a, key=lambda t: (t["n"] not in manual, not t["gist"], int(t["n"]))
    ):
        if x["n"] in skip:
            continue
        k = (
            x["date"],
            x["no"].replace(" ", ""),
            x["sc"].split()[0].replace("법원", ""),
        )
        r = rank(x)
        if not r:
            continue
        group, w, where, z = r
        if x["n"] not in manual:
            if not re.search(
                r"\((?:(?:원칙적|한정|일부)\s*)?(?:적극|소극)\)|\(=.+?\)|사례[.]?$|\((?:유효|무효)\)",
                z,
            ):
                if not (5 < len(x["gist"]) < 365):
                    continue
                z += "\n\n" + x["gist"].strip()
                where += " 및 판결요지"
        if k not in selected:
            selected[k] = (x, group, w, where, z)
    return sorted(selected.values(), key=lambda r: r[0]["date"], reverse=True)


def tsv(p, header, rows):
    with p.open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f, delimiter="\t", lineterminator="\n")
        wr.writerow(header.split())
        wr.writerows(rows)


def verify_captures():
    with (D / "sources.tsv").open() as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    assert len(rows) == len(list(D.glob("*.html")))
    urls = {}
    for r in rows:
        name = r["file"]
        b = (D / name).read_bytes()
        assert (
            int(r["bytes"]) == len(b) and hashlib.sha256(b).hexdigest() == r["sha256"]
        ), name
        if name[:-5].isdigit():
            assert (
                r["url"]
                == "https://www.law.go.kr/LSW/precInfoP.do?precSeq=" + name[:-5]
            )
        urls[name] = r["url"]
    return urls


def catalog():
    required = {v for _, _, ls, _ in topics() for v in ls}
    out = {}
    for p in (ROOT / "design/문서").glob("*/*.md"):
        key = re.search(r"\(([a-zA-Z0-9_]+)\)\.md$", p.name)
        if not key:
            continue
        k = key[1]
        if k.startswith("law_") or k in required:
            m, _ = read_front_matter(p)
            assert m["id"] == k
            out[k] = m["title"]
    return out


def short_law(x, loc):
    s = x["law"]
    mark = re.search(r"\[\d+\]", loc)
    if mark and "[1]" in s:
        s = next((p for p in re.split(r"(?=\[\d+\])", s) if p.startswith(mark[0])), "")
    items = list(
        dict.fromkeys(
            re.sub(r"\[\d+\]\s*", "", z).strip()
            for z in re.split(r"\s+/\s+|(?=\[\d+\])", s)
        )
    )
    items = [s for s in items if s]
    if not items:
        return ""
    if len(" / ".join(items)) < 420:
        return " / ".join(items)
    return items[0] if len(items[0]) < 340 else ""


def summarize(z):
    """Keep qualifications, alternatives and multiple answers together."""
    if "\n\n" in z:
        a, b = z.split("\n\n")
        return f"쟁점은 「{a}」이다.[^판례]\n\n판결요지 발췌 — {b}"
    # A single complete yes/no question, without internal subquestions.
    m = re.fullmatch(r"(.+?)\s*여부\((원칙적\s*)?(적극|소극)\)", z)
    if m and not any(k in m[1] for k in [" / ", "여부(", "(=", "사례", " 나.", " 다."]):
        answer = ("원칙적으로 " if m[2] else "") + (
            "그렇다" if m[3] == "적극" else "그렇지 않다"
        )
        return f"쟁점은 「{m[1]} 여부」이다.[^판례]\n\n법원은 이 질문에 ‘{answer}’고 답했다."
    if z.count("사안에서, ") == 1 and z.endswith("사례"):
        facts, opinion = z.split("사안에서, ")
        if opinion.endswith("고 한 사례"):
            opinion = opinion[:-5] + " 판단했다."
        elif opinion.endswith("수긍한 사례"):
            opinion = opinion[:-4] + "했다."
        else:
            return "판시사항 발췌 — " + z
        return "사실관계 — " + facts + "사안[^판례]\n\n판단 — " + opinion
    if re.search("적극\\)|소극\\)", z):
        return (
            "판시사항 발췌 — "
            + z
            + "[^판례]\n\n‘적극’은 바로 앞 질문을 긍정하고 ‘소극’은 부정한 판단이다. ‘원칙적’이라는 단서가 있으면 예외 사유도 판결이유에서 확인한다."
        )
    return "판시사항 발췌 — " + z


def decision_row(x, group, w, loc, z, docs, lookup, urls):
    n = x["n"]
    court = x["sc"].split()[0]
    no = re.split("[,，]", x["no"])[0]
    name = re.split(r"[·\[ㆍ]", x["title"])[0]
    if len(name) > 21 or not name or name.count("(") != name.count(")"):
        name = "판례"
    tag = w if n in manual or w == name else w + " 관련 " + name
    title = f"{tag} · {court} {no}"
    path = (
        ROOT
        / "design/문서/규정"
        / (re.sub(r'[/\\:*?"<>|]', " ", title) + f" (jur26_{n}).md")
    )
    group_docs = topics_by_key[group][1]
    work, rule = group_docs
    todo = topics_by_key[group][2]
    links = list(group_docs)
    laws = short_law(x, loc)
    for key, t in docs.items():
        if key.startswith("law_") and t in laws and key not in links:
            if key == "law_housing" and not re.search(r"(?<![가-힣])주택법", laws):
                continue
            links.append(key)
    for c in re.finditer(
        r"대법원 (\d{4})\. (\d{1,2})\. (\d{1,2})\. (?:선고 )?(\d{2,4}[가-힣]+\d+)",
        x["other"],
    ):
        date = f"{c[1]}{int(c[2]):02d}{int(c[3]):02d}"
        ref = lookup.get((date, c[4]))
        if ref and ref != n and "jur26_" + ref not in links:
            links.append("jur26_" + ref)
    locator = "판시사항·판결이유" if n in manual else loc
    if laws:
        locator += "·참조조문"
    order = x["order"]
    if (
        order
        and len(order) <= 240
        and re.search(r"[다요][.]$|기각[.]?$|무죄[.]?$", order)
    ):
        locator += "·주문"
    else:
        order = ""
    source = str((D / (n + ".html")).relative_to(ROOT))
    m = dict(
        id="jur26_" + n,
        type="규정",
        title=title,
        group="판례/" + group,
        evidence={"판례": dict(file=source, locator=locator)},
        source_file=source,
        related=links,
    )
    buf = (
        ["---"]
        + [k + ": " + json.dumps(v, ensure_ascii=False) for k, v in m.items()]
        + ["---", "", f"# {title}", "", "%s · %s[^판례]" % (x["sc"], x["title"])]
    )
    if n in manual:
        buf += ["", "## 쟁점과 판단", "", z + "[^판례]"]
    else:
        buf += ["", "## 주요 쟁점과 판단", "", summarize(z) + "[^판례]"]
    if order:
        buf += ["", f"주문 원문 — {order}[^판례]"]
    if laws:
        buf += ["", "## 당시 참조조문", "", f"원문 발췌 — {laws}[^판례]"]
    buf += [
        "",
        "## 업무 검토 사항",
        "",
        todo,
        "",
        f"관련 업무는 [{docs[work]}](doc:{work})에서, 내부 검토에 참고할 기준은 [{docs[rule]}](doc:{rule})에서 확인할 수 있다."
        if rule.startswith("rule_")
        else f"[{docs[work]}](doc:{work}) 업무에서는 [{docs[rule]}](doc:{rule})의 적용 조항을 함께 확인한다.",
    ]
    caution = "적용 전 사건 당시와 현재의 조문·경과규정 및 후속 판결을 확인한다."
    if court != "대법원":
        caution = "하급심 사례다. 상급심 결과와 확정 여부를 별도로 확인한다. " + caution
    buf += [
        "",
        caution,
        "",
        "## 각주",
        "",
        f"[^판례]: 출처 — 국가법령정보센터, {x['sc']}, {locator}. " + urls[n + ".html"],
        "",
    ]
    return m, path, "\n".join(buf)


def lh_index(selected, urls):
    rows = {}
    for i in range(1, 16):
        p = D / f"lh{i}.html"
        d = html.fromstring(p.read_text())
        for elem in d.xpath('//td[@class="tit"]/a[span]'):
            js = elem.get("onclick", "")
            m = re.search("precView\\('([0-9]+)'", js)
            if m:
                n = m[1]
                src = "국가법령정보센터"
                url = urls[n + ".html"]
            else:
                m = re.search("showExternalLink\\('[^']+', ?'([0-9]+)', ?'([^']+)'", js)
                if not m:
                    continue
                n = m[1]
                src = "외부 링크"
                url = m[2]
            rows[n] = [p.name, n, src, txt(elem), url, selected.get(n, "")]
    tsv(
        D / "lh-search.tsv", "검색목록 일련번호 원문위치 사건 URL 문서ID", rows.values()
    )
    return len(rows), sum(r[2] == "외부 링크" for r in rows.values())


def main():
    urls = verify_captures()
    docs = catalog()
    a = list(cases())
    xs = select(a)
    assert set(manual) <= set(x["n"] for x, *_ in xs)
    ids = {x["n"]: "jur26_" + x["n"] for x, *_ in xs}
    lookup = {
        (x["date"], x["no"].split(",")[0]): x["n"]
        for x, *_ in xs
        if x["sc"].startswith("대법원 ")
    }
    all_ids = set(ids.values()) | docs.keys()
    nlh, nextlinks = lh_index(ids, urls)
    rows = []
    for x, group, w, loc, z in xs:
        m, p, content = decision_row(x, group, w, loc, z, docs, lookup, urls)
        assert len(p.name.encode()) < 245
        assert set(m["related"]) <= all_ids and len(set(m["related"])) == len(
            m["related"]
        )
        if not p.exists() or p.read_text() != content:
            p.write_text(content)
        md, lines = read_front_matter(p)
        assert md == m
        body, notes = parse_body(p, lines, md["title"])
        verify_evidence(p, md["evidence"], notes, ROOT / "sources/lh-public")
        rows.append(
            [
                md["id"],
                group,
                md["title"],
                x["sc"],
                x["title"],
                loc,
                urls[x["n"] + ".html"],
                " ".join(m["related"]),
            ]
        )
    tsv(D / "cases.tsv", "문서ID 분류 제목 법원선고 사건 자료유형 URL 연결", rows)
    tsv(
        D / "screening.tsv",
        "일련번호 법원선고 사건 판시사항 판결요지 문서ID URL",
        (
            [
                x["n"],
                x["sc"],
                x["title"],
                bool(x["issue"]),
                bool(x["gist"]),
                ids.get(x["n"], ""),
                urls[x["n"] + ".html"],
            ]
            for x in a
        ),
    )
    counts = collections.Counter(r[1] for r in rows)
    refs = sum(t.startswith("jur26_") for r in rows for t in r[-1].split())
    supreme = sum(x["sc"].startswith("대법원 ") for x, *_ in xs)
    inventory = ROOT / "research/lh-public-inventory/판례-20261225.md"
    inventory.write_text(
        f"""# LH 업무 관련 판례 수집과 연결 검수

2026년 12월 25일에 수집한 [국가법령정보센터 판례](https://www.law.go.kr/LSW/precSc.do?query=한국토지주택공사)의 공개 자료를 대상으로 했다. 전체 사건에 대한 법률 검토나 판결 효력 확인을 마쳤다는 의미는 없다.

## 범위

- ‘한국토지주택공사’ 검색 목록 {nlh:,}건을 저장했다. 이 가운데 외부 사이트 연결 {nextlinks:,}건은 목록에서 원문 위치만 보존했다. 검색어가 판례에 등장해도 LH가 당사자라는 의미는 없다.
- 업무별 공개 검색 47개 질의와 국가법령정보센터의 추가 주제 검색 36개를 병행했다. 추가 주제는 첫 페이지에서 대법원 판례를 최대 14건씩 확인했다. 판례 상세 HTML {len(a):,}건과 검색 목록 {len(urls) - len(a)}건의 바이트 크기와 SHA-256을 대조했다.
- 판시사항이 있는 {sum(bool(x["issue"]) for x in a)}건 중 업무와 직접 관련된 쟁점을 골라 사건별 {len(rows)}건을 등록했다. 대법원 {supreme}건과 하급심 {len(rows) - supreme}건이다. 동일 법원·선고일·사건번호 중복을 제거했다.
- 주요 {len(manual)}건은 법원의 판단을 다시 썼다. 나머지 {len(rows) - len(manual)}건은 공식 판시사항에서 연관 쟁점을 선별했다. 단일 긍정·부정은 쉬운 말로 풀었고 복합 쟁점은 판시사항을 발췌했다. 판결요지와 주문은 확인 가능한 경우 보충했다. 판시사항의 적극은 질문의 긍정, 소극은 부정을 뜻한다. 문서의 검토 사항은 업무 참고용 편집 의견이다.
- 업무 및 관련 규정 링크와 인용 선례 연결 {refs}건을 검증했다. 선례 연결은 원문 참조판례에 있는 대법원 선고일과 사건번호가 등록본과 일치할 때만 표시했다. 인용의 취지나 판례 변경 여부는 별도 확인한다.

## 재검증

원본과 검수표는 [수집 폴더](../../sources/lh-public/legal-20261225-cases/)에 있다. sources.tsv는 URL·체크섬, discovery.json은 업무별 질의와 발견한 일련번호, lh-search.tsv는 공사명 검색 결과, screening.tsv는 상세 원문과 선별 여부, cases.tsv는 등록 문서와 연결 대상이다. 저장소 루트에서 python3 tools/import_jur26_cases.py를 실행하면 저장된 원문으로 신규 판례 문서를 다시 만들고 문단·각주·근거·연결 대상을 검사한다. 이후 별도 통합 과정에서 추가한 법령 연결은 다시 반영해야 한다.

## 분류

| 분야 | 사건 |
| --- | ---: |
"""
        + "".join(f"| {g} | {n} |\n" for g, n in sorted(counts.items()))
    )
    print(
        "cases",
        len(rows),
        "manual",
        len(manual),
        "supreme",
        supreme,
        "refs",
        refs,
        "lh",
        nlh,
        nextlinks,
        "total",
        len(a),
        "groups",
        len(counts),
    )


if __name__ == "__main__":
    main()
