"""A small web interface: log in, ask questions, and open the source emails.

Run (from the project folder, with the virtual environment active):
    uvicorn emailrag.web:app --port 8000
Then open http://localhost:8000 in your browser.

Each request runs as the logged-in user, so row-level security limits every
search and every email page to that user's own emails. Opening another
user's email returns "not found", exactly as if it did not exist.
"""

import html
import re
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Form, Request
from urllib.parse import quote

from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.middleware.sessions import SessionMiddleware

from . import auth, config, db, drive_sync, gmail_sync, google_auth
from .answering import answer_question
from .embeddings import embed_query, get_model, get_reranker, rerank
from .formatting import media_offset, sender_name, short_date
from .media import media_kind

# One question (or Gmail sync) at a time: the GPU models and Ollama handle requests
# in turn anyway, and this keeps the shared models safe from simultaneous use.
pipeline_lock = threading.Lock()
syncs_running = set()  # users whose Gmail sync is in progress


@asynccontextmanager
async def lifespan(app):
    print("Loading models (about 15 seconds)...")
    get_model(), get_reranker()
    embed_query("warm-up"), rerank("warm-up", ["warm-up"])
    print("Ready: open http://localhost:8000")
    yield


app = FastAPI(title="Email RAG", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=config.SESSION_SECRET,
                   same_site="lax", max_age=8 * 3600)

STYLE = """
body { font-family: system-ui, sans-serif; max-width: 860px; margin: 2rem auto; padding: 0 1rem;
       color: #1f2933; line-height: 1.5; }
header { display: flex; justify-content: space-between; align-items: center;
         border-bottom: 1px solid #d9dee3; margin-bottom: 1.5rem; }
input[type=text], input[type=password] { width: 100%; padding: .6rem; font-size: 1rem;
       box-sizing: border-box; margin-bottom: .8rem; }
button { padding: .55rem 1.2rem; font-size: 1rem; cursor: pointer; }
.answer { background: #f5f7fa; padding: 1rem 1.2rem; border-radius: 6px; white-space: pre-wrap; }
.source { margin: .4rem 0; }
.muted { color: #616e7c; font-size: .9rem; }
.error { color: #b42318; }
.email { white-space: pre-wrap; background: #f5f7fa; padding: 1rem; border-radius: 6px; }
.gmail { border: 1px solid #d9dee3; border-radius: 6px; padding: .6rem 1rem; margin-bottom: 1.2rem; }
.message { background: #ecfdf3; padding: .6rem 1rem; border-radius: 6px; }
.google { display: inline-block; margin-top: 1rem; padding: .55rem 1.2rem; border: 1px solid #d9dee3;
          border-radius: 4px; text-decoration: none; color: #1f2933; }
"""


def page(title, body, user_id=None):
    nav = (f'<span class="muted">Signed in as <b>{html.escape(user_id)}</b> · '
           f'<a href="/">Ask</a> · <a href="/logout">Log out</a></span>') if user_id else ""
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title><style>{STYLE}</style></head>
<body><header><h2>Email assistant</h2>{nav}</header>{body}</body></html>""")


def current_user(request):
    """The logged-in user's id, or None."""
    return request.session.get("user_id")


# ---------------------------------------------------------------- login

@app.get("/login")
def login_form(request: Request, error: str = ""):
    message = f'<p class="error">{html.escape(error)}</p>' if error else ""
    return page("Log in", f"""{message}
<form method="post" action="/login">
  <label>User</label><input type="text" name="user_id" autofocus>
  <label>Password</label><input type="password" name="password">
  <button type="submit">Log in</button>
</form>""" + ('<a class="google" href="/auth/google/start">Sign in with Google (connects your Gmail)</a>'
              if google_auth.is_configured() else ""))


@app.post("/login")
def login(request: Request, user_id: str = Form(...), password: str = Form(...)):
    conn = db.connect()
    stored = db.password_hash(conn, user_id.strip())
    conn.close()
    if not auth.verify_password(password, stored):
        return RedirectResponse("/login?error=Wrong+user+or+password", status_code=303)
    request.session.clear()
    request.session["user_id"] = user_id.strip()
    return RedirectResponse("/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/auth/google/start")
def google_start(request: Request):
    if not google_auth.is_configured():
        return RedirectResponse("/login?error=Google+sign-in+is+not+set+up", status_code=303)
    url, state, code_verifier = google_auth.start_sign_in()
    request.session["oauth_state"], request.session["code_verifier"] = state, code_verifier
    return RedirectResponse(url, status_code=303)


@app.get("/auth/google/callback")
def google_callback(request: Request, state: str = "", error: str = ""):
    expected = request.session.pop("oauth_state", None)
    code_verifier = request.session.pop("code_verifier", None)
    if error:  # e.g. the user clicked Cancel on Google's screen
        return RedirectResponse(f"/login?error=Google+sign-in+cancelled+({error})", status_code=303)
    if not expected or state != expected:  # protects against forged callbacks
        return RedirectResponse("/login?error=Sign-in+expired,+please+try+again", status_code=303)
    try:
        identity = google_auth.finish_sign_in(str(request.url), state, code_verifier)
        conn = db.connect()
        user_id = google_auth.save_account(conn, identity)
        conn.close()
    except Exception as problem:
        print(f"Google sign-in failed: {type(problem).__name__}: {problem}")
        return RedirectResponse("/login?error=Google+sign-in+failed;+see+the+server+log", status_code=303)
    request.session.clear()
    request.session["user_id"] = user_id
    start_sync(user_id)
    return RedirectResponse("/?message=Gmail+connected.+Importing+your+emails+now", status_code=303)


