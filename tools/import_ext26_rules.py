import hashlib
from build_preview_data import ROOT, read_front_matter, parse_body, verify_evidence
import re
import csv
import collections
import json
from pathlib import Path
from lxml import html

D = Path("sources/lh-public/legal-20261225-extras")


def txt(el):
    return " ".join("".join(el.itertext()).replace("\u200b", "").split())


def extract(r):
    g, key, dept, seq, rank, title, kind, no, prom, eff, change, org = r
    p = D / (seq + ".html")
    if not p.exists():
        return
    d = html.fromstring(p.read_text())

    def field(name):
        return next(iter(d.xpath(f'//input[@id="{name}"]/@value')), "")

    top = (
        txt(d.xpath('//*[@class="ct_sub"]')[0])
        if d.xpath('//*[@class="ct_sub"]')
        else ""
    )
    arts = {}
    lines = []
    for el in d.xpath("//p[@class]"):
        if el.get("class").startswith("pty3"):
            break
        t = txt(el)
        if not t:
            continue
        lines.append(t)
        label = el.xpath(".//label")
        if label:
            h = txt(label[0])
            if re.match("^제 *[0-9]+ *조", h) and "(" in h:
                arts[h] = t[len(h) :].strip()
    files = [
        (i.get("data-fl-seq"), i.get("data-ext"))
        for i in d.xpath("//*[@data-fl-seq and @data-ext]")
    ]
    return dict(
        g=g,
        k=key,
        seq=seq,
        title=title,
        org=org,
        aid=field("admRulId"),
        name=field("admNm"),
        top=top,
        eff=eff,
        arts=arts,
        lines=lines,
        files=files,
    )


def parse():
    return {
        v["k"]: v
        for row in csv.reader((D / "selection.tsv").open(), delimiter="\t")
        if (v := extract(row))
    }


