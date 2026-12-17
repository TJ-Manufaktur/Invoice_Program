"""Hauptfenster mit Navigation, automatischem Postfach-Abruf und Ordnerpflege."""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QMainWindow, QMessageBox, QStackedWidget, QWidget

from .. import config, mail, updater
from ..services import Service
from .common import Worker, apply_theme, error, info
from .pages import (ArchivePage, CustomersPage, DashboardPage, DunningPage, InvoicesPage, ItemsPage, OffersPage,
                    ReceiptsPage)
from .settings_page import SettingsPage

NAV = [("dashboard", "  Übersicht", DashboardPage), ("invoices", "  Rechnungen", InvoicesPage),
       ("offers", "  Angebote", OffersPage), ("customers", "  Kunden", CustomersPage),
       ("items", "  Artikel & Leistungen", ItemsPage), ("dunning", "  Mahnwesen", DunningPage),
       ("receipts", "  Eingangsbelege", ReceiptsPage), ("archive", "  Archiv & Export", ArchivePage),
       ("settings", "  Einstellungen", SettingsPage)]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.svc = Service()
        self.setWindowTitle(f"{config.APP_NAME} {config.APP_VERSION} – {self.svc.db.get('company_name')}")
        ico = config.app_dir() / "icon.ico"
        if ico.exists():
            self.setWindowIcon(QIcon(str(ico)))
        self.resize(1360, 860)
        self.apply_theme()
        try:  # Windows-Design (hell/dunkel) live folgen
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.styleHints().colorSchemeChanged.connect(lambda *_: self.apply_theme())
        except Exception:
            pass
        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(220)
        self.stack = QStackedWidget()
        self.pages = {}
        for key, label, cls in NAV:
            self.nav.addItem(label)
            page = cls(self.svc, self)
            self.pages[key] = page
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self._switch)
        lay.addWidget(self.nav)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.worker = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.scan_mail(silent=True))
        self.restart_timer()
        self.nav.setCurrentRow(0)
        try:
            self.svc.backup()
            self.svc.maintain_folders()
        except Exception as e:
            self.statusBar().showMessage(f"Ordnerpflege: {e}", 8000)
        QTimer.singleShot(4000, lambda: self.scan_mail(silent=True))
        self.upd_worker = None
        if self.svc.db.get("auto_update_check", True):
            QTimer.singleShot(8000, lambda: self.check_update(silent=True))

    def apply_theme(self):
        apply_theme(self.svc.db.get("theme", "system"))
        if hasattr(self, "stack"):
            self.refresh_all()

    def _switch(self, row):
        self.stack.setCurrentIndex(row)
        self.stack.currentWidget().refresh()

    def go(self, key, action=None):
        keys = [k for k, *_ in NAV]
        self.nav.setCurrentRow(keys.index(key))
        if action == "new":
            self.pages[key].new()

    def refresh_all(self):
        self.stack.currentWidget().refresh()

    def restart_timer(self):
        mins = int(self.svc.db.get("auto_scan_minutes") or 0)
        self.timer.stop()
        if mins > 0:
            self.timer.start(mins * 60 * 1000)

    # ---------------------------------------------------------------- Hintergrundjobs
    def scan_mail(self, silent=False):
        if self.worker and self.worker.isRunning():
            if not silent:
                info(self, "Der Abruf läuft bereits.")
            return
        if not self.svc.db.get("mail_accounts"):
            if not silent:
                info(self, "Bitte zuerst unter Einstellungen → E-Mail ein Konto (Strato/Gmail) anlegen.")
            return

        def job(progress):
            svc = Service()  # eigene DB-Verbindung im Thread
            res = mail.scan_all(svc, progress)
            res["_ordner"] = svc.maintain_folders()
            return res

        self.worker = Worker(job)
        self.worker.progress.connect(lambda m: self.statusBar().showMessage(m))
        self.worker.done.connect(lambda r: self._scan_done(r, silent))
        self.worker.failed.connect(lambda e: (self.statusBar().showMessage(f"Abruf fehlgeschlagen: {e}", 10000),
                                              None if silent else error(self, e)))
        self.statusBar().showMessage("Postfächer werden durchsucht …")
        self.worker.start()

    def _scan_done(self, res, silent):
        parts = []
        new = 0
        for acc, st in res.items():
            if acc.startswith("_"):
                continue
            if "fehler_text" in st:
                parts.append(f"{acc}: Fehler – {st['fehler_text']}")
            else:
                new += st.get("neue_belege", 0)
                parts.append(f"{acc}: {st.get('neue_belege', 0)} neue Belege ({st.get('gepruefte_mails', 0)} Mails geprüft)")
        self.statusBar().showMessage(" | ".join(parts), 15000)
        self.refresh_all()
        if not silent:
            info(self, "\n".join(parts) or "Fertig.")

    def maintain(self):
        try:
            st = self.svc.maintain_folders()
            info(self, f"Ordner aufgeräumt:\n• {st['neu']} neue Dateien aus „_Neu“ importiert\n"
                       f"• {st['verschoben_erkannt']} von Hand verschobene Belege übernommen\n"
                       f"• {st['neu_sortiert']} Belege nach Regeln neu einsortiert"
                       + (f"\n• {st['fehlend']} Belege nicht gefunden (gelöscht?)" if st["fehlend"] else ""))
        except Exception as e:
            error(self, e)
        self.refresh_all()

    # ---------------------------------------------------------------- Updates
    def check_update(self, silent=False):
        if not updater.is_installed():
            if not silent:
                info(self, "Updates werden nur in der installierten Version eingespielt.\n"
                           "Beim Start aus dem Quellcode bitte die neuen Dateien von GitHub holen (git pull).")
            return
        if self.upd_worker and self.upd_worker.isRunning():
            return
        self.upd_worker = Worker(lambda progress: updater.check())
        self.upd_worker.done.connect(lambda r: self._update_found(r, silent))
        self.upd_worker.failed.connect(lambda e: None if silent else error(self, f"Update-Prüfung fehlgeschlagen: {e}"))
        self.upd_worker.start()

    def _update_found(self, res, silent):
        if not res["available"]:
            if not silent:
                info(self, f"Du hast die neueste Version ({res['current']}).")
            return
        notes = res["notes"].strip()
        text = (f"Version {res['latest']} ist verfügbar (installiert: {res['current']}).\n\n"
                + (notes[:1500] + "\n\n" if notes else "")
                + "Jetzt aktualisieren? Das Programm wird dafür kurz beendet und danach neu gestartet. "
                  "Deine Daten bleiben unverändert.")
        if QMessageBox.question(self, "Update verfügbar", text) != QMessageBox.Yes:
            return
        try:
            self.svc.backup()
        except Exception:
            pass

        def job(progress):
            return updater.download_setup(res, progress)
        self.upd_worker = Worker(job)
        self.upd_worker.progress.connect(lambda m: self.statusBar().showMessage(m))
        self.upd_worker.done.connect(self._run_update)
        self.upd_worker.failed.connect(lambda e: error(self, f"Update fehlgeschlagen: {e}"))
        self.upd_worker.start()

    def _run_update(self, path):
        self.svc.db.log("update", config.APP_VERSION, f"Installer gestartet: {path}")
        updater.run_setup(path)
        from PySide6.QtWidgets import QApplication
        QApplication.quit()
