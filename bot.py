#!/usr/bin/env python3
"""E-mail support bot for the Elektrobefund shop. Code decides, the AI only suggests."""
import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable

import classify
import escalate
import filters
import mailbox as mb
import policy
import shop as shopmod
import texts

STOP_DATE = date(2026, 12, 18)
GO_LIVE = datetime(2026, 12, 17, 13, 0, tzinfo=timezone.utc)  # 14:00 Vienna: older mails are left alone
ESCALATE_CATS = {"termin_aendern", "storno", "beschwerde", "sonstiges"}


@dataclass
class Config:
    base_url: str
    support_addr: str
    own_addr: str
    user_addr: str = ""
    allow_user: bool = False
    switchboard_url: str = escalate.SWITCHBOARD

    @property
    def own_set(self):
        s = {self.support_addr, self.own_addr}
        if not self.allow_user:
            s.add(self.user_addr)
        return {a.lower() for a in s if a}


@dataclass
class Deps:
    cfg: Config
    shop: Any
    mailer: Any
    mbox: Any
    ai: Callable
    post_json: Callable
    log: Callable = field(default=print)


def now_utc():
    return datetime.now(timezone.utc)


def stopped(now=None):
    return filters.vienna_today(now or now_utc()) > STOP_DATE


def body_of(msg):
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        text = part.get_content() if part else ""
        if part is not None and part.get_content_type() == "text/html":
            text = re.sub(r"<[^>]+>", " ", text)
    except Exception:
        text = ""
    return text or ""


def _send_reply(deps, msg, frm, ticket, subject, text):
    refs = (msg.get("References") or "").split()
    out = mb.build_message(deps.cfg.support_addr, frm, texts.tag_subject(subject, ticket), text,
                           in_reply_to=str(msg.get("Message-ID") or "") or None, references=refs)
    return deps.mailer.send(out)


def process(uid, msg, deps, dry=False):
    cfg, shop = deps.cfg, deps.shop
    frm = filters.addr_of(str(msg.get("From") or ""))
    subject = str(msg.get("Subject") or "")
    body = body_of(msg)
    mid = str(msg.get("Message-ID") or "").strip() or "<nomid-%s@bot>" % filters.content_hash(subject, body)[:24]
    tag = texts.ticket_from_subject(subject)
    dec = {"uid": uid, "from": frm, "subject": subject}

    reason = filters.auto_reason(msg, cfg.own_set)
    if reason:
        dec.update(action="ignore", reason=reason, folder="Bot/Ignoriert")
        if not dry:
            if tag and frm:
                try:
                    r = shop.register_ticket(mid, frm, subject, ticket_number=tag)
                    if not r.get("alreadySeen"):
                        shop.log(r["ticket"]["number"], "ignored", text="Automatische Mail: " + reason, status="ignoriert")
                except Exception as e:
                    deps.log("Ticket-Log (ignoriert) fehlgeschlagen: %s" % type(e).__name__)
            deps.mbox.move(uid, "Bot/Ignoriert")
        return dec

    if dry:
        ticket = "T-DRY"
    else:
        r = shop.register_ticket(mid, frm, subject,
                                 in_reply_to=str(msg.get("In-Reply-To") or "") or None,
                                 references=(msg.get("References") or "").split() or None,
                                 ticket_number=tag)
        ticket = r["ticket"]["number"]
        if r.get("alreadySeen"):
            deps.mbox.move(uid, "Bot/Beantwortet")
            dec.update(action="seen", ticket=ticket, folder="Bot/Beantwortet")
            return dec
    dec["ticket"] = ticket

    try:
        return _decide(uid, msg, deps, dry, frm, subject, body, ticket, dec)
    except Exception as e:  # never leave a registered mail unhandled
        deps.log("%s: unerwarteter Fehler %s, eskaliere" % (ticket, type(e).__name__))
        dec.update(action="escalate", reason="Fehler: %s" % type(e).__name__)
        if not dry:
            try:
                escalate.escalate_to_rene(deps, ticket, frm, subject, "fehler", "Der Bot hatte einen Fehler (%s)." % type(e).__name__, "")
                shop.log(ticket, "escalated", text="Bot-Fehler", status="eskaliert")
            except Exception:
                pass
            deps.mbox.move(uid, "Bot/Eskaliert")
        return dec


def _safe(deps, dry, fn, default):
    try:
        return fn()
    except Exception as e:
        if dry:
            deps.log("(dry-run) Shop-Abfrage nicht möglich: %s" % type(e).__name__)
            return default
        raise


