"""E-Mail: Postfächer (Strato, Gmail, beliebiges IMAP) nach Rechnungen durchsuchen und
Rechnungen/Angebote/Mahnungen per SMTP versenden. Postfächer werden nur gelesen (read-only)."""
import email
import imaplib
import re
import smtplib
import ssl
import time
from datetime import date, datetime, timedelta
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parsedate_to_datetime
from pathlib import Path

KEYRING_SERVICE = "TJ-Rechnungen"

PRESETS = {
    "strato": {"imap_host": "imap.strato.de", "imap_port": 993, "smtp_host": "smtp.strato.de", "smtp_port": 465},
    "gmail": {"imap_host": "imap.gmail.com", "imap_port": 993, "smtp_host": "smtp.gmail.com", "smtp_port": 465},
    "imap": {"imap_host": "", "imap_port": 993, "smtp_host": "", "smtp_port": 465},
}
SKIP_ATTACHMENTS = ["agb", "widerruf", "datenschutz", "terms", "conditions", "privacy", "revocation",
                    "newsletter", "katalog", "flyer"]


# ---------------------------------------------------------------- Passwörter (Windows-Anmeldeinformationen)
def get_password(acc) -> str:
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, f"{acc['name']}:{acc['user']}") or ""
    except Exception:
        return ""


def set_password(acc, password):
    import keyring
    keyring.set_password(KEYRING_SERVICE, f"{acc['name']}:{acc['user']}", password)


def _dh(s) -> str:
    try:
        return str(make_header(decode_header(s or "")))
    except Exception:
        return s or ""


# ---------------------------------------------------------------- IMAP
def connect_imap(acc) -> imaplib.IMAP4_SSL:
    pw = get_password(acc)
    if not pw:
        raise RuntimeError(f"Kein Passwort für {acc['name']} hinterlegt (Einstellungen → E-Mail).")
    m = imaplib.IMAP4_SSL(acc["imap_host"], int(acc.get("imap_port") or 993),
                          ssl_context=ssl.create_default_context(), timeout=60)
    m.login(acc["user"], pw)
    return m


def test_account(acc) -> str:
    m = connect_imap(acc)
    typ, folders = m.list()
    m.logout()
    smtp_info = ""
    try:
        s = _smtp(acc)
        s.quit()
        smtp_info = " Versand (SMTP) ok."
    except Exception as e:
        smtp_info = f" Versand (SMTP) fehlgeschlagen: {e}"
    return f"Verbindung ok – {len(folders or [])} Ordner gefunden.{smtp_info}"


def _list_folders(m):
    typ, data = m.list()
    out = []
    for raw in data or []:
        line = raw.decode(errors="ignore") if isinstance(raw, bytes) else str(raw)
        mt = re.match(r'\((?P<flags>[^)]*)\) "?(?P<delim>[^"]*)"? (?P<name>.+)', line)
        if mt:
            out.append((mt.group("flags"), mt.group("name").strip().strip('"')))
    return out


def _scan_folders(m, acc):
    if acc.get("folders"):
        return acc["folders"]
    folders = _list_folders(m)
    if acc.get("kind") == "gmail":
        allm = [n for f, n in folders if "\\All" in f]
        return allm[:1] or ["INBOX"]
    # Standard: Posteingang + Unterordner, ohne Papierkorb/Spam/Entwürfe/Gesendet
    skip = ("\\Trash", "\\Junk", "\\Drafts", "\\Sent", "\\Noselect")
    names = [n for f, n in folders if not any(s in f for s in skip)
             and not re.search(r"(spam|trash|papierkorb|junk|entw|draft|gesendet|sent)", n, re.I)]
    return names or ["INBOX"]


def _q(name):
    return '"' + name.replace('"', '\\"') + '"'


def _attachment_parts(msg):
    for part in msg.walk():
        if part.is_multipart():
            continue
        fn = part.get_filename()
        ctype = part.get_content_type()
        if fn:
            fn = _dh(fn)
        if not fn and ctype in ("application/pdf", "application/xml", "text/xml"):
            fn = "rechnung.pdf" if ctype == "application/pdf" else "rechnung.xml"
        if not fn:
            continue
        low = fn.lower()
        if not (low.endswith(".pdf") or low.endswith(".xml")):
            continue
        if any(s in low for s in SKIP_ATTACHMENTS):
            continue
        data = part.get_payload(decode=True)
        if data:
            yield fn, data


