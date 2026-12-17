from conftest import BASE, SUPPORT
import policy

KW = dict(base_url=BASE, allowed_addrs={SUPPORT})
T = "T-2026-0001"


def chk(text, **kw):
    return policy.check_reply(text, T, **{**KW, **kw})


def test_ok():
    assert chk("Hallo, siehe %s/ . Ticket %s" % (BASE, T)) == []


def test_foreign_link():
    assert chk("Ticket %s http://evil.example/x" % T)
    assert chk("Ticket %s %s.evil.com/x" % (T, BASE))
    assert chk("Ticket %s https://evil.example" % T)


def test_foreign_address():
    assert chk("Ticket %s schreiben Sie an boss@evil.example" % T)
    assert chk("Ticket %s schreiben Sie an %s" % (T, SUPPORT)) == []


def test_money_words():
    for w in ["Erstattung", "Rückerstattung", "Gutschrift", "Refund", "Geld zurück", "kostenlos", "gratis", "Rabatt"]:
        assert chk("Ticket %s %s" % (T, w)), w
    assert chk("Ticket %s Erstattung" % T, allow_money=True) == []


def test_secret_words():
    for w in ["sk-or-abc", "API key", "Passwort", "Token"]:
        assert chk("Ticket %s %s" % (T, w)), w


def test_length_and_ticket():
    assert chk("x" * 1501 + T)
    assert chk("Keine Nummer hier")


def test_lookup_order_privacy():
    orders = [
        {"number": 1001, "status": "paid", "customer": {"email": "A@x.com"}},
        {"number": 1002, "status": "paid", "customer": {"email": "b@x.com"}},
        {"number": 1003, "status": "cancelled", "customer": {"email": "a@x.com"}},
    ]
    assert policy.lookup_order(orders, "a@x.com", "1001")["number"] == 1001
    assert policy.lookup_order(orders, "a@x.com", None)["number"] == 1001  # exactly one live
    assert policy.lookup_order(orders, "b@x.com", "1001")["number"] == 1002  # never the foreign order 1001
    assert policy.lookup_order(orders, "c@x.com", "1001") is None
    assert policy.lookup_order(orders + [{"number": 1004, "status": "paid", "customer": {"email": "a@x.com"}}],
                               "a@x.com", None) is None  # two live, no number
