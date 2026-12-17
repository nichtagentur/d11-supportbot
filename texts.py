"""Fixed texts (both Du and Sie) and small text helpers. No addresses are hard-coded here."""
import re

TICKET_RE = re.compile(r"T-\d{4}-\d{4}")

STATUS_DE = {
    "awaiting_payment": "wartet auf den Zahlungseingang",
    "paid": "bezahlt",
    "fulfilled": "durchgeführt",
    "cancelled": "storniert",
    "refunded": "storniert, der Betrag wurde zurückgebucht",
    "partially_refunded": "teilweise zurückgebucht",
}

HOURS_TEXT = "Montag bis Freitag, jeweils zwischen 9:00 und 17:00 Uhr"
BOOKING_TEXT = "Termine sind ab morgen für die nächsten 14 Tage (Montag bis Freitag) online buchbar"
PAYMENT_TEXT = "Bezahlt wird mit FranzPay oder per Banküberweisung (der Termin gilt bei Überweisung erst nach Zahlungseingang als bezahlt)"


def fes(cents):
    n = int(cents)
    return "%d,%02d FES" % (n // 100, n % 100)


def facts_text(catalog, base_url):
    lines = ["Angebote (Preise inkl. 20 % USt):"]
    for p in catalog.get("products", []):
        lines.append("- %s: %s Stunden, %s" % (p["name"], p["hours"], fes(p["price"])))
    lines.append("Zeiten: %s." % HOURS_TEXT)
    lines.append("%s." % BOOKING_TEXT)
    lines.append("%s." % PAYMENT_TEXT)
    lines.append("Buchungslink: %s" % base_url)
    return "\n".join(lines)


def receipt(ticket, anrede):
    if anrede == "du":
        return ("Hallo,\n\nvielen Dank für deine Nachricht. Deine Anfrage hat die Ticketnummer %s. "
                "Wir melden uns persönlich innerhalb eines Werktags bei dir.\n\nLiebe Grüße\nDein Elektrobefund-Support" % ticket)
    return ("Guten Tag,\n\nvielen Dank für Ihre Nachricht. Ihre Anfrage hat die Ticketnummer %s. "
            "Wir melden uns persönlich innerhalb eines Werktags bei Ihnen.\n\nFreundliche Grüße\nIhr Elektrobefund-Support" % ticket)


def refusal(ticket, anrede):
    if anrede == "du":
        return ("Hallo,\n\nzu dieser Buchung kann ich dir hier leider keine Auskunft geben, weil die Absenderadresse "
                "nicht zur Buchung passt. Bitte schreib uns von der Adresse, mit der du gebucht hast. Deine Ticketnummer: %s.\n\n"
                "Liebe Grüße\nDein Elektrobefund-Support" % ticket)
    return ("Guten Tag,\n\nzu dieser Buchung kann ich Ihnen hier leider keine Auskunft geben, weil die Absenderadresse "
            "nicht zur Buchung passt. Bitte schreiben Sie uns von der Adresse, mit der Sie gebucht haben. Ihre Ticketnummer: %s.\n\n"
            "Freundliche Grüße\nIhr Elektrobefund-Support" % ticket)


def status_reply(order, ticket, anrede, want_invoice, base_url):
    du = anrede == "du"
    status = STATUS_DE.get(order.get("status"), str(order.get("status")))
    lines = ["Hallo," if du else "Guten Tag,", ""]
    lines.append("%s Buchung Nr. %s ist %s." % ("deine" if du else "Ihre", order.get("number"), status))
    appt = (order.get("appointment") or {}).get("label")
    if appt:
        lines.append("Termin: %s." % appt)
    inv = (order.get("invoice") or {}).get("url")
    if inv:
        lines.append("Rechnung: %s" % inv)
    elif want_invoice:
        lines.append("Die Rechnung ist noch nicht erstellt.")
    lines += ["", "%s: %s" % ("Deine Ticketnummer" if du else "Ihre Ticketnummer", ticket), "",
              "Liebe Grüße" if du else "Freundliche Grüße", "Elektrobefund-Support"]
    return "\n".join(lines)


def with_ticket(draft, ticket, anrede):
    label = "Deine Ticketnummer" if anrede == "du" else "Ihre Ticketnummer"
    return "%s\n\n%s: %s" % (draft.strip(), label, ticket)


def tag_subject(subject, ticket):
    s = (subject or "").strip()
    tag = "[%s]" % ticket
    s = re.sub(r"^((re|aw|fwd?|wg)\s*:\s*)+", "", s, flags=re.I).strip()
    if tag in s:
        return "Re: %s" % s
    return "Re: %s %s" % (s, tag)


def ticket_from_subject(subject):
    m = re.search(r"\[(%s)\]" % TICKET_RE.pattern, subject or "")
    return m.group(1) if m else None
