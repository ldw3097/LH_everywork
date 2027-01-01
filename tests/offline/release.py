"""Check a built HTML release, including every compressed block, without a browser."""

import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
BLOCK = re.compile(rb'<script type="application/octet-stream" id="lh-([^"]+)" data-size="(\d+)">([^<]+)</script>')


def unpack(block):
    key, size, payload = block
    data = subprocess.check_output(["zstd", "-dcq"], input=base64.b64decode(payload, validate=True))
    assert len(data) == int(size), key
    return key.decode(), data if key == b"mermaid" else json.loads(data)


def check(path):
    blocks = BLOCK.findall(path.read_bytes())
    with ThreadPoolExecutor(max_workers=5) as pool:
        archive = dict(pool.map(unpack, blocks))
    assert len(blocks) == len(archive)
    index, manifest = archive["index"], archive["manifest"]
    titles = {row[0]: row[2] for row in index["titles"]}
    assert len(titles) == len(index["titles"])
    ids = set(titles)
    tree = [row[2] for row in index["tree"] if row[2]]
    assert set(tree) == ids == manifest["articles"].keys() == manifest["sequences"].keys()
    # Separate record IDs can legitimately share a title across different paths.
    nodes = {row[0]: row for row in index["tree"]}
    paths = {}
    for pos, _, doc, _, _ in index["tree"]:
        if not doc:
            continue
        labels = []
        while pos is not None:
            _, pos, key, _, label = nodes[pos]
            labels.append(label or titles[key])
            assert len(labels) <= len(nodes), doc
        other = paths.setdefault(tuple(labels), doc)
        assert other == doc, (other, doc, labels)
    redirects = manifest["redirects"]
    assert set(redirects.values()) <= ids
    counts = Counter(blocks=len(blocks), positions=len(tree), documents=len(ids))
    fields, bodies, seen = set(), set(), set()
    for key, rows in archive.items():
        if key.startswith("fields-"):
            fields.update(row[0] for row in rows)
        elif key.startswith("advanced-body-"):
            bodies.update(row[0] for row in rows)
        elif key.startswith("article-"):
            for article in rows:
                doc, page = article["id"], article["offlinePage"]
                assert doc not in seen and titles[doc] == page["title"], doc
                assert key == "article-" + str(manifest["articles"][doc]), doc
                seen.add(doc)
                text = page["body"]
                links = re.findall(r"\]\(doc:([\w-]+)\)", text)
                related = page["related"]
                relations = [row["target"] for row in page["relations"]]
                for target in links + related + relations:
                    assert redirects.get(target, target) in ids, (doc, target)
                notes = re.findall(r"^\[\^([^\]]+)\]:", text, re.M)
                refs = set(re.findall(r"\[\^([^\]]+)\]", text))
                assert refs == set(notes) and len(notes) == len(refs), (doc, refs - set(notes))
                counts.update(links=len(links), related=len(related), relations=len(relations),
                              notes=len(notes), diagrams=text.count("```mermaid"))
    assert ids == seen == bodies
    assert fields == set(manifest["sequences"].values())
    assert archive["mermaid"] == (ROOT / "design/app/vendor/mermaid-tiny/mermaid.tiny.js").read_bytes()
    print(index["release"]["id"], dict(counts))
    return archive


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist/LH-업무백과.html")
