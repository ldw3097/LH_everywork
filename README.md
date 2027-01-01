# LH 지식백과

LH의 조직, 업무, 사업, 규정, 자료를 트리와 위키에서 찾아보고 문서별로 편집 이력을 비교할 수 있습니다.

## 바로 실행하기

[**LH 지식백과 열기**](https://ldw3097.github.io/LH_everywork/)

브라우저에서 바로 검색하고 문서를 읽을 수 있습니다. 편집내역은 연결한 로컬 폴더에 저장되며 웹사이트에 자동으로 반영되지 않습니다.

## 오프라인 실행 및 시연

1. [최신 릴리스](https://github.com/ldw3097/LH_everywork/releases/latest)에서 배포용 또는 시연용 ZIP을 내려받습니다.
2. 새 폴더에 압축을 풀고 `LH-업무백과.html`을 브라우저로 엽니다.
3. 편집 이력을 보려면 **버전 → 폴더 선택**에서 함께 푼 `편집내역` 폴더를 연결합니다. 기존 폴더가 연결돼 있다면 **편집내역 폴더 변경**을 누릅니다.

| 파일 | 용도 |
| --- | --- |
| `LH-knowledge.zip` | 빈 편집내역 폴더가 포함된 배포용입니다. |
| `LH-knowledge-demo.zip` | 시연용 편집내역 3개로 문서 12건의 편집 19건을 비교할 수 있습니다. |
| `LH-everywork-win-x64.zip` | [Windows 서버 운영용](deploy/windows/README.md)입니다. 관리자용 DB를 포함합니다. |

## 개발 및 검증

문서 원본은 [design/문서](design/문서), 화면 코드는 [web](web), 서버와 WebAssembly 코드는 [crates](crates)에 있습니다. [문서 스키마](design/문서-스키마.md)에서 문서 형식과 연결 규칙을 확인할 수 있습니다.

서버용 ZIP에서 `data/everywork.db`를 꺼내 `data-server/everywork.db`로 저장하면 해당 자료판으로 오프라인 HTML을 만들 수 있습니다. Python, Rust, zstd와 wasm-bindgen CLI 0.2.131이 필요합니다.

```sh
rustup target add wasm32-unknown-unknown
cargo fetch --locked
python3 tools/build_offline.py
python3 tests/offline/release.py
```

마크다운에서 DB를 다시 생성할 때는 근거 대조를 위해 `sources/lh-public`의 별도 수집 원본도 필요합니다. 이 폴더에는 출처 목록과 설명만 올렸습니다. 개인 편집내역과 편집 DB는 제외했습니다.
