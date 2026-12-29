"""Split emails and attachments into chunks small enough for the embedding model.

Every chunk starts with a short header (sender, date, subject), so a chunk
still makes sense on its own and questions like "what did Sarah say" can
match on the sender's name.
"""

from . import config
from .extract_text import attachment_to_text
from .media import media_kind, process_media
from .parsing import Attachment


def split_text(text, max_words=config.CHUNK_WORDS, overlap_words=config.CHUNK_OVERLAP_WORDS):
    """Split text into chunks of at most max_words words, keeping lines intact.

    Consecutive chunks share about overlap_words words, so a sentence cut at a
    chunk boundary still appears whole in one of them.
    """
    # Lines are the building blocks; a line longer than a chunk is cut into windows
    pieces = []
    for line in text.splitlines():
        words = line.split()
        step = max_words - overlap_words
        for start in range(0, len(words), step):
            pieces.append(" ".join(words[start : start + max_words]))
            if start + max_words >= len(words):
                break

    chunks, current, count = [], [], 0
    for piece in pieces:
        size = len(piece.split())
        if current and count + size > max_words:
            chunks.append("\n".join(current))
            # Start the next chunk with the last lines of this one (the overlap)
            carry, carry_count = [], 0
            for previous in reversed(current):
                previous_size = len(previous.split())
                if carry_count + previous_size > overlap_words:
                    break
                carry.insert(0, previous)
                carry_count += previous_size
            current, count = carry, carry_count
        current.append(piece)
        count += size
    if current:
        chunks.append("\n".join(current))
    return chunks


def make_header(email, attachment_name=None):
    """The context lines placed at the top of every chunk."""
    if email.sent_at:
        date = f"{email.sent_at:%A}, {email.sent_at:%B} {email.sent_at.day}, {email.sent_at.year}"
    else:
        date = "unknown date"
    recipients = email.recipients if len(email.recipients) <= 200 else email.recipients[:200] + "..."
    lines = [f"From: {email.sender}", f"To: {recipients}", f"Date: {date}", f"Subject: {email.subject}"]
    if attachment_name:
        lines.append(f"Attachment: {attachment_name}")
    return "\n".join(lines)


def chunk_email(email):
    """Return (chunks, skipped, extraction) for one email.

    chunks: dicts with kind ('body' or 'attachment'), filename, content and, for
            attachments, attachment_index (the attachment's position in the email).
    skipped: (filename, reason) for attachments that could not be read.
    extraction: for every attachment, how its text was obtained or why it was skipped.

    Video key frames are added to email.attachments as images (after the email's
    own attachments), so they are stored and can be shown with their timestamp.
    """
    chunks, skipped, extraction = [], [], []

    body_parts = split_text(email.body) or [""]  # keep one chunk even for an empty body
    for part in body_parts:
        content = f"{make_header(email)}\n\n{part}".strip()
        chunks.append({"kind": "body", "filename": None, "content": content, "attachment_index": None})

    frames = []  # key frames from videos, stored after the email's own attachments
    for index, attachment in enumerate(email.attachments):
        if media_kind(attachment.filename, attachment.content_type):
            text, method, reason, found = process_media(attachment.filename, attachment.content_type,
                                                        attachment.data)
            frames += found
        else:
            text, method, reason = attachment_to_text(attachment.filename, attachment.content_type,
                                                      attachment.data)
        if method is None:
            skipped.append((attachment.filename, reason))
            extraction.append(f"skipped: {reason}")
            continue
        extraction.append(method)
        header = make_header(email, attachment.filename)
        for part in split_text(text or ""):
            chunks.append({"kind": "attachment", "filename": attachment.filename,
                           "content": f"{header}\n\n{part}", "attachment_index": index})

    for frame in frames:
        email.attachments.append(Attachment(frame.filename, "image/png", frame.png))
        extraction.append(frame.method)
        header = make_header(email, frame.filename)
        for part in split_text(frame.text):
            chunks.append({"kind": "attachment", "filename": frame.filename,
                           "content": f"{header}\n\n{part}",
                           "attachment_index": len(email.attachments) - 1})
    return chunks, skipped, extraction
