import json
import os
import sqlite3
from datetime import date, time, timedelta
from uuid import uuid4
from hashlib import sha256

import streamlit as st
from google import genai
from mailbot import ai, config, db as store, deadlines as discovery, demo, search, sync
from mailbot.dates import received_range
from mailbot.presentation import PERIODS, due_info, period_dates, stamp

st.set_page_config(page_title="MailBot",page_icon="✉",layout="wide")
st.html("""<style>
[data-testid="stSidebar"] [role="radiogroup"] {gap:.25rem}
[data-testid="stSidebar"] [role="radiogroup"] label {
    padding:.45rem .65rem; border-radius:.55rem; width:100%; margin:0;
}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {
    background:rgba(70,118,196,.16); font-weight:600;
}
[data-testid="stSidebar"] [role="radiogroup"] label:focus-within {
    outline:2px solid #4676c4;
}
</style>""")
s = st.session_state
today = config.now().date()
encoder = st.cache_resource(search.model)
PAGES = {"Dashboard":"space_dashboard","AI Chat":"chat","Emails":"mail","Deadlines":"event","Notes":"description","Settings":"settings"}


def go(page):
    s.destination = page
    st.rerun()


def reset():
    if "db" in s:
        s.db.close()
    s.clear()
    st.rerun()


def permitted():
    row = db.execute("SELECT enabled FROM ai_permissions WHERE account=?",(a,)).fetchone()
    return bool(row and row[0])


def gate():
    if not os.getenv("GEMINI_API_KEY"):
        return "Add your Gemini API key in Settings to use AI."
    if not permitted():
        return "Enable AI features in Settings to use Gemini with this account."
    return ""


def client():
    if reason := gate():
        raise PermissionError(reason)
    return genai.Client(api_key=os.environ["GEMINI_API_KEY"])


def ai_hint():
    st.info(gate())
    if st.button("Open Settings",key="ai_settings"):
        go("Settings")


def sync_mail(download=True):
    missed = 0
    if download and "credentials" in s:
        try:
            with st.spinner("Connecting to your inbox…"), sync.inbox(*s.credentials) as conn:
                bar = st.progress(0,text="Downloading new emails…")
                start,end = s.get("sync_dates",period_dates(PERIODS[0],today))
                _,missed = sync.sync(db,a,conn,start,end,lambda i,n:bar.progress(min(i/n,1),text=f"Organizing your emails… {i} of {n}"))
                bar.empty()
        except Exception:
            s.sync_error = True
            st.error("Mail sync was interrupted. Check your connection or reconnect in Settings. Downloaded emails are saved.")
            return
    s.sync_error = False
    try:
        if pending_chunks():
            bar = st.progress(0,text="Preparing your emails for AI search…")
            search.index(db,a,encoder(),lambda i,n:bar.progress(min(i/n,1),text=f"Preparing your emails for AI search… {int(i/n*100)}%"))
            bar.empty()
        s.prepare_error = False
        if missed:
            s.sync_error = True
            st.warning(f"{missed} messages could not be read. Retry sync in Settings.")
        else:
            st.success("Your inbox is ready.")
    except Exception:
        s.prepare_error = True
        st.warning("Email preparation paused. Your emails and completed work are saved. Retry in Settings.")


def pending_chunks():
    return db.execute("""SELECT 1 FROM email_chunks c JOIN emails e ON e.id=c.email_id
        WHERE account=? AND (model IS NOT ? OR embedding IS NULL) LIMIT 1""",(a,config.MODEL)).fetchone()


def period_picker(key,options):
    period = st.selectbox("Synchronization period" if key=="sync" else "Look for emails from",options,key=key+"_period")
    if period=="Custom dates":
        return st.date_input("Custom dates",s.get("sync_dates",period_dates(PERIODS[0],today)),key=key+"_dates_input")
    return period_dates(period,today)


