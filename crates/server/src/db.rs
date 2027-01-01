use rusqlite::{Connection, OpenFlags, OptionalExtension};
use serde_json::{json, Value};
use std::io::{self, Write};
use std::path::Path;

pub type Result<T> = rusqlite::Result<T>;
pub fn open(path: &Path) -> Result<Connection> {
    let db = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?;
    db.execute_batch("PRAGMA query_only=ON; PRAGMA trusted_schema=OFF; PRAGMA foreign_keys=ON;")?;
    Ok(db)
}
pub fn check(db: &Connection, full: bool) -> Result<()> {
    let version: i64 = db.query_row("PRAGMA user_version", [], |r| r.get(0))?;
    let valid: bool = db.query_row(
        "SELECT count(*)=5 FROM tree_paths WHERE parent IS NULL",
        [],
        |r| r.get(0),
    )?;
    if !valid || !matches!(version, 1 | 2) || release(db)?["schemaVersion"] != 6 {
        return Err(rusqlite::Error::InvalidQuery);
    }
    db.query_row(
        "SELECT count(*) FROM search_fts WHERE search_fts MATCH 'u31'",
        [],
        |_| Ok(()),
    )?;
    if full {
        let result: String = db.query_row("PRAGMA integrity_check", [], |r| r.get(0))?;
        if result != "ok" || db.prepare("PRAGMA foreign_key_check")?.exists([])? {
            return Err(rusqlite::Error::InvalidQuery);
        }
        use sha2::{Digest, Sha256};
        let mut stmt = db.prepare("SELECT markdown,sha256 FROM revisions")?;
        let mut rows = stmt.query([])?;
        let mut count = 0;
        while let Some(row) = rows.next()? {
            let hash = format!("{:x}", Sha256::digest(row.get::<_, String>(0)?.as_bytes()));
            if hash != row.get::<_, String>(1)? {
                return Err(rusqlite::Error::InvalidQuery);
            }
            count += 1;
        }
        let n: i64 = db.query_row(
            "SELECT count(*) FROM documents JOIN articles USING(id) JOIN search_rows USING(id)",
            [],
            |r| r.get(0),
        )?;
        let extra: i64 = if version == 2 {
            db.query_row("SELECT (SELECT count(*) FROM changes WHERE previous IS NOT NULL)+(SELECT count(*) FROM removed)",[],|r|r.get(0))?
        } else {
            0
        };
        if n + extra != count || n < 1 {
            return Err(rusqlite::Error::InvalidQuery);
        }
        println!(
            "{} · {} documents · SQLite {} · integrity OK",
            release(db)?["id"],
            n,
            rusqlite::version()
        );
    }
    Ok(())
}
fn parse(value: String) -> Result<Value> {
    serde_json::from_str(&value).map_err(|_| rusqlite::Error::InvalidQuery)
}
fn release(db: &Connection) -> Result<Value> {
    parse(
        db.query_row("SELECT value FROM metadata WHERE key='release'", [], |r| {
            r.get(0)
        })?,
    )
}
pub fn children(db: &Connection, key: Option<&str>) -> Result<Value> {
    let mut list = db.prepare("SELECT node FROM tree_paths WHERE parent IS ? ORDER BY seq")?;
    let mut rows = list.query([key])?;
    let mut nodes = vec![];
    while let Some(row) = rows.next()? {
        nodes.push(parse(row.get(0)?)?);
    }
    Ok(Value::Array(nodes))
}
// Encode once for each navigation snapshot. The two row numbers are local to the
// response. A document can have many positions, so document IDs cannot be parents.
pub fn navigation(db: &Connection) -> Result<String> {
    db.query_row(
        "SELECT json_object(
          'api', 2, 'permissions', json_array('read'),
          'release', json((SELECT value FROM metadata WHERE key='release')),
          'titles', json((SELECT json_group_array(json_array(id, kind, title))
                          FROM documents JOIN search_rows USING(id) ORDER BY documents.rowid)),
          'tree', json((SELECT json_group_array(json_array(
              pos, parent_pos, document_id, folder_key, short_name
          )) FROM (
            SELECT t.rowid pos, p.rowid parent_pos, t.document_id,
                   CASE WHEN t.document_id IS NULL THEN t.key END folder_key,
                   CASE WHEN t.node->>'name' IS NOT d.title THEN t.node->>'name' END short_name
            FROM tree_paths t
            LEFT JOIN tree_paths p ON p.key=t.parent
            LEFT JOIN documents d ON d.id=t.document_id
            ORDER BY t.parent,t.seq
          ))),
          'pathOrder', json((SELECT json_group_object(id,json(paths)) FROM (
            SELECT a.id, (SELECT json_group_array(j.value->>'$[#-1]')
                          FROM json_each(a.model,'$.paths') j) paths
            FROM articles a WHERE a.id IN (
              SELECT document_id FROM tree_paths WHERE document_id IS NOT NULL
              GROUP BY document_id HAVING count(*)>1
            )
          )))
        )",
        [],
        |row| row.get(0),
    )
}