# ---------------------------------------------------------------- Gmail sync

def start_sync(user_id):
    """Sync a user's Gmail in the background. Returns False if one is already running."""
    if user_id in syncs_running:
        return False
    syncs_running.add(user_id)

    def run():
        try:
            conn = db.connect()
            with pipeline_lock:
                gmail_sync.sync_and_report(conn, user_id)
                drive_sync.sync_and_report(conn, user_id)
            conn.close()
        finally:
            syncs_running.discard(user_id)

    threading.Thread(target=run, daemon=True).start()
    return True


def gmail_panel(user_id):
    """Connection and sync status for users who signed in with Google ('' for others)."""
    conn = db.connect()
    row = conn.execute("SELECT email, last_sync_at, last_sync_status, drive_last_sync_at, "
                       "drive_last_sync_status FROM google_accounts WHERE user_id = %s", (user_id,)).fetchone()
    conn.close()
    if row is None:
        return ""
    email, last_sync, status, drive_sync_at, drive_status = row

    def describe(when, what):
        return f"last sync {when.astimezone():%b %d, %H:%M}: {what}" if when else "not synced yet"

    if user_id in syncs_running:
        state = "Sync in progress... refresh this page in a minute."
    else:
        state = (f"Gmail {html.escape(describe(last_sync, status))}<br>"
                 f"Google Drive {html.escape(describe(drive_sync_at, drive_status))}")
    return f"""<div class="gmail">Google account: <b>{html.escape(email)}</b>
<form method="post" action="/sync" style="display:inline"> <button type="submit">Sync now</button></form>
<br><span class="muted">{state}</span></div>"""


@app.post("/sync")
def sync_now(request: Request):
    user_id = current_user(request)
    if not user_id:
        return RedirectResponse("/login", status_code=303)
    started = start_sync(user_id)
    message = "Sync+started" if started else "A+sync+is+already+running"
    return RedirectResponse(f"/?message={message}", status_code=303)


# ---------------------------------------------------------------- asking

ASK_FORM = """<form method="post" action="/ask">
  <input type="text" name="question" placeholder="Ask about your emails, e.g. What did Sarah say about the Q4 budget?"
         value="{value}" autofocus>
  <button type="submit">Ask</button>
</form>"""


def run_question(user_id, question):
    conn = db.connect()
    try:
        with pipeline_lock:
            return answer_question(conn, user_id, question)
    finally:
        conn.close()


def linked_answer(text):
    """Escape the answer and turn citations like [2] into links to the source list."""
    escaped = html.escape(text)
    return re.sub(r"\[(\d+)\]", r'<a href="#source-\1">[\1]</a>', escaped)


@app.get("/")
def home(request: Request, message: str = ""):
    user_id = current_user(request)
    if not user_id:
        return RedirectResponse("/login", status_code=303)
    notice = f'<p class="message">{html.escape(message)}</p>' if message else ""
    return page("Ask", notice + gmail_panel(user_id) + ASK_FORM.format(value=""), user_id)


@app.post("/ask")
def ask(request: Request, question: str = Form(...)):
    user_id = current_user(request)
    if not user_id:
        return RedirectResponse("/login", status_code=303)
    result = run_question(user_id, question.strip())

    numbers = result.cited or range(1, len(result.sources) + 1)
    sources = []
    for number in numbers:
        hit = result.sources[number - 1]
        offset = media_offset(hit.content, result.question) if media_kind(hit.filename) else None
        moment = f"#t={offset}" if offset is not None else ""  # jump to the moment in the recording
        attachment = (f' (attachment: <a href="/attachments/{hit.attachment_id}{moment}">'
                      f'{html.escape(hit.filename)}</a>)'
                      if hit.kind == "attachment" and hit.attachment_id else
                      f" (attachment: {html.escape(hit.filename)})" if hit.kind == "attachment" else "")
        sources.append(
            f'<div class="source" id="source-{number}">[{number}] '
            f'<a href="/emails/{hit.email_id}">{html.escape(hit.subject)}</a>{attachment} · '
            f'{html.escape(sender_name(hit.sender))} · {short_date(hit.sent_at)}</div>')
    notes = "".join(f'<p class="muted">Note: {html.escape(note)}</p>' for note in result.notes)
    t, g = result.timings, result.generation
    timing = (f"Planning {t['plan_seconds']:.1f} s · search {t['retrieval_seconds']:.2f} s · "
              + (f"answer {g['seconds']:.1f} s ({g['tokens_per_second']:.0f} tokens/s) · " if g else "")
              + f"total {t['total_seconds']:.1f} s")
    body = (gmail_panel(user_id) + ASK_FORM.format(value=html.escape(question))
            + f'<h3>Answer</h3><div class="answer">{linked_answer(result.answer)}</div>{notes}'
            + (f"<h3>Sources</h3>{''.join(sources)}" if sources else "")
            + f'<p class="muted">{timing}</p>')
    return page("Answer", body, user_id)


