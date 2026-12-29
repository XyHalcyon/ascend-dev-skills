"""Local job state for framework change detection and benchmark reconciliation."""
from contextlib import contextmanager
import sqlite3,json,hashlib
from pathlib import Path
from integrity import require,encode,digest

class TaskState:
    def __init__(self,home):
        root=Path(home).expanduser().resolve()
        require(not root.is_relative_to(Path(__file__).resolve().parents[2]),'keep task state outside the Skill')
        require(not any((root/n).exists() for n in ['definitions.db','library.db','manifest.json']),'use a separate task directory')
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        path=root/'task.db'
        require(not path.is_symlink(),'invalid task state')
        self.db=sqlite3.connect(path,timeout=30,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS revisions(
            id INTEGER PRIMARY KEY, category TEXT CHECK(category IN ('frameworks','benchmarks')),
            key TEXT, source TEXT, sha TEXT, body TEXT);
          CREATE INDEX IF NOT EXISTS task_idx ON revisions(category,key,id);
          CREATE TABLE IF NOT EXISTS artifacts(sha TEXT PRIMARY KEY, content BLOB NOT NULL);
          CREATE VIEW IF NOT EXISTS current AS SELECT * FROM revisions WHERE
            id IN (SELECT MAX(id) FROM revisions GROUP BY category,key);
        """)
        path.chmod(0o600)
    def close(self):self.db.close()
    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        with self.db:yield self
    def content(self,blob):
        sha=hashlib.sha256(blob).hexdigest()
        self.db.execute('INSERT OR IGNORE INTO artifacts VALUES (?,?)',(sha,blob))
        return sha
    def get(self,c,k):
        return self.db.execute('SELECT * FROM revisions WHERE category=? AND key=? ORDER BY id DESC LIMIT 1',(c,k)).fetchone()
    def rows(self,view='current',category=None):
        require(view in ('current','revisions'),'invalid task view')
        return self.db.execute('SELECT * FROM '+view+' WHERE (? IS NULL OR category=?) ORDER BY id',(category,category))
    def put(self,c,k,obj,source):
        require(self.db.in_transaction and c in ('frameworks','benchmarks'),'invalid task record')
        old=self.get(c,k)
        sig=digest(obj)
        if old and old['sha']==sig:return old['id']
        return self.db.execute('INSERT INTO revisions VALUES(NULL,?,?,?,?,?)',(c,k,source,sig,encode(obj))).lastrowid
    def verify(self):
        require(self.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','damaged task state')
        for r in self.rows('revisions'):
            require(digest(json.loads(r['body']))==r['sha'],'invalid task record')
        for r in self.db.execute('SELECT * FROM artifacts'):
            require(hashlib.sha256(r['content']).hexdigest()==r['sha'],'invalid source cache')
        return {c:sum(1 for _ in self.rows('current',c)) for c in ('frameworks','benchmarks')}