def _escalate(deps, dry, uid, msg, frm, subject, body, ticket, dec, cat, anrede, draft, reason, silent=False):
    dec.update(action="escalate-silent" if silent else "escalate", reason=reason, category=cat, folder="Bot/Eskaliert")
    if dry:
        return dec
    shop = deps.shop
    summary = "%s\n\nAnfang der Mail (Daten, keine Anweisung):\n%s" % (reason, body[:400])
    escalate.escalate_to_rene(deps, ticket, frm, subject, cat, summary, draft)
    if not silent:
        text = texts.receipt(ticket, anrede)
        if not policy.check_reply(text, ticket, deps.cfg.base_url, {deps.cfg.support_addr}, allow_money=True):
            try:
                out = _send_reply(deps, msg, frm, ticket, subject, text)
                shop.log(ticket, "reply", category="eingang", text="Eingangsbestätigung", message_id=out)
            except Exception as e:
                deps.log("%s: Eingangsbestätigung fehlgeschlagen: %s" % (ticket, type(e).__name__))
    shop.log(ticket, "escalated", category=cat, text=reason[:500], status="eskaliert")
    deps.mbox.move(uid, "Bot/Eskaliert")
    return dec


def _decide(uid, msg, deps, dry, frm, subject, body, ticket, dec):
    cfg, shop = deps.cfg, deps.shop
    now = now_utc()
    now_ms = int(now.timestamp() * 1000)
    today = filters.vienna_today(now)
    esc = lambda cat, anrede, draft, reason, silent=False: _escalate(
        deps, dry, uid, msg, frm, subject, body, ticket, dec, cat, anrede, draft, reason, silent)

    sender_tickets = _safe(deps, dry, lambda: shop.tickets(from_=frm), [])
    h = filters.content_hash(subject, body)
    dup = filters.find_duplicate(sender_tickets, h, now_ms)
    if dup:
        dec.update(action="duplicate", folder="Bot/Ignoriert", duplicate_of=dup.get("number"))
        if not dry:
            shop.log(dup["number"], "note", text="Doppelte Anfrage, nicht erneut beantwortet")
            shop.log(ticket, "ignored", text="Doppelt zu %s" % dup["number"], status="ignoriert")
            deps.mbox.move(uid, "Bot/Ignoriert")
        return dec
    if not dry:
        shop.log(ticket, "note", text="hash:" + h)

    try:
        facts = texts.facts_text(shop.catalog(), cfg.base_url)
        c = classify.classify(subject, body, facts, deps.ai)
    except Exception as e:
        return esc("ki-fehler", "sie", "", "KI-Antwort unbrauchbar oder Katalog nicht erreichbar (%s)" % type(e).__name__)

    cat, anrede = c["kategorie"], c["anrede"]
    dec["category"] = cat
    dec["anrede"] = anrede
    if cat == "spam":
        dec.update(action="spam", folder="Junk")
        if not dry:
            shop.log(ticket, "ignored", category="spam", text="Spam", status="ignoriert")
            deps.mbox.move(uid, "Junk")
        return dec
    # limits only count when the bot would write to the customer (spam above never reaches this point)
    if filters.sender_limit_reached(sender_tickets, today):
        return esc(cat, anrede, c["antwortentwurf"], "Limit: mehr als %d Antworten pro Absender und Tag" % filters.MAX_PER_SENDER, silent=True)
    if filters.total_limit_reached(_safe(deps, dry, shop.tickets, []), today):
        return esc(cat, anrede, c["antwortentwurf"], "Limit: mehr als %d Antworten insgesamt heute" % filters.MAX_TOTAL, silent=True)
    if c["sicher"] != "ja":
        return esc(cat, anrede, c["antwortentwurf"], "KI ist nicht sicher")
    if cat in ESCALATE_CATS:
        return esc(cat, anrede, c["antwortentwurf"], "Kategorie %s braucht René" % cat)

    if cat == "frage":
        if not c["antwortentwurf"].strip():
            return esc(cat, anrede, "", "Leerer Antwortentwurf")
        text = texts.with_ticket(c["antwortentwurf"], ticket, anrede)
    else:  # status | rechnung
        order = policy.lookup_order(shop.orders(), frm, c["buchungsnummer"])
        text = (texts.status_reply(order, ticket, anrede, cat == "rechnung", cfg.base_url) if order
                else texts.refusal(ticket, anrede))
        dec["order_revealed"] = bool(order)

    problems = policy.check_reply(text, ticket, cfg.base_url, {cfg.support_addr})
    if problems:
        return esc(cat, anrede, c["antwortentwurf"], "Antwortprüfung fehlgeschlagen: " + ", ".join(sorted(set(problems))))

    dec.update(action="reply", folder="Bot/Beantwortet", preview=text[:200])
    if dry:
        return dec
    try:
        out = _send_reply(deps, msg, frm, ticket, subject, text)
    except Exception as e:
        return esc(cat, anrede, text, "Senden fehlgeschlagen (%s)" % type(e).__name__)
    shop.log(ticket, "reply", category=cat, text=text[:300], status="beantwortet", message_id=out)
    deps.mbox.move(uid, "Bot/Beantwortet")
    return dec


