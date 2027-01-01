"""Reviewed work descriptions and connections to original notice tasks only."""

from collections import defaultdict
import json
import re

from build_preview_data import ROOT, read_front_matter

FILE = "sources/lh-public/complex-notice-2026-12-24/lh-lease-notices-20261224.json"
ORG = "sources/lh-public/rules/원본/735722-1.pdf"
OUT = ROOT / "research/work-expansion/stage3_examples.jsonl"
RENT = "주택·주거복지/건설임대 운영/공급과 모집"
SALE = "주택·주거복지/공공주택 기획·공급/분양과 매각"
SHOP = "주택·주거복지/임대자산·공동주택 관리/단지 내 시설 공급"
LAND = "국토·도시/토지·금융·해외/용지공급"
CONTRACT = "주택·주거복지/건설임대 운영/계약과 관리"


def bytype(x):
    typ = x["AIS_TP_CD_NM"]
    title = re.sub(r"\s+", "", x["PAN_NM"])
    if "어린이집" in title:
        return "care_home" if "가정어린이집" in title else "care"
    if typ == "토지":
        if not re.search("공급|계약|입찰|매각|분양|임대|재공고", title):
            return "broker"
        if re.search("수의계약|선착순", title):
            return "direct_land"
        return "land"
    if "오피스텔" in title:
        return None
    if typ == "분양주택":
        return "sale_left" if "일반매각" in title else "sale"
    if typ.startswith("임대상가") and "상가" in title:
        return "shops"
    if typ == "분양ㆍ(구)임대상가(입찰)" and "상가" in title:
        return "shop_sale"
    if "캠퍼스혁신파크" in title and "허브" in title:
        return "campus"
    return {
        "국민임대": "national",
        "영구임대": "permanent",
        "공공임대": "public",
        "공공분양(신혼희망)": "newly",
        "행복주택(신혼희망)": "happy",
        "통합공공임대": "integrated",
    }.get(typ)