# Each manual note is tied to article identifiers or to the cited attachment.
notes = """
0.15|4,7,8,9,11,13|기본 제안요청을 토대로 대화 참여 적격자를 선정하고, 대화를 거쳐 최종 제안요청서를 제시한다. 최종 제안서 평가와 낙찰자 선정은 대화 참여자 선정과 구별된다.
0.16|4,5,7,11,12|대표자와 구성원의 책임, 협정서 제출, 공동도급 변경을 다룬다. 선금·대가 신청은 구성원별로 나누어 대표자가 제출한다. 대표자의 부도 등으로 제출이 어려우면 다른 구성원 전원의 연명 제출이 가능하다.
0.17|3,19,20,21,22,23,26|계약서·설계서·유의서·일반조건과 특수조건 등은 서로 보완한다. 산출내역서는 금액 조정과 기성대가 지급의 기준으로 효력이 있다. 설계변경에 따른 공사량 증감, 물가변동, 기간·운반거리 등 다른 변경은 조정 근거가 다르다. 기간 연장은 사유와 기한, 수정공정표를 붙인 서면 신청을 따로 확인한다.
0.18|8,10,11,12,13,17|균형가격과 종합심사 점수를 산정하고 물량·시공계획 심사 대상과 심사 방법을 정한다. 낙찰자 결정 후 입찰 결과 공개에 관한 규정도 둔다.
0.19|3의2,6,7,11,15,18,19|공사입찰 자격 판단의 기준일, 현장설명과 입찰보증, 산출내역서 제출을 규정한다. 무효 여부와 낙찰자 결정, 계약 체결은 서로 다른 단계에서 확인한다.
0.20|9,11,12,13,19,21,22,24|물품 수량·가격의 변경과 납품 규격, 검사 및 보증 절차를 정한다. 대금 지급과 지연 시 지체상금은 별도 조항에서 다룬다.
0.21|3의2,6,9,12,13,16,17|물품 구매·제조 입찰의 자격 기준일과 보증금, 입찰서 제출을 규정한다. 견품 제출 여부를 확인하고 입찰 무효, 낙찰자 결정 및 계약 체결 단계별 기준을 나누어 적용한다.
0.22|3,4,5,15,16,17,18,19,20,21,22|원가계산은 재료비·노무비·경비·일반관리비·이윤을 구분한다. 공사원가는 시공 중 발생한 재료비·노무비·경비의 합이다. 수량과 단가의 산출 근거, 일반관리비·이윤 및 공사손해보험료의 반영 근거를 나누어 살핀다.
0.23|16,18,19|과업을 추가하려면 계약상대자와 미리 협의해야 한다. 지체상금은 수행기한과 지체일수를 기준으로 계산한다. 제19조 사유로 기간 연장에 따른 추가비용이 생기면 연장과 금액 조정의 신청 절차를 함께 확인한다.
0.24|4,5,7,8,9,10|세부 심사기준 작성과 공고, 서류 보완을 거쳐 종합기술제안서 심사 적격자를 선정한다. 제안서 심사와 낙찰자 결정 기준을 각각 둔다.
0.25|3,6,9,12|용역 입찰에 참가할 때 필요한 신청·보증 및 입찰서 제출 절차와 입찰이 무효가 되는 사유를 정한다.
0.26|3,4,6,7,8,9|일괄입찰 등에서 실시설계 적격자 또는 낙찰자 결정방법을 공고하고 설계심의를 의뢰하는 절차를 정한다. 설계적합 최저가와 입찰가격 조정 등 공고에서 채택한 방식별로 심사기준을 구분한다.
0.27|4,6,8,9,10,14|입찰 전에 참가 자격을 심사하는 방법과 결과 통지·재심사 절차를 정한다. 공동계약에 참여하는 경우의 별도 운영 기준도 둔다.
0.28|2,4,5,7,8,9,9의2|낙찰자 결정방법을 공고하고 심사자료를 받아 항목별 배점 기준으로 평가하는 절차를 정한다. 심사 결격과 재심사 처리도 별도로 다룬다.
0.29|7,10,10의2,34,36,38|수의계약 사유와 소액계약 절차, 상대방 결정기준을 구분한다. 선금은 제34조 요건과 한도, 제36조의 용도 제한 및 하수급인 배분, 제38조의 반환 사유를 함께 확인한다.
0.30|3,4,5,6,7,8,9,12|여러 관련 기관이 종합계약을 집행할 때 사업계획과 적격 여부를 검토하고 협의체와 협정서를 마련하는 절차를 정한다. 예산 배정부터 계약 체결 및 권리·의무 이행까지 연결된다.
0.31|7,8,10,11,12|제안서 평가 결과로 협상적격자와 순위를 정한다. 제안한 사업내용과 이행방법·일정 등을 협상으로 조정할 수 있지만 사업과 무관한 사항을 추가하거나 불공정한 기술 이전을 요구할 수 없다.
0.40|3,4,5,6,7,9|제3조는 신규 투자와 자본출자 중 총사업비 2,000억 원 이상이면서 국가 재정지원과 공공기관 부담을 합쳐 1,000억 원 이상인 사업을 대상으로 정한다. 사업 단위와 총사업비 범위, 면제 사유와 확인 절차도 함께 대조한다.
0.42|3,4,5,6,16,17,18|대상 사업의 단계별·공종별 사업비와 사업기간 관리를 규정한다. 조달계약 이후에는 낙찰차액 감액과 시공 중 총사업비 변경을 구분한다.
2.63|첨부 PDF 1쪽 제2조·제3조|시행령상 신고 대상인 개인정보처리자가 보호책임자를 지정·변경·해제하면 정해진 서식으로 위원회에 신고한다. 행정정보 공동이용 확인에 동의하지 않는 경우의 증빙과 경력 인정에 필요한 별표 자격 요건을 구분한다.
2.66|9,9의2,9의3,10|개인정보 영향평가의 절차와 수행 방법, 평가영역을 정한다. 영향평가 결과에 따른 개선계획이 실제 반영됐는지 확인하는 단계까지 포함한다.
2.67|4,5,6,7,8,14,15,16,17,18|개인정보처리시스템 접근 권한은 업무에 필요한 최소한으로 차등 부여한다. 정보주체를 제외한 접속자의 기록은 원칙적으로 1년 이상, 제8조가 정한 경우에는 2년 이상 관리한다. 공공시스템운영기관에는 시스템별 관리계획과 점검 등 별도 규정도 있다.
2.81|6,7,8,9,10,11,12|수집·이용, 제3자 제공 및 목적 외 처리를 구분해 규정한다. 수집 출처의 통지, 동의 방식과 파기 절차를 확인하고 법령상 보존 대상은 따로 검토한다.
3.1|본문 Ⅰ|2026년 건설업 상시근로자 수 산정에 사용하는 월평균보수는 4,798,427원이다. 산정 목적과 적용 연도를 구별한다.
3.3|첨부 PDF 1쪽 제1항부터 제3항까지|2026년 1월 1일부터 12월 31일까지 모든 산업에 적용되는 시간급은 10,320원이다. 고시의 월 환산액 2,156,880원은 주 40시간 근무와 유급주휴를 포함한 월 209시간을 전제로 한다.
3.15|3,5,6,7,8|계획·설계·공사 단계의 안전보건대장을 구분한다. 적용 대상 발주자는 계획 단계에 기본대장을 작성한다. 공사대장에 따른 수급인의 조치 이행 여부는 착공 후 3개월마다 1회 이상, 3개월 이내 끝나는 공사는 종료 전에 확인한다.
3.19|3,4,5,7,8,9|총공사금액 2천만 원 이상인 건설공사에 적용하며 단가계약은 총계약금액을 기준으로 한다. 발주자가 원가계산으로 예정가격을 작성할 때 계상한 관리비는 산재 예방 목적의 허용 항목에 사용하고 내역 확인과 감액·반환 기준을 따로 살핀다.
3.141|본문 Ⅰ|공공기관의 장애인 표준사업장 생산품 구매목표 비율을 1,000분의 8로 정한다.
3.143|1,2|공공기관이 자회사·출자회사 또는 다른 공공기관과 수의계약할 때 검토하는 고용 기준이다. 대상 근로자의 업무와 정규직 전환 경위가 제2조 및 붙임 기준에 맞는지 확인한다.
3.239|5,6,7,10,11,12,13,14,15,16,17,21|사업주는 근로자 참여를 바탕으로 유해·위험 요인을 찾고 위험도를 정해 개선대책을 수립·이행한다. 최초·정기·수시·상시 평가를 구분하고 결과 공유 및 기록 보존 절차까지 관리한다.
4.17|4,4의2,5,5의2,7의2|공공주택 건설사업관리 용역에서 참여기술인의 배치·변경과 과업 변경을 구분한다. 발주 측 지도·감독, 하도급 승인 및 심사 때 제시한 조건의 준수를 다룬다.
4.18|4,4의2,5,7,8,9|공공주택 설계용역의 인력 배치와 계약 변경, 하도급 승인 기준을 정한다. 인허가 업무대행, 진도보고와 설계서 수정은 별도 조항으로 관리한다.
4.148|6,7,8,9,10,11,12,13,14|사업수행능력 평가 시 기준일과 자기평가서의 근거자료를 확인한다. 공동수급체 평가, 기술인·제안서 심사, 결격과 재평가 절차를 구분한다.
4.149|6,7,8,10,11,12,13|공공주택 건설사업관리용역의 평가기준일과 공동수급체 심사 방식을 정한다. 기술적 이행능력을 먼저 심사하고 종합기술제안서 심사 적격 통지 및 제안서 제출을 별도로 다룬다.
4.150|4,5,6,7,10,12,13,14,15|설계공모 유형과 공고, 설계지침서 제공 및 참가등록 절차를 정한다. 질의응답 이후 공모안을 받을 때 지침 위반에 대한 조치와 무효·실격 사유를 구분한다.
4.151|4,6,6의2,6의3,6의4,7,8,9,10|입찰참가자격 사전심사와 하도급계획·시공계획·배치기술자 서류 제출을 다룬다. 종합심사에서는 균형가격과 균형단가, 기준단가를 구분해 항목별 배점을 확인한다.
4.152|4,5,6,8,9,10|공공주택 공사에 적용하는 손해보험·이행보증, 안전·환경 관리와 폐기물 처리 조건을 정한다. 산업안전보건관리비 계상과 건설근로자 퇴직공제 가입도 다룬다.
4.153|3,4,6,7,8,9,12,13|참가자격 등록과 시공자격, 현장설명·공동계약 및 보증금 요건을 다룬다. 입찰서와 산출내역서는 제출 기준을 구분한다.
4.154|본문 제1항|LH 의뢰 공공주택 공사를 규모별로 나누고 시공능력평가금액에 따라 참가자격 등급을 부여하기 위한 명부 등록·운용 기준이다.
4.155|2,3,4,5,6,7,10,11,12|대상 공사와 신청 자격, 심사기준일 및 배점을 정한다. 공동수급체 평가방법과 적격자 선정 전 결격사항, 심사결과 통지 절차가 포함된다.
4.156|2,3,4,5,6,7|공공주택 적격심사의 평가 절차 및 공동수급체 평가 기준을 정한다. 순공사원가에 따른 낙찰 배제와 심사 결격·재심사, 부정 서류 처리를 구분한다.
6.14|2,3,4,5,6|기관별 이해충돌 방지 운영체계와 사적 이해관계자의 신고·회피·기피 절차를 정한다. 부동산 보유·매수는 신고 대상 업무 지정과 개인별 신고 및 후속 조치를 나누어 다룬다.
6.89|첨부 표 기관명|이 고시는 이해충돌방지법 시행령 제6조제3호의 대상 기관을 열거한다. 첨부 표에 명시된 지방개발공사 등의 목록만으로 LH의 적용 여부를 판단할 수 없으므로 같은 조의 다른 호를 함께 확인한다.
8.124|첨부 표 첫 장|세부품명번호와 특이사항에 따라 중소기업자 간 경쟁제품과 공사용자재 직접구매 대상을 확인하는 표다. 첫 장의 쇄석과 조경석은 직접구매 열에 표시되어 있고 석재 일부에는 별도 제외 조건이 있다.
9.27|첨부 PDF 3쪽 목차 제4절|공공기록물 이용자의 접근권 보장과 공평한 접근, 보유 목록 공개 및 서비스 환경 마련을 기록물 서비스의 기본 원칙으로 다룬다.
9.226|첨부 PDF 3쪽 목차 제4절|생산부서와 기록관이 적용할 공개관리 절차를 다룬다. 정보공개법과 공공기록물법의 관계, 기관의 세부 공개기준을 함께 살핀다.
9.228|첨부 PDF 3쪽 목차 제4·5절|기록물을 안전하게 보존하기 위한 관리기관의 책임과 역할을 정리하고 보안 책임 배분과 관리 기준을 제시한다.
9.229|첨부 PDF 3쪽 목차 제4절|기록물 보존시설의 부지를 선정할 때 자연·업무 환경을 고려하고 공간 구획, 장비 및 서고구역의 환경 조건을 구분하도록 기준을 제시한다.
9.233|첨부 PDF 3쪽 목차 제1·4절|훼손되기 쉽거나 취급이 어려운 기록물의 보존과 활용, 장비 노후화에 따른 대체수단 확보 등 디지털화의 목적과 적용 범위를 제시한다.
9.236|첨부 PDF 3쪽 목차 제4~6절|기록관이 평가·폐기 정책을 수립하고 기록물평가심의회를 구성·운영하는 과정과 평가·폐기 업무 절차를 안내한다.
9.318|첨부 PDF 3쪽 목차 제4~6절|비밀기록물 관리 책임의 분담, 관련 기록관리기준표의 운영, 생산 단계의 보호기간 부여를 다룬다.
9.467|첨부 PDF 3쪽 목차 제4절|재난 중 업무 기능을 유지하기 위해 비상운영 기록물 등 필수기록물을 구분하고 관리 책임을 배분하는 기준을 제시한다.
9.495|첨부 PDF 3쪽 목차 제4·5절|전자기록물의 보존포맷을 다양화해야 하는 이유와 포맷 선정에 공통으로 적용할 기준, 기준별 평가방법을 제시한다.
9.520|첨부 PDF 3쪽 목차 제4·5절|정부산하 공공기관 등이 기록관리시스템을 구축할 때 고려할 기록물 관리 원칙과 시스템 유형별 선택 기준을 제시한다.
9.490|첨부 PDF 3쪽 지침의 활용|재해영향평가 협의 절차와 평가서 작성 방법을 안내한다. 기초현황 조사에서 지침이 예시한 문헌 밖의 자료라도 객관성을 확보하고 근거를 표시하면 반영할 수 있다.
10.1302|첨부 PDF 3쪽|전력공급 이후 설비의 과부하와 계통 여유도, 과부하 해소를 위한 보강 난이도 및 적정 전압 유지 가능성 등을 평가 요소로 제시한다.
"""
notes += """
0.55|본문 제1호|국가계약법상 국제입찰 개방 대상 금액을 협정별로 나누어 정한다. 물품·용역과 공사 기준이 서로 다르고 적용 기관 및 협정별 금액도 다르므로 먼저 어느 규정을 준용하는지 확인해야 한다.
0.56|본문 첫 단락과 사업 목록|국가계약법 시행령 제72조제3항제2호가 적용되는 공동계약 대상사업을 개별 지정한다. 해당 사업명과 고시 범위의 일치 여부를 확인한다.
0.76|본문 제1항|국유 일반재산을 위탁 개발하는 사업의 회계 처리 기준을 정한다. 위탁재산의 범위와 회계 주체를 먼저 확인한다.
3.21|본문 제1항|유해·위험방지계획서를 지도사가 평가·확인할 수 있는 건설공사와 해당 지도사의 요건을 정한다. 공사 범위와 자격을 함께 대조한다.
3.311|본문|유해·위험방지계획서 자체심사·확인업체 지정 대상의 건설업체 규모는 시공능력평가액 순위 200위 이내로 정한다.
3.16|본문 Ⅰ|일반 건설공사는 총공사금액의 27%, 하도급공사는 하도급 공사금액의 29%로 노무비율을 정한다. 적용 근거와 계약 유형을 먼저 확인한다.
3.20|본문|근로자 수를 확인하기 어려운 건설업 사업주의 장애인 고용의무는 시행령상 방식으로 산정한 공사실적액 106억 8,000만 원 이상을 기준으로 한다.
3.333|본문 제1항|해당 월 미달 인원과 장애인 고용률에 따른 부담기초액·가산금액을 바탕으로 월 부담금을 산정한다. 매월 부담금의 연간 합계가 납부총액이다.
3.424|본문 Ⅰ|계약이나 취업규칙·단체협약에 지급 조건이 명시되거나 계속 지급한 관행이 인정되어 지급 의무가 있는 상여금은 근로 대가인 임금으로 취급한다.
4.116|본문 Ⅰ·Ⅱ|조달사업법 시행령 제13조의2의 납품이행실적 고려 비율은 50%다. 이 고시 시행 후 체결한 계약에 적용하므로 계약서의 체결일을 확인한다.
5.227|본문 Ⅰ|산업통상자원부의 상생결제시스템 결제대금예치계좌 운영요령 제2조제1호에 따른 상생결제시스템을 하도급대금 지급관리시스템으로 지정한다.
5.179|본문 제1항|하도급법 제13조제6항에 따라 원사업자가 하도급대금을 어음으로 지급할 때 부담하는 할인료에 적용되는 할인율은 연 7.5%다.
10.1893|본문 제1항부터 제3항까지|순환골재와 재활용제품의 의무사용 용도·수량을 구분한다. 심의 또는 자문 시 검토할 사정으로 현장에서 직선거리 40km 이내에 적합한 공급업체가 없는 경우 등을 명시한다.
"""
manual = {
    k: (loc, s) for k, loc, s in (r.split("|") for r in notes.strip().splitlines() if r)
}
context = """
계약예규|work_bidding rule_214 law_public_contract_rules|공기업ㆍ준정부기관 계약사무규칙과 LH 계약사무 시행세칙의 준용 범위를 먼저 확인한다. 공고 당시 예규와 실제 계약에 편입한 조건을 대조한다.
국가계약|work_contract_committee rule_214 law_public_contract_rules|발주기관의 법적 지위, 근거 조문과 금액·기간 요건을 대조한다. 국가기관에만 적용되는 기준인지 확인한다.
공공기관 운영|work_integrated_budget rule_259 law_public_institutions|소관 기관과 사업 범위를 확인하고 의사결정·보고 주체, 회계연도와 증빙을 구분한다.
국유재산|work_public_land_development rule_310|재산관리관과 위탁기관의 권한, 대상 필지의 재산 구분, 사용·양여·개발 승인 내역을 대조한다.
개인정보|work_privacy_governance law_personal_information rule_351|정보주체와 처리 목적, 보유 기간을 확정하고 개인정보처리자·수탁자와 시스템 운영기관의 역할을 구분한다.
산업안전|work_safety_planning rule_301|공사 규모와 작업 종류에 따라 대상 여부를 확인한다. 발주자·도급인·사업주별 책임과 이행기록을 나누어 관리한다.
건강·노무|work_human_resources rule_360|대상 근로자와 적용 시점, 사업장 규모를 확인한 뒤 인사·급여·건강 관련 자료의 산정 근거를 대조한다.
공공주택 조달|work_housing_bid_cost work_bidding rule_214|LH가 조달청에 계약을 요청한 사업인지 확인한다. 공사·설계·건설사업관리 중 해당하는 입찰유형을 골라 공고와 특수조건을 대조한다.
공사·설계 조달|work_tech_tender_review rule_214|조달청 의뢰 여부와 입찰공고의 적용 기준을 확인한다. 공종·계약 유형별로 기준일과 증빙 목록을 대조한다.
전자조달|work_bidding rule_214|이용 기관과 거래 유형을 구분한다. 전자조달시스템에 남은 등록·송수신 내역 및 계약서에 적용된 조건을 확인한다.
물품·용역 조달|work_bidding rule_214|조달청 이용 여부, 발주 방식과 대상 품목을 확인한다. 계약문서·규격서와 납품·검사 자료를 함께 대조한다.
공정거래·하도급|work_illegal_subcontract rule_214|거래 단계별 계약 당사자와 실제 수행 주체를 특정한다. 서면 약정과 변경 내역 및 대금 증빙을 대조한다.
청렴·이해충돌|work_corporate_internal_control rule_284|직무관련자와 해당 기관의 권한을 확인한다. 신고·회피·조사·보호 중 해당 절차와 처리 주체를 구분한다.
중소기업 구매|work_bidding work_sme_technology_support rule_214|세부품명번호와 구매 방식, 직접생산 또는 직접구매의 대상 여부 및 예외 증빙을 대조한다.
공공정보·기록|work_it_project_review rule_351|기관과 정보시스템의 적용 범위, 담당 부서와 위탁 범위, 도입·운영 단계별 검토 결과를 확인한다.
재난·재해|work_urban_environment_impact rule_301|계획과 개발사업의 유형, 재해 위험 요인과 기관별 대응 책임을 구분하고 사전 협의 결과를 확인한다.
환경평가|work_urban_environment_impact rule_332|대상 사업과 지역, 평가 시기 및 협의 기관을 특정하고 평가서·보완자료와 이행계획을 대조한다.
폐기물·토양|work_cm_environment rule_332|발생·오염 장소와 책임 주체를 확인하고 현장 조사기록, 처리 또는 정화계획과 반출·검사 증빙을 대조한다.
화재안전|work_housing_fire_design rule_301|시설의 용도·규모와 허가·착공 시점을 확인한다. 해당 화재안전성능기준과 기술기준, 설계도서와 시험기록을 함께 검토한다.
"""
ctx = {
    g: (ids.split(), todo)
    for g, ids, todo in (s.split("|") for s in context.strip().splitlines())
}


