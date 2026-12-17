"""Escalation to René over three independent channels: mail, push, switchboard."""
import mailbox as mb

SWITCHBOARD = "https://d11-live.franzai.com/msg"


def escalate_to_rene(deps, ticket, sender, subject, category, summary, draft):
    cfg, res = deps.cfg, {}
    body = ("Ticket: %s\nKunde: %s\nBetreff: %s\nKategorie: %s\n\nZusammenfassung:\n%s\n\nAntwortvorschlag der KI:\n%s\n"
            % (ticket, sender, subject, category, summary, draft or "(keiner)"))
    try:
        deps.mailer.send(mb.build_message(cfg.support_addr, cfg.own_addr, "Support braucht dich: %s - %s" % (ticket, subject[:80]),
                                          body, auto="auto-generated"))
        res["mail"] = True
    except Exception as e:
        deps.log("Eskalation Mail fehlgeschlagen: %s" % type(e).__name__)
        res["mail"] = False
    short = "%s: %s (%s)" % (category, subject[:60], summary[:100])
    try:
        deps.shop.notify("Support braucht dich: %s" % ticket, short, {"ticket": ticket})
        res["push"] = True
    except Exception as e:
        deps.log("Eskalation Push fehlgeschlagen: %s" % type(e).__name__)
        res["push"] = False
    try:
        deps.post_json(cfg.switchboard_url, {"from": "supportbot", "to": "claude",
                                              "text": "Support-Ticket %s braucht René: %s" % (ticket, short),
                                              "thread": "support-%s" % ticket})
        res["switchboard"] = True
    except Exception as e:
        deps.log("Eskalation Switchboard fehlgeschlagen: %s" % type(e).__name__)
        res["switchboard"] = False
    return res
