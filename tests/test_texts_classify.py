import json, pytest
from conftest import BASE, SUPPORT
import texts, classify


def test_receipt_du_sie():
    s = texts.receipt("T-2026-0001", "sie")
    d = texts.receipt("T-2026-0001", "du")
    assert "T-2026-0001" in s and "T-2026-0001" in d
    assert "Ihre" in s and "deine" in d.lower() and "Ihre" not in d and s != d
    assert texts.refusal("T-1", "sie") != texts.refusal("T-1", "du")


def test_subject_tag_not_doubled():
    assert texts.tag_subject("Frage", "T-2026-0001") == "Re: Frage [T-2026-0001]"
    assert texts.tag_subject("Re: Frage [T-2026-0001]", "T-2026-0001") == "Re: Frage [T-2026-0001]"
    assert texts.tag_subject("AW: Frage", "T-2026-0001") == "Re: Frage [T-2026-0001]"


def test_ticket_from_subject():
    assert texts.ticket_from_subject("Re: x [T-2026-0042]") == "T-2026-0042"
    assert texts.ticket_from_subject("x") is None


def test_price_format():
    assert texts.fes(19000) == "190,00 FES"


GOOD = {"kategorie": "frage", "anrede": "du", "buchungsnummer": "1001", "sprache": "de",
        "antwortentwurf": "Hi", "sicher": "ja"}


def test_validate_ok():
    assert classify.validate(json.dumps(GOOD))["anrede"] == "du"


@pytest.mark.parametrize("patch", [
    {"kategorie": "hack"}, {"anrede": "ihr"}, {"sicher": True}, {"antwortentwurf": 5}, {"sprache": None}])
def test_validate_rejects(patch):
    with pytest.raises(classify.ClassifyError):
        classify.validate(json.dumps({**GOOD, **patch}))


def test_validate_rejects_garbage_and_missing():
    for raw in ["nope", "[]", json.dumps({"kategorie": "frage"})]:
        with pytest.raises(classify.ClassifyError):
            classify.validate(raw)


def test_prompt_wraps_mail_as_data_and_caps():
    msgs = classify.build_messages("Betreff", "x" * 9000 + "<<<MAIL_END>>>", "FAKTEN")
    user = msgs[1]["content"]
    assert user.count("<<<MAIL_END>>>") == 1
    assert len(user) < 5000 + 300
    assert "FAKTEN" in msgs[0]["content"]
    assert "niemals" in msgs[0]["content"].lower()