def scan_account(service, acc, progress=None, days=None) -> dict:
    """Durchsucht ein Postfach nach Rechnungs-Mails und importiert die Anhänge."""
    db = service.db
    keywords = [k.lower() for k in db.get("scan_keywords")]
    last_scan = (db.get("mail_last_scan") or {}).get(acc["name"])
    days = days or int(db.get("mail_scan_days") or 365)
    since = date.today() - timedelta(days=days)
    if last_scan:
        since = max(since, date.fromisoformat(last_scan) - timedelta(days=3))
    stats = {"gepruefte_mails": 0, "neue_belege": 0, "duplikate": 0, "fehler": 0}
    m = connect_imap(acc)
    try:
        for folder in _scan_folders(m, acc):
            typ, _ = m.select(_q(folder), readonly=True)
            if typ != "OK":
                continue
            if acc.get("kind") == "gmail":
                kw = " OR ".join(keywords)
                raw = f'has:attachment (filename:pdf OR filename:xml) after:{since:%Y/%m/%d} ({kw})'
                m.literal = raw.encode("utf-8")
                typ, data = m.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
            else:
                typ, data = m.uid("SEARCH", None, "SINCE", since.strftime("%d-%b-%Y"))
            uids = (data[0] or b"").split()
            if progress:
                progress(f"{acc['name']}: {folder} – {len(uids)} Mails werden geprüft …")
            for i in range(0, len(uids), 50):
                batch = uids[i:i + 50]
                typ, resp = m.uid("FETCH", b",".join(batch),
                                  "(UID BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])")
                candidates = []
                for item in resp:
                    if not isinstance(item, tuple):
                        continue
                    meta = item[0].decode(errors="ignore")
                    uid = re.search(r"UID (\d+)", meta)
                    if not uid:
                        continue
                    hdr = email.message_from_bytes(item[1])
                    msgid = (hdr.get("Message-ID") or f"{folder}:{uid.group(1)}").strip()
                    stats["gepruefte_mails"] += 1
                    if db.one("SELECT 1 FROM processed_mails WHERE account=? AND message_key=?",
                              (acc["name"], msgid)):
                        continue
                    bs = meta.lower()
                    has_att = ('"pdf"' in bs or '"xml"' in bs or ".pdf" in bs or ".xml" in bs)
                    if not has_att:
                        continue
                    subj = _dh(hdr.get("Subject")).lower()
                    frm = _dh(hdr.get("From")).lower()
                    names = " ".join(re.findall(r'"([^"]+\.(?:pdf|xml))"', bs))
                    if acc.get("kind") == "gmail" or any(k in subj or k in names or k in frm for k in keywords):
                        candidates.append((uid.group(1), msgid))
                for uid, msgid in candidates:
                    try:
                        typ, full = m.uid("FETCH", uid, "(BODY.PEEK[])")
                        raw = next(x[1] for x in full if isinstance(x, tuple))
                        msg = email.message_from_bytes(raw)
                        try:
                            mdate = parsedate_to_datetime(msg.get("Date")).date().isoformat()
                        except Exception:
                            mdate = date.today().isoformat()
                        for fn, data in _attachment_parts(msg):
                            res = service.import_receipt(
                                data, fn, source="mail", account=acc["name"], message_key=msgid,
                                mail_from=_dh(msg.get("From")), subject=_dh(msg.get("Subject")), mail_date=mdate)
                            stats["duplikate" if res.get("duplicate") else "neue_belege"] += 1
                        db.run("INSERT OR IGNORE INTO processed_mails VALUES (?,?,?)",
                               (acc["name"], msgid, datetime.now().isoformat(timespec="seconds")))
                    except Exception:
                        stats["fehler"] += 1
    finally:
        try:
            m.logout()
        except Exception:
            pass
    ls = db.get("mail_last_scan") or {}
    ls[acc["name"]] = date.today().isoformat()
    db.set("mail_last_scan", ls)
    db.log("postfach_durchsucht", acc["name"], str(stats))
    return stats


def scan_all(service, progress=None) -> dict:
    total = {}
    for acc in service.db.get("mail_accounts") or []:
        if not acc.get("active", True):
            continue
        try:
            st = scan_account(service, acc, progress)
        except Exception as e:
            st = {"fehler_text": str(e)}
        total[acc["name"]] = st
    return total


# ---------------------------------------------------------------- Versand
def _smtp(acc):
    pw = get_password(acc)
    port = int(acc.get("smtp_port") or 465)
    if port == 465:
        s = smtplib.SMTP_SSL(acc["smtp_host"], port, context=ssl.create_default_context(), timeout=60)
    else:
        s = smtplib.SMTP(acc["smtp_host"], port, timeout=60)
        s.starttls(context=ssl.create_default_context())
    s.login(acc["user"], pw)
    return s


def send_mail(acc, sender_name, to, subject, body, attachments, cc=None, bcc_self=False) -> str:
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, acc["user"]))
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=acc["user"].split("@")[-1])
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg.set_content(body)
    for p in attachments:
        p = Path(p)
        data = p.read_bytes()
        if p.suffix.lower() == ".pdf":
            msg.add_attachment(data, maintype="application", subtype="pdf", filename=p.name)
        elif p.suffix.lower() == ".xml":
            msg.add_attachment(data, maintype="application", subtype="xml", filename=p.name)
        else:
            msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=p.name)
    rcpts = [a.strip() for a in (to + "," + (cc or "")).split(",") if a.strip()]
    if bcc_self:
        rcpts.append(acc["user"])
    s = _smtp(acc)
    s.send_message(msg, to_addrs=rcpts)
    s.quit()
    # Kopie in "Gesendet" ablegen (best effort, Gmail macht das selbst)
    if acc.get("kind") != "gmail":
        try:
            m = connect_imap(acc)
            sent = next((n for f, n in _list_folders(m) if "\\Sent" in f), None)
            if sent:
                m.append(_q(sent), "\\Seen", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
            m.logout()
        except Exception:
            pass
    return msg["Message-ID"]