def links(x):
    g = x["g"]
    k = x["k"]
    title = x["title"]
    ids, todo = ctx[g]
    ids = ids.copy()
    if x["org"] == "국가기록원" or "기록물" in title:
        ids = ["work_official_documents", "rule_353"]
        todo = "기록물 유형과 생산부서·기록관의 책임을 구별하고 이관·보존·공개 단계별 승인 및 관리내역을 확인한다."
    if k in ["0.40", "0.42", "1.59", "1.81", "1.84"]:
        ids.insert(0, "work_investment_review")
    if k in ["0.37", "0.41"]:
        ids = ["work_human_resources", "rule_356", "law_public_institutions"]
    if k in ["0.17", "0.23"]:
        ids.insert(0, "work_cm_contract_change")
    if k in ["0.18", "0.22", "0.26", "0.27", "0.28"]:
        ids.insert(0, "work_housing_bid_cost")
    if k in ["4.150", "4.18"]:
        ids.insert(0, "work_architecture_design_review")
    if k in ["3.141", "3.143"]:
        ids = ["work_bidding", "rule_214"]
        todo = ctx["중소기업 구매"][1] if k == "3.141" else ctx["국가계약"][1]
    if k in ["3.15", "3.19", "3.239"]:
        ids.insert(0, "work_site_safety_monitoring")
    if k in ["5.190", "5.143", "5.151", "5.232", "5.178"]:
        ids = ["work_supplier_sanctions", "work_bidding", "rule_214"]
        todo = "거래 또는 입찰 단계별로 문제된 행위와 증빙, 법령상 요건을 구별하고 소관 기관의 판단 기준을 확인한다."
    if k in ["6.14", "6.89"]:
        ids.insert(0, "work_legal_property_monitoring")
    if k in ["3.3", "3.424", "3.425"]:
        ids.insert(0, "work_compensation_employee")
    return ids, todo


