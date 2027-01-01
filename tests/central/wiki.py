"""Exercise an isolated copy only, including account changes and recovery."""

import base64
import json
import http.client
import subprocess
import tempfile
import sys
import secrets
import sqlite3
from pathlib import Path
from urllib.parse import quote
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "target/release/everywork"
sys.path.insert(0, str(ROOT / "tools"))
from issue_reader import issue  # noqa: E402


@contextmanager
def start(db, users):
    p = subprocess.Popen(
        [EXE, "serve", db, "0", users, "wiki.test"], stdout=subprocess.PIPE, text=True
    )
    try:
        port = int(p.stdout.readline().split("127.0.0.1:")[1].split()[0])
        yield port
    finally:
        p.terminate()
        p.wait()


def req(path, data=None, status=200, user="writer", origin="https://wiki.test"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=45)
    headers = {
        "Authorization": "Basic "
        + base64.b64encode((user + ":" + keys[user]).encode()).decode(),
        "Host": "wiki.test",
        "Content-Type": "application/json",
        "Origin": origin,
        "X-LH-Write": "wiki-v1",
    }
    c.request(
        "GET" if data is None else "POST",
        "/api/v1/" + path,
        None if data is None else json.dumps(data).encode(),
        headers,
    )
    res = c.getresponse()
    body = res.read()
    c.close()
    assert res.status == status, (path, res.status, body[:500].decode(errors="ignore"))
    return json.loads(body) if body else None


def request(rev, action="edit", **kw):
    return dict(
        page=rev["page"],
        base=rev["revision"],
        action=action,
        summary="검증",
        consent=True,
        token=secrets.token_hex(10),
        slot="test",
        **kw,
    )


def post(doc, s, *args, **kw):
    return req("documents/" + doc + "/revisions", s, *args, **kw)


def get(doc):
    return req("revisions/" + doc)


