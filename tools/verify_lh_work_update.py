"""Check the 2026-12-26 work review against source records, Markdown and release data."""
import csv
import gzip
import hashlib
import json
import re
from collections import Counter
from html import escape
from pathlib import Path

from build_preview_data import read_front_matter, parse_body, verify_evidence

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / 'research/open-records-20261226'
PUBLIC = ROOT / 'sources/lh-public'
EVIDENCE = PUBLIC / 'work-evidence-20261226'
DESIGN = ROOT / 'design'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def table(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream, delimiter='\t'))


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def check_sources():
    web = {s['id']: s for s in read(EVIDENCE / 'web.json')}
    reports = {str(s['id']) for s in read(EVIDENCE / 'lhri.json')}
    hashes = {}
    for row in table(EVIDENCE / 'sources.tsv'):
        path = (ROOT / row['로컬파일']).resolve()
        require(path.is_relative_to(EVIDENCE) and path.is_file(), path)
        if path not in hashes:
            hashes[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        require(path.stat().st_size == int(row['바이트']) and hashes[path] == row['SHA256'], path)
    numbers = set()
    for line in (EVIDENCE / 'records.jsonl').read_text(encoding='utf-8').splitlines():
        record = json.loads(line)
        path = (ROOT / record['file']).resolve()
        require(path.is_relative_to(PUBLIC / 'open-records-20261226'), path)
        with gzip.open(path) as stream:
            entry = json.load(stream)['resultData']['data'][record['row'] - 1]
        require(entry['GVRNNM'] == '한국토지주택공사'
                and entry['PRDNNSTRGSTNO'] == record['number']
                and entry['PRDNDT'][:8] == record['date']
                and entry['UNTBSNM'] == record['unit']
                and record['keyword'] in ' '.join(entry['TITLE'].split()), record['number'])
        numbers.add(record['number'])
    return web, reports, numbers


def check_entries(rows, sources):
    web, reports, numbers = sources
    expected = {s['key']: s['name'] for s in read(REVIEW / 'analysis.json')['cases']
                if s['status'] in ('누락후보', '본문보강') or s['key'] == 'housing15'}
    units = read(REVIEW / 'units.json')
    for label, prefix in [('부분대응', 'partial'), ('누락후보', 'absent')]:
        selected = [s for s in units if s['status'] == label]
        expected.update({prefix + str(i): x['name'] for i, x in enumerate(selected)})
    original = {r['후보키']: r['검토항목'] for r in rows if r['검토단위'] != '본문 전수검사'}
    require(len(rows) == len({r['후보키'] for r in rows}), '중복된 검토 항목')
    require(expected == original, '원 분석표와 반영 내역 불일치')
    raw = (DESIGN / 'data/공통-배포본.js').read_text(encoding='utf-8')
    version = json.loads(raw.split('=', 1)[1].rstrip().removesuffix(';'))
    history = {r['문서 ID']: r for r in table(DESIGN / '문서/문서 추가 이력.tsv')}
    added = {r['문서ID'] for r in rows if r['반영방식'] == '신규'}
    require(added == {k for k, r in history.items() if r['추가판'] == '2026-12-26.1'}, '추가 이력 불일치')
    visited = set()
    for r in rows:
        key = r['문서ID']
        file = (ROOT / r['문서위치']).resolve()
        require(file.is_relative_to(DESIGN / '문서/업무'), file)
        m, body = read_front_matter(file)
        doc, notes = parse_body(file, body, m['title'])
        verify_evidence(file, m['evidence'], notes, PUBLIC)
        live = version['documents'][key]
        require(m['id'] == key and m['title'] == r['문서명'] == live['title']
                and live['type'] == '업무' and live['intro'] == doc['intro'], key)
        require(history[key]['상태'] == '배포 중', key)
        if key in added:
            require(m.get('group') or m.get('parent'), key)
            require(m.get('related') or m.get('relations'), key)
        headings = {a['title']: a for a in live['sections']}
        for title in r['추가절'].split(' | '):
            require(title in headings and '## ' + title in body, (key, title))
            section = headings[title]
            require(any(b.get('items') for b in section['blocks']), (key, title))
            for block in section['blocks']:
                for text in block.get('items', []):
                    require(text.get('ref'), (key, title))
            visited.add((key, title))
        for marker in r['근거식별자'].split(' | '):
            ev = m['evidence'][marker]
            loc = ev['locator']
            require(any('[^' + marker + ']' in line for line in body[:body.index('## 각주')]), (key, marker))
            require(version['sources'][marker] == notes[marker], (key, marker))
            if ev['file'].endswith('/web.json'):
                require(loc.split()[2] in web, loc)
            elif ev['file'].endswith('/lhri.json'):
                require(re.search(r'상세번호 (\d+)', loc)[1] in reports, loc)
            elif ev['file'].endswith('/records.jsonl'):
                require(set(loc.removeprefix('정보목록 등록번호 ').split(', ')) <= numbers, loc)
    return len(visited), version['release']['id']


def make_report(rows):
    # Only the review index is embedded. Article text and footnotes live in the preview.
    items = {}
    for r in rows:
        key = r['문서ID']
        value = items.setdefault(key, {'name': r['문서명'], 'new': False, 'topics': [], 'sections': []})
        value['new'] |= r['반영방식'] == '신규'
        if r['검토항목'] != value['name']:
            value['topics'].append(r['검토항목'])
        value['sections'] += r['추가절'].split(' | ')
    entries = []
    for key, item in sorted(items.items(), key=lambda pair: (not pair[1]['new'], pair[1]['name'])):
        kind = '신규' if item['new'] else '보강'
        sub = ' · '.join(dict.fromkeys(item['topics']))
        headings = ' · '.join(dict.fromkeys(item['sections']))
        entries.append(f'<tr data-kind="{kind}"><td>{kind}</td><td><a href="../../design/탐색-예시.html?doc={escape(key)}">{escape(item["name"])}</a><small>{escape(sub)}</small></td><td>{escape(headings)}</td></tr>')
    count = sum(x['new'] for x in items.values())
    layout = r"""<!doctype html>
<html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>LH 업무백과 · 업무 문서 반영 결과</title>
<style>
*{box-sizing:border-box}body{color:#192835;font:16px/1.6 system-ui,sans-serif;margin:auto;max-width:1180px;padding:36px 4%}
h1{font-size:clamp(24px,4vw,34px);letter-spacing:-.04em;margin:6px 0}
a{color:#055b94;text-decoration:none;font-weight:650}a:hover{text-decoration:underline}
p,small{color:#53687b}small{display:block;margin-top:4px}nav{display:flex;gap:10px;flex-wrap:wrap;align-items:center;position:sticky;top:0;background:white;padding:14px 0;border-bottom:2px solid #163951}
button,input{padding:9px 15px;border-radius:7px;background:white;border:1px solid #b7c6d2;font:inherit;color:inherit}button{cursor:pointer}input{flex:1;min-width:170px}
button[aria-pressed=true]{background:#123f61;color:white}table{border-collapse:collapse;text-align:left;width:100%;table-layout:fixed}
th,td{vertical-align:top;padding:15px 8px;border-bottom:1px solid #d8e1e8;overflow-wrap:anywhere}
th:first-child{width:62px}th:nth-child(2){width:42%}td:first-child{font-size:14px;color:#52687a}
tr[data-kind=신규] td:first-child{color:#066951;font-weight:700}#count{font-variant-numeric:tabular-nums;min-width:54px;text-align:right}
</style>
<main><a href="../../design/탐색-예시.html">LH 업무백과</a>　2026.12.26
<h1>업무 문서 반영 결과</h1>
<p>신규 @NEW@건 · 기존 보강 @EDIT@건　<a href="업무반영결과.tsv">검토 항목별 대조표</a></p>
<p>문서명을 누르면 탐색 시안에서 본문과 출처가 열린다. 작은 글씨는 대조에 사용한 공개 목록의 분류명이나 절차명이다. 같은 문서로 합친 항목은 한 줄로 표시한다.</p>
<nav aria-label="문서 필터"><button aria-pressed="true">전체</button><button aria-pressed="false">신규</button><button aria-pressed="false">보강</button><input type="search" aria-label="문서 검색" placeholder="문서명, 검토 항목, 추가된 내용 검색"><span id="count" aria-live="polite"></span></nav>
<table><thead><tr><th>구분</th><th>업무 문서</th><th>추가된 내용</th></tr></thead><tbody>@ROWS@</tbody></table></main>
<script>
const q=document.querySelector('input'),buttons=[...document.querySelectorAll('button')],rows=[...document.querySelectorAll('tbody tr')]
function filter(){
 const type=buttons.find(b=>b.getAttribute('aria-pressed')==='true').textContent
 const terms=q.value.trim().toLowerCase().split(/\s+/)
 let n=0
 for(const r of rows){
   r.hidden=!(type==='전체'||r.dataset.kind===type)||!terms.every(t=>r.textContent.toLowerCase().includes(t))
   if(!r.hidden)n++
 }
 document.getElementById('count').textContent=n+'건'
}
for(const b of buttons)b.onclick=()=>{for(const x of buttons)x.setAttribute('aria-pressed',String(b===x));filter()}
q.oninput=filter;filter()
</script></html>"""
    page = layout.replace('@NEW@', str(count)).replace('@EDIT@', str(len(items)-count)).replace('@ROWS@', '\n'.join(entries))
    (REVIEW / '업무반영결과.html').write_text(page, encoding='utf-8')


if __name__ == '__main__':
    data = table(REVIEW / '업무반영결과.tsv')
    sections, version = check_entries(data, check_sources())
    make_report(data)
    print(version, len(data), '항목', len({r['문서ID'] for r in data}), '문서', sections, '절')
    print(Counter((r['검토단위'], r['반영방식']) for r in data))