def account_login():
    st.title("MailBot")
    st.subheader("Connect your inbox")
    st.write("Find announcements, keep track of deadlines, and ask questions about your IIT Delhi email.")
    span = period_picker("login",PERIODS)
    with st.form("login",clear_on_submit=True):
        user = st.text_input("IIT Delhi webmail username").strip()
        password = st.text_input("Password",type="password")
        if st.form_submit_button("Connect",type="primary",disabled=len(span)!=2):
            try:
                with st.spinner("Connecting to your inbox…"), sync.inbox(user,password):
                    s.account = f"imap:{config.HOST}:{user}"
                    s.credentials = user,password
                    s.sync_dates = span
                    s.initial_period = s.login_period
            except Exception:
                st.error("Could not open your inbox. Check your credentials and network connection.")
            else:
                st.rerun()
    if st.button("Open synthetic demo"):
        s.account = "demo:"+uuid4().hex
        st.rerun()


def mail_body(mail):
    st.caption(f"{mail['sender'] or mail['address']} · {stamp(mail['date'])}")
    st.text(mail["body"] or "This email has no readable text.")
    if names := json.loads(mail["attachments"]):
        st.caption("Attachments · "+", ".join(names))


def reference(source):
    mail = store.email(db,a,source)
    with st.expander(f"{mail['subject']} · {mail['sender'] or mail['address']} · {stamp(mail['date'])}"):
        st.text(mail["body"])


def all_deadlines():
    return db.execute("SELECT * FROM deadlines WHERE account=? ORDER BY due,time",(a,)).fetchall()


def dashboard():
    st.title("Dashboard")
    st.write(f"Welcome back · {account_label}")
    rows = all_deadlines()
    upcoming = [r for r in rows if due_info(r)[0] in ("Due soon","Upcoming")]
    metrics = [("Total emails",count("emails")),("Upcoming deadlines",len(upcoming)),
               ("Overdue deadlines",sum(due_info(r)[0]=="Overdue" for r in rows)),("Saved notes",count("notes"))]
    for col,(title,value) in zip(st.columns(4),metrics):
        col.metric(title,value,border=True)
    with st.container(horizontal=True):
        for label,page in [("Ask MailBot","AI Chat"),("Find deadlines","Deadlines"),("Summarize recent emails","AI Chat"),("Create a note","Notes")]:
            if st.button(label):
                if label.startswith("Summarize"):
                    s.prompt = "Summarize recent emails from the last 7 days."
                if page=="Notes":
                    s.open_note = True
                go(page)
        if st.button("Sync inbox"):
            sync_mail()
    left,right = st.columns(2)
    with left:
        st.subheader("Upcoming deadlines")
        if not upcoming:
            st.caption("No upcoming deadlines. Find one in your emails or add it manually.")
        for r in upcoming[:5]:
            st.write(r["title"])
            st.caption(f"{stamp(r['due'])} · {due_info(r)[1]}")
        if st.button("View all deadlines"):
            go("Deadlines")
    with right:
        st.subheader("Recent emails")
        recent = db.execute("SELECT * FROM emails WHERE account=? ORDER BY date DESC LIMIT 5",(a,)).fetchall()
        if not recent:
            st.caption("Sync your inbox to see recent messages.")
        for mail in recent:
            if st.button(mail["subject"],key=f"recent{mail['id']}",icon=":material/mail:"):
                s.selected = mail["id"]
                go("Emails")
            st.caption(f"{mail['sender'] or mail['address']} · {stamp(mail['date'])}")


def add_proposal(kind,item):
    pending = s.setdefault("proposals",[])
    if (kind,item) not in pending and not (kind=="deadline" and discovery.already_saved(db,a,item)):
        pending.append((kind,item))


def extract(ids,matching=None):
    if gate():
        st.warning(gate())
        return
    if not ids:
        st.info("No likely deadline emails were found in this period.")
        return
    bar = st.progress(0,text="Reading likely deadline emails…")
    with client() as session:
        items,checked,failed,saved,error = discovery.discover(db,a,ids,session,
            lambda i,n:bar.progress(i/n,text=f"Checking email {i} of {n}…"))
    bar.empty()
    for item in items:
        add_proposal("deadline",item)
    st.write(f"Checked {checked} of {matching or len(ids)} candidate emails · {len(items)} suggestions · {saved} already saved.")
    if failed:
        st.warning(f"Analysis incomplete. {failed} checks failed. {error}")
    elif not items:
        st.info("No new supported deadlines were found in the checked emails.")
    if matching and matching>len(ids):
        st.caption("Only the highest-ranked candidates were checked. Narrow the period to explore more.")


