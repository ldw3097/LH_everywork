//! Rebuild only the projections affected by a wiki transaction.
use crate::wiki::*;
use lh_core::normalize;
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::fmt::Write;

fn values(db: &Connection, sql: &str, id: &str) -> Result<Vec<String>> {
    let mut stmt = db.prepare(sql)?;
    let v = stmt
        .query_map([id], |r| r.get(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(v)
}
fn model(db: &Connection, id: &str) -> Result<Value> {
    let raw: String = db.query_row("SELECT model FROM articles WHERE id=?", [id], |r| r.get(0))?;
    Ok(serde_json::from_str(&raw)?)
}
fn store(db: &Connection, id: &str, m: &Value) -> Result<()> {
    db.execute(
        "INSERT INTO articles VALUES(?,?) ON CONFLICT(id) DO UPDATE SET model=excluded.model",
        params![id, m.to_string()],
    )?;
    Ok(())
}
fn grams(fields: &str) -> String {
    let mut out = String::new();
    for field in fields.split('\x1f') {
        let mut prev = None;
        for c in field.chars().filter(|c| *c != '\0').map(u32::from) {
            write!(out, "u{c:x} ").unwrap();
            if let Some(a) = prev {
                write!(out, "b{a:x}z{c:x} ").unwrap()
            }
            prev = Some(c)
        }
    }
    out
}
fn searchable(block: &Value, out: &mut String) {
    for field in ["intro", "title", "text"] {
        if let Some(s) = block[field].as_str() {
            out.push_str(s)
        }
    }
    for field in ["lead", "sections", "blocks", "items", "rows"] {
        for item in block[field].as_array().into_iter().flatten() {
            searchable(item, out)
        }
    }
    if let Some(cells) = block.as_array() {
        for cell in cells {
            searchable(cell, out)
        }
    }
}
fn paths(db: &Connection, id: &str) -> Result<Vec<Vec<(String, String)>>> {
    let mut out = vec![];
    for key in values(db, "SELECT key FROM tree_paths WHERE document_id=?", id)? {
        let mut stmt=db.prepare("WITH RECURSIVE path(k,p,n) AS (SELECT key,parent,node->>'name' FROM tree_paths WHERE key=? UNION ALL SELECT key,parent,node->>'name' FROM tree_paths JOIN path ON key=p) SELECT k,n FROM path")?;
        let mut rows = stmt
            .query_map([key], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        rows.reverse();
        out.push(rows)
    }
    Ok(out)
}
fn reindex(
    db: &Connection,
    id: &str,
    update_body: bool,
    update_path: bool,
    delete: bool,
) -> Result<()> {
    let old: Option<(i64, String, String)> = db
        .query_row(
            "SELECT seq,fields,result FROM search_rows WHERE id=?",
            [id],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()?;
    let (seq, fields, raw) = old.unwrap_or((0, "\x1f\x1f\x1f\x1f".into(), "{}".into()));
    if seq > 0 {
        db.execute(
            "INSERT INTO search_fts(search_fts,rowid,grams) VALUES('delete',?,?)",
            params![seq, grams(&fields)],
        )?;
        db.execute("DELETE FROM search_rows WHERE seq=?", [seq])?;
    }
    if delete {
        return Ok(());
    }
    let mut f: Vec<String> = fields.split('\x1f').map(str::to_string).collect();
    let mut result: Value = serde_json::from_str(&raw)?;
    if update_body || update_path {
        let mut m = model(db, id)?;
        let doc = &m["doc"];
        let kind = doc["type"].as_str().unwrap();
        let title = doc["title"].as_str().unwrap();
        if update_body {
            let mut body = String::new();
            for k in ["intro", "lead", "sections"] {
                if k == "intro" {
                    body.push_str(doc[k].as_str().unwrap_or_default())
                } else {
                    searchable(&doc[k], &mut body)
                }
            }
            f[3] = normalize(&body.replace("**", ""));
            let mut names = vec![normalize(title)];
            for alias in doc["aliases"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
            {
                names.push(normalize(alias))
            }
            f[0] = names.join("\0");
            if seq == 0 {
                f[1] = doc["case_aliases"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(Value::as_str)
                    .map(|s| normalize(s).replace(['-', '‐', '‑', '‒', '–', '—', '−', '－'], ""))
                    .collect::<Vec<_>>()
                    .join("\0")
            }
        }
        if update_path || seq == 0 {
            let paths = paths(db, id)?;
            let mut keys = vec![];
            let mut all = vec![];
            let mut groups = vec![];
            for path in paths {
                let (k, n): (Vec<_>, Vec<_>) = path.into_iter().unzip();
                keys.push(k);
                all.push(n.join(" > "));
                if n.len() > 2 {
                    groups.push(n[1..n.len() - 1].join(" > "))
                }
            }
            f[2] = normalize(&format!("{}{}", kind, all.join(" · ")));
            result = json!({"id":id,"type":kind,"title":title,"hierarchy":if keys.is_empty(){kind.to_owned()}else{groups.join(" · ")}});
            if keys.len() <= 1 {
                m["paths"] = json!(keys);
                store(db, id, &m)?
            }
        }
    }
    f[4]=normalize(&values(db,"SELECT DISTINCT d.title FROM edges e JOIN documents d ON d.id=CASE WHEN a=?1 THEN b ELSE a END WHERE a=?1 OR b=?1",id)?.join(" "));
    let fields = f.join("\x1f");
    db.execute(
        "INSERT INTO search_rows VALUES(nullif(?,0),?,?,?)",
        params![seq, id, fields, result.to_string()],
    )?;
    db.execute(
        "INSERT INTO search_fts(rowid,grams) VALUES(?,?)",
        params![db.last_insert_rowid(), grams(&fields)],
    )?;
    Ok(())
}

fn rebalance(db: &Connection, mut parent: String) -> Result<()> {
    while !parent.is_empty() {
        db.execute("WITH ranked AS MATERIALIZED (SELECT key,row_number() OVER(ORDER BY node->>'documentCount' DESC,seq)-1 n FROM tree_paths WHERE parent=?1) UPDATE tree_paths SET seq=ranked.n FROM ranked WHERE tree_paths.key=ranked.key AND seq<>ranked.n",[&parent])?;
        db.execute("UPDATE tree_paths SET node=json_set(node,'$.childCount',(SELECT count(*) FROM tree_paths WHERE parent=?1),'$.documentCount',(SELECT coalesce(sum((document_id IS NOT NULL)+(node->>'documentCount')),0) FROM tree_paths WHERE parent=?1)) WHERE key=?1",[&parent])?;
        parent = db.query_row(
            "SELECT coalesce(parent,'') FROM tree_paths WHERE key=?",
            [parent],
            |r| r.get(0),
        )?;
    }
    Ok(())
}
fn tree(
    db: &Connection,
    id: &str,
    prev: Option<&Page>,
    p: &Page,
    h: &Value,
    delete: bool,
    removed: bool,
) -> Result<bool> {
    let k = tree_kind(&p.kind)?;
    if h["root"] == true {
        if delete || prev.is_none_or(|old| p.title != old.title || p.parent != old.parent) {
            return Err("루트의 이름과 위치는 변경할 수 없습니다.".into());
        }
        return Ok(false);
    }
    let moved = prev.is_none_or(|v| v.parent != p.parent) || removed;
    let rename = prev.is_none_or(|v| v.title != p.title);
    if !delete && !moved && !rename {
        return Ok(false);
    }
    let old = prev.map_or("", |v| v.parent.as_str());
    if (delete || moved) && (old == "@fixed" || p.parent == "@fixed") {
        return Err("여러 지역이나 상위 사업에 연결된 과업은 경로를 유지해야 합니다.".into());
    }
    let children=db.prepare("SELECT 1 FROM tree_paths WHERE parent IN (SELECT key FROM tree_paths WHERE document_id=?)")?.exists([id])?;
    if children && (delete || k == 2 && moved) {
        return Err("하위 문서를 먼저 옮겨 주세요.".into());
    }
    if delete {
        db.execute("DELETE FROM tree_paths WHERE document_id=?", [id])?;
        rebalance(db, old.into())?;
        return Ok(true);
    }
    let name = h["tree_title"].as_str().unwrap_or(&p.title);
    let w = (22 + name.encode_utf16().count() * 14).clamp(88, 196);
    if moved {
        let parent = &p.parent;
        if !db
            .prepare("SELECT 1 FROM tree_paths WHERE key=? AND node->>'k'=?")?
            .exists(params![parent, k as i64])?
        {
            return Err("같은 구분의 상위 경로를 선택하세요.".into());
        }
        if k==2 && !db.prepare(
            "SELECT 1 FROM tree_paths WHERE key=? AND parent IS NOT NULL AND
             (document_id IS NOT NULL OR node->>'name' IN ('택지조성','도시정비','주거복지','공공주택','산업단지'))"
        )?.exists([parent])?{
            return Err("지역 아래의 사업 유형이나 상위 사업을 선택하세요.".into());
        }
        if db
            .prepare(
                "WITH RECURSIVE path(doc,p,n) AS (
                SELECT document_id,parent,1 FROM tree_paths WHERE key=?1
                UNION ALL SELECT document_id,parent,n+1 FROM tree_paths JOIN path ON key=p
            ) SELECT 1 FROM path WHERE doc=?2 OR n>=100",
            )?
            .exists(params![parent, id])?
        {
            return Err("자기 자신이나 하위 경로로 이동할 수 없습니다.".into());
        }
        if k == 2 {
            db.execute("DELETE FROM tree_paths WHERE document_id=?", [id])?;
        }
        let key = if k == 2 {
            format!("{id}@{parent}")
        } else {
            id.into()
        };
        let mut node = json!({"key":key,"id":id,"name":name,"w":w,"k":k,"place":"","documentCount":0,"childCount":0});
        if k == 2 {
            node["place"] = json!(parent);
            node["region"] = h["regions"][0].clone()
        }
        db.execute("INSERT INTO tree_paths VALUES(?,?,?,999999,?) ON CONFLICT(key) DO UPDATE SET parent=excluded.parent,seq=999999",params![key,parent,id,node.to_string()])?;
        if !removed {
            rebalance(db, old.into())?
        }
        rebalance(db, parent.clone())?
    }
    db.execute(
        "UPDATE tree_paths SET node=json_set(node,'$.name',?,'$.w',?) WHERE document_id=?",
        params![name, w as i64, id],
    )?;
    Ok(true)
}

fn neighbor_ids(db: &Connection, id: &str) -> Result<Vec<String>> {
    values(
        db,
        "SELECT b FROM edges WHERE a=?1 UNION SELECT a FROM edges WHERE b=?1",
        id,
    )
}
fn connect(db: &Connection, id: &str, target: &str, kind: &str, value: Value) -> Result<()> {
    if target == id
        || !db
            .prepare("SELECT 1 FROM documents WHERE id=? AND id NOT IN (SELECT id FROM removed)")?
            .exists([target])?
    {
        return Err("연결 대상이 없거나 자기 자신입니다.".into());
    }
    db.execute(
        "INSERT INTO edges SELECT ?1,coalesce(max(seq),-1)+1,?2,?3,?4 FROM edges WHERE kind=?1",
        params![kind, id, target, value.to_string()],
    )?;
    Ok(())
}
fn refresh(db: &Connection, id: &str) -> Result<()> {
    let mut m = model(db, id)?;
    let units = if m["doc"]["type"] == "조직" {
        values(db,"SELECT document_id FROM tree_paths WHERE parent=? AND document_id IS NOT NULL ORDER BY seq",id)?
    } else {
        vec![]
    };
    let mut edges = vec![];
    let mut refs = BTreeSet::new();
    let mut records = vec![];
    let mut notes = BTreeSet::new();
    let mut ids = units.clone();
    ids.push(id.to_owned());
    let mut stmt=db.prepare("SELECT kind,payload FROM edges WHERE a IN (SELECT value FROM json_each(?1)) OR b IN (SELECT value FROM json_each(?1)) ORDER BY kind,seq")?;
    let mut rows = stmt.query([json!(ids).to_string()])?;
    while let Some(r) = rows.next()? {
        let e: Value = serde_json::from_str(&r.get::<_, String>(1)?)?;
        let other = if e[0] == id { &e[1] } else { &e[0] };
        match r.get::<_, String>(0)?.as_str() {
            "links" => {
                if let Some(key) = e[4].as_str() {
                    notes.insert(key.to_owned());
                }
                edges.push(e)
            }
            "references" if e[0] == id || e[1] == id => {
                refs.insert(other.as_str().unwrap().to_owned());
            }
            "recordLinks" if e[0] == id || e[1] == id => {
                records.push(json!([other, e[2], e[3]]));
                notes.insert(e[3].as_str().unwrap().to_owned());
            }
            _ => {}
        }
    }
    for list in [&m["projects"], &m["doc"]["projectParents"]] {
        for row in list.as_array().into_iter().flatten() {
            notes.insert(row[1].as_str().unwrap().to_owned());
        }
    }
    fn collect(v: &Value, out: &mut BTreeSet<String>) {
        if let Some(obj) = v.as_object() {
            for (k, v) in obj {
                if k == "ref" || k == "note" {
                    if let Some(key) = v.as_str() {
                        out.insert(key.to_owned());
                    } else if let Some(keys) = v.as_array() {
                        out.extend(keys.iter().filter_map(Value::as_str).map(str::to_owned))
                    }
                } else {
                    collect(v, out)
                }
            }
        } else if let Some(a) = v.as_array() {
            for item in a {
                collect(item, out)
            }
        }
    }
    collect(&m["doc"], &mut notes);
    m["edges"] = json!(edges);
    m["refs"] = json!(refs);
    m["records"] = json!(records);
    m["units"] = json!(units);
    m["notes"] = json!(notes);
    store(db, id, &m)
}
pub fn apply(
    db: &Connection,
    id: &str,
    prev: Option<&Page>,
    p: &Page,
    h: &Value,
    delete: bool,
    removed: bool,
) -> Result<()> {
    let mut affected: BTreeSet<_> = neighbor_ids(db, id)?.into_iter().collect();
    let changed = tree(db, id, prev, p, h, delete, removed)?;
    let mut paths = BTreeSet::new();
    if changed && !delete {
        paths.extend(values(db,"WITH RECURSIVE branch(k,d) AS (SELECT key,document_id FROM tree_paths WHERE document_id=? UNION ALL SELECT key,document_id FROM tree_paths JOIN branch ON parent=k) SELECT DISTINCT d FROM branch WHERE d IS NOT NULL",id)?);
    }
    if delete {
        if db.prepare("SELECT 1 FROM edges WHERE b=?1 UNION ALL SELECT 1 FROM redirects WHERE target=?1 UNION ALL SELECT 1 FROM mentions WHERE b=?1 AND a<>?1")?.exists([id])?{return Err("다른 문서에서 참조 중입니다. 연결을 먼저 해제하세요.".into())}
        db.execute("INSERT INTO removed VALUES(?)", [id])?;
    } else {
        db.execute("DELETE FROM removed WHERE id=?", [id])?;
    }
    db.execute("DELETE FROM mentions WHERE a=?", [id])?;
    db.execute(
        "DELETE FROM edges WHERE a=? AND kind IN ('links','recordLinks')",
        [id],
    )?;
    let related_changed = delete || removed || prev.is_none_or(|v| p.related != v.related);
    if related_changed {
        db.execute("DELETE FROM edges WHERE a=? AND kind='references'", [id])?;
    }
    if !delete {
        let prefix = format!("wiki:{id}:");
        let (parsed, notes) = lh_core::wiki::parse(&p.body, &prefix)?;
        if p.body.split('<').skip(1).any(|s| {
            s.chars()
                .next()
                .is_some_and(|c| c.is_ascii_alphabetic() || c == '/' || c == '!')
                && s.contains('>')
                && ![
                    "table>", "tr>", "th>", "td>", "th ", "td ", "/table>", "/tr>", "/th>", "/td>",
                ]
                .iter()
                .any(|t| s.starts_with(t))
        }) && prev.is_none_or(|v| v.body != p.body)
        {
            return Err("HTML은 병합 표에만 사용할 수 있습니다.".into());
        }
        let mut m = if prev.is_some() {
            model(db, id)?
        } else {
            json!({"id":id,"doc":{},"details":{},"projects":[],"paths":[]})
        };
        for k in [
            "intro", "inline", "ref", "note", "sections", "lead", "parent", "group",
        ] {
            m["doc"].as_object_mut().unwrap().remove(k);
        }
        m["doc"]
            .as_object_mut()
            .unwrap()
            .extend(parsed.as_object().unwrap().clone());
        for k in ["title", "type", "parent", "group"] {
            if !h[k].is_null() {
                m["doc"][k] = h[k].clone()
            }
        }
        if p.kind == "사업" && p.parent != "@fixed" && !p.parent.is_empty() {
            m["doc"]["regions"] = json!([p.parent.rsplit('@').next().unwrap()]);
            m["doc"]["projectRole"] = h["project_role"].clone()
        }
        m["redirects"] = json!({});
        for target in values(
            db,
            "SELECT DISTINCT value FROM json_tree(?) WHERE key='target'",
            &parsed.to_string(),
        )? {
            let actual:String=db.query_row("SELECT id FROM documents WHERE id=coalesce((SELECT target FROM redirects WHERE old_id=?1),?1) AND id NOT IN (SELECT id FROM removed)",[&target],|r|r.get(0)).optional()?.ok_or("본문에 존재하지 않는 문서 링크가 있습니다.")?;
            if actual != target {
                m["redirects"][&target] = json!(actual)
            }
            db.execute(
                "INSERT OR IGNORE INTO mentions VALUES(?,?)",
                params![id, actual],
            )?;
        }
        for (k, n) in notes.as_object().unwrap() {
            db.execute(
                "INSERT OR REPLACE INTO notes VALUES(?,?)",
                params![format!("{prefix}{k}"), n.to_string()],
            )?;
        }
        let source = |key: &str| -> Result<String> {
            if notes[key]["type"] != "source" {
                return Err("관계에 사용한 출처 각주를 확인하세요.".into());
            }
            Ok(format!("{prefix}{key}"))
        };
        for (i, r) in p.relations.iter().enumerate() {
            if p.relations[..i]
                .iter()
                .any(|prev| prev.target == r.target && prev.label.trim() == r.label.trim())
                || r.label.trim().is_empty()
                || r.label.len() + r.reverse.len() > 800
                || r.label.chars().any(char::is_control)
            {
                return Err("연결할 문서와 관계를 입력하고 중복을 확인하세요.".into());
            }
            // Only a matching imported claim may retain a cross-document citation.
            let reference = if !r.citation.is_empty() {
                if !r.r#ref.is_empty() || !db.prepare(
                    "SELECT 1 FROM legacy_reverse WHERE owner=? AND target=? AND trim(label)=? AND citation=?",
                )?.exists(params![id,r.target,r.label,r.citation])? {
                    return Err("관계에 사용한 기존 출처를 확인하세요.".into());
                }
                Some(r.citation.clone())
            } else if r.r#ref.is_empty() {
                None
            } else {
                Some(source(&r.r#ref)?)
            };
            let label = |s: &str| {
                if s.starts_with("업무") {
                    format!(" {s}")
                } else {
                    s.to_owned()
                }
            };
            connect(
                db,
                id,
                &r.target,
                "links",
                json!([id, r.target, label(&r.label), null, reference]),
            )?;
        }
        if related_changed {
            for (i, t) in p.related.iter().enumerate() {
                if p.related[..i].contains(t) {
                    return Err("관련 문서가 중복됩니다.".into());
                }
                let target = db
                    .query_row("SELECT target FROM redirects WHERE old_id=?", [t], |r| {
                        r.get::<_, String>(0)
                    })
                    .optional()?
                    .unwrap_or_else(|| t.clone());
                connect(db, id, &target, "references", json!([id, target]))?;
            }
        }
        for r in h["record_links"].as_array().into_iter().flatten() {
            let t = r["target"].as_str().unwrap();
            connect(
                db,
                id,
                t,
                "recordLinks",
                json!([id, t, r["kind"], source(r["ref"].as_str().unwrap())?]),
            )?;
        }
        for (i, r) in h["project_parents"]
            .as_array()
            .into_iter()
            .flatten()
            .enumerate()
        {
            let t = r["target"].as_str().unwrap();
            let key = source(r["ref"].as_str().unwrap())?;
            m["doc"]["projectParents"][i][1] = json!(key);
            let mut parent = model(db, t)?;
            for row in parent["projects"].as_array_mut().unwrap() {
                if row[0] == id {
                    row[1] = json!(key)
                }
            }
            store(db, t, &parent)?;
            affected.insert(t.into());
        }
        store(db, id, &m)?;
    }
    affected.extend(neighbor_ids(db, id)?);
    affected.insert(id.into());
    let mut refresh_ids = affected.clone();
    for key in &affected {
        refresh_ids.extend(values(db,"SELECT p.document_id FROM tree_paths t JOIN tree_paths p ON p.key=t.parent WHERE t.document_id=? AND p.document_id IS NOT NULL AND p.node->>'k'=1",key)?);
    }
    if let Some(old) = prev {
        if !old.parent.contains(':') && p.kind == "조직" && !old.parent.is_empty() {
            refresh_ids.insert(old.parent.clone());
        }
    }
    for key in refresh_ids {
        if !delete || key != id {
            refresh(db, &key)?
        }
    }
    affected.extend(paths.iter().cloned());
    for key in affected {
        reindex(
            db,
            &key,
            key == id,
            paths.contains(&key),
            delete && key == id,
        )?
    }
    Ok(())
}
