use super::*;
use axum::{routing::post, Extension};
use rusqlite::{params, Connection, OptionalExtension};
use serde::Serialize;
use serde_json::json;

pub type Result<T> = std::result::Result<T, Fault>;
pub struct Fault(StatusCode, Value);
impl From<rusqlite::Error> for Fault {
    fn from(e: rusqlite::Error) -> Self {
        eprintln!("wiki: {e}");
        Self(
            StatusCode::INTERNAL_SERVER_ERROR,
            json!({"error":"DB 처리에 실패했습니다. 변경 사항은 반영되지 않았습니다."}),
        )
    }
}
impl From<&str> for Fault {
    fn from(s: &str) -> Self {
        Self(StatusCode::UNPROCESSABLE_ENTITY, json!({"error":s}))
    }
}
impl From<serde_json::Error> for Fault {
    fn from(_: serde_json::Error) -> Self {
        "문서 형식을 확인하세요.".into()
    }
}
impl IntoResponse for Fault {
    fn into_response(self) -> Response {
        (self.0, Json(self.1)).into_response()
    }
}
pub const KINDS: [&str; 8] = [
    "업무",
    "조직",
    "사업",
    "규정",
    "자료",
    "용어",
    "외부기관",
    "기타",
];
// Document types are preserved independently of their five navigation roots.
pub fn tree_kind(kind: &str) -> Result<usize> {
    match kind {
        "자료" | "용어" | "외부기관" | "기타" => Ok(4),
        _ => KINDS
            .iter()
            .position(|&v| v == kind)
            .ok_or_else(|| "구분 오류".into()),
    }
}
#[derive(Serialize, Deserialize, PartialEq, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub struct Relation {
    pub target: String,
    pub label: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub reverse: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub r#ref: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub citation: String,
}
#[derive(Serialize, Deserialize, PartialEq, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub struct Page {
    pub title: String,
    pub kind: String,
    pub parent: String,
    pub body: String,
    pub relations: Vec<Relation>,
    pub related: Vec<String>,
}
pub fn metadata(raw: &str) -> Result<Value> {
    let mut m = json!({});
    let (h, _) = raw.split_once("\n---\n").ok_or("문서 머리말이 없습니다.")?;
    for line in h.lines().skip(1) {
        let (k, v) = line.split_once(": ").ok_or("머리말 형식 오류")?;
        m[k] = serde_json::from_str(v)?;
    }
    Ok(m)
}
pub(crate) fn page(raw: &str) -> Result<Page> {
    let h = metadata(raw)?;
    let kind = h["type"].as_str().ok_or("구분 누락")?;
    let k = tree_kind(kind)?;
    let title = h["title"].as_str().ok_or("제목 누락")?;
    let body = raw
        .split_once("\n---\n")
        .unwrap()
        .1
        .strip_prefix(&format!("\n# {title}\n\n"))
        .ok_or("문서 제목 형식 오류")?;
    let parent = if h["root"] == true {
        String::new()
    } else if k == 2 {
        if let Some(key) = h["tree_parent"].as_str() {
            key.to_owned()
        } else if h["regions"].as_array().is_some_and(|v| v.len() == 1) {
            format!(
                "{}/{}",
                h["regions"][0].as_str().unwrap_or_default(),
                h["project_type"].as_str().unwrap_or_default()
            )
        } else {
            "@fixed".into()
        }
    } else if let Some(group) = h["group"].as_str() {
        format!("folder:{k}:{group}")
    } else {
        h["parent"]
            .as_str()
            .map(str::to_owned)
            .unwrap_or_else(|| format!("kind:{k}"))
    };
    Ok(Page {
        title: title.into(),
        kind: kind.into(),
        body: body.into(),
        parent,
        relations: serde_json::from_value(h.get("relations").cloned().unwrap_or(json!([])))?,
        related: serde_json::from_value(h.get("related").cloned().unwrap_or(json!([])))?,
    })
}
fn encode(id: &str, p: &Page, old: Option<&str>) -> Result<String> {
    let mut h = if let Some(s) = old {
        if page(s)? == *p {
            return Ok(s.to_string());
        }
        metadata(s)?
    } else {
        json!({"id":id,"type":p.kind})
    };
    h["title"] = json!(p.title);
    h["local_relations"] = json!(true);
    let obj = h.as_object_mut().unwrap();
    for k in ["parent", "group", "relations", "related"] {
        obj.remove(k);
    }
    if !p.relations.is_empty() {
        h["relations"] = json!(p.relations)
    }
    if !p.related.is_empty() {
        h["related"] = json!(p.related)
    }
    if p.kind == "사업" {
        if !p.parent.is_empty() && p.parent != "@fixed" {
            // A project may appear under several regions. Keep the selected
            // placement separate from sourced project_parents relationships.
            let location = if let Some((_, path)) = p.parent.rsplit_once('@') {
                h["tree_parent"] = json!(p.parent);
                path
            } else {
                h.as_object_mut().unwrap().remove("tree_parent");
                p.parent.as_str()
            };
            let (region, ty) = location
                .rsplit_once('/')
                .ok_or("지역과 사업 유형을 선택하세요.")?;
            h["regions"] = json!([region]);
            h["project_type"] = json!(ty);
            if old.is_none() {
                h["project_role"] = json!(if p.parent.contains('@') {
                    "과업"
                } else {
                    "대상"
                })
            }
        }
    } else if p.parent.starts_with("folder:") {
        h["group"] = json!(p.parent.splitn(3, ':').nth(2).ok_or("분류 오류")?);
    } else if !p.parent.is_empty() && !p.parent.starts_with("kind:") {
        h["parent"] = json!(p.parent)
    }
    let mut s = "---\n".to_string();
    for (k, v) in h.as_object().unwrap() {
        s.push_str(&format!("{k}: {v}\n"))
    }
    Ok(format!("{s}---\n\n# {}\n\n{}", p.title, p.body))
}
// Freeze both sides of legacy links in the same transaction as the first
// publication. Old revisions remain byte-for-byte intact.
fn split_links(db: &Connection) -> Result<()> {
    if db.table_exists(None, "legacy_reverse")? {
        return Ok(());
    }
    db.execute_batch(
        "CREATE TABLE legacy_reverse AS
          SELECT seq,b AS owner,a AS target,payload->>3 AS label,payload->>4 AS citation
          FROM edges WHERE kind='links' AND payload->>3 IS NOT NULL;
         CREATE INDEX legacy_owner ON legacy_reverse(owner,seq);
         UPDATE edges SET payload=json_set(payload,'$[3]',NULL) WHERE kind='links';
         INSERT INTO edges
          SELECT 'links',seq+(SELECT coalesce(max(seq),0)+1 FROM edges WHERE kind='links'),
                 owner,target,json_array(owner,target,label,NULL,citation)
          FROM legacy_reverse;",
    )?;
    Ok(())
}
fn local_page(db: &Connection, id: &str, raw: &str) -> Result<Page> {
    let mut p = page(raw)?;
    if metadata(raw)?["local_relations"] == true {
        return Ok(p);
    }
    for r in &mut p.relations {
        r.reverse.clear();
    }
    let sql = if db.table_exists(None, "legacy_reverse")? {
        "SELECT target,label,citation FROM legacy_reverse WHERE owner=? ORDER BY seq"
    } else {
        "SELECT a,payload->>3,payload->>4 FROM edges WHERE kind='links' AND b=? AND payload->>3 IS NOT NULL ORDER BY seq"
    };
    let mut stmt = db.prepare(sql)?;
    let mut rows = stmt.query([id])?;
    while let Some(row) = rows.next()? {
        let target: String = row.get(0)?;
        let label = row.get::<_, String>(1)?.trim().to_owned();
        if !p
            .relations
            .iter()
            .any(|r| r.target == target && r.label.trim() == label)
        {
            p.relations.push(Relation {
                target,
                label,
                reverse: String::new(),
                r#ref: String::new(),
                citation: row.get::<_, Option<String>>(2)?.unwrap_or_default(),
            });
        }
    }
    Ok(p)
}
fn revision(db: &Connection, id: &str, rev: i64) -> Result<Value> {
    let (raw,r,deleted):(String,i64,bool)=db.query_row("SELECT markdown,r.id,coalesce(c.action='delete',0) FROM documents d JOIN revisions r ON r.document_id=d.id LEFT JOIN changes c ON c.revision=r.id WHERE d.id=?1 AND r.id=coalesce(nullif(?2,0),current_revision_id)",params![id,rev],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?.ok_or("문서 또는 판을 찾을 수 없습니다.")?;
    Ok(json!({"id":id,"revision":r,"page":local_page(db,id,&raw)?,"deleted":deleted}))
}
#[derive(Deserialize, Default)]
struct Filter {
    doc: Option<String>,
    author: Option<String>,
    before: Option<i64>,
    rev: Option<i64>,
    batch: Option<String>,
}
fn history(db: &Connection, q: Filter) -> Result<Value> {
    let doc = q.doc.unwrap_or_default();
    let author = q.author.unwrap_or_default();
    let mut sql="SELECT r.id,r.document_id,d.title,d.kind,c.previous,c.author,c.summary,c.action,c.target,c.stamp,c.delta,r.release_id,d.current_revision_id,x.id IS NOT NULL FROM revisions r JOIN documents d ON d.id=r.document_id LEFT JOIN changes c ON c.revision=r.id LEFT JOIN removed x ON x.id=d.id WHERE r.id<?1".to_owned();
    if !doc.is_empty() {
        sql.push_str(" AND r.document_id=:doc")
    } else if q.batch.is_some() {
        sql.push_str(" AND c.revision IS NULL")
    } else {
        sql.push_str(" AND c.revision IS NOT NULL")
    }
    if !author.is_empty() {
        sql.push_str(" AND c.author=:author")
    }
    sql.push_str(" ORDER BY r.id DESC LIMIT 51");
    let mut stmt = db.prepare(&sql)?;
    stmt.raw_bind_parameter(1, q.before.unwrap_or(i64::MAX))?;
    for (name, s) in [(":doc", doc), (":author", author)] {
        if let Some(i) = stmt.parameter_index(name)? {
            stmt.raw_bind_parameter(i, s)?
        }
    }
    let mut rows = stmt.raw_query();
    let mut items = vec![];
    while let Some(r) = rows.next()? {
        let s = |i: usize| r.get::<_, Option<String>>(i);
        let n = |i: usize| r.get::<_, Option<i64>>(i);
        items.push(json!({"revision":n(0)?,"id":s(1)?,"title":s(2)?,"kind":s(3)?,"previous":n(4)?,"author":s(5)?,"summary":s(6)?,"action":s(7)?,"target":n(8)?,"stamp":s(9)?,"delta":n(10)?,"release":s(11)?,"current":n(12)?,"deleted":r.get::<_,bool>(13)?}));
    }
    Ok(json!({"items":items}))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Save {
    base: i64,
    summary: String,
    token: String,
    slot: String,
    action: String,
    target: Option<i64>,
    page: Page,
    #[serde(default)]
    confirmed: bool,
    #[serde(default, rename = "restoreConfirmed")]
    restore_confirmed: bool,
    #[serde(default, rename = "directPublish")]
    direct_publish: bool,
    #[serde(default)]
    consent: bool,
    #[serde(default)]
    employee: Option<String>,
}
fn valid(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 128
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
}
fn current(db: &Connection, id: &str) -> Result<i64> {
    Ok(db
        .query_row(
            "SELECT current_revision_id FROM documents WHERE id=?",
            [id],
            |r| r.get(0),
        )
        .optional()?
        .unwrap_or(0))
}
fn publish(
    db: &Connection,
    id: &str,
    who: &Identity,
    authenticated: bool,
    input: Value,
) -> Result<Value> {
    let digest = format!("{:x}", Sha256::digest(input.to_string()));
    let s: Save = serde_json::from_value(input)?;
    let direct_restore = s.action == "restore" && s.restore_confirmed;
    let direct_publish = direct_restore || (s.action != "restore" && s.direct_publish);
    if !direct_publish && !s.consent {
        return Err("변경 사항과 사번의 영구 저장에 동의해 주세요.".into());
    }
    // In shared mode the authenticated account is the employee number.
    // Only the standalone workspace accepts a self-reported identifier.
    let employee = if direct_publish {
        None
    } else if authenticated {
        if s.employee.as_ref().is_some_and(|value| value != &who.user) {
            return Err("로그인한 사번이 변경되었습니다. 다시 확인하세요.".into());
        }
        Some(who.user.as_str())
    } else {
        Some(
            s.employee
                .as_deref()
                .filter(|value| {
                    !value.is_empty()
                        && value.len() <= 64
                        && value
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
                })
                .ok_or("사번을 입력해 주세요.")?,
        )
    };
    let p = &s.page;
    if !valid(id)
        || !valid(&s.token)
        || !valid(&s.slot)
        || s.summary.trim().is_empty()
        || s.summary.len() > 600
        || !matches!(
            s.action.as_str(),
            "edit" | "create" | "delete" | "restore" | "undo"
        )
    {
        return Err("요약과 요청 정보를 확인하세요.".into());
    }
    if let Some((rev,hash,doc))=db.query_row("SELECT revision,digest,document_id FROM changes JOIN revisions ON revision=id WHERE author=? AND token=?",params![who.user,s.token],|r|Ok((r.get::<_,i64>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?))).optional()?{
  if hash!=digest||doc!=id{return Err("이미 사용된 요청 번호입니다.".into())}
  return Ok(json!({"revision":rev,"replayed":true}))
 }
    let base = current(db, id)?;
    if base != s.base {
        return Err(Fault(
            StatusCode::CONFLICT,
            json!({"error":"다른 판이 먼저 저장되었습니다.","latest":revision(db,id,0)?}),
        ));
    }
    let create = base == 0;
    let delete = s.action == "delete";
    if create && (!KINDS.contains(&p.kind.as_str()) || p.parent.is_empty() || p.parent == "@fixed")
    {
        return Err("새 문서는 트리에서 상위 노드를 선택해 추가하세요.".into());
    }
    if create != (s.action == "create")
        || create
            && (!id.starts_with("wiki_")
                || db
                    .prepare("SELECT 1 FROM redirects WHERE old_id=?")?
                    .exists([id])?
                || db.query_row("SELECT count(*)>=500000 FROM search_rows", [], |r| {
                    r.get::<_, bool>(0)
                })?)
    {
        return Err("새 문서 ID 또는 문서 수 한도를 확인하세요.".into());
    }
    let old: Option<String> = db
        .query_row("SELECT markdown FROM revisions WHERE id=?", [base], |r| {
            r.get(0)
        })
        .optional()?;
    split_links(db)?;
    let before = old
        .as_deref()
        .map(|raw| local_page(db, id, raw))
        .transpose()?;
    let removed = db
        .prepare("SELECT 1 FROM removed WHERE id=?")?
        .exists([id])?;
    if (delete || s.action == "restore" || s.action == "undo") && who.role != "reviewer" {
        return Err(Fault(
            StatusCode::FORBIDDEN,
            json!({"error":"복원 권한이 필요합니다."}),
        ));
    }
    if removed && s.action != "restore" {
        return Err("삭제된 문서는 이전 판을 복원한 뒤 편집하세요.".into());
    }
    if matches!(s.action.as_str(), "restore" | "undo") {
        let target = s.target.filter(|x| *x > 0).ok_or("대상 판을 선택하세요.")?;
        let historic = revision(db, id, target)?;
        if s.action=="undo" && !db.prepare("SELECT 1 FROM changes WHERE revision=? AND previous IS NOT NULL AND action<>'delete'")?.exists([target])? {
            return Err("취소할 편집 판을 확인하세요.".into())
        }
        if s.action == "restore" && (historic["page"] != json!(p) || historic["deleted"] == true) {
            return Err("복원 대상 판과 내용이 다릅니다.".into());
        }
        if !direct_restore && p.kind == "규정" && !s.confirmed {
            return Err("현행 효력을 확인한 뒤 복원하세요.".into());
        }
    } else if s.target.is_some() {
        return Err("대상 판 오류".into());
    }
    if let Some(prev) = &before {
        if p.kind != prev.kind || delete && prev != p {
            return Err("구분 또는 삭제 대상이 다릅니다.".into());
        }
        if !removed && !delete && prev == p {
            return Err("변경된 내용이 없습니다.".into());
        }
    }
    if p.title.trim().is_empty()
        || p.title.trim() != p.title
        || p.title.chars().any(char::is_control)
        || p.title.len() > 900
        || p.relations.len() + p.related.len() > 1000
        || !KINDS.contains(&p.kind.as_str())
    {
        return Err("문서 제목·구분·연결 수를 확인하세요.".into());
    }
    let raw = encode(id, p, old.as_deref())?;
    let rev: i64 = db.query_row("SELECT max(id)+1 FROM revisions", [], |r| r.get(0))?;
    if create {
        db.execute(
            "INSERT INTO documents VALUES(?,?,?,?)",
            params![id, p.kind, p.title, rev],
        )?;
    }
    let hash = format!("{:x}", Sha256::digest(&raw));
    db.execute(
        "INSERT INTO revisions VALUES(?,?,?,?,?)",
        params![rev, id, raw, hash, format!("wiki-{rev}")],
    )?;
    db.execute(
        "UPDATE documents SET title=?,current_revision_id=? WHERE id=?",
        params![p.title, rev, id],
    )?;
    projection::apply(
        db,
        id,
        before.as_ref(),
        p,
        &metadata(&raw)?,
        delete,
        removed,
    )?;
    let bytes = |v: &Page| (v.body.len() + v.title.len() + 4) as i64;
    let delta = if delete { 0 } else { bytes(p) }
        - if removed {
            0
        } else {
            before.as_ref().map_or(0, bytes)
        };
    db.execute("INSERT INTO changes VALUES(?,nullif(?,0),?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now'),?,?,?)",params![rev,base,who.user,s.summary,s.action,s.target,s.token,digest,delta])?;
    // Added lazily so existing v2 workspaces need no rebuild. No retrospective consent.
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS publication_consents(
        revision INTEGER PRIMARY KEY REFERENCES changes(revision),
        employee TEXT NOT NULL, authenticated INTEGER NOT NULL,
        statement TEXT NOT NULL
    )",
    )?;
    if let Some(employee) = employee {
        db.execute(
            "INSERT INTO publication_consents(revision,employee,authenticated,statement)
        VALUES(?,?,?,'변경 사항이 사번과 함께 영구적으로 저장되는 것에 동의합니다.')",
            params![rev, employee, authenticated],
        )?;
    }
    db.execute(
        "DELETE FROM drafts WHERE author=? AND slot=? AND document=?",
        params![who.user, s.slot, id],
    )?;
    Ok(json!({"revision":rev}))
}

async fn query<F>(s: App, job: F) -> Result<Json<Value>>
where
    F: FnOnce(&Connection) -> Result<Value> + Send + 'static,
{
    let permit = s
        .permits
        .clone()
        .acquire_owned()
        .await
        .map_err(|_| "잠시 후 다시 시도하세요.")?;
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        job(&db::open(&s.path)?).map(Json)
    })
    .await
    .map_err(|_| "요청 실패")?
}
async fn write(
    State(s): State<App>,
    Extension(who): Extension<Identity>,
    Path((id, operation)): Path<(String, String)>,
    headers: axum::http::HeaderMap,
    Json(mut input): Json<Value>,
) -> Result<Json<Value>> {
    let guard = s.writer.clone().lock_owned().await;
    tokio::task::spawn_blocking(move||{
  let _guard=guard;
  // Recheck the credential after waiting for the previous transaction.
  let authorized=identity(&s,&headers);
  if !authorized.is_some_and(|v|v.user==who.user && v.role==who.role && v.role!="reader"){
   return Err(Fault(StatusCode::FORBIDDEN,json!({"error":"편집 권한이 변경되었습니다."})));
  }
  let mut db=Connection::open_with_flags(&s.path,rusqlite::OpenFlags::SQLITE_OPEN_READ_WRITE)?;
  db.execute_batch("PRAGMA foreign_keys=ON; PRAGMA trusted_schema=OFF; PRAGMA busy_timeout=5000;")?;
  let tx=db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
  if operation=="draft"{
   let slot=input["slot"].as_str().filter(|v|valid(v)).ok_or("임시 저장 번호 오류")?.to_owned();
   if !valid(&id)||input.to_string().len()>512*1024{return Err("임시 저장 크기 초과".into())}
   if input["discard"]==true{tx.execute("DELETE FROM drafts WHERE author=? AND slot=? AND document=?",params![who.user,slot,id])?;}
   else{
    // Draft recovery must never restore an employee number or an old agreement.
    if let Some(obj)=input.as_object_mut(){obj.remove("consent");obj.remove("employee");}
    let _:Save=serde_json::from_value(input.clone())?;
    tx.execute("INSERT INTO drafts VALUES(?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now')) ON CONFLICT(author,slot) DO UPDATE SET payload=excluded.payload,stamp=excluded.stamp",params![who.user,slot,id,input.to_string()])?;
   }
   tx.commit()?;return Ok(Json(json!({"saved":true})))
  }
  if operation!="revisions"{return Err("지원하지 않는 요청입니다.".into())}
  let result=publish(&tx,&id,&who,s.accounts.is_some(),input)?;
  let index=load_index(&tx)?;
  let mut lock=s.index.write().unwrap();
  tx.commit()?;*lock=index;
  Ok(Json(result))
 }).await.map_err(|_|"저장 실패")?
}
// Backlinks and managed records are separate from editable relations.
fn connections(db: &Connection, id: &str) -> Result<Value> {
    let mut stmt = db.prepare(
        "SELECT a,kind,CASE WHEN kind='links' THEN payload->>2 ELSE '관련 문서' END
           FROM edges WHERE b=?1 AND kind IN ('links','references')
         UNION ALL SELECT CASE WHEN a=?1 THEN b ELSE a END,kind,payload->>2
           FROM edges WHERE (a=?1 OR b=?1) AND kind='recordLinks'
         UNION ALL SELECT a,'mention','본문에서 참조함' FROM mentions WHERE b=?1 AND a<>?1
         UNION ALL SELECT j.value->>0,'project','하위 사업·과업'
           FROM articles x,json_each(x.model,'$.projects') j WHERE x.id=?1
         UNION ALL SELECT j.value->>0,'project','상위 사업'
           FROM articles x,json_each(x.model,'$.doc.projectParents') j WHERE x.id=?1",
    )?;
    let items=stmt.query_map([id],|r|Ok(json!({
        "target":r.get::<_,String>(0)?,"kind":r.get::<_,String>(1)?,"label":r.get::<_,String>(2)?
    })))?.collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(json!(items))
}
pub fn routes(app: Router<App>) -> Router<App> {
    app.route("/api/v1/documents/{id}/{operation}",post(write))
 .route("/api/v1/connections/{id}",get(|State(s):State<App>,Path(id):Path<String>|query(s,move|db|connections(db,&id))))
 .route("/api/v1/history",get(|State(s):State<App>,Query(q):Query<Filter>|query(s,move|db|history(db,q))))
 .route("/api/v1/revisions/{id}",get(|State(s):State<App>,Path(id):Path<String>,Query(q):Query<Filter>|query(s,move|db|revision(db,&id,q.rev.unwrap_or_default()))))
 .route("/api/v1/session",get(|State(s):State<App>,Extension(who):Extension<Identity>|{
  let authenticated=s.accounts.is_some();
  query(s,move|db|{
  let mut stmt=db.prepare("SELECT document,slot,stamp,payload FROM drafts WHERE author=? ORDER BY stamp DESC")?;
  let mut rows=stmt.query([&who.user])?;let mut drafts=vec![];
  while let Some(r)=rows.next()?{
   let payload:Value=serde_json::from_str(&r.get::<_,String>(3)?)?;
   drafts.push(json!({"id":r.get::<_,String>(0)?,"slot":r.get::<_,String>(1)?,"stamp":r.get::<_,String>(2)?,"title":payload["page"]["title"]}));
  }
  Ok(json!({"user":who.user,"role":who.role,"authenticated":authenticated,"drafts":drafts}))
 })}))
 .route("/api/v1/drafts/{slot}",get(|State(s):State<App>,Extension(who):Extension<Identity>,Path(slot):Path<String>|query(s,move|db|{
  let raw:String=db.query_row("SELECT payload FROM drafts WHERE author=? AND slot=?",params![who.user,slot],|r|r.get(0))?;
  Ok(serde_json::from_str(&raw)?)
 })))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn all_originals() {
        let file =
            std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../data-server/everywork.db");
        if !file.exists() {
            return;
        }
        let db = db::open(&file).unwrap();
        let mut stmt = db
            .prepare("SELECT document_id,markdown FROM revisions")
            .unwrap();
        let mut rows = stmt.query([]).unwrap();
        let mut count = 0;
        while let Some(r) = rows.next().unwrap() {
            let id: String = r.get(0).unwrap();
            let raw: String = r.get(1).unwrap();
            let p = page(&raw).unwrap_or_else(|_| panic!("invalid header: {id}"));
            lh_core::wiki::parse(&p.body, "").unwrap_or_else(|e| panic!("{id}: {e}"));
            assert_eq!(encode(&id, &p, Some(&raw)).ok().as_ref(), Some(&raw));
            count += 1;
        }
        println!("{count} wiki sources verified");
    }
}
