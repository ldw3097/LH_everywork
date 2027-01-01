"""Extract text and tables from HWP 5 body streams and HWPX sections."""

from collections import defaultdict
from collections.abc import Sequence
from html import escape
from pathlib import Path
import re
import struct
from xml.etree import ElementTree
from zipfile import ZipFile
import zlib


SECTION_LIMIT = 64 * 1024 * 1024
HWP_SECTION = re.compile(r"Section(\d+)", re.IGNORECASE)
HWPX_SECTION = re.compile(r"Contents/section(\d+)\.xml", re.IGNORECASE)
XML_TEXT_CONTROLS = {"tab": "\t", "lineBreak": "\n", "nbSpace": " ", "fwSpace": "　", "hyphen": "-"}
HWP_TEXT_CONTROLS = {9: b"\t\0", 10: b"\n\0", 24: b"-\0", 30: b" \0", 31: b" \0"}
HWP_EXTENDED_CONTROLS = set(range(1, 24)) - {10, 13}


class _TableMarkup(str):
    """Distinguish generated table markup from text copied out of a file."""


def parse(path: Path, selection: tuple[int, int | None] | None = None) -> list[tuple[str, str]]:
    """Return named body sections, with an optional 1-based inclusive range.

    Charts, images and embedded objects are outside the text extraction scope.
    Paragraph and table order follows the document, not printed page coordinates.
    """
    if path.suffix.lower() == ".hwpx":
        return _parse_hwpx(path, selection)
    if path.suffix.lower() == ".hwp":
        return _parse_hwp(path, selection)
    raise ValueError("Expected a .hwp or .hwpx file")


def _section_indices(count: int, selection: tuple[int, int | None] | None) -> range:
    if not count:
        raise ValueError("No body sections found")
    start, end = selection or (1, None)
    if end is None:
        end = count
    if not 1 <= start <= end <= count:
        raise ValueError(f"Section range {start}–{end} is outside the document (1–{count})")
    return range(start - 1, end)


def _table_markup(cells: list[tuple[int, int, int, int, str]]) -> _TableMarkup:
    rows = defaultdict(list)
    for row, column, rowspan, colspan, content in cells:
        if not (0 <= row < 65_536 and 0 <= column < 65_536
                and 1 <= rowspan <= 65_536 - row and 1 <= colspan <= 65_536 - column):
            raise ValueError("Invalid Hancom table cell coordinates or spans")
        rows[row].append((column, rowspan, colspan, content))
    if not rows:
        return _TableMarkup()
    lines = ["<table>"]
    last_row = max(row + rowspan for row, _, rowspan, _, _ in cells)
    for row in range(last_row):
        lines.append("<tr>")
        for _, rowspan, colspan, content in sorted(rows[row]):
            attributes = ""
            if rowspan > 1:
                attributes += f' rowspan="{rowspan}"'
            if colspan > 1:
                attributes += f' colspan="{colspan}"'
            lines.append(f"<td{attributes}>{content}</td>")
        lines.append("</tr>")
    lines.append("</table>")
    return _TableMarkup("\n".join(lines))


def _as_cell_content(blocks: Sequence[str]) -> str:
    return "<br>".join(block if isinstance(block, _TableMarkup) else escape(block).replace("\n", "<br>")
                       for block in blocks)


def _parse_hwpx(path: Path, selection: tuple[int, int | None] | None) -> list[tuple[str, str]]:
    with ZipFile(path) as archive:
        sections = [
            (int(match[1]), item)
            for item in archive.infolist()
            if (match := HWPX_SECTION.fullmatch(item.filename))
        ]
        sections.sort(key=lambda entry: entry[0])
        if len({index for index, _ in sections}) != len(sections):
            raise ValueError("Ambiguous duplicate HWPX section number")
        result = []
        for index in _section_indices(len(sections), selection):
            _, entry = sections[index]
            if entry.file_size > SECTION_LIMIT:
                raise ValueError(f"HWPX section exceeds the extraction size limit: {entry.filename}")
            xml = archive.read(entry)
            # Remove UTF-16/32 null bytes for the declaration check.
            if b"<!DOCTYPE" in xml.replace(b"\0", b""):
                raise ValueError(f"HWPX section has a prohibited XML doctype: {entry.filename}")
            root = ElementTree.fromstring(xml)
            result.append((f"섹션 {index + 1}", "\n\n".join(_xml_blocks(root))))
    return result


