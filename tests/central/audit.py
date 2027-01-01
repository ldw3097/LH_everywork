"""Verify every public projection, path, edge direction and archive reference."""

import collections
import json
import sqlite3
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
db = sqlite3.connect(
    (Path(sys.argv[1]) if len(sys.argv) > 1 else root / "data-server/everywork.db")
    .resolve()
    .as_uri()
    + "?mode=ro",
    uri=True,
)
raw = (root / "design/data/공통-배포본.js").read_text()
old = json.loads(raw.split(" = ", 1)[1].strip().removesuffix(";"))
docs = old["documents"]
assert {
    r[0] for r in db.execute("SELECT id FROM legacy_history WHERE status='배포 중'")
} == set(docs)
assert dict(db.execute("SELECT old_id,target FROM redirects")) == old["caseRedirects"]
order = collections.defaultdict(list)
parents = {}
by_id = collections.defaultdict(set)
graph = {}
for key, parent, id, node in db.execute(
    "SELECT key,parent,document_id,node FROM tree_paths ORDER BY seq"
):
    order[parent].append(key)
    parents[key] = parent
    graph[key] = json.loads(node)
    if id:
        by_id[id].add(key)
assert [graph[k]["name"] for k in order[None]] == ["조직", "업무", "사업", "규정", "자료"]
assert {graph[k]["name"] for k in order["kind:4"]} == {
    "주택단지", "공고·고시", "계약·발주", "업무계획·보고서", "지침·매뉴얼", "기술기준·시방서",
    "서식", "경영공시·감사", "용어", "외부기관", "기타"
}
seen = set()


def check(key):
    assert key not in seen
    seen.add(key)
    n = graph[key]
    children = order[key]
    counts = [graph[k]["documentCount"] for k in children]
    assert counts == sorted(counts, reverse=True) and len(children) == n["childCount"]
    total = sum(check(k) for k in children)
    assert total == n["documentCount"], key
    return total + int(bool(n.get("id")))


for root_key in order[None]:
    check(root_key)
assert seen == set(graph)
pairs = collections.defaultdict(list)
records = collections.defaultdict(list)
refs = collections.defaultdict(list)
for edge in old["links"]:
    for id in edge[:2]:
        pairs[id].append(edge)
for a, b, *tail in old["recordLinks"]:
    records[a].append([b, *tail])
    records[b].append([a, *tail])
for a, b in old["references"]:
    refs[a].append(b)
    refs[b].append(a)
unread = set(docs)
for key, body in db.execute("SELECT id,model FROM articles"):
    unread.remove(key)
    article = json.loads(body)
    assert article["doc"] == docs[key] and key == article["id"]
    assert "sources/lh-public/" not in body and '"source_file"' not in body
    assert set(article["notes"]) <= old["sources"].keys()
    assert all(
        t in docs and d["title"] == docs[t]["title"]
        for t, d in article["details"].items()
    )
    assert [e for e in article["edges"] if key in e[:2]] == pairs[key]
    assert article["refs"] == refs[key] and article["records"] == records[key]
    assert {p[-1] for p in article["paths"]} == by_id[key]
    assert article["paths"]
    if docs[key]["type"] in ["자료", "용어", "외부기관", "기타"]:
        assert len(article["paths"]) == 1 and article["paths"][0][0] == "kind:4"
        if "group" in docs[key]:
            assert parents[key] == "folder:4:" + docs[key]["group"]
    for p in article["paths"]:
        assert [parents[k] for k in p] == [None] + p[:-1]
        scope = docs[key].get("projectRegions")
        if scope:
            assert graph[p[-1]]["region"] in scope
assert not unread
print(
    "OK",
    len(graph),
    "nodes and folders,",
    len(docs),
    "articles,",
    len(old["caseRedirects"]),
    "redirects",
)