def proposals(only=None):
    pending = s.setdefault("proposals",[])
    visible = [(i,k,v) for i,(k,v) in enumerate(pending) if not only or k==only]
    if not visible:
        return
    st.subheader("Review suggestions")
    bulk = []
    for index,kind,item in visible:
        i = sha256(json.dumps([kind,item],sort_keys=True).encode()).hexdigest()[:20]
        with st.container(border=True):
            st.markdown("**"+item["title"]+"**")
            st.write(item.get("content") or item.get("description",""))
            valid = True
            replace = None
            if kind=="deadline":
                st.caption(item.get("category",""))
                st.text(item["evidence"])
                reference(item["source"])
                if item.get("ambiguous") or not item.get("due"):
                    chosen = st.date_input("Confirm the due date",value=None,key=f"choose{i}_{item['source']}")
                    valid = chosen is not None
                    if valid:
                        item = dict(item,due=str(chosen),ambiguous=False)
                else:
                    st.write("Due "+stamp(item["due"]+("T"+item["time"] if item.get("time") else "")))
                saved_rows = all_deadlines()
                related = discovery.matches(db,a,item)
                extension = any(word in (item["evidence"]+" "+store.email(db,a,item["source"])["subject"]).lower()
                                for word in ("extend","extension","postpone","revised","reschedul"))
                if related or (extension and saved_rows):
                    options = related or saved_rows
                    labels = {r["id"]:f"Update {r['title']} · {stamp(r['due'])}" for r in options}
                    choice = st.selectbox("How should this be saved?",[0,*labels],index=None,
                        format_func=lambda v:labels.get(v,"Save as a separate deadline"),key=f"replace{i}")
                    valid = valid and choice is not None
                    replace = choice or None
                elif valid:
                    bulk.append((index,item))
            if st.button("Approve "+kind,key=f"approve{i}",disabled=not valid):
                if kind=="note":
                    store.note(db,a,**item)
                else:
                    discovery.approve(db,a,item,replace)
                pending.pop(index)
                st.rerun()
            if st.button("Dismiss",key=f"dismiss{i}"):
                pending.pop(index)
                st.rerun()
    if len(bulk)>1 and st.button("Approve all ready deadlines"):
        for i,item in reversed(bulk):
            discovery.approve(db,a,item)
            pending.pop(i)
        st.rerun()


