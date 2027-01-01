"""Extract PDF text and, when requested, run local Tesseract OCR."""

import math
import shutil
import subprocess
from pathlib import Path

import pymupdf


_OCR_TIMEOUT_SECONDS = 45
_MAX_OCR_PIXELS = 12_000_000
_MAX_OCR_SIDE = 6_000
_TEXT_FLAGS = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE
_BLANK_PAGE = "[빈 페이지]"
_MISSING_OCR = "PATH에서 Tesseract를 찾을 수 없습니다. Tesseract와 해당 언어 데이터를 설치하세요."


def _contains_scan(page: pymupdf.Page) -> bool:
    """Detect an image body even when a selectable footer is present."""
    images = page.get_image_info()
    if len(images) >= 8:
        return True
    page_area = page.rect.get_area()
    return any(pymupdf.Rect(image["bbox"]).get_area() >= 0.2 * page_area for image in images)


def _recognize(page: pymupdf.Page, executable: str, languages: str) -> str:
    width, height = page.rect.width, page.rect.height
    if min(width, height) <= 0:
        raise ValueError("페이지 크기를 읽을 수 없습니다.")
    scale = min(
        300 / 72,
        _MAX_OCR_SIDE / max(width, height),
        math.sqrt(_MAX_OCR_PIXELS / (width * height)),
    )
    bitmap = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale),
        colorspace=pymupdf.csGRAY,
        alpha=False,
    )
    if bitmap.color_topusage()[0] == 1.0:
        return _BLANK_PAGE
    try:
        result = subprocess.run(
            [executable, "stdin", "stdout", "-l", languages, "--dpi", str(round(72 * scale))],
            input=bitmap.tobytes("png"),
            capture_output=True,
            timeout=_OCR_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"Tesseract 처리 시간이 {_OCR_TIMEOUT_SECONDS}초를 초과했습니다.") from exc
    if result.returncode:
        detail = " ".join(result.stderr.decode("utf-8", errors="replace").split())[:400]
        raise ValueError(f"Tesseract OCR 실행 실패. {detail}")
    content = result.stdout.decode("utf-8", errors="replace").strip()
    if not content:
        raise ValueError("OCR에서 텍스트를 인식하지 못했습니다.")
    return content


def parse(
    path: Path,
    selection: tuple[int, int | None] | None = None,
    *,
    ocr: str = "auto",
    languages: str = "kor+eng",
) -> list[tuple[str, str]]:
    """Return heading and text per original PDF page, in a 1-based inclusive range.

    ``auto`` uses OCR where native text appears absent or incomplete.
    ``always`` renders every selected page, and ``never`` uses the native text layer only.
    """
    if ocr not in {"auto", "always", "never"}:
        raise ValueError(f"알 수 없는 OCR 모드 {ocr!r}. auto, always, never 중 하나를 사용하세요.")
    executable = shutil.which("tesseract") if ocr != "never" else None
    if ocr == "always" and not executable:
        raise ValueError(_MISSING_OCR)

    sections: list[tuple[str, str]] = []
    failures: list[str] = []
    readable = False
    with pymupdf.open(path) as document:
        if document.needs_pass:
            raise ValueError("PDF를 읽으려면 암호가 필요합니다.")
        start, end = selection if selection is not None else (1, None)
        end = document.page_count if end is None else end
        if not 1 <= start <= end <= document.page_count:
            raise ValueError(f"PDF 페이지 범위 {start}~{end}가 전체 {document.page_count}쪽을 벗어납니다.")

        for number in range(start, end + 1):
            page = document[number - 1]
            native = ""
            try:
                native = page.get_text(sort=True, flags=_TEXT_FLAGS).strip()
                if not native and not page.get_contents():
                    sections.append((f"페이지 {number}", _BLANK_PAGE))
                    continue
                native_count = sum(character.isalnum() for character in native)
                needs_ocr = (
                    native_count == 0
                    or native.count("\ufffd") >= native_count
                    or (native_count < 24 and _contains_scan(page))
                )
                if ocr == "always" or needs_ocr:
                    if ocr == "never":
                        raise ValueError("텍스트 레이어에서 본문을 읽을 수 없습니다. OCR을 활성화하세요.")
                    if not executable:
                        raise ValueError(_MISSING_OCR)
                    content = _recognize(page, executable, languages)
                else:
                    content = native
                readable = readable or content != _BLANK_PAGE
            except (OSError, RuntimeError, ValueError) as exc:
                reason = " ".join(str(exc).replace("]", ")").split())
                failures.append(f"{number}쪽 {reason}")
                content = f"[텍스트 추출 실패: {reason}]"
                if native:
                    content += f"\n\n{native}"
            sections.append((f"페이지 {number}", content))

    if not readable:
        detail = failures[0] if failures else "선택된 페이지가 비어 있습니다."
        raise ValueError(f"PDF 본문 텍스트를 추출하지 못했습니다. {detail}")
    return sections
