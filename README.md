# MailBot

MailBot helps a student find course announcements, check the source of an answer and keep actionable dates alongside personal notes. It runs locally with Python 3.11 and Streamlit. The IIT Delhi connection reads INBOX over SSL. A synthetic mailbox supports a credential-free demo.

## Install and run

Clone the repository with a GitHub account that has access.

```sh
git clone https://github.com/AshmitS26/MailBot.git
cd MailBot
```

From the project directory on Windows, run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
streamlit run app.py
```

On Linux or macOS activate with `source .venv/bin/activate` and copy the template with `cp .env.example .env`. The server binds to the loopback interface. SQLite must include FTS5. The tested direct dependencies are pinned in `requirements.txt`.

## Try the application

1. Choose **Open synthetic demo**, or select a period and connect to IIT Delhi Webmail. MailBot downloads new messages and automatically prepares them for search. The first run downloads MiniLM. Later runs reuse completed batches. Open **Settings** to change the sync period or retry interrupted work.
2. **Dashboard** shows your inbox, saved notes and nearest deadlines. Choose a recent subject to open its original message. **Emails** supports local search, date filtering, summaries and questions about a selected message.
3. For Gemini, add `GEMINI_API_KEY` to your local `.env`, restart Streamlit and open **Settings**. **Test AI connection** sends a generic prompt. **Enable AI features** grants permission for the current account to share relevant content with Gemini. Revoke this permission at any time.
4. In **AI Chat**, try a greeting, “Explain binary search”, or “Find internship announcements from the past 15 days”. Follow up with “Save the important ones as a note”. Review the suggested note before approving it. Email answers include expandable sources. General answers need no email retrieval. Local email browsing remains available during AI outages.
5. In **Deadlines**, choose a period and press **Find deadlines in my emails**. MailBot checks up to 12 likely candidates per run and reports how many it checked. Review the supporting text, confirm unclear dates and choose which existing record an extension updates. Approve individual suggestions or all ready suggestions. Manual entry works offline.
6. In **Notes**, create, edit and search personal notes or revisit saved email content and AI summaries. Dates throughout the app are shown in Asia/Kolkata.

## Configuration

The template contains the IIT Delhi host and port, database path, Gemini and embedding model names, chunk budget and overlap, embedding batch size, result and candidate counts, RRF constant and tool-call limit. The default Gemini model is `gemini-3.5-flash-lite`. Google lists this model in its [Gemini API documentation](https://ai.google.dev/gemini-api/docs/generate-content/computer-use). New installations use `data/mailbot.db`. Without an explicit `DATABASE_PATH`, MailBot continues using an existing `data/mailbox.db` so synchronized data stays accessible. An explicit path always takes precedence. Webmail passwords belong only in the login form.

## Architecture and storage

| Component | Responsibility |
|---|---|
| `app.py` | Native Streamlit views, authenticated session, model cache, consent and approval |
| `mailbot/sync.py` | Standard-library IMAP and MIME decoding, BeautifulSoup HTML extraction |
| `mailbot/db.py` | SQLite schema, transactions, account-scoped storage and chunking |
| `mailbot/search.py` | Local FastEmbed inference, FTS5/BM25 retrieval, NumPy cosine ranking and fusion |
| `mailbot/dates.py` | Receipt-date filters for common week and month expressions |
| `mailbot/ai.py` | Official Google Gen AI client, Pydantic validation, bounded tool loop and proposals |
| `mailbot/demo.py`, `benchmark.py` | Synthetic messages and labelled retrieval evaluation |

SQLite keeps storage and keyword retrieval in one local database. `emails` holds mailbox identity, message headers, parsed content, attachment names and timestamps. Its unique key covers account, mailbox, UIDVALIDITY and UID. `email_chunks` holds a source foreign key, excerpt, float32 vector, dimension and model identifier. Triggers maintain the FTS5 index as chunks are inserted or deleted. `sync_state` records the last completed scan. `email_summaries` caches summaries and deadline analysis by immutable email ID, operation and model. `notes` and `deadlines` have account-scoped source references and uniqueness constraints.

### Synchronization

The client opens INBOX read-only and searches server-side by receipt date. It compares matching UIDs with committed local records in the current UIDVALIDITY namespace. It fetches MIME structures in batches of up to 32 and requests only headers and a preferred plain-text or HTML section via BODY.PEEK. Each email, its chunks and FTS entries commit together. An interrupted run can retry missing UIDs, and extending the period discovers historical mail. The progress counter reports attempted messages. A failed parse stays eligible for retry. IMAP mailbox changes that reset UIDVALIDITY create a fresh UID namespace.

### Retrieval and agent execution

Each chunk repeats a bounded subject prefix. A conservative UTF-8 byte budget bounds model input even with dense punctuation or non-English text. FastEmbed batches new vectors. Sender and date constraints restrict the candidate set before ranking. FTS quotes individual terms and uses BM25. NumPy ranks normalized vectors using cosine similarity. A session cache reuses the filtered matrix until its inputs or the database change.

RRF adds `1 / (k + rank)` for each ranked list containing a chunk. The default `k` is 60. Selected excerpts carry their email IDs, dates, senders and subjects. Ordinary answers use a bounded sample. Date-bounded overview requests can use up to 24 recent excerpts. The application validates the returned citation IDs against retrieved email IDs. A citation check establishes source membership. Checking whether the source supports a particular claim still requires reading it.

The agent exposes eight declared functions for email search, reading, summarization, deadline extraction, deadline listing, note search and two proposal types. Pydantic validates arguments. Each result goes back into the conversation before the next decision. Email-specific tools use sources discovered by search, a selected email, or account-checked references from conversation history. The call budget also counts failed calls. Proposals stay in session memory until approved. Short follow-ups receive recent conversation context.

## Privacy and limitations

Webmail credentials stay in temporary session memory. Disconnect clears the session. The persistent SQLite database contains readable email text and vectors, so protect the local filesystem. The account-data removal control deletes the account's local records after confirmation. Embeddings run locally. Enabling Gemini permits selected email excerpts, saved records and recent conversation context to go to Google. Email text is treated as untrusted input. The model has read and proposal tools. The UI owns persistent modifications.

The browser displays parsed text and attachment names. It does not render original HTML or attachment binaries. Unusual IMAP BODYSTRUCTURE responses, including literal-valued parameters, may require a parser extension. A UIDVALIDITY reset can retain archived copies of mail fetched under older UIDs. Summary and extraction input is limited to the first 14,000 characters of a message. Search and broad summaries are bounded samples. Short receipt-date rules cover common English expressions. Semantic retrieval holds a filtered vector matrix in memory. Evaluate larger mailboxes on the intended hardware.

## Verification and measured results

```sh
pytest
python benchmark.py
python benchmark.py --keyword-only
```

Pytest uses isolated databases, synthetic email, a deterministic test encoder and mocked IMAP/Gemini responses. It exercises parsing, incremental recovery, account isolation, source validation, tool-call limits, approval and a Streamlit demo workflow. The full benchmark uses the actual FastEmbed model. It builds a temporary SQLite database containing seven emails and evaluates eight fixed queries. Metrics use distinct email IDs. Precision@5 divides by five, including when fewer matches are returned.

| Retrieval | Recall@5 | Precision@5 | MRR | Mean latency |
|---|---:|---:|---:|---:|
| FTS5 keyword | 1.000 | 0.225 | 0.9375 | 1.78 ms |
| MiniLM semantic | 1.000 | 0.225 | 1.0000 | 10.01 ms |
| RRF hybrid | 1.000 | 0.225 | 1.0000 | 9.59 ms |

Measured on Windows with Python 3.11.1 and a cached model. Seven embeddings took 0.117 seconds, about 60 chunks/s, excluding model loading. Initial ingestion was 6.3 emails/s and the indexed database occupied 106,496 bytes. Replaying all seven messages produced zero database changes. With the simulated IMAP transport, the initial six-message scan fetched six payloads, adding one message fetched one payload, and a repeated seven-message scan fetched zero. Retrieval latencies include query encoding where applicable. This small fixture supports regression checks. It cannot establish production-scale performance.

Streamlit startup and all six pages were checked with synthetic data. Live Gemini checks covered a general answer without citations, an inbox question with a citation, and extraction of a supported deadline. These were functional checks on synthetic examples. IIT Delhi authentication and server-specific MIME handling still require a live webmail login.

