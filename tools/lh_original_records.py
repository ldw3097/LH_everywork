"""Download and validate LH's public annual original-record indexes."""

from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from http.client import HTTPException
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from time import sleep
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "sources/lh-public/open-records-20261226/original"
PAGE = "https://www.lh.or.kr/user/orginlInfo/list.do?mid=a10104020000"
DOWNLOAD = "https://www.lh.or.kr/user/orginlInfo/orginlInfofileDown"
YEARS = (2024, 2025, 2026)
XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
XLSX_MAGIC = b"PK\x03\x04"
REQUIRED_FIELDS = (
    "생산일",
    "생산일자",
    "생성번호",
    "문서번호",
    "원문공개여부",
    "원문여부",
    "문서제목",
)


def parameters(year):
    return {"data01": str(year), "data02": "1", "data04": "전체"}


def download(year, folder):
    request = Request(
        DOWNLOAD,
        data=urlencode(parameters(year)).encode("ascii"),
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": PAGE,
            "Origin": "https://www.lh.or.kr",
            "Accept-Encoding": "identity",
            "Accept": "*/*",
        },
    )
    draft = folder / f"{year}.download"
    failures = []
    for attempt in range(3):
        try:
            with urlopen(request, timeout=8) as response:
                if (
                    response.status != 200
                    or urlsplit(response.url).hostname != "www.lh.or.kr"
                ):
                    raise ValueError(f"공개 다운로드 응답 오류 {response.status}")
                result = {
                    "response_url": response.url,
                    "response_status": response.status,
                    "content_type": response.headers.get("Content-Type"),
                    "server_filename": unquote(response.headers.get_filename() or ""),
                    "server_date": response.headers.get("Date"),
                    "downloaded_at": datetime.now(
                        timezone(timedelta(hours=9))
                    ).isoformat(timespec="seconds"),
                }
                declared = response.headers.get("Content-Length")
                with draft.open("wb") as handle:
                    while block := response.read(256 * 1024):
                        handle.write(block)
                result["content_length"] = (
                    int(declared) if declared is not None else None
                )
                if declared is not None and draft.stat().st_size != int(declared):
                    raise ValueError("Content-Length와 실제 파일 크기가 다름")
            data = inspect_workbook(draft, year)
            return draft, result | data
        except (OSError, ValueError, HTTPException, BadZipFile) as exc:
            failures.append(str(exc))
            draft.unlink(missing_ok=True)
            if attempt < 2:
                sleep(attempt + 1)
    raise RuntimeError(f"{year}년 원문정보목록 3회 시도 실패: {' / '.join(failures)}")


def workbook_rows(path, suffix):
    if suffix == "xls":
        import xlrd

        try:
            document = xlrd.open_workbook(path, on_demand=True)
        except xlrd.XLRDError as exc:
            raise ValueError("XLS 원본의 구조 오류") from exc
        try:
            for sheet in document.sheets():
                yield (
                    sheet.name,
                    (sheet.row_values(index) for index in range(sheet.nrows)),
                )
        finally:
            document.release_resources()
        return

    from openpyxl import load_workbook

    with path.open("rb") as stream:
        document = load_workbook(stream, read_only=True, data_only=True)
        try:
            for sheet in document.worksheets:
                yield sheet.title, sheet.iter_rows(values_only=True)
        finally:
            document.close()


def field_text(raw):
    if raw is None:
        return ""
    if isinstance(raw, float) and raw.is_integer():
        return str(int(raw))
    return str(raw).strip()


def parse_date(raw):
    if isinstance(raw, (datetime, date)):
        return raw.date() if isinstance(raw, datetime) else raw
    value = field_text(raw)
    if len(value) in (8, 14) and value.isdecimal():
        return datetime.strptime(value[:8], "%Y%m%d").date()
    return date.fromisoformat(value[:10])


