import imaplib
import re
import ssl
from contextlib import contextmanager
from datetime import timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime

from bs4 import BeautifulSoup
from . import config, db as storage


@contextmanager
def inbox(user, password):
    client = imaplib.IMAP4_SSL(config.HOST, config.PORT, ssl_context=ssl.create_default_context(), timeout=30)
    try:
        client.login(user, password)
        if client.select("INBOX", readonly=True)[0] != "OK":
            raise ValueError("INBOX could not be opened")
        yield client
    finally:
        try:
            client.logout()
        except (OSError, imaplib.IMAP4.error):
            pass


def parse(raw, fallback=None):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    part = msg.get_body(preferencelist=("plain", "html"))
    body = ""
    if part:
        body = (part.get_payload(decode=True) or b"")
        try:
            body = body.decode(part.get_content_charset() or "utf-8", errors="replace")
        except LookupError:
            body = body.decode(errors="replace")
        if part.get_content_type() == "text/html":
            body = BeautifulSoup(body, "html.parser").get_text("\n", strip=True)
    try:
        date = parsedate_to_datetime(str(msg["Date"]))
    except (ValueError, TypeError, OverflowError):
        date = fallback
    sender, address = parseaddr(str(msg.get("From", "")))
    return dict(message_id=str(msg.get("Message-ID", "")), subject=str(msg.get("Subject", "(untitled)")),
                sender=sender, address=address, recipients=", ".join(str(msg[k]) for k in ("To","Cc") if msg[k]),
                date=(date.replace(tzinfo=date.tzinfo or timezone.utc).astimezone(config.IST).isoformat() if date else ""),
                body=body, attachments=[p.get_filename() for p in msg.walk() if p.get_filename()])


def structure(raw):
    tokens = re.findall(rb'"(?:\\.|[^"\\])*"|[()]|[^\s()]+', raw)
    stack = []
    for token in tokens:
        if token == b"(":
            stack.append([])
        elif token == b")":
            item = stack.pop()
            if not stack:
                return item
            stack[-1].append(item)
        else:
            value = token.decode(errors="replace")
            stack[-1].append(re.sub(r'\\(.)', r'\1', value[1:-1]) if value.startswith('"') else value)
    raise ValueError("Incomplete MIME structure")


def parts(node, section="", names=None):
    names = [] if names is None else names
    candidates = []
    multipart = isinstance(node[0], list)
    extensions = node[next((i for i,v in enumerate(node) if not isinstance(v,list)),0)+1:] if multipart else node[7:]
    disposition = next((v for v in extensions if isinstance(v,list) and v and
                        str(v[0]).lower() in ("attachment","inline")), [])
    params = [] if multipart or not isinstance(node[2],list) else node[2]
    if disposition and len(disposition)>1 and isinstance(disposition[1],list):
        params = params+disposition[1]
    attrs = {k.lower():v for k,v in zip(params[::2],params[1::2])}
    name = attrs.get("filename") or attrs.get("name")
    if name:
        names.append(name)
    if name or (disposition and disposition[0].lower()=="attachment"):
        return [], names
    if multipart:
        for i, child in enumerate(node,1):
            if not isinstance(child,list):
                break
            candidates.extend(parts(child, f"{section}.{i}" if section else str(i), names)[0])
    elif node[0].lower()=="text" and node[1].lower() in ("plain","html"):
        candidates.append((node[1].lower(),section or "1",attrs.get("charset","utf-8"),node[5]))
    return candidates,names


def checked(client, command, *args):
    status, data = client.uid(command,*args)
    if status != "OK":
        raise ValueError(f"IMAP {command} failed")
    return data


def fetch_batch(client, uids):
    items = checked(client,"FETCH",",".join(map(str,uids)),"(UID INTERNALDATE BODYSTRUCTURE)")
    for row in items:
        if not isinstance(row,bytes) or b"BODYSTRUCTURE (" not in row:
            continue
        uid = int(re.search(rb"\bUID (\d+)",row)[1])
        try:
            tree = structure(row.split(b"BODYSTRUCTURE ",1)[1])
            choices,names = parts(tree)
            choice = min(choices,key=lambda x:x[0]!="plain") if choices else None
            fields = "BODY.PEEK[HEADER]" + (f" BODY.PEEK[{choice[1]}]" if choice else "")
            literals = checked(client,"FETCH",str(uid),f"(UID {fields})")
            payload = {re.search(rb"BODY\[([^]]*)\]",head)[1].decode():data
                       for entry in literals if isinstance(entry,tuple) for head,data in [entry]}
            stamp = re.search(rb'INTERNALDATE "([^"]+)"',row)
            mail = parse(payload["HEADER"],parsedate_to_datetime(stamp[1].decode().replace("-"," ",2)) if stamp else None)
            if choice:
                subtype,sec,charset,encoding = choice
                part = EmailMessage()
                part["Content-Type"] = f'text/{subtype}'
                part.set_param("charset",charset)
                part["Content-Transfer-Encoding"] = encoding
                part.set_payload(payload[sec])
                mail["body"] = parse(part.as_bytes())["body"]
            mail["attachments"] = names
            yield uid,mail
        except (ValueError, IndexError, TypeError, KeyError, UnicodeError):
            continue


def sync(db, account, client, start, end, progress=lambda *args:None):
    if end < start:
        raise ValueError("End date precedes start date")
    validity = client.response("UIDVALIDITY")[1][0]
    if not validity or not validity.isdigit():
        raise ValueError("Missing UIDVALIDITY")
    validity = validity.decode()
    dates = [d.strftime("%d-%b-%Y") for d in (start,end+timedelta(days=1))]
    ids = set(map(int,checked(client,"SEARCH",None,"SINCE",dates[0],"BEFORE",dates[1])[0].split()))
    known = {r[0] for r in db.execute("SELECT uid FROM emails WHERE account=? AND validity=?",(account,validity))}
    pending = sorted(ids-known)
    fetched = 0
    for i in range(0,len(pending),32):
        for uid,mail in fetch_batch(client,pending[i:i+32]):
            fetched += storage.store(db,account,validity,uid,mail)
        progress(min(i+32,len(pending)),len(pending))
    with db:
        db.execute("INSERT OR REPLACE INTO sync_state VALUES(?,?)",(account,config.now().isoformat()))
    return fetched,len(pending)-fetched