def hits(q):
    return [r["id"] for r in req("search?q=" + quote(q))["items"]]


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    users = folder / "users.tsv"
    keys = {u: issue(users, u) for u in ["writer", "reader", "second"]}
    base = users.read_text()
    rights = base.replace("\n", "\treviewer\n", 1).rstrip() + "\teditor\n"
    users.write_text(rights)
    db = folder / "wiki.db"
    subprocess.run([EXE, "init", ROOT / "data-server/everywork.db", db], check=True)
    with start(db, users) as port:
        original = req("index")
        doc = "wiki_sample"
        s = request(
            dict(
                revision=0,
                page=dict(
                    title="시험업무알파",
                    body="설명 [위례](doc:wirye)[^주]\n\n## 세부\n\n- 시험역색인\n\n## 각주\n\n[^주]: 출처 — 시험용",
                    relations=[
                        dict(
                            target="wirye",
                            label="를 참고함",
                            ref="주",
                        )
                    ],
                    related=["team"],
                    parent="kind:0",
                    kind="업무",
                ),
            ),
            "create",
        )
        post(doc, s, 403, user="reader")
        post(doc, s, 403, origin="https://evil.test")
        users.write_text(base)
        post(doc, s, 403)
        users.write_text(rights)
        assert req("session")["authenticated"]
        post(doc, dict(s, consent=False), 422)
        post(doc, dict(s, employee="second"), 422)
        req("documents/" + doc + "/draft", dict(s, employee="writer"))
        draft = req("drafts/test")
        assert "consent" not in draft and "employee" not in draft
        assert not req("session", user="second")["drafts"] and req("session")["drafts"]
        for kind, path in [
            ("자료", ""),
            ("사업", "kind:2"),
            ("업무", "kind:1"),
            ("규정", ""),
            ("사업", "없는경로@서울특별시/송파구/택지조성"),
        ]:
            invalid = dict(s, page=dict(s["page"], kind=kind, parent=path))
            post(doc, invalid, 422)
        created = post(doc, s)
        assert not req("session")["drafts"]
        assert post(doc, s)["replayed"]
        with sqlite3.connect(db) as check:
            assert check.execute(
                "SELECT revision,employee,authenticated FROM publication_consents"
            ).fetchall() == [(created["revision"], "writer", 1)]
        incoming = req("connections/wirye")
        assert any(r["target"] == doc and r["label"] == "를 참고함" for r in incoming)
        assert any(r["target"] == doc and r["kind"] == "mention" for r in incoming)
        assert len(req("index")["titles"]) == len(original["titles"]) + 1
        assert hits("시험역색인") == [doc]
        assert doc in hits("시험업무알파") and "wirye" in hits("시험업무알파")
        assert any(e[0] == doc for e in req("documents/wirye")["edges"])
        first = get(doc)
        assert first["page"] == s["page"]
        bad = request(get(doc))
        for text in [
            "<script>alert(1)</script>",
            "[없는](doc:missing)",
            "유효하지 않은 출처[^없는키]",
        ]:
            bad["page"]["body"] = text
            post(doc, bad, 422)
        bad["page"]["body"] = s["page"]["body"]
        bad["page"]["parent"] = doc
        post(doc, bad, 422)
        change = request(get(doc))
        change["page"].update(
            title="시험업무베타",
            related=[],
            relations=[],
            body="새 본문",
            parent="handover",
        )
        post(doc, change, user="second")
        assert post(doc, request(first), 409)["latest"]["page"] == change["page"]
        assert not hits("시험역색인") and not hits("시험업무알파")
        assert not any(e[0] == doc for e in req("documents/wirye")["edges"])
        assert req("history?author=second")["items"][0]["title"] == "시험업무베타"
        post(doc, request(get(doc), "delete"), 403, user="second")
        post(doc, request(get(doc), "delete"))
        req("documents/" + doc, status=404)
        post(
            doc,
            request(
                dict(page=first["page"], revision=get(doc)["revision"]),
                "restore",
                target=first["revision"],
            ),
        )
        assert get(doc)["page"] == first["page"]
        assert len(req("history?doc=" + doc)["items"]) == 4
        for key in [
            "team",
            "wirye",
            "task_2015122300021089",
            "org_0036193",
            "category_work",
            "site_c00036",
            "notice_2015122300021089",
            "issue_ff1701469997",
        ]:
            initial = get(key)
            assert "source_file" not in str(initial) and "evidence" not in str(initial)
            change = request(initial)
            change["page"]["body"] = "편집검증 " + change["page"]["body"]
            post(key, change)
            model = req("documents/" + key)
            assert model["doc"]["intro"].startswith("편집검증")
            for edge in model["edges"]:
                assert edge[-1] in model["notes"]
        assert get("category_resource")["page"]["parent"] == ""
        assert len(req("tree/kind:4/children")) == 11
        assert get("term")["page"]["parent"].startswith("folder:4:용어/")
        record_id = "wiki_resource_test"
        record = dict(s["page"], title="자료경로시험", kind="자료", parent="kind:4",
                      relations=[], related=[])
        post(record_id, request(dict(revision=0, page=record), "create"))
        assert get(record_id)["page"]["parent"] == "kind:4"
        move = request(get(record_id))
        move["page"]["parent"] = "folder:4:서식"
        post(record_id, move)
        with sqlite3.connect(db) as check:
            model = check.execute("SELECT model FROM articles WHERE id=?", (record_id,)).fetchone()[0]
            assert json.loads(model)["paths"] == [["kind:4", "folder:4:서식", record_id]]
        assert get(record_id)["page"]["parent"] == "folder:4:서식"
        invalid = request(get(record_id))
        invalid["page"]["parent"] = "kind:1"
        post(record_id, invalid, 422)
        post(record_id, request(get(record_id), "delete"))
        post("wirye", request(get("wirye"), "delete"), 422)
        parent = "wirye@서울특별시/송파구/택지조성"
        child = "wiki_nested"
        page = dict(
            s["page"],
            title="지역 한정 과업",
            kind="사업",
            parent=parent,
            relations=[],
            related=[],
        )
        post(child, request(dict(page=page, revision=0), "create"))
        assert get(child)["page"]["parent"] == parent
        assert req("documents/" + child)["doc"]["regions"] == [
            "서울특별시/송파구/택지조성"
        ]
        branch = [row for row in req("index")["tree"] if row[2] == child]
        assert len(branch) == 1
        invalid = request(get(child))
        invalid["page"]["parent"] = child + "@" + parent
        post(child, invalid, 422)
        simple = request(get(child))
        target = "site_c00036"
        simple["page"]["relations"] = [dict(target=target, label="를 참고함")]
        post(child, simple)
        assert get(child)["page"] == simple["page"]
        assert any(e == [child,target,"를 참고함",None,None] for e in req("documents/" + target)["edges"])
        assert any(r["target"] == child for r in req("connections/" + target))
        post(child, request(get(child), "delete"))
        assert not any(r["target"] == child for r in req("connections/" + target))
        print(
            "permissions, drafts, create, stale edit, replay, invalid markup, move, delete, restore, search, relations and existing documents OK"
        )
        backup = folder / "restore.db"
        subprocess.run([EXE, "backup", db, backup], check=True)
    with start(backup, users) as port:
        assert hits("시험역색인") == [doc] and get(doc)["page"] == first["page"]
        print("reopened backup OK")
