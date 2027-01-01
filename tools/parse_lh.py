"""Extract local LH documents into Markdown and a provenance index."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from zipfile import ZipFile


PDF = {".pdf"}
HANCOM = {".hwp", ".hwpx"}
OFFICE = {
    ".html", ".htm", ".xlsx", ".xlsm", ".docx", ".csv", ".tsv",
    ".txt", ".md", ".markdown", ".json", ".xml",
}
SUPPORTED = PDF | HANCOM | OFFICE
ZIP_LIMIT = 512 * 1024 * 1024
REPO = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Source:
    path: Path
    title: str
    urls: tuple[str, ...] = ()
    selection: tuple[int, int | None] | None = None
    scope: str | None = None
    revision_date: str | None = None
    effective_date: str | None = None
    rule_number: str | None = None
    effective_through: str | None = None


def read_table(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        delimiter = "," if path.suffix.lower() == ".csv" else "\t"
        reader = csv.DictReader(handle, delimiter=delimiter)
        if not reader.fieldnames:
            raise ValueError(f"빈 출처표: {path}")
        return list(reader)


def source_urls(row: dict[str, str]) -> tuple[str, ...]:
    columns = (
        "원본 URL", "원본 출처 URL", "출처 URL", "download_url", "url",
        "source_url", "LH 게시물", "ALIO 확인", "공개 게시물 URL", "게시물 URL",
        "source_page_url", "출처 게시물·목록 URL", "ALIO 확인 URL",
    )
    urls = [row.get(column, "") for column in columns]
    return tuple(dict.fromkeys(url for url in urls if url.startswith(("https://", "http://"))))


def manifest_sources(path: Path) -> list[Source]:
    rows = read_table(path)
    if not rows or not {"원본 파일", "규정명", "사용 범위"} <= rows[0].keys():
        raise ValueError(f"현행 사용 목록의 필수 열 확인: {path}")
    sources = []
    for line, row in enumerate(rows, 2):
        filename, title, scope = (row[key].strip() for key in ("원본 파일", "규정명", "사용 범위"))
        if not filename or not title:
            raise ValueError(f"{path}:{line}: 빈 원본 파일 또는 규정명")
        source = (path.parent / filename).resolve()
        pdf = re.fullmatch(r"PDF\s+(\d+)\s*[~-]\s*(\d+)\s*쪽", scope)
        section = re.fullmatch(r"한글 본문 섹션 (\d+)부터 끝까지(?: \(1부터 셈\))?", scope)
        selection = None
        if pdf and source.suffix.lower() in PDF:
            selection = (int(pdf[1]), int(pdf[2]))
        elif section and source.suffix.lower() in HANCOM:
            selection = (int(section[1]), None)
        elif not (scope == "한글 본문 전체" and source.suffix.lower() in HANCOM):
            raise ValueError(f"{path}:{line}: 지원하지 않는 전문 범위 {scope!r}")
        if selection and (selection[0] < 1 or (selection[1] is not None and selection[1] < selection[0])):
            raise ValueError(f"{path}:{line}: 잘못된 전문 범위 {scope!r}")
        sources.append(Source(
            source, title, source_urls(row), selection, scope,
            row.get("제·개정일"), row.get("시행일"), row.get("번호"), row.get("현재 판 사용 종료일"),
        ))
    return list(dict.fromkeys(sources))


def directory_sources(inputs: list[Path], output: Path, maps: list[Path]) -> list[Source]:
    paths = set()
    source_maps = {path.resolve() for path in maps}
    for input_path in inputs:
        path = input_path.resolve()
        if not path.exists():
            raise ValueError(f"입력 경로를 찾을 수 없음: {path}")
        if path.is_relative_to(output):
            raise ValueError(f"출력 폴더 안의 자료를 입력으로 사용할 수 없음: {path}")
        if path.is_file():
            paths.add(path)
            neighbor = path.with_name("sources.tsv")
            if neighbor.is_file() and neighbor != path:
                source_maps.add(neighbor)
            continue
        for folder, dirs, names in os.walk(path):
            parent = Path(folder)
            dirs[:] = [name for name in dirs if not name.startswith(".") and (parent / name).resolve() != output]
            for name in names:
                if name.startswith("."):
                    continue
                child = parent / name
                if name == "sources.tsv":
                    source_maps.add(child.resolve())
                elif child.is_file() and child.resolve().is_relative_to(path):
                    paths.add(child.resolve())

    mapped = {}
    for table in sorted(source_maps):
        for row in read_table(table):
            name = next((row[key] for key in ("path", "file", "파일", "결과 파일") if row.get(key)), None)
            if not name:
                continue
            path = (table.parent / name).resolve()
            title = next(
                (row[key] for key in ("규정명", "title", "제공 파일명", "원본 파일명") if row.get(key)),
                path.stem,
            )
            mapped[path] = Source(path, title, source_urls(row))
    return [mapped.get(path, Source(path, path.stem)) for path in sorted(paths - source_maps)]


def display_path(path: Path) -> str:
    return (path.relative_to(REPO) if path.is_relative_to(REPO) else path).as_posix()


def atomic_write(path: Path, content: str) -> None:
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8", newline="\n") as handle:
            temp = Path(handle.name)
            handle.write(content)
        temp.replace(path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def extract(source: Source, *, ocr: str, languages: str) -> list[tuple[str, str]]:
    extension = source.path.suffix.lower()
    if extension in PDF:
        from lh_parsers import pdf
        return pdf.parse(source.path, source.selection, ocr=ocr, languages=languages)
    if extension in HANCOM:
        from lh_parsers import hancom
        return hancom.parse(source.path, source.selection)
    from lh_parsers import office
    return office.parse(source.path)


def extract_archive(path: Path, *, ocr: str, languages: str) -> tuple[list[tuple[str, str]], list[str]]:
    sections = []
    skipped = []
    with ZipFile(path) as archive, tempfile.TemporaryDirectory(prefix="lh-parser-") as temp:
        members = [member for member in archive.infolist() if not member.is_dir()]
        supported = []
        for member in members:
            name = member.filename.replace("\\", "/")
            extension = Path(name).suffix.lower()
            if name.startswith("__MACOSX/") or Path(name).name.startswith("."):
                continue
            if extension in SUPPORTED:
                supported.append((member, extension))
            else:
                skipped.append(name)
        if not supported:
            return [], skipped
        if sum(member.file_size for member, _ in supported) > ZIP_LIMIT:
            raise ValueError("ZIP 안의 파싱 대상 문서가 압축 해제 기준 512 MiB를 초과합니다")
        for member, extension in supported:
            name = " ".join(member.filename.split())
            local = Path(temp) / f"member{extension}"
            try:
                with archive.open(member) as incoming, local.open("wb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                extracted = extract(Source(local, name), ocr=ocr, languages=languages)
                if not any(body.strip() and body.strip() != "[빈 페이지]" for _, body in extracted):
                    raise ValueError("읽을 수 있는 본문이 없습니다")
                sections.extend((f"{name} · {label}" if label else name, body) for label, body in extracted)
            except Exception as error:
                reason = " ".join(str(error).replace("]", ")").split())
                sections.append((name, f"[텍스트 추출 실패: {reason}]"))
            finally:
                local.unlink(missing_ok=True)
    return sections, skipped


def process(source: Source, *, output: Path, ocr: str, languages: str) -> dict:
    path = source.path
    record = {
        "status": "ok",
        "title": source.title,
        "source_path": display_path(path),
        "source_urls": source.urls,
        "format": path.suffix.lower().lstrip("."),
        "scope": source.scope,
        "revision_date": source.revision_date,
        "effective_date": source.effective_date,
        "rule_number": source.rule_number,
        "effective_through": source.effective_through,
        "output_path": None,
    }
    if path.suffix.lower() not in SUPPORTED | {".zip"}:
        return {**record, "status": "skipped", "message": "지원하지 않는 파일 형식"}
    try:
        with path.open("rb") as handle:
            record["source_sha256"] = hashlib.file_digest(handle, "sha256").hexdigest()
        if path.suffix.lower() == ".zip":
            extracted, skipped = extract_archive(path, ocr=ocr, languages=languages)
            record["skipped_members"] = skipped
            if not extracted:
                return {**record, "status": "skipped", "message": "ZIP 안에 지원하는 문서 형식이 없습니다"}
        else:
            extracted = extract(source, ocr=ocr, languages=languages)
        sections = [(label, body.strip()) for label, body in extracted if body.strip()]
        warnings = [label for label, body in sections if body.startswith("[텍스트 추출 실패:")]
        if not any(body != "[빈 페이지]" and not body.startswith("[텍스트 추출 실패:") for _, body in sections):
            detail = next((body.splitlines()[0] for _, body in sections if body.startswith("[텍스트 추출 실패:")), "")
            raise ValueError(f"읽을 수 있는 본문이 없습니다. {detail}".strip())
        if warnings:
            record.update(status="partial", unreadable_sections=warnings)
        identity = json.dumps([record["source_path"], source.scope, source.title], ensure_ascii=False)
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
        stem = re.sub(r"[^\w.-]+", "_", source.title).strip("._")[:40] or "document"
        relative = Path("documents") / f"{digest}-{stem}.md"
        heading = " ".join(source.title.split())
        text = [f"# {heading}", ""]
        for label, body in sections:
            if label:
                text.extend([f"## {label}", ""])
            text.extend([body, ""])
        atomic_write(output / relative, "\n".join(text) + "\n")
        return {**record, "output_path": relative.as_posix(), "section_count": len(sections)}
    except Exception as error:
        return {**record, "status": "error", "message": f"{type(error).__name__}: {error}"}


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", metavar="PATH", nargs="*", type=Path, help="원본 파일 또는 폴더")
    cli.add_argument("-o", "--output", required=True, type=Path, help="Markdown과 색인을 저장할 폴더")
    cli.add_argument("--manifest", type=Path, help="전문 범위를 적용할 현행-사용목록.tsv")
    cli.add_argument("--sources", type=Path, action="append", default=[], help="원본 URL이 포함된 출처표")
    cli.add_argument("--ocr", choices=("auto", "always", "never"), default="auto")
    cli.add_argument("--languages", default="kor+eng", help="Tesseract OCR 언어 코드")
    cli.add_argument("--jobs", type=int, default=1, help="동시 처리 파일 수")
    args = cli.parse_args()
    if bool(args.manifest) == bool(args.inputs):
        cli.error("PATH 또는 --manifest 중 하나를 지정하세요")
    if args.manifest and args.sources:
        cli.error("--manifest는 자체 원본 출처 열을 사용합니다")
    if args.jobs < 1:
        cli.error("--jobs는 1 이상이어야 합니다")
    output = args.output.resolve()
    try:
        sources = manifest_sources(args.manifest.resolve()) if args.manifest else directory_sources(args.inputs, output, args.sources)
        if not sources:
            raise ValueError("입력 파일이 없습니다")
        if any(source.path.is_relative_to(output) for source in sources):
            raise ValueError("출력 폴더를 원본 파일과 분리하세요")
        (output / "documents").mkdir(parents=True, exist_ok=True)
        worker = partial(process, output=output, ocr=args.ocr, languages=args.languages)
        if args.jobs == 1:
            records = list(map(worker, sources))
        else:
            with ProcessPoolExecutor(max_workers=args.jobs) as executor:
                records = list(executor.map(worker, sources))
        atomic_write(output / "index.jsonl", "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records))
    except (ValueError, OSError, csv.Error) as error:
        cli.exit(2, f"{error}\n")

    counts = {status: sum(row["status"] == status for row in records) for status in ("ok", "partial", "error", "skipped")}
    print(f"완료 {counts['ok']}건, 부분 추출 {counts['partial']}건, 실패 {counts['error']}건, 건너뜀 {counts['skipped']}건")
    print(output / "index.jsonl")
    return int(bool(counts["error"] or counts["partial"] or not counts["ok"]))


if __name__ == "__main__":
    sys.exit(main())
