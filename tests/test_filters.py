from datetime import datetime, timezone
from conftest import make_mail, SUPPORT, OWN, USER
import filters

OWNS = {SUPPORT, OWN, USER}


def test_plain_mail_not_auto():
    assert filters.auto_reason(make_mail(), OWNS) is None


def test_auto_submitted_header():
    assert filters.auto_reason(make_mail(Auto_Submitted="auto-replied"), OWNS)
    assert filters.auto_reason(make_mail(Auto_Submitted="no"), OWNS) is None


def test_precedence_listid_autoreply_headers():
    assert filters.auto_reason(make_mail(Precedence="bulk"), OWNS)
    assert filters.auto_reason(make_mail(Precedence="junk"), OWNS)
    assert filters.auto_reason(make_mail(List_Id="<x.list>"), OWNS)
    assert filters.auto_reason(make_mail(X_Autoreply="yes"), OWNS)
    assert filters.auto_reason(make_mail(X_Autorespond="yes"), OWNS)


def test_subject_patterns():
    for s in ["Abwesenheit bis 7.1.", "Out of Office", "Automatische Antwort: x", "Autoreply: x"]:
        assert filters.auto_reason(make_mail(subject=s), OWNS), s


def test_robot_senders():
    for f in ["mailer-daemon@x.com", "Postmaster <postmaster@x.com>", "noreply@x.com", "no-reply@x.com"]:
        assert filters.auto_reason(make_mail(frm=f), OWNS), f


def test_own_address_loop():
    assert filters.auto_reason(make_mail(frm=SUPPORT), OWNS)
    assert filters.auto_reason(make_mail(frm="Bot <%s>" % OWN.upper()), OWNS)


def test_rate_limits():
    now = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    ms = int(now.timestamp() * 1000)
    old = ms - 3 * 86400 * 1000
    t = lambda n: {"events": [{"kind": "reply", "at": ms}] * n}
    today = filters.vienna_today(now)
    assert not filters.sender_limit_reached([t(2)], today)
    assert filters.sender_limit_reached([t(2), t(1)], today)
    assert not filters.sender_limit_reached([{"events": [{"kind": "reply", "at": old}] * 5}], today)
    assert filters.total_limit_reached([t(40)], today)
    assert not filters.total_limit_reached([t(39)], today)


def test_duplicate_hash_normalizes_quotes_and_re():
    a = filters.content_hash("Frage", "Hallo\n\n Wie  viel?\n> altes zitat")
    b = filters.content_hash("AW: Re: FRAGE", "hallo wie viel?")
    assert a == b
    assert a != filters.content_hash("Frage", "anderer text")


def test_find_duplicate_window():
    now_ms = 1_800_000_000_000
    t = {"number": "T-1", "events": [{"kind": "note", "text": "hash:abc", "at": now_ms - 3600_000}]}
    assert filters.find_duplicate([t], "abc", now_ms)["number"] == "T-1"
    assert filters.find_duplicate([t], "abc", now_ms + 25 * 3600_000) is None
    assert filters.find_duplicate([t], "zzz", now_ms) is None


def test_mails_before_go_live_are_left_alone():
    from email.message import EmailMessage
    from datetime import datetime, timezone
    import filters
    old, new, nodate = EmailMessage(), EmailMessage(), EmailMessage()
    old["Date"] = "Thu, 17 Dec 2026 10:00:00 +0100"
    new["Date"] = "Thu, 17 Dec 2026 14:30:00 +0100"
    go_live = datetime(2026, 12, 17, 12, 45, tzinfo=timezone.utc)  # 13:45 Vienna
    assert filters.before_go_live(old, go_live) is True
    assert filters.before_go_live(new, go_live) is False
    assert filters.before_go_live(nodate, go_live) is False


def test_fixed_server_folders_are_used():
    import mailbox as mb
    assert mb.target_folder("Bot/Beantwortet") == "Archive"
    assert mb.target_folder("Bot/Eskaliert") == "Archive"
    assert mb.target_folder("Bot/Ignoriert") == "Archive"
    assert mb.target_folder("Junk") == "Junk"
