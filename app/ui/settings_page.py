"""Einstellungen: Firma, Bank, Nummern & Texte, E-Mail-Konten, Kategorien & Regeln, Mahnwesen, Datenordner."""
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QPlainTextEdit, QScrollArea, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import config, mail
from .common import FormDialog, ask, button, error, fill_table, info, make_table, selected_id
from .dialogs import COUNTRIES, FORMATS
from .pages import Page


class SettingsPage(Page):
    title = "Einstellungen"

    def __init__(self, svc, main):
        super().__init__(svc, main)
        self.tabs = QTabWidget()
        self.lay.addWidget(self.tabs, 1)
        self.w = {}
        s = svc.db.settings()

        def form_tab(name, fields, note=None):
            page = QWidget()
            v = QVBoxLayout(page)
            if note:
                lb = QLabel(note)
                lb.setWordWrap(True)
                lb.setObjectName("muted")
                v.addWidget(lb)
            f = QFormLayout()
            for key, label, typ, *extra in fields:
                val = s.get(key)
                if typ == "check":
                    w = QCheckBox()
                    w.setChecked(bool(val))
                elif typ == "int":
                    w = QSpinBox()
                    w.setRange(0, 100000)
                    w.setValue(int(val or 0))
                elif typ == "multiline":
                    w = QPlainTextEdit(str(val or ""))
                    w.setFixedHeight(70)
                elif typ == "combo":
                    w = QComboBox()
                    for code, text in extra[0]:
                        w.addItem(text, code)
                    w.setCurrentIndex(max(0, w.findData(val)))
                else:
                    w = QLineEdit(str(val or ""))
                    if extra:
                        w.setPlaceholderText(extra[0])
                self.w[key] = (w, typ)
                f.addRow(label, w)
            v.addLayout(f)
            v.addStretch()
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setWidget(page)
            self.tabs.addTab(sc, name)
            return v

        firm = form_tab("Firma", [
            ("company_name", "Firmenname *", "text"), ("owner_name", "Inhaber/in", "text"),
            ("street", "Straße und Nr. *", "text"), ("zip", "PLZ *", "text"), ("city", "Ort *", "text"),
            ("country", "Land", "combo", COUNTRIES), ("phone", "Telefon (Pflicht für XRechnung)", "text"),
            ("email", "E-Mail *", "text"), ("website", "Website", "text"),
            ("tax_number", "Steuernummer *", "text", "z. B. 12/345/67890"),
            ("vat_id", "USt-IdNr. (falls vorhanden)", "text", "DE123456789"),
            ("small_business", "Kleinunternehmer nach § 19 UStG", "check"),
            ("logo_path", "Logo (PNG/JPG)", "text", "Pfad zur Bilddatei")],
            "Diese Angaben erscheinen auf jedem Beleg. Pflichtangaben nach § 14 UStG: Name, Anschrift, "
            "Steuernummer oder USt-IdNr.")
        firm.insertWidget(firm.count() - 1, button("Logo auswählen …", self.pick_logo))

        form_tab("Bank && Zahlung", [
            ("bank_name", "Bank", "text"), ("account_holder", "Kontoinhaber", "text"), ("iban", "IBAN *", "text"),
            ("bic", "BIC", "text"), ("payment_days", "Zahlungsziel (Tage)", "int"),
            ("offer_valid_days", "Angebote gültig (Tage)", "int")])

        form_tab("Nummern && Texte", [
            ("invoice_number_format", "Rechnungsnummer", "text", "RE-{YYYY}-{NNNN}"),
            ("credit_number_format", "Stornonummer", "text"), ("offer_number_format", "Angebotsnummer", "text"),
            ("customer_number_format", "Kundennummer", "text"),
            ("default_format", "Standard-Rechnungsformat", "combo", FORMATS),
            ("invoice_intro", "Rechnung: Einleitung", "multiline"), ("invoice_outro", "Rechnung: Schluss", "multiline"),
            ("offer_intro", "Angebot: Einleitung", "multiline"), ("offer_outro", "Angebot: Schluss", "multiline"),
            ("mail_subject_invoice", "Mail-Betreff Rechnung", "text"),
            ("mail_body_invoice", "Mail-Text Rechnung", "multiline"),
            ("mail_subject_offer", "Mail-Betreff Angebot", "text"), ("mail_body_offer", "Mail-Text Angebot", "multiline"),
            ("mail_subject_dunning", "Mail-Betreff Mahnung", "text"),
            ("mail_body_dunning", "Mail-Text Mahnung", "multiline")],
            "Platzhalter: {YYYY} Jahr, {NNNN} laufende Nummer, {DUE} Fälligkeit. In Mails: {NUMMER}, {FIRMA}, "
            "{KUNDE}, {BETRAG}, {FAELLIG}, {STUFE}. Nummernformate nur ändern, bevor die erste Rechnung erstellt ist.")

        # ---- Mahnwesen
        mp = QWidget()
        mv = QVBoxLayout(mp)
        mf = QFormLayout()
        self.dun = []
        names = ["Zahlungserinnerung", "1. Mahnung", "2. Mahnung"]
        for i in range(3):
            fee = QDoubleSpinBox()
            fee.setRange(0, 1000)
            fee.setValue(float(s["dunning_fees"][i]))
            days = QSpinBox()
            days.setRange(1, 90)
            days.setValue(int(s["dunning_days"][i]))
            txt = QPlainTextEdit(s["dunning_texts"][i])
            txt.setFixedHeight(70)
            row = QHBoxLayout()
            row.addWidget(QLabel("Gebühr €"))
            row.addWidget(fee)
            row.addWidget(QLabel("Neue Frist (Tage)"))
            row.addWidget(days)
            row.addStretch()
            mf.addRow(f"<b>{names[i]}</b>", row)
            mf.addRow("Text", txt)
            self.dun.append((fee, days, txt))
        mv.addLayout(mf)
        mv.addStretch()
        self.tabs.addTab(mp, "Mahnwesen")

        # ---- E-Mail
        ep = QWidget()
        ev = QVBoxLayout(ep)
        lb = QLabel("Postfächer, die nach Rechnungen durchsucht werden (nur lesend), und das Konto für den Versand. "
                    "Passwörter liegen verschlüsselt in der Windows-Anmeldeinformationsverwaltung.<br>"
                    "<b>Gmail:</b> App-Passwort nötig (Google-Konto → Sicherheit → 2-Schritt-Verifizierung → "
                    "App-Passwörter). <b>Strato:</b> normales Postfach-Passwort.")
        lb.setWordWrap(True)
        ev.addWidget(lb)
        self.acc_tab = make_table(["Name", "Typ", "Benutzer", "IMAP", "Aktiv", "Letzter Abruf"], 2)
        ev.addWidget(self.acc_tab)
        row = QHBoxLayout()
        for t, fn in [("+ Strato", lambda: self.add_account("strato")), ("+ Gmail", lambda: self.add_account("gmail")),
                      ("+ Anderes IMAP", lambda: self.add_account("imap")), ("Bearbeiten", self.edit_account),
                      ("Passwort setzen", self.set_pw), ("Verbindung testen", self.test_acc),
                      ("Entfernen", self.del_account)]:
            row.addWidget(button(t, fn))
        row.addStretch()
        ev.addLayout(row)
        f2 = QFormLayout()
        self.send_acc = QComboBox()
        f2.addRow("Versand über Konto", self.send_acc)
        self.scan_days = QSpinBox()
        self.scan_days.setRange(1, 3650)
        self.scan_days.setValue(int(s.get("mail_scan_days", 365)))
        f2.addRow("Beim ersten Abruf zurück (Tage)", self.scan_days)
        self.auto = QSpinBox()
        self.auto.setRange(0, 1440)
        self.auto.setValue(int(s.get("auto_scan_minutes", 60)))
        f2.addRow("Automatisch abrufen alle (Min., 0 = aus)", self.auto)
        self.kw = QLineEdit(", ".join(s.get("scan_keywords", [])))
        f2.addRow("Suchbegriffe", self.kw)
        ev.addLayout(f2)
        ev.addStretch()
        self.tabs.addTab(ep, "E-Mail")

        # ---- Kategorien & Regeln
        cp = QWidget()
        cv = QVBoxLayout(cp)
        lb = QLabel("Kategorien sind die Ordner unter „Belege/Jahr/…“. Regeln: Absender-Regeln haben Vorrang, "
                    "sonst gewinnt die Kategorie mit den meisten Treffern in Betreff, Dateiname und PDF-Text.")
        lb.setWordWrap(True)
        cv.addWidget(lb)
        self.cats = QLineEdit(", ".join(s.get("categories", [])))
        f3 = QFormLayout()
        f3.addRow("Kategorien", self.cats)
        cv.addLayout(f3)
        self.rule_tab = make_table(["Kategorie", "Feld", "Suchbegriff", "Priorität"], 2)
        cv.addWidget(self.rule_tab, 1)
        row = QHBoxLayout()
        row.addWidget(button("+ Regel", self.add_rule))
        row.addWidget(button("Löschen", self.del_rule))
        row.addWidget(button("Jetzt alle Belege neu einsortieren", main.maintain))
        row.addStretch()
        cv.addLayout(row)
        self.tabs.addTab(cp, "Kategorien && Regeln")

        # ---- Darstellung
        dp2 = QWidget()
        dv2 = QVBoxLayout(dp2)
        f4 = QFormLayout()
        self.theme = QComboBox()
        for code, text in (("system", "Wie Windows (automatisch)"), ("dark", "Dunkel"), ("light", "Hell")):
            self.theme.addItem(text, code)
        self.theme.setCurrentIndex(max(0, self.theme.findData(s.get("theme", "system"))))
        self.theme.currentIndexChanged.connect(self._theme_changed)
        f4.addRow("Design", self.theme)
        dv2.addLayout(f4)
        dv2.addStretch()
        self.tabs.addTab(dp2, "Darstellung")

        # ---- Updates
        up = QWidget()
        uv = QVBoxLayout(up)
        from .. import updater
        uv.addWidget(QLabel(f"Installierte Version: <b>{config.APP_VERSION}</b><br>"
                            f"Updates kommen aus GitHub: github.com/{updater.REPO}"))
        self.auto_upd = QCheckBox("Beim Start automatisch nach Updates suchen")
        self.auto_upd.setChecked(bool(s.get("auto_update_check", True)))
        uv.addWidget(self.auto_upd)
        uv.addWidget(button("Jetzt nach Updates suchen", lambda: main.check_update(silent=False)))
        uv.addStretch()
        self.tabs.addTab(up, "Updates")

        # ---- Datenordner
        dp = QWidget()
        dv = QVBoxLayout(dp)
        self.dd = QLabel(f"Aktueller Datenordner:<br><b>{config.data_dir()}</b>")
        dv.addWidget(self.dd)
        dv.addWidget(button("Datenordner ändern … (Neustart nötig)", self.change_dir))
        dv.addStretch()
        self.tabs.addTab(dp, "Datenordner")

        self.toolbar("stretch", button("Einstellungen speichern", self.save, primary=True))

    # ------------------------------------------------------------------
    def refresh(self):
        accs = self.svc.db.get("mail_accounts") or []
        last = self.svc.db.get("mail_last_scan") or {}
        fill_table(self.acc_tab, [(i, [a["name"], a["kind"], a["user"], f"{a['imap_host']}:{a['imap_port']}",
                                       "ja" if a.get("active", True) else "nein", last.get(a["name"], "–")])
                                  for i, a in enumerate(accs)])
        cur = self.svc.db.get("send_account")
        self.send_acc.clear()
        for a in accs:
            self.send_acc.addItem(f"{a['name']} ({a['user']})", a["name"])
        if cur:
            self.send_acc.setCurrentIndex(max(0, self.send_acc.findData(cur)))
        field_de = {"any": "überall", "from": "Absender", "subject": "Betreff", "filename": "Dateiname", "text": "PDF-Text"}
        fill_table(self.rule_tab, [(r["id"], [r["category"], field_de.get(r["field"], r["field"]), r["pattern"],
                                              str(r["priority"])])
                                   for r in self.svc.db.q("SELECT * FROM category_rules ORDER BY category, pattern")])

    def save(self):
        db = self.svc.db
        for key, (w, typ) in self.w.items():
            if typ == "check":
                db.set(key, w.isChecked())
            elif typ == "int":
                db.set(key, w.value())
            elif typ == "multiline":
                db.set(key, w.toPlainText())
            elif typ == "combo":
                db.set(key, w.currentData())
            else:
                db.set(key, w.text().strip())
        db.set("dunning_fees", [f.value() for f, d, t in self.dun])
        db.set("dunning_days", [d.value() for f, d, t in self.dun])
        db.set("dunning_texts", [t.toPlainText() for f, d, t in self.dun])
        db.set("send_account", self.send_acc.currentData() or "")
        db.set("mail_scan_days", self.scan_days.value())
        db.set("auto_scan_minutes", self.auto.value())
        db.set("auto_update_check", self.auto_upd.isChecked())
        db.set("theme", self.theme.currentData())
        db.set("scan_keywords", [k.strip().lower() for k in self.kw.text().split(",") if k.strip()])
        cats = [c.strip() for c in self.cats.text().split(",") if c.strip()]
        if "Unsortiert" not in cats:
            cats.append("Unsortiert")
        db.set("categories", cats)
        db.log("einstellungen", "", "gespeichert")
        self.main.restart_timer()
        info(self, "Gespeichert.")
        self.main.refresh_all()

    def _theme_changed(self):
        self.svc.db.set("theme", self.theme.currentData())
        self.main.apply_theme()

    def pick_logo(self):
        f, _ = QFileDialog.getOpenFileName(self, "Logo wählen", "", "Bilder (*.png *.jpg *.jpeg)")
        if f:
            self.w["logo_path"][0].setText(f)

    # ---------------------------------------------------------------- Konten
    ACC_FIELDS = [("name", "Bezeichnung", "text", "z. B. Strato TJ"), ("user", "E-Mail / Benutzer", "text"),
                  ("imap_host", "IMAP-Server", "text"), ("imap_port", "IMAP-Port", "int"),
                  ("smtp_host", "SMTP-Server", "text"), ("smtp_port", "SMTP-Port (465 SSL / 587 STARTTLS)", "int"),
                  ("folders", "Ordner (leer = automatisch)", "text", "z. B. INBOX, Rechnungen"),
                  ("active", "Beim Abruf durchsuchen", "check")]

    def _accounts(self):
        return self.svc.db.get("mail_accounts") or []

    def add_account(self, kind):
        vals = dict(mail.PRESETS[kind], kind=kind, active=True,
                    name={"strato": "Strato", "gmail": "Gmail", "imap": "Postfach"}[kind])
        fields = self.ACC_FIELDS + [("password", "Passwort" + (" (App-Passwort!)" if kind == "gmail" else ""), "password")]
        dlg = FormDialog(self, "E-Mail-Konto", fields, vals)
        if not dlg.exec():
            return
        v = dlg.values()
        pw = v.pop("password")
        v["kind"] = kind
        v["folders"] = [x.strip() for x in v["folders"].split(",") if x.strip()] if v["folders"] else []
        accs = self._accounts()
        if any(a["name"] == v["name"] for a in accs):
            error(self, "Ein Konto mit diesem Namen existiert schon.")
            return
        if pw:
            try:
                mail.set_password(v, pw)
            except Exception as e:
                error(self, f"Passwort konnte nicht gespeichert werden: {e}")
        self.svc.db.set("mail_accounts", accs + [v])
        if not self.svc.db.get("send_account"):
            self.svc.db.set("send_account", v["name"])
        self.refresh()

    def edit_account(self):
        i = selected_id(self.acc_tab)
        if i is None:
            return
        accs = self._accounts()
        a = dict(accs[i])
        a["folders"] = ", ".join(a.get("folders") or [])
        dlg = FormDialog(self, "E-Mail-Konto", self.ACC_FIELDS, a)
        if dlg.exec():
            v = dlg.values()
            v["kind"] = accs[i]["kind"]
            v["folders"] = [x.strip() for x in v["folders"].split(",") if x.strip()]
            accs[i] = v
            self.svc.db.set("mail_accounts", accs)
            self.refresh()

    def set_pw(self):
        i = selected_id(self.acc_tab)
        if i is None:
            return
        a = self._accounts()[i]
        pw, ok = QInputDialog.getText(self, "Passwort", f"Passwort für {a['user']}:", QLineEdit.Password)
        if ok and pw:
            mail.set_password(a, pw)
            info(self, "Passwort gespeichert.")

    def test_acc(self):
        i = selected_id(self.acc_tab)
        if i is None:
            return
        try:
            info(self, mail.test_account(self._accounts()[i]))
        except Exception as e:
            error(self, f"Verbindung fehlgeschlagen: {e}")

    def del_account(self):
        i = selected_id(self.acc_tab)
        if i is not None and ask(self, "Konto entfernen? (Bereits importierte Belege bleiben erhalten.)"):
            accs = self._accounts()
            accs.pop(i)
            self.svc.db.set("mail_accounts", accs)
            self.refresh()

    # ---------------------------------------------------------------- Regeln
    def add_rule(self):
        cats = [(c, c) for c in self.svc.db.get("categories")]
        dlg = FormDialog(self, "Regel", [
            ("category", "Kategorie", "combo", cats),
            ("field", "Suchen in", "combo", [("from", "Absender"), ("any", "überall"), ("subject", "Betreff"),
                                              ("filename", "Dateiname"), ("text", "PDF-Text")]),
            ("pattern", "Suchbegriff", "text", "z. B. amazon.de oder filament"), ("priority", "Priorität (klein = zuerst)", "int")],
            {"priority": 50, "field": "from"})
        if dlg.exec():
            v = dlg.values()
            if v["pattern"]:
                self.svc.db.run("INSERT INTO category_rules (category, field, pattern, priority) VALUES (?,?,?,?)",
                                (v["category"], v["field"], v["pattern"].lower(), v["priority"]))
                self.refresh()

    def del_rule(self):
        rid = selected_id(self.rule_tab)
        if rid:
            self.svc.db.run("DELETE FROM category_rules WHERE id=?", (rid,))
            self.refresh()

    def change_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Neuer Datenordner")
        if d:
            info(self, "Bitte den bisherigen Datenordner komplett in den neuen Ordner kopieren und das Programm "
                       "neu starten.\n\nBisher: " + str(config.data_dir()))
            config.set_data_dir(Path(d))
