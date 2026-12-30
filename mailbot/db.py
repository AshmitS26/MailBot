import json
import sqlite3
from pathlib import Path
from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_permissions(account TEXT PRIMARY KEY,enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS emails(
 id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT NOT NULL, mailbox TEXT NOT NULL DEFAULT 'INBOX',
 validity TEXT NOT NULL, uid INTEGER NOT NULL, message_id TEXT, subject TEXT, sender TEXT,
 address TEXT, recipients TEXT, date TEXT, body TEXT, attachments TEXT, synced TEXT,
 UNIQUE(account,mailbox,validity,uid), UNIQUE(account,id));
CREATE INDEX IF NOT EXISTS email_date ON emails(account,date);
CREATE INDEX IF NOT EXISTS email_sender ON emails(account,address);
CREATE TABLE IF NOT EXISTS email_chunks(id INTEGER PRIMARY KEY AUTOINCREMENT, email_id INTEGER NOT NULL
 REFERENCES emails ON DELETE CASCADE, text TEXT NOT NULL, embedding BLOB, dim INTEGER, model TEXT);
CREATE INDEX IF NOT EXISTS chunk_source ON email_chunks(email_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text);
CREATE TRIGGER IF NOT EXISTS chunk_insert AFTER INSERT ON email_chunks BEGIN
 INSERT INTO chunks_fts(rowid,text) VALUES(new.id,new.text); END;
CREATE TRIGGER IF NOT EXISTS chunk_delete AFTER DELETE ON email_chunks BEGIN
 DELETE FROM chunks_fts WHERE rowid=old.id; END;
CREATE TABLE IF NOT EXISTS sync_state(account TEXT PRIMARY KEY,last_sync TEXT);
CREATE TABLE IF NOT EXISTS email_summaries(email_id INTEGER REFERENCES emails ON DELETE CASCADE,
 kind TEXT,model TEXT,value TEXT,PRIMARY KEY(email_id,kind,model));
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY,account TEXT NOT NULL,title TEXT NOT NULL,
 content TEXT NOT NULL,source INTEGER,created TEXT,modified TEXT,UNIQUE(account,title,content),
 FOREIGN KEY(account,source) REFERENCES emails(account,id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS deadlines(id INTEGER PRIMARY KEY,account TEXT NOT NULL,title TEXT NOT NULL,
 description TEXT,category TEXT,due TEXT NOT NULL,time TEXT,source INTEGER,evidence TEXT,done INTEGER DEFAULT 0,
 FOREIGN KEY(account,source) REFERENCES emails(account,id) ON DELETE CASCADE);
CREATE UNIQUE INDEX IF NOT EXISTS deadline_identity ON deadlines(account,title,due,ifnull(source,0));
"""

def connect(path=config.DB):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=20, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    return db

def chunks(subject, body):
    prefix = subject.encode()[:60].decode(errors="ignore")
    # Conservative UTF-8 byte budget bounds the number of WordPiece tokens.
    budget = max(4, min(config.SIZE, 250-len(prefix.encode())))
    data = body.encode()
    start = 0
    while start < len(data) or start == 0:
        end = min(start+budget,len(data))
        if end<len(data):
            while data[end] & 192 == 128:
                end -= 1
            boundary = max(data.rfind(b" ",start+budget//2,end),data.rfind(b"\n",start+budget//2,end))
            if boundary>start:
                end = boundary+1
        part = data[start:end].decode()
        yield (prefix+"\n"+part).strip()
        if end >= len(data):
            break
        start = max(start+1,end-min(config.OVERLAP,budget//3))
        while start < len(data) and data[start] & 192 == 128:
            start += 1

def store(db, account, validity, uid, mail):
    with db:
        cur = db.execute("""INSERT INTO emails(account,validity,uid,message_id,subject,sender,address,
            recipients,date,body,attachments,synced) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(account,mailbox,validity,uid) DO NOTHING""",
            (account,validity,uid,mail["message_id"],mail["subject"],mail["sender"],mail["address"],
             mail["recipients"],mail["date"],mail["body"],json.dumps(mail["attachments"]),config.now().isoformat()))
        if cur.rowcount:
            db.executemany("INSERT INTO email_chunks(email_id,text) VALUES(?,?)",
                           ((cur.lastrowid,t) for t in dict.fromkeys(chunks(mail["subject"],mail["body"]))))
        return cur.rowcount

def email(db, account, source):
    row = db.execute("SELECT * FROM emails WHERE account=? AND id=?", (account,source)).fetchone()
    if not row:
        raise ValueError("Email unavailable")
    return dict(row)

def note(db, account, title, content, source=None):
    with db:
        db.execute("""INSERT INTO notes(account,title,content,source,created,modified)
            VALUES(?,?,?,?,?,?) ON CONFLICT(account,title,content) DO NOTHING""",
            (account,title,content,source,config.now().isoformat(),config.now().isoformat()))

def deadline(db, account, item):
    with db:
        db.execute("""INSERT INTO deadlines(account,title,description,category,due,time,source,evidence)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",(account,*(item.get(k) for k in
            ("title","description","category","due","time","source","evidence"))))

def clear(db, account):
    with db:
        for table in ("notes","deadlines","emails","sync_state","ai_permissions"):
            db.execute(f"DELETE FROM {table} WHERE account=?", (account,))

