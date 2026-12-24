"""
Generate synthetic mailboxes (.mbox files) for the test users.

The story outlines and facts live in scenarios.py. This script turns them
into real email files: Mistral (running locally through Ollama) writes each
email's text, and Python adds the headers, dates, threading and attachments.

Usage (run from the project folder, with the virtual environment active):
    python scripts/generate_synthetic.py --dry-run   # quick check, no Mistral
    python scripts/generate_synthetic.py             # full run with Mistral
    python scripts/generate_synthetic.py --users bob # regenerate one user

Output:
    data/synthetic/<user>.mbox       one mailbox per user
    data/synthetic/answer_key.json   test questions with expected answers
"""

import argparse
import io
import json
import mailbox
import random
import time
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import ollama
from docx import Document
from openpyxl import Workbook
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from scenarios import FILLER, USERS

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "synthetic"
TIMEZONE = ZoneInfo("America/New_York")
MODEL = "mistral"
MAX_ATTEMPTS = 3  # how often to retry a thread whose emails left out a fact
TONES = ["brief and direct", "friendly", "formal", "slightly stressed", "upbeat", "casual"]

SYSTEM_PROMPT = (
    "You write realistic workplace emails. Reply with JSON containing one field, "
    '"body". The body is only the email text: a short greeting, one to three short '
    "paragraphs, and a sign-off with the sender's first name (or the team name if "
    "the sender is a team). Do not include a subject line. Include every fact from "
    "the brief exactly as written, including numbers, names and dates. Do not "
    "invent any other numbers, dates or names."
)
BODY_SCHEMA = {
    "type": "object",
    "properties": {"body": {"type": "string"}},
    "required": ["body"],
}

# MIME subtypes for each attachment type (all use the "application" main type)
MIME_SUBTYPES = {
    ".xlsx": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "pdf",
}


def person(user, key):
    """Return (display name, email address, job title) for a sender or recipient.

    key is "user" for the mailbox owner, a key from the user's "people", or a
    (name, address before the @, title) tuple for one-off senders.
    """
    if key == "user":
        return user["name"], f"{user['local']}@{user['domain']}", user["role"]
    name, local, title = key if isinstance(key, tuple) else user["people"][key]
    return name, f"{local}@{user['domain']}", title


def write_body(user, sender, recipient, subject, brief, previous_body, rng, dry_run):
    """Ask Mistral to write one email body. In dry-run mode, return placeholder text."""
    # Draw the random values first so dry runs and real runs get the same dates
    seed = rng.randint(0, 2**31 - 1)
    tone = rng.choice(TONES)
    if dry_run:
        return f"Hi {recipient[0].split()[0]},\n\n{brief}\n\nBest,\n{sender[0]}"

    prompt = (
        f"Company: {user['company']}\n"
        f"Sender: {sender[0]}, {sender[2]}\n"
        f"Recipient: {recipient[0]}, {recipient[2]}\n"
        f"Subject: {subject}\n"
        f"Tone: {tone}\n"
        f"What the email must say: {brief}\n"
    )
    if previous_body:
        prompt += f"\nThis email replies to the following message:\n---\n{previous_body}\n---\n"

    for _ in range(MAX_ATTEMPTS):
        response = ollama.chat(
            model=MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            format=BODY_SCHEMA,
            options={"temperature": 0.8, "seed": seed},
        )
        try:
            body = json.loads(response.message.content)["body"].strip()
            if body:
                return body
        except (json.JSONDecodeError, KeyError):
            pass
        seed += 1  # try a different variation next time
    raise RuntimeError(f"Mistral did not return a usable email for: {subject}")


def make_attachment(spec):
    """Build an attachment file in memory from its lines. Returns the file's bytes."""
    filename, lines = spec["filename"], spec["lines"]
    buffer = io.BytesIO()
    if filename.endswith(".xlsx"):
        workbook = Workbook()
        sheet = workbook.active
        for line in lines:
            cells = [cell.strip() for cell in line.split("|")]
            sheet.append([int(cell) if cell.isdigit() else cell for cell in cells])
        workbook.save(buffer)
    elif filename.endswith(".docx"):
        document = Document()
        document.add_heading(lines[0], level=1)
        for line in lines[1:]:
            document.add_paragraph(line)
        document.save(buffer)
    elif filename.endswith(".pdf"):
        styles = getSampleStyleSheet()
        story = [Paragraph(escape(lines[0]), styles["Title"])]
        for line in lines[1:]:
            story += [Paragraph(escape(line), styles["Normal"]), Spacer(1, 6)]
        SimpleDocTemplate(buffer).build(story)
    else:
        raise ValueError(f"Unsupported attachment type: {filename}")
    return buffer.getvalue()


def build_message(sender, recipient, subject, body, sent_at, domain, reply_chain, attachment):
    """Assemble one email with headers, body and an optional attachment."""
    message = EmailMessage()
    message["From"] = f"{sender[0]} <{sender[1]}>"
    message["To"] = f"{recipient[0]} <{recipient[1]}>"
    message["Subject"] = subject
    message["Date"] = format_datetime(sent_at)
    message["Message-ID"] = make_msgid(domain=domain)
    if reply_chain:  # these two headers let email programs group a thread
        message["In-Reply-To"] = reply_chain[-1]
        message["References"] = " ".join(reply_chain)
    message.set_content(body)
    if attachment:
        suffix = Path(attachment["filename"]).suffix
        message.add_attachment(
            make_attachment(attachment),
            maintype="application",
            subtype=MIME_SUBTYPES[suffix],
            filename=attachment["filename"],
        )
    return message


