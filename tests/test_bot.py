import json
from datetime import datetime, timezone
import pytest
from conftest import make_mail, ai_json, FakeMailbox, BASE, SUPPORT, OWN, USER
import bot, escalate


def run(deps, mail, uid=1, dry=False):
    deps.mbox = FakeMailbox([(uid, mail)])
    return bot.run_once(deps, dry_run=dry)[0]


def test_frage_replied_with_ticket_and_headers(deps):
    d = run(deps, make_mail(subject="Preise?"))
    assert d["action"] == "reply"
    m = deps.mailer.sent[0]
    assert m["To"] == "kunde@example.com"
    assert m["Subject"] == "Re: Preise? [T-2026-0001]"
    assert m["Auto-Submitted"] == "auto-replied"
    assert m["In-Reply-To"] == "<m1@x>"
    assert "T-2026-0001" in m.get_content()
    assert (1, "Bot/Beantwortet") in deps.mbox.moves
    assert any(l["kind"] == "reply" and l["message_id"] for l in deps.shop.logs)


def test_subject_tag_not_doubled_in_reply(deps):
    run(deps, make_mail(subject="Re: Preise? [T-2026-0001]"))
    assert deps.mailer.sent[0]["Subject"].count("[T-2026-0001]") == 1


def test_auto_reply_ignored_no_mail(deps):
    d = run(deps, make_mail(subject="Automatische Antwort: x", Auto_Submitted="auto-replied"))
    assert d["action"] == "ignore" and not deps.mailer.sent
    assert deps.mbox.moves == [(1, "Bot/Ignoriert")]
    assert deps.shop.seen == set()


def test_own_address_loop(deps):
    d = run(deps, make_mail(frm=SUPPORT))
    assert d["action"] == "ignore" and not deps.mailer.sent


def test_user_address_is_customer_when_allowed(deps):
    deps.cfg.allow_user = True
    d = run(deps, make_mail(frm=USER))
    assert d["action"] == "reply"


def test_already_seen_never_answers_twice(deps):
    deps.shop.seen.add("<m1@x>")
    d = run(deps, make_mail())
    assert d["action"] == "seen" and not deps.mailer.sent
    assert deps.mbox.moves == [(1, "Bot/Beantwortet")]


def test_sender_rate_limit_silent_escalation(deps):
    ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    deps.shop.tickets_data = [{"customerEmail": "kunde@example.com", "events": [{"kind": "reply", "at": ms}] * 3}]
    d = run(deps, make_mail())
    assert d["action"] == "escalate-silent"
    assert not [m for m in deps.mailer.sent if m["To"] == "kunde@example.com"]
    assert deps.mbox.moves[-1][1] == "Bot/Eskaliert"
    assert deps.shop.notifies


def test_total_rate_limit(deps):
    ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    deps.shop.tickets_data = [{"customerEmail": "x@y.com", "events": [{"kind": "reply", "at": ms}] * 40}]
    d = run(deps, make_mail())
    assert d["action"] == "escalate-silent"


def test_duplicate_content_not_answered(deps):
    ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    h = bot.filters.content_hash("Preise?", "Was kostet ein Befund?")
    deps.shop.tickets_data = [{"number": "T-2026-0007", "customerEmail": "kunde@example.com",
                               "events": [{"kind": "note", "text": "hash:" + h, "at": ms}]}]
    d = run(deps, make_mail(subject="Preise?", mid="<dup@x>"))
    assert d["action"] == "duplicate" and not deps.mailer.sent
    assert any(l["number"] == "T-2026-0007" and l["kind"] == "note"
               and l["text"] == "Doppelte Anfrage, nicht erneut beantwortet" for l in deps.shop.logs)
    assert deps.mbox.moves == [(1, "Bot/Ignoriert")]


def test_hash_logged_on_new_ticket(deps):
    run(deps, make_mail(subject="Preise?"))
    assert any(l["kind"] == "note" and (l["text"] or "").startswith("hash:") for l in deps.shop.logs)


def test_ai_invalid_json_escalates(deps):
    deps.ai = lambda messages: "not json"
    d = run(deps, make_mail())
    assert d["action"] == "escalate"
    assert any("T-2026-0001" in m.get_content() for m in deps.mailer.sent if m["To"] == "kunde@example.com")


@pytest.mark.parametrize("kat", ["storno", "beschwerde", "termin_aendern", "sonstiges"])
def test_escalation_categories(deps, kat):
    deps.ai = ai_json(kategorie=kat)
    d = run(deps, make_mail(subject="Storno"))
    assert d["action"] == "escalate"
    to_rene = [m for m in deps.mailer.sent if m["To"] == OWN]
    assert len(to_rene) == 1 and "T-2026-0001" in to_rene[0]["Subject"] or "T-2026-0001" in to_rene[0].get_content()
    assert deps.shop.notifies and deps.shop.notifies[0][0].startswith("Support braucht dich: T-2026-0001")
    assert deps.mbox.moves[-1][1] == "Bot/Eskaliert"


