import os, sys
from email.message import EmailMessage
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

BASE = "https://d11-elektrobefund.nichtagentur.workers.dev"
SUPPORT = "support@bot.test"
OWN = "owner@bot.test"
USER = "user@bot.test"


def make_mail(frm="kunde@example.com", subject="Frage", body="Was kostet ein Befund?", mid="<m1@x>", **headers):
    m = EmailMessage()
    m["From"] = frm
    m["To"] = SUPPORT
    m["Subject"] = subject
    m["Message-ID"] = mid
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return m


class FakeShop:
    def __init__(self, orders=None, tickets=None):
        self.base_url = BASE
        self._orders = orders or []
        self.tickets_data = tickets or []
        self.seen = set()
        self.logs = []
        self.notifies = []
        self.n = 0
        self.fail_notify = False
        self.tickets_by_number = {}

    def catalog(self):
        return {"currency": "FES", "products": [
            {"slug": "wohnung", "name": "E-Befund Wohnung bis 80 m2", "hours": 2, "price": 19000, "rateBp": 2000, "description": "x"}]}

    def orders(self):
        return self._orders

    def register_ticket(self, message_id, frm, subject, in_reply_to=None, references=None, ticket_number=None):
        if message_id in self.seen:
            return {"ticket": {"number": "T-2026-0001"}, "created": False, "alreadySeen": True}
        self.seen.add(message_id)
        self.n += 1
        number = ticket_number or "T-2026-%04d" % self.n
        return {"ticket": {"number": number}, "created": True, "alreadySeen": False}

    def log(self, number, kind, category=None, text=None, status=None, message_id=None):
        self.logs.append(dict(number=number, kind=kind, category=category, text=text, status=status, message_id=message_id))

    def tickets(self, from_=None):
        if from_:
            return [t for t in self.tickets_data if t.get("customerEmail", "").lower() == from_.lower()]
        return self.tickets_data

    def notify(self, title, body, data=None):
        if self.fail_notify:
            raise RuntimeError("push down")
        self.notifies.append((title, body, data))


class FakeMailer:
    def __init__(self):
        self.sent = []
        self.fail_for = None

    def send(self, msg):
        if self.fail_for and msg["To"] == self.fail_for:
            raise RuntimeError("send failed")
        self.sent.append(msg)
        return msg["Message-ID"]


class FakeMailbox:
    def __init__(self, mails=()):
        self.mails = list(mails)
        self.moves = []

    def fetch_inbox(self):
        return list(self.mails)

    def move(self, uid, folder):
        self.moves.append((uid, folder))


def ai_json(**kw):
    d = {"kategorie": "frage", "anrede": "sie", "buchungsnummer": None, "sprache": "de",
         "antwortentwurf": "Ein Befund kostet 190,00 FES.", "sicher": "ja"}
    d.update(kw)
    import json
    return lambda messages: json.dumps(d)


@pytest.fixture
def deps():
    from bot import Config, Deps
    cfg = Config(base_url=BASE, support_addr=SUPPORT, own_addr=OWN, user_addr=USER, allow_user=False)
    shop = FakeShop()
    d = Deps(cfg=cfg, shop=shop, mailer=FakeMailer(), mbox=FakeMailbox(), ai=ai_json(),
             post_json=lambda url, payload: None, log=lambda *a: None)
    return d
