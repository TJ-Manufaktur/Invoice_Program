"""Dialoge: Kunde, Artikel, Beleg-Editor, Versand, E-Rechnungs-Ansicht."""
from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QPlainTextEdit, QTableWidget, QTableWidgetItem, QTextBrowser,
                               QVBoxLayout, QCheckBox, QMessageBox)

from .. import einvoice, services
from .common import (FORMAT_DE, FormDialog, button, de_money, error, info, open_bytes_temp, open_path, to_qdate)

COUNTRIES = [("DE", "Deutschland"), ("AT", "Österreich"), ("CH", "Schweiz"), ("NL", "Niederlande"),
             ("FR", "Frankreich"), ("PL", "Polen"), ("IT", "Italien"), ("BE", "Belgien"), ("LU", "Luxemburg")]
FORMATS = [("zugferd", FORMAT_DE["zugferd"]), ("xrechnung", FORMAT_DE["xrechnung"]), ("pdf", FORMAT_DE["pdf"])]


def customer_fields():
    return [("name", "Firma / Name *", "text"), ("contact", "Ansprechpartner", "text"),
            ("street", "Straße und Nr.", "text"), ("zip", "PLZ", "text"), ("city", "Ort", "text"),
            ("country", "Land", "combo", COUNTRIES), ("email", "E-Mail (Rechnungsversand)", "text"),
            ("phone", "Telefon", "text"), ("vat_id", "USt-IdNr. des Kunden", "text"),
            ("preferred_format", "Rechnungsformat", "combo", FORMATS),
            ("leitweg_id", "Leitweg-ID / Käuferreferenz", "text", "nur für Behörden (XRechnung)"),
            ("e_address", "E-Rechnungsadresse", "text", "falls abweichend von E-Mail"),
            ("notes", "Notizen", "multiline")]


def edit_customer(parent, svc, cid=None):
    vals = svc.customer(cid) if cid else {"country": "DE", "preferred_format": svc.db.get("default_format")}
    dlg = FormDialog(parent, "Kunde bearbeiten" if cid else "Neuer Kunde", customer_fields(), vals)
    if dlg.exec():
        v = dlg.values()
        if not v["name"]:
            error(parent, "Name ist ein Pflichtfeld.")
            return None
        return svc.save_customer(v, cid)
    return None


def unit_combo(current="C62"):
    cb = QComboBox()
    for code, text in einvoice.UNITS.items():
        if code == "H87":
            continue
        cb.addItem(text, code)
    i = cb.findData(current)
    cb.setCurrentIndex(i if i >= 0 else 0)
    return cb


ITEM_FIELDS = [("name", "Bezeichnung *", "text"), ("description", "Beschreibung", "multiline"),
               ("unit", "Einheit", "combo", [(k, v) for k, v in einvoice.UNITS.items() if k != "H87"]),
               ("price", "Einzelpreis (netto) €", "number"), ("tax_rate", "USt-Satz %", "number")]


