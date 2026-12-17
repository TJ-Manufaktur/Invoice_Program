"""SQLite-Datenbank: Schema, Einstellungen, Nummernkreise und Protokoll."""
import hashlib
import json
import sqlite3
from datetime import datetime

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY, number TEXT UNIQUE, name TEXT NOT NULL, contact TEXT,
    street TEXT, zip TEXT, city TEXT, country TEXT DEFAULT 'DE',
    email TEXT, phone TEXT, vat_id TEXT, leitweg_id TEXT,
    e_address TEXT, preferred_format TEXT DEFAULT 'zugferd', notes TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT,
    unit TEXT DEFAULT 'C62', price REAL DEFAULT 0, tax_rate REAL DEFAULT 19);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                -- offer | invoice | credit
    number TEXT,                       -- erst beim Festschreiben vergeben
    customer_id INTEGER REFERENCES customers(id),
    customer_snapshot TEXT,            -- Kundendaten zum Zeitpunkt der Festschreibung
    seller_snapshot TEXT,
    doc_date TEXT, delivery_date TEXT, due_date TEXT, valid_until TEXT,
    status TEXT DEFAULT 'draft',       -- draft|final|sent|paid|cancelled|accepted|rejected|invoiced
    format TEXT DEFAULT 'zugferd',     -- zugferd | xrechnung | pdf
    subject TEXT, intro TEXT, outro TEXT, buyer_reference TEXT,
    related_id INTEGER,                -- Angebot -> Rechnung, Storno -> Rechnung
    small_business INTEGER DEFAULT 1,
    net REAL DEFAULT 0, tax REAL DEFAULT 0, gross REAL DEFAULT 0,
    paid REAL DEFAULT 0, dunning_level INTEGER DEFAULT 0, last_dunning TEXT,
    pdf_path TEXT, xml_path TEXT, sha256 TEXT, xml_sha256 TEXT,
    finalized_at TEXT, sent_at TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY, document_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
    pos INTEGER, name TEXT, description TEXT, qty REAL, unit TEXT, price REAL, tax_rate REAL);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY, document_id INTEGER REFERENCES documents(id),
    pay_date TEXT, amount REAL, note TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS dunnings (
    id INTEGER PRIMARY KEY, document_id INTEGER REFERENCES documents(id),
    level INTEGER, dun_date TEXT, fee REAL, new_due TEXT, pdf_path TEXT, sha256 TEXT, sent_at TEXT);

CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY, source TEXT, account TEXT, message_key TEXT,
    mail_from TEXT, subject TEXT, mail_date TEXT, filename TEXT,
    category TEXT, year INTEGER, path TEXT, sha256 TEXT UNIQUE,
    is_einvoice INTEGER DEFAULT 0, einvoice_format TEXT,
    supplier TEXT, invoice_number TEXT, invoice_date TEXT, amount REAL, currency TEXT,
    category_locked INTEGER DEFAULT 0, note TEXT,
    created TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS processed_mails (account TEXT, message_key TEXT, ts TEXT,
    PRIMARY KEY (account, message_key));

CREATE TABLE IF NOT EXISTS category_rules (
    id INTEGER PRIMARY KEY, category TEXT, field TEXT, pattern TEXT, priority INTEGER DEFAULT 100);

CREATE TABLE IF NOT EXISTS sequences (kind TEXT, year INTEGER, last INTEGER, PRIMARY KEY(kind, year));

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY, ts TEXT, action TEXT, ref TEXT, details TEXT, prev_hash TEXT, hash TEXT);

-- GoBD: festgeschriebene Belege dürfen inhaltlich nicht mehr geändert werden
CREATE TRIGGER IF NOT EXISTS lock_positions_upd BEFORE UPDATE ON positions
WHEN (SELECT status FROM documents WHERE id = OLD.document_id) <> 'draft'
  AND (SELECT kind FROM documents WHERE id = OLD.document_id) <> 'offer'
BEGIN SELECT RAISE(ABORT, 'Festgeschriebener Beleg kann nicht geändert werden'); END;

CREATE TRIGGER IF NOT EXISTS lock_positions_del BEFORE DELETE ON positions
WHEN (SELECT status FROM documents WHERE id = OLD.document_id) <> 'draft'
  AND (SELECT kind FROM documents WHERE id = OLD.document_id) <> 'offer'
BEGIN SELECT RAISE(ABORT, 'Festgeschriebener Beleg kann nicht geändert werden'); END;

CREATE TRIGGER IF NOT EXISTS lock_positions_ins BEFORE INSERT ON positions
WHEN (SELECT status FROM documents WHERE id = NEW.document_id) <> 'draft'
  AND (SELECT kind FROM documents WHERE id = NEW.document_id) <> 'offer'
BEGIN SELECT RAISE(ABORT, 'Festgeschriebener Beleg kann nicht geändert werden'); END;

CREATE TRIGGER IF NOT EXISTS lock_documents BEFORE UPDATE OF number, customer_snapshot,
    seller_snapshot, doc_date, delivery_date, net, tax, gross, sha256, xml_sha256, kind
    ON documents WHEN OLD.finalized_at IS NOT NULL AND OLD.kind <> 'offer'