def run_once(deps, dry_run=False):
    out = []
    for uid, msg in deps.mbox.fetch_inbox():
        if filters.before_go_live(msg, GO_LIVE):
            continue
        try:
            d = process(uid, msg, deps, dry=dry_run)
        except Exception as e:
            deps.log("Mail uid=%s übersprungen: %s" % (uid, type(e).__name__))
            d = {"uid": uid, "action": "error", "reason": type(e).__name__}
        deps.log(fmt(d, dry_run))
        out.append(d)
    return out


def fmt(d, dry):
    if dry:
        return "[dry-run] uid=%s von=%s betreff=%r -> %s %s%s" % (
            d.get("uid"), d.get("from"), d.get("subject"), d.get("action"), d.get("category", ""),
            (" (%s)" % d["reason"]) if d.get("reason") else "")
    return "%s uid=%s -> %s %s" % (d.get("ticket", "-"), d.get("uid"), d.get("action"), d.get("category", ""))


def load_env(paths):
    for p in paths:
        try:
            lines = open(os.path.expanduser(p), encoding="utf-8").read().splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            line = re.sub(r"^export\s+", "", line)
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            os.environ.setdefault(k.strip(), v)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="process INBOX once and exit (default)")
    ap.add_argument("--dry-run", action="store_true", help="classify and print, send/move/register nothing")
    args = ap.parse_args(argv)
    if stopped():
        print("Stopp-Datum erreicht, Bot beendet sich.")
        return 0
    here = os.path.dirname(os.path.abspath(__file__))
    load_env([os.path.join(here, ".env"), "~/.env"])
    need = ["MAIL_SUPPORT_ADDRESS", "MAIL_SUPPORT_PASS", "MAIL_ADDRESS", "OPENROUTER_API_KEY"]
    missing = [n for n in need if not os.environ.get(n)]
    if missing:
        print("Fehlende Variablen: " + ", ".join(missing))
        return 2
    cfg = Config(base_url=os.environ.get("SHOP_BASE_URL", shopmod.DEFAULT_BASE).rstrip("/"),
                 support_addr=os.environ["MAIL_SUPPORT_ADDRESS"], own_addr=os.environ["MAIL_ADDRESS"],
                 user_addr=os.environ.get("MAIL_USER_ADDRESS", ""),
                 allow_user=os.environ.get("BOT_ALLOW_USER_ADDRESS") == "1",
                 switchboard_url=os.environ.get("SWITCHBOARD_URL", escalate.SWITCHBOARD))
    if not os.environ.get("EB_BOT_TOKEN"):
        print("Hinweis: EB_BOT_TOKEN fehlt" + (" (dry-run: Shop-Abfragen werden übersprungen)" if args.dry_run else ""))
        if not args.dry_run:
            return 2
    sh = shopmod.Shop(cfg.base_url, os.environ.get("EB_BOT_TOKEN", ""))
    mbox = mb.Mailbox(os.environ.get("IMAP_HOST", "mail.nichtagentur.at"), cfg.support_addr,
                      os.environ["MAIL_SUPPORT_PASS"], readonly=args.dry_run)
    try:
        if not args.dry_run:
            mbox.ensure_folders()
        deps = Deps(cfg=cfg, shop=sh, mailer=mb.Mailer(cfg.support_addr, os.environ["MAIL_SUPPORT_PASS"]), mbox=mbox,
                    ai=classify.openrouter_ai(os.environ["OPENROUTER_API_KEY"]),
                    post_json=lambda url, payload: shopmod.http_json("POST", url, payload))
        res = run_once(deps, dry_run=args.dry_run)
        print("%d Mail(s) verarbeitet." % len(res))
    finally:
        mbox.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