def inspect_workbook(path, year):
    with path.open("rb") as stream:
        signature = stream.read(8)
    if signature == XLS_MAGIC:
        suffix = "xls"
    elif signature.startswith(XLSX_MAGIC):
        suffix = "xlsx"
    else:
        raise ValueError(f"{year}년 응답의 엑셀 파일 헤더가 올바르지 않음")

    sheets = []
    dates = []
    statuses = Counter()
    originals = Counter()
    ids = Counter()
    summary = Counter()
    for sheet_name, values in workbook_rows(path, suffix):
        fields = [field_text(value) for value in next(values, ())]
        if (
            not fields
            or not set(REQUIRED_FIELDS).issubset(fields)
            or len(fields) != len(set(fields))
        ):
            raise ValueError(f"{year}년 {sheet_name}의 필수 열 구조 오류")
        records = 0
        for values_row in values:
            row = dict(zip(fields, values_row))
            if not any(value is not None and value != "" for value in values_row):
                continue
            produced = parse_date(row.get("생산일"))
            if produced.year != year:
                raise ValueError(
                    f"{year}년 {sheet_name}에 해당 연도 밖의 생산일 포함: {produced}"
                )
            key = field_text(row.get("생성번호"))
            if key:
                ids[key] += 1
            else:
                summary["missing_creation_id"] += 1
            dept = field_text(row.get("생산부서"))
            if dept == "한국토지주택공사":
                summary["producer_department_marked_as_lh"] += 1
            elif not dept:
                summary["missing_producer_department"] += 1
            dates.append(produced)
            statuses[field_text(row.get("원문공개여부")) or "(공란)"] += 1
            originals[field_text(row.get("원문여부")) or "(공란)"] += 1
            records += 1
        sheets.append({"name": sheet_name, "row_count": records, "columns": fields})
    if not dates:
        raise ValueError(f"{year}년 원문정보목록이 비어 있음")
    return {
        "year": year,
        "saved_filename": f"original_{year}.{suffix}",
        "size_bytes": path.stat().st_size,
        "sha256": checksum(path),
        "production_date_from": min(dates).isoformat(),
        "production_date_to": max(dates).isoformat(),
        "row_count": len(dates),
        "disclosure_status_counts": dict(sorted(statuses.items())),
        "original_available_counts": dict(sorted(originals.items())),
        "duplicate_creation_ids": sum(count - 1 for count in ids.values()),
        "missing_creation_ids": summary["missing_creation_id"],
        "producer_department_marked_as_lh": summary["producer_department_marked_as_lh"],
        "missing_producer_departments": summary["missing_producer_department"],
        "sheets": sheets,
    }


def checksum(path):
    with path.open("rb") as stream:
        digest = sha256()
        while block := stream.read(256 * 1024):
            digest.update(block)
        return digest.hexdigest()


def verify(directory):
    manifest = json.loads((directory / "sources.json").read_text(encoding="utf-8"))
    sources = manifest["sources"]
    covered = [record["year"] for record in sources]
    if covered != sorted(set(covered)) or set(covered) - set(YEARS):
        raise ValueError("목록의 연도 범위 오류")
    missing = sorted(set(YEARS) - set(covered))
    if manifest["missing_years"] != missing:
        raise ValueError("목록의 미확보 연도가 실제 원본과 일치하지 않음")
    for record in sources:
        if record["request"] != {
            "method": "POST",
            "url": DOWNLOAD,
            "parameters": parameters(record["year"]),
        }:
            raise ValueError(f"{record['year']}년 출처 오류")
        path = directory / record["saved_filename"]
        observed = inspect_workbook(path, record["year"])
        if any(record[key] != value for key, value in observed.items()):
            raise ValueError(f"{path.name}의 검증 결과와 출처 파일이 일치하지 않음")
        if (
            record["content_length"] is not None
            and record["content_length"] != observed["size_bytes"]
        ):
            raise ValueError(
                f"{path.name}의 서버 용량과 실제 파일 용량이 일치하지 않음"
            )
        print(
            record["saved_filename"],
            record["row_count"],
            record["production_date_from"],
            record["production_date_to"],
            record["disclosure_status_counts"],
            record["size_bytes"],
        )
    if missing:
        print("미확보:", ", ".join(map(str, missing)))
    return sources


