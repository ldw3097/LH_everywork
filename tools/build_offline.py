"""Pack a public SQLite reading release into a single, network-free HTML file."""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import string
import sqlite3
import subprocess
import tempfile
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BLOCK_SIZE = 160 * 1024
BEFORE_RESOURCE_ROOT = {
    "release": "2026-12-27.3",
    "fingerprint": "1a563d156d5590f9d32d8da623a7fbae70054e91af83d934ffc3126b9b0b0c6f",
    "maxRevision": 25364,
}
RESOURCE_ROOT_RELEASE = {
    "release": "2026-12-30.1",
    "fingerprint": "98a23266124752b14d2d61fe83ccc5801f3f48f5c41b946bf5cca62106b0c5b8",
    "maxRevision": 25365,
}
# Newest first. Include only releases with verified original revision IDs.
COMPATIBLE_RELEASES = [
    {
        "release": "2027-01-01.3",
        "fingerprint": "e10f65f6bfca130fdca58f871592f505651bd7cda7253211a8120b8c333fd933",
        "maxRevision": 25367,
    },
    {
        "release": "2027-01-01.2",
        "fingerprint": "b261fdcd16f0c7d86d701c49d9a5a19956d55e7998fc9c10328a34aee1da7ef8",
        "maxRevision": 25367,
    },
    {
        "release": "2027-01-01.1",
        "fingerprint": "87fb7323ffef94baa9d38e5292b694d097031781f3aa6245559748ddbff96422",
        "maxRevision": 25367,
    },
    RESOURCE_ROOT_RELEASE,
    BEFORE_RESOURCE_ROOT,
]


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def base64_text(data):
    return base64.b64encode(data).decode("ascii")


def script_text(source):
    # Keep embedded JS source from closing its containing HTML script element.
    return re.sub(r"</script", lambda m: "<\\/" + m[0][2:], source, flags=re.I)


def pack_ids(ids):
    data = bytearray()
    previous = 0
    for seq in ids:
        delta = seq - previous
        assert delta > 0
        while delta >= 128:
            data.append((delta & 127) | 128)
            delta >>= 7
        data.append(delta)
        previous = seq
    return base64_text(data)


