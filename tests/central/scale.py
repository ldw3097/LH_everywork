"""Isolated 500k-row read-path capacity test. No original LH content is copied."""

import hashlib
import json
import resource
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "tools"))
from build_central import compact, grams  # noqa: E402

exe = root / "target/release/everywork"
count = 500000
with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder) / "scale.db"
    db = sqlite3.connect(tmp)
    db.executescript((root / "migrations/001_read.sql").read_text())
    db.execute("BEGIN")
    db.executemany(
        "INSERT INTO metadata VALUES(?,?)",
        [
            ("release", '{"id":"perf","schemaVersion":6}'),
            ("sourceDigest", "scale"),
        ],
    )
    for i in range(5):
        db.execute(
            "INSERT INTO tree_paths VALUES(?,NULL,NULL,?,?)",
            (f"root{i}", i, compact({"key": f"root{i}"})),
        )
    for j in range(500):
        db.execute(
            "INSERT INTO tree_paths VALUES(?,?,NULL,?,?)",
            (f"branch{j}", f"root{j % 5}", j, compact({"key": f"branch{j}"})),
        )
    rows = []
    # Repeat 100 representative search patterns. Identifiers and paths remain unique.
    for k in range(100):
        title = [
            "임대",
            "임대",
            "임대",
            "임대",
            "임대",
            "보상",
            "조성",
            "건설",
            "공급",
            "점검",
        ][k % 10] + f"시험{k}"
        fields = [title, "", "사업", "시험용자료" + title + "가나다라마바사" * 12, ""]
        body = "# " + title + "\n\n" + fields[3]
        rows.append(
            (
                title,
                body,
                hashlib.sha256(body.encode()).hexdigest(),
                "\x1f".join(fields),
                grams(fields),
            )
        )
    for start in range(0, count, 5000):
        local = [
            (i + 1, "test_" + str(i), *rows[i % 100])
            for i in range(start, start + 5000)
        ]
        db.executemany(
            "INSERT INTO documents VALUES(?,'사업',?,?)",
            [(key, title, i) for i, key, title, *_ in local],
        )
        db.executemany(
            "INSERT INTO revisions VALUES(?,?,?,?,'test')",
            [(i, key, body, sha) for i, key, _, body, sha, *_ in local],
        )
        db.executemany(
            "INSERT INTO articles VALUES(?,?)",
            [
                (
                    key,
                    compact(
                        {"id": key, "doc": {"title": title}, "paths": [], "notes": []}
                    ),
                )
                for i, key, title, *_ in local
            ],
        )
        db.executemany(
            "INSERT INTO tree_paths VALUES(?,?,?,?,?)",
            [
                (
                    key,
                    f"branch{(i - 1) // 1000}",
                    key,
                    i,
                    compact({"id": key, "key": key, "name": title, "childCount": 0}),
                )
                for i, key, title, *_ in local
            ],
        )
        db.executemany(
            "INSERT INTO search_rows VALUES(?,?,?,?)",
            [
                (i, key, fields, compact({"id": key, "title": title}))
                for i, key, title, _, _, fields, g in local
            ],
        )
        db.executemany(
            "INSERT INTO search_fts(rowid,grams) VALUES(?,?)",
            [(i, g) for i, *_, g in local],
        )
    db.commit()
    db.close()
    print("500k synthetic, MiB", round(tmp.stat().st_size / 2**20), flush=True)
    server = subprocess.Popen(
        [exe, "local", tmp, "0"], stdout=subprocess.PIPE, text=True
    )
    try:
        url = server.stdout.readline().split(" · ")[1] + "/api/v1/"
        with urllib.request.urlopen(url + "index", timeout=30) as page:
            raw = page.read()
        index = json.loads(raw)
        assert len(index["titles"]) == count and len(index["tree"]) == count + 505
        print(
            "initial index bytes",
            len(raw),
            "titles",
            len(index["titles"]),
            "positions",
            len(index["tree"]),
        )
        del raw, index
        for x in [
            "tree/branch10/children",
            "search?q=임대",
            "search?q=보상",
            "search?q=보상시험35",
            "documents/test_399999",
        ]:
            times = []
            for _ in range(5):
                t = time.monotonic()
                result = json.load(
                    urllib.request.urlopen(
                        url + urllib.parse.quote(x, safe="/?="), timeout=30
                    )
                )
                times.append(round((time.monotonic() - t) * 1000, 1))
            total = (
                result.get("total", result.get("id"))
                if isinstance(result, dict)
                else len(result)
            )
            print(x, total, "ms", times, flush=True)
            if x.endswith("임대"):
                assert total == 250000
            if x.endswith("children"):
                assert total == 1000
    finally:
        server.terminate()
        server.wait()
    print("server peak RSS", resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    start = time.monotonic()
    subprocess.run([exe, "backup", tmp, tmp.with_name("backup.db")], check=True)
    print("backup and verification seconds", round(time.monotonic() - start, 1))