excl = {
    "0.54": "시행 예정",
    "5.189": "시행 예정",
    "10.732": "시행 예정",
    "10.733": "국토부 공동 소관 기존 문서 adm26_2048569",
    "10.748": "외부 기준 뷰어",
    "10.1609": "외부 기준 뷰어",
    "10.1067": "특정 사업의 기간 경과",
}


def simple(s):
    return re.sub(r"[^가-힣A-Za-z0-9]", "", s)


def article_no(t):
    return t.split("(")[0].strip().replace("제", "").replace("조", "").replace(" ", "")


def choose(x):
    arts = x["arts"]
    # Select complete provisions. Do not truncate a proviso or include an introductory list fragment.
    banned = "목적|정의|약칭|유효기간|시행일|재검토|서식|위임|보칙|경과조치|존속기한|규제의 재검토|용어|총칙|관계법령|준용|근거"
    priority = "적용범위|적용대상|신청|대상|요건|작성|공고|기준|금지|절차|변경|제출|계약|기록|절차|통지|기한|평가|심사|책임|지급|실시|관리|의무|계획|유지|설치|취소|결정|검사|배치|신고|통보|보존|등록|보고|검토|확인"
    heads = [k for k in arts if not re.search(banned, k)]
    target = [k for k in heads if re.search(priority, k)] or heads
    if x["k"] in manual and manual[x["k"]][0][0].isdigit():
        which = manual[x["k"]][0].split(",")
        selected = [k for k in arts if article_no(k) in which]
        assert len(selected) == len(which), (x["k"], selected)
        target = selected
    else:
        selected = target[:3]
    if len(target) > 6 and x["k"] not in manual:
        target = [
            target[i]
            for i in sorted(
                {
                    0,
                    1,
                    len(target) // 3,
                    len(target) // 2,
                    len(target) * 2 // 3,
                    len(target) - 1,
                }
            )
        ]
    out = []
    for h in list(dict.fromkeys(target + heads)):
        s = re.sub(r"<[^<>]*>", "", arts[h]).strip()
        if s.startswith("①"):
            s = s[1:].strip()
        if not 24 <= len(s) <= 235 or not s.endswith((".", "다")):
            continue
        if re.search(
            r"다음|각 ?호|각 ?목|별표와 같다|삭제|아래|표와 같다|각 ?항|같은 항|생략|각 ?호|각목",
            s,
        ):
            continue
        out.append((h, s))
        if len(out) == 2:
            break
    if x["k"] in manual:
        loc, m = manual[x["k"]]
        if loc[0].isdigit():
            loc = "·".join(h.split("(")[0].strip() for h in selected)
    elif heads:
        m = (
            "주요 검토 항목은 "
            + ", ".join(t.partition("(")[2].rstrip(")") for t in target[:4])
            + " 등이다."
        )
        loc = "본문 조문 제목과 해당 조항"
    else:
        s = [
            t
            for t in x["lines"]
            if 25 <= len(t) < 290
            and t.endswith("다.")
            and not re.search(
                r"목적으|다음|각 ?호|재검토|훈령ㆍ예규|시행한다|적용한다\.$", t
            )
        ]
        out = [("본문", i) for i in s[:2]]
        loc = "본문"
        if arts:
            target = list(arts)[:4]
        m = (
            "원문에서 "
            + x["g"]
            + " 업무에 필요한 적용 대상과 세부 기준을 확인할 수 있다."
        )
    return m, loc, target, out