class DocumentEditor(QDialog):
    """Editor für Angebots- und Rechnungsentwürfe."""

    def __init__(self, parent, svc, did):
        super().__init__(parent)
        self.svc, self.did = svc, did
        self.doc = svc.document(did)
        self.kind = self.doc["kind"]
        self.sb = bool(svc.db.get("small_business"))
        self.setWindowTitle(("Angebot" if self.kind == "offer" else "Rechnung") +
                            (f" {self.doc['number']}" if self.doc.get("number") else " – Entwurf"))
        self.resize(1100, 760)
        lay = QVBoxLayout(self)

        grid = QGridLayout()
        self.cust = QComboBox()
        self.cust.setMinimumWidth(320)
        self._load_customers()
        grid.addWidget(QLabel("Kunde *"), 0, 0)
        row = QHBoxLayout()
        row.addWidget(self.cust, 1)
        row.addWidget(button("+ Neu", self._new_customer))
        grid.addLayout(row, 0, 1)

        def dedit(iso):
            w = QDateEdit(to_qdate(iso))
            w.setCalendarPopup(True)
            w.setDisplayFormat("dd.MM.yyyy")
            return w
        self.d_date = dedit(self.doc["doc_date"])
        grid.addWidget(QLabel("Datum"), 0, 2)
        grid.addWidget(self.d_date, 0, 3)
        if self.kind == "invoice":
            self.d_deliv = dedit(self.doc["delivery_date"])
            self.d_due = dedit(self.doc["due_date"])
            grid.addWidget(QLabel("Leistungsdatum"), 1, 2)
            grid.addWidget(self.d_deliv, 1, 3)
            grid.addWidget(QLabel("Zahlbar bis"), 2, 2)
            grid.addWidget(self.d_due, 2, 3)
            self.fmt = QComboBox()
            for code, text in FORMATS:
                self.fmt.addItem(text, code)
            self.fmt.setCurrentIndex(max(0, self.fmt.findData(self.doc["format"])))
            grid.addWidget(QLabel("Format"), 1, 0)
            grid.addWidget(self.fmt, 1, 1)
        else:
            self.d_valid = dedit(self.doc["valid_until"])
            grid.addWidget(QLabel("Gültig bis"), 1, 2)
            grid.addWidget(self.d_valid, 1, 3)
        self.subject = QLineEdit(self.doc.get("subject") or "")
        self.subject.setPlaceholderText("z. B. Projekt / Bestellung")
        grid.addWidget(QLabel("Betreff"), 2, 0)
        grid.addWidget(self.subject, 2, 1)
        self.ref = QLineEdit(self.doc.get("buyer_reference") or "")
        self.ref.setPlaceholderText("Bestellnr. des Kunden / Leitweg-ID")
        grid.addWidget(QLabel("Kundenreferenz"), 3, 0)
        grid.addWidget(self.ref, 3, 1)
        lay.addLayout(grid)

        self.intro = QPlainTextEdit(self.doc.get("intro") or "")
        self.intro.setFixedHeight(48)
        lay.addWidget(QLabel("Einleitungstext"))
        lay.addWidget(self.intro)

        cols = ["Bezeichnung", "Beschreibung", "Menge", "Einheit", "Einzelpreis €", "USt %", "Gesamt"]
        self.tab = QTableWidget(0, len(cols))
        self.tab.setHorizontalHeaderLabels(cols)
        hh = self.tab.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        if self.sb:
            self.tab.setColumnHidden(5, True)
        self.tab.itemChanged.connect(lambda *_: self._recalc())
        lay.addWidget(self.tab, 1)
        bar = QHBoxLayout()
        bar.addWidget(button("+ Position", lambda: self._add_row({})))
        bar.addWidget(button("+ Aus Artikelliste", self._add_from_items))
        bar.addWidget(button("Entfernen", self._remove_row))
        bar.addWidget(button("▲", lambda: self._move(-1)))
        bar.addWidget(button("▼", lambda: self._move(1)))
        bar.addStretch()
        self.total_lbl = QLabel()
        self.total_lbl.setStyleSheet("font-size:15px; font-weight:600;")
        bar.addWidget(self.total_lbl)
        lay.addLayout(bar)

        self.outro = QPlainTextEdit(self.doc.get("outro") or "")
        self.outro.setFixedHeight(48)
        lay.addWidget(QLabel("Schlusstext ({DUE} = Fälligkeitsdatum)"))
        lay.addWidget(self.outro)
        if self.sb:
            note = QLabel("Kleinunternehmer: Auf dem Beleg steht automatisch „Gemäß § 19 UStG wird keine "
                          "Umsatzsteuer berechnet.“")
            note.setStyleSheet("color:#666;")
            lay.addWidget(note)

        btns = QHBoxLayout()
        btns.addWidget(button("Vorschau (PDF)", self._preview))
        btns.addStretch()
        btns.addWidget(button("Abbrechen", self.reject))
        btns.addWidget(button("Entwurf speichern", self._save_close))
        if self.kind == "invoice":
            btns.addWidget(button("Rechnung erstellen (festschreiben)", self._finalize, primary=True))
        else:
            btns.addWidget(button("Angebot erstellen", self._finalize_offer, primary=True))
        lay.addLayout(btns)

        for p in svc.positions(did):
            self._add_row(p)
        if not svc.positions(did):
            self._add_row({})
        self._recalc()

    # ---------------------------------------------------------------- Kunden
    def _load_customers(self, select=None):
        self.cust.clear()
        self.cust.addItem("– bitte wählen –", None)
        for r in self.svc.db.q("SELECT id, number, name, city FROM customers ORDER BY name"):
            self.cust.addItem(f"{r['name']}  ({r['number']}{', ' + r['city'] if r['city'] else ''})", r["id"])
        sel = select or self.doc.get("customer_id")
        if sel:
            self.cust.setCurrentIndex(max(0, self.cust.findData(sel)))
        self.cust.currentIndexChanged.connect(self._customer_changed)

    def _customer_changed(self):
        cid = self.cust.currentData()
        if not cid:
            return
        c = self.svc.customer(cid)
        if self.kind == "invoice" and c.get("preferred_format"):
            self.fmt.setCurrentIndex(max(0, self.fmt.findData(c["preferred_format"])))
        if c.get("leitweg_id") and not self.ref.text():
            self.ref.setText(c["leitweg_id"])

    def _new_customer(self):
        cid = edit_customer(self, self.svc)
        if cid:
            try:
                self.cust.currentIndexChanged.disconnect()
            except Exception:
                pass
            self._load_customers(cid)
            self._customer_changed()

    # ---------------------------------------------------------------- Positionen
    def _add_row(self, p):
        self.tab.blockSignals(True)
        r = self.tab.rowCount()
        self.tab.insertRow(r)
        self.tab.setItem(r, 0, QTableWidgetItem(p.get("name", "")))
        self.tab.setItem(r, 1, QTableWidgetItem(p.get("description", "") or ""))
        qty = QDoubleSpinBox()
        qty.setRange(-1e6, 1e6)
        qty.setDecimals(3)
        qty.setValue(float(p.get("qty", 1)))
        qty.valueChanged.connect(self._recalc)
        self.tab.setCellWidget(r, 2, qty)
        self.tab.setCellWidget(r, 3, unit_combo(p.get("unit") or "C62"))
        price = QDoubleSpinBox()
        price.setRange(-1e7, 1e7)
        price.setDecimals(2)
        price.setValue(float(p.get("price", 0)))
        price.valueChanged.connect(self._recalc)
        self.tab.setCellWidget(r, 4, price)
        tax = QDoubleSpinBox()
        tax.setRange(0, 100)
        tax.setDecimals(1)
        tax.setValue(float(p.get("tax_rate", 19 if not self.sb else 0)))
        tax.valueChanged.connect(self._recalc)
        self.tab.setCellWidget(r, 5, tax)
        it = QTableWidgetItem("")
        it.setFlags(Qt.ItemIsEnabled)
        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.tab.setItem(r, 6, it)
        self.tab.blockSignals(False)
        self._recalc()

    def _add_from_items(self):
        items = self.svc.db.q("SELECT * FROM items ORDER BY name")
        if not items:
            info(self, "Noch keine Artikel angelegt (Menü „Artikel & Leistungen“).")
            return
        labels = [f"{i['name']} – {de_money(i['price'])}" for i in items]
        choice, ok = QInputDialog.getItem(self, "Artikel wählen", "Artikel / Leistung:", labels, 0, False)
        if ok:
            it = dict(items[labels.index(choice)])
            self._add_row({"name": it["name"], "description": it["description"], "qty": 1, "unit": it["unit"],
                           "price": it["price"], "tax_rate": it["tax_rate"]})

    def _remove_row(self):
        r = self.tab.currentRow()
        if r >= 0:
            self.tab.removeRow(r)
            self._recalc()

    def _move(self, d):
        r = self.tab.currentRow()
        ps = self.positions()
        if r < 0 or not (0 <= r + d < len(ps)):
            return
        ps[r], ps[r + d] = ps[r + d], ps[r]
        self.tab.setRowCount(0)
        for p in ps:
            self._add_row(p)
        self.tab.setCurrentCell(r + d, 0)

    def positions(self):
        out = []
        for r in range(self.tab.rowCount()):
            name = (self.tab.item(r, 0).text() if self.tab.item(r, 0) else "").strip()
            desc = (self.tab.item(r, 1).text() if self.tab.item(r, 1) else "").strip()
            out.append({"name": name, "description": desc, "qty": self.tab.cellWidget(r, 2).value(),
                        "unit": self.tab.cellWidget(r, 3).currentData(), "price": self.tab.cellWidget(r, 4).value(),
                        "tax_rate": 0 if self.sb else self.tab.cellWidget(r, 5).value()})
        return out

    def _recalc(self):
        ps = self.positions()
        self.tab.blockSignals(True)
        for r, p in enumerate(ps):
            it = self.tab.item(r, 6)
            if it:
                it.setText(de_money(p["qty"] * p["price"]))
        self.tab.blockSignals(False)
        net, tax, gross, _ = einvoice.compute_totals(ps, self.sb)
        if self.sb:
            self.total_lbl.setText(f"Gesamt: {de_money(float(gross))}")
        else:
            self.total_lbl.setText(f"Netto {de_money(float(net))}  ·  USt {de_money(float(tax))}  ·  "
                                   f"Gesamt {de_money(float(gross))}")

    # ---------------------------------------------------------------- Speichern
    def _save(self):
        ps = [p for p in self.positions() if p["name"] or p["price"]]
        for p in ps:
            if not p["name"]:
                raise ValueError("Jede Position braucht eine Bezeichnung.")
        fields = {"customer_id": self.cust.currentData(), "doc_date": self.d_date.date().toString("yyyy-MM-dd"),
                  "subject": self.subject.text().strip(), "buyer_reference": self.ref.text().strip(),
                  "intro": self.intro.toPlainText(), "outro": self.outro.toPlainText(),
                  "small_business": 1 if self.sb else 0}
        if self.kind == "invoice":
            fields.update(delivery_date=self.d_deliv.date().toString("yyyy-MM-dd"),
                          due_date=self.d_due.date().toString("yyyy-MM-dd"), format=self.fmt.currentData())
        else:
            fields["valid_until"] = self.d_valid.date().toString("yyyy-MM-dd")
        self.svc.save_draft(self.did, fields, ps)

    def _save_close(self):
        try:
            self._save()
            self.accept()
        except Exception as e:
            error(self, e)

    def _preview(self):
        try:
            self._save()
            open_bytes_temp(self.svc.preview_pdf(self.did), ".pdf", "Vorschau")
        except Exception as e:
            error(self, e)

    def _finalize(self):
        try:
            self._save()
            errs = self.svc.validate_invoice(self.did)
            if errs:
                raise ValueError("Bitte ergänzen:\n• " + "\n• ".join(errs))
            if QMessageBox.question(
                    self, "Rechnung festschreiben",
                    "Die Rechnung bekommt jetzt eine feste Nummer und wird unveränderbar archiviert.\n"
                    "Spätere Korrekturen sind nur per Storno möglich.\n\nFortfahren?") != QMessageBox.Yes:
                return
            doc = self.svc.finalize_invoice(self.did)
            warn = getattr(self.svc, "last_warnings", [])
            msg = f"Rechnung {doc['number']} wurde erstellt und archiviert."
            if warn:
                msg += "\n\nHinweise der E-Rechnungsprüfung:\n• " + "\n• ".join(warn)
            info(self, msg)
            self.accept()
        except Exception as e:
            error(self, e)

    def _finalize_offer(self):
        try:
            self._save()
            path = self.svc.finalize_offer(self.did)
            open_path(path)
            self.accept()
        except Exception as e:
            error(self, e)


