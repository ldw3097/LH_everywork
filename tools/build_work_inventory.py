#!/usr/bin/env python3
"""Generate the local LH work inventory from a shared JS release."""

import argparse
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RELEASE = ROOT / "design/data/공통-배포본.js"
DEFAULT_PREVIEW = ROOT / "design/탐색-예시.html"
DEFAULT_OUTPUT = ROOT / "research/work-expansion/업무현황.html"
PREFIX = re.compile(r"^\s*globalThis\.LH_COMMON_DATA\s*=\s*")
TYPES = ("조직", "규정", "자료", "사업")
ORG_ROLE = re.compile(r"담당함|수행함|총괄함")
GENERAL_RULES = {"annex", "rule"}


def read_release(path):
    source = path.read_text(encoding="utf-8-sig")
    prefix = PREFIX.match(source)
    if not prefix:
        raise ValueError(f"공통 배포본 JS 형식이 아닙니다. {path}")
    release = json.loads(source[prefix.end() :].rstrip().removesuffix(";"))
    if not isinstance(release, dict) or not isinstance(release.get("documents"), dict):
        raise ValueError(f"공통 배포본에 문서 목록이 없습니다. {path}")
    return release


def inline_targets(value):
    if isinstance(value, dict):
        target = value.get("target")
        if isinstance(target, str) and "label" in value:
            yield target
        for item in value.values():
            yield from inline_targets(item)
    elif isinstance(value, list):
        for item in value:
            yield from inline_targets(item)


def body_size(doc):
    total = len(doc.get("intro", ""))
    for section in doc.get("sections", []):
        for block in section.get("blocks", []):
            if block.get("kind") != "mermaid":
                total += len(block.get("text", ""))
                total += sum(len(item.get("text", "")) for item in block.get("items", []))
    return total


def inventory(data):
    documents = data["documents"]
    work = {key: doc for key, doc in documents.items() if doc.get("type") == "업무" and not doc.get("root")}
    excluded = sum(doc.get("type") == "업무" and bool(doc.get("root")) for doc in documents.values())
    links = defaultdict(lambda: defaultdict(set))
    children = defaultdict(list)
    for key, doc in work.items():
        if doc.get("parent") in work:
            children[doc["parent"]].append(key)

    def add(left, right, organization=False):
        for key, other in ((left, right), (right, left)):
            if key not in work or other not in documents:
                continue
            kind = documents[other].get("type")
            if kind not in TYPES or (kind == "조직" and not organization):
                continue
            if kind == "규정" and other in GENERAL_RULES:
                continue
            links[key][kind].add(other)

    for left, right, forward, reverse, *_ in data.get("links", []):
        add(left, right, bool(ORG_ROLE.search(forward) and ORG_ROLE.search(reverse)))
    for edge in (*data.get("references", []), *data.get("recordLinks", [])):
        add(*edge[:2])
    for key, doc in documents.items():
        for target in inline_targets(doc):
            add(key, target)

    @lru_cache(maxsize=None)
    def route(key):
        doc = work[key]
        parent = doc.get("parent")
        if parent in work:
            top, lineage = route(parent)
            return top, f"{lineage} › {work[parent]['title']}"
        parts = [part.strip() for part in (doc.get("group") or "분류 없음").split("/") if part.strip()]
        return parts[0], " › ".join(parts)

    rows = []
    used_titles = {}
    for key, doc in work.items():
        top, lineage = route(key)
        related = [links[key][kind] for kind in TYPES] + [children[key]]
        ordered = [sorted(keys, key=lambda value: (documents[value]["title"], value)) for keys in related]
        for keys in ordered:
            used_titles.update((other, documents[other]["title"]) for other in keys)
        rows.append(
            [
                key,
                doc["title"],
                top,
                lineage,
                ordered,
                body_size(doc),
                doc.get("intro", ""),
                [section["title"] for section in doc.get("sections", [])],
            ]
        )
    rows.sort(key=lambda row: (row[2], row[3], row[1], row[0]))
    return rows, used_titles, excluded