def examples():
    groups = defaultdict(list)
    source = json.loads((ROOT / FILE).read_text(encoding="utf-8"))[1]["dsList"]
    for row in source:
        groups[bytype(row)].append(row)
    records = {}
    for f in (ROOT / "design/문서/자료").glob("*(notice_*).md"):
        m, _ = read_front_matter(f)
        records[m["id"]] = m["record_links"][0]
    closed = {r["target"] for r in records.values() if r["kind"] in ("취소", "중단")}
    result = []

    def case(key, name, group, intro, points, related="", parent="", attach=""):
        rows = [r for r in groups[key] if records["notice_" + r["PAN_ID"].lower()]["target"] not in closed]
        rows.sort(key=lambda r: records["notice_" + r["PAN_ID"].lower()]["kind"] != "공고")
        ids = ["notice_" + r["PAN_ID"].lower() for r in rows]
        info = [(k, records[k]) for k in ids]
        original = [
            (k, v["target"]) for k, v in info if v["kind"] == "공고" and v["target"].startswith("task_")
        ]
        loc = ", ".join("목록 " + str(r["RNUM"]) + "번(" + r["PAN_ID"] + ")" for r in rows[:3])
        intro_detail = {"공고에서 구별할 사항": points}
        intro_detail["공개 공고 사례"] = [
            "["
            + re.sub(r"\[|\]", lambda m: "［" if m[0] == "[" else "］", r["PAN_NM"]).strip()
            + "](doc:"
            + k
            + ") · "
            + r["PAN_NT_ST_DT"]
            for k, r in zip(ids[:3], rows)
        ]
        result.append(
            dict(
                title=name,
                group=group,
                attach=attach,
                intro=intro,
                sections=intro_detail,
                related=related.split(),
                parent=parent,
                examples=original,
                file=FILE,
                locator=loc,
                citation=f"한국토지주택공사, 「분양임대공고문 조회 서비스」, 공공데이터포털 15058530. 2026년 10월 24일~12월 24일 공고 목록, {loc}.",
            )
        )

    case(
        "national",
        "국민임대주택 입주자·예비입주자 모집",
        "주택·주거복지/임대주택 공급",
        "국민임대주택의 공급 단지와 회차별 모집 대상을 공고하고 입주자 또는 예비입주자를 모집하는 업무이다.",
        [
            "모집 대상은 공고별로 신규 입주자, 추가 입주자, 예비입주자로 구분된다. 예비입주자 모집은 대기 순번에 따른 공급과 연결된다.",
            "자격완화 공고는 공고문에 기재된 완화 항목과 적용 대상 단지를 함께 확인한다. 한 지역의 여러 단지를 묶어 모집하는 경우도 있다.",
            "공고 제목에 매입임대가 함께 표시되는 경우에는 세부 유형만으로 해당 단지의 취득 방식을 판정할 수 없다.",
        ],
        "work_built_rental_waitlist rule_115",
    )
    case(
        "permanent",
        "영구임대주택 예비입주자와 추가 입주자 모집",
        RENT,
        "영구임대주택의 단지별 공급 일정에 따라 입주자 또는 예비입주자를 모집하는 업무이다.",
        [
            "지역 단위의 통합 모집과 단일 단지 모집을 구분한다. 같은 행정구역에서도 모집하는 단지와 주택형은 달라질 수 있다.",
            "자격완화 여부와 모집 차수는 해당 공고의 표기를 따른다. 고령자복지주택은 명칭과 공고에 등록된 임대유형을 함께 살핀다.",
        ],
        "work_built_rental_waitlist rule_115",
    )
    case(
        "public",
        "공공임대주택 예비입주자 모집",
        RENT,
        "기존 공공임대주택의 빈집에 입주할 예비자를 단지별로 모집하는 업무이다.",
        [
            "공고명에 50년 공공임대와 10년 공공임대 리츠 등이 구분된다. 공공임대라는 공통 명칭만으로 분양전환 여부를 정할 수 없다.",
            "정정공고에서 발표일이 변경되는 경우가 있다. 신청 접수 마감일과 당첨자 발표일은 별개 일정이다.",
        ],
        "work_built_rental_waitlist work_rental_conversion rule_115",
    )
    case(
        "sale",
        "분양주택 입주자 모집과 잔여세대 공급",
        SALE,
        "분양 대상 블록과 회차를 정해 신청자를 모집하고 미계약 등으로 남은 주택을 다시 공급하는 업무이다.",
        [
            "최초 모집, 추가 모집, 잔여세대 재공급은 같은 지구에 여러 차례 게시될 수 있다. 공고명에서 블록과 해당 회차의 대상 주택을 구분한다.",
            "동·호 지정 방법과 계약 조건이 별도 표시된 공고는 해당 회차에 기재된 조건을 적용한다. 변경 내용은 원공고와 정정공고를 함께 대조한다.",
        ],
        "rule_263 work_housing_move_in",
        "work_housing_sales_policy",
    )
    case(
        "newly",
        "신혼희망타운 공공분양 입주자 모집",
        SALE,
        "신혼희망타운 안에서 공공분양 물량을 구분해 입주자를 모집하는 업무이다.",
        [
            "행복주택이 함께 공급되는 지구에서는 공고 제목의 분양·임대 구분과 공급 대상 블록을 함께 확인한다.",
            "여러 블록의 잔여세대를 한 번에 추가 모집할 수 있다. 같은 공고의 대상 블록을 각각 연결해도 모집 회차는 하나이다.",
        ],
        "rule_263 work_happy_housing_recruitment",
        "work_housing_sales_policy",
    )
    case(
        "sale_left",
        "공가·잔여세대 일반매각 공고",
        SALE,
        "공가 또는 잔여세대를 일반매각 대상으로 공고해 매수 신청을 받는 업무이다.",
        [
            "매각 주택은 아파트와 다세대주택 등 공고명에 제시된 소재지와 주택 종류로 구분한다.",
            "무순위와 선착순은 서로 다른 모집 방식이다. 무주택 요건과 유주택자 신청 가능 여부는 공고별로 다르다.",
        ],
        "rule_328 work_housing_sales_policy",
    )
    case(
        "shops",
        "임대상가 입점자 모집",
        SHOP,
        "단지 내 상가나 복합시설의 점포를 임대하기 위해 입점자를 모집하는 업무이다.",
        [
            "공공지원형과 일반형은 모집 공고의 대상과 선정 방식을 구분하는 표기이다. 해당 점포의 유형과 모집 회차를 함께 확인한다.",
            "추가 모집이나 선착순 수의계약은 최초 공고와 조건이 다를 수 있다. 실제 선정 방법은 공고 본문의 공급 조건을 따른다.",
        ],
        "work_rental_shop",
    )
    case(
        "shop_sale",
        "단지 내 상가 공급과 재공급",
        SHOP,
        "공동주택 단지 내 상가의 공급 대상 점포를 공고하고 재분양·재공급 대상과 계약 방식을 확인하는 업무이다.",
        [
            "공고명에 명시된 단지와 블록, 상가 호수를 기준으로 점포를 식별한다. 여러 단지를 함께 공고한 경우 블록과 점포를 대응시킨다.",
            "재분양과 수의계약은 공고의 공급 방식으로 구분한다. 분양과 종전 임대상가의 공고가 같은 유형으로 묶이므로, 계약 형태는 해당 점포의 개별 공고문에서 확인한다.",
        ],
        "work_housing_move_in",
    )
    case(
        "care",
        "단지 내 어린이집 임차운영자 선정",
        SHOP,
        "단지 내 관리동 등 어린이집 시설을 운영할 주체를 모집하는 업무이다.",
        [
            "시설이 설치된 단지명과 운영 공간을 확인한다. 공고에는 임차운영자 선정 또는 운영주체 모집으로 표시된다.",
            "임대상가로 분류된 공고에도 어린이집 운영자 모집이 포함된다. 운영기관 선정 회차와 공동주택 입주자 모집 회차는 별개이다.",
        ],
    )
    case(
        "care_home",
        "가정어린이집 운영예정자 모집",
        SHOP,
        "공동주택에서 가정어린이집을 운영할 예정자를 모집하는 업무이다.",
        [
            "가정어린이집 공고는 운영예정자 선정을 목적으로 한다. 공공임대 리츠나 행복주택 등 공급 단지의 주택 유형도 공고명에 함께 나타난다.",
            "단지 내 관리동의 임차운영자를 선정하는 공고와 구별해 해당 단지, 블록 및 모집 차수를 확인한다.",
        ],
    )
    case(
        "campus",
        "캠퍼스혁신파크 산학연혁신허브 입점기관 모집",
        SHOP,
        "캠퍼스혁신파크 산학연혁신허브에 입주할 연구기관이나 입점자를 모집하는 업무이다.",
        [
            "대학과 허브동 명칭으로 시설을 식별한다. 공모·심사 유형 안에서도 연구기관 모집과 입점자 모집이 구분된다.",
            "동일한 시설에 원공고와 정정공고가 있는 경우 게시일과 공고번호로 구별한다.",
        ],
        "work_industrial_sites",
    )
    case(
        "direct_land",
        "용지 선착순 공급과 수의계약 공고",
        LAND,
        "수의계약 대상 토지의 소재지·용도와 공급 조건을 공개해 계약 신청을 받는 업무이다.",
        [
            "선착순 여부는 해당 공고의 공급 방법으로 확인한다. 수의계약이라는 표기만으로 접수 순서를 정할 수 없다.",
            "토지리턴제, 거치기간, 분할납부 조건 등의 적용은 공고와 필지에 따라 달라진다. 한 공고에 여러 필지가 있으면 필지별 공급목록을 대조한다.",
        ],
        "rule_310 rule_325",
        "work_land_supply_strategy",
    )
    case(
        "land",
        "용지 공급공고와 대상 필지 확인",
        LAND,
        "공급 대상 지구의 용도별 필지와 공급 조건을 공고하고 필지별 소재지와 적용 범위를 구분하는 업무이다.",
        [
            "상업·업무·산업시설용지 등 공고의 공급 용도를 확인한다. 한 지구가 여러 시·군에 걸치면 실제 대상 필지의 소재지에 따라 공급 범위가 달라진다.",
            "입찰, 재공급, 임대 등은 개별 공고의 조건을 따른다. 대토, 생활대책, 협의양도인 대상 용지는 공고별 신청 대상과 자격을 별도로 확인한다.",
        ],
        "rule_310 rule_325",
        "work_land_supply_strategy",
    )
    case(
        "broker",
        "중개알선 대상 토지와 알선장려금 공지",
        LAND,
        "지역본부가 중개알선 대상으로 지정한 토지와 알선장려금 시행 내용을 안내하는 업무이다.",
        [
            "충북지역본부 사례는 대상 토지 목록이 변경되면서 별도 정정공고가 게시되었다.",
            "알선장려금 시행 안내와 실제 매각공고를 구별한다. 알선 대상은 변경 공고에 딸린 목록을 기준으로 대조한다.",
        ],
        "work_land_supply_strategy",
    )
    case(
        "happy",
        "신혼희망타운 행복주택 모집 사례",
        RENT,
        "",
        [
            "신혼희망타운에서 행복주택을 모집하는 경우 공공분양 공고와 구분한다. 최초·추가·예비입주자 모집은 회차마다 모집 대상이 다르다."
        ],
        attach="work_happy_housing_recruitment",
    )
    case(
        "integrated",
        "통합공공임대 공급 사례",
        RENT,
        "",
        [
            "일자리연계형 지원주택이나 일반형 등 모집 대상은 단지별 공고에서 확인한다. 공고별로 추가 모집 여부와 접수 기간이 다르다."
        ],
        attach="work_integrated_rental",
    )
    return result