class Archive:
    def __init__(self, out):
        self.out = out
        self.stats = {}

    def block(self, key, raw):
        compressed = subprocess.run(
            ["zstd", "-q", "-9", "-c"], input=raw, check=True, stdout=subprocess.PIPE
        ).stdout
        self.out.write(
            f'<script type="application/octet-stream" id="lh-{key}" '
            f'data-size="{len(raw)}">{base64_text(compressed)}</script>\n'
        )
        family = key.split("-")[0]
        self.stats[family] = self.stats.get(family, 0) + 1

    def batches(self, prefix, rows, limit=BLOCK_SIZE):
        """Write independent JSON arrays and return the first key in each block."""
        boundaries = []
        batch = io.BytesIO()
        first = None

        def write_batch():
            self.block(f"{prefix}-{len(boundaries)}", b"[" + batch.getvalue() + b"]")
            boundaries.append(first)
            batch.seek(0)
            batch.truncate()

        for key, data in rows:
            if batch.tell() and batch.tell() + len(data) > limit:
                write_batch()
                first = None
            if first is None:
                first = key
            else:
                batch.write(b",")
            batch.write(data)
        if first is not None:
            write_batch()
        return boundaries

    def data(self, source, server):
        article_ids = []
        # Keep display text, source citations and links separate from the
        # normalized quick-search index. None is needed at startup.
        advanced = {"body": [], "source": [], "links": []}
        mentions = defaultdict(set)
        fingerprint = hashlib.sha256()
        with subprocess.Popen(
            [server, "export-offline", source], stdout=subprocess.PIPE
        ) as export:
            index = export.stdout.readline()
            fingerprint.update(index)
            navigation = json.loads(index)

            def articles():
                for raw in export.stdout:
                    article = json.loads(raw)
                    doc_id = article["id"]
                    body = re.split(r"^## 각주\s*$", article["offlinePage"]["body"], 1, re.M)
                    # Only the owner can replace an editable reference.
                    # Record links persist across page revisions.
                    targets = list(article["offlinePage"]["related"])
                    targets.extend(row[0] for row in article["records"])
                    citations = re.findall(r"^\[\^[^\]]+\]: 출처 — (.+)$", body[1], re.M) if len(body) > 1 else []
                    for a, b, _, reverse, ref in article["edges"]:
                        if a == doc_id:
                            targets.append(b)
                        elif b == doc_id and reverse:
                            targets.append(a)
                            note = article["notes"].get(ref)
                            if note and note["type"] == "source":
                                citations.append(note["text"])
                    advanced["body"].append(encode([doc_id, body[0]]))
                    if citations:
                        advanced["source"].append(encode([doc_id, "\n".join(dict.fromkeys(citations))]))
                    if targets:
                        advanced["links"].append(encode([doc_id, list(dict.fromkeys(targets))]))
                    for target in re.findall(r"\]\(doc:([a-zA-Z0-9_-]+)\)", article["offlinePage"]["body"]):
                        mentions[target].add(doc_id)
                    article_ids.append(doc_id)
                    fingerprint.update(raw)
                    yield doc_id, raw.rstrip(b"\n")

            # Article boundaries use the export's sequence order, independent of
            # lexicographic ID order. Record each first ID before building the map.
            first_ids = set(self.batches("article", articles()))
            if export.wait():
                raise RuntimeError("SQLite article export failed")

        if set(article_ids) != {doc_id for doc_id, _, _ in navigation["titles"]}:
            raise ValueError("The archive and title index have different document IDs")
        article_blocks = {}
        block_number = -1
        for doc_id in article_ids:
            if doc_id in first_ids:
                block_number += 1
            article_blocks[doc_id] = block_number
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
            sequences = {}
            def indexed_fields():
                for seq, doc_id, text in db.execute(
                    "SELECT seq,id,fields FROM search_rows ORDER BY seq"
                ):
                    sequences[doc_id] = seq
                    yield seq, encode([seq, doc_id, text])
            field_blocks = self.batches("fields", indexed_fields())
            db.execute("CREATE VIRTUAL TABLE temp.postings USING fts5vocab(main,search_fts,'instance')")
            rows = db.execute("SELECT term,doc FROM postings")
            # The vocabulary enumerates terms and each term's document IDs in order.
            terms = (
                (term, encode([term, pack_ids(seq for _, seq in group)]))
                for term, group in groupby(rows, key=lambda row: row[0])
            )
            term_blocks = self.batches("terms", terms)
            if term_blocks != sorted(set(term_blocks)):
                raise ValueError("Search vocabulary is out of order")
            redirects = dict(db.execute("SELECT old_id,target FROM redirects"))
            navigation["offlineMaxRevision"] = db.execute("SELECT max(id) FROM revisions").fetchone()[0]
        incoming = defaultdict(set)
        for target, ids in mentions.items():
            incoming[redirects.get(target, target)].update(ids)
        navigation["offlineFingerprint"] = fingerprint.hexdigest()
        predecessors = []
        for i, release in enumerate(COMPATIBLE_RELEASES):
            if navigation["offlineFingerprint"] == release["fingerprint"]:
                predecessors = COMPATIBLE_RELEASES[i + 1:]
                break
        if predecessors:
            navigation["previousDatasets"] = [
                {**item, "revisionOffset": navigation["offlineMaxRevision"] - item["maxRevision"]}
                for item in predecessors
            ]
        parts = {key: len(self.batches("advanced-" + key, enumerate(rows), 1024 * 1024))
                 for key, rows in advanced.items()}
        self.block("index", encode(navigation))
        self.block("manifest", encode({
            "advanced": parts,
            "articles": article_blocks,
            "fields": field_blocks,
            "sequences": sequences,
            "terms": term_blocks,
            "redirects": redirects,
            "mentions": {target: sorted(ids) for target, ids in incoming.items()},
        }))
        return len(article_ids), {
            "release": navigation["release"]["id"],
            "fingerprint": navigation["offlineFingerprint"],
        }


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def licenses():
    """Collect notices for libraries that run in the browser."""
    assets = [
        text("design/app/vendor/mermaid-tiny/LICENSE"),
        text("design/app/vendor/mermaid-tiny/THIRD_PARTY_NOTICES"),
    ]
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--offline", "--locked", "--format-version", "1",
         "--filter-platform", "wasm32-unknown-unknown", "--features", "lh-wasm/offline"],
        cwd=ROOT,
    ))
    nodes = {item["id"]: item["deps"] for item in metadata["resolve"]["nodes"]}
    packages = {item["id"]: item for item in metadata["packages"]}
    pending = [item["id"] for item in packages.values() if item["name"] == "lh-wasm"]
    visited = set()
    while pending:
        key = pending.pop()
        if key in visited:
            continue
        visited.add(key)
        package = packages[key]
        if not package["source"] or "proc-macro" not in package["targets"][0]["kind"]:
            pending.extend(dep["pkg"] for dep in nodes[key]
                           if any(kind["kind"] is None for kind in dep["dep_kinds"]))
        if not package["source"]:
            continue
        folder = Path(package["manifest_path"]).parent
        for path in sorted(folder.iterdir()):
            if path.is_file() and path.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
                assets.append(f'{package["name"]} {package["version"]} · {path.name}\n'
                              + path.read_text(encoding="utf-8"))
    return "\n\n".join(assets)