def emails():
    st.title("Emails")
    q = st.text_input("Search emails",placeholder="Sender, subject or words in the message")
    dates = st.date_input("Received between",value=(),key="browser_dates")
    where = " FROM emails WHERE account=? AND instr(lower(subject||' '||sender||' '||address||' '||body),lower(?))"
    args = [a,q]
    if len(dates)==2:
        where += " AND substr(date,1,10) BETWEEN ? AND ?"
        args += list(map(str,dates))
    n = db.execute("SELECT count(*)"+where,args).fetchone()[0]
    if not n:
        st.info("No emails match. Try another search or sync your inbox.")
        return
    page = st.number_input("Page",1,max(1,(n+9)//10),1)
    left,right = st.columns([2,3])
    with left:
        st.caption(f"{n} matching emails")
        for r in db.execute("SELECT *"+where+" ORDER BY date DESC,id DESC LIMIT 10 OFFSET ?",(*args,(page-1)*10)):
            if st.button(r["subject"],key=f"open{r['id']}",icon=":material/mail:"):
                s.selected = r["id"]
            st.caption(f"{r['sender'] or r['address']} · {stamp(r['date'])}")
    with right:
        if not s.get("selected"):
            st.info("Choose a message to read it.")
            return
        source = s.selected
        mail = store.email(db,a,source)
        st.subheader(mail["subject"])
        mail_body(mail)
        with st.container(horizontal=True):
            if st.button("Save email as note"):
                store.note(db,a,mail["subject"],mail["body"],source)
                st.success("Note saved.")
            if st.button("Ask MailBot"):
                s.focus = source
                go("AI Chat")
            if st.button("Summarize"):
                with st.spinner("Summarizing email…"), client() as session:
                    s.summary = source,ai.cached(db,a,source,"summary",session)
            if st.button("Extract deadlines"):
                extract([source])
        if s.get("summary",(None,))[0]==source:
            st.markdown(s.summary[1])
            if st.button("Save summary as note"):
                store.note(db,a,mail["subject"]+" — summary",s.summary[1],source)
                st.success("Summary saved.")
        proposals("deadline")

def notes():
    st.title("Notes")
    q = st.text_input("Search notes",placeholder="Find a title or phrase")
    with st.expander("New note",expanded=bool(s.pop("open_note",False) or not count("notes"))), st.form("new_note",clear_on_submit=True):
        title = st.text_input("Title")
        content = st.text_area("Content")
        if st.form_submit_button("Create note") and title.strip() and content.strip():
            store.note(db,a,title,content)
            st.success("Note saved.")
    rows = db.execute("SELECT * FROM notes WHERE account=? AND instr(lower(title||content),lower(?)) ORDER BY modified DESC",(a,q)).fetchall()
    if not rows:
        st.caption("No matching notes." if q else "Your saved emails, answers and personal notes will appear here.")
    for r in rows:
        i = r["id"]
        with st.expander(r["title"]+" · "+stamp(r["modified"])):
            st.caption(f"Created {stamp(r['created'])} · Modified {stamp(r['modified'])}")
            if r["source"]:
                reference(r["source"])
            with st.form(f"editnote{i}"):
                title = st.text_input("Title",r["title"])
                content = st.text_area("Content",r["content"])
                if st.form_submit_button("Save edits") and title.strip() and content.strip():
                    with db:
                        db.execute("UPDATE notes SET title=?,content=?,modified=? WHERE account=? AND id=?",
                                   (title,content,config.now().isoformat(),a,i))
                    st.rerun()
            remove("notes",i)
        st.caption(" ".join(r["content"].split())[:140])


def remove(table,i):
    confirm = st.checkbox("Confirm deletion",key=f"confirm{table}{i}")
    if st.button("Delete",disabled=not confirm,key=f"delete{table}{i}"):
        with db:
            db.execute(f"DELETE FROM {table} WHERE account=? AND id=?",(a,i))
        st.rerun()


def deadline_form(row=None):
    r = dict(row or {})
    with st.form(f"deadline{r.get('id','new')}"):
        title = st.text_input("Title",r.get("title",""))
        desc = st.text_area("Description",r.get("description",""))
        cat = st.text_input("Category",r.get("category","Academic"))
        due = st.date_input("Due date",date.fromisoformat(r["due"]) if row else today)
        clock = st.time_input("Due time (optional)",value=time.fromisoformat(r["time"]) if r.get("time") else None)
        done = st.checkbox("Completed",value=bool(r.get("done")))
        if st.form_submit_button("Save deadline") and title.strip():
            item = dict(title=title,description=desc,category=cat,due=str(due),time=str(clock) if clock else None)
            with db:
                if row:
                    db.execute("""UPDATE deadlines SET title=:title,description=:description,category=:category,
                        due=:due,time=:time,done=:done WHERE account=:account AND id=:id""",
                        dict(item,done=done,account=a,id=r["id"]))
                else:
                    store.deadline(db,a,item)
                    if done:
                        db.execute("UPDATE deadlines SET done=1 WHERE account=? AND title=? AND due=? AND source IS NULL",(a,title,str(due)))
            st.rerun()



def deadlines():
    st.title("Deadlines")
    span = period_picker("find",PERIODS[:3]+["Custom dates"])
    if st.button("Find deadlines in my emails",type="primary",disabled=len(span)!=2):
        ids,total = discovery.candidates(db,a,*span)
        extract(ids,total)
    if gate():
        ai_hint()
    proposals("deadline")
    with st.expander("Add manual deadline"):
        deadline_form()
    status = st.radio("Status",["Due soon","Upcoming","Overdue","Completed"],horizontal=True)
    cat = st.text_input("Filter category")
    rows = [r for r in all_deadlines() if due_info(r)[0]==status and cat.lower() in (r["category"] or "").lower()]
    if not rows:
        st.caption(f"No deadlines in {status.lower()}.")
    for row in rows:
        with st.expander(f"{row['title']} · {stamp(row['due'])}"):
            st.write(row["description"] or row["title"])
            when = row["due"]+("T"+row["time"] if row["time"] else "")
            st.caption(f"{row['category']} · {stamp(when)} · {due_info(row)[1]}")
            if row["source"]:
                reference(row["source"])
            if not row["done"] and st.button("Mark completed",key=f"done{row['id']}"):
                with db:
                    db.execute("UPDATE deadlines SET done=1 WHERE account=? AND id=?",(a,row["id"]))
                st.rerun()
            deadline_form(row)
            remove("deadlines",row["id"])


def chat():
    st.title("AI Chat")
    history = s.setdefault("history",[])
    if st.button("New chat",icon=":material/edit_square:"):
        s.history = []
        s.pop("focus",None)
        s.proposals = [(k,v) for k,v in s.get("proposals",[]) if k!="note"]
        st.rerun()
    if gate():
        ai_hint()
        if st.button("Search emails locally"):
            go("Emails")
    if s.get("focus"):
        st.caption("Discussing "+store.email(db,a,s.focus)["subject"])
        if st.button("Remove selected email"):
            del s.focus
            st.rerun()
    if not history:
        st.subheader("What would you like to work on?")
        with st.container(horizontal=True):
            for prompt in ("What can you do?","Summarize this week’s announcements","Help me plan my week"):
                if st.button(prompt):
                    s.prompt = prompt
    for i,turn in enumerate(history):
        with st.chat_message("user"):
            st.text(turn["q"])
        with st.chat_message("assistant"):
            st.markdown(turn["answer"],unsafe_allow_html=False)
            for source in turn["sources"]:
                reference(source)
            if turn.get("error"):
                if st.button("Try again",key=f"retryanswer{i}"):
                    s.prompt = turn["q"]
                    history.pop(i)
                    st.rerun()
            elif st.button("Save answer as note",key=f"saveanswer{i}"):
                store.note(db,a,turn["q"],turn["answer"])
                st.success("Note saved.")
    proposals()
    typed = st.chat_input("Message MailBot")
    question = typed or s.pop("prompt",None)
    if question:
        failed = False
        simple = ai.greeting(question)
        if simple:
            reply = ai.Answer(answer=simple,sources=[])
        elif gate():
            failed = True
            reply = ai.Answer(answer=gate()+" You can still search on the Emails page.",sources=[])
        else:
            prior = [{"question":h["q"],"answer":h["answer"][:1000],"sources":h["sources"]} for h in history[-4:]]
            try:
                with st.spinner("MailBot is thinking…"),client() as session:
                    start,end = received_range(question,today)
                    reply,pending = ai.agent(db,a,question,prior,session,
                        None if s.get("prepare_error") else encoder,s.matrix,start=start,end=end,focus=s.get("focus"))
                    for kind,item in pending:
                        add_proposal(kind,item)
            except Exception as exc:
                failed = True
                reply = ai.Answer(answer=ai.error_message(exc)+" Local search is available on the Emails page.",sources=[])
        history.append(dict(q=question,answer=reply.answer,sources=list(dict.fromkeys(reply.sources)),error=failed))
        s.history = history[-10:]
        st.rerun()


def settings():
    st.title("Settings")
    st.subheader("Account")
    st.write(account_label)
    st.caption("Last successful sync · "+last)
    if st.button("Disconnect"):
        reset()
    st.subheader("Synchronization")
    s.setdefault("sync_period",s.get("initial_period",PERIODS[0]))
    span = period_picker("sync",PERIODS)
    if len(span)==2:
        s.sync_dates = span
        s.initial_period = s.sync_period
    st.caption("Preparing your emails for AI search" if pending_chunks() else "Your emails are ready for search.")
    if st.button("Sync now",disabled=len(span)!=2):
        sync_mail()
    if s.get("prepare_error") or s.get("sync_error"):
        if st.button("Retry"):
            sync_mail(download=s.get("sync_error",False))
    st.subheader("AI configuration")
    st.write(s.get("ai_status","Gemini key configured" if os.getenv("GEMINI_API_KEY") else "Gemini key missing"))
    st.caption("Set GEMINI_API_KEY in the local .env file and restart MailBot. You can also change GEMINI_MODEL there.")
    if st.button("Test AI connection",disabled=not os.getenv("GEMINI_API_KEY")):
        try:
            with st.spinner("Testing Gemini…"),genai.Client(api_key=os.environ["GEMINI_API_KEY"]) as session:
                response = session.models.generate_content(model=config.GEMINI,contents="Reply with Ready.")
                s.ai_status = "Gemini is connected." if response.text else "Gemini returned an empty response."
        except Exception as exc:
            s.ai_status = ai.error_message(exc)
        st.rerun()
    st.subheader("Privacy")
    st.write("MailBot stores emails and prepares search locally. When AI features are enabled, relevant email excerpts, notes, deadlines and recent chat context can be sent to Google Gemini. Your complete inbox is not sent at once.")
    consent = permitted()
    if st.button("Revoke AI permission" if consent else "Enable AI features"):
        with db:
            db.execute("INSERT OR REPLACE INTO ai_permissions VALUES(?,?)",(a,int(not consent)))
        st.rerun()
    st.divider()
    st.subheader("Local data")
    st.caption("Clearing local data removes this account’s downloaded emails, search data, notes and deadlines. Messages on IIT Delhi Webmail stay in your inbox.")
    if st.button("Clear local data"):
        s.confirm_clear = True
    if s.get("confirm_clear"):
        if st.button("Permanently clear this account’s local data"):
            store.clear(db,a)
            reset()
        if st.button("Cancel"):
            s.confirm_clear = False
            st.rerun()


def count(table):
    return db.execute(f"SELECT count(*) FROM {table} WHERE account=?",(a,)).fetchone()[0]


def main():
    global db,a,account_label,last
    with st.sidebar:
        st.header("MailBot",anchor=False)
    if "account" not in s:
        account_login()
        return
    a = s.account
    new_session = "db" not in s
    if new_session:
        s.db = store.connect()
        s.matrix = {}
        if a.startswith("demo:"):
            demo.seed(s.db,a)
    db = s.db
    account_label = "Demo inbox" if a.startswith("demo:") else s.credentials[0]
    if "destination" in s:
        s.page = s.pop("destination")
    with st.sidebar:
        page = st.radio("Section",list(PAGES),key="page",label_visibility="collapsed",
                        format_func=lambda p:f":material/{PAGES[p]}:  {p}")
        st.divider()
        st.write(account_label)
        state = db.execute("SELECT last_sync FROM sync_state WHERE account=?",(a,)).fetchone()
        last = stamp(state[0]) if state else "No sync yet"
        st.caption(("Demo mode" if a.startswith("demo:") else "Connected")+" · "+last)
        sync_clicked = st.button("Sync Mail",icon=":material/sync:",width="stretch")
    if sync_clicked or new_session:
        sync_mail()
    views = {"Dashboard":dashboard,"AI Chat":chat,"Emails":emails,"Deadlines":deadlines,"Notes":notes,"Settings":settings}
    try:
        views[page]()
    except PermissionError:
        st.warning(gate())
    except sqlite3.IntegrityError:
        st.warning("A matching entry already exists. Review the existing item before saving.")
    except sqlite3.Error:
        st.error("MailBot could not access local storage. Check available disk space and try again.")
    except Exception as exc:
        st.error(ai.error_message(exc))


if __name__=="__main__":
    main()

