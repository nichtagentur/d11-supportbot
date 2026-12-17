"""Shop admin API client (stdlib only)."""
import json
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE = "https://d11-elektrobefund.nichtagentur.workers.dev"
UA = "d11-supportbot/1.0"


def http_json(method, url, payload=None, token=None, timeout=30):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode()
    except urllib.error.HTTPError as e:
        raise RuntimeError("HTTP %s bei %s" % (e.code, urllib.parse.urlparse(url).path)) from None
    return json.loads(body) if body else {}


class Shop:
    def __init__(self, base_url, token):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _req(self, method, path, payload=None):
        return http_json(method, self.base_url + path, payload, self.token)

    def catalog(self):
        return self._req("GET", "/api/catalog")

    def orders(self):
        return self._req("GET", "/api/admin/orders").get("orders", [])

    def register_ticket(self, message_id, frm, subject, in_reply_to=None, references=None, ticket_number=None):
        body = {"messageId": message_id, "from": frm, "subject": subject}
        if in_reply_to:
            body["inReplyTo"] = in_reply_to
        if references:
            body["references"] = references
        if ticket_number:
            body["ticketNumber"] = ticket_number
        return self._req("POST", "/api/admin/tickets", body)

    def log(self, number, kind, category=None, text=None, status=None, message_id=None):
        body = {"kind": kind}
        for k, v in (("category", category), ("text", (text or None) and text[:2000]), ("status", status), ("messageId", message_id)):
            if v:
                body[k] = v
        return self._req("POST", "/api/admin/tickets/%s/log" % number, body)

    def tickets(self, from_=None):
        q = "?from=" + urllib.parse.quote(from_) if from_ else ""
        return self._req("GET", "/api/admin/tickets" + q).get("tickets", [])

    def notify(self, title, body, data=None):
        return self._req("POST", "/api/admin/notify", {"title": title, "body": body, "data": data or {}})