def write_html(source, destination, server, wasm, notices):
    html = text("web/index.html")
    html = re.sub(r'^    <button disabled title="준비 중">AI</button>\n', "", html, flags=re.M)
    html = re.sub(r'<script type="module" src="/ui.js"></script>\n', "", html)
    html = html.replace("<title>", """<meta http-equiv="Content-Security-Policy"
 content="default-src 'none'; script-src 'unsafe-inline' 'wasm-unsafe-eval' blob:; worker-src blob:; style-src 'unsafe-inline'; img-src data: blob:">
<title>""")
    html = html.replace(
        '<link rel="stylesheet" href="/ui.css">\n<link rel="stylesheet" href="/editor.css">',
        "<style>\n" + text("design/app/탐색.css") + "\n" + text("web/editor.css")
        + "\n" + text("web/advanced-search.css") + "\n</style>",
    )
    before, after = html.rsplit("</body>", 1)
    glue = (wasm / "lh_wasm.js").read_text(encoding="utf-8")
    worker = "\n".join([
        glue,
        f"const wasmBytes = '{base64_text((wasm / 'lh_wasm_bg.wasm').read_bytes())}'",
        "const {arrange,Titles,preview,edits}=wasm_bindgen",
        text("web/offline-worker.js"),
        text("web/advanced-worker.js"),
        text("web/worker.js").split("\n", 1)[1],
    ])
    app = "\n".join([
        text("web/offline.js"),
        text("web/offline-journal.js"),
        text("web/offline-edits.js"),
        text("web/offline-versions.js"),
        text("web/advanced-search.js"),
        """const {setupWiki,esc,renderStrong,strongSpan}=await loadOfflineEditor()""",
        text("web/ui.js").split("\n", 1)[1],
    ])
    with destination.open("w", encoding="utf-8", newline="\n") as out:
        out.write(before)
        out.write(text("web/offline-journal.html"))
        archive = Archive(out)
        count,dataset = archive.data(source, server)
        archive.block("mermaid", (ROOT / "design/app/vendor/mermaid-tiny/mermaid.tiny.js").read_bytes())
        out.write('<script type="text/plain" id="lh-notices">\n' + script_text(notices) + "</script>\n")
        out.write('<script type="text/plain" id="lh-editor">\n' + script_text(text("web/editor.js")) + "</script>\n")
        out.write('<script type="text/plain" id="lh-worker">\n' + script_text(worker) + "</script>\n")
        out.write('<script type="module">\n' + script_text(app) + "</script>\n")
        out.write("</body>" + after)
    return count, archive.stats,dataset


def write_starter_journal(directory, dataset):
    journal_id = uuid4()
    created_at = datetime.now(timezone.utc)
    journal_at = created_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    payload = json.dumps({
        "format": "lh-everywork-edits", "version": 1, "dataset": dataset,
        "id": str(journal_id), "createdAt": journal_at, "revisions": [],
    }, ensure_ascii=False, indent=2) + "\n"
    alphabet = string.ascii_uppercase + string.digits
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(5))
        if code.isdigit() or code.isalpha():
            continue
        journal = directory / f"{created_at:%y%m%d}_편집내역_{code}.json"
        try:
            with journal.open("x", encoding="utf-8") as stream:
                stream.write(payload)
        except FileExistsError:
            continue
        return journal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data-server/everywork.db")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/LH-업무백과.html")
    parser.add_argument("--bindgen", type=Path, help="wasm-bindgen CLI, version 0.2.131")
    args = parser.parse_args()
    cli = args.bindgen or shutil.which("wasm-bindgen") or next(
        iter((ROOT / ".build-tools").glob("wasm-bindgen-0.2.131-*/wasm-bindgen")), None
    )
    if not cli or not shutil.which("zstd"):
        parser.error("zstd and wasm-bindgen 0.2.131 are required on the build machine")
    output = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        temp = Path(work)
        snapshot = temp / "snapshot.db"
        with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(snapshot)) as dest:
                source.backup(dest)
        subprocess.run(["cargo", "build", "--offline", "--locked", "--release", "-p", "everywork"],
                       cwd=ROOT, check=True)
        subprocess.run(["cargo", "build", "--offline", "--locked", "--release", "--target",
                        "wasm32-unknown-unknown", "-p", "lh-wasm", "--features", "offline"],
                       cwd=ROOT, check=True)
        subprocess.run([cli, "--target", "no-modules", "--out-dir", temp, "--out-name", "lh_wasm",
                        ROOT / "target/wasm32-unknown-unknown/release/lh_wasm.wasm"], check=True)
        server = ROOT / "target/release" / ("everywork.exe" if os.name == "nt" else "everywork")
        staged = temp / "offline.html"
        count, stats, dataset = write_html(snapshot.resolve(), staged, server, temp, licenses())
        staged.replace(output)
        journal_directory = output.parent / "편집내역"
        journal_directory.mkdir(exist_ok=True)
        journal = (journal_directory if any(journal_directory.glob("*.json")) else
                   write_starter_journal(journal_directory, dataset))
    print(f"{output} · {count:,} documents · {output.stat().st_size:,} bytes · {stats}")
    print(journal)


if __name__ == "__main__":
    main()