class SendDialog(QDialog):
    def __init__(self, parent, data: dict):
        super().__init__(parent)
        self.setWindowTitle("Per E-Mail senden")
        self.resize(620, 520)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.to = QLineEdit(data["to"])
        self.subject = QLineEdit(data["subject"])
        form.addRow("An", self.to)
        form.addRow("Betreff", self.subject)
        lay.addLayout(form)
        self.body = QPlainTextEdit(data["body"])
        lay.addWidget(self.body, 1)
        lay.addWidget(QLabel("Anhänge:"))
        self.att = QListWidget()
        self.att.addItems(data["attachments"])
        self.att.setFixedHeight(70)
        lay.addWidget(self.att)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Jetzt senden")
        bb.button(QDialogButtonBox.Cancel).setText("Abbrechen")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.attachments = data["attachments"]

    def values(self):
        return dict(to=self.to.text().strip(), subject=self.subject.text(), body=self.body.toPlainText(),
                    attachments=self.attachments)


def send_flow(parent, svc, did, dunning=None):
    try:
        data = services.mail_defaults(svc, did, dunning)
    except Exception as e:
        error(parent, e)
        return False
    dlg = SendDialog(parent, data)
    if not dlg.exec():
        return False
    v = dlg.values()
    if not v["to"]:
        error(parent, "Bitte eine Empfängeradresse angeben.")
        return False
    try:
        services.send_prepared(svc, did, v["to"], v["subject"], v["body"], v["attachments"],
                               "mahnung" if dunning else "beleg")
        info(parent, f"E-Mail an {v['to']} wurde gesendet.")
        return True
    except Exception as e:
        error(parent, f"Versand fehlgeschlagen: {e}")
        return False


class HtmlDialog(QDialog):
    def __init__(self, parent, title, html):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 700)
        lay = QVBoxLayout(self)
        tb = QTextBrowser()
        tb.setHtml(html)
        lay.addWidget(tb)
        lay.addWidget(button("Schließen", self.accept))
