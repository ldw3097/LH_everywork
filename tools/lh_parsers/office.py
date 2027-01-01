"""Extract text and tables from common office and web files."""

import csv
import html
import io
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return data.decode("utf-32")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp949")


def _clean(text: str) -> str:
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _code(text: str, language: str = "") -> str:
    backtick = chr(96)
    length = max((len(run) for run in re.findall(backtick + "+", text)), default=0)
    fence = backtick * max(3, length + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def _table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    width = max(map(len, rows))
    if not width:
        return ""

    def line(row: list[str]) -> str:
        def cell(value: str) -> str:
            escaped = value.replace("\\", "\\\\").replace("|", r"\|")
            return html.escape(" ".join(escaped.split()), quote=False)

        padded = row + [""] * (width - len(row))
        return "| " + " | ".join(map(cell, padded)) + " |"

    return "\n".join([line(rows[0]), line(["---"] * width), *map(line, rows[1:])])


def _html_table(node) -> str:
    rows = [
        tr.find_all(("th", "td"), recursive=False)
        for tr in node.find_all("tr")
        if tr.find_parent("table") is node
    ]
    caption = node.find("caption", recursive=False)
    heading = "\n\n" + caption.get_text(" ", strip=True) if caption else ""
    if any(
        cell.get(key, "1") != "1"
        for row in rows
        for cell in row
        for key in ("rowspan", "colspan")
    ):
        rendered = []
        for row in rows:
            cells = []
            for cell in row:
                attrs = ""
                for key in ("rowspan", "colspan"):
                    value = cell.get(key, "")
                    if value.isascii() and value.isdigit():
                        attrs += f' {key}="{value}"'
                body = html.escape(cell.get_text(" ", strip=True))
                cells.append(f"<{cell.name}{attrs}>{body}</{cell.name}>")
            rendered.append(f'<tr>{"".join(cells)}</tr>')
        return heading + "\n\n<table>\n" + "\n".join(rendered) + "\n</table>\n\n"
    grid = [[cell.get_text(" ", strip=True) for cell in row] for row in rows]
    return heading + "\n\n" + _table(grid) + "\n\n"


def _html_document(path: Path) -> list[tuple[str, str]]:
    from bs4 import BeautifulSoup, Comment, NavigableString
    from bs4.dammit import UnicodeDammit

    raw = path.read_bytes()
    text = UnicodeDammit(raw, ["utf-8", "cp949"], is_html=True).unicode_markup
    if text is None:
        raise ValueError("Could not decode HTML")
    soup = BeautifulSoup(text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    body = next(
        (
            node
            for selector in ("#contents_body", "main", "[role=main]", "article", "body")
            if (node := soup.select_one(selector)) is not None and node.get_text(strip=True)
        ),
        soup,
    )
    for node in body.select(
        "script, style, template, noscript, nav, footer, aside, input, button, select, "
        "[hidden], [aria-hidden=true], #satisfy, .contents_util, .pagination, .paging"
    ):
        node.decompose()

    def render(node) -> str:
        if isinstance(node, Comment):
            return ""
        if isinstance(node, NavigableString):
            return html.escape(re.sub(r"\s+", " ", str(node)), quote=False)
        if node.name == "table":
            return _html_table(node)
        if node.name == "br":
            return "\n"
        if node.name == "img":
            return html.escape((node.get("alt") or "").strip(), quote=False)
        if node.name == "pre":
            return "\n\n" + _code(node.get_text().strip("\n")) + "\n\n"
        raw_inner = "".join(map(render, node.children))
        inner = raw_inner.strip()
        if not inner:
            return ""
        if node.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            return f"\n\n{'#' * int(node.name[1])} {inner}\n\n"
        if node.name == "a":
            href = str(node.get("href", "")).strip()
            try:
                scheme = urlsplit(href).scheme
            except ValueError:
                scheme = "invalid"
            if href and href != "#" and scheme in ("", "https", "http"):
                return f"[{inner}]({href})"
        if node.name == "li":
            prefix = "1. " if node.parent.name == "ol" else "- "
            return "\n" + prefix + inner.replace("\n", "\n   ") + "\n"
        if node.name in ("p", "blockquote", "div", "section", "dl", "dt", "dd", "ol", "ul", "article"):
            return "\n\n" + inner + "\n\n"
        return raw_inner

    return [(title or "본문", _clean(render(body)))]


def _spreadsheet(path: Path) -> list[tuple[str, str]]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True)
    try:
        parts = []
        for sheet in workbook.worksheets:
            sheet.reset_dimensions()
            rows = []
            for cells in sheet.iter_rows(values_only=True):
                values = ["" if cell is None else str(cell) for cell in cells]
                while values and not values[-1]:
                    values.pop()
                if values:
                    rows.append(values)
            if rows:
                parts.append((sheet.title, _table(rows)))
        return parts
    finally:
        workbook.close()


def _word_document(path: Path) -> list[tuple[str, str]]:
    from docx import Document
    from docx.table import Table

    document = Document(path)
    sections = []
    for element in document.iter_inner_content():
        if isinstance(element, Table):
            sections.append(_table([[cell.text for cell in row.cells] for row in element.rows]))
            continue
        content = element.text.strip()
        if not content:
            continue
        style = element.style.name if element.style is not None else ""
        heading = re.fullmatch(r"Heading ([1-6])", style)
        if heading:
            content = "#" * int(heading[1]) + " " + content
        elif style.startswith(("List Bullet", "List Number")):
            content = ("1. " if style.startswith("List Number") else "- ") + content
        sections.append(content)
    return [("본문", "\n\n".join(sections))]


def parse(path: Path) -> list[tuple[str, str]]:
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        return _html_document(path)
    if suffix in (".xlsx", ".xlsm"):
        return _spreadsheet(path)
    if suffix == ".docx":
        return _word_document(path)
    if suffix in (".csv", ".tsv"):
        delimiter = "\t" if suffix == ".tsv" else ","
        rows = csv.reader(io.StringIO(_read_text(path), newline=""), delimiter=delimiter)
        grid = [row for row in rows if any(value.strip() for value in row)]
        return [("표", _table(grid))]
    if suffix in (".txt", ".md", ".markdown"):
        return [("본문", _read_text(path))]
    if suffix == ".json":
        data = json.loads(_read_text(path))
        return [("JSON", _code(json.dumps(data, ensure_ascii=False, indent=2), "json"))]
    if suffix == ".xml":
        from defusedxml.ElementTree import parse as parse_xml

        document = parse_xml(path, forbid_dtd=True, forbid_entities=True, forbid_external=True)
        ElementTree.indent(document)
        root = document.getroot()
        return [(root.tag.rsplit("}", 1)[-1], _code(ElementTree.tostring(root, encoding="unicode"), "xml"))]
    raise ValueError(f"Unsupported office format: {suffix}")
