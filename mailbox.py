"""IMAP reading/moving (imaplib) and sending through the HTTPS mail API (urllib)."""
import base64
import email
import imaplib
import urllib.parse
import urllib.request
from email import policy
from email.message import EmailMessage
from email.utils import make_msgid

FOLDERS = ("Bot/Beantwortet", "Bot/Eskaliert", "Bot/Ignoriert")
API = "https://mail-api.nichtagentur.at/v1/mailboxes/%s/send?%s"


class Mailbox:
    def __init__(self, host, user, password, port=993, readonly=False):
        self.readonly = readonly
        self.c = imaplib.IMAP4_SSL(host, port, timeout=60)
        self.c.login(user, password)
        typ, data = self.c.list()
        self.delim = "/"
        for line in data or []:
            parts = line.decode(errors="replace").split('"')
            if len(parts) >= 3:
                self.delim = parts[1]
                break
        self.caps = self.c.capabilities

    def _name(self, folder):
        return '"%s"' % folder.replace("/", self.delim)

    def ensure_folders(self):
        return  # folders are fixed on this server ("[CANNOT] Folders are fixed")
        typ, data = self.c.list()
        names = {d.decode(errors="replace").rsplit(" ", 1)[-1].strip('"') for d in data or [] if d}
        for f in ("Bot",) + FOLDERS:
            name = f.replace("/", self.delim)
            if name not in names:
                self.c.create(self._name(f))
                self.c.subscribe(self._name(f))

    def fetch_inbox(self):
        self.c.select("INBOX", readonly=self.readonly)
        typ, data = self.c.uid("SEARCH", None, "ALL")
        out = []
        for uid in (data[0] or b"").split():
            typ, parts = self.c.uid("FETCH", uid, "(BODY.PEEK[])")
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if raw:
                out.append((uid.decode(), email.message_from_bytes(raw, policy=policy.default)))
        return out

    def move(self, uid, folder):
        """The server has fixed folders (INBOX, Archive, Junk, ...): handled mails go to Archive. Never raises."""
        try:
            self._move(uid, target_folder(folder))
        except Exception as e:
            print("Verschieben fehlgeschlagen (uid=%s): %s" % (uid, type(e).__name__))

    def _move(self, uid, folder):
        dest = self._name(folder)
        if "MOVE" in self.caps:
            typ, _ = self.c.uid("MOVE", uid, dest)
            if typ == "OK":
                return
        typ, _ = self.c.uid("COPY", uid, dest)
        if typ != "OK":
            raise RuntimeError("COPY fehlgeschlagen")
        self.c.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
        self.c.expunge()

    def close(self):
        try:
            self.c.logout()
        except Exception:
            pass


def target_folder(folder):
    return "Archive" if folder.startswith("Bot/") else folder


class Mailer:
    def __init__(self, address, password):
        self.address, self.password = address, password

    def send(self, msg):
        to = str(msg["To"])
        q = urllib.parse.urlencode({"from": self.address, "to": to})
        url = API % (self.address.split("@")[0], q)
        auth = base64.b64encode(("%s:%s" % (self.address, self.password)).encode()).decode()
        req = urllib.request.Request(url, data=msg.as_bytes(), method="POST", headers={
            "Authorization": "Basic " + auth, "Content-Type": "message/rfc822", "User-Agent": "d11-supportbot/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()
        return str(msg["Message-ID"])


def build_message(frm, to, subject, body, in_reply_to=None, references=None, auto="auto-replied"):
    m = EmailMessage()
    m["From"] = frm
    m["To"] = to
    m["Subject"] = subject
    m["Message-ID"] = make_msgid(domain=frm.split("@")[-1])
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = " ".join(list(references or []) + [in_reply_to])
    m["Auto-Submitted"] = auto
    m.set_content(body, charset="utf-8")
    return m
