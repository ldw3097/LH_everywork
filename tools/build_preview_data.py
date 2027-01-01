#!/usr/bin/env python3
"""Build the browser preview's shared release from its Markdown documents.

This reader supports the preview's existing Markdown format. The front matter
uses one field per line with JSON values. The body uses one introduction,
optional level-two sections, paragraphs, bullet lists and fenced Mermaid charts.
Paragraphs and list items support internal links and trailing footnote markers.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from datetime import date
import json
from pathlib import Path
import re
import tempfile

if __package__:
    from .document_history import load_history, register_documents, write_history
else:
    from document_history import load_history, register_documents, write_history


ROOT = Path(__file__).resolve().parents[1]
RELEASE_PREFIX = "globalThis.LH_COMMON_DATA = "
DEFAULT_OUTPUT = ROOT / "design/data/공통-배포본.js"
SCHEMA_VERSION = 6
TREE_TYPES = {"조직", "업무", "사업", "규정", "자료"}
RESOURCE_TYPES = {"자료", "용어", "외부기관", "기타"}
DOCUMENT_TYPES = TREE_TYPES | RESOURCE_TYPES
RESOURCE_GROUPS = ("주택단지", "공고·고시", "계약·발주", "업무계획·보고서", "지침·매뉴얼",
                   "기술기준·시방서", "서식", "경영공시·감사", "용어", "외부기관", "기타")


def tree_kind(category):
    return "자료" if category in RESOURCE_TYPES else category


PROJECT_TYPES = {"택지조성", "공공주택", "주거복지", "도시정비", "산업단지"}
ORGANIZATION_RECORD_KINDS = ("등록본부", "발주의뢰부서", "담당부서")
DOCUMENT_LIMIT = 500_000
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*")
RESERVED = {
    "__proto__", "__defineGetter__", "__defineSetter__", "__lookupGetter__",
    "__lookupSetter__", "constructor", "hasOwnProperty", "isPrototypeOf",
    "propertyIsEnumerable", "toLocaleString", "toString", "valueOf",
}
NOTE_MARK = re.compile(r"\[\^([^\]\s]+)\]")
NOTE_DEFINITION = re.compile(r"\[\^([^\]\s]+)\]: (출처|설명) — (.+)")
DOCUMENT_LINK = re.compile(r"\[([^\[\]\n]+)\]\(doc:([a-zA-Z0-9][a-zA-Z0-9_-]*)\)")
SECTION_FORMAT = re.compile(r"^\s*(?:#{1,6} |[>|]|[-*+] |\d+[.)] |```|~~~)", re.MULTILINE)


def nonempty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def read_front_matter(path: Path) -> tuple[dict, list[str]]:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if not lines or lines[0] != "---":
        raise ValueError(f"{path} 1행에 메타데이터 시작 구분선이 필요하다.")
    metadata = {}
    for number, line in enumerate(lines[1:], 2):
        if line == "---":
            return metadata, lines[number:]
        key, separator, value = line.partition(":")
        if not separator or not re.fullmatch(r"[a-z_]+", key) or key in metadata:
            raise ValueError(f"{path}:{number} 잘못되었거나 중복된 메타데이터 항목이다.")
        try:
            metadata[key] = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{number} {key} 값은 JSON 형식이어야 한다.") from exc
    raise ValueError(f"{path} 메타데이터 끝 구분선이 필요하다.")


def blocks(lines: list[str]) -> Iterator[str]:
    paragraph = []
    in_diagram = False
    for line in lines:
        if in_diagram:
            paragraph.append(line)
            if line.strip() == "```":
                yield "\n".join(paragraph)
                paragraph = []
                in_diagram = False
        elif line.strip() == "```mermaid":
            if paragraph:
                yield "\n".join(paragraph)
            paragraph = ["```mermaid"]
            in_diagram = True
        elif line.strip():
            paragraph.append(line.rstrip() if line.startswith("  - ") else line.strip())
        elif paragraph:
            yield "\n".join(paragraph)
            paragraph = []
    if paragraph:
        yield "\n".join(paragraph)


def parse_body(path: Path, lines: list[str], title: str) -> tuple[dict, dict]:
    if "## 각주" in lines:
        divider = lines.index("## 각주")
        footnote_lines = lines[divider + 1:]
        lines = lines[:divider]
    else:
        footnote_lines = []
    footnotes = {}
    for line in footnote_lines:
        if not line.strip():
            continue
        match = NOTE_DEFINITION.fullmatch(line.strip())
        if not match or match[1] in footnotes:
            raise ValueError(f"{path} 잘못되었거나 중복된 각주 정의이다. {line}")
        footnotes[match[1]] = {"type": "source" if match[2] == "출처" else "note", "text": match[3]}

    def inline_text(text: str) -> dict:
        matches = list(DOCUMENT_LINK.finditer(text))
        if len(matches) != text.count("](doc:"):
            raise ValueError(f"{path} 문서 링크는 [표시 이름](doc:문서ID)로 적는다. {text}")
        if not matches:
            return {"text": text}
        parts = []
        previous = 0
        for match in matches:
            label, target = match.groups()
            if not label.strip():
                raise ValueError(f"{path} 문서 링크의 표시 이름을 적는다. {text}")
            if previous < match.start():
                parts.append(text[previous:match.start()])
            parts.append({"label": label, "target": target})
            previous = match.end()
        if previous < len(text):
            parts.append(text[previous:])
        return {
            "text": "".join(part if isinstance(part, str) else part["label"] for part in parts),
            "inline": parts,
        }

    def paragraph(block: str) -> dict:
        if SECTION_FORMAT.search(block):
            raise ValueError(f"{path} 본문에는 현재 일반 문단과 2단계 제목을 사용할 수 있다. {block.splitlines()[0]}")
        text = " ".join(block.splitlines())
        marks = list(NOTE_MARK.finditer(text))
        if not marks:
            return inline_text(text)
        prose = text[:marks[0].start()].rstrip()
        if not prose or NOTE_MARK.sub("", text[marks[0].start():]).strip():
            raise ValueError(f"{path} 각주 표시는 문단 끝에 둔다. {text}")
        result = inline_text(prose)
        keys_by_type: dict[str, list[str]] = {"ref": [], "note": []}
        for mark in marks:
            key = mark[1]
            definition = footnotes.get(key)
            if definition is None:
                raise ValueError(f"{path} 각주 {key}의 정의가 없다.")
            keys_by_type["ref" if definition["type"] == "source" else "note"].append(key)
        for field, keys in keys_by_type.items():
            if keys:
                result[field] = keys[0] if len(keys) == 1 else keys
        return result

    def section_block(block: str) -> dict:
        if block.startswith("```mermaid\n"):
            diagram = block.splitlines()
            if len(diagram) < 3 or diagram[-1].strip() != "```":
                raise ValueError(f"{path} Mermaid 블록에 닫는 구분선이 필요하다.")
            source = "\n".join(diagram[1:-1]).strip()
            if not source:
                raise ValueError(f"{path} Mermaid 블록이 비어 있다.")
            if re.search(r"(?im)^\s*(click\s|---\s*$)|%%\{|(?:https?:)?//", source):
                raise ValueError(f"{path} Mermaid 블록에는 외부 링크나 별도 설정을 넣지 않는다.")
            return {"kind": "mermaid", "text": source}
        if block.startswith("- "):
            items = []
            for line in block.splitlines():
                nested = line.startswith("  - ")
                if not nested and not line.startswith("- "):
                    raise ValueError(f"{path} 글머리표 항목은 한 줄씩 적는다. {line}")
                item = paragraph(line.lstrip()[2:])
                if nested:
                    item["nested"] = True
                items.append(item)
            return {"kind": "list", "items": items}
        return paragraph(block)

    body_blocks = list(blocks(lines))
    if not body_blocks or body_blocks.pop(0) != f"# {title}":
        raise ValueError(f"{path} 첫 제목은 메타데이터의 title과 같아야 한다.")
    if not body_blocks or body_blocks[0].startswith("## "):
        raise ValueError(f"{path} 제목 아래 개요 문단이 필요하다.")
    intro = paragraph(body_blocks.pop(0))
    intro["intro"] = intro.pop("text")
    sections = []
    for block in body_blocks:
        if block.startswith("## ") and "\n" not in block:
            sections.append({"title": block[3:], "blocks": []})
        elif sections:
            sections[-1]["blocks"].append(section_block(block))
        else:
            raise ValueError(f"{path} 개요는 한 문단으로 쓰고 이후 문단에는 2단계 제목이 필요하다.")
    if any(not section["blocks"] for section in sections):
        raise ValueError(f"{path} 내용이 없는 본문 절이 있다.")
    return {**intro, "sections": sections}, footnotes


def verify_evidence(path: Path, evidence: object, local_notes: dict, source_root: Path) -> None:
    if not isinstance(evidence, dict):
        raise ValueError(f"{path} evidence는 각주 식별자별 원본과 위치의 매핑이어야 한다.")
    for key, entry in evidence.items():
        if local_notes.get(key, {}).get("type") != "source":
            raise ValueError(f"{path} evidence의 {key}는 본문 하단 출처 각주와 일치해야 한다.")
        if (not isinstance(entry, dict) or set(entry) != {"file", "locator"}
                or not all(nonempty_string(value) for value in entry.values())):
            raise ValueError(f"{path} evidence의 {key}에 file과 locator를 지정한다.")
        filename = Path(entry["file"])
        source = (ROOT / filename).resolve()
        if filename.is_absolute() or not source.is_relative_to(source_root) or not source.is_file():
            raise ValueError(f"{path} evidence의 {key}가 저장소의 공개 원본 파일을 가리켜야 한다.")


def make_release(
    folder: Path, version: str, as_of: str, initial_document: str, *,
    document_paths: dict[str, Path] | None = None,
) -> dict:
    documents: dict[str, dict] = {}
    sources: dict[str, dict] = {}
    paths = document_paths if document_paths is not None else {}
    source_root = (ROOT / "sources/lh-public").resolve()
    links = []
    references = []
    record_links = []
    related_pairs = set()
    inline_targets: dict[str, set[str]] = {}
    category_roots: set[str] = set()
    case_redirects = {}
    for path in sorted(folder.glob("*/*.md")):
        metadata, lines = read_front_matter(path)
        document_id, category, title = (metadata.get(key) for key in ("id", "type", "title"))
        if not isinstance(document_id, str) or not ID.fullmatch(document_id) or document_id in RESERVED:
            raise ValueError(f"{path} 문서 ID는 영문자·숫자·하이픈·밑줄로 작성한다.")
        if document_id in documents:
            raise ValueError(f"{path} 문서 ID {document_id}가 {paths[document_id]}와 중복된다.")
        if len(documents) >= DOCUMENT_LIMIT:
            raise ValueError(f"공통 배포본의 문서 한도 {DOCUMENT_LIMIT:,}건을 초과했다.")
        if not isinstance(category, str) or category not in DOCUMENT_TYPES or not nonempty_string(title):
            raise ValueError(f"{path} 구분 또는 제목을 확인한다.")
        aliases = metadata.get("aliases", [])
        if not isinstance(aliases, list) or not all(nonempty_string(alias) for alias in aliases):
            raise ValueError(f"{path} aliases는 비어 있지 않은 문자열 목록이어야 한다.")
        normalized_aliases = {"".join(alias.casefold().split()) for alias in aliases}
        if len(normalized_aliases) != len(aliases) or "".join(title.casefold().split()) in normalized_aliases:
            raise ValueError(f"{path} 제목과 같거나 중복된 별칭이 있다.")

        is_root = metadata.get("root", False)
        if not isinstance(is_root, bool):
            raise ValueError(f"{path} root는 true 또는 false로 적는다.")
        if is_root:
            if category not in TREE_TYPES or title != category or category in category_roots:
                raise ValueError(f"{path} 구분 루트는 구분과 같은 제목으로 구분별 한 건만 둔다.")
            if {"parent", "group", "regions", "project_type"} & metadata.keys():
                raise ValueError(f"{path} 구분 루트에는 별도 경로 또는 사업 유형을 지정하지 않는다.")
            category_roots.add(category)

        for field in ("parent", "group"):
            if field in metadata and not nonempty_string(metadata[field]):
                raise ValueError(f"{path} {field}는 비어 있지 않은 문자열이어야 한다.")
        if ("parent" in metadata or "group" in metadata) and category == "사업":
            raise ValueError(f"{path} {category}의 경로에는 parent 또는 group을 사용할 수 없다.")
        if "parent" in metadata and "group" in metadata:
            raise ValueError(f"{path} parent와 group 중 하나만 지정한다.")
        if category in RESOURCE_TYPES and "group" in metadata:
            parts = metadata["group"].split("/")
            if parts[0] not in RESOURCE_GROUPS or not all(map(nonempty_string, parts)):
                raise ValueError(f"{path} 자료 분류 경로를 확인한다.")
        project = category == "사업" and not is_root
        parents = metadata.get("project_parents", [])
        role = metadata.get("project_role", "사업")
        if not project and {"project_role", "project_parents", "tree_title"} & metadata.keys():
            raise ValueError(f"{path} 사업 전용 필드를 확인한다.")
        if not isinstance(parents, list) or role not in ("대상", "사업", "과업"):
            raise ValueError(f"{path} 사업 성격과 상위 목록을 확인한다.")
        if "tree_title" in metadata and not nonempty_string(metadata["tree_title"]):
            raise ValueError(f"{path} 짧은 제목이 비어 있다.")
        if "project_regions" in metadata:
            subset = metadata["project_regions"]
            if (not parents or not isinstance(subset, list) or not subset
                    or not all(map(nonempty_string, subset)) or len(set(subset)) != len(subset)):
                raise ValueError(f"{path} project_regions는 상위 사업의 지역 경로 중 일부를 지정한다.")
        if parents and ("regions" in metadata or "project_type" in metadata):
            raise ValueError(f"{path} 하위 사업은 상위 문서의 지역과 유형을 따른다.")
        if "regions" in metadata or (project and not parents):
            regions = metadata.get("regions")
            if category != "사업" or not isinstance(regions, list) or not regions or not all(map(nonempty_string, regions)):
                raise ValueError(f"{path} 사업의 regions는 하나 이상의 지역 경로 목록이어야 한다.")
            if len(set(regions)) != len(regions) or any(not all(part.strip() for part in region.split("/")) for region in regions):
                raise ValueError(f"{path} 중복되거나 비어 있는 지역 경로가 있다.")
        project_type = metadata.get("project_type")
        if project and not parents:
            if not isinstance(project_type, str) or project_type not in PROJECT_TYPES:
                raise ValueError(f"{path} 사업의 project_type을 확인한다.")
            if any(PROJECT_TYPES.intersection(region.split("/")) for region in regions):
                raise ValueError(f"{path} regions에는 사업 유형을 제외한 지역 경로만 적는다.")
        elif "project_type" in metadata:
            raise ValueError(f"{path} project_type은 사업 문서에만 사용할 수 있다.")

        doc, local_notes = parse_body(path, lines, title)
        if "evidence" in metadata:
            verify_evidence(path, metadata["evidence"], local_notes, source_root)
        if "case_ids" in metadata or "case_aliases" in metadata:
            ids = metadata.get("case_ids")
            names = metadata.get("case_aliases")
            if (category != "규정" or not isinstance(ids, list) or not ids
                    or not isinstance(names, list) or not names or not all(map(nonempty_string, names))):
                raise ValueError(f"{path} 기존 사례 ID와 검색어 목록을 확인한다.")
            for key in ids:
                if (not isinstance(key, str) or not re.fullmatch(r"(?:int|min|jur)26_[a-z0-9_]+", key)
                        or key in case_redirects or key not in metadata.get("evidence", {})):
                    raise ValueError(f"{path} 중복 또는 근거가 없는 사례 {key}")
                case_redirects[key] = document_id
        paths[document_id] = path
        documents[document_id] = {
            key: metadata[key] for key in ("type", "title", "parent", "group", "regions", "aliases", "case_aliases") if key in metadata
        }
        if is_root:
            documents[document_id]["root"] = True
        elif category == "사업":
            documents[document_id]["projectRole"] = role
            if "tree_title" in metadata:
                documents[document_id]["treeTitle"] = metadata["tree_title"]
            if not parents:
                documents[document_id]["regions"] = [f"{region}/{project_type}" for region in regions]
        documents[document_id].update(doc)

        note_ids = {}
        for key, entry in local_notes.items():
            if not re.fullmatch(r"[\w.-]+", key) or key in RESERVED:
                raise ValueError(f"{path} 각주 식별자 {key}를 확인한다.")
            # 같은 번호로 표시할 근거는 공유하되 Markdown의 각주 식별자는 문서마다 독립이다.
            export_key = f"{document_id}:{key}" if key in sources and sources[key] != entry else key
            sources[export_key] = entry
            note_ids[key] = export_key
        paragraphs = [
            paragraph
            for section in doc["sections"]
            for block in section["blocks"]
            for paragraph in block.get("items", [block])
        ]
        for item in [documents[document_id], *paragraphs]:
            for part in item.get("inline", []):
                if isinstance(part, dict):
                    inline_targets.setdefault(document_id, set()).add(part["target"])
            for field in ("ref", "note"):
                if field in item:
                    note = item[field]
                    item[field] = note_ids[note] if isinstance(note, str) else [note_ids[key] for key in note]

        def sourced_edges(field, kinds):
            entries = metadata.get(field, [])
            if not isinstance(entries, list):
                raise ValueError(f"{path} {field}는 목록이어야 한다.")
            seen = set()
            for edge in entries:
                if not isinstance(edge, dict) or not nonempty_string(edge.get("target")):
                    raise ValueError(f"{path} {field} 대상 문서를 확인한다.")
                target, ref, kind = (edge.get(k) for k in ("target", "ref", "kind"))
                if target in seen or kind not in kinds or not nonempty_string(ref) or local_notes.get(ref, {}).get("type") != "source":
                    raise ValueError(f"{path} {field} 중복, 관계 종류 또는 출처를 확인한다.")
                seen.add(target)
                yield target, kind, note_ids[ref]

        if "project_regions" in metadata:
            documents[document_id]["projectRegions"] = metadata["project_regions"]
        if parents:
            documents[document_id]["projectParents"] = [
                [target, ref] for target, _, ref in sourced_edges("project_parents", (None,))
            ]
        for target, kind, ref in sourced_edges(
            "record_links", ("단지등록", "공고", "정정", "취소", "중단", *ORGANIZATION_RECORD_KINDS)
        ):
            if category != "자료":
                raise ValueError(f"{path} 자료에만 record_links를 지정한다.")
            record_links.append([document_id, target, kind, ref])

        relations = metadata.get("relations", [])
        if not isinstance(relations, list):
            raise ValueError(f"{path} relations는 목록이어야 한다.")
        for relation in relations:
            fields = ("target", "label", "reverse", "ref")
            if not isinstance(relation, dict) or not all(nonempty_string(relation.get(field)) for field in fields):
                raise ValueError(f"{path} 관계에는 target, label, reverse, ref가 필요하다.")
            target, forward, reverse, ref = (relation[field] for field in fields)
            if local_notes.get(ref, {}).get("type") != "source":
                raise ValueError(f"{path} 관계 각주 {ref}에 출처 정의가 필요하다.")
            # 조사로 시작하는 문구는 바로 붙이고, 명사로 시작하는 기존 문구는 한 칸 띄운다.
            if forward.startswith("업무"):
                forward = " " + forward
            if reverse.startswith("업무"):
                reverse = " " + reverse
            links.append([document_id, target, forward, reverse, note_ids[ref]])

        related = metadata.get("related", [])
        if not isinstance(related, list) or not all(map(nonempty_string, related)):
            raise ValueError(f"{path} related는 문서 ID 목록이어야 한다.")
        for target in related:
            pair = tuple(sorted((document_id, target)))
            if pair not in related_pairs:
                related_pairs.add(pair)
                references.append([document_id, target])

    if case_redirects.keys() & documents.keys():
        raise ValueError("쟁점으로 전환한 사례가 개별 문서로도 배포되고 있다.")
    if case_redirects:
        # 다른 문서에 남아 있는 과거 사례 참조도 쟁점으로 통합한다.
        previous_references, references = references, []
        related_pairs.clear()
        for key, target in previous_references:
            target = case_redirects.get(target, target)
            pair = tuple(sorted((key, target)))
            if key != target and pair not in related_pairs:
                references.append([key, target])
                related_pairs.add(pair)
    if folder.resolve() == (ROOT / "design/문서").resolve() and category_roots != TREE_TYPES:
        raise ValueError(f"루트 문서 누락: {TREE_TYPES - category_roots}")
    if initial_document not in documents:
        raise ValueError(f"{folder} 시작 문서 {initial_document}가 없다.")
    for document_id, doc in documents.items():
        seen = {document_id}
        parent = doc.get("parent")
        while parent:
            if parent not in documents or tree_kind(documents[parent]["type"]) != tree_kind(doc["type"]):
                raise ValueError(f"{paths[document_id]} 상위 문서 {parent}가 없거나 문서 구분이 다르다.")
            if documents[parent].get("root"):
                raise ValueError(f"{paths[document_id]} 구분 루트의 직계 문서는 parent를 생략한다.")
            if parent in seen:
                raise ValueError(f"{paths[document_id]} 상위 문서 경로가 순환한다. {parent}")
            seen.add(parent)
            parent = documents[parent].get("parent")
    # 다중 경로는 브라우저에서만 전개한다. 순환과 경로 수 폭증은 배포 전에 차단한다.
    counts = {}
    visiting = set()
    def count_paths(key):
        if key in counts:
            return counts[key]
        if key in visiting or len(visiting) >= 32:
            raise ValueError(f"{paths[key]} 사업 경로가 순환하거나 너무 깊다.")
        visiting.add(key)
        doc = documents[key]
        paths_by_region = {}
        for route in doc.get("regions", []):
            paths_by_region[route.rsplit("/", 1)[0]] = 1
        scope = set(doc.get("projectRegions", []))
        for parent, _ in doc.get("projectParents", []):
            upper = documents.get(parent, {}).get("projectRole")
            if upper not in ("대상", "사업") or (doc["projectRole"] == "대상" and upper != "대상"):
                raise ValueError(f"{paths[key]} 상위 사업 {parent}의 문서와 성격을 확인한다.")
            available = count_paths(parent)
            if scope and scope.isdisjoint(available):
                raise ValueError(f"{paths[key]} 지정한 지역에 상위 사업 {parent}가 없다.")
            for route, count in available.items():
                if not scope or route in scope:
                    paths_by_region[route] = paths_by_region.get(route, 0) + count
        if scope - paths_by_region.keys():
            raise ValueError(f"{paths[key]} 상위 사업에 없는 지역이 포함됐다.")
        n = sum(paths_by_region.values())
        visiting.remove(key)
        if not 0 < n <= 1000:
            raise ValueError(f"{paths[key]} 사업 탐색 경로 수를 확인한다.")
        counts[key] = paths_by_region
        return paths_by_region
    for key, doc in documents.items():
        if "projectRole" in doc:
            count_paths(key)
    for key, target, kind, _ in record_links:
        obj = documents.get(target, {})
        if (obj.get("type") != ("조직" if kind in ORGANIZATION_RECORD_KINDS else "사업")
                or obj.get("root") or (kind == "단지등록" and obj.get("projectRole") != "대상")
                or tuple(sorted((key, target))) in related_pairs):
            raise ValueError(f"{paths[key]} {kind} 연결의 대상 또는 중복을 확인한다.")
    seen_links = set()
    for document_id, target, forward, reverse, ref in links:
        if target not in documents or target == document_id:
            raise ValueError(f"{paths[document_id]} 연결할 문서 {target}을 확인한다.")
        edge = (document_id, target, forward, reverse, ref)
        if target < document_id:
            edge = (target, document_id, reverse, forward, ref)
        if edge in seen_links:
            raise ValueError(f"{paths[document_id]} {document_id}와 {target}의 관계가 중복된다.")
        seen_links.add(edge)
    for document_id, target in references:
        if target not in documents or target == document_id:
            raise ValueError(f"{paths[document_id]} 관련 문서 {target}을 확인한다.")
    for document_id, targets in inline_targets.items():
        for target in targets:
            target = case_redirects.get(target, target)
            if target not in documents or target == document_id:
                raise ValueError(f"{paths[document_id]} 본문 링크의 대상 문서 {target}을 확인한다.")
    return {
        "release": {"schemaVersion": SCHEMA_VERSION, "id": version, "asOf": as_of, "initialDocument": initial_document},
        "documents": documents,
        "sources": sources,
        "links": links,
        "references": references,
        "recordLinks": record_links,
        **({"caseRedirects": case_redirects} if case_redirects else {}),
    }


def keep_existing_order(data: dict, path: Path) -> dict | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig").strip()
    if not text.startswith(RELEASE_PREFIX) or not text.endswith(";"):
        raise ValueError(f"{path} 기존 배포본 형식을 확인한다.")
    previous = json.loads(text[len(RELEASE_PREFIX):-1])
    if previous.get("release", {}).get("schemaVersion") not in (1, 2, 3, 4, 5, SCHEMA_VERSION):
        raise ValueError(f"{path} 기존 배포본의 자료 형식이 다르다.")

    for field in ("documents", "sources"):
        current = data[field]
        data[field] = {**{key: current[key] for key in previous[field] if key in current}, **current}
    for field in ("links", "references"):
        rank = {frozenset(row[:2]): index for index, row in enumerate(previous[field])}
        data[field].sort(key=lambda row: rank.get(frozenset(row[:2]), len(rank)))
    return previous


def write_release(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = RELEASE_PREFIX + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(text)
            handle.close()
            temporary.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Markdown 문서로 탐색 시안의 공통 배포본을 만든다.")
    parser.add_argument("--version", required=True, help="자료 배포본 버전. 예시 2026-12-24.1")
    parser.add_argument("--as-of", required=True, help="자료 기준일. 형식 YYYY-MM-DD")
    parser.add_argument("--initial-document", default="team", help="처음 열 문서 ID")
    parser.add_argument("--documents", type=Path, default=ROOT / "design/문서")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.as_of):
            raise ValueError("자료 기준일은 YYYY-MM-DD 형식이어야 한다.")
        if not nonempty_string(args.version):
            raise ValueError("자료 배포본 버전을 입력한다.")
        paths: dict[str, Path] = {}
        data = make_release(
            args.documents, args.version, date.fromisoformat(args.as_of).isoformat(), args.initial_document,
            document_paths=paths,
        )
        previous = keep_existing_order(data, args.output if args.output.is_file() else DEFAULT_OUTPUT)
        track_history = args.output.resolve() == DEFAULT_OUTPUT and args.documents.resolve() == ROOT / "design/문서"
        if track_history:
            history = load_history(args.documents)
            register_documents(history, data, previous, paths, args.documents)
        write_release(args.output, data)
        if track_history:
            write_history(args.documents, history)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"문서 {len(data['documents'])}건을 저장했다. {args.output}")


if __name__ == "__main__":
    main()
