"""Turn a raw email (RFC 822 bytes) into clean fields.

The same parser handles emails from .mbox files and, later, from Gmail
(fetched with format="raw"), so both sources behave identically.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime

from .extract_text import html_to_text

# Lines that start a quoted earlier message, e.g. "On Mon, Oct 5 ... wrote:"
REPLY_MARKERS = [
    re.compile(r"^On .{5,200}wrote:\s*$", re.MULTILINE),
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}", re.MULTILINE | re.IGNORECASE),
]


@dataclass
class Attachment:
    filename: str
    content_type: str
    data: bytes


@dataclass
class ParsedEmail:
    message_id: str
    thread_id: str
    sender: str
    recipients: str
    subject: str
    sent_at: datetime | None
    body: str
    attachments: list[Attachment] = field(default_factory=list)
    gmail_id: str | None = None  # filled in for emails synced from Gmail
    link: str | None = None      # where the user can open the original


def strip_quoted_reply(text):
    """Remove the quoted earlier message that replies usually carry below the new text."""
    for marker in REPLY_MARKERS:
        match = marker.search(text)
        if match:
            text = text[: match.start()]
    lines = [line for line in text.splitlines() if not line.lstrip().startswith(">")]
    return "\n".join(lines).strip()


def _header(message, name):
    """A header as plain text ('' if missing)."""
    return str(message.get(name, "") or "").strip()


def parse_email(raw):
    """Parse raw email bytes into a ParsedEmail."""
    message = BytesParser(policy=policy.default).parsebytes(raw)

    message_id = _header(message, "Message-ID")
    if not message_id:  # rare, but some emails lack one: derive a stable id
        message_id = f"<{hashlib.sha256(raw).hexdigest()}@generated>"

    # A thread is identified by its first message: the first id in References
    references = _header(message, "References").split()
    thread_id = references[0] if references else (_header(message, "In-Reply-To") or message_id)

    recipients = ", ".join(
        str(value) for name in ("To", "Cc") for value in message.get_all(name, [])
    )

    try:
        sent_at = parsedate_to_datetime(_header(message, "Date"))
    except (TypeError, ValueError):
        sent_at = None

    body_part = message.get_body(preferencelist=("plain", "html"))
    body = ""
    if body_part is not None:
        body = body_part.get_content()
        if body_part.get_content_type() == "text/html":
            body = html_to_text(body, strip_quotes=True)
    body = strip_quoted_reply(body)

    attachments = []
    for part in message.iter_attachments():
        data = part.get_payload(decode=True) or b""
        attachments.append(Attachment(part.get_filename() or "unnamed", part.get_content_type(), data))

    return ParsedEmail(
        message_id=message_id,
        thread_id=thread_id,
        sender=_header(message, "From"),
        recipients=recipients,
        subject=_header(message, "Subject") or "(no subject)",
        sent_at=sent_at,
        body=body,
        attachments=attachments,
    )