pub fn bootstrap(db: &Connection) -> Result<Value> {
    Ok(json!({"release":release(db)?,"roots":children(db,None)?,"api":1,"permissions":["read"]}))
}
pub fn export_offline(db: &Connection) -> std::result::Result<(), Box<dyn std::error::Error>> {
    let mut out = io::BufWriter::new(io::stdout().lock());
    db.execute_batch("BEGIN")?;
    writeln!(out, "{}", navigation(db)?)?;
    let mut list = db.prepare(
        "SELECT d.id,r.markdown FROM search_rows s JOIN documents d USING(id)
         JOIN revisions r ON r.id=d.current_revision_id ORDER BY s.seq",
    )?;
    let mut links = db.prepare(
        "SELECT a,kind,CASE WHEN kind='links' THEN payload->>3 ELSE '관련 문서' END
           FROM edges WHERE b=?1 AND kind IN ('links','references') ORDER BY kind,seq",
    )?;
    let mut rows = list.query([])?;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let mut model = article(db, &id)?.ok_or(rusqlite::Error::InvalidQuery)?;
        let page = crate::wiki::page(&row.get::<_, String>(1)?)
            .map_err(|_| rusqlite::Error::InvalidQuery)?;
        model["offlinePage"] = json!(page);
        let incoming = links
            .query_map([&id], |row| {
                Ok(json!({"target":row.get::<_, String>(0)?,
                      "kind":row.get::<_, String>(1)?,"label":row.get::<_, String>(2)?}))
            })?
            .collect::<Result<Vec<_>>>()?;
        model["offlineIncoming"] = json!(incoming);
        serde_json::to_writer(&mut out, &model)?;
        writeln!(out)?;
    }
    out.flush()?;
    Ok(())
}

pub fn article(db: &Connection, key: &str) -> Result<Option<Value>> {
    let raw: Option<(String, i64)> = db
        .query_row(
            "SELECT model,current_revision_id FROM articles JOIN documents USING(id) JOIN search_rows USING(id)
    WHERE id=coalesce((SELECT target FROM redirects WHERE old_id=?1),?1)",
            [key],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?;
    let Some((raw, revision)) = raw else {
        return Ok(None);
    };
    let mut value = parse(raw)?;
    let mut sources = serde_json::Map::new();
    let mut notes =
        db.prepare("SELECT notes.id,note FROM notes JOIN json_each(?) AS j ON notes.id=j.value")?;
    let mut rows = notes.query([value["notes"].to_string()])?;
    while let Some(row) = rows.next()? {
        sources.insert(row.get(0)?, parse(row.get(1)?)?);
    }
    value["notes"] = Value::Object(sources);
    value["revision"] = json!(revision);
    // Path, breadcrumb and title data are already resident in the client.
    let model = value.as_object_mut().ok_or(rusqlite::Error::InvalidQuery)?;
    model.remove("paths");
    model.remove("labels");
    if let Some(details) = model.get_mut("details").and_then(Value::as_object_mut) {
        details.retain(|_, detail| {
            let Some(fields) = detail.as_object_mut() else {
                return false;
            };
            fields.retain(|key, _| matches!(key.as_str(), "code" | "projectRole"));
            !fields.is_empty()
        });
    }
    Ok(Some(value))
}
