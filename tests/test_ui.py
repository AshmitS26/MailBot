from streamlit.testing.v1 import AppTest
import numpy as np
import os


def test_demo_workflow(tmp_path,monkeypatch):
    from mailbot import db,search
    class Encoder:
        def embed(self,texts,**kwargs):
            return (np.ones(3,dtype=np.float32) for _ in texts)
    if os.getenv("MAILBOT_TEST_MODEL")!="1":
        monkeypatch.setattr(search,"model",Encoder)
    original = db.connect
    monkeypatch.setattr(db,"connect",lambda:original(tmp_path/"demo.db"))
    monkeypatch.delenv("GEMINI_API_KEY",raising=False)
    app = AppTest.from_file("../app.py",default_timeout=45).run()
    assert app.title[0].value=="MailBot"
    def button(label):
        next(b for b in app.button if b.label==label).click().run()
        assert not app.exception and not app.error
    def page(label):
        next(r for r in app.radio if r.label=="Section").set_value(label).run()
        assert not app.exception and not app.error
    button("Open synthetic demo")
    assert app.metric[0].value=="7"
    assert app.session_state["db"].execute("SELECT count(embedding) FROM email_chunks").fetchone()[0]==7
    page("Emails")
    button("ELL203 machines tutorial")
    button("Save email as note")
    page("Notes")
    assert any("machines" in e.label for e in app.expander)
    page("Deadlines")
    app.text_input[0].set_value("Submit report")
    button("Save deadline")
    assert any("Submit report" in e.label for e in app.expander)
    page("AI Chat")
    assert not app.selectbox and not app.date_input
    app.chat_input[0].set_value("hi bro").run()
    assert any("Hello!" in m.value for m in app.markdown)
    app.chat_input[0].set_value("OCS internship").run()
    assert not app.expander
    button("Save answer as note")
    page("Settings")
    button("Enable AI features")
    assert any(b.label=="Revoke AI permission" for b in app.button)
    button("Revoke AI permission")
    button("Disconnect")
    assert any(b.label=="Connect" for b in app.button)

