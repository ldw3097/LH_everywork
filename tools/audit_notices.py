"""Audit the downloaded LH notice register against Markdown and its links."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re

from build_preview_data import ROOT, read_front_matter

SOURCE = ROOT / "sources/lh-public/complex-notice-2026-12-24/lh-lease-notices-20261224.json"
DOCUMENTS = ROOT / "design/문서"
CHANGE = re.compile(r"^\[\s*(?:\d+차\s*)?(정정|취소|중단)\s*공고\s*\]")


def normalize(text):
    return " ".join(text.split())


def load_documents():
    documents = {}
    for path in sorted(DOCUMENTS.glob("*/*.md")):
        metadata, body = read_front_matter(path)
        doc_id = metadata["id"]
        if doc_id in documents:
            raise ValueError(f"중복 문서 ID {doc_id}")
        documents[doc_id] = metadata, "\n".join(body)
    return documents


def check_row(row, documents):
    original_id = row["PAN_ID"]
    notice_id = "notice_" + original_id.lower()
    citation = "공고등록-" + notice_id
    match = CHANGE.match(normalize(row["PAN_NM"]))
    kind = match[1] if match else "공고"
    errors = []
    target = ""
    scope = ""

    if notice_id not in documents:
        return kind, target, scope, ["자료 문서 없음"]

    notice, body = documents[notice_id]
    if normalize(notice["title"]) != normalize(row["PAN_NM"]):
        errors.append("공고 제목 불일치")
    for label, key in [
        ("공고 ID", "PAN_ID"),
        (("공고 유형", "API 상위 분류"), "UPP_AIS_TP_NM"),
        ("세부 유형", "AIS_TP_CD_NM"),
        ("공급 지역", "CNP_CD_NM"),
        ("게시일", "PAN_NT_ST_DT"),
        ("마감일(API 표기)", "CLSG_DT"),
        ("조회 시점 공고 상태", "PAN_SS"),
    ]:
        labels = (label,) if isinstance(label, str) else label
        if row.get(key) and not any(f"- {name} {row[key]} [^{citation}]" in body for name in labels):
            errors.append(f"{labels[0]} 불일치")
    expected_location = f"응답 공고 ID {original_id}, 목록 {row['RNUM']}번"
    if notice.get("evidence", {}).get(citation, {}).get("locator") != expected_location:
        errors.append("원본 응답 번호 불일치")

    all_links = notice.get("record_links", [])
    if len(all_links) != 1:
        return kind, target, scope, errors + ["공고 관계 개수 오류"]

    link = all_links[0]
    target = link["target"]
    if link["kind"] != kind or link["ref"] != citation:
        errors.append("공고 구분이나 출처 관계 불일치")
    if target not in documents:
        return kind, target, scope, errors + ["연결 대상 없음"]

    target_metadata, target_body = documents[target]
    if target_metadata["type"] != "사업":
        errors.append("연결 대상이 사업 문서가 아님")
    if target_metadata.get("project_role") == "과업":
        if f"(doc:{notice_id})" not in target_body:
            errors.append("과업의 공고 이력 본문 링크 없음")
        if citation not in target_metadata.get("evidence", {}):
            errors.append("과업의 공고 이력 원본 위치 없음")
        if kind == "공고" and target.startswith("task_") and target[5:] != original_id.lower():
            errors.append("원공고와 과업 ID 불일치")
    else:
        scope = "연결 대상 수준"
    return kind, target, scope, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write a TSV with one row per original notice")
    args = parser.parse_args()
    rows = json.loads(SOURCE.read_text(encoding="utf-8"))[1]["dsList"]
    documents = load_documents()
    source_ids = {"notice_" + row["PAN_ID"].lower() for row in rows}
    if len(source_ids) != len(rows):
        raise ValueError("원본에 중복 공고 ID가 있다.")
    if source_ids != {doc_id for doc_id in documents if doc_id.startswith("notice_")}:
        raise ValueError("등록 공고 ID 목록과 원본 공고 ID 목록이 다르다.")

    audit = []
    counts = Counter()
    for row in rows:
        kind, target, scope, errors = check_row(row, documents)
        status = "검토" if errors else "일치"
        counts[(kind, status)] += 1
        audit.append([row["PAN_ID"], row["RNUM"], row["PAN_NM"], kind, target, scope,
                      status, " · ".join(errors), row["DTL_URL"]])
    if args.output:
        with args.output.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(["공고 ID", "원본 목록 번호", "원본 공고 제목", "관계", "연결 문서 ID",
                             "연결 세분 수준", "구조 대조", "확인 필요", "공식 상세 URL"])
            writer.writerows(audit)
    print(f"{len(audit)}건 대조: {dict(counts)}")
    for notice_id, _, _, _, _, _, status, errors, _ in audit:
        if status == "검토":
            print(f"{notice_id} {errors}")
    return int(any(status == "검토" for _, status in counts))


if __name__ == "__main__":
    raise SystemExit(main())
