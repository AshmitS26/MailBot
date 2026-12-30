from datetime import date, timedelta
from email.message import EmailMessage
from types import SimpleNamespace
from unittest.mock import Mock
import imaplib
import numpy as np
import pytest
from pydantic import ValidationError
from mailbot import ai, db, demo, search, sync


@pytest.fixture
def con(tmp_path):
    conn = db.connect(tmp_path/"test.db")
    demo.seed(conn,"a",date(2026,12,1))
    yield conn
    conn.close()


def test_parse_multipart():
    msg = EmailMessage()
    msg["Subject"] = "Café – course"
    msg["From"] = "Tutor <t@example.invalid>"
    msg["Date"] = "Tue, 01 Dec 2026 08:00:00 +0000"
    msg.set_content("café",charset="iso-8859-1")
    msg.add_alternative("<p>HTML</p>",subtype="html")
    msg.add_attachment(b"ignored",maintype="application",subtype="pdf",filename="sheet.pdf")
    mail = sync.parse(msg.as_bytes())
    assert mail["subject"]=="Café – course" and mail["body"].strip()=="café"
    assert mail["attachments"]==["sheet.pdf"] and "13:30" in mail["date"]
    assert sync.parse(b"Content-Type: text/html\r\n\r\n<p>One</p><p>Two</p>")["body"]=="One\nTwo"


def test_sections_skip_binary():
    tree = sync.structure(b'(("TEXT" "HTML" ("CHARSET" "utf-8") NIL NIL "8BIT" 10 1)("APPLICATION" "PDF" ("NAME" "x.pdf") NIL NIL "BASE64" 100 NIL ("ATTACHMENT" ("FILENAME" "x.pdf"))) "MIXED")')
    assert sync.parts(tree)==([("html","1","utf-8","8BIT")],["x.pdf"])


def test_sync_retries_and_backfills(con,monkeypatch):
    client = Mock()
    client.response.return_value = (None,[b"1"])
    client.uid.return_value = ("OK",[b"10 11"])
    mail = db.email(con,"a",1)
    mail["attachments"] = []
    seen = []
    def batch(_,uids):
        seen.append(uids)
        for uid in uids:
            if len(seen)==1 and uid==11:
                raise OSError()
            yield uid,mail
    monkeypatch.setattr(sync,"fetch_batch",batch)
    today = date.today()
    def run(days=0):
        return sync.sync(con,"other",client,today-timedelta(days=days),today)
    with pytest.raises(OSError):
        run()
    assert run()==(1,0) and seen[-1]==[11]
    assert run()==(0,0)
    client.uid.return_value = ("OK",[b"9 10 11"])
    assert run(30)==(1,0) and seen[-1]==[9]
    client.response.return_value = (None,[b"2"])
    assert run(30)==(3,0)


@pytest.mark.parametrize("error",[TimeoutError,imaplib.IMAP4.error])
def test_login_closes(monkeypatch,error):
    conn = Mock()
    conn.login.side_effect = error()
    monkeypatch.setattr(imaplib,"IMAP4_SSL",lambda *a,**kw:conn)
    with pytest.raises(error),sync.inbox("user","password"):
        pass
    conn.logout.assert_called_once()


def test_storage(con):
    import sqlite3
    db.note(con,"a","Title","Text",1)
    db.note(con,"a","Title","Text",1)
    with pytest.raises(sqlite3.IntegrityError):
        db.note(con,"b","Other","Text",1)
    item = dict(title="Apply",due="2026-12-02",source=1)
    for _ in range(2):
        db.deadline(con,"a",item)
    assert con.execute("SELECT count(*) FROM deadlines").fetchone()[0]==1
    with pytest.raises(ValueError):
        db.email(con,"b",1)
    db.clear(con,"b")
    assert con.execute("SELECT count(*) FROM notes").fetchone()[0]==1
    db.clear(con,"a")
    assert not con.execute("SELECT * FROM chunks_fts").fetchall()


class Encoder:
    def embed(self,texts,**kw):
        for text in texts:
            yield np.array([float("internship" in text.lower()),1],dtype=np.float32)


def test_retrieval(con):
    enc = Encoder()
    assert search.index(con,"a",enc)>0 and search.index(con,"a",enc)==0
    for mode in ("hybrid","semantic","keyword"):
        rows = search.search(con,"a",'internship " OR :!',enc,mode,sender="Careers",start="2026-11-01")
        assert rows[0]["id"]==3
        assert not search.search(con,"b","internship",enc,mode)
    assert search.rrf([[1,2],[2,3]])[0]==2
    assert len(list(db.chunks("Title","word "*100)))>1


def test_deadline_review_and_cache(con,monkeypatch):
    with pytest.raises(ValidationError):
        ai.Candidate(title="Apply",description="",category="Form",due="someday",ambiguous=False,evidence="on Friday")
    item = ai.Candidate(title="Apply",description="",category="Form",due=None,ambiguous=True,evidence="Apply before")
    fake = Mock(return_value=ai.Extraction(items=[item,item.model_copy(update={"evidence":"not in original"})]))
    monkeypatch.setattr(ai,"generate",fake)
    for _ in range(2):
        result = ai.cached(con,"a",3,"deadlines",None)
        assert len(result)==1 and result[0]["ambiguous"]
    fake.assert_called_once()


def test_agent_proposals_and_limit(con,monkeypatch):
    calls = [("invalid",{}),("create_note",{"bad":1}),("create_note",{"title":"t","content":"c"}),
             ("create_note",{"title":"t","content":"c"})]
    def respond(**kw):
        n,args = calls.pop(0)
        return SimpleNamespace(function_calls=[SimpleNamespace(name=n,args=args)],
                               candidates=[SimpleNamespace(content=ai.types.Content(role="model"))])
    client = SimpleNamespace(models=SimpleNamespace(generate_content=respond))
    monkeypatch.setattr(ai.config,"CALLS",4)
    reply,pending = ai.agent(con,"a","save a note",[],client,None)
    assert "limit" in reply.answer and len(pending)==1
    assert not con.execute("SELECT * FROM notes").fetchall()

