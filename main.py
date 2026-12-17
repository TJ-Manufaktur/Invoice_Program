"""TJ-Rechnungen – Rechnungsprogramm mit E-Rechnung (ZUGFeRD/XRechnung), Mahnwesen und Belegarchiv."""
import sys
import traceback

from PySide6.QtWidgets import QApplication, QMessageBox

from app import config


def main():
    if "--selftest" in sys.argv:
        from app import selftest
        sys.exit(0 if selftest.run() else 1)
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)
    app.setStyle("Fusion")
    from PySide6.QtCore import QLocale
    QLocale.setDefault(QLocale(QLocale.German, QLocale.Germany))

    def excepthook(t, v, tb):
        log = config.data_dir() / "fehler.log"
        with open(log, "a", encoding="utf-8") as f:
            f.write("".join(traceback.format_exception(t, v, tb)) + "\n")
        QMessageBox.critical(None, "Unerwarteter Fehler", f"{v}\n\nDetails stehen in:\n{log}")
    sys.excepthook = excepthook

    from app.ui.main_window import MainWindow
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
