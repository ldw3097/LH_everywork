mod db;
mod projection;
mod search;
mod wiki;
use axum::{
    body::Bytes,
    extract::{Path, Query, Request, State},
    http::{header, HeaderValue, StatusCode},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::get,
    Json, Router,
};
use base64::{engine::general_purpose::STANDARD, Engine};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{collections::HashMap, path::PathBuf, sync::Arc};
use subtle::ConstantTimeEq;

#[derive(Clone)]
struct Identity {
    user: String,
    role: String,
}
struct Index {
    navigation: Bytes,
    snapshot: String,
}
struct Service {
    index: std::sync::RwLock<Index>,
    writer: Arc<tokio::sync::Mutex<()>>,
    local_role: String,
    wiki: bool,
    path: PathBuf,
    host: String,
    accounts: Option<PathBuf>,
    permits: Arc<tokio::sync::Semaphore>,
}
type App = Arc<Service>;
type ApiResult = Result<Json<Value>, StatusCode>;
fn accounts(path: &std::path::Path) -> Result<HashMap<String, (String, String)>, &'static str> {
    let mut users = HashMap::new();
    for line in std::fs::read_to_string(path)
        .map_err(|_| "accounts unavailable")?
        .lines()
    {
        let mut fields = line.split('\t');
        let id = fields.next().unwrap_or_default();
        let hash = fields.next().unwrap_or_default();
        let role = fields.next().unwrap_or("reader");
        if id.is_empty()
            || id.len() > 64
            || !id
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
            || hash.len() != 64
            || !hash.bytes().all(|c| c.is_ascii_hexdigit())
            || !matches!(role, "reader" | "editor" | "reviewer")
            || fields.next().is_some()
            || users
                .insert(id.to_owned(), (hash.into(), role.into()))
                .is_some()
        {
            return Err("invalid account");
        }
    }
    if users.is_empty() {
        return Err("no accounts");
    }
    Ok(users)
}
fn identity(state: &Service, headers: &axum::http::HeaderMap) -> Option<Identity> {
    let Some(path) = &state.accounts else {
        return Some(Identity {
            user: "local".into(),
            role: state.local_role.clone(),
        });
    };
    let bytes = STANDARD
        .decode(
            headers
                .get(header::AUTHORIZATION)?
                .to_str()
                .ok()?
                .strip_prefix("Basic ")?,
        )
        .ok()?;
    let pair = std::str::from_utf8(&bytes).ok()?;
    let (name, _) = pair.split_once(':')?;
    let hash = format!("{:x}", Sha256::digest(bytes.as_slice()));
    let (expected, role) = accounts(path).ok()?.remove(name)?;
    bool::from(expected.as_bytes().ct_eq(hash.as_bytes())).then(|| Identity {
        user: name.into(),
        role,
    })
}
async fn boundary(State(state): State<App>, mut request: Request, next: Next) -> Response {
    let headers = request.headers();
    if headers.get("host").and_then(|s| s.to_str().ok()) != Some(&state.host)
        || headers.get("sec-fetch-site").is_some_and(|s| {
            s == "cross-site"
                && headers
                    .get("sec-fetch-mode")
                    .is_none_or(|m| m != "navigate")
        })
    {
        return StatusCode::FORBIDDEN.into_response();
    }
    let Some(who) = identity(&state, headers) else {
        return (
            StatusCode::UNAUTHORIZED,
            [(
                header::WWW_AUTHENTICATE,
                "Basic realm=\"LH Wiki\", charset=\"UTF-8\"",
            )],
        )
            .into_response();
    };
    let snapshot = state.index.read().unwrap().snapshot.clone();
    let writing = request.method() == axum::http::Method::POST;
    if writing
        && state.wiki
        && (who.role == "reader"
            || headers.get("x-lh-write").is_none_or(|v| v != "wiki-v1")
            || headers
                .get("sec-fetch-site")
                .is_some_and(|s| s != "same-origin")
            || headers.get("origin").is_some_and(|origin| {
                origin
                    != &format!(
                        "{}://{}",
                        if state.accounts.is_some() {
                            "https"
                        } else {
                            "http"
                        },
                        state.host
                    )
            }))
    {
        return StatusCode::FORBIDDEN.into_response();
    }
    if headers
        .get("x-lh-snapshot")
        .is_some_and(|s| s != snapshot.as_str())
        && !writing
    {
        return StatusCode::CONFLICT.into_response();
    }
    let index = request.uri().path() == "/api/v1/index";
    let role = who.role.clone();
    request.extensions_mut().insert(who);
    let mut r = next.run(request).await;
    if !writing && snapshot != state.index.read().unwrap().snapshot {
        return StatusCode::CONFLICT.into_response();
    }
    r.headers_mut()
        .insert("x-lh-snapshot", HeaderValue::from_str(&snapshot).unwrap());
    if index && state.wiki {
        r.headers_mut()
            .insert("x-lh-role", HeaderValue::from_str(&role).unwrap());
    }
    const POLICY: &str = concat!(
        "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; ",
        "worker-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; ",
        "img-src 'self' data:; font-src 'self'; frame-ancestors 'none'; ",
        "base-uri 'none'; form-action 'self'"
    );
    for (key, value) in [
        ("cache-control", "private, no-store"),
        ("x-content-type-options", "nosniff"),
        ("referrer-policy", "no-referrer"),
        ("content-security-policy", POLICY),
    ] {
        r.headers_mut().insert(key, HeaderValue::from_static(value));
    }
    r
}
async fn read<F>(state: App, job: F) -> ApiResult
where
    F: FnOnce(&rusqlite::Connection) -> rusqlite::Result<Value> + Send + 'static,
{
    let permit = state
        .permits
        .clone()
        .acquire_owned()
        .await
        .map_err(|_| StatusCode::SERVICE_UNAVAILABLE)?;
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        let result = db::open(&state.path).and_then(|db| job(&db));
        match result {
            Ok(Value::Null) => Err(StatusCode::NOT_FOUND),
            Ok(value) => Ok(Json(value)),
            Err(e) => {
                eprintln!("read failed: {e}");
                Err(StatusCode::INTERNAL_SERVER_ERROR)
            }
        }
    })
    .await
    .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
}
#[derive(Deserialize)]
struct Search {
    q: String,
    #[serde(default)]
    offset: usize,
    #[serde(default)]
    ids_only: bool,
}
async fn find(State(s): State<App>, Query(query): Query<Search>) -> ApiResult {
    if query.q.chars().count() > 160 || query.q.contains('\0') {
        return Err(StatusCode::BAD_REQUEST);
    }
    read(s, move |db| {
        search::search(db, &query.q, query.offset, query.ids_only)
    })
    .await
}
async fn document(State(s): State<App>, Path(id): Path<String>) -> ApiResult {
    read(
        s,
        move |db| Ok(db::article(db, &id)?.unwrap_or(Value::Null)),
    )
    .await
}
async fn children(State(s): State<App>, Path(key): Path<String>) -> ApiResult {
    read(s, move |db| db::children(db, Some(&key))).await
}
macro_rules! file {
    ($path:literal,$mime:literal) => {
        get(|| async {
            (
                [(header::CONTENT_TYPE, $mime)],
                include_bytes!(concat!("../../../", $path)).as_slice(),
            )
        })
    };
}
fn routes(s: App) -> Router {
    let mut app = Router::new();
    if s.wiki {
        app = wiki::routes(app);
    }
    app.route("/editor.js", file!("web/editor.js","text/javascript; charset=utf-8"))
       .route("/editor.css", file!("web/editor.css","text/css; charset=utf-8"))
        .route("/", file!("web/index.html", "text/html; charset=utf-8"))
        .route(
            "/ui.css",
            file!("design/app/탐색.css", "text/css; charset=utf-8"),
        )
        .route(
            "/ui.js",
            file!("web/ui.js", "text/javascript; charset=utf-8"),
        )
        .route(
            "/worker.js",
            file!("web/worker.js", "text/javascript; charset=utf-8"),
        )
        .route(
            "/pkg/lh_wasm.js",
            file!("web/pkg/lh_wasm.js", "text/javascript; charset=utf-8"),
        )
        .route(
            "/pkg/lh_wasm_bg.wasm",
            file!("web/pkg/lh_wasm_bg.wasm", "application/wasm"),
        )
        .route(
            "/mermaid.js",
            file!(
                "design/app/vendor/mermaid-tiny/mermaid.tiny.js",
                "text/javascript; charset=utf-8"
            ),
        )
        .route("/api/v1/index",get(|State(s):State<App>|async move{
            ([(header::CONTENT_TYPE,"application/json")],s.index.read().unwrap().navigation.clone())
        }))
        .route(
            "/api/v1/bootstrap",
            get(|State(s): State<App>| read(s, db::bootstrap)),
        )
        .route(
            "/api/v1/titles",
            get(|State(s): State<App>| {
                read(s, |db| {
                    let list: String =
                        db.query_row("SELECT json_group_array(json_array(id,kind,title)) FROM documents JOIN search_rows USING(id)", [], |r| {
                            r.get(0)
                        })?;
                    serde_json::from_str(&list).map_err(|_| rusqlite::Error::InvalidQuery)
                })
            }),
        )
        .route("/api/v1/changes",get(|State(s):State<App>,Query(q):Query<HashMap<String,String>>|async move{
            let index=s.index.read().unwrap();Json(serde_json::json!({"snapshot":index.snapshot,"reload":q.get("since")!=Some(&index.snapshot)}))
        }))
        .route("/api/v1/documents/{id}", get(document))
        .route("/api/v1/tree/{key}/children", get(children))
        .route("/api/v1/search", get(find))
        .layer(middleware::from_fn_with_state(s.clone(), boundary))
        .with_state(s)
}
#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args.len() < 2 {
        return Err("usage: everywork init SOURCE NEW_DB | workspace DB [PORT] | check DB | backup DB OUTPUT | export-offline DB | local DB [PORT] | serve DB PORT USERS.tsv HOST".into());
    }
    let path = PathBuf::from(&args[1]).canonicalize()?;
    let conn = db::open(&path)?;
    db::check(
        &conn,
        matches!(args[0].as_str(), "check" | "backup" | "init"),
    )?;
    let mut users = None;
    let wiki = conn.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0))? == 2;
    match args[0].as_str() {
        "check" => return Ok(()),
        "export-offline" if args.len() == 2 => return db::export_offline(&conn),
        "init" | "backup" if args.len() == 3 => {
            if args[0] == "init" && wiki {
                return Err("already initialized".into());
            }
            let dest = PathBuf::from(&args[2]);
            std::fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&dest)?;
            conn.backup("main", &dest, None::<fn(rusqlite::backup::Progress)>)?;
            if args[0] == "init" {
                let copy = rusqlite::Connection::open(&dest)?;
                copy.execute_batch(include_str!("../../../migrations/002_wiki.sql"))?;
            }
            db::check(&db::open(&dest)?, true)?;
            return Ok(());
        }
        "serve" if args.len() == 5 => {
            let file = PathBuf::from(&args[3]).canonicalize()?;
            accounts(&file)?;
            users = Some(file);
        }
        "workspace" if args.len() <= 3 && wiki => {}
        "local" if args.len() <= 3 => {}
        _ => return Err("invalid command or missing arguments".into()),
    }
    let index = load_index(&conn)?;
    drop(conn);
    let port: u16 = args.get(2).map(|s| s.parse()).transpose()?.unwrap_or(8787);
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", port)).await?;
    let addr = listener.local_addr()?;
    let host = args.get(4).cloned().unwrap_or_else(|| addr.to_string());
    println!(
        "LH Wiki · http://{addr} · Host {host} · {}",
        if wiki {
            "wiki"
        } else if users.is_none() {
            "local preview"
        } else {
            "authenticated read-only"
        }
    );
    let service = Arc::new(Service {
        path,
        index: std::sync::RwLock::new(index),
        wiki,
        writer: Arc::new(tokio::sync::Mutex::new(())),
        local_role: if args[0] == "workspace" {
            "reviewer"
        } else {
            "reader"
        }
        .into(),
        host,
        accounts: users,
        permits: Arc::new(tokio::sync::Semaphore::new(6)),
    });
    axum::serve(listener, routes(service))
        .with_graceful_shutdown(async {
            let _ = tokio::signal::ctrl_c().await;
        })
        .await?;
    Ok(())
}

fn load_index(db: &rusqlite::Connection) -> rusqlite::Result<Index> {
    let navigation = Bytes::from(db::navigation(db)?);
    let (id, sha): (i64, String) = db.query_row(
        "SELECT id,sha256 FROM revisions ORDER BY id DESC LIMIT 1",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?;
    let mut h = Sha256::new();
    h.update(format!("wiki-v1:{id}:{sha}"));
    h.update(&navigation);
    Ok(Index {
        navigation,
        snapshot: format!("{:x}", h.finalize()),
    })
}
