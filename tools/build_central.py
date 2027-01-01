"""Build an immutable reading release without modifying the authoring tree or history."""

import argparse
import csv
import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import build_preview_data as preview

ROOT = preview.ROOT
DOCS = ROOT / "design/문서"
HISTORY = DOCS / "문서 추가 이력.tsv"
RELEASE = preview.DEFAULT_OUTPUT


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def grams(fields):
    # Index literal Unicode scalars, including punctuation, without FTS query syntax.
    chars, pairs = set(), set()
    for field in fields:
        field = field.replace("\0", "")
        chars.update(field)
        pairs.update(zip(field, field[1:]))
    return " ".join(
        [f"u{ord(c):x}" for c in sorted(chars)]
        + [f"b{ord(a):x}z{ord(b):x}" for a, b in sorted(pairs)]
    )


def projections(data):
    with tempfile.TemporaryFile() as stream:
        stream.write(compact(data).encode())
        stream.seek(0)
        with subprocess.Popen(
            [
                "node",
                "--max-old-space-size=4096",
                str(ROOT / "tools/central_index.mjs"),
            ],
            stdin=stream,
            stdout=subprocess.PIPE,
        ) as process:
            for line in process.stdout:
                yield json.loads(line)
            if process.wait():
                raise RuntimeError("projection failed")


def build(db):
    raw = RELEASE.read_text(encoding="utf-8-sig").strip()
    if not raw.startswith(preview.RELEASE_PREFIX) or not raw.endswith(";"):
        raise ValueError("release format")
    previous = json.loads(raw[len(preview.RELEASE_PREFIX) : -1])
    release = previous["release"]
    paths = {}
    data = preview.make_release(
        DOCS,
        release["id"],
        release["asOf"],
        release["initialDocument"],
        document_paths=paths,
    )
    preview.keep_existing_order(data, RELEASE)
    if data != previous or list(data["documents"]) != list(previous["documents"]):
        raise ValueError("Published data and Markdown differ. Verify before migration.")
    del previous, raw
    db.executescript((ROOT / "migrations/001_read.sql").read_text())
    db.execute("BEGIN")
    hashes = {}
    for i, (key, doc) in enumerate(data["documents"].items(), 1):
        body = paths[key].read_bytes()
        hashes[key] = digest(body)
        db.execute(
            "INSERT INTO documents VALUES(?,?,?,?)", (key, doc["type"], doc["title"], i)
        )
        db.execute(
            "INSERT INTO revisions VALUES(?,?,?,?,?)",
            (i, key, body.decode(), hashes[key], release["id"]),
        )
    with HISTORY.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    if {r["문서 ID"] for r in rows if r["상태"] == "배포 중"} != set(paths):
        raise ValueError("history ID mismatch")
    db.executemany(
        "INSERT INTO legacy_history VALUES(?,?,?)",
        ((r["문서 ID"], r["상태"], compact(r)) for r in rows),
    )
    db.executemany("INSERT INTO redirects VALUES(?,?)", data["caseRedirects"].items())
    db.executemany(
        "INSERT INTO notes VALUES(?,?)",
        ((k, compact(v)) for k, v in data["sources"].items()),
    )
    for kind in ["links", "references", "recordLinks"]:
        db.executemany(
            "INSERT INTO edges VALUES(?,?,?,?,?)",
            ((kind, i, e[0], e[1], compact(e)) for i, e in enumerate(data[kind])),
        )
    print("Markdown and history validated", len(paths), flush=True)
    for kind, *row in projections(data):
        if kind == "path":
            db.execute(
                "INSERT INTO tree_paths VALUES(?,?,?,?,?)", (*row[:4], compact(row[4]))
            )
        elif kind == "doc":
            seq, key, fields, result, model = row
            db.execute("INSERT INTO articles VALUES(?,?)", (key, compact(model)))
            db.execute(
                "INSERT INTO search_rows VALUES(?,?,?,?)",
                (seq, key, "\x1f".join(fields), compact(result)),
            )
            db.execute(
                "INSERT INTO search_fts(rowid,grams) VALUES(?,?)", (seq, grams(fields))
            )
    db.execute("INSERT INTO search_fts(search_fts) VALUES('optimize')")
    db.execute("INSERT INTO search_fts(search_fts) VALUES('integrity-check')")
    info = {
        "release": compact(release),
        "sourceDigest": digest(compact(hashes).encode()),
        "historyDigest": digest(HISTORY.read_bytes()),
    }
    db.executemany("INSERT INTO metadata VALUES(?,?)", info.items())
    db.commit()
    db.execute("VACUUM")
    if (
        db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("SQLite integrity")
    for key, markdown, projection in db.execute(
        "SELECT document_id,markdown,model FROM revisions JOIN articles ON articles.id=revisions.document_id"
    ):
        if (
            digest(markdown.encode()) != hashes.pop(key)
            or json.loads(projection)["doc"] != data["documents"][key]
        ):
            raise ValueError(key)
    if hashes:
        raise ValueError("Missing documents")
    for kind in ("links", "references", "recordLinks"):
        if [
            json.loads(r[0])
            for r in db.execute(
                "SELECT payload FROM edges WHERE kind=? ORDER BY seq", (kind,)
            )
        ] != data[kind]:
            raise ValueError(kind)
    if (
        dict(db.execute("SELECT * FROM redirects")) != data["caseRedirects"]
        or {k: json.loads(n) for k, n in db.execute("SELECT * FROM notes")}
        != data["sources"]
    ):
        raise ValueError("redirects or notes")
    print(
        release,
        {k: len(v) for k, v in data.items()},
        Counter(d["type"] for d in data["documents"].values()),
    )
    return info


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "output", type=Path, nargs="?", default=ROOT / "data-server/everywork.db"
    )
    dest = parser.parse_args().output
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        tmp = Path(folder) / "candidate.db"
        db = sqlite3.connect(tmp)
        try:
            info = build(db)
        finally:
            db.close()
        if dest.exists():
            with sqlite3.connect(
                dest.resolve().as_uri() + "?mode=ro", uri=True
            ) as current:
                if (
                    dict(
                        current.execute("SELECT * FROM metadata WHERE key != 'titles'")
                    )
                    != info
                ):
                    raise FileExistsError(
                        "Choose a new release filename, never overwrite a live DB."
                    )
                print("Identical inputs. Existing database left intact.")
            return
        os.link(tmp, dest)
        print(dest, dest.stat().st_size)


if __name__ == "__main__":
    main()