def operations():
    records = []

    def org_ref(loc):
        return dict(
            file=ORG,
            locator="별표 6 " + loc,
            citation="한국토지주택공사, 「직제규정 시행세칙」 제286호, 2026년 12월 18일 시행. LH 홈페이지 › 규정·시행세칙, 게시물 735722 첨부 1, 별표 6 "
            + loc
            + ".",
        )

    def add(name, group, loc, intro, sections, related="", parent="", **fields):
        records.append(
            dict(
                title=name,
                group=group,
                intro=intro,
                sections=sections,
                related=related.split(),
                parent=parent,
                **org_ref(loc),
                **fields,
            )
        )

    add(
        "현물보상 지위승계 특약 확인",
        "국토·도시/지역개발과 도시정비",
        "도시정비기획팀 제13호, 지역본부 보상팀 제16호와 도심정비 사업분장, PDF 110·213·284쪽",
        "도심 공공주택 복합사업지구의 거래에서 현물보상 지위를 승계하는 특약이 있는지 확인하고 신청인에게 결과를 회신하는 업무이다.",
        {
            "확인 대상": [
                "해당 토지 등의 지구 편입 여부와 양도인의 소유 사실, 양수인 또는 양수예정인의 신청 여부를 대조한다.",
                "지구별 승계기간과 거래 횟수·형태, 소유자 수의 변화, 동일 세대원의 지구 내 보유 여부와 계약서 특약을 검토한다. 주택·토지·비주거 건축물의 보상요건은 구분한다.",
            ],
            "서류 보완과 회신": [
                "안내문의 접수 창구가 적격 여부를 검토해 LH에 전달한다. 보완 요청이 있으면 안내문상 요청일로부터 15일 이내에 보완하며, 미보완 등으로 확인이 중단되면 서류를 갖춰 재접수한다.",
                "LH가 최종 검토한 뒤 확인·확인불가·승계불가 중 해당 결과를 신청서에 적힌 회신 주소로 등기 발송한다.",
                "특약확인서는 지위승계 가능 여부에 대한 회신이다. 실제 현물보상 여부는 지구별 현물보상기준 및 신청공고에 따른 추가 심사를 거쳐 결정된다.",
            ],
        },
        "data_lh_renewal_special_agreement_guide term_urban_public_housing_complex law_public_housing compensation",
        "work_downtown_complex",
        extra=[
            dict(
                file="sources/lh-public/business-expansion/lh-urban-renewal-eligibility-732571.pdf",
                locator="특약 확인 및 업무절차, PDF 3~4쪽",
                citation="한국토지주택공사, 「도심 공공주택 복합사업 지위승계 특약의 확인 신청 가이드 라인」, LH 홈페이지 사업 공지 게시물 732571, 첨부 1, 제2절 특약 확인 및 업무절차, PDF 3~4쪽.",
            )
        ],
        chart='flowchart TD\nA["확인 신청"] --> B["제출서류 검토"]\nB -->|미비| C["보완 요청"]\nC -->|보완| B\nB -->|검토 결과 통보| D["LH 최종 심사"]\nD --> E["특약확인서 등기 회신"]',
    )
    add(
        "공급토지 명의변경과 토지사용승낙",
        LAND,
        "제12절 지역본부 토지판매팀 제2호, 제15절 세종특별본부 판매팀 제2호, PDF 213·276쪽",
        "토지 매매계약 이후 계약상 권리·의무를 승계하거나 공급토지의 사용을 승낙하는 업무이다.",
        {
            "계약 이후의 구분": [
                "명의변경은 계약상 권리·의무 승계에 관한 사무이다. 토지사용승낙과 면적정산·소유권이전은 분장표에서 별도 항목이다.",
                "지역본부 토지판매팀은 매매계약 체결·해약, 매매대금 수납과 수납 후 관리, 중도금대출 관련 업무도 맡는다.",
            ],
            "담당 범위": [
                "지역본부의 공급 업무에는 도시재생사업과 주택단지 내 용지가 포함된다. 세종특별본부에서는 판매팀의 용지공급 업무에 명의변경과 사용승낙이 모두 기재되어 있다."
            ],
        },
        "rule_310 rule_325",
        "work_land_supply_strategy",
    )
    add(
        "임대주택 부금 수납·반환과 체납 관리",
        CONTRACT,
        "제1절 건설임대 운영, 제14절 주거복지지사 제1·2호, PDF 34·268~269쪽",
        "임대보증금과 임대료 등 임차인별 부금을 수납·정산하고 반환할 금액과 미납 채권을 관리하는 업무이다.",
        {
            "수납과 정산": [
                "본사의 건설임대 부금 업무는 조정·수납 계획과 실적 관리를 포함한다. 주거복지지사의 운영 업무에는 임대보증금·임대료·할부금 등의 수납과 정산, 반환이 포함된다.",
                "매입임대에서는 공과금과 주거급여 등도 부금 조정·수납·정산·반환 대상에 포함된다.",
            ],
            "채권과 분양전환": [
                "임대보증금 압류 등 채권관리, 체납 징수 독려와 명도소송은 분장상 구별되는 사무이다.",
                "분양전환 시에는 분양대금과 불법거주배상금의 수납·정산, 분할납부 세대의 할부원금·이자 수납을 구별한다.",
            ],
        },
        "work_rental_conversion work_welfare_financial",
    )
    add(
        "공공지원건축물 임대공급과 시설 운영",
        SHOP,
        "제12절 지역본부 임대공급운영팀 제8호 및 주택관리팀 제7호, PDF 249·256쪽",
        "공공지원건축물의 임대공급·운영과 입점에 필요한 시설관리 체계를 담당하는 업무이다.",
        {
            "임대공급과 사용료": [
                "지역본부 임대공급운영팀의 분장에는 관할 지역 공공지원건축물의 임대공급과 임대운영, 시설사용료 수납 및 시설관리가 포함된다."
            ],
            "관리 체계": [
                "주택관리팀은 소유권 보존등기, 위탁관리업체 선정과 관리소 개소, 입점 시행 및 건축물관리를 맡는다. 건물의 위탁관리와 사용료 수납의 담당 범위를 구분해 확인할 수 있다."
            ],
        },
    )
    add(
        "임대주택 특별수선충당금 적립과 인계",
        CONTRACT,
        "제12절 지역본부 임대자산관리팀 제3~5호, PDF 256~257쪽",
        "임대주택 등에서 특별수선충당금을 적립하고 인계하는 임대자산 관리 업무이다.",
        {
            "적용 범위": ["지역본부 임대자산관리팀의 업무분장에는 혼합단지와 도시정비매입 등이 포함된다."],
            "수선계획과 공사 집행": [
                "장기수선계획 수립·시행, 수선공사 설계·견적·발주와 인허가·검사, 충당금 적립·인계는 각각 별도의 업무로 구분된다."
            ],
        },
        "work_rental_longterm_repair work_rental_conversion",
    )
    add(
        "건설자재 품질시험과 시험비 기준 수립",
        "건설·안전/품질과 현장 안전",
        "제10절 토지주택연구원 LH품질시험인정센터 제2~7호, PDF 205쪽",
        "건설자재의 품질시험을 수행하고 시험비 산정과 기준 수립을 담당하는 업무이다.",
        {
            "시험과 기관 운영": [
                "LH품질시험인정센터는 자재 품질시험과 품질시험계획 관련 업무를 담당한다. 품질검사 분야의 건설엔지니어링기관과 층간소음·실내공기질 분야 KOLAS 공인시험기관 운영도 분장에 포함된다."
            ],
            "시험비와 현장 지원": [
                "품질시험비 산정과 기준 수립을 담당한다. 현장품질시험 교육 및 품질시험 지도·점검은 현장의 시험 이행을 지원하는 업무이다."
            ],
        },
        "work_cm_quality_plan work_ready_mix_sampling",
        org="org_0035442",
    )
    add(
        "집단에너지시설 운영과 열공급",
        "국토·도시/기반시설과 환경",
        "제12절 지역본부 에너지사업단 제1~4호, PDF 258~259쪽",
        "집단에너지시설을 운영·유지보수하고 냉난방 에너지 공급에 필요한 열배관공사와 사업관리를 수행하는 업무이다.",
        {
            "시설 운영": [
                "지역본부 에너지사업단은 열배관공사와 유지보수, 시설 관련 공사·용역 발주 및 기술지원을 맡는다."
            ],
            "사업관리": [
                "투자·예산계획 수립과 인허가·관계기관 협의, 사업 손익관리와 시설 매각 지원이 포함된다.",
                "온실가스 목표관리·탄소배출권 관련 사무와 사업단의 산업안전보건교육, 수급사 협의체 운영, 위험성평가는 분장상 구분된다.",
            ],
        },
    )
    changes = json.loads((ROOT / FILE).read_text(encoding="utf-8"))[1]["dsList"]
    affected = [
        x
        for x in changes
        if x["PAN_ID"] in ("2015122300021229", "2015122300021233", "BN-0008251", "BN-0008282")
    ]
    assert len(affected) == 4
    where = ", ".join("목록 " + x["RNUM"] + "번(" + x["PAN_ID"] + ")" for x in affected)
    records.append(
        dict(
            title="공급공고 정정·취소·중단 이력 확인",
            group="주택·주거복지/공공주택 기획·공급",
            intro="공급·모집 공고에 후속 공지가 게시되었을 때 최초 공고의 대상과 바뀐 내용을 구분하여 같은 모집 회차의 이력을 확인하는 업무이다.",
            sections={
                "공고의 식별": [
                    "공고번호와 게시일을 먼저 대조한다. 원공고와 정정공고에는 각각의 번호가 부여되므로 지구명 외에 블록, 공급 대상, 회차와 공고에 표시된 원공고일을 함께 본다.",
                    "정정·취소·중단은 서로 다른 공지이다. 공고 목록의 마감일과 게시 당시의 상태는 이후의 공급 완료 여부를 알려 주지 않는다.",
                ],
                "충주 국민임대 모집 정정": [
                    "[원공고](doc:notice_2015122300021229)와 [정정공고](doc:notice_2015122300021233)는 [같은 모집 과업](doc:task_2015122300021229)에 포함된다. 정정공고 제목에는 최초 공고일인 2026년 12월 18일이 기재되어 있다."
                ],
                "수원당수 도시지원시설용지 공급 취소": [
                    "[공급공고](doc:notice_bn-0008251) 뒤에 [취소공고](doc:notice_bn-0008282)가 게시됐다. [해당 용지의 공고 이력](doc:task_bn-0008251)에는 두 기록이 함께 남아 있다."
                ],
            },
            chart='flowchart TD\nA["지구·블록·회차 대조"] --> B{"후속 공지 구분"}\nB -->|정정| C["수정 항목과 일정 대조"]\nB -->|취소| D["취소 대상 확인"]\nB -->|중단| E["중단 범위와 후속 공지 확인"]',
            file=FILE,
            locator=where,
            citation="한국토지주택공사, 「분양임대공고문 조회 서비스」, 공공데이터포털 15058530. 2026년 10월 24일~12월 24일 응답, "
            + where
            + ".",
            related=["work_housing_sales_policy", "work_land_supply_strategy"],
        )
    )
    return records


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    data = examples() + operations()
    OUT.write_text("".join(json.dumps(v, ensure_ascii=False) + "\n" for v in data), encoding="utf-8")
    print(len(data))
