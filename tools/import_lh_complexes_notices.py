#!/usr/bin/env python3
"""Import two LH complex CSV snapshots and an authenticated public notices response."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from build_preview_data import ROOT, read_front_matter


DOCUMENTS = ROOT / 'design/문서'
NATIONAL_FILE = 'lh-complex-20260810.csv'
RENTAL_FILE = 'lh-construction-rental-20261209.csv'
NOTICE_FILE = 'lh-lease-notices-20261224.json'
MATCH_FILE = '사업 연결 근거.tsv'
COMPLEX_MARK = '단지등록-'
NOTICE_MARK = '공고등록-'
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]*')
NATIONAL_CITATION = '한국토지주택공사, 「전국 LH아파트 단지정보」, 2026년 8월 10일 기준. 공공데이터포털 파일데이터, 자료번호 15080989.'
RENTAL_CITATION = '한국토지주택공사, 「임대주택단지정보_건설」, 2026년 12월 9일 기준. 공공데이터포털 파일데이터, 자료번호 15050700.'
NOTICE_CITATION = '한국토지주택공사, 「분양임대공고문 조회 서비스」, 2026년 12월 24일 조회. 공공데이터포털 오픈API, 자료번호 15058530.'


@dataclass(frozen=True)
class Citation:
    key: str
    file: str
    locator: str
    text: str


@dataclass(frozen=True)
class LinkedDocument:
    id: str
    title: str
    citation: Citation
    description: str


def tidy(value: str) -> str:
    return ' '.join(value.split())


def public_address(value: str) -> str:
    # The public tables include some individual dwelling units. Display location
    # at the building or road-address level.
    return re.sub(
        r'\s*[,;]?\s*(?<!\d)(?:(?:제\s*)?[A-Za-z0-9-]+\s*동\s*)?'
        r'(?:제\s*)?\d+(?:-\d+)?\s*호(?=\s|[,;)\]]|$)[^)]*',
        '', tidy(value),
    ).strip(' ,;(-')


def file_citation(directory: Path, filename: str, key: str, locator: str, heading: str) -> Citation:
    return Citation(key, (directory / filename).relative_to(ROOT).as_posix(), locator, f'{heading} {locator}.')


def read_csv(path: Path) -> list[tuple[int, dict[str, str]]]:
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream)
        fields = next(reader)
        rows = []
        while True:
            first_line = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                return rows
            if len(values) != len(fields):
                raise ValueError(f'{path}:{first_line} CSV 열 수를 확인한다.')
            rows.append((first_line, {key: tidy(value) for key, value in zip(fields, values)}))


def line_ranges(numbers: list[int]) -> str:
    ranges = []
    first = last = numbers[0]
    for line in numbers[1:]:
        if line != last + 1:
            ranges.append(str(first) if first == last else f'{first}~{last}')
            first = line
        last = line
    ranges.append(str(first) if first == last else f'{first}~{last}')
    return '·'.join(ranges)


def identifier(value: str) -> str:
    if not IDENTIFIER.fullmatch(value):
        raise ValueError(f'원천 식별자 형식이 잘못되었다. {value!r}')
    return value.lower()


def compact_aliases(title: str, *values: str) -> list[str]:
    seen = {''.join(title.casefold().split())}
    aliases = []
    for value in values:
        key = ''.join(value.casefold().split())
        if key and key not in seen:
            aliases.append(value)
            seen.add(key)
    return aliases


def doc_link(text: str, doc_id: str) -> str:
    return f'[{text.replace("[", "［").replace("]", "］")}](doc:{doc_id})'


def metadata_text(metadata: dict) -> str:
    return '\n'.join(['---', *(f'{field}: {json.dumps(value, ensure_ascii=False)}' for field, value in metadata.items()), '---'])


def evidence_entry(citation: Citation) -> dict[str, str]:
    return {'file': citation.file, 'locator': citation.locator}


def note_line(citation: Citation) -> str:
    return f'[^{citation.key}]: 출처 — {citation.text}'


def render_source_document(
    linked: LinkedDocument, aliases: list[str], description: str, sections: list[str],
    citations: list[Citation], targets: list[str],
) -> str:
    metadata = {
        'id': linked.id, 'type': '자료', 'title': linked.title, 'aliases': aliases,
        'source_file': citations[0].file, 'evidence': {note.key: evidence_entry(note) for note in citations},
    }
    if targets:
        metadata['related'] = targets
    return '\n\n'.join([
        metadata_text(metadata), f'# {linked.title}', description, *sections,
        '## 각주', '\n'.join(map(note_line, citations)),
    ]) + '\n'


def section(title: str, lines: list[str]) -> str:
    return f'## {title}\n\n' + '\n'.join(f'- {line}' for line in lines)


def units(value: str, unit: str) -> str:
    return f'{int(value):,}{unit}' if value.isdecimal() else value


def render_complex(
    directory: Path, code: str, national, rental: list[tuple[int, dict[str, str]]], targets: list[str],
) -> tuple[LinkedDocument, str]:
    doc_id = f'complex_{identifier(code)}'
    overview = national[1] if national else {}
    detail = rental[0][1] if rental else {}
    title = overview.get('단지명') or detail.get('단지명') or f'LH 단지 자료 {code}'
    citations = []
    sections = []

    if national:
        page = f'원본 CSV {national[0]}행(제목행 포함), 단지코드 {code}'
        main = file_citation(directory, NATIONAL_FILE, f'{COMPLEX_MARK}{doc_id}-전국', page, NATIONAL_CITATION)
        citations.append(main)
        fields = {
            '지역본부': overview['지역본부'],
            '주소': public_address(overview['주소']),
            '주택유형': overview['주택유형'],
            '임대유형': overview['임대유형'],
            '세대수': units(overview['세대수'], '세대'),
            '동수': units(overview['동수'], '동'),
            '준공일': overview['준공일'],
            '입주지정 시작일': overview['입주지정시작일'],
            '입주지정 종료일': overview['입주지정종료일'],
        }
        lines = [f'{label} {value} [^{main.key}]' for label, value in fields.items() if value]
        if lines:
            sections.append(section('전국 단지정보', lines))

    if rental:
        page = f'원본 CSV {line_ranges([line for line, _ in rental])}행(제목행 포함), 단지코드 {code}'
        appendix = file_citation(directory, RENTAL_FILE, f'{COMPLEX_MARK}{doc_id}-건설임대', page, RENTAL_CITATION)
        citations.append(appendix)
        fields = {
            '지역본부명': detail['지역본부명'],
            '지역본부코드': detail['지역본부코드'],
            '단지명': detail['단지명'] if detail['단지명'] != title else '',
            '주소': public_address(detail['주소']),
            '준공일': detail['준공일자'],
            '구분': detail['구분'],
        }
        lines = [f'{label} {value} [^{appendix.key}]' for label, value in fields.items() if value]
        sections.append(section('건설임대 단지정보', lines))

        lines = []
        counts = Counter(
            (row['공급유형'], row['형명'], row['공급면적'], row['세대수']) for _, row in rental
        )
        for (supply, model, area, households), count in counts.items():
            parts = [
                supply, f'형명 {model}' if model else '', f'공급면적 {area}㎡' if area else '',
                units(households, '세대'),
            ]
            if count > 1:
                parts.append(f'같은 값이 원본에 {count}행')
            lines.append(f'{" · ".join(filter(None, parts))} [^{appendix.key}]')
        sections.append(section('건설임대 주택형별 공급', lines))

    main = citations[0]
    intro = f'한국토지주택공사 공개자료에 단지코드 {code}로 등록된 주택 자료이다.'
    if len(citations) == 2:
        intro += ' 두 자료의 수치는 각 판본과 집계 단위를 따른다.'
    description = f'단지코드 {code}'
    link = LinkedDocument(doc_id, title, main, description)
    aliases = compact_aliases(title, code, overview.get('단지명', ''), detail.get('단지명', ''))
    marks = ''.join(f' [^{note.key}]' for note in citations)
    return link, render_source_document(link, aliases, intro + marks, sections, citations, targets)


def render_notice(directory: Path, row: dict[str, str], targets: list[str]) -> tuple[LinkedDocument, str]:
    code = row['PAN_ID']
    doc_id = f'notice_{identifier(code)}'
    title = tidy(row['PAN_NM'])
    locator = f'응답 공고 ID {code}, 목록 {row["RNUM"]}번'
    citation = file_citation(directory, NOTICE_FILE, f'{NOTICE_MARK}{doc_id}', locator, NOTICE_CITATION)
    fields = {
        '공고 ID': code,
        '공고 유형': row['UPP_AIS_TP_NM'],
        '세부 유형': row['AIS_TP_CD_NM'],
        '공급 지역': row['CNP_CD_NM'],
        '게시일': row['PAN_NT_ST_DT'],
        '마감일(API 표기)': row['CLSG_DT'],
        '조회 시점 공고 상태': row['PAN_SS'],
    }
    lines = [f'{label} {tidy(value)} [^{citation.key}]' for label, value in fields.items() if tidy(value)]
    if row['CLSG_DT'] and row['CLSG_DT'] < row['PAN_NT_ST_DT']:
        lines.append(f'API에 표시된 마감일이 게시일보다 이르다. 실제 일정은 공고 본문에서 확인한다. [^{citation.key}]')
    summary = ' · '.join(tidy(row[k]) for k in ('PAN_NT_ST_DT', 'UPP_AIS_TP_NM', 'PAN_SS') if tidy(row[k]))
    link = LinkedDocument(doc_id, title, citation, summary)
    intro = f'LH청약플러스에서 제공하는 한국토지주택공사의 공급·모집 공고이다. [^{citation.key}]'
    return link, render_source_document(link, [code], intro, [section('공고 정보', lines)], [citation], targets)


def amend_project(metadata: dict, lines: list[str], additions: list[LinkedDocument]) -> str:
    divider = lines.index('## 각주')
    body = '\n'.join(lines[:divider]).strip()
    for heading in ('단지 등록 자료', '공급·모집 공고'):
        body = re.sub(rf'\n\n## {heading}\n.*?(?=\n\n## |\Z)', '', body, flags=re.S)

    evidence = {key: entry for key, entry in metadata.get('evidence', {}).items()
                if not key.startswith((COMPLEX_MARK, NOTICE_MARK))}
    old_notes = [line for line in lines[divider + 1:]
                 if not line.startswith((f'[^{COMPLEX_MARK}', f'[^{NOTICE_MARK}'))]
    metadata = {**metadata, 'evidence': evidence}
    for prefix, heading in ((COMPLEX_MARK, '단지 등록 자료'), (NOTICE_MARK, '공급·모집 공고')):
        subset = [item for item in additions if item.citation.key.startswith(prefix)]
        if not subset:
            continue
        bullet_lines = []
        for item in subset:
            note = item.citation
            bullet_lines.append(f'{doc_link(item.title, item.id)} · {item.description} [^{note.key}]')
            evidence[note.key] = evidence_entry(note)
            old_notes.append(note_line(note))
        body += '\n\n' + section(heading, bullet_lines)

    return f'{metadata_text(metadata)}\n\n{body}\n\n## 각주\n\n' + '\n'.join(old_notes).strip() + '\n'


def store(path: Path, text: str) -> None:
    if path.is_file() and path.read_text(encoding='utf-8') == text:
        return
    with NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(text)
            stream.close()
            temp.chmod(0o644)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path, help='보관된 CSV·JSON과 사업 연결 근거표 폴더')
    args = parser.parse_args()
    directory = args.snapshot.resolve()
    national_rows = read_csv(directory / NATIONAL_FILE)
    national = {row['단지코드']: (line, row) for line, row in national_rows}
    if len(national) != len(national_rows):
        raise ValueError('전국 단지정보 단지코드가 중복되었다.')
    rental = defaultdict(list)
    for line, row in read_csv(directory / RENTAL_FILE):
        rental[row['단지코드']].append((line, row))
    notice_payload = json.loads((directory / NOTICE_FILE).read_text(encoding='utf-8'))
    _, result = notice_payload
    notices = {row['PAN_ID']: row for row in result['dsList']}
    total = int(result['dsList'][0]['ALL_CNT'])
    if len(notices) != len(result['dsList']) or len(notices) != total or result['resHeader'][0]['SS_CODE'] != 'Y':
        raise ValueError('API 성공 코드, 전체 조회 건수와 고유 공고 ID를 확인한다.')
    complex_codes = (national.keys() | rental.keys()) - {'XXXXXX'}

    projects = {}
    for path in (DOCUMENTS / '사업').glob('*.md'):
        metadata, lines = read_front_matter(path)
        if 'project_role' in metadata:
            parser.error('이전 판 전용 가져오기 도구이다. 전환한 사업과 자료의 연결을 덮어쓸 수 없다.')
        projects[metadata['id']] = (path, metadata, lines)
    targets_by_record = defaultdict(list)
    with (directory / MATCH_FILE).open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream, delimiter='\t'):
            kind, key, target = (row[field] for field in ('구분', '원천 ID', '사업 ID'))
            valid_ids = notices if kind == '공고' else complex_codes if kind == '단지' else ()
            if key not in valid_ids or target not in projects or target in targets_by_record[kind, key]:
                raise ValueError(f'{MATCH_FILE} 원천과 연결 대상을 확인한다. {kind} {key} {target}')
            targets_by_record[kind, key].append(target)

    files = {}
    additions = defaultdict(list)
    for code in sorted(complex_codes):
        targets = targets_by_record['단지', code]
        linked, text = render_complex(directory, code, national.get(code), rental.get(code, []), targets)
        files[DOCUMENTS / '자료' / f'단지 {code} ({linked.id}).md'] = text
        for target in targets:
            additions[target].append(linked)
    for code, row in notices.items():
        targets = targets_by_record['공고', code]
        linked, text = render_notice(directory, row, targets)
        files[DOCUMENTS / '자료' / f'공고 {code} ({linked.id}).md'] = text
        for target in targets:
            additions[target].append(linked)

    for doc_id, (path, metadata, lines) in projects.items():
        if doc_id in additions or any(key.startswith((COMPLEX_MARK, NOTICE_MARK)) for key in metadata.get('evidence', {})):
            files[path] = amend_project(metadata, lines, additions[doc_id])
    for path, text in files.items():
        store(path, text)
    print(f'단지 자료 {len(complex_codes):,}건, 공고 자료 {len(notices):,}건, 사업 연결 {sum(map(len, additions.values())):,}건, 대상 사업 {len(additions):,}건')


if __name__ == '__main__':
    main()
