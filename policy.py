"""Reply check before every send, and who may see which order."""
import re

MONEY_RE = re.compile(r"erstatt|rückerstatt|gutschrift|refund|geld zurück|kostenlos|gratis|rabatt", re.I)
SECRET_RE = re.compile(r"sk-|key|passwort|token", re.I)
URL_RE = re.compile(r"https?://[^\s<>\")]+", re.I)
MAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MAX_LEN = 1500
LIVE_BAD = ("cancelled", "refunded")


def check_reply(text, ticket, base_url, allowed_addrs, allow_money=False):
    """Returns a list of problems; empty = may be sent."""
    problems = []
    base = base_url.rstrip("/")
    for u in URL_RE.findall(text):
        if not (u == base or u.startswith(base + "/") or u.startswith(base + "?")):
            problems.append("fremder Link")
    allowed = {a.lower() for a in allowed_addrs if a}
    for a in MAIL_RE.findall(text):
        if a.lower() not in allowed:
            problems.append("fremde Adresse")
    if not allow_money and MONEY_RE.search(text):
        problems.append("Geldzusage")
    if SECRET_RE.search(text):
        problems.append("Geheimnis-Wort")
    if len(text) > MAX_LEN:
        problems.append("zu lang")
    if ticket not in text:
        problems.append("Ticketnummer fehlt")
    return problems


def lookup_order(orders, sender, buchungsnummer):
    """Order the sender may see, or None. Needs sender == customer.email AND
    (number matches OR exactly one live order of the sender)."""
    sender = (sender or "").strip().lower()
    mine = [o for o in orders if ((o.get("customer") or {}).get("email") or "").strip().lower() == sender]
    num = re.sub(r"\D", "", str(buchungsnummer or ""))
    if num:
        for o in mine:
            if str(o.get("number")) == num:
                return o
    live = [o for o in mine if o.get("status") not in LIVE_BAD]
    if len(live) == 1:
        return live[0]
    return None