manual.update(
    {
        "3.142": (
            "본문 Ⅰ·Ⅱ",
            "청년고용의무 적용제외와 관련된 전문 자격·경력 기준으로 박사, 기술사·기능장, 법령상 10년 이상의 응시경력 요건을 충족하는 사람을 정한다. 고시 유효기간은 2026년 12월 31일까지다.",
        ),
        "0.71": (
            "1",
            "국유재산법 제31조제2항에서 정한 전자 처분 장치로 한국자산관리공사가 운영하는 온비드를 지정한다.",
        ),
        "0.136": (
            "1",
            "소상공인 등의 국유재산 사용료·대부료 경감과 납부 유예, 연체료 경감 기간을 정한다. 각 혜택은 적용 기간을 따로 확인해야 한다.",
        ),
        "2.69": (
            "1,2",
            "공공기관의 개인정보 목적 외 이용 또는 제3자 제공 공고 등 개인정보 보호법령에서 위임한 처리 절차를 정한다.",
        ),
        "3.393": (
            "1",
            "철골공사에서 재해를 방지하기 위해 사업주에게 지도·권고할 작업안전 기술 지침이다.",
        ),
        "3.408": (
            "1,2",
            "콘크리트공사 재해 예방을 위해 사업주에게 권고하는 작업안전 지침이다. 거푸집과 동바리는 일정 강도가 확보될 때까지 형상을 유지하는 가설구조물로 설명한다.",
        ),
        "5.190": (
            "본문 제1항",
            "입찰담합의 유형과 심사기준을 구체화해 입찰 관련 행위가 공정거래법상 부당한 공동행위인지 판단하는 데 활용하는 지침이다.",
        ),
        "10.1066": (
            "1,2",
            "토양오염우려기준을 넘은 토양을 오염토양으로 정의하고 현장에서 반출하여 정화할 수 있는 대상을 정한다.",
        ),
        "10.1528": (
            "1,2",
            "지역난방을 포함한 중앙집중난방 공동주택에 세대별로 난방열량 계량기와 온도조절기를 설치하는 기준이다.",
        ),
    }
)


