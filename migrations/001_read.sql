PRAGMA foreign_keys=ON;
PRAGMA user_version=1;
CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE documents(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, current_revision_id INTEGER NOT NULL,
 FOREIGN KEY(id,current_revision_id) REFERENCES revisions(document_id,id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE revisions(
 id INTEGER PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id), markdown TEXT NOT NULL,
 sha256 TEXT NOT NULL, release_id TEXT NOT NULL, UNIQUE(document_id,id), UNIQUE(document_id,release_id)
);
CREATE TABLE legacy_history(id TEXT PRIMARY KEY, status TEXT, entry TEXT NOT NULL);
CREATE TABLE redirects(old_id TEXT PRIMARY KEY, target TEXT NOT NULL REFERENCES documents(id));
CREATE TABLE notes(id TEXT PRIMARY KEY, note TEXT NOT NULL);
CREATE TABLE edges(
 kind TEXT NOT NULL, seq INTEGER NOT NULL, a TEXT NOT NULL REFERENCES documents(id),
 b TEXT NOT NULL REFERENCES documents(id), payload TEXT NOT NULL, PRIMARY KEY(kind,seq)
);
CREATE INDEX edge_forward ON edges(a,kind);
CREATE INDEX edge_reverse ON edges(b,kind);
CREATE TABLE tree_paths(
 key TEXT PRIMARY KEY, parent TEXT REFERENCES tree_paths(key) DEFERRABLE INITIALLY DEFERRED,
 document_id TEXT REFERENCES documents(id), seq INTEGER NOT NULL, node TEXT NOT NULL
);
CREATE INDEX siblings ON tree_paths(parent,seq);
CREATE INDEX placements ON tree_paths(document_id);
-- All projections below can be regenerated from the same verified release.
CREATE TABLE articles(id TEXT PRIMARY KEY REFERENCES documents(id), model TEXT NOT NULL);
CREATE TABLE search_rows(
 seq INTEGER PRIMARY KEY, id TEXT UNIQUE REFERENCES documents(id), fields TEXT NOT NULL, result TEXT NOT NULL
);
CREATE VIRTUAL TABLE search_fts USING fts5(grams,content='',detail=none,columnsize=0);
