"""Maintain the document additions table when publishing the shared data."""

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import normalize


COLUMNS = (
    "문서 ID", "구분", "문서명", "추가일(KST)", "추가판", "추가 직전판",
    "최초 확인판", "상태", "Markdown 경로", "확인 근거",
)
TABLE_NAME = "문서 추가 이력.tsv"
KST = timezone(timedelta(hours=9))


def load_history(folder: Path) -> dict[str, dict[str, str]]:
    path = folder / TABLE_NAME
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        table = csv.DictReader(stream, delimiter="\t")
        if tuple(table.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path} 문서 추가 이력의 열 구성을 확인한다.")
        history = {}
        for row in table:
            key = row["문서 ID"]
            if not key or key in history or None in row or None in row.values():
                raise ValueError(f"{path} {table.line_num}행의 문서 ID 및 열을 확인한다.")
            history[key] = row
    return history


def register_documents(
    history: dict[str, dict[str, str]], current: dict, previous: dict | None,
    paths: dict[str, Path], folder: Path,
) -> None:
    previous_version = previous["release"]["id"] if previous else ""
    previous_ids = previous["documents"].keys() if previous else ()
    version = current["release"]["id"]
    recorded_at = datetime.now(KST).isoformat(sep=" ", timespec="seconds")
    for document_id, row in history.items():
        row["상태"] = "배포 중" if document_id in current["documents"] else "배포 제외"
        if document_id in current.get("caseRedirects", {}):
            archived = Path("보관/사례별-근거") / Path(row["Markdown 경로"]).name
            if (folder / archived).is_file():
                row["Markdown 경로"] = archived.as_posix()
    for document_id, doc in current["documents"].items():
        if document_id not in history:
            is_addition = previous is not None and document_id not in previous_ids
            history[document_id] = {
                "문서 ID": document_id,
                "추가일(KST)": recorded_at if is_addition else "",
                "추가판": version if is_addition else "",
                "추가 직전판": previous_version if is_addition and previous_version != version else "",
                "최초 확인판": previous_version if document_id in previous_ids else version,
                "확인 근거": "배포본 비교" if is_addition else "기준판에 포함",
            }
        history[document_id].update({
            "구분": doc["type"],
            "문서명": doc["title"],
            "상태": "배포 중",
            "Markdown 경로": normalize("NFC", paths[document_id].relative_to(folder).as_posix()),
        })


def write_history(folder: Path, history: dict[str, dict[str, str]]) -> None:
    table_path = folder / TABLE_NAME
    with NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8-sig", newline="", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            table = csv.DictWriter(stream, COLUMNS, delimiter="\t", lineterminator="\n")
            table.writeheader()
            table.writerows(history.values())
            stream.close()
            temporary.chmod(0o644)
            temporary.replace(table_path)
        finally:
            temporary.unlink(missing_ok=True)

