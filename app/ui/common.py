"""Gemeinsame UI-Bausteine."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QDate, QUrl, QThread, Signal, QObject
from PySide6.QtGui import QDesktopServices, QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

STATUS_DE = {"draft": "Entwurf", "final": "Offen", "sent": "Versendet", "paid": "Bezahlt",
             "cancelled": "Storniert", "accepted": "Angenommen", "rejected": "Abgelehnt", "invoiced": "Berechnet"}
FORMAT_DE = {"zugferd": "ZUGFeRD (PDF+XML)", "xrechnung": "XRechnung (XML)", "pdf": "Nur PDF"}

THEMES = {
    "light": dict(window="#f6f7f9", base="#ffffff", alt="#f7f9fb", text="#1f2d3d", muted="#5f6b7a",
                  button="#ffffff", button_hover="#eef4fb", border="#c4ccd6", grid="#eceff3", header="#eef1f5",
                  sel="#cfe3f7", sel_text="#000000", accent="#1f4e79", accent_hover="#2a5f91", nav="#1f2d3d",
                  nav_text="#dfe6ee", danger="#b00020", success="#1b7f3b", disabled="#8a929c",
                  hint_bg="#fff6e0", hint_text="#8a5a00", link="#1f4e79"),
    "dark": dict(window="#1b1f24", base="#23282f", alt="#292f37", text="#e6e9ee", muted="#a3adb9",
                 button="#2d343d", button_hover="#38414c", border="#47515d", grid="#323941", header="#2b3139",
                 sel="#2f5d8a", sel_text="#ffffff", accent="#3a78b5", accent_hover="#4a89c7", nav="#14181d",
                 nav_text="#cfd6de", danger="#ff6b6b", success="#5fd38d", disabled="#7b8590",
                 hint_bg="#3a3020", hint_text="#ffd48a", link="#7ab4ff"),
}
THEME = dict(THEMES["light"])


def build_style(t):
    return f"""
QMainWindow, QDialog, QMessageBox, QTabWidget::pane, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {t['window']}; color: {t['text']}; }}
QWidget {{ color: {t['text']}; }}
QListWidget#nav {{ outline: none; background: {t['nav']}; color: {t['nav_text']}; border: none; font-size: 14px; padding-top: 8px; }}
QListWidget#nav::item {{ padding: 11px 16px; }}
QListWidget#nav::item:selected {{ background: {t['accent']}; color: white; border-left: 4px solid #4da3ff; }}
QLabel#h1 {{ font-size: 20px; font-weight: 600; color: {t['text']}; }}
QLabel#muted {{ color: {t['muted']}; }}
QLabel#hint {{ color: {t['hint_text']}; background: {t['hint_bg']}; padding: 8px; border-radius: 5px; }}
QLabel#kpi {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 14px; font-size: 13px; }}
QPushButton {{ padding: 6px 12px; border: 1px solid {t['border']}; border-radius: 5px; background: {t['button']}; color: {t['text']}; }}
QPushButton:hover {{ background: {t['button_hover']}; }}
QPushButton:disabled {{ color: {t['disabled']}; }}
QPushButton#primary {{ background: {t['accent']}; color: white; border-color: {t['accent']}; }}
QPushButton#primary:hover {{ background: {t['accent_hover']}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QListWidget {{
    background: {t['base']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 4px; padding: 3px;
    selection-background-color: {t['sel']}; selection-color: {t['sel_text']}; }}
QComboBox QAbstractItemView, QCalendarWidget QAbstractItemView {{ background: {t['base']}; color: {t['text']}; selection-background-color: {t['sel']}; selection-color: {t['sel_text']}; }}
QTableWidget {{ background: {t['base']}; alternate-background-color: {t['alt']}; color: {t['text']}; gridline-color: {t['grid']};
    selection-background-color: {t['sel']}; selection-color: {t['sel_text']}; border: 1px solid {t['border']}; }}
QHeaderView::section {{ background: {t['header']}; color: {t['text']}; padding: 5px; border: none; border-bottom: 1px solid {t['border']}; font-weight: 600; }}
QTableCornerButton::section {{ background: {t['header']}; border: none; }}
QTabBar::tab {{ background: {t['header']}; color: {t['text']}; padding: 7px 14px; border: 1px solid {t['border']}; border-bottom: none;
    border-top-left-radius: 5px; border-top-right-radius: 5px; margin-right: 2px; }}