@app.post("/api/ask")
async def api_ask(request: Request):
    """JSON version of /ask for scripts: send {"question": "..."} while logged in."""
    user_id = current_user(request)
    if not user_id:
        return JSONResponse({"error": "not logged in"}, status_code=401)
    question = str((await request.json()).get("question", "")).strip()
    result = await run_in_thread(user_id, question)
    return {
        "question": question,
        "answer": result.answer,
        "intent": result.plan.intent,
        "sources": [{"number": number, "subject": hit.subject, "sender": hit.sender,
                     "date": hit.sent_at.isoformat() if hit.sent_at else None,
                     "link": f"/emails/{hit.email_id}", "attachment": hit.filename}
                    for number, hit in enumerate(result.sources, start=1)],
        "cited": result.cited,
        "timings": result.timings,
    }


async def run_in_thread(user_id, question):
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(run_question, user_id, question)


# ---------------------------------------------------------------- source emails

@app.get("/emails/{email_id}")
def show_email(request: Request, email_id: int):
    user_id = current_user(request)
    if not user_id:
        return RedirectResponse("/login", status_code=303)
    conn = db.connect()
    with db.user_transaction(conn, user_id):  # row-level security: only this user's emails
        email = conn.execute(
            "SELECT sender, recipients, subject, sent_at, body FROM emails WHERE id = %s", (email_id,)
        ).fetchone()
        attachments = conn.execute(
            "SELECT id, filename, size_bytes, extraction, data IS NOT NULL FROM attachments "
            "WHERE email_id = %s ORDER BY id", (email_id,)
        ).fetchall()
    conn.close()
    if email is None:
        response = page("Not found", "<p>Email not found.</p>", user_id)
        response.status_code = 404
        return response
    sender, recipients, subject, sent_at, body = email
    files = ", ".join(
        (f'<a href="/attachments/{file_id}">{html.escape(name)}</a>' if stored else html.escape(name))
        + f' <span class="muted">({size // 1024 + 1} KB, {html.escape(how)})</span>'
        for file_id, name, size, how, stored in attachments)
    return page(subject, f"""<h3>{html.escape(subject)}</h3>
<p class="muted">From: {html.escape(sender)}<br>To: {html.escape(recipients)}<br>
Date: {short_date(sent_at)}{"<br>Attached: " + files if files else ""}</p>
<div class="email">{html.escape(body)}</div>""", user_id)


# Attachments come from other people, so only images and PDFs open in the
# browser; everything else downloads. The headers stop the browser from
# guessing types or running scripts inside a file.
INLINE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf",
                "audio/mpeg", "audio/wav", "audio/x-wav", "audio/ogg", "audio/mp4", "video/mp4", "video/webm"}


@app.get("/attachments/{attachment_id}")
def show_attachment(request: Request, attachment_id: int):
    user_id = current_user(request)
    if not user_id:
        return RedirectResponse("/login", status_code=303)
    conn = db.connect()
    with db.user_transaction(conn, user_id):  # row-level security: only this user's files
        row = conn.execute("SELECT filename, content_type, data FROM attachments WHERE id = %s",
                           (attachment_id,)).fetchone()
    conn.close()
    if row is None or row[2] is None:
        response = page("Not found", "<p>Attachment not found.</p>", user_id)
        response.status_code = 404
        return response
    filename, content_type, data = row
    disposition = "inline" if content_type in INLINE_TYPES else "attachment"
    headers = {"Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filename)}",
               "X-Content-Type-Options": "nosniff"}
    # The browser's own PDF viewer and media player do not work in a sandbox: a media player
    # fetches the file again, and from a sandboxed page that request carries no login cookie.
    # They render the file themselves, so the file cannot run scripts either way.
    if content_type != "application/pdf" and not content_type.startswith(("audio/", "video/")):
        headers["Content-Security-Policy"] = "sandbox"
    media_type = content_type if disposition == "inline" else "application/octet-stream"
    data = bytes(data)
    headers["Accept-Ranges"] = "bytes"  # lets players fetch part of a file, so #t=<seconds> links can seek
    requested = request.headers.get("range", "")
    if requested.startswith("bytes="):
        size = len(data)
        first, _, last = requested[6:].split(",")[0].strip().partition("-")
        try:
            if first == "":  # "bytes=-500" means the last 500 bytes
                start, end = max(0, size - int(last)), size - 1
            else:
                start, end = int(first), min(int(last), size - 1) if last else size - 1
            if start > end or start >= size:
                raise ValueError
        except ValueError:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return Response(content=data[start:end + 1], status_code=206, media_type=media_type, headers=headers)
    return Response(content=data, media_type=media_type, headers=headers)


@app.get("/health")
def health():
    return {"status": "ok"}
