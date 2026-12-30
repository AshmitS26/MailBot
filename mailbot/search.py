import re
import numpy as np
from . import config


def model():
    from fastembed import TextEmbedding
    try:
        return TextEmbedding(model_name=config.MODEL,cache_dir="data/models",local_files_only=True)
    except (ValueError,FileNotFoundError,OSError):
        pass
    return TextEmbedding(model_name=config.MODEL,cache_dir="data/models")


def index(db, account, encoder, progress=lambda *args:None):
    where = """ FROM email_chunks c JOIN emails e ON e.id=c.email_id
        WHERE e.account=? AND (c.model IS NOT ? OR c.embedding IS NULL)"""
    total = db.execute("SELECT count(*)"+where,(account,config.MODEL)).fetchone()[0]
    count = 0
    while rows := db.execute("SELECT c.id,c.text"+where+" LIMIT ?",(account,config.MODEL,config.BATCH)).fetchall():
        vectors = encoder.embed([r["text"] for r in rows],batch_size=config.BATCH)
        with db:
            for row,vec in zip(rows,vectors,strict=True):
                vec = np.asarray(vec,dtype=np.float32)
                db.execute("UPDATE email_chunks SET embedding=?,dim=?,model=? WHERE id=?",
                           (vec.tobytes(),vec.size,config.MODEL,row["id"]))
        count += len(rows)
        progress(count,total)
    return count


def rrf(lists):
    scores = {}
    for ranking in lists:
        for rank,doc in enumerate(ranking,1):
            scores[doc] = scores.get(doc,0)+1/(config.RRF+rank)
    return sorted(scores,key=scores.get,reverse=True)


def search(db,account,query,encoder=None,mode="hybrid",sender="",start="",end="",limit=config.TOP,cache=None):
    join = " FROM email_chunks c JOIN emails e ON e.id=c.email_id "
    where = " WHERE e.account=?"
    params = [account]
    for value,condition in [(sender,"instr(lower(e.sender||' '||e.address),lower(?))>0"),
                            (start,"e.date>=?"),(end and str(end)+"T99","e.date<=?")]:
        if value:
            where += " AND "+condition
            params.append(str(value))
    words = re.findall(r"[^\W_]+",query)[:64]
    lists = []
    if words and mode!="semantic":
        sql = "SELECT c.id"+join+" JOIN chunks_fts ON chunks_fts.rowid=c.id"+where
        sql += " AND chunks_fts MATCH ? ORDER BY bm25(chunks_fts),c.id LIMIT ?"
        lists.append([r[0] for r in db.execute(sql,(*params," OR ".join(f'"{w}"' for w in words),config.POOL))])
    if encoder is not None and mode!="keyword":
        sql = join+where+" AND c.model=?"
        args = (*params,config.MODEL)
        version = db.execute("PRAGMA data_version").fetchone()[0]
        key = (args,version,db.total_changes)
        if cache is None or key not in cache:
            rows = db.execute("SELECT c.id,c.embedding"+sql,args).fetchall()
            ids = np.array([r[0] for r in rows])
            matrix = np.stack([np.frombuffer(r[1],np.float32) for r in rows]) if rows else np.empty((0,0))
            if rows:
                matrix /= np.maximum(np.linalg.norm(matrix,axis=1,keepdims=True),1e-12)
            if cache is not None:
                cache.clear()
                cache[key] = ids,matrix
        else:
            ids,matrix = cache[key]
        if ids.size:
            vector = next(iter(encoder.embed([query])))
            scores = matrix @ vector / max(np.linalg.norm(vector),1e-12)
            lists.append(ids[np.argsort(-scores,kind="stable")[:config.POOL]].tolist())
    result = []
    for chunk in rrf(lists)[:limit]:
        result.append(dict(db.execute("SELECT e.id,e.subject,e.sender,e.address,e.date,c.text"+join+
                                      " WHERE c.id=? AND e.account=?",(chunk,account)).fetchone()))
    return result