def check_src():
    ds = {}
    with open(D / "sources.tsv") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            p = D / r["file"]
            b = p.read_bytes()
            assert (
                len(b) == int(r["bytes"])
                and hashlib.sha256(b).hexdigest() == r["sha256"]
            )
            ds[p.name] = r["url"]
    return ds


def capture_index():
    for p in sorted(D.glob("list-*.html")):
        for tr in html.fromstring(p.read_text()).xpath("//tbody/tr"):
            row = [" ".join(" ".join(td.itertext()).split()) for td in tr.xpath("./td")]
            if len(row) == 8:
                yield [
                    p.name,
                    re.search(r"'(\d+)'", tr.xpath(".//a/@onclick")[0])[1],
                    *row,
                ]


def values(k, x, docs):
    ids, todo = links(x)
    if k == "10.1528":
        ids = ["work_housing_quality_check", "rule_337"]
        todo = "설계도와 설치 사양서, 세대별 계량기·조절기의 준공검사 자료를 대조한다."
    if k in ("4.17", "4.18"):
        ids += ["ext26_" + docs["0.23"]["aid"]]
    if k in ("4.151", "4.152", "4.153", "4.155", "4.156"):
        pair = {
            "4.151": "0.18",
            "4.152": "0.17",
            "4.153": "0.19",
            "4.155": "0.27",
            "4.156": "0.28",
        }[k]
        ids += ["ext26_" + docs[pair]["aid"]]
    return ids, todo


