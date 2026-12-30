from contextlib import nullcontext
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from google import genai
from streamlit.testing.v1 import AppTest

from mailbot import ai, config, db, deadlines, demo, search, sync
from mailbot.dates import received_range
from mailbot.presentation import stamp


def test_dates_and_settings_errors():
    assert stamp("2026-12-28T14:19:36+00:00") == "28 Dec 2026, 7:49 PM"
    assert received_range("from the past 15 days",date(2026,12,28))[0] == date(2026,12,14)
    for code,word in [(403,"key"),(404,"model"),(429,"quota")]:
        assert word in ai.error_message(SimpleNamespace(code=code))


def test_interrupted_preparation_resumes(tmp_path,monkeypatch):
    con = db.connect(tmp_path/"resume.db")
    demo.seed(con,"demo")
    monkeypatch.setattr(config,"BATCH",2)
    batch = [np.ones(3,dtype=np.float32)]*2
    encoder = Mock()
    encoder.embed.side_effect = [batch,RuntimeError("Interrupted")]
    with pytest.raises(RuntimeError):
        search.index(con,"demo",encoder)
    assert con.execute("SELECT count(embedding) FROM email_chunks").fetchone()[0]==2
    encoder.embed.side_effect = lambda texts,**kw: [batch[0]]*len(texts)
    assert search.index(con,"demo",encoder)==5
    assert search.index(con,"demo",encoder)==0
    con.close()


def test_extension_and_account_scoping(tmp_path):
    con = db.connect(tmp_path/"data.db")
    item = dict(title="Lab submission",due="2026-12-28",time=None,description="Lab one",
                category="Course",source=None,evidence="Submit by December 28.")
    for account in ("one","two"):
        db.deadline(con,account,item)
    revised = dict(item,due="2027-01-08")
    old = deadlines.matches(con,"one",revised)[0]
    deadlines.approve(con,"one",revised,replace=old["id"])
    deadlines.approve(con,"one",revised)
    assert [tuple(r) for r in con.execute("SELECT account,due FROM deadlines ORDER BY account")] == [
        ("one","2027-01-08"),("two","2026-12-28")]
    con.close()


def test_sync_chat_approval_and_deadline_dashboard(tmp_path,monkeypatch):
    connect = db.connect
    monkeypatch.setattr(db,"connect",lambda:connect(tmp_path/"inbox.db"))
    monkeypatch.setenv("GEMINI_API_KEY","synthetic")
    today = config.now().date()
    due = today+timedelta(days=2)
    evidence = f"Submit the report by {due}."
    mail = dict(message_id="academic",subject="Lab report",sender="Course office",
                address="office@example.invalid",recipients="",body=evidence,
                attachments=[],date=today.isoformat()+"T09:00:00+05:30")
    server = Mock()
    server.uid.return_value = ("OK",[b"1"])
    server.response.return_value = ("UIDVALIDITY",[b"1"])
    monkeypatch.setattr(sync,"inbox",lambda *args:nullcontext(server))
    fetch = Mock(return_value=[(1,mail)])
    monkeypatch.setattr(sync,"fetch_batch",fetch)
    encoder = Mock()
    encoder.embed.side_effect = lambda texts,**kw: iter([np.ones(3,dtype=np.float32) for _ in texts])
    monkeypatch.setattr(search,"model",lambda:encoder)
    session = Mock()
    monkeypatch.setattr(genai,"Client",lambda **kw:nullcontext(session))
    def action(name,args):
        return SimpleNamespace(function_calls=[SimpleNamespace(name=name,args=args)],
                               candidates=[SimpleNamespace(content=ai.types.Content(role="model"))])
    plain = SimpleNamespace(function_calls=[],text="Binary search halves the search interval.")
    session.models.generate_content.side_effect = [
        plain,action("search_emails",{"query":"lab","sender":"Course office"}),plain,
        action("create_note",{"title":"Lab","content":evidence}),plain]
    def generate(_,prompt,schema):
        if schema is ai.Answer:
            return ai.Answer(answer=evidence,sources=[1])
        return ai.Extraction(items=[ai.Candidate(title="Lab report",category="Course",description=evidence,
            due=due,evidence=evidence,ambiguous=False)])
    monkeypatch.setattr(ai,"generate",generate)
    app = AppTest.from_file("../app.py",default_timeout=45).run()
    def press(label):
        next(b for b in app.button if b.label==label).click().run()
        assert not app.exception and not app.error
    def page(name):
        next(r for r in app.radio if r.label=="Section").set_value(name).run()
    def ask(q):
        app.chat_input[0].set_value(q).run()
        assert not app.exception and not app.error
    app.text_input[0].set_value("student")
    app.text_input[1].set_value("synthetic")
    press("Connect")
    con = app.session_state["db"]
    assert con.execute("SELECT count(embedding) FROM email_chunks").fetchone()[0]==1
    press("Sync Mail")
    fetch.assert_called_once()
    page("AI Chat")
    ask("Hi bro")
    ask("Find my emails")
    session.models.generate_content.assert_not_called()
    page("Settings")
    press("Enable AI features")
    page("AI Chat")
    ask("Explain binary search")
    assert not app.expander
    ask("Find lab emails from the course office")
    assert any("Lab report" in e.label for e in app.expander)
    ask("Save those details in my notes")
    assert "Lab report" in str(session.models.generate_content.call_args_list[-1]) or evidence in str(session.models.generate_content.call_args_list[-1])
    assert con.execute("SELECT count(*) FROM notes").fetchone()[0]==0
    press("Approve note")
    assert con.execute("SELECT count(*) FROM notes").fetchone()[0]==1
    page("Deadlines")
    press("Find deadlines in my emails")
    press("Approve deadline")
    assert any("Lab report" in e.label for e in app.expander)
    assert con.execute("SELECT due FROM deadlines").fetchone()[0]==str(due)
