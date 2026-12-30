from datetime import date
from unittest.mock import Mock
from mailbot import ai, sync
from mailbot.dates import received_range


def test_fetch_only_selected_text():
    client = Mock()
    client.uid.side_effect = [
        ("OK",[b'1 (UID 31 INTERNALDATE "01-Dec-2026 08:00:00 +0000" BODYSTRUCTURE (("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "BASE64" 4 1)("APPLICATION" "PDF" ("NAME" "sheet.pdf") NIL NIL "BASE64" 2000) "MIXED"))']),
        ("OK",[(b"1 (UID 31 BODY[HEADER] {20}",b"Subject: Lecture\r\n\r\n"),
               (b" BODY[1] {4}",b"SGk="),b")"])]
    [(uid,mail)] = list(sync.fetch_batch(client,[31]))
    assert uid==31 and mail["body"].strip()=="Hi" and mail["attachments"]==["sheet.pdf"]
    assert "BODY.PEEK[2]" not in str(client.uid.call_args_list)
    assert mail["date"].startswith("2026-12-01T13:30")


def test_factual_source_validation(monkeypatch):
    monkeypatch.setattr(ai,"generate",lambda *a:ai.Answer(answer="Unsupported",sources=[200]))
    answer = ai.grounded(None,"What happened?",[],[{"id":7,"text":"Delivered"}])
    assert not answer.sources and "verified" in answer.answer


def test_receipt_dates():
    day = date(2026,12,28)
    assert received_range("summarize December",day)==(date(2026,12,1),date(2026,12,31))
    assert received_range("assignments due this week",day)==("","")
    assert received_range("received last month",day)[1]==date(2026,11,30)