def write_manifest(stage, directory, sources, failures):
    covered = {record["year"] for record in sources}
    manifest = {
        "publisher": "한국토지주택공사",
        "collection": "원문정보목록",
        "official_page": PAGE,
        "coverage_note": "수록기간은 원본의 생산일 최솟값·최댓값이다. 원문여부는 목록에 기록된 상태이다.",
        "missing_years": sorted(set(YEARS) - covered),
        "failed_downloads": failures,
        "sources": sorted(sources, key=lambda record: record["year"]),
    }
    draft = stage / "sources.json"
    draft.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    draft.replace(directory / "sources.json")


def save_original(directory, draft, data):
    saved = directory / data["saved_filename"]
    if saved.exists() and checksum(saved) != data["sha256"]:
        raise ValueError(f"{saved}에 같은 이름의 다른 파일이 존재함")
    draft.replace(saved)
    return data | {
        "request": {
            "method": "POST",
            "url": DOWNLOAD,
            "parameters": parameters(data["year"]),
        }
    }


def seed_2024(directory, sample):
    directory.mkdir(parents=True, exist_ok=True)
    sources = verify(directory) if (directory / "sources.json").exists() else []
    if any(record["year"] == 2024 for record in sources):
        return
    data = inspect_workbook(sample, 2024)
    if data["size_bytes"] != 1474048 or data["row_count"] != 4019:
        raise ValueError("2024년 이전 공식 응답의 용량 또는 행 수와 일치하지 않음")
    data.update(
        {
            "response_url": DOWNLOAD,
            "response_status": 200,
            "content_type": "application/msexcel;charset=UTF-8",
            "content_length": 1474048,
            "server_filename": "2024년.xls",
            "retained_previous_download": True,
            "previous_file_mtime": datetime.fromtimestamp(
                sample.stat().st_mtime, timezone(timedelta(hours=9))
            ).isoformat(timespec="seconds"),
        }
    )
    with TemporaryDirectory(dir=directory) as temporary:
        stage = Path(temporary)
        draft = stage / data["saved_filename"]
        copyfile(sample, draft)
        sources.append(save_original(directory, draft, data))
        write_manifest(stage, directory, sources, {})
    verify(directory)


def acquire(directory):
    directory.mkdir(parents=True, exist_ok=True)
    sources = verify(directory) if (directory / "sources.json").exists() else []
    missing = sorted(set(YEARS) - {record["year"] for record in sources})
    if not missing:
        return
    failures = {}
    with TemporaryDirectory(dir=directory) as temporary:
        stage = Path(temporary)
        with ThreadPoolExecutor(max_workers=len(missing)) as workers:
            jobs = {workers.submit(download, year, stage): year for year in missing}
            for job in as_completed(jobs):
                try:
                    draft, data = job.result()
                    sources.append(save_original(directory, draft, data))
                except (OSError, ValueError, RuntimeError) as exc:
                    failures[str(jobs[job])] = str(exc)
        write_manifest(stage, directory, sources, failures)
    verify(directory)
    if failures:
        for year, error in sorted(failures.items()):
            print(year, error)
        raise SystemExit(1)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument(
        "--verify",
        action="store_true",
        help="verify saved originals against sources.json offline",
    )
    parser.add_argument(
        "--seed-2024",
        type=Path,
        help="retain the complete previous LH download for 2024",
    )
    args = parser.parse_args()
    if args.seed_2024:
        seed_2024(args.out, args.seed_2024)
    elif args.verify:
        verify(args.out)
    else:
        acquire(args.out)


if __name__ == "__main__":
    main()