HTML = r"""<!doctype html>
<html lang="ko">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LH 업무백과 | 업무 문서 현황</title>
<style>
:root{color-scheme:light;--ink:#172b3e;--muted:#536b7e;--line:#dbe4eb;--active:#075d54;--blue:#005aa8}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0 auto;max-width:1160px;background:#f7f9fb;color:var(--ink);padding:36px 24px;font:15px/1.55 -apple-system,"Malgun Gothic",sans-serif;word-break:keep-all}
header,nav,.controls,.pager{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
header,.controls,.pager{justify-content:space-between}header,small,footer,.stats{color:var(--muted);font-size:13px}header strong{color:var(--blue);font-size:15px}h1{font-size:29px;letter-spacing:-.7px;margin:20px 0 14px}
button,input,select{font:inherit;background:white;padding:7px 12px;border-radius:6px;border:1px solid var(--line);color:var(--ink)}button,select,summary{cursor:pointer}button[aria-pressed=true]{color:white;background:var(--active);border-color:var(--active)}button:disabled{cursor:default;opacity:.55}button:focus-visible,summary:focus-visible,a:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
nav{margin:0 0 12px}.filters{display:flex;gap:8px;flex-wrap:wrap}input{width:240px;max-width:100%}.stats{margin:17px 0 8px;line-height:1.7}section{background:white;border:1px solid var(--line);border-radius:10px;overflow:auto}
table{width:100%;border-collapse:collapse;min-width:710px}td,th{text-align:center;border-bottom:1px solid #ebeff2;padding:9px 10px}th{font-size:13px;background:#eff4f6;color:#465e72;white-space:nowrap}td:first-child,th:first-child{text-align:left;padding-left:17px}td:first-child{min-width:235px;width:44%}summary{font-weight:650;color:var(--active)}a{color:var(--blue);text-decoration:none}.empty{color:#657b8d}
aside{font-size:14px;margin:8px 0 3px;background:#f6f9fb;padding:11px;border-radius:6px}aside p{margin:0 0 6px}aside a{display:inline-block;margin:0 10px 2px 0}aside b{font-size:13px;display:block;margin-top:8px}
.pager{margin:12px 0 20px}.pager div{display:flex;gap:8px}footer p{margin:0}
@media(max-width:600px){body{padding:20px 12px}h1{font-size:24px}.filters{width:100%}.filters input{width:100%}}
</style>
<header><strong>LH 업무백과</strong><span id="release"></span></header>
<h1 id="heading" tabindex="-1">업무 문서 현황</h1>
<nav id="tabs" aria-label="업무 분류"></nav>
<div class="controls"><div class="filters"><input id="query" type="search" placeholder="업무명 또는 분류 검색" aria-label="업무 검색"><select id="filter" aria-label="연결 상태"></select></div><button id="reset" type="button">초기화</button></div>
<p id="info" class="stats" aria-live="polite"></p>
<section aria-label="업무 목록"><table><thead><tr><th scope="col">업무명</th><th scope="col">담당 조직</th><th scope="col">개별 규정</th><th scope="col">자료</th><th scope="col">사업</th><th scope="col">하위 업무</th><th scope="col">본문 글자</th></tr></thead><tbody id="rows"></tbody></table></section>
<div class="pager" id="pager"><small id="range"></small><div><button id="previous" type="button">이전</button><button id="more" type="button">더 보기</button></div></div>
<footer><p id="notes"></p></footer>
<script id="inventory" type="application/json">__DATA__</script>
<script>
const {rows, titles, release, excluded, preview, pageSize, shortLimit} = JSON.parse(document.getElementById('inventory').textContent)
const el = id => document.getElementById(id)
const number = new Intl.NumberFormat('ko-KR')
const norm = text => text.normalize('NFC').toLowerCase().replace(/\s+/g, '')
const labels = ['담당 조직', '개별 규정', '자료', '사업', '하위 업무']
const filters = [['all', '전체 연결 상태'], ['org', '담당 조직 미지정'], ['rule', '개별 규정 연결 없음'], ['data', '자료 연결 없음'], ['project', '사업 연결 없음'], ['child', '하위 업무 있음'], ['short', `본문 ${shortLimit}자 미만`]]
const searchable = rows.map(row => ({row, name:norm([row[1], row[3], row[0]].join(' '))}))
let group = null
let matches = []
let page = 0
function make(tag, text, style) {
 const node = document.createElement(tag)
 if (text !== undefined) node.textContent = text
 if (style) node.className = style
 return node
}
function link(id, name) {
 const a = make('a', name || titles[id] || id)
 const target = new URL(preview)
 target.searchParams.set('doc', id)
 a.href = target.href
 a.target = '_blank'
 a.rel = 'noopener'
 return a
}
function tableRow(row) {
 const [id,name,,lineage,related,size,intro,toc] = row
 const line = make('tr')
 const title = make('td')
 const details = make('details')
 details.append(make('summary',name))
 details.addEventListener('toggle', () => {
  if (!details.open || details.childElementCount > 1) return
  const aside = make('aside')
  if (intro) aside.append(make('p',intro))
  aside.append(link(id,'업무 문서 열기 ↗'))
  if (toc.length) aside.append(make('b','목차'), make('span',toc.join(' · ')))
  related.forEach((items,index) => {
   if (items.length) aside.append(make('b',labels[index]),...items.map(value => link(value)))
  })
  details.append(aside)
 })
 title.append(make('small',lineage),details)
 line.append(title)
 for (const items of related) {
  const cell = make('td')
  cell.append(items.length ? make('span',number.format(items.length)) : make('span','–','empty'))
  line.append(cell)
 }
 line.append(make('td',number.format(size)))
 return line
}
function renderPage() {
 const start = page * pageSize
 const end = Math.min(start + pageSize,matches.length)
 const body = el('rows')
 const fragment = document.createDocumentFragment()
 for (const row of matches.slice(start,end)) fragment.append(tableRow(row))
 if (!matches.length) {
  const line = make('tr')
  const cell = make('td','검색 결과가 없다.','empty')
  cell.colSpan = 7
  line.append(cell)
  fragment.append(line)
 }
 body.replaceChildren(fragment)
 el('pager').hidden = !matches.length
 el('range').textContent = matches.length ? `${number.format(start+1)}–${number.format(end)} / ${number.format(matches.length)}건` : ''
 el('previous').disabled = page === 0
 el('more').disabled = end >= matches.length
}
function render() {
 const filter = el('filter').value
 const query = norm(el('query').value)
 const status = {org:0,rule:1,data:2,project:3}
 const totals = [0,0,0,0]
 matches = []
 for (const {row,name} of searchable) {
  if ((group !== null && group !== row[2]) || !name.includes(query)) continue
  const counts = row[4]
  if ((filter === 'short' && row[5] >= shortLimit) || (filter === 'child' && !counts[4].length)) continue
  if (Object.hasOwn(status,filter) && counts[status[filter]].length) continue
  matches.push(row)
  totals.forEach((_,i) => {if (counts[i].length) totals[i] += 1})
 }
 el('info').textContent = [`선택한 업무 ${number.format(matches.length)}건`, ...totals.map((v,i)=>`${labels[i]} 연결 ${number.format(v)}건`)].join(' · ')
 for (const button of el('tabs').children) button.setAttribute('aria-pressed',String((button.dataset.group || null) === group))
 page = 0
 renderPage()
}
const groups = new Map()
for (const row of rows) groups.set(row[2], (groups.get(row[2]) || 0) + 1)
for (const [value,count] of [[null,rows.length], ...groups]) {
 const button = make('button',`${value || '전체'} ${number.format(count)}`)
 button.type = 'button'
 if (value) button.dataset.group = value
 button.addEventListener('click', () => {group = value;render()})
 el('tabs').append(button)
}
for (const [value,label] of filters) {
 const opt = make('option',label)
 opt.value = value
 el('filter').append(opt)
}
el('release').textContent = [release.asOf && `자료 기준일 ${release.asOf.replaceAll('-','.')}`, release.id && `데이터판 ${release.id}`].filter(Boolean).join(' · ')
el('notes').textContent = [`${excluded ? `업무 구분 루트 ${number.format(excluded)}건은 제외한 수치이다.` : ''}`, '담당 조직은 담당·수행·총괄이 명시된 관계를 센다. 개별 규정 수에서 직제규정 시행세칙과 별표 6을 제외한다. 관계와 본문 링크는 중복을 제거한다. 본문 글자 수는 개요·문단·목록의 공백 포함 길이이다.'].filter(Boolean).join(' ')
el('query').addEventListener('input',render)
el('filter').addEventListener('change',render)
el('reset').addEventListener('click',() => {group=null;el('query').value='';el('filter').value='all';render()})
function move(change) {
 page += change
 renderPage()
 el('heading').focus({preventScroll:true})
 el('heading').scrollIntoView({block:'start'})
}
el('previous').addEventListener('click',() => move(-1))
el('more').addEventListener('click',() => move(1))
render()
</script>
</html>
"""


