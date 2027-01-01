# LH 자료 파싱

다운로드한 자료를 명령줄에서 Markdown으로 추출한다. 결과 폴더의 `documents`에 문서별 Markdown이 저장되고, `index.jsonl`에는 원본 경로와 출처 URL, 범위, SHA-256, 처리 상태 및 결과 경로가 기록된다. 결과 파일명은 제목과 입력 경로에서 만든 식별자로 구성된다.

## 설치

Python 3.11 이상에서 저장소 루트 기준으로 실행한다.

```sh
python -m pip install -r tools/requirements-parser.txt
```

폐쇄망에서는 실행 환경과 같은 운영체제·Python 버전의 wheel을 반입한 뒤 `python -m pip install --no-index --find-links <wheel-폴더> -r tools/requirements-parser.txt`로 설치할 수 있다. 스캔 PDF도 처리하려면 로컬 Tesseract 실행 파일을 `PATH`에 두고 한국어 `kor`와 영어 `eng` 언어 데이터를 설치한다. `tesseract --list-langs`로 언어를 확인할 수 있다.

## 실행

새 파일 또는 폴더를 지정한다. 여러 입력을 한 번에 지정할 수 있다.

```sh
python tools/parse_lh.py "sources/lh-public/work-plans" --output "parsed/work-plans"
```

폴더 안의 `sources.tsv`에서 원본 경로와 URL을 찾아 색인에 연결한다. 파일을 직접 지정할 때는 같은 폴더의 `sources.tsv`를 사용하거나 `--sources`로 출처표를 지정한다. 출처표 경로는 출처표가 있는 폴더를 기준으로 해석한다. 지원하는 파일 열은 `path`, `file`, `파일`, `결과 파일`이다.

현행 사규는 범위가 확인된 사용 목록을 지정한다. PDF 쪽 번호와 한글 본문 섹션 번호는 모두 원본 기준으로 1부터 센다. 사용 목록의 시행일이나 사용 종료일은 색인에 보존된다. 현행 여부는 사용 목록 검토 시점에 판단한다.

```sh
python tools/parse_lh.py --manifest "sources/lh-public/rules/현행검사/현행-사용목록.tsv" --output "parsed/current-rules"
```

지원 형식은 PDF, HWP 5, HWPX, HTML, XLSX, XLSM, DOCX, CSV, TSV, TXT, Markdown, JSON, XML이다. ZIP은 그 안의 지원 문서를 읽고 건너뛴 파일명을 색인에 기록한다. ZIP 안에서 파싱할 문서의 압축 해제 크기 합계 상한은 512 MiB다.

PDF는 기본값인 `--ocr auto`에서 텍스트 레이어를 읽고 필요한 페이지에 OCR을 실행한다. 스캔 상태에 따라 인식 오류가 생길 수 있다. `--ocr never`로 OCR 호출을 끄거나 `--ocr always`로 모든 선택 페이지를 OCR할 수 있다. 기본 동시 처리 수는 1이며 `--jobs 3`처럼 조정한다.

한글 문서는 본문 섹션의 문단과 표를 읽고, 일부 병합·중첩 표에는 HTML 표 태그를 쓴다. PDF 표의 셀 구조, 삽입 이미지·개체, 인쇄 레이아웃은 재현 범위 밖이다. 텍스트가 없는 HTML 화면에서 웹 스크립트가 뒤늦게 불러오는 데이터는 같은 출처의 저장된 HTML이나 API 응답 파일을 입력으로 사용한다.

파일별 상태는 `ok`(완료), `partial`(일부 페이지나 첨부 추출 실패), `error`(문서 파싱 실패), `skipped`(미지원 형식)이다. 부분 추출이나 실패가 있거나 처리된 문서가 없으면 종료 코드는 1이다. 입력 경로나 범위 지정이 잘못되면 2다. 출력을 다시 사용할 때는 최신 `index.jsonl`에 표시된 결과 경로를 기준으로 읽는다.