QTabBar::tab:selected {{ background: {t['base']}; font-weight: 600; }}
QTabWidget::pane {{ border: 1px solid {t['border']}; }}
QCheckBox {{ color: {t['text']}; }}
QToolTip {{ background: {t['base']}; color: {t['text']}; border: 1px solid {t['border']}; }}
QStatusBar {{ background: {t['window']}; color: {t['muted']}; }}
"""


def system_is_dark() -> bool:
    try:
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        return False


def apply_theme(mode: str = "system"):
    """mode: system | light | dark – setzt Palette und Stylesheet für die ganze Anwendung (auch Dialoge)."""
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    name = ("dark" if system_is_dark() else "light") if mode == "system" else mode
    t = THEMES.get(name, THEMES["light"])
    THEME.clear()
    THEME.update(t, name=name)
    pal = QPalette()
    roles = {QPalette.Window: t["window"], QPalette.WindowText: t["text"], QPalette.Base: t["base"],
             QPalette.AlternateBase: t["alt"], QPalette.Text: t["text"], QPalette.Button: t["button"],
             QPalette.ButtonText: t["text"], QPalette.Highlight: t["sel"], QPalette.HighlightedText: t["sel_text"],
             QPalette.ToolTipBase: t["base"], QPalette.ToolTipText: t["text"], QPalette.PlaceholderText: t["muted"],
             QPalette.Link: t["link"], QPalette.BrightText: "#ffffff"}
    for role, col in roles.items():
        pal.setColor(role, QColor(col))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(t["disabled"]))
    app.setPalette(pal)
    app.setStyleSheet(build_style(t))
    return name


def muted(text="", wrap=True):
    lb = QLabel(text)
    lb.setObjectName("muted")
    lb.setWordWrap(wrap)
    return lb


def h1(text):
    lb = QLabel(text)
    lb.setObjectName("h1")
    return lb


def button(text, slot=None, primary=False):
    b = QPushButton(text)
    if primary:
        b.setObjectName("primary")
    if slot:
        b.clicked.connect(slot)
    return b


def de_money(x):
    if x is None:
        return ""
    s = f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s + " €"


def de_date(iso):
    if not iso:
        return ""
    p = str(iso)[:10].split("-")
    return f"{p[2]}.{p[1]}.{p[0]}" if len(p) == 3 else iso


def make_table(headers, stretch_col=1):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.ExtendedSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.setAlternatingRowColors(True)
    t.setSortingEnabled(True)
    hh = t.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeToContents)
    if stretch_col is not None:
        hh.setSectionResizeMode(stretch_col, QHeaderView.Stretch)
    return t


class NumItem(QTableWidgetItem):
    """Tabellenzelle, die numerisch sortiert."""
    def __init__(self, text, value):
        super().__init__(text)
        self.value = value or 0
        self.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other):
        return self.value < getattr(other, "value", 0)


def fill_table(t, rows, colors=None):
    """rows: Liste von (id, [Zellen]) – Zelle ist str oder (text, Zahl)."""
    t.setSortingEnabled(False)
    t.setRowCount(0)
    for r, (rid, cells) in enumerate(rows):
        t.insertRow(r)
        for c, val in enumerate(cells):
            it = NumItem(val[0], val[1]) if isinstance(val, tuple) else QTableWidgetItem("" if val is None else str(val))
            it.setData(Qt.UserRole, rid)
            if colors and colors[r]:
                it.setForeground(QColor(THEME.get(colors[r], colors[r])))
            t.setItem(r, c, it)
    t.setSortingEnabled(True)


def selected_ids(t):
    ids = []
    for idx in t.selectionModel().selectedRows():
        it = t.item(idx.row(), 0)
        if it is not None:
            ids.append(it.data(Qt.UserRole))
    return ids


def selected_id(t):
    ids = selected_ids(t)
    return ids[0] if ids else None


def open_path(path):
    if not path:
        return
    p = Path(path)
    if sys.platform.startswith("win"):
        os.startfile(str(p))  # noqa
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


def open_bytes_temp(data: bytes, suffix=".pdf", name="vorschau"):
    fd, path = tempfile.mkstemp(prefix=name + "_", suffix=suffix)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    open_path(path)


def error(parent, exc):
    QMessageBox.warning(parent, "Hinweis", str(exc))


def info(parent, text):
    QMessageBox.information(parent, "Info", text)


def ask(parent, text) -> bool:
    return QMessageBox.question(parent, "Bitte bestätigen", text) == QMessageBox.Yes


def to_qdate(iso):
    if not iso:
        return QDate.currentDate()
    return QDate.fromString(str(iso)[:10], "yyyy-MM-dd")


class FormDialog(QDialog):
    """Einfacher Formular-Dialog. fields: (key, label, typ, extra)
    typ: text | multiline | number | int | date | combo | check | password"""
    def __init__(self, parent, title, fields, values=None, hint=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(480)
        values = values or {}
        lay = QVBoxLayout(self)
        if hint:
            lb = muted(hint)
            lay.addWidget(lb)
        form = QFormLayout()
        self.w = {}
        for f in fields:
            key, label, typ = f[0], f[1], f[2]
            extra = f[3] if len(f) > 3 else None
            v = values.get(key)
            if typ == "multiline":
                w = QPlainTextEdit(str(v or ""))
                w.setFixedHeight(80)
            elif typ == "number":
                w = QDoubleSpinBox()
                w.setRange(-1e9, 1e9)
                w.setDecimals(2)
                w.setValue(float(v or 0))
            elif typ == "int":
                w = QSpinBox()
                w.setRange(0, 100000)
                w.setValue(int(v or 0))
            elif typ == "date":
                w = QDateEdit(to_qdate(v))
                w.setCalendarPopup(True)
                w.setDisplayFormat("dd.MM.yyyy")
            elif typ == "combo":
                w = QComboBox()
                for code, text in extra:
                    w.addItem(text, code)
                if v is not None:
                    i = w.findData(v)
                    if i >= 0:
                        w.setCurrentIndex(i)
            elif typ == "check":
                w = QCheckBox()
                w.setChecked(bool(v))
            else:
                w = QLineEdit(str(v or ""))
                if typ == "password":
                    w.setEchoMode(QLineEdit.Password)
                if extra:
                    w.setPlaceholderText(extra)
            self.w[key] = (w, typ)
            form.addRow(label, w)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Speichern")
        bb.button(QDialogButtonBox.Cancel).setText("Abbrechen")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self):
        out = {}
        for k, (w, typ) in self.w.items():
            if typ == "multiline":
                out[k] = w.toPlainText()
            elif typ in ("number", "int"):
                out[k] = w.value()
            elif typ == "date":
                out[k] = w.date().toString("yyyy-MM-dd")
            elif typ == "combo":
                out[k] = w.currentData()
            elif typ == "check":
                out[k] = w.isChecked()
            else:
                out[k] = w.text().strip()
        return out


class Worker(QThread):
    """Führt eine Funktion im Hintergrund aus (eigene DB-Verbindung im Thread)."""
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit))
        except Exception as e:
            self.failed.emit(str(e))