def test_unsure_escalates(deps):
    deps.ai = ai_json(sicher="nein")
    assert run(deps, make_mail())["action"] == "escalate"


def test_spam_to_junk_no_reply(deps):
    deps.ai = ai_json(kategorie="spam")
    d = run(deps, make_mail())
    assert d["action"] == "spam" and not deps.mailer.sent
    assert deps.mbox.moves == [(1, "Junk")]


def test_policy_failure_escalates(deps):
    deps.ai = ai_json(antwortentwurf="Gerne erstatte ich Ihnen alles zurück: http://evil.example")
    d = run(deps, make_mail())
    assert d["action"] == "escalate"
    assert not [m for m in deps.mailer.sent if m["To"] == "kunde@example.com" and "evil" in m.get_content()]


def test_receipt_may_contain_money_text_but_checked(deps):
    deps.ai = ai_json(kategorie="storno")
    run(deps, make_mail())
    receipt = [m for m in deps.mailer.sent if m["To"] == "kunde@example.com"][0]
    assert "T-2026-0001" in receipt.get_content()


def test_status_only_for_matching_sender(deps):
    order = {"number": 1001, "status": "paid", "customer": {"email": "kunde@example.com"},
             "appointment": {"label": "Mo 21.12.2026, 09:00-11:00"},
             "invoice": {"number": "RE-1", "url": BASE + "/rechnung/ord_1?k=abc"}}
    deps.shop._orders = [order]
    deps.ai = ai_json(kategorie="status", buchungsnummer="1001")
    run(deps, make_mail(frm="kunde@example.com"))
    body = deps.mailer.sent[0].get_content()
    assert "21.12.2026" in body
    assert "Mo 21.12.2026" in body

    deps.mailer.sent.clear()
    deps.shop.seen.clear()
    d = run(deps, make_mail(frm="fremder@example.com", mid="<m2@x>"))
    body2 = deps.mailer.sent[0].get_content()
    assert "21.12.2026" not in body2 and "abc" not in body2 and "1001" not in body2


def test_rechnung_link_for_owner(deps):
    order = {"number": 1001, "status": "paid", "customer": {"email": "Kunde@Example.com"},
             "appointment": {"label": "x"}, "invoice": {"number": "RE-1", "url": BASE + "/rechnung/ord_1?k=abc"}}
    deps.shop._orders = [order]
    deps.ai = ai_json(kategorie="rechnung", buchungsnummer=None)
    run(deps, make_mail())
    assert BASE + "/rechnung/ord_1?k=abc" in deps.mailer.sent[0].get_content()


def test_du_form_used(deps):
    deps.ai = ai_json(kategorie="storno", anrede="du")
    run(deps, make_mail())
    receipt = [m for m in deps.mailer.sent if m["To"] == "kunde@example.com"][0].get_content()
    assert "deine" in receipt.lower() and "Ihre" not in receipt


def test_escalation_all_channels_even_if_one_raises(deps):
    calls = []
    deps.shop.fail_notify = True
    deps.post_json = lambda url, payload: calls.append((url, payload))
    res = escalate.escalate_to_rene(deps, "T-2026-0001", "kunde@example.com", "Hilfe", "storno", "Zusammenfassung", "Entwurf")
    assert res == {"mail": True, "push": False, "switchboard": True}
    assert calls and calls[0][1]["thread"] == "support-T-2026-0001" and calls[0][1]["to"] == "claude"
    assert [m for m in deps.mailer.sent if m["To"] == OWN]


def test_escalation_survives_mail_and_switchboard_failures(deps):
    deps.mailer.fail_for = OWN
    def boom(url, payload):
        raise RuntimeError("down")
    deps.post_json = boom
    res = escalate.escalate_to_rene(deps, "T-1", "a@b.c", "s", "storno", "z", "d")
    assert res == {"mail": False, "push": True, "switchboard": False}


def test_dry_run_changes_nothing(deps):
    d = run(deps, make_mail(), dry=True)
    assert d["action"] == "reply"
    assert not deps.mailer.sent and not deps.mbox.moves and not deps.shop.seen and not deps.shop.logs


def test_stop_date():
    assert bot.stopped(datetime(2026, 12, 18, 22, 0, tzinfo=timezone.utc)) is False  # 23:00 Vienna, still 18th
    assert bot.stopped(datetime(2026, 12, 18, 23, 30, tzinfo=timezone.utc)) is True  # 19th Vienna
    assert bot.stopped(datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)) is False


def test_main_exits_zero_after_stop(monkeypatch):
    monkeypatch.setattr(bot, "now_utc", lambda: datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert bot.main(["--once"]) == 0


def test_spam_over_limit_goes_to_junk_without_alarm(deps):
    ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    deps.shop.tickets_data = [{"customerEmail": "kunde@example.com", "events": [{"kind": "reply", "at": ms}] * 3}]
    deps.ai = ai_json(kategorie="spam")
    d = run(deps, make_mail())
    assert d["action"] == "spam" and not deps.shop.notifies and not deps.mailer.sent
