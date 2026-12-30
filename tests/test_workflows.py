from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
from mailbot import ai, db, demo


def test_relative_dates():
    item = ai.Candidate(title="Apply",description="",category="Form",due=date(2027,1,12),
                        ambiguous=False,evidence="Apply tomorrow.")
    assert ai.review_date(item,"2026-12-31T18:00:00+05:30")["due"]=="2027-01-01"
    assert ai.review_date(item.model_copy(update={"evidence":"Submit by 01/02"}),"")["ambiguous"]


def test_multi_step_extraction(tmp_path,monkeypatch):
    con = db.connect(tmp_path/"test.db")
    demo.seed(con,"demo",date(2026,12,1))
    client = Mock()
    sequence = iter([("search_emails",{"query":"OCS"}),("get_email",{"source":3}),
                     ("extract_deadlines",{"source":3}),("list_deadlines",{}),
                     ("create_deadline",{"source":3,"candidate":0}),None])
    def call(**kwargs):
        step = next(sequence)
        return SimpleNamespace(function_calls=[SimpleNamespace(name=step[0],args=step[1])] if step else [],
                               candidates=[SimpleNamespace(content=ai.types.Content(role="model"))])
    client.models.generate_content.side_effect = call
    def generate(client,prompt,schema):
        if schema==ai.Extraction:
            item = ai.Candidate(title="Apply",description="Summer internship",category="Internship",
                due=date(2026,12,4),time=None,ambiguous=False,evidence="Apply before 2026-12-04 at 17:00.")
            return ai.Extraction(items=[item])
        return ai.Answer(answer="The application deadline is December 4.",sources=[3])
    monkeypatch.setattr(ai,"generate",generate)
    reply,pending = ai.agent(con,"demo","Find and save the internship deadline",[],client,None)
    assert reply.sources==[3] and len(pending)==1
    assert not con.execute("SELECT * FROM deadlines").fetchall()
    for _ in range(2):
        db.deadline(con,"demo",pending[0][1])
    assert con.execute("SELECT count(*) FROM deadlines").fetchone()[0]==1
    con.close()