def render(x, docs, db):
    k = x["k"]
    s = x["seq"]
    id = "ext26_" + x["aid"]
    title = x["name"].strip()
    source = D / (s + ".html")
    assert simple(title) == simple(x["title"])
    path = Path("design/문서/규정") / (
        re.sub(r'[/\\:*?<>|"]', " ", title[:52]).strip() + f" ({id}).md"
    )
    intro, loc, heads, quotes = choose(x)
    if k in manual and not heads:
        quotes = []
    if k not in manual and not heads:
        intro = "본문 발췌 — " + quotes.pop(0)[1].lstrip("- ")
    if k in manual and manual[k][0][0].isdigit():
        # In addition to the manually cited clauses, include section references for all displayed extracts.
        loc = "·".join(
            dict.fromkeys(
                loc.split("·")
                + [h.partition("(")[0].strip() for h in heads]
                + [h.partition("(")[0].strip() for h, v in quotes]
            )
        )
    info = x["top"]
    ext = None
    if k in {"6.89", "8.124"}:
        ext = "img-" + ("118169681" if k == "6.89" else "155942861") + ".img"
    if loc.startswith("첨부 PDF"):
        ext = "file-" + next(f for f, t in x["files"] if t == "pdf") + ".pdf"
    evidence = {
        "원문": {
            "file": str(source),
            "locator": "상단 제명·시행일·발령정보" + ("" if ext else " 및 " + loc),
        }
    }
    if ext:
        evidence["붙임"] = {"file": str(D / ext), "locator": loc}
    ids, todo = values(k, x, docs)
    aliases = []
    if k.startswith("0.") and x["g"] == "계약예규":
        short = title.partition(")")[2].strip()
        aliases = [short]
        if k == "0.29":
            aliases.append("정부입찰·계약집행기준")
    m = dict(
        id=id,
        type="규정",
        title=title,
        group="행정규칙/" + x["g"],
        evidence=evidence,
        source_file=str(source),
        related=ids,
    )
    if aliases:
        m["aliases"] = aliases
    b = (
        ["---"]
        + [z + ": " + json.dumps(v, ensure_ascii=False) for z, v in m.items()]
        + [
            "---",
            "",
            f"# {title}",
            "",
            intro + ("[^붙임]" if ext else "[^원문]"),
            "",
            "## 적용 판본",
            "",
            info + "[^원문]",
        ]
    )
    if heads:
        b += ["", "## 찾아볼 조문", "", " · ".join(heads) + "[^원문]"]
    if quotes:
        b += ["", "## 관련 조항 발췌", ""]
        for key, z in quotes:
            b += [f"- {key} — {z}[^원문]"]
    b += [
        "",
        "## 업무 검토 사항",
        "",
        todo,
        "",
        "함께 볼 문서 — " + " · ".join(f"[{db[d]}](doc:{d})" for d in ids),
        "",
        "적용 전 시행일과 부칙, 소관 기관의 최신 개정 내용 및 해당 업무의 특례를 확인한다.",
        "",
        "## 각주",
        "",
        f"[^원문]: 출처 — 국가법령정보센터, 「{title}」 {info}, "
        + evidence["원문"]["locator"]
        + f". https://www.law.go.kr/LSW/admRulInfoP.do?admRulSeq={s}",
    ]
    if ext:
        b += [
            f"[^붙임]: 출처 — 국가법령정보센터, 「{title}」 {loc}. https://www.law.go.kr/LSW/flDownload.do?flSeq="
            + ext.split("-")[1].split(".")[0]
        ]
    return m, path, "\n".join(b) + "\n"


def table(p, heads, rows):
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(heads.split())
        w.writerows(rows)


