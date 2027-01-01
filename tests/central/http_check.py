"""Local, ephemeral test servers. No credentials, history or network outside loopback."""

import base64
import collections
import concurrent.futures
import http.client
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from issue_reader import issue  # noqa: E402

EXE = (
    Path(sys.argv[1]).resolve()
    if len(sys.argv) > 1
    else ROOT / "target/release/everywork"
)
DB = (
    Path(sys.argv[2]).resolve()
    if len(sys.argv) > 2
    else ROOT / "data-server/everywork.db"
)


@contextmanager
def start(db, users=None):
    args = ["serve", db, "0", users, "wiki.test"] if users else ["local", db, "0"]
    p = subprocess.Popen(
        [EXE, *args], stdout=subprocess.PIPE, text=True, encoding="utf8"
    )
    try:
        line = p.stdout.readline()
        if "127.0.0.1:" not in line:
            raise ValueError(line)
        yield int(line.split("127.0.0.1:")[1].split(" ")[0])
    finally:
        p.terminate()
        p.wait(timeout=5)


def get(port, path, headers=None, method="GET", expected=200):
    h = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        h.request(method, path, headers=headers or {})
        r = h.getresponse()
        body = r.read()
        assert r.status == expected, (path, r.status, body[:150])
        return body
    finally:
        h.close()


def verify_index(raw):
    view = json.loads(raw)
    assert set(view) == {"api", "release", "permissions", "titles", "tree", "pathOrder"}
    assert view["api"] == 2
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as db:
        titles = {key: (kind, title) for key, kind, title in view["titles"]}
        expected = {
            k: (kind, title)
            for k, kind, title in db.execute("SELECT id,kind,title FROM documents")
        }
        assert len(titles) == len(view["titles"]) and titles == expected
        # Reconstruct browser keys, sort order and counts for every occurrence.
        by_parent = collections.defaultdict(list)
        for row in view["tree"]:
            by_parent[row[1]].append(row)
        expected_rows = {
            key: (parent, seq, json.loads(node))
            for key, parent, seq, node in db.execute(
                "SELECT key,parent,seq,node FROM tree_paths"
            )
        }

        def walk(parent, key):
            total = 0
            for rank, (pos, _, id, folder, label) in enumerate(by_parent[parent]):
                if not id:
                    current = folder
                elif parent is None:
                    current = "kind:" + str(
                        ["업무", "조직", "사업", "규정", "자료"].index(titles[id][0])
                    )
                elif titles[id][0] == "사업":
                    current = id + "@" + key
                else:
                    current = id
                expected_parent, seq, n = expected_rows.pop(current)
                assert (expected_parent, seq, n["name"]) == (
                    key,
                    rank,
                    label or titles[id][1],
                )
                assert n["childCount"] == len(by_parent[pos])
                count = walk(pos, current)
                assert n["documentCount"] == count
                total += count + int(bool(id))
            return total

        walk(None, None)
        assert not expected_rows
        order = {
            id: [path[-1] for path in json.loads(paths)]
            for id, paths in db.execute(
                "SELECT id, model->'paths' FROM articles WHERE json_array_length(model,'$.paths')>1"
            )
        }
        assert view["pathOrder"] == order
    print(
        "navigation index",
        len(raw),
        "bytes",
        len(titles),
        "titles",
        len(view["tree"]),
        "positions",
        len(order),
        "multi-path documents",
    )


def load(port):
    mix = [
        "documents/org_0037224",
        "documents/team",
        "documents/wirye",
        "documents/task_2015122300021089",
        "tree/kind:2/children",
        "bootstrap",
    ] + [
        "search?q=" + quote(q) for q in ["임대", "보상", "주택품질안전처", "매입 임대"]
    ]

    def measure(index):
        endpoint = mix[index % len(mix)]
        start = time.perf_counter()
        data = json.loads(get(port, "/api/v1/" + endpoint))
        assert data and (not endpoint.startswith("search") or data["total"])
        return endpoint.split("/")[0].split("?")[0], 1000 * (
            time.perf_counter() - start
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=30) as pool:
        times = collections.defaultdict(list)
        for key, ms in pool.map(measure, range(300)):
            times[key].append(ms)
    print(
        "30 clients / 300 reads, p95 ms",
        {k: round(sorted(v)[int(0.95 * len(v)) - 1], 1) for k, v in times.items()},
    )


with tempfile.TemporaryDirectory() as folder:
    temp = Path(folder)
    userfile = temp / "readers.tsv"
    key = issue(userfile, "reader")
    with start(DB, userfile) as port:
        auth = {"Host": "wiki.test"}
        get(port, "/api/v1/index", auth, expected=401)
        auth["Authorization"] = "Basic " + base64.b64encode(b"reader:invalid").decode()
        get(port, "/", auth, expected=401)
        auth["Authorization"] = (
            "Basic " + base64.b64encode(("reader:" + key).encode()).decode()
        )
        verify_index(get(port, "/api/v1/index", auth))
        get(port, "/api/v1/index", {**auth, "X-LH-Snapshot": "old"}, expected=409)
        snap = json.loads(get(port, "/api/v1/changes", auth))
        assert (
            snap["reload"]
            and not json.loads(
                get(port, "/api/v1/changes?since=" + snap["snapshot"], auth)
            )["reload"]
        )
        get(port, "/api/v1/documents/team", auth, "POST", 405)
        get(port, "/api/v1/documents/team", {**auth, "Host": "bad.test"}, expected=403)
        for path in [
            "/everywork.db",
            "/.git/config",
            "/tools/issue_reader.py",
            "/sources/lh-public",
            "/api/v1/documents/not-found",
            "/api/v1/users",
            "/data/공통-배포본.js",
        ]:
            get(port, quote(path), auth, expected=404)
        payload = get(port, "/api/v1/documents/team", auth)
        assert not set(json.loads(payload)).intersection(
            {"labels", "paths", "placements"}
        )
        for marker in (
            b"source_file",
            b"sources/lh-public/",
            b"/Users/",
            b"legacy_history",
        ):
            assert marker not in payload, marker
        print("authentication, methods, file boundary OK")
    with start(DB) as port:
        assert (
            json.loads(get(port, "/api/v1/documents/int26_444252"))["id"]
            == "issue_ff1701469997"
        )
        assert get(port, "/pkg/lh_wasm_bg.wasm").startswith(b"\0asm")
        load(port)
        backup = temp / "restore.db"
        t = time.monotonic()
        subprocess.run([EXE, "backup", DB, backup], check=True)
        print("verified backup in", round(time.monotonic() - t, 2), "s")
        assert (
            subprocess.run([EXE, "backup", DB, backup], capture_output=True).returncode
            != 0
        )
    with start(backup) as port:
        assert get(port, "/api/v1/documents/team") == payload
        assert json.loads(get(port, "/api/v1/search?q=" + quote("임대")))["total"] > 0
        print("restart using restored database OK")
