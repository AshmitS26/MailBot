import re
from . import ai
from .db import deadline

ACTION = re.compile(r"\b(deadlines?|due|apply|applications?|submit|submission|register|registration|extend\w*|extension|last date|scholarship|exam\w*)\b", re.I)


def candidates(db, account, start, end, limit=12):
    rows = db.execute("""SELECT id,subject,body FROM emails WHERE account=? AND
        substr(date,1,10) BETWEEN ? AND ? ORDER BY date DESC,id DESC""",(account,str(start),str(end)))
    ranked = []
    for row in rows:
        score = 3*len(ACTION.findall(row["subject"])) + min(5,len(ACTION.findall(row["body"])))
        if score:
            ranked.append((score,row["id"]))
    ranked.sort(key=lambda pair:-pair[0])
    return [source for _,source in ranked[:limit]],len(ranked)


def matches(db, account, item):
    return db.execute("""SELECT id,title,due,time,source FROM deadlines WHERE account=?
        AND lower(trim(title))=lower(trim(?)) ORDER BY due DESC""",(account,item["title"])).fetchall()


def already_saved(db, account, item):
    return any(r["due"]==item["due"] and r["time"]==item.get("time") for r in matches(db,account,item))


def approve(db,account,item,replace=None):
    if item.get("ambiguous") or not item.get("due"):
        raise ValueError("Confirm the due date first.")
    if already_saved(db,account,item):
        return
    if replace is None:
        deadline(db,account,item)
    else:
        with db:
            db.execute("""UPDATE deadlines SET title=:title,description=:description,category=:category,
                due=:due,time=:time,source=:source,evidence=:evidence WHERE account=:account AND id=:id""",
                dict(item,account=account,id=replace))


def discover(db,account,ids,client,progress):
    pending = []
    failed = saved = 0
    error = ""
    for i,source in enumerate(ids,1):
        try:
            for item in ai.cached(db,account,source,"deadlines",client):
                if already_saved(db,account,item):
                    saved += 1
                elif item not in pending:
                    pending.append(item)
        except Exception as exc:
            failed += 1
            error = ai.error_message(exc)
            if getattr(exc,"code",None) in (400,401,403,404,429):
                return pending,i,failed,saved,error
        progress(i,len(ids))
    return pending,len(ids),failed,saved,error

