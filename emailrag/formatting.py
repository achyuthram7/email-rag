"""Small display helpers shared by the command line and the web interface."""


def short_date(moment):
    """A date in local time, e.g. 'Mon Oct 5, 2026' (the database returns UTC)."""
    if not moment:
        return "unknown date"
    moment = moment.astimezone()
    return f"{moment:%a} {moment:%b} {moment.day}, {moment.year}"


def media_offset(content, question=""):
    """Seconds into a recording for a link that jumps to the right moment, or None.

    Picks the timestamped transcript line ([mm:ss] or [h:mm:ss]) sharing the most
    words with the question; without a question, the first line.
    """
    import re
    lines = re.findall(r"^\[(?:(\d+):)?(\d{2}):(\d{2})\] (.*)$", content, re.MULTILINE)
    if not lines:
        return None
    words = set(re.findall(r"[a-z0-9]{3,}", question.lower()))
    best = max(lines, key=lambda line: len(words & set(re.findall(r"[a-z0-9]{3,}", line[3].lower()))))
    hours, minutes, seconds = (int(part) if part else 0 for part in best[:3])
    return hours * 3600 + minutes * 60 + seconds


def sender_name(sender):
    """'Sarah Chen <sarah.chen@x.example>' -> 'Sarah Chen'"""
    return (sender or "").split("<")[0].strip().strip('"') or sender