def main():
    urls = check_src()
    listing = list(capture_index())
    assert len(listing) == 5099
    table(
        D / "catalog.tsv",
        "목록파일 일련번호 순번 명칭 종류 발령번호 발령일 시행일 개정유형 소관",
        listing,
    )
    docs = parse()
    assert len(docs) == 343
    pick = {k: x for k, x in docs.items() if k not in excl}
    ids = {"ext26_" + x["aid"]: x["name"] for x in pick.values()}
    assert len(ids) == len(pick)
    assert not any(
        x["name"] == "공기업·준정부기관 회계기준" or "시행 2027" in x["top"]
        for x in pick.values()
    )
    req = {t for k, x in pick.items() for t in values(k, x, docs)[0]}
    db = ids.copy()
    for p in Path("design/문서").glob("*/*.md"):
        key = re.search(r"\(([a-zA-Z0-9_]+)\)\.md$", p.name)
        if not key or key[1] not in req - ids.keys():
            continue
        md, _ = read_front_matter(p)
        db[md["id"]] = md["title"]
    assert req <= db.keys(), req - db.keys()
    rows = []
    for k, x in pick.items():
        m, p, b = render(x, pick, db)
        assert (
            len(p.name.encode()) < 243 and urls[x["seq"] + ".html"].find(x["seq"]) != -1
        )
        if not p.exists() or p.read_text() != b:
            p.write_text(b)
        md, lines = read_front_matter(p)
        assert md == m
        body, notes = parse_body(p, lines, md["title"])
        verify_evidence(p, md["evidence"], notes, ROOT / "sources/lh-public")
        rows.append(
            [
                md["id"],
                x["g"],
                x["title"],
                x["org"],
                x["top"],
                x["seq"],
                md["evidence"][list(md["evidence"])[-1]]["locator"],
                " ".join(md["related"]),
            ]
        )
    table(
        D / "rules.tsv", "문서ID 분야 원문명 소관 발령정보 일련번호 근거위치 연결", rows
    )
    counts = collections.Counter(r[1] for r in rows)
    ref = Path("research/lh-public-inventory/규정-인용명-대조후보-2026-12-25.tsv")
    cand = [r for r in csv.reader(ref.open(encoding="utf-8-sig"), delimiter="\t") if r]
    hits = []
    for id, g, title, *_ in rows:
        q = simple(title.replace("(계약예규)", ""))
        hits.extend([id, title, *r] for r in cand if simple(r[0]) == q)
    table(D / "citation-hits.tsv", "문서ID 행정규칙 인용명 인용사규수 근거", hits)
    inv = Path("research/lh-public-inventory/타기관행정규칙-20261225.md")
    inv.write_text(
        f"""# 타 기관 행정규칙 수집·검수

2026년 12월 25일 [국가법령정보센터 행정규칙](https://www.law.go.kr/LSW/admRulSc.do)에서 재정경제부, 기획예산처, 조달청, 고용노동부, 개인정보보호위원회, 공정거래위원회, 국민권익위원회, 중소벤처기업부, 행정안전부, 기후에너지환경부, 소방청 등의 소관별 목록 {len(listing):,}행을 조회했다. 복수 소관과 시행 예정판이 있어 목록 행 수를 고유 규정 수로 볼 수 없다. 감사원 소관 조회는 목록이 비어 있었다.

LH 업무 관련 후보 {len(docs)}판에서 {len(rows)}건을 규정 문서로 등록했다. 재정경제부의 계약예규 {counts["계약예규"]}건과 조달청 공공주택 조달 {counts["공공주택 조달"]}건을 포함한다. 기존 공기업·준정부기관 회계기준은 후보에서 제외했다. 사규 인용명 후보와 명칭을 대조한 결과 {len(hits)}건이 일치했다. 공백·기호 및 계약예규 머리말을 제외한 명칭 대조로, 특정 판본을 직접 준용한다는 뜻은 아니다.

## 근거와 한계

핵심 규정·첨부 중심 {len(manual)}건은 주요 내용을 직접 요약했다. 나머지는 조문 제목을 바탕으로 검토 항목을 정리하고 본문에서 관련 문장이나 요건을 발췌했다. PDF 근거 14건은 발령정보와 본문·목차의 확인 범위를 구별했다. 이미지 표 2건은 확인한 표 위치와 함께 인용했다. 모든 조항과 서식·별표를 전사한 자료는 아니다. 국가계약의 준용, 조달청 의뢰 여부와 적용 기관, 부칙 및 별도 유효기간은 건별로 확인해야 한다.

[보관 원본 및 검수표](../../sources/lh-public/legal-20261225-extras/) 중 sources.tsv의 {len(urls)}개 파일 크기와 SHA-256, 등록 문서의 형식·근거·연결 대상을 검증했다. catalog.tsv는 검색 목록, selection.tsv는 수집 후보, rules.tsv는 등록 결과, citation-hits.tsv는 사규 인용명 대조표이다. 저장소 루트에서 python3 tools/import_ext26_rules.py로 저장본에서 재생성할 수 있다. 추후 통합 단계의 법령 자동 연결은 별도로 다시 실행해야 한다.

## 제외한 판본

"""
        + "".join(
            "- " + docs[k]["title"] + " (" + docs[k]["seq"] + ") — " + v + "\n"
            for k, v in excl.items()
        )
        + "\n## 등록 분야\n\n| 분야 | 건수 |\n| --- | ---: |\n"
        + "".join(f"| {g} | {n} |\n" for g, n in counts.items())
    )
    print(
        len(rows),
        "등록",
        len(manual),
        "직접 요약",
        len(hits),
        "사규인용명",
        len(urls),
        "원본",
    )


if __name__ == "__main__":
    main()
