"""Benchmark MailBot against an isolated synthetic database; no mailbox credentials are read."""
import argparse
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from statistics import mean
from unittest.mock import Mock, patch
from mailbot import db, demo, search, sync

LABELS = [
 ("ELL203", {1}), ("binary tree assignment", {2}), ("OCS recruitment internship", {3}),
 ("when is my signals exam", {4}), ("opportunities to work on sensors", {5}),
 ("sign up for the robotics workshop", {6}), ("hostel water outage", {7}),
 ("where can I apply for summer work", {3,5})]


def evaluate(keyword_only=False):
    with TemporaryDirectory() as folder:
        path = Path(folder)/"benchmark.db"
        con = db.connect(path)
        try:
            start = perf_counter()
            demo.seed(con,"demo",date(2026,12,1))
            elapsed = perf_counter()-start
            duplicate_start = con.total_changes
            demo.seed(con,"demo",date(2026,12,1))
            print(f"Ingestion {7/elapsed:.1f} emails/s; duplicate replay writes {con.total_changes-duplicate_start}")
            enc = None
            if not keyword_only:
                enc = search.model()
                start = perf_counter()
                n = search.index(con,"demo",enc)
                print(f"Embedded {n} chunks in {perf_counter()-start:.3f} s")
            for mode in (["keyword"] if keyword_only else ["keyword","semantic","hybrid"]):
                metrics = []
                cache = {}
                for q,relevant in LABELS:
                    start = perf_counter()
                    results = search.search(con,"demo",q,enc,mode,limit=25,cache=cache)
                    ranked = list(dict.fromkeys(r["id"] for r in results))
                    hits = len(set(ranked[:5]) & relevant)
                    rr = next((1/r for r,i in enumerate(ranked,1) if i in relevant),0)
                    metrics.append((hits/len(relevant),hits/5,rr,1000*(perf_counter()-start)))
                print(mode,dict(zip(["Recall@5","Precision@5","MRR","mean_ms"],[round(mean(m),4) for m in zip(*metrics)])))
            print("Database bytes",path.stat().st_size)
            client = Mock()
            client.response.return_value = ("UIDVALIDITY",[b"1"])
            fetched = []
            def batch(client,uids):
                fetched.extend(uids)
                for uid in uids:
                    mail = db.email(con,"demo",uid)
                    yield uid,dict(mail,attachments=[])
            with patch.object(sync,"fetch_batch",batch):
                for label,ids in [("initial",range(1,7)),("incremental",range(1,8)),("replay",range(1,8))]:
                    fetched.clear()
                    client.uid.return_value = ("OK",[" ".join(map(str,ids)).encode()])
                    sync.sync(con,"benchmark-imap",client,date(2026,11,1),date(2026,12,1))
                    print(f"Simulated IMAP {label}: {len(fetched)} payloads fetched for {len(ids)} matching UIDs")
        finally:
            con.close()

if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--keyword-only",action="store_true")
    evaluate(parser.parse_args().keyword_only)