def _tag(node: ElementTree.Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _xml_run_text(node: ElementTree.Element) -> str:
    fragments = [node.text or ""]
    for child in node:
        tag = _tag(child)
        fragments.append(XML_TEXT_CONTROLS.get(tag, child.text or ""))
        fragments.append(child.tail or "")
    return "".join(fragments)


def _xml_blocks(node: ElementTree.Element) -> list[str]:
    blocks = []
    text = []
    for child in node:
        tag = _tag(child)
        if tag == "t":
            text.append(_xml_run_text(child))
            continue
        if tag in {"p", "run", "subList", "ctrl", "drawText", "footNote", "endNote", "head", "foot",
                   "rect", "ellipse", "polygon", "arc", "curve", "container", "compose", "caption"}:
            nested = _xml_blocks(child)
            if tag == "run" and nested and all(not isinstance(block, _TableMarkup) for block in nested):
                text.append("".join(nested))
                continue
        elif tag == "tbl":
            nested = _xml_table(child)
        else:
            continue
        if text:
            blocks.append("".join(text))
            text.clear()
        blocks.extend(nested)
    if text:
        blocks.append("".join(text))
    return blocks


def _xml_table(node: ElementTree.Element) -> list[str]:
    cells = []
    for row_index, row in enumerate(child for child in node if _tag(child) == "tr"):
        for col_index, cell in enumerate(child for child in row if _tag(child) == "tc"):
            metadata = {_tag(child): child.attrib for child in cell}
            address = metadata.get("cellAddr", {})
            span = metadata.get("cellSpan", {})
            content = _as_cell_content(_xml_blocks(cell))
            cells.append((
                int(address.get("rowAddr", row_index)), int(address.get("colAddr", col_index)),
                int(span.get("rowSpan", 1)), int(span.get("colSpan", 1)), content,
            ))
    captions = [block for child in node if _tag(child) == "caption" for block in _xml_blocks(child)]
    if cells:
        captions.append(_table_markup(cells))
    return captions


def _parse_hwp(path: Path, selection: tuple[int, int | None] | None) -> list[tuple[str, str]]:
    import olefile

    with olefile.OleFileIO(path) as document:
        with document.openstream("FileHeader") as stream:
            header = stream.read(40)
        if len(header) < 40 or not header.startswith(b"HWP Document File") or header[35] != 5:
            raise ValueError("Expected an HWP 5 document")
        flags = struct.unpack_from("<I", header, 36)[0]
        if flags & 0x06:
            raise ValueError("Password-protected and distribution-only HWP documents are unsupported")
        sections = [
            (int(match[1]), name)
            for name in document.listdir()
            if len(name) == 2 and name[0] == "BodyText" and (match := HWP_SECTION.fullmatch(name[1]))
        ]
        sections.sort(key=lambda entry: entry[0])
        result = []
        for index in _section_indices(len(sections), selection):
            _, name = sections[index]
            if document.get_size(name) > SECTION_LIMIT:
                raise ValueError(f"HWP section exceeds the extraction size limit: {name[-1]}")
            with document.openstream(name) as stream:
                body = stream.read(SECTION_LIMIT + 1)
            if flags & 0x01:
                decoder = zlib.decompressobj(-15)
                body = decoder.decompress(body, SECTION_LIMIT + 1)
                if len(body) > SECTION_LIMIT or decoder.unconsumed_tail:
                    raise ValueError(f"HWP section exceeds the decompression size limit: {name[-1]}")
                if not decoder.eof:
                    raise ValueError(f"Incomplete compressed HWP section: {name[-1]}")
            records = _hwp_records(body)
            result.append((f"섹션 {index + 1}", "\n\n".join(_hwp_blocks(records, 0, len(records)))))
    return result


def _hwp_records(body: bytes) -> list[tuple[int, int, memoryview]]:
    view = memoryview(body)
    records = []
    offset = 0
    while offset < len(view):
        if offset + 4 > len(view):
            raise ValueError("Truncated HWP record header")
        header = struct.unpack_from("<I", view, offset)[0]
        offset += 4
        tag, level, size = header & 0x3FF, (header >> 10) & 0x3FF, header >> 20
        if size == 0xFFF:
            if offset + 4 > len(view):
                raise ValueError("Truncated extended HWP record header")
            size = struct.unpack_from("<I", view, offset)[0]
            offset += 4
        if offset + size > len(view):
            raise ValueError("Truncated HWP record")
        records.append((tag, level, view[offset:offset + size]))
        offset += size
    return records


def _hwp_paragraph(payload: memoryview) -> str:
    if len(payload) % 2:
        raise ValueError("Malformed HWP UTF-16 paragraph")
    data = bytearray()
    offset = 0
    while offset < len(payload):
        code = struct.unpack_from("<H", payload, offset)[0]
        if code >= 32:
            data.extend(payload[offset:offset + 2])
        elif code in HWP_TEXT_CONTROLS:
            data.extend(HWP_TEXT_CONTROLS[code])
        # Extended and inline controls occupy eight UTF-16 code units.
        offset += 16 if code in HWP_EXTENDED_CONTROLS else 2
    return data.decode("utf-16le", errors="replace").strip()


def _hwp_blocks(records: Sequence[tuple[int, int, memoryview]], start: int, end: int) -> list[str]:
    blocks = []
    index = start
    while index < end:
        tag, level, payload = records[index]
        if tag == 67:
            text = _hwp_paragraph(payload)
            if text:
                blocks.append(text)
        elif tag == 71 and payload[:4] == b" lbt":
            stop = index + 1
            while stop < end and records[stop][1] > level:
                stop += 1
            table = _hwp_table(records, index + 1, stop, level + 1)
            if table:
                blocks.extend(table)
                index = stop
                continue
        index += 1
    return blocks


def _hwp_table(records: Sequence[tuple[int, int, memoryview]], start: int, end: int, level: int) -> list[str]:
    first_cell = start
    while first_cell < end and records[first_cell][:2] != (77, level):
        first_cell += 1
    if first_cell == end:
        return []
    properties = records[first_cell][2]
    if len(properties) < 8:
        return []
    row_count, column_count = struct.unpack_from("<2H", properties, 4)
    positions = [
        index for index in range(first_cell + 1, end)
        if records[index][:2] == (72, level)
    ]
    cells = []
    for index, stop in zip(positions, positions[1:] + [end]):
        payload = records[index][2]
        if len(payload) < 16:
            return []
        # Cell coordinates follow the list prefix and its two additional bytes.
        column, row, colspan, rowspan = struct.unpack_from("<4H", payload, 8)
        if not (1 <= rowspan <= row_count - row and 1 <= colspan <= column_count - column):
            return []
        content = _as_cell_content(_hwp_blocks(records, index + 1, stop))
        cells.append((row, column, rowspan, colspan, content))
    if not cells:
        return []
    return [*_hwp_blocks(records, start, first_cell), _table_markup(cells)]
