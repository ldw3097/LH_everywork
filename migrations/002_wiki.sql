PRAGMA journal_mode=WAL;
BEGIN IMMEDIATE;
CREATE TABLE changes(
 revision INTEGER PRIMARY KEY REFERENCES revisions(id),
 previous INTEGER REFERENCES revisions(id),
 author TEXT NOT NULL, summary TEXT NOT NULL, action TEXT NOT NULL,
 target INTEGER REFERENCES revisions(id), stamp TEXT NOT NULL,
 token TEXT NOT NULL, digest TEXT NOT NULL, delta INTEGER NOT NULL,
 UNIQUE(author,token)
);
CREATE INDEX edits_by_user ON changes(author,revision);
CREATE TABLE drafts(
 author TEXT NOT NULL, slot TEXT NOT NULL, document TEXT NOT NULL,
 payload TEXT NOT NULL, stamp TEXT NOT NULL, PRIMARY KEY(author,slot)
);
CREATE INDEX own_drafts ON drafts(author,document);
CREATE TABLE removed(id TEXT PRIMARY KEY REFERENCES documents(id));
CREATE INDEX history_by_document ON revisions(document_id,id DESC);
CREATE TABLE mentions(a TEXT NOT NULL REFERENCES documents(id),b TEXT NOT NULL REFERENCES documents(id),PRIMARY KEY(a,b));
CREATE INDEX incoming ON mentions(b);
INSERT OR IGNORE INTO mentions
 SELECT a.id,coalesce(r.target,j.value) FROM articles a,json_tree(a.model,'$.doc') j
 LEFT JOIN redirects r ON r.old_id=j.value WHERE j.key='target';
-- The static release coalesces reciprocal references for display. Recover
-- ownership before either side can independently remove its reference.
WITH raw AS (
 SELECT document_id id,substr(markdown,instr(markdown,char(10)||'related: ')+10) tail
 FROM revisions WHERE instr(markdown,char(10)||'related: ')>0
), pairs AS (
 SELECT raw.id a,j.value b FROM raw,json_each(substr(tail,1,instr(tail,char(10))-1)) j
 WHERE EXISTS(SELECT 1 FROM edges WHERE kind='references' AND a=j.value AND b=raw.id)
), last AS (SELECT max(seq) n FROM edges WHERE kind='references')
INSERT INTO edges(kind,seq,a,b,payload)
 SELECT 'references',n+row_number() OVER (ORDER BY a,b),a,b,json_array(a,b) FROM pairs,last;
PRAGMA user_version=2;
COMMIT;