def write_report(input_path, output_path, preview_path, page_size):
    data = read_release(input_path)
    rows, titles, excluded = inventory(data)
    release = data.get("release", {})
    payload = {
        "rows": rows,
        "titles": titles,
        "release": {"id": release.get("id"), "asOf": release.get("asOf")},
        "excluded": excluded,
        "preview": preview_path.resolve().as_uri(),
        "pageSize": page_size,
        "shortLimit": 300,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    with tempfile.NamedTemporaryFile(
        dir=output_path.parent, mode="w", encoding="utf-8", delete=False
    ) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(HTML.replace("__DATA__", encoded, 1))
            handle.close()
            temporary.chmod(0o644)
            temporary.replace(output_path)
        finally:
            temporary.unlink(missing_ok=True)
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "release", nargs="?", type=Path, default=DEFAULT_RELEASE, help="공통 배포본 JS 경로"
    )
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT, help="현황표 HTML 출력 경로")
    parser.add_argument("--preview", type=Path, default=DEFAULT_PREVIEW, help="문서 링크 대상 탐색 시안")
    parser.add_argument("--page-size", type=int, choices=range(120, 201), metavar="120–200", default=160)
    args = parser.parse_args()
    if args.release.resolve() == args.output.resolve() or args.preview.resolve() == args.output.resolve():
        parser.error("입력 배포본 또는 탐색 시안과 다른 출력 경로를 사용하세요.")
    try:
        total = write_report(args.release, args.output, args.preview, args.page_size)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"업무 {total:,}건 · {args.output}")


if __name__ == "__main__":
    main()