BEGIN SELECT RAISE(ABORT, 'Festgeschriebener Beleg kann nicht geändert werden'); END;

CREATE TRIGGER IF NOT EXISTS lock_documents_del BEFORE DELETE ON documents
WHEN OLD.finalized_at IS NOT NULL AND OLD.kind <> 'offer'
BEGIN SELECT RAISE(ABORT, 'Festgeschriebene Belege können nicht gelöscht werden'); END;

CREATE TRIGGER IF NOT EXISTS lock_audit_upd BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'Protokoll ist unveränderbar'); END;
CREATE TRIGGER IF NOT EXISTS lock_audit_del BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'Protokoll ist unveränderbar'); END;
"""

DEFAULT_SETTINGS = {
    "company_name": "TJ Manufaktur",
    "owner_name": "",
    "street": "", "zip": "", "city": "", "country": "DE",
    "phone": "", "email": "", "website": "tj-manufaktur.de",
    "tax_number": "",            # Steuernummer (Pflicht bei Kleinunternehmern)
    "vat_id": "",                # USt-IdNr. (falls vorhanden)
    "small_business": True,      # Kleinunternehmer nach § 19 UStG
    "bank_name": "", "iban": "", "bic": "", "account_holder": "",
    "payment_days": 14,
    "offer_valid_days": 30,
    "invoice_number_format": "RE-{YYYY}-{NNNN}",
    "offer_number_format": "AN-{YYYY}-{NNNN}",
    "credit_number_format": "GS-{YYYY}-{NNNN}",
    "customer_number_format": "K-{NNNN}",
    "default_format": "zugferd",
    "invoice_intro": "vielen Dank für Ihren Auftrag. Wir berechnen Ihnen folgende Leistungen:",
    "invoice_outro": "Bitte überweisen Sie den Rechnungsbetrag bis zum {DUE} unter Angabe der Rechnungsnummer.",
    "offer_intro": "vielen Dank für Ihre Anfrage. Gerne bieten wir Ihnen an:",
    "offer_outro": "Wir freuen uns auf Ihren Auftrag.",
    "logo_path": "",
    "dunning_fees": [0, 5, 10],
    "dunning_days": [7, 7, 7],
    "dunning_texts": [
        "sicher haben Sie es nur übersehen: Zu der unten genannten Rechnung konnten wir noch keinen Zahlungseingang feststellen. Bitte überweisen Sie den offenen Betrag bis zum {DUE}.",
        "leider konnten wir trotz unserer Zahlungserinnerung noch keinen Zahlungseingang feststellen. Bitte überweisen Sie den offenen Betrag zuzüglich Mahngebühr bis zum {DUE}.",
        "trotz mehrfacher Erinnerung ist die unten genannte Rechnung weiterhin offen. Wir fordern Sie letztmalig auf, den Gesamtbetrag bis zum {DUE} zu begleichen. Danach werden wir die Forderung ohne weitere Ankündigung an ein Inkassounternehmen übergeben bzw. gerichtlich geltend machen.",
    ],
    "mail_accounts": [],        # [{name, kind: strato|gmail|imap, user, imap_host, imap_port, smtp_host, smtp_port, folders, active}]
    "send_account": "",
    "mail_scan_days": 365,
    "auto_scan_minutes": 60,
    "auto_update_check": True,
    "theme": "system",
    "scan_keywords": ["rechnung", "invoice", "beleg", "quittung", "receipt", "gutschrift", "zahlungsbestätigung", "bestellbestätigung"],
    "categories": ["Filament", "Ersatzteile", "Werkzeug & Maschinen", "Versand & Verpackung",
                   "Software & Abos", "Büro & Telefon", "Privat", "Unsortiert"],
    "mail_subject_invoice": "Rechnung {NUMMER} von {FIRMA}",
    "mail_body_invoice": "Hallo {KUNDE},\n\nanbei erhalten Sie unsere Rechnung {NUMMER} über {BETRAG}.\nZahlbar bis {FAELLIG}.\n\nViele Grüße\n{FIRMA}",
    "mail_subject_offer": "Angebot {NUMMER} von {FIRMA}",
    "mail_body_offer": "Hallo {KUNDE},\n\nanbei erhalten Sie unser Angebot {NUMMER}.\n\nViele Grüße\n{FIRMA}",
    "mail_subject_dunning": "{STUFE} zu Rechnung {NUMMER}",
    "mail_body_dunning": "Hallo {KUNDE},\n\nanbei erhalten Sie unsere {STUFE} zur Rechnung {NUMMER}.\n\nViele Grüße\n{FIRMA}",
}

DEFAULT_RULES = [
    # (Kategorie, Feld, Suchbegriff)  Feld: from | subject | text | any
    ("Filament", "any", "filament"), ("Filament", "any", "prusament"), ("Filament", "any", "polymaker"),
    ("Filament", "any", "extrudr"), ("Filament", "any", "sunlu"), ("Filament", "any", "esun"),
    ("Filament", "any", "petg"), ("Filament", "any", " pla "), ("Filament", "any", "pla+"),
    ("Filament", "any", "asa "), ("Filament", "any", "tpu"), ("Filament", "from", "dasfilament"),
    ("Filament", "from", "3djake"), ("Filament", "any", "spule"),
    ("Ersatzteile", "any", "ersatzteil"), ("Ersatzteile", "any", "nozzle"), ("Ersatzteile", "any", "düse"),
    ("Ersatzteile", "any", "hotend"), ("Ersatzteile", "any", "extruder"), ("Ersatzteile", "any", "druckbett"),
    ("Ersatzteile", "any", "build plate"), ("Ersatzteile", "any", "heizbett"), ("Ersatzteile", "any", "riemen"),
    ("Ersatzteile", "any", "kugellager"), ("Ersatzteile", "any", "spare part"),
    ("Versand & Verpackung", "from", "dhl"), ("Versand & Verpackung", "from", "hermes"),
    ("Versand & Verpackung", "from", "dpd"), ("Versand & Verpackung", "from", "gls"),
    ("Versand & Verpackung", "any", "versandkarton"), ("Versand & Verpackung", "any", "internetmarke"),
    ("Software & Abos", "any", "abonnement"), ("Software & Abos", "any", "subscription"),
    ("Software & Abos", "from", "autodesk"), ("Software & Abos", "from", "adobe"),
    ("Software & Abos", "from", "strato"), ("Software & Abos", "from", "anthropic"),
    ("Büro & Telefon", "from", "telekom"), ("Büro & Telefon", "from", "vodafone"), ("Büro & Telefon", "from", "o2"),
]


class DB:
    def __init__(self, path=None):
        self.path = str(path or config.db_path())
        self.conn = sqlite3.connect(self.path, detect_types=0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._init_defaults()

    # ---------- Grundfunktionen ----------
    def q(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def run(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur.lastrowid

    def _init_defaults(self):
        if self.one("SELECT COUNT(*) c FROM settings")["c"] == 0:
            for k, v in DEFAULT_SETTINGS.items():
                self.conn.execute("INSERT INTO settings VALUES (?, ?)", (k, json.dumps(v)))
            for cat, field, pat in DEFAULT_RULES:
                self.conn.execute("INSERT INTO category_rules (category, field, pattern) VALUES (?,?,?)",
                                  (cat, field, pat))
            self.conn.commit()
            self.log("init", "", "Datenbank angelegt")
        else:  # neue Einstellungen aus Updates ergänzen
            for k, v in DEFAULT_SETTINGS.items():
                self.conn.execute("INSERT OR IGNORE INTO settings VALUES (?, ?)", (k, json.dumps(v)))
            self.conn.commit()

    # ---------- Einstellungen ----------
    def get(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(r["value"]) if r else default

    def set(self, key, value):
        self.run("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))

    def settings(self) -> dict:
        return {r["key"]: json.loads(r["value"]) for r in self.q("SELECT * FROM settings")}

    # ---------- Nummernkreise ----------
    def next_number(self, kind: str, year: int, commit: bool = True) -> str:
        fmt_key = {"invoice": "invoice_number_format", "offer": "offer_number_format",
                   "credit": "credit_number_format", "customer": "customer_number_format"}[kind]
        fmt = self.get(fmt_key)
        seq_year = year if "{YYYY}" in fmt or "{YY}" in fmt else 0
        # Gutschriften/Stornos teilen sich keinen Kreis mit Rechnungen
        row = self.one("SELECT last FROM sequences WHERE kind=? AND year=?", (kind, seq_year))
        n = (row["last"] if row else 0) + 1
        self.conn.execute("INSERT OR REPLACE INTO sequences VALUES (?,?,?)", (kind, seq_year, n))
        if commit:
            self.conn.commit()
        out = fmt.replace("{YYYY}", str(year)).replace("{YY}", str(year)[2:])
        import re
        m = re.search(r"\{(N+)\}", out)
        if m:
            out = out.replace(m.group(0), str(n).zfill(len(m.group(1))))
        return out

    # ---------- Protokoll (Hash-Kette, GoBD-Nachvollziehbarkeit) ----------
    def log(self, action, ref, details=""):
        prev = self.one("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1")
        prev_hash = prev["hash"] if prev else "0" * 64
        ts = datetime.now().isoformat(timespec="seconds")
        h = hashlib.sha256(f"{prev_hash}|{ts}|{action}|{ref}|{details}".encode()).hexdigest()
        self.run("INSERT INTO audit_log (ts, action, ref, details, prev_hash, hash) VALUES (?,?,?,?,?,?)",
                 (ts, action, str(ref), details, prev_hash, h))

    def verify_log(self):
        prev_hash = "0" * 64
        for r in self.q("SELECT * FROM audit_log ORDER BY id"):
            h = hashlib.sha256(f"{prev_hash}|{r['ts']}|{r['action']}|{r['ref']}|{r['details']}".encode()).hexdigest()
            if r["prev_hash"] != prev_hash or r["hash"] != h:
                return False, r["id"]
            prev_hash = r["hash"]
        return True, None
