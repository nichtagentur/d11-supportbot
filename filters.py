"""Prefilter without AI: auto replies, loops, rate limits, duplicate content."""
import hashlib
import re
from datetime import datetime, timezone
from email.utils import parseaddr
from zoneinfo import ZoneInfo

VIENNA = ZoneInfo("Europe/Vienna")
MAX_PER_SENDER = 3
MAX_TOTAL = 40
SUBJECT_RE = re.compile(r"abwesenheit|out of office|automatische antwort|autoreply|auto-reply", re.I)
SENDER_RE = re.compile(r"^(mailer-daemon|postmaster|noreply|no-reply)@", re.I)


def addr_of(header):
    return parseaddr(header or "")[1].strip().lower()


def auto_reason(msg, own_addrs):
    sub = msg.get("Auto-Submitted")
    if sub is not None and sub.strip().lower() != "no":
        return "Auto-Submitted"
    if (msg.get("Precedence") or "").strip().lower() in ("bulk", "junk", "list", "auto_reply"):
        return "Precedence"
    for h in ("List-Id", "X-Autoreply", "X-Autorespond"):
        if msg.get(h) is not None:
            return h
    if SUBJECT_RE.search(str(msg.get("Subject") or "")):
        return "Betreff"
    frm = addr_of(str(msg.get("From") or ""))
    if SENDER_RE.match(frm):
        return "Absender"
    if frm in {a.lower() for a in own_addrs if a}:
        return "eigene Adresse"
    if not frm:
        return "keine Absenderadresse"
    return None


def vienna_today(now=None):
    now = now or datetime.now(timezone.utc)
    return now.astimezone(VIENNA).date()


def _replies_today(tickets, today):
    n = 0
    for t in tickets or []:
        for e in t.get("events", []):
            if e.get("kind") == "reply":
                if datetime.fromtimestamp(e["at"] / 1000, timezone.utc).astimezone(VIENNA).date() == today:
                    n += 1
    return n


def sender_limit_reached(tickets_of_sender, today, limit=MAX_PER_SENDER):
    return _replies_today(tickets_of_sender, today) >= limit


def total_limit_reached(all_tickets, today, limit=MAX_TOTAL):
    return _replies_today(all_tickets, today) >= limit


def normalize(subject, body):
    s = re.sub(r"^((re|aw|fwd?|wg)\s*:\s*)+", "", (subject or "").strip(), flags=re.I)
    s = re.sub(r"\[T-\d{4}-\d{4}\]", "", s)
    lines = [l for l in (body or "").splitlines() if not l.lstrip().startswith(">")]
    text = (s + " " + " ".join(lines)).lower()
    return re.sub(r"\s+", " ", text).strip()


def content_hash(subject, body):
    return hashlib.sha256(normalize(subject, body).encode("utf-8")).hexdigest()


def find_duplicate(tickets, h, now_ms, window_ms=24 * 3600 * 1000):
    for t in tickets or []:
        for e in t.get("events", []):
            if (e.get("text") or "") == "hash:" + h and 0 <= now_ms - e.get("at", 0) <= window_ms:
                return t
    return None


def before_go_live(msg, go_live):
    """Mails older than the bot's start stay untouched in the inbox (old foreign test traffic)."""
    from email.utils import parsedate_to_datetime
    try:
        sent = parsedate_to_datetime(str(msg.get("Date", "")))
    except (TypeError, ValueError):
        return False
    if sent is None or sent.tzinfo is None:
        return False
    return sent < go_live