def generate_thread(user, thread, rng, dry_run):
    """Create every email in one conversation. Returns a list of (sent_at, message, body)."""
    sent_at = datetime.fromisoformat(thread["start"]).replace(
        hour=rng.randint(8, 11), minute=rng.randint(0, 59), tzinfo=TIMEZONE
    )
    # The person the mailbox owner is talking to in this thread
    counterpart = next(step["from"] for step in thread["messages"] if step["from"] != "user")
    results, reply_chain, previous_body = [], [], None

    for index, step in enumerate(thread["messages"]):
        sender = person(user, step["from"])
        recipient = person(user, counterpart if step["from"] == "user" else "user")
        subject = thread["subject"] if index == 0 else f"Re: {thread['subject']}"
        body = write_body(user, sender, recipient, subject, step["brief"], previous_body, rng, dry_run)
        message = build_message(
            sender, recipient, subject, body, sent_at, user["domain"],
            reply_chain, step.get("attachment"),
        )
        results.append((sent_at, message, body))
        reply_chain = reply_chain + [message["Message-ID"]]
        previous_body = body
        sent_at += timedelta(hours=rng.randint(2, 30))  # the next reply comes later
    return results


def missing_facts(thread, results):
    """List the expected facts that the generated emails failed to include."""
    texts = [body for _, _, body in results]
    for step in thread["messages"]:
        if "attachment" in step:
            texts += step["attachment"]["lines"]
    texts += [f"{sent_at:%B} {sent_at.day}" for sent_at, _, _ in results]  # e.g. "December 18"
    haystack = " ".join(texts).lower()
    facts = [fact for _, fact_list in thread.get("questions", []) for fact in fact_list]
    return [fact for fact in facts if fact.lower() not in haystack]


def filler_threads(user, rng):
    """Turn the shared FILLER list into one single-message thread per entry."""
    threads = []
    for name, local, subject, brief in FILLER:
        day = date(2026, 9, 1) + timedelta(days=rng.randint(0, 112))  # Sep 1 to Dec 22
        threads.append({
            "subject": subject,
            "start": day.isoformat(),
            "messages": [{"from": (name, local, "internal team"), "brief": brief}],
        })
    return threads


def generate_user(user_id, dry_run):
    """Write one user's mailbox. Returns that user's answer-key questions."""
    user = USERS[user_id]
    rng = random.Random(user_id)  # same dates and tones on every run
    threads = user["threads"] + filler_threads(user, rng)
    total = sum(len(thread["messages"]) for thread in threads)
    all_messages, questions, done = [], {}, 0

    for thread in threads:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            results = generate_thread(user, thread, rng, dry_run)
            missing = missing_facts(thread, results)
            if not missing:
                break
            print(f"  [{user_id}] attempt {attempt}: '{thread['subject']}' is missing {missing}")
        else:
            print(f"  WARNING [{user_id}] '{thread['subject']}' still misses {missing}; "
                  "check it by hand or rerun this user")

        for sent_at, message, _ in results:
            done += 1
            print(f"[{user_id}] {done}/{total}  {sent_at:%Y-%m-%d}  {message['Subject']}")
        all_messages += results

        thread_ids = [message["Message-ID"] for _, message, _ in results]
        for question, facts in thread.get("questions", []):
            entry = questions.setdefault(question, {
                "user": user_id, "question": question,
                "expected_message_ids": [], "expected_facts": [],
            })
            entry["expected_message_ids"] += thread_ids
            entry["expected_facts"] += facts

    # Write the mailbox in date order, starting from an empty file
    path = OUT_DIR / f"{user_id}.mbox"
    path.unlink(missing_ok=True)
    box = mailbox.mbox(path)
    for _, message, _ in sorted(all_messages, key=lambda item: item[0]):
        box.add(message)
    box.flush()
    box.close()
    print(f"[{user_id}] wrote {len(all_messages)} emails to {path}")
    return list(questions.values())


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="use placeholder text instead of Mistral (fast check)")
    parser.add_argument("--users", nargs="+", default=list(USERS), choices=list(USERS),
                        help="which users to generate (default: all)")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    key_path = OUT_DIR / "answer_key.json"
    answer_key = (json.loads(key_path.read_text()) if key_path.exists()
                  else {"questions": [], "canaries": {}})
    # Drop old entries for the users being regenerated, keep everyone else's
    answer_key["questions"] = [q for q in answer_key["questions"] if q["user"] not in args.users]

    started = time.perf_counter()
    for user_id in args.users:
        answer_key["questions"] += generate_user(user_id, args.dry_run)
        answer_key["canaries"][user_id] = USERS[user_id]["canary"]

    key_path.write_text(json.dumps(answer_key, indent=2))
    minutes = (time.perf_counter() - started) / 60
    print(f"\nDone in {minutes:.1f} minutes. Answer key: {key_path}")


if __name__ == "__main__":
    main()
