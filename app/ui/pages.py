"""Die einzelnen Seiten der Anwendung."""
import json
from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QVBoxLayout, QWidget)

from .. import config, einvoice
from .common import (FORMAT_DE, STATUS_DE, FormDialog, Worker, ask, button, de_date, de_money, error, fill_table,
                     h1, info, make_table, open_path, selected_id, selected_ids)
from .dialogs import ITEM_FIELDS, DocumentEditor, HtmlDialog, edit_customer, send_flow


class Page(QWidget):
    title = ""

    def __init__(self, svc, main):
        super().__init__()
        self.svc, self.main = svc, main
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 14, 18, 14)
        self.lay.addWidget(h1(self.title))

    def refresh(self):
        pass

    def toolbar(self, *widgets):
        row = QHBoxLayout()
        for w in widgets:
            if w == "stretch":
                row.addStretch()
            else:
                row.addWidget(w)
        self.lay.addLayout(row)
        return row


# ====================================================================== Übersicht
class DashboardPage(Page):
    title = "Übersicht"

    def __init__(self, svc, main):
        super().__init__(svc, main)
        self.grid = QGridLayout()
        self.kpis = []
        for i in range(6):
            lb = QLabel()
            lb.setObjectName("kpi")
            lb.setTextFormat(Qt.RichText)
            self.grid.addWidget(lb, i // 3, i % 3)
            self.kpis.append(lb)
        self.lay.addLayout(self.grid)
        self.toolbar(button("+ Neue Rechnung", lambda: main.go("invoices", "new"), primary=True),
                     button("+ Neues Angebot", lambda: main.go("offers", "new")),
                     button("Postfächer jetzt durchsuchen", main.scan_mail),
                     button("Ordner aufräumen", main.maintain), "stretch")
        self.lay.addWidget(QLabel("<b>Überfällige Rechnungen</b>"))
        self.tab = make_table(["Nummer", "Kunde", "Offen", "Fällig seit", "Mahnstufe"])
        self.lay.addWidget(self.tab, 1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:#8a5a00; background:#fff6e0; padding:8px; border-radius:5px;")
        self.lay.addWidget(self.hint)

    def refresh(self):
        db = self.svc.db
        y = str(date.today().year)
        open_ = self.svc.open_invoices()
        over = self.svc.overdue_invoices()
        rev = db.one("SELECT COALESCE(SUM(CASE WHEN kind='credit' THEN -gross ELSE gross END),0) s FROM documents "
                     "WHERE kind IN ('invoice','credit') AND finalized_at IS NOT NULL AND substr(doc_date,1,4)=?", (y,))["s"]
        exp = db.one("SELECT COALESCE(SUM(amount),0) s, COUNT(*) c FROM receipts WHERE year=? AND category<>'Privat'",
                     (int(y),))
        uns = db.one("SELECT COUNT(*) c FROM receipts WHERE category='Unsortiert'")["c"]
        offers = db.one("SELECT COUNT(*) c FROM documents WHERE kind='offer' AND status IN ('final','sent')")["c"]
        vals = [("Umsatz " + y, de_money(rev)),
                ("Offene Rechnungen", f"{len(open_)} · {de_money(sum(d['gross'] - d['paid'] for d in open_))}"),
                ("Überfällig", f"{len(over)} · {de_money(sum(d['gross'] - d['paid'] for d in over))}"),
                ("Offene Angebote", str(offers)),
                (f"Eingangsbelege {y} (ohne Privat)", f"{exp['c']} · {de_money(exp['s'])}"),
                ("Unsortierte Belege", str(uns))]
        for lb, (t, v) in zip(self.kpis, vals):
            lb.setText(f"<span style='color:#667'>{t}</span><br><span style='font-size:20px;font-weight:600'>{v}</span>")
        fill_table(self.tab, [(d["id"], [d["number"], d["cname"], (de_money(d["gross"] - d["paid"]), d["gross"] - d["paid"]),
                                         de_date(d["due_date"]), str(d["dunning_level"] or "–")]) for d in over])
        s = db.settings()
        missing = [lbl for k, lbl in [("street", "Adresse"), ("tax_number", "Steuernummer"), ("iban", "IBAN"),
                                      ("email", "E-Mail"), ("phone", "Telefon")] if not s.get(k)]
        msg = []
        if missing:
            msg.append("Bitte in den Einstellungen ergänzen: " + ", ".join(missing) + ".")
        if not s.get("mail_accounts"):
            msg.append("Noch kein E-Mail-Konto eingerichtet (Strato/Gmail) – nötig für Belegabruf und Versand.")
        self.hint.setText(" ".join(msg))
        self.hint.setVisible(bool(msg))


# ====================================================================== Rechnungen
class InvoicesPage(Page):
    title = "Rechnungen"
    FILTERS = [("all", "Alle"), ("draft", "Entwürfe"), ("open", "Offen"), ("overdue", "Überfällig"),
               ("paid", "Bezahlt"), ("cancelled", "Storniert / Storno-Belege")]

    def __init__(self, svc, main):
        super().__init__(svc, main)
        self.filter = QComboBox()
        for k, v in self.FILTERS:
            self.filter.addItem(v, k)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.year = QComboBox()
        self.year.currentIndexChanged.connect(self.refresh)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Suchen (Nummer, Kunde) …")
        self.search.textChanged.connect(self.refresh)
        self.toolbar(button("+ Neue Rechnung", self.new, primary=True), QLabel("Filter:"), self.filter,
                     QLabel("Jahr:"), self.year, self.search, "stretch")
        self.tab = make_table(["Nummer", "Datum", "Kunde", "Betrag", "Bezahlt", "Fällig", "Status", "Format"], 2)
        self.tab.doubleClicked.connect(self.open_or_edit)
        self.lay.addWidget(self.tab, 1)
        self.toolbar(button("Bearbeiten / Öffnen", self.open_or_edit), button("Festschreiben", self.finalize),
                     button("Per E-Mail senden", self.send), button("Zahlung erfassen", self.payment),
                     button("Stornieren", self.cancel), button("Entwurf löschen", self.delete),
                     button("Im Ordner zeigen", self.show_folder), "stretch")

    def refresh(self):
        years = [r["y"] for r in self.svc.db.q("SELECT DISTINCT substr(doc_date,1,4) y FROM documents "
                                               "WHERE kind IN ('invoice','credit') ORDER BY y DESC")]
        cur = self.year.currentData()
        self.year.blockSignals(True)
        self.year.clear()
        self.year.addItem("Alle", None)
        for y in years:
            self.year.addItem(y, y)
        if cur:
            self.year.setCurrentIndex(max(0, self.year.findData(cur)))
        self.year.blockSignals(False)
        f = self.filter.currentData()
        sql = ("SELECT d.*, COALESCE(json_extract(d.customer_snapshot,'$.name'), c.name) cname FROM documents d "
               "LEFT JOIN customers c ON c.id=d.customer_id WHERE d.kind IN ('invoice','credit')")
        args = []
        if self.year.currentData():
            sql += " AND substr(d.doc_date,1,4)=?"
            args.append(self.year.currentData())
        sql += " ORDER BY COALESCE(d.number,'ZZZ') DESC, d.id DESC"
        today = date.today().isoformat()
        rows, colors = [], []
        term = self.search.text().lower()
        for d in self.svc.db.q(sql, args):
            d = dict(d)
            overdue = d["status"] in ("final", "sent") and d["due_date"] and d["due_date"] < today
            if f == "draft" and d["status"] != "draft":
                continue
            if f == "open" and d["status"] not in ("final", "sent"):
                continue
            if f == "overdue" and not overdue:
                continue
            if f == "paid" and d["status"] != "paid":
                continue
            if f == "cancelled" and not (d["status"] == "cancelled" or d["kind"] == "credit"):
                continue
            if term and term not in f"{d['number']} {d['cname']}".lower():
                continue
            status = "Storno-Beleg" if d["kind"] == "credit" else STATUS_DE.get(d["status"], d["status"])
            if overdue:
                status = f"Überfällig{' (Mahnstufe ' + str(d['dunning_level']) + ')' if d['dunning_level'] else ''}"
            rows.append((d["id"], [d["number"] or "(Entwurf)", de_date(d["doc_date"]), d["cname"] or "",
                                   (de_money(d["gross"]), d["gross"]), (de_money(d["paid"]), d["paid"]),
                                   de_date(d["due_date"]) if d["kind"] == "invoice" else "", status,
                                   FORMAT_DE.get(d["format"], d["format"])]))
            colors.append("#b00020" if overdue else "#888888" if d["status"] in ("cancelled", "draft") else
                          "#1b7f3b" if d["status"] == "paid" else None)
        fill_table(self.tab, rows, colors)

    def new(self):
        did = self.svc.new_document("invoice")
        if not DocumentEditor(self, self.svc, did).exec():
            d = self.svc.document(did)
            if d and d["status"] == "draft" and not self.svc.positions(did) and not d["customer_id"]:
                self.svc.delete_draft(did)
        self.main.refresh_all()

    def open_or_edit(self, *_):
        did = selected_id(self.tab)
        if not did:
            return
        d = self.svc.document(did)
        if d["status"] == "draft":
            DocumentEditor(self, self.svc, did).exec()
            self.main.refresh_all()
        else:
            open_path(d["pdf_path"])

    def finalize(self):
        did = selected_id(self.tab)
        if not did:
            return
        if self.svc.document(did)["status"] != "draft":
            info(self, "Diese Rechnung ist bereits festgeschrieben.")
            return
        DocumentEditor(self, self.svc, did).exec()
        self.main.refresh_all()

    def send(self):
        did = selected_id(self.tab)
        if not did:
            return
        if self.svc.document(did)["status"] == "draft":
            info(self, "Bitte die Rechnung zuerst festschreiben.")
            return
        if send_flow(self, self.svc, did):
            self.main.refresh_all()

    def payment(self):
        did = selected_id(self.tab)
        if not did:
            return
        d = self.svc.document(did)
        if d["status"] not in ("final", "sent") or d["kind"] != "invoice":
            info(self, "Zahlungen können nur für offene Rechnungen erfasst werden.")
            return
        dlg = FormDialog(self, f"Zahlung zu {d['number']}",
                         [("amount", "Betrag €", "number"), ("pay_date", "Zahlungsdatum", "date"),
                          ("note", "Notiz", "text", "z. B. Überweisung, PayPal, bar")],
                         {"amount": round(d["gross"] - d["paid"], 2), "pay_date": date.today().isoformat()})
        if dlg.exec():
            v = dlg.values()
            self.svc.add_payment(did, v["amount"], v["pay_date"], v["note"])
            self.main.refresh_all()

    def cancel(self):
        did = selected_id(self.tab)
        if not did:
            return
        d = self.svc.document(did)
        if ask(self, f"Rechnung {d['number']} stornieren?\nEs wird eine Stornorechnung erstellt und archiviert."):
            try:
                cid = self.svc.cancel_invoice(did)
                info(self, f"Stornorechnung {self.svc.document(cid)['number']} erstellt.")
            except Exception as e:
                error(self, e)
            self.main.refresh_all()

    def delete(self):
        did = selected_id(self.tab)
        if not did:
            return
        try:
            if self.svc.document(did)["status"] != "draft":
                raise PermissionError("Nur Entwürfe können gelöscht werden.")
            if ask(self, "Entwurf löschen?"):
                self.svc.delete_draft(did)
        except Exception as e:
            error(self, e)
        self.main.refresh_all()

    def show_folder(self):
        did = selected_id(self.tab)
        d = self.svc.document(did) if did else None
        open_path(Path(d["pdf_path"]).parent if d and d.get("pdf_path") else config.p_archive_out())


# ====================================================================== Angebote
class OffersPage(Page):
    title = "Angebote"

    def __init__(self, svc, main):
        super().__init__(svc, main)
        self.toolbar(button("+ Neues Angebot", self.new, primary=True), "stretch")
        self.tab = make_table(["Nummer", "Datum", "Kunde", "Betrag", "Gültig bis", "Status"], 2)
        self.tab.doubleClicked.connect(self.edit)
        self.lay.addWidget(self.tab, 1)
        self.toolbar(button("Bearbeiten", self.edit), button("PDF öffnen", self.open_pdf),
                     button("Per E-Mail senden", self.send), button("In Rechnung umwandeln", self.to_invoice, True),
                     button("Angenommen", lambda: self.set_status("accepted")),
                     button("Abgelehnt", lambda: self.set_status("rejected")),
                     button("Löschen", self.delete), "stretch")

    def refresh(self):
        rows = []
        for d in self.svc.db.q("SELECT d.*, c.name cname FROM documents d LEFT JOIN customers c ON c.id=d.customer_id "
                               "WHERE kind='offer' ORDER BY d.id DESC"):
            rows.append((d["id"], [d["number"] or "(Entwurf)", de_date(d["doc_date"]), d["cname"] or "",
                                   (de_money(d["gross"]), d["gross"]), de_date(d["valid_until"]),
                                   STATUS_DE.get(d["status"], d["status"]).replace("Offen", "Erstellt")]))
        fill_table(self.tab, rows)

    def new(self):
        did = self.svc.new_document("offer")
        DocumentEditor(self, self.svc, did).exec()
        d = self.svc.document(did)
        if d and not d["number"] and not self.svc.positions(did) and not d["customer_id"]:
            self.svc.delete_draft(did)
        self.main.refresh_all()

    def edit(self, *_):
        did = selected_id(self.tab)
        if did:
            DocumentEditor(self, self.svc, did).exec()
            self.main.refresh_all()

    def open_pdf(self):
        did = selected_id(self.tab)
        if not did:
            return
        try:
            open_path(self.svc.finalize_offer(did))
            self.refresh()
        except Exception as e:
            error(self, e)

    def send(self):
        did = selected_id(self.tab)
        if not did:
            return
        try:
            self.svc.finalize_offer(did)
        except Exception as e:
            error(self, e)
            return
        if send_flow(self, self.svc, did):
            self.main.refresh_all()

    def to_invoice(self):
        did = selected_id(self.tab)
        if not did:
            return
        inv = self.svc.offer_to_invoice(did)
        DocumentEditor(self, self.svc, inv).exec()
        self.main.refresh_all()

    def set_status(self, st):
        did = selected_id(self.tab)
        if did:
            self.svc.db.run("UPDATE documents SET status=? WHERE id=?", (st, did))
            self.refresh()

    def delete(self):
        did = selected_id(self.tab)
        if did and ask(self, "Angebot löschen?"):
            self.svc.delete_draft(did)
            self.refresh()


# ====================================================================== Kunden & Artikel
class CustomersPage(Page):
    title = "Kunden"

    def __init__(self, svc, main):
        super().__init__(svc, main)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Suchen …")
        self.search.textChanged.connect(self.refresh)
        self.toolbar(button("+ Neuer Kunde", self.new, primary=True), self.search, "stretch")
        self.tab = make_table(["Nr.", "Name", "Ort", "E-Mail", "Format", "Umsatz"], 1)
        self.tab.doubleClicked.connect(self.edit)
        self.lay.addWidget(self.tab, 1)
        self.toolbar(button("Bearbeiten", self.edit), button("Neue Rechnung für Kunde", self.invoice),
                     button("Löschen", self.delete), "stretch")

    def refresh(self):
        term = self.search.text().lower()
        rows = []
        for c in self.svc.db.q("SELECT c.*, (SELECT COALESCE(SUM(gross),0) FROM documents d WHERE d.customer_id=c.id "
                               "AND d.kind='invoice' AND d.status IN ('final','sent','paid')) umsatz "
                               "FROM customers c ORDER BY name"):
            if term and term not in f"{c['name']} {c['city']} {c['email']} {c['number']}".lower():
                continue
            rows.append((c["id"], [c["number"], c["name"], c["city"], c["email"],
                                   FORMAT_DE.get(c["preferred_format"], ""), (de_money(c["umsatz"]), c["umsatz"])]))
        fill_table(self.tab, rows)

    def new(self):
        edit_customer(self, self.svc)
        self.refresh()

    def edit(self, *_):
        cid = selected_id(self.tab)
        if cid:
            edit_customer(self, self.svc, cid)
            self.refresh()

    def invoice(self):
        cid = selected_id(self.tab)
        if cid:
            did = self.svc.new_document("invoice", cid)
            DocumentEditor(self, self.svc, did).exec()
            self.main.refresh_all()

    def delete(self):
        cid = selected_id(self.tab)
        if not cid:
            return
        if self.svc.db.one("SELECT 1 FROM documents WHERE customer_id=?", (cid,)):
            error(self, "Kunde hat bereits Belege und kann nicht gelöscht werden.")
            return
        if ask(self, "Kunden löschen?"):
            self.svc.db.run("DELETE FROM customers WHERE id=?", (cid,))
            self.refresh()


class ItemsPage(Page):
    title = "Artikel & Leistungen"

    def __init__(self, svc, main):
        super().__init__(svc, main)
        self.toolbar(button("+ Neuer Artikel", self.new, primary=True), "stretch")
        self.tab = make_table(["Bezeichnung", "Beschreibung", "Einheit", "Preis", "USt"], 1)
        self.tab.doubleClicked.connect(self.edit)
        self.lay.addWidget(self.tab, 1)
        self.toolbar(button("Bearbeiten", self.edit), button("Löschen", self.delete), "stretch")

    def refresh(self):
        fill_table(self.tab, [(i["id"], [i["name"], i["description"], einvoice.UNITS.get(i["unit"], i["unit"]),
                                         (de_money(i["price"]), i["price"]), f"{i['tax_rate']:g} %"])
                              for i in self.svc.db.q("SELECT * FROM items ORDER BY name")])

    def _dlg(self, vals):
        dlg = FormDialog(self, "Artikel / Leistung", ITEM_FIELDS, vals)
        return dlg.values() if dlg.exec() else None

    def new(self):
        v = self._dlg({"unit": "C62", "tax_rate": 0 if self.svc.db.get("small_business") else 19})
        if v and v["name"]:
            self.svc.db.run("INSERT INTO items (name, description, unit, price, tax_rate) VALUES (?,?,?,?,?)",
                            (v["name"], v["description"], v["unit"], v["price"], v["tax_rate"]))
        self.refresh()

    def edit(self, *_):
        iid = selected_id(self.tab)
        if not iid:
            return
        v = self._dlg(dict(self.svc.db.one("SELECT * FROM items WHERE id=?", (iid,))))
        if v:
            self.svc.db.run("UPDATE items SET name=?, description=?, unit=?, price=?, tax_rate=? WHERE id=?",
                            (v["name"], v["description"], v["unit"], v["price"], v["tax_rate"], iid))
        self.refresh()

    def delete(self):
        iid = selected_id(self.tab)
        if iid and ask(self, "Artikel löschen?"):
            self.svc.db.run("DELETE FROM items WHERE id=?", (iid,))
            self.refresh()


# ====================================================================== Mahnwesen
class DunningPage(Page):
    title = "Mahnwesen"

    def __init__(self, svc, main):
        super().__init__(svc, main)
        lb = QLabel("Überfällige Rechnungen. Stufen: Zahlungserinnerung → 1. Mahnung → 2. Mahnung (letzte). "
                    "Gebühren, Fristen und Texte unter Einstellungen → Mahnwesen.")
        lb.setWordWrap(True)
        self.lay.addWidget(lb)
        self.tab = make_table(["Rechnung", "Kunde", "Offen", "Ursprünglich fällig", "Aktuelle Frist", "Stufe",
                               "Nächster Schritt"], 1)
        self.lay.addWidget(self.tab, 1)
        self.toolbar(button("Nächste Mahnstufe erstellen", self.create, True), button("Letzte Mahnung öffnen", self.open_last),
                     button("Letzte Mahnung senden", self.send_last), button("Zahlung erfassen", self.payment), "stretch")
        self.lay.addWidget(QLabel("<b>Mahnhistorie</b>"))
        self.hist = make_table(["Rechnung", "Stufe", "Datum", "Gebühr", "Neue Frist", "Versendet"], None)
        self.lay.addWidget(self.hist)

    def refresh(self):
        from ..pdf_render import DUN_TITLES
        rows, colors = [], []
        for d in self.svc.overdue_invoices():
            lvl = d["dunning_level"] or 0
            nxt = DUN_TITLES[lvl] if lvl < 3 else "Inkasso / Mahnbescheid prüfen"
            if not d["dunning_due"]:
                nxt = f"Frist läuft bis {de_date(d['current_due'])}"
            rows.append((d["id"], [d["number"], d["cname"], (de_money(d["gross"] - d["paid"]), d["gross"] - d["paid"]),
                                   de_date(d["due_date"]), de_date(d["current_due"]),
                                   DUN_TITLES[lvl - 1] if lvl else "–", nxt]))
            colors.append("#b00020" if d["dunning_due"] else None)
        fill_table(self.tab, rows, colors)
        fill_table(self.hist, [(h["id"], [h["number"], DUN_TITLES[h["level"] - 1], de_date(h["dun_date"]),
                                          de_money(h["fee"]), de_date(h["new_due"]),
                                          de_date(h["sent_at"]) if h["sent_at"] else "nein"])
                               for h in self.svc.db.q("SELECT m.*, d.number FROM dunnings m JOIN documents d "
                                                      "ON d.id=m.document_id ORDER BY m.id DESC LIMIT 200")])

    def create(self):
        did = selected_id(self.tab)
        if not did:
            return
        d = next((x for x in self.svc.overdue_invoices() if x["id"] == did), None)
        if d and not d["dunning_due"] and not ask(self, "Die Frist der letzten Mahnung läuft noch. Trotzdem nächste "
                                                        "Stufe erstellen?"):
            return
        try:
            res = self.svc.create_dunning(did)
            if QMessageBox.question(self, res["title"], f"{res['title']} erstellt. Jetzt per E-Mail senden?") \
                    == QMessageBox.Yes:
                send_flow(self, self.svc, did, res)
            else:
                open_path(res["path"])
        except Exception as e:
            error(self, e)
        self.main.refresh_all()

    def _last(self):
        did = selected_id(self.tab)
        if not did:
            return None, None
        r = self.svc.db.one("SELECT * FROM dunnings WHERE document_id=? ORDER BY level DESC LIMIT 1", (did,))
        if not r:
            info(self, "Für diese Rechnung gibt es noch keine Mahnung.")
        return did, r

    def open_last(self):
        did, r = self._last()
        if r:
            open_path(r["pdf_path"])

    def send_last(self):
        from ..pdf_render import DUN_TITLES
        did, r = self._last()
        if r:
            send_flow(self, self.svc, did, {"title": DUN_TITLES[r["level"] - 1], "path": r["pdf_path"]})
            self.refresh()

    def payment(self):
        did = selected_id(self.tab)
        if not did:
            return
        d = self.svc.document(did)
        dlg = FormDialog(self, f"Zahlung zu {d['number']}", [("amount", "Betrag €", "number"),
                                                              ("pay_date", "Datum", "date"), ("note", "Notiz", "text")],
                         {"amount": round(d["gross"] - d["paid"], 2), "pay_date": date.today().isoformat()})
        if dlg.exec():
            v = dlg.values()
            self.svc.add_payment(did, v["amount"], v["pay_date"], v["note"])
            self.main.refresh_all()


# ====================================================================== Eingangsbelege
class ReceiptsPage(Page):
    title = "Eingangsbelege"

    def __init__(self, svc, main):
        super().__init__(svc, main)
        self.setAcceptDrops(True)
        self.year = QComboBox()
        self.cat = QComboBox()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Suchen (Lieferant, Betreff, Datei) …")
        for w in (self.year, self.cat):
            w.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.toolbar(button("Postfächer durchsuchen", main.scan_mail, True), button("Dateien importieren", self.import_files),
                     button("Ordner aufräumen", main.maintain), QLabel("Jahr:"), self.year, QLabel("Kategorie:"),
                     self.cat, self.search, "stretch")
        self.tab = make_table(["Datum", "Lieferant / Absender", "Betreff", "Betrag", "Kategorie", "E-Rechnung",
                               "Quelle", "Datei"], 2)
        self.tab.doubleClicked.connect(self.open_file)
        self.lay.addWidget(self.tab, 1)
        self.toolbar(button("Öffnen", self.open_file), button("E-Rechnung lesbar anzeigen", self.show_einvoice),
                     button("Kategorie ändern", self.change_cat), button("Im Ordner zeigen", self.show_folder),
                     button("Regel aus Absender anlegen", self.rule_from_sender), "stretch")
        tip = QLabel("Tipp: Dateien hierher ziehen oder in den Ordner „Belege/_Neu“ legen – sie werden automatisch "
                     "einsortiert. Von Hand im Explorer verschobene Belege erkennt das Programm beim Aufräumen.")
        tip.setStyleSheet("color:#666;")
        tip.setWordWrap(True)
        self.lay.addWidget(tip)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self._import([u.toLocalFile() for u in e.mimeData().urls()])

    def refresh(self):
        db = self.svc.db
        cy, cc = self.year.currentData(), self.cat.currentData()
        for cb, items, cur in ((self.year, [str(r["year"]) for r in db.q("SELECT DISTINCT year FROM receipts ORDER BY year DESC")], cy),
                               (self.cat, db.get("categories"), cc)):
            cb.blockSignals(True)
            cb.clear()
            cb.addItem("Alle", None)
            for i in items:
                cb.addItem(i, i)
            if cur:
                cb.setCurrentIndex(max(0, cb.findData(cur)))
            cb.blockSignals(False)
        sql, args = "SELECT * FROM receipts WHERE 1=1", []
        if self.year.currentData():
            sql += " AND year=?"
            args.append(int(self.year.currentData()))
        if self.cat.currentData():
            sql += " AND category=?"
            args.append(self.cat.currentData())
        term = self.search.text().lower()
        rows = []
        for r in db.q(sql + " ORDER BY invoice_date DESC, id DESC", args):
            if term and term not in f"{r['supplier']} {r['mail_from']} {r['subject']} {r['filename']}".lower():
                continue
            rows.append((r["id"], [de_date(r["invoice_date"]), r["supplier"] or r["mail_from"], r["subject"],
                                   (de_money(r["amount"]) if r["amount"] is not None else "", r["amount"] or 0),
                                   r["category"] + (" 🔒" if r["category_locked"] else ""),
                                   r["einvoice_format"] or "", f"{r['source']} {r['account'] or ''}".strip(),
                                   r["filename"]]))
        fill_table(self.tab, rows)

    def import_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Belege importieren", "", "Belege (*.pdf *.xml *.jpg *.png)")
        self._import(files)

    def _import(self, files):
        n = d = 0
        for f in files:
            p = Path(f)
            if p.is_file():
                res = self.svc.import_receipt(p.read_bytes(), p.name, source="manuell")
                d += res.get("duplicate", False)
                n += not res.get("duplicate", False)
        info(self, f"{n} Beleg(e) importiert" + (f", {d} waren schon vorhanden." if d else "."))
        self.main.refresh_all()

    def _row(self):
        rid = selected_id(self.tab)
        return self.svc.db.one("SELECT * FROM receipts WHERE id=?", (rid,)) if rid else None

    def open_file(self, *_):
        r = self._row()
        if r:
            if r["path"].lower().endswith(".xml") and r["is_einvoice"]:
                self.show_einvoice()
            else:
                open_path(r["path"])

    def show_einvoice(self):
        r = self._row()
        if not r:
            return
        data = Path(r["path"]).read_bytes()
        xml = data if r["path"].lower().endswith(".xml") else einvoice.extract_from_pdf(data)
        if not xml:
            info(self, "Dieser Beleg enthält keine strukturierten E-Rechnungsdaten.")
            return
        try:
            HtmlDialog(self, f"E-Rechnung – {r['filename']}", einvoice.to_html(einvoice.parse_xml(xml))).exec()
        except Exception as e:
            error(self, e)

    def change_cat(self):
        ids = selected_ids(self.tab)
        if not ids:
            return
        cats = self.svc.db.get("categories")
        c, ok = QInputDialog.getItem(self, "Kategorie", "Neue Kategorie (Belege werden verschoben):", cats, 0, True)
        if ok and c:
            if c not in cats:
                self.svc.db.set("categories", cats + [c])
            for rid in ids:
                self.svc.set_receipt_category(rid, c)
            self.refresh()

    def show_folder(self):
        r = self._row()
        open_path(Path(r["path"]).parent if r else config.p_receipts())

    def rule_from_sender(self):
        r = self._row()
        if not r:
            return
        import re
        sender = r["mail_from"] or r["supplier"] or ""
        m = re.search(r"@([\w.-]+)", sender)
        pattern = m.group(1) if m else sender
        cats = self.svc.db.get("categories")
        c, ok = QInputDialog.getItem(self, "Regel anlegen", f"Alle Belege von „{pattern}“ einsortieren in:", cats, 0, False)
        if ok:
            self.svc.db.run("INSERT INTO category_rules (category, field, pattern, priority) VALUES (?,?,?,10)",
                            (c, "from", pattern.lower()))
            self.svc.set_receipt_category(r["id"], c, lock=False)
            self.main.maintain()


# ====================================================================== Archiv & Export
class ArchivePage(Page):
    title = "Archiv & Export"

    def __init__(self, svc, main):
        super().__init__(svc, main)
        lb = QLabel("Festgeschriebene Rechnungen und Mahnungen werden schreibgeschützt mit SHA-256-Prüfsumme "
                    "abgelegt; jede Aktion landet in einem fälschungssicheren Protokoll (Hash-Kette). "
                    "Rechnungen und Buchungsbelege müssen 8 Jahre aufbewahrt werden – sichern Sie den "
                    "Datenordner zusätzlich extern (z. B. NAS / Cloud).")
        lb.setWordWrap(True)
        self.lay.addWidget(lb)
        self.toolbar(button("Integrität prüfen", self.verify, True), button("Jahres-Export für Steuerberater", self.export),
                     button("Datensicherung jetzt", self.backup), button("Datenordner öffnen", lambda: open_path(config.data_dir())),
                     "stretch")
        self.lay.addWidget(QLabel("<b>Protokoll</b>"))
        self.tab = make_table(["Zeit", "Aktion", "Bezug", "Details"], 3)
        self.lay.addWidget(self.tab, 1)

    def refresh(self):
        fill_table(self.tab, [(r["id"], [r["ts"].replace("T", " "), r["action"], r["ref"], r["details"]])
                              for r in self.svc.db.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT 500")])

    def verify(self):
        probs = self.svc.verify_integrity()
        if probs:
            error(self, "Probleme gefunden:\n• " + "\n• ".join(probs[:30]))
        else:
            info(self, "Alles in Ordnung: Alle archivierten Dateien sind unverändert, das Protokoll ist lückenlos.")

    def export(self):
        y, ok = QInputDialog.getInt(self, "Export", "Jahr:", date.today().year, 2000, 2100)
        if ok:
            p = self.svc.export_year(y)
            info(self, f"Export erstellt:\n{p}")
            open_path(p.parent)

    def backup(self):
        info(self, f"Sicherung erstellt:\n{self.svc.backup()}")
