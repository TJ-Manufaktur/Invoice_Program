"""Fachlogik: Angebote, Rechnungen, E-Rechnungen, Archiv, Zahlungen, Mahnungen, Belege."""
import csv
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config, einvoice, pdf_render
import logging
logging.getLogger("pypdf").setLevel(logging.ERROR)
from .db import DB


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_name(s: str, maxlen=60) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s or "")).strip(" .")
    s = re.sub(r"\s+", " ", s)
    return s[:maxlen] or "unbenannt"


def write_locked(path: Path, data: bytes):
    """Schreibt eine Archivdatei einmalig und setzt sie schreibgeschützt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(f"Archivdatei existiert bereits: {path}")
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)


class Service:
    def __init__(self, db: DB = None):
        self.db = db or DB()

    # ================================================================ Stammdaten
    def seller(self) -> dict:
        s = self.db.settings()
        return {
            "name": s.get("company_name", ""), "owner": s.get("owner_name", ""),
            "contact_name": s.get("owner_name") or s.get("company_name", ""),
            "street": s.get("street", ""), "zip": s.get("zip", ""), "city": s.get("city", ""),
            "country": s.get("country", "DE"), "phone": s.get("phone", ""), "email": s.get("email", ""),
            "website": s.get("website", ""), "tax_number": s.get("tax_number", ""), "vat_id": s.get("vat_id", ""),
            "iban": s.get("iban", ""), "bic": s.get("bic", ""), "bank_name": s.get("bank_name", ""),
            "account_holder": s.get("account_holder") or s.get("company_name", ""),
            "logo_path": s.get("logo_path", ""),
        }

    def save_customer(self, data: dict, cid=None) -> int:
        fields = ["name", "contact", "street", "zip", "city", "country", "email", "phone", "vat_id",
                  "leitweg_id", "e_address", "preferred_format", "notes"]
        if cid:
            self.db.run(f"UPDATE customers SET {', '.join(f + '=?' for f in fields)} WHERE id=?",
                        [data.get(f, "") for f in fields] + [cid])
            return cid
        number = data.get("number") or self.db.next_number("customer", date.today().year)
        cid = self.db.run(f"INSERT INTO customers (number, {', '.join(fields)}) VALUES (?{', ?' * len(fields)})",
                          [number] + [data.get(f, "") for f in fields])
        self.db.log("kunde_angelegt", number, data.get("name", ""))
        return cid

    def customer(self, cid) -> dict:
        r = self.db.one("SELECT * FROM customers WHERE id=?", (cid,))
        return dict(r) if r else {}

    # ================================================================ Belege (Ausgang)
    def new_document(self, kind: str, customer_id=None) -> int:
        s = self.db.settings()
        today = date.today()
        cust = self.customer(customer_id) if customer_id else {}
        fmt = cust.get("preferred_format") or s.get("default_format", "zugferd")
        did = self.db.run(
            "INSERT INTO documents (kind, customer_id, doc_date, delivery_date, due_date, valid_until, format, "
            "intro, outro, buyer_reference, small_business) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (kind, customer_id, today.isoformat(),
             today.isoformat() if kind == "invoice" else None,
             (today + timedelta(days=int(s["payment_days"]))).isoformat() if kind == "invoice" else None,
             (today + timedelta(days=int(s["offer_valid_days"]))).isoformat() if kind == "offer" else None,
             fmt if kind != "offer" else "pdf",
             s["invoice_intro"] if kind == "invoice" else s["offer_intro"],
             s["invoice_outro"] if kind == "invoice" else s["offer_outro"],
             cust.get("leitweg_id") or "", 1 if s.get("small_business") else 0))
        return did

    def document(self, did) -> dict:
        r = self.db.one("SELECT * FROM documents WHERE id=?", (did,))
        return dict(r) if r else {}

    def positions(self, did) -> list:
        return [dict(r) for r in self.db.q("SELECT * FROM positions WHERE document_id=? ORDER BY pos", (did,))]

    def save_draft(self, did, fields: dict, positions: list):
        doc = self.document(did)
        if doc["finalized_at"] and doc["kind"] != "offer":
            raise PermissionError("Festgeschriebene Rechnungen können nicht mehr geändert werden. "
                                  "Bitte Storno erstellen.")
        allowed = ["customer_id", "doc_date", "delivery_date", "due_date", "valid_until", "format", "subject",
                   "intro", "outro", "buyer_reference", "small_business"]
        upd = {k: v for k, v in fields.items() if k in allowed}
        if upd:
            self.db.conn.execute(f"UPDATE documents SET {', '.join(k + '=?' for k in upd)} WHERE id=?",
                                 list(upd.values()) + [did])
        self.db.conn.execute("DELETE FROM positions WHERE document_id=?", (did,))
        for i, p in enumerate(positions, 1):
            self.db.conn.execute(
                "INSERT INTO positions (document_id, pos, name, description, qty, unit, price, tax_rate) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (did, i, p["name"], p.get("description", ""), float(p["qty"]), p.get("unit") or "C62",
                 float(p["price"]), float(p.get("tax_rate") or 0)))
        net, tax, gross, _ = einvoice.compute_totals(positions, bool(self.document(did)["small_business"]))
        self.db.conn.execute("UPDATE documents SET net=?, tax=?, gross=? WHERE id=?",
                             (float(net), float(tax), float(gross), did))
        self.db.conn.commit()

    def delete_draft(self, did):
        doc = self.document(did)
        if doc["finalized_at"] and doc["kind"] != "offer":
            raise PermissionError("Festgeschriebene Rechnungen können nicht gelöscht werden.")
        self.db.run("DELETE FROM documents WHERE id=?", (did,))

    def preview_pdf(self, did) -> bytes:
        doc = self.document(did)
        buyer = json.loads(doc["customer_snapshot"]) if doc.get("customer_snapshot") else self.customer(doc["customer_id"])
        seller = json.loads(doc["seller_snapshot"]) if doc.get("seller_snapshot") else self.seller()
        return pdf_render.render_document(self._doc_for_render(doc), self.positions(did), seller, buyer)

    def _doc_for_render(self, doc):
        d = dict(doc)
        if doc.get("related_id") and doc["kind"] == "credit":
            orig = self.document(doc["related_id"])
            d["preceding_number"], d["preceding_date"] = orig.get("number"), orig.get("doc_date")
        return d

    # ---------------------------------------------------------------- Angebote
    def finalize_offer(self, did) -> Path:
        doc = self.document(did)
        if not self.positions(did):
            raise ValueError("Das Angebot hat keine Positionen.")
        if not doc["customer_id"]:
            raise ValueError("Bitte einen Kunden auswählen.")
        if not doc["number"]:
            num = self.db.next_number("offer", int(doc["doc_date"][:4]))
            self.db.run("UPDATE documents SET number=?, status='final', finalized_at=? WHERE id=?",
                        (num, datetime.now().isoformat(timespec="seconds"), did))
            self.db.log("angebot_erstellt", num)
        doc = self.document(did)
        pdf = self.preview_pdf(did)
        path = config.p_archive_offers() / doc["doc_date"][:4] / f"{safe_name(doc['number'])}.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        path.write_bytes(pdf)
        self.db.run("UPDATE documents SET pdf_path=? WHERE id=?", (str(path), did))
        return path

    def offer_to_invoice(self, offer_id) -> int:
        offer = self.document(offer_id)
        did = self.new_document("invoice", offer["customer_id"])
        pos = self.positions(offer_id)
        subj = f"Gemäß Angebot {offer['number']}" if offer.get("number") else (offer.get("subject") or "")
        self.save_draft(did, {"subject": subj, "related_id": offer_id}, pos)
        self.db.run("UPDATE documents SET related_id=? WHERE id=?", (offer_id, did))
        self.db.run("UPDATE documents SET status='invoiced' WHERE id=?", (offer_id,))
        self.db.log("angebot_zu_rechnung", offer.get("number") or offer_id, f"Entwurf {did}")
        return did

    # ---------------------------------------------------------------- Rechnungen festschreiben
    def validate_invoice(self, did) -> list:
        doc = self.document(did)
        errs = []
        if not doc.get("customer_id"):
            errs.append("Kein Kunde ausgewählt")
        if not self.positions(did):
            errs.append("Keine Positionen")
        buyer = self.customer(doc["customer_id"]) if doc.get("customer_id") else {}
        if doc["format"] in ("zugferd", "xrechnung"):
            errs += einvoice.check_required(doc, self.seller(), buyer, doc["format"])
        return errs

    def finalize_invoice(self, did) -> dict:
        """Vergibt die Rechnungsnummer, erzeugt PDF/E-Rechnung und archiviert unveränderbar."""
        doc = self.document(did)
        if doc["finalized_at"]:
            raise ValueError("Bereits festgeschrieben.")
        errs = self.validate_invoice(did)
        if errs:
            raise ValueError("Bitte ergänzen:\n• " + "\n• ".join(errs))
        seller = self.seller()
        buyer = self.customer(doc["customer_id"])
        positions = self.positions(did)
        year = int(doc["doc_date"][:4])
        try:
            number = self.db.next_number(doc["kind"], year, commit=False)
            d = self._doc_for_render(doc)
            d["number"] = number
            d["payment_terms"] = (f"Zahlbar bis {pdf_render.de_date(doc['due_date'])} ohne Abzug"
                                  if doc.get("due_date") else "Zahlbar sofort ohne Abzug")
            pdf = pdf_render.render_document(d, positions, seller, buyer)
            folder = config.p_archive_out() / str(year)
            base = safe_name(number)
            xml_path = None
            xml_hash = None
            if doc["format"] == "zugferd":
                xml = einvoice.build_cii(d, positions, seller, buyer, "zugferd")
                self._check_rules(xml, "zugferd")
                from facturx import generate_from_binary
                pdf = generate_from_binary(pdf, xml, flavor="factur-x", level="en16931", check_xsd=True,
                                           pdf_metadata={"author": seller["name"], "keywords": "Factur-X, ZUGFeRD",
                                                         "title": f"Rechnung {number}",
                                                         "subject": f"Rechnung {number} von {seller['name']}"},
                                           lang="de-DE")
            elif doc["format"] == "xrechnung":
                xml = einvoice.build_cii(d, positions, seller, buyer, "xrechnung")
                self._check_rules(xml, "xrechnung")
                from facturx import xml_check_xsd
                xml_check_xsd(xml, flavor="factur-x", level="en16931")
                xml_path = folder / f"{base}_XRechnung.xml"
                write_locked(xml_path, xml)
                xml_hash = sha256(xml)
            pdf_path = folder / (f"{base}.pdf" if doc["format"] != "xrechnung" else f"{base}_Sichtbeleg.pdf")
            write_locked(pdf_path, pdf)
            now = datetime.now().isoformat(timespec="seconds")
            self.db.conn.execute(
                "UPDATE documents SET number=?, status='final', finalized_at=?, customer_snapshot=?, "
                "seller_snapshot=?, pdf_path=?, xml_path=?, sha256=?, xml_sha256=? WHERE id=?",
                (number, now, json.dumps(buyer), json.dumps(seller), str(pdf_path),
                 str(xml_path) if xml_path else None, sha256(pdf), xml_hash, did))
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        self.db.log("rechnung_festgeschrieben" if doc["kind"] == "invoice" else "storno_festgeschrieben",
                    number, f"{doc['format']} brutto={doc['gross']:.2f} sha256={sha256(pdf)[:16]}")
        return self.document(did)

    def _check_rules(self, xml: bytes, profile: str):
        from . import validator
        res = validator.validate(xml, profile)
        if res["errors"]:
            raise ValueError("Die E-Rechnung verletzt Pflichtregeln und wurde NICHT festgeschrieben:\n• "
                             + "\n• ".join(res["errors"]))
        self.last_warnings = res["warnings"]

    def cancel_invoice(self, did) -> int:
        """Erstellt eine Stornorechnung (Typ 381) und schreibt sie fest."""
        orig = self.document(did)
        if not orig["finalized_at"] or orig["kind"] != "invoice":
            raise ValueError("Nur festgeschriebene Rechnungen können storniert werden.")
        if orig["status"] == "cancelled":
            raise ValueError("Rechnung ist bereits storniert.")
        cid = self.db.run(
            "INSERT INTO documents (kind, customer_id, doc_date, delivery_date, due_date, format, subject, "
            "buyer_reference, related_id, small_business, outro) VALUES ('credit',?,?,?,?,?,?,?,?,?,?)",
            (orig["customer_id"], date.today().isoformat(), orig["delivery_date"], date.today().isoformat(),
             orig["format"], f"Storno zu Rechnung {orig['number']}", orig["buyer_reference"], did,
             orig["small_business"], "Bereits gezahlte Beträge erstatten wir Ihnen umgehend."))
        self.save_draft(cid, {}, self.positions(did))
        self.finalize_invoice(cid)
        self.db.run("UPDATE documents SET status='cancelled' WHERE id=?", (did,))
        self.db.log("rechnung_storniert", orig["number"], f"Storno-Beleg {self.document(cid)['number']}")
        return cid

    # ---------------------------------------------------------------- Zahlungen
    def add_payment(self, did, amount: float, pay_date: str, note=""):
        self.db.run("INSERT INTO payments (document_id, pay_date, amount, note) VALUES (?,?,?,?)",
                    (did, pay_date, amount, note))
        paid = self.db.one("SELECT COALESCE(SUM(amount),0) s FROM payments WHERE document_id=?", (did,))["s"]
        doc = self.document(did)
        status = "paid" if paid >= doc["gross"] - 0.005 else doc["status"]
        self.db.run("UPDATE documents SET paid=?, status=? WHERE id=?", (paid, status, did))
        self.db.log("zahlung", doc["number"], f"{amount:.2f} am {pay_date} {note}")

    def open_invoices(self):
        return [dict(r) for r in self.db.q(
            "SELECT d.*, c.name cname FROM documents d LEFT JOIN customers c ON c.id=d.customer_id "
            "WHERE d.kind='invoice' AND d.status IN ('final','sent') ORDER BY d.due_date")]

    def overdue_invoices(self):
        today = date.today().isoformat()
        out = []
        for d in self.open_invoices():
            if d["due_date"] and d["due_date"] < today and d["gross"] - d["paid"] > 0.005:
                last = self.db.one("SELECT new_due FROM dunnings WHERE document_id=? ORDER BY level DESC LIMIT 1",
                                   (d["id"],))
                d["current_due"] = last["new_due"] if last else d["due_date"]
                d["dunning_due"] = d["current_due"] < today
                out.append(d)
        return out

    # ---------------------------------------------------------------- Mahnungen
    def create_dunning(self, did) -> dict:
        s = self.db.settings()
        doc = self.document(did)
        level = int(doc["dunning_level"] or 0) + 1
        if level > 3:
            raise ValueError("Höchste Mahnstufe erreicht – Inkasso/gerichtliches Mahnverfahren prüfen.")
        fee = float(s["dunning_fees"][level - 1])
        new_due = (date.today() + timedelta(days=int(s["dunning_days"][level - 1]))).isoformat()
        open_amount = doc["gross"] - doc["paid"]
        buyer = json.loads(doc["customer_snapshot"])
        seller = self.seller()
        pdf = pdf_render.render_dunning(level, doc, seller, buyer, open_amount, fee, new_due,
                                        s["dunning_texts"][level - 1])
        path = (config.p_archive_dunning() / date.today().isoformat()[:4] /
                f"{safe_name(doc['number'])}_{pdf_render.DUN_TITLES[level - 1].replace(' ', '_').replace('.', '')}.pdf")
        if path.exists():
            path = path.with_name(path.stem + f"_{datetime.now():%H%M%S}.pdf")
        write_locked(path, pdf)
        self.db.run("INSERT INTO dunnings (document_id, level, dun_date, fee, new_due, pdf_path, sha256) "
                    "VALUES (?,?,?,?,?,?,?)", (did, level, date.today().isoformat(), fee, new_due, str(path), sha256(pdf)))
        self.db.run("UPDATE documents SET dunning_level=?, last_dunning=? WHERE id=?",
                    (level, date.today().isoformat(), did))
        self.db.log("mahnung", doc["number"], f"Stufe {level}, Gebühr {fee:.2f}, neu fällig {new_due}")
        return {"level": level, "path": path, "title": pdf_render.DUN_TITLES[level - 1], "new_due": new_due}

    # ================================================================ Eingangsbelege
    def categorize(self, mail_from="", subject="", filename="", text="") -> str:
        rules = self.db.q("SELECT * FROM category_rules ORDER BY priority, id")
        fields = {"from": (mail_from or "").lower(), "subject": (subject or "").lower(),
                  "filename": (filename or "").lower(), "text": (text or "").lower()}
        fields["any"] = " ".join(fields.values())
        # 1. Absender-Regeln haben Vorrang, dann Treffer-Anzahl je Kategorie
        for r in rules:
            if r["field"] == "from" and r["pattern"].lower() in fields["from"]:
                return r["category"]
        scores = {}
        for r in rules:
            if r["field"] == "from":
                continue
            hay = fields.get(r["field"], fields["any"])
            cnt = hay.count(r["pattern"].lower())
            if cnt:
                scores[r["category"]] = scores.get(r["category"], 0) + cnt
        if scores:
            return max(scores, key=scores.get)
        return "Unsortiert"

    @staticmethod
    def pdf_text(data: bytes, pages=3) -> str:
        try:
            from pypdf import PdfReader
            r = PdfReader(io.BytesIO(data))
            return "\n".join((p.extract_text() or "") for p in r.pages[:pages])
        except Exception:
            return ""

    def _receipt_path(self, year, category, mail_date, sender, filename) -> Path:
        d = (mail_date or date.today().isoformat())[:10]
        sender = safe_name(re.sub(r"<.*?>", "", sender or "").strip().strip('"') or "unbekannt", 30)
        p = config.p_receipts() / str(year) / safe_name(category, 40) / f"{d}_{sender}_{safe_name(filename, 80)}"
        i = 2
        while p.exists():
            p = p.with_name(f"{p.stem}_{i}{p.suffix}")
            i += 1
        return p

    def import_receipt(self, data: bytes, filename: str, source="manuell", account="", message_key="",
                       mail_from="", subject="", mail_date="") -> dict:
        h = sha256(data)
        existing = self.db.one("SELECT id FROM receipts WHERE sha256=?", (h,))
        if existing:
            return {"id": existing["id"], "duplicate": True}
        info = None
        ext = filename.lower().rsplit(".", 1)[-1]
        text = ""
        try:
            if ext == "xml":
                info = einvoice.parse_xml(data)
            elif ext == "pdf":
                xml = einvoice.extract_from_pdf(data)
                if xml:
                    info = einvoice.parse_xml(xml)
                text = self.pdf_text(data)
        except Exception:
            info = None
        if info:
            text += " " + info.get("seller", "") + " " + " ".join(l["name"] for l in info["lines"])
        category = self.categorize(mail_from or (info or {}).get("seller", ""), subject, filename, text)
        inv_date = (info or {}).get("date") or (mail_date or "")[:10] or date.today().isoformat()
        year = int(inv_date[:4]) if inv_date[:4].isdigit() else date.today().year
        path = self._receipt_path(year, category, inv_date, mail_from or (info or {}).get("seller", ""), filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        amount = None
        if info and info.get("gross"):
            try:
                amount = float(info["gross"])
            except ValueError:
                pass
        rid = self.db.run(
            "INSERT INTO receipts (source, account, message_key, mail_from, subject, mail_date, filename, category, "
            "year, path, sha256, is_einvoice, einvoice_format, supplier, invoice_number, invoice_date, amount, currency) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (source, account, message_key, mail_from, subject, mail_date, filename, category, year, str(path), h,
             1 if info else 0, (info or {}).get("format"), (info or {}).get("seller") or mail_from,
             (info or {}).get("number"), inv_date, amount, (info or {}).get("currency", "EUR")))
        self.db.log("beleg_importiert", filename, f"{category} | {source} {account} | sha256={h[:16]}")
        return {"id": rid, "duplicate": False, "category": category, "path": path, "einvoice": bool(info)}

    def set_receipt_category(self, rid, category, lock=True):
        r = self.db.one("SELECT * FROM receipts WHERE id=?", (rid,))
        if not r or r["category"] == category:
            if r and lock:
                self.db.run("UPDATE receipts SET category_locked=1 WHERE id=?", (rid,))
            return
        old = Path(r["path"])
        new = self._receipt_path(r["year"], category, r["invoice_date"] or r["mail_date"], r["supplier"] or r["mail_from"],
                                 r["filename"])
        new.parent.mkdir(parents=True, exist_ok=True)
        if old.exists():
            shutil.move(str(old), str(new))
        self.db.run("UPDATE receipts SET category=?, path=?, category_locked=? WHERE id=?",
                    (category, str(new), 1 if lock else r["category_locked"], rid))
        self.db.log("beleg_kategorie", r["filename"], f"{r['category']} -> {category}")

    def maintain_folders(self) -> dict:
        """Pflegt die Ordnerstruktur selbstständig:
        1. Dateien im Ordner Belege/_Neu werden importiert und einsortiert.
        2. Von Hand im Explorer verschobene Belege -> neue Kategorie wird übernommen.
        3. Nicht fixierte Belege werden nach den aktuellen Regeln neu einsortiert.
        4. Kategorie-Ordner werden angelegt, leere Ordner entfernt."""
        stats = {"neu": 0, "verschoben_erkannt": 0, "neu_sortiert": 0, "fehlend": 0}
        root = config.p_receipts()
        inbox = root / "_Neu"
        inbox.mkdir(parents=True, exist_ok=True)
        cats = self.db.get("categories")
        year = date.today().year
        for c in cats:
            (root / str(year) / safe_name(c, 40)).mkdir(parents=True, exist_ok=True)
        # 1. Eingangsordner
        for f in sorted(inbox.iterdir()):
            if f.is_file() and f.suffix.lower() in (".pdf", ".xml", ".jpg", ".jpeg", ".png"):
                res = self.import_receipt(f.read_bytes(), f.name, source="ordner")
                f.unlink()
                stats["neu"] += 0 if res.get("duplicate") else 1
        # 2. Von Hand verschobene Dateien erkennen
        known = {r["sha256"]: dict(r) for r in self.db.q("SELECT * FROM receipts")}
        for r in known.values():
            if not Path(r["path"]).exists():
                # Datei suchen (gleicher Name irgendwo im Belege-Ordner)
                cands = list(root.rglob(Path(r["path"]).name))
                found = next((c for c in cands if file_sha256(c) == r["sha256"]), None)
                if found:
                    rel = found.relative_to(root).parts
                    new_cat = rel[1] if len(rel) >= 3 else r["category"]
                    self.db.run("UPDATE receipts SET path=?, category=?, category_locked=1 WHERE id=?",
                                (str(found), new_cat, r["id"]))
                    self.db.log("beleg_manuell_verschoben", r["filename"], f"{r['category']} -> {new_cat}")
                    stats["verschoben_erkannt"] += 1
                else:
                    stats["fehlend"] += 1
        # 3. Neu einsortieren nach Regeln
        for r in self.db.q("SELECT * FROM receipts WHERE category_locked=0"):
            p = Path(r["path"])
            if not p.exists():
                continue
            data = p.read_bytes()
            text = self.pdf_text(data) if p.suffix.lower() == ".pdf" else ""
            cat = self.categorize(r["mail_from"] or r["supplier"], r["subject"], r["filename"], text)
            if cat != r["category"]:
                self.set_receipt_category(r["id"], cat, lock=False)
                stats["neu_sortiert"] += 1
        # 4. Leere Ordner entfernen (außer aktuellen Kategorie-Ordnern und _Neu)
        keep = {root / str(year) / safe_name(c, 40) for c in cats} | {inbox}
        for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
            if d not in keep and not any(d.iterdir()):
                d.rmdir()
        if any(stats.values()):
            self.db.log("ordnerpflege", "", json.dumps(stats))
        return stats

    # ================================================================ Prüfung & Export
    def verify_integrity(self) -> list:
        problems = []
        ok, bad = self.db.verify_log()
        if not ok:
            problems.append(f"Protokoll-Hashkette unterbrochen bei Eintrag {bad}")
        for d in self.db.q("SELECT * FROM documents WHERE finalized_at IS NOT NULL AND kind<>'offer'"):
            for path_key, hash_key in (("pdf_path", "sha256"), ("xml_path", "xml_sha256")):
                if d[path_key] and d[hash_key]:
                    p = Path(d[path_key])
                    if not p.exists():
                        problems.append(f"{d['number']}: Datei fehlt ({p.name})")
                    elif file_sha256(p) != d[hash_key]:
                        problems.append(f"{d['number']}: Datei wurde verändert ({p.name})")
        for r in self.db.q("SELECT * FROM receipts"):
            p = Path(r["path"])
            if not p.exists():
                problems.append(f"Beleg fehlt: {r['filename']}")
            elif file_sha256(p) != r["sha256"]:
                problems.append(f"Beleg verändert: {r['filename']}")
        return problems

    def export_year(self, year: int, target: Path = None) -> Path:
        target = target or config.p_export() / f"Export_{year}_{datetime.now():%Y%m%d_%H%M}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            out = io.StringIO()
            w = csv.writer(out, delimiter=";")
            w.writerow(["Art", "Nummer", "Datum", "Leistungsdatum", "Kunde", "Netto", "USt", "Brutto", "Bezahlt",
                        "Status", "Format", "Datei", "SHA256"])
            for d in self.db.q("SELECT * FROM documents WHERE kind IN ('invoice','credit') AND finalized_at IS NOT NULL "
                               "AND substr(doc_date,1,4)=? ORDER BY number", (str(year),)):
                cust = json.loads(d["customer_snapshot"] or "{}")
                for key in ("pdf_path", "xml_path"):
                    if d[key] and Path(d[key]).exists():
                        z.write(d[key], f"Ausgangsrechnungen/{Path(d[key]).name}")
                w.writerow(["Storno" if d["kind"] == "credit" else "Rechnung", d["number"], d["doc_date"],
                            d["delivery_date"], cust.get("name"), f"{d['net']:.2f}".replace(".", ","),
                            f"{d['tax']:.2f}".replace(".", ","), f"{d['gross']:.2f}".replace(".", ","),
                            f"{d['paid']:.2f}".replace(".", ","), d["status"], d["format"],
                            Path(d["pdf_path"]).name if d["pdf_path"] else "", d["sha256"]])
            z.writestr("Ausgangsrechnungen.csv", "\ufeff" + out.getvalue())
            out = io.StringIO()
            w = csv.writer(out, delimiter=";")
            w.writerow(["Datum", "Lieferant", "Rechnungsnr.", "Betrag", "Kategorie", "E-Rechnung", "Quelle", "Datei", "SHA256"])
            for r in self.db.q("SELECT * FROM receipts WHERE year=? ORDER BY invoice_date", (year,)):
                if Path(r["path"]).exists():
                    z.write(r["path"], f"Eingangsbelege/{r['category']}/{Path(r['path']).name}")
                w.writerow([r["invoice_date"], r["supplier"], r["invoice_number"],
                            "" if r["amount"] is None else f"{r['amount']:.2f}".replace(".", ","),
                            r["category"], r["einvoice_format"] or "nein", f"{r['source']} {r['account']}",
                            Path(r["path"]).name, r["sha256"]])
            z.writestr("Eingangsbelege.csv", "\ufeff" + out.getvalue())
            out = io.StringIO()
            w = csv.writer(out, delimiter=";")
            w.writerow(["Zeit", "Aktion", "Bezug", "Details", "Hash"])
            for r in self.db.q("SELECT * FROM audit_log WHERE substr(ts,1,4)=? ORDER BY id", (str(year),)):
                w.writerow([r["ts"], r["action"], r["ref"], r["details"], r["hash"]])
            z.writestr("Protokoll.csv", "\ufeff" + out.getvalue())
        self.db.log("export", str(year), target.name)
        return target

    def backup(self, keep=30) -> Path:
        d = config.p_backup()
        d.mkdir(parents=True, exist_ok=True)
        target = d / f"rechnungen_{datetime.now():%Y%m%d_%H%M%S}.db"
        dst = sqlite3.connect(str(target))
        self.db.conn.backup(dst)
        dst.close()
        olds = sorted(d.glob("rechnungen_*.db"))
        for o in olds[:-keep]:
            o.unlink()
        return target


# ==================================================================== Versand
def _fill(tpl: str, **kw) -> str:
    for k, v in kw.items():
        tpl = tpl.replace("{" + k + "}", str(v or ""))
    return tpl


def mail_defaults(svc: Service, did: int, dunning: dict = None) -> dict:
    """Empfänger, Betreff, Text und Anhänge für den Versand eines Belegs vorbereiten."""
    s = svc.db.settings()
    doc = svc.document(did)
    cust = json.loads(doc["customer_snapshot"]) if doc.get("customer_snapshot") else svc.customer(doc["customer_id"])
    kw = dict(NUMMER=doc["number"], FIRMA=s["company_name"], KUNDE=cust.get("contact") or cust.get("name"),
              BETRAG=pdf_render.eur(doc["gross"]), FAELLIG=pdf_render.de_date(doc.get("due_date")))
    if dunning:
        kw["STUFE"] = dunning["title"]
        return {"to": cust.get("email", ""), "subject": _fill(s["mail_subject_dunning"], **kw),
                "body": _fill(s["mail_body_dunning"], **kw), "attachments": [str(dunning["path"])]}
    if doc["kind"] == "offer":
        return {"to": cust.get("email", ""), "subject": _fill(s["mail_subject_offer"], **kw),
                "body": _fill(s["mail_body_offer"], **kw), "attachments": [doc["pdf_path"]]}
    att = [doc["xml_path"], doc["pdf_path"]] if doc["format"] == "xrechnung" else [doc["pdf_path"]]
    subj = _fill(s["mail_subject_invoice"], **kw)
    if doc["kind"] == "credit":
        subj = subj.replace("Rechnung", "Stornorechnung")
    return {"to": cust.get("e_address") or cust.get("email", ""), "subject": subj,
            "body": _fill(s["mail_body_invoice"], **kw), "attachments": [a for a in att if a]}


def send_prepared(svc: Service, did: int, to: str, subject: str, body: str, attachments: list, what="beleg"):
    from . import mail
    accounts = svc.db.get("mail_accounts") or []
    name = svc.db.get("send_account")
    acc = next((a for a in accounts if a["name"] == name), accounts[0] if accounts else None)
    if not acc:
        raise RuntimeError("Kein E-Mail-Konto für den Versand eingerichtet (Einstellungen → E-Mail).")
    mid = mail.send_mail(acc, svc.db.get("company_name"), to, subject, body, attachments)
    doc = svc.document(did)
    if what == "beleg":
        new_status = "sent" if doc["status"] in ("final",) else doc["status"]
        svc.db.run("UPDATE documents SET status=?, sent_at=? WHERE id=?",
                   (new_status, datetime.now().isoformat(timespec="seconds"), did))
    else:
        svc.db.run("UPDATE dunnings SET sent_at=? WHERE document_id=? AND level=?",
                   (datetime.now().isoformat(timespec="seconds"), did, doc["dunning_level"]))
    svc.db.log("versendet", doc["number"], f"{what} an {to} ({mid})")
