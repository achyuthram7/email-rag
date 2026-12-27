"""Small display helpers shared by the command line and the web interface."""


def short_date(moment):
    """A date in local time, e.g. 'Mon Oct 5, 2026' (the database returns UTC)."""
    if not moment:
        return "unknown date"
    moment = moment.astimezone()
    return f"{moment:%a} {moment:%b} {moment.day}, {moment.year}"


def sender_name(sender):
    """'Sarah Chen <sarah.chen@x.example>' -> 'Sarah Chen'"""
    return (sender or "").split("<")[0].strip().strip('"') or sender
