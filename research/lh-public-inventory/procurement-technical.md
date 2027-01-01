# 조달·건설기준·품질·직무 공개자료

조사일은 2026년 12월 24일이다. 건수는 확인 시점의 화면 표시다. 첨부 용량은 대표 파일의 표시 또는 응답 헤더를 반올림했다. 목록에 총량이 없으면 표본 크기만 남겼다.

## 발주·입찰·계약

| 자료와 위치 | 관측 규모 | 후속 확보 경로 |
| --- | --- | --- |
| [LH 전자조달 자료실](https://ebid.lh.or.kr/ebid.cm.om.cmd.DataOutListCmd.dev) | 한 화면에 입찰·심사기준, 공사·용역 계약조건, 안전계약 특수조건, 시공평가 기준, 대금 청구 서식 등 여러 문서가 있다. 첨부 크기 합계 미확인. | 화면의 개별 자료 항목을 통해 확보한다. HTML에서는 각 문서가 일반 다운로드 링크로 노출되지 않아, 표본을 클릭해 실제 파일 제공 방식과 문서 개정일을 확인한다. |
| [LH 전자조달 이용안내](https://ebid.lh.or.kr/contants/UsersGuid3.jsp) | 전자입찰·심사·집행 업무 안내 HTML. 첨부 합계 미확인. | 공개 안내 본문 확보. 입찰 참여나 계약 서명에 쓰는 로그인 화면은 대상에서 제외한다. |
| [LH 발주계획](https://ebid.lh.or.kr/ebid.op.op.cmd.OrderPlanListCmd.dev) | 조회 화면 약 4,100건, 413쪽. 전체 이력 기간 미확인. | 연도·월별 조회. 일괄 확보는 공공데이터포털의 [발주계획정보 API](https://www.data.go.kr/data/15159013/openapi.do) 우선. 개발계정 신청 가능 트래픽 1,000. |
| [LH 입찰공고](https://ebid.lh.or.kr/ebid.et.tp.cmd.BidMasterListCmd.dev) · [용역 공고 상세 예시](https://ebid.lh.or.kr/ebid.et.tp.cmd.BidsrvcsDetailListCmd.dev?bidDegree=00&bidNum=2601959) | 기본 공고 화면 약 180건. 진행 중 표시가 포함된 조회 결과이며 전체 이력 건수는 미확인. | 공고번호와 차수별 상세의 본문·첨부를 확인한다. 첨부와 목록 레코드의 용량은 별도 측정이 필요하다. |
| [LH 계약정보공개](https://ebid.lh.or.kr/ebid.ct.ct.cmd.CtrctTotalListCmd.dev) · [개찰 조회](https://ebid.lh.or.kr/ebid.et.sc.cmd.FlflmntScningListCmd.dev) | 웹 조회 화면 계약 약 5,800건, 개찰 목록 약 6.1만 건. 개찰 목록에는 결과가 비공개인 행도 있다. | 날짜·업무구분 조회 또는 공공데이터포털 [계약현황 API](https://www.data.go.kr/data/15159010/openapi.do), [개찰결과 API](https://www.data.go.kr/data/15159014/openapi.do), [예정가격 API](https://www.data.go.kr/data/15159015/openapi.do)를 사용한다. API 전체 응답량은 미확인. |
| [나라장터 입찰공고 API](https://www.data.go.kr/data/15129394/openapi.do) · [조달 개방표준 API](https://www.data.go.kr/data/15058815/openapi.do) | 조회 상한이 입찰공고 API 전체 오퍼레이션 7일, 개방표준 서비스 1일로 안내된다. LH 대상 총량 미확인. | 업무별 오퍼레이션과 수요기관 검색조건을 확인한다. LH가 공공주택 일부 발주·선정·계약의 조달청 이관을 보고하고 있어, 같은 기간을 양쪽에서 비교할 가치가 있다. [LH ESG 보고서 조달 부분](https://www.lh.or.kr/boardDownload.es?bid=ATT&list_no=730813&seq=1#page=85) |

계약현황과 개찰결과의 카탈로그가 공개한 API 기본 주소는 각각 `https://apis.data.go.kr/B552555/OpenContractInfoList`, `https://apis.data.go.kr/B552555/OpenTenderopenList`다. 실제 호출에 쓸 오퍼레이션·키·요청 기간은 상세 문서에서 확인한다. 동일 사업의 공고·정정·개찰·계약을 같은 기록으로 간주해 건수를 합산하지 않는다. [계약현황 기계 판독용 카탈로그](https://www.data.go.kr/catalog/15159010/openapi.json), [개찰결과 기계 판독용 카탈로그](https://www.data.go.kr/catalog/15159014/openapi.json)

## 건설·설계·품질·안전

| 자료와 위치 | 관측 규모 | 후속 확보 경로 |
| --- | --- | --- |
| [국가건설기준센터 LHCS 뷰어](https://www.kcsc.re.kr/standardCode/viewer/LHCS%2010%2010%2000%3A2020-12-23) | 2020년 LH 발표의 개편 당시 544개 코드. 현재 공개 문서 수와 합계는 미확인. [LH 발표 원문](https://www.codil.or.kr/filebank/files/202101/helpdesk/BBS_202101040959504751.pdf?atchFileId=FILE_000000000008881&fileSn=1) | 공종·코드·개정일별로 공개 본문을 확인한다. 뷰어 기본 HTML 응답과 화면에 표시되는 실제 본문은 따로 확인해야 한다. [제출물 관리 본문 예시](https://www.kcsc.re.kr/standardCode/viewer/LHCS%2010%2010%2010%2005%3A2020-12-23) |
| [CODIL 건설공사기준](https://www.codil.or.kr/viewConWrkDtlSch.do?gubun=std&pageIndex=10) · [나라장터 공개 시방서 파일 예시](https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do?bidPbancNo=20241021400&bidPbancOrd=000&fileSeq=23&fileType=&prcmBsneSeCd=07) | CODIL에는 과거 LH 전문시방서가 있다. 나라장터 공고 첨부 시방서 표본 PDF 약 3.8MB, HTTP 응답 헤더 확인. | 공통 기준의 발행판과 특정 입찰에 실제 붙은 시방서를 구분해 확보한다. CODIL에서 서지와 원문 제공 여부를 함께 확인한다. |
| [LH 주택기술품질자료](https://www.lh.or.kr/board.es?bid=0027&mid=a10402030100) | 공동주택 BIM 지침 PDF 약 5.6MB, [BIM 설계도면 작성가이드](https://www.lh.or.kr/board.es?act=view&bid=0027&list_no=721948&mid=a10402030100) PDF 약 227MB, 같은 게시물의 강의 MP4 한 개 약 623MB. 목록에 품질검수 매뉴얼 PDF 약 51MB도 있다. | 우선 게시물 목록과 텍스트가 포함된 문서 첨부를 확인한다. 가이드 게시물에는 승인 없는 배포·사용에 관한 제한이 명시돼 있어 활용 범위를 확인한다. MP4와 도면은 원본 반입량을 따로 검토한다. |
| [LH 단지분야 BIM 적용지침](https://www.lh.or.kr/board.es?act=view&bid=0007&list_no=654856&mid=a10103040000) · [공동주택 BIM 적용지침](https://www.lh.or.kr/board.es?act=view&bid=0007&list_no=720539&mid=a10103030000) | 단지분야 개정안 PDF 약 4.7MB, 부속서 포함 ZIP 약 191MB. 공동주택 지침의 별도 공표 HWPX 약 7.3MB. | 지침 단독 파일을 먼저 확인한다. 여러 사전공표 분류에서 동일 게시물 ID가 열리므로 분류별 페이지를 그대로 합산하면 중복된다. |
| [LH품질시험인정센터](https://pumjil.lh.or.kr/main/main.do) · [센터 사이트맵](https://pumjil.lh.or.kr/main/site/sitemap.do) | 시험안내, 신청서식, 바닥충격음 인정공고, 2026년 품질교육 교재, 시방서 발췌가 공개돼 있다. 전체 건수·용량 미확인. | 공지·기술자료 첨부와 절차 안내 본문 확보. [품질시험계획서 안내](https://pumjil.lh.or.kr/main/contents.do?idx=5903)와 [품질관리지침 PDF 표본](https://pumjil.lh.or.kr/nanum/site/builder/dir/main/img/menu4845/LH%ED%92%88%EC%A7%88%EA%B4%80%EB%A6%AC%EC%A7%80%EC%B9%A8.pdf)은 업무 흐름과 서식의 출처다. |
| LH 재난·안전 리포트 · [전자조달 자료실의 안전계약 특수조건](https://ebid.lh.or.kr/ebid.cm.om.cmd.DataOutListCmd.dev) | [재난·안전 리포트 2025년 4분기 PDF](https://www.lh.or.kr/boardDownload.es?bid=0066&list_no=731023&seq=1#page=4)에서 안전보건 경영방침을 확인했다. 통합 공개 목록과 전체 용량은 미확인. | 직접 PDF 표본을 시작점으로 삼고, ALIO 안전 분야와 LH 사규를 함께 대조한다. |

## 직무·교육·정보화 업무

| 자료와 위치 | 관측 규모 | 후속 확보 경로 |
| --- | --- | --- |
| [LH 직무설명서](https://www.lh.or.kr/menu.es?mid=a10602030000) · [NCS 기반채용 안내](https://www.lh.or.kr/menu.es?mid=a10602020100) | 5·6급 직무별 설명 자료가 직접 링크된다. [채용게시물 표본](https://www.lh.or.kr/board.es?act=view&bid=0035&list_no=654618&mid=a10602040000)의 업무직 NCS 직무기술서 ZIP 약 3.6MB. | 5급 [경영사무](https://www.lh.or.kr/boardDownload.es?bid=ATT&list_no=571702&seq=1)·[토목](https://www.lh.or.kr/boardDownload.es?bid=ATT&list_no=571702&seq=6) 등 공개 직무설명서와 차수별 채용 공고의 직무기술서를 확보한다. 직무 설명과 지원자 대상 절차를 구분해 확인한다. |
| [LH토지주택대학교 교과과정](https://lhu.lh.or.kr/Pages.aspx?id=39) · [LH인재개발원 공개 업무소개](https://www.lh.or.kr/menu.es?mid=a10704010600) | 공개 안내 HTML. LH의 2024 ESG 보고서에 사내 매뉴얼·교재 122건을 e인재개발원에 등재했다는 기록이 있다. 수치와 공개 원문 확보 범위는 별개다. [ESG 보고서 관련 면](https://www.lh.or.kr/boardDownload.es?bid=ATT&list_no=722747&seq=1#page=72) | 과목·교육 분야와 담당 업무를 공개 페이지에서 확인한다. 사내 목록과 원문은 내부 협조 여부를 확인할 별도 후보로 남긴다. |
| [LH 정보화사업 추진현황](https://www.lh.or.kr/menu.es?mid=a10815000000) | 사업명, 내용, 기간, 담당부서가 공개 HTML 표에 있다. 전체 과거 범위·용량 미확인. | 공개 현황표를 확보하고, 필요하면 제목으로 조달 상세를 조회한다. |
