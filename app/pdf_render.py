"""PDF-Erzeugung für Rechnungen, Angebote, Stornos und Mahnungen (DIN-5008-Layout)."""
import io
import os
from datetime import date

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle, KeepTogether)

from . import config
from .einvoice import UNITS, compute_totals, money, D

_fonts_ok = False


def _fonts():
    global _fonts_ok
    if not _fonts_ok:
        pdfmetrics.registerFont(TTFont("TJ", config.font_path(False)))
        pdfmetrics.registerFont(TTFont("TJ-Bold", config.font_path(True)))
        pdfmetrics.registerFontFamily("TJ", normal="TJ", bold="TJ-Bold", italic="TJ", boldItalic="TJ-Bold")
        _fonts_ok = True


def eur(x) -> str:
    s = f"{money(x):,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def num(x) -> str:
    v = D(x).normalize()
    s = f"{v:f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def de_date(iso) -> str:
    if not iso:
        return ""
    y, m, d = str(iso)[:10].split("-")
    return f"{d}.{m}.{y}"


def esc(s) -> str:
    return (str(s or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")


ACCENT = colors.HexColor("#1f4e79")


def _styles():
    _fonts()
    return {
        "n": ParagraphStyle("n", fontName="TJ", fontSize=10, leading=13.5),
        "s": ParagraphStyle("s", fontName="TJ", fontSize=8.5, leading=11),
        "title": ParagraphStyle("t", fontName="TJ-Bold", fontSize=15, leading=19, textColor=ACCENT),
        "cell": ParagraphStyle("c", fontName="TJ", fontSize=9.5, leading=12),
        "cellb": ParagraphStyle("cb", fontName="TJ-Bold", fontSize=9.5, leading=12),
        "cellr": ParagraphStyle("cr", fontName="TJ", fontSize=9.5, leading=12, alignment=2),
        "cellrb": ParagraphStyle("crb", fontName="TJ-Bold", fontSize=9.5, leading=12, alignment=2),
        "desc": ParagraphStyle("d", fontName="TJ", fontSize=8.5, leading=11, textColor=colors.HexColor("#555555")),
    }


def _page_decor(seller, info_rows, buyer):
    """Kopf (Absender, Logo), Anschriftfeld, Infoblock und Fußzeile."""
    def draw(c, doc):
        _fonts()
        W, H = A4
        c.saveState()
        # Logo / Firmenname oben rechts
        logo = seller.get("logo_path")
        if logo and os.path.exists(logo):
            try:
                c.drawImage(logo, W - 20 * mm - 50 * mm, H - 35 * mm, width=50 * mm, height=22 * mm,
                            preserveAspectRatio=True, anchor="ne", mask="auto")
            except Exception:
                logo = None
        if not logo or not os.path.exists(logo):
            c.setFont("TJ-Bold", 18)
            c.setFillColor(ACCENT)
            c.drawRightString(W - 20 * mm, H - 25 * mm, seller.get("name", ""))
            c.setFont("TJ", 9)
            c.setFillColor(colors.HexColor("#555555"))
            c.drawRightString(W - 20 * mm, H - 30 * mm, seller.get("website", ""))
        if doc.page == 1:
            # Rücksendeangabe + Anschrift (Fensterposition DIN 5008 Form B)
            c.setFillColor(colors.HexColor("#666666"))
            c.setFont("TJ", 7)
            c.drawString(25 * mm, H - 50 * mm, " · ".join(filter(None, [
                seller.get("name"), seller.get("street"), f"{seller.get('zip', '')} {seller.get('city', '')}".strip()])))
            c.setFillColor(colors.black)
            c.setFont("TJ", 10)
            y = H - 57 * mm
            lines = [buyer.get("name"), buyer.get("contact"), buyer.get("street"),
                     f"{buyer.get('zip', '')} {buyer.get('city', '')}".strip()]
            if (buyer.get("country") or "DE").upper() != "DE":
                lines.append(buyer.get("country"))
            for ln in filter(None, lines):
                c.drawString(25 * mm, y, ln)
                y -= 4.6 * mm
            # Infoblock rechts
            y = H - 50 * mm
            for label, val in info_rows:
                c.setFont("TJ", 9)
                c.setFillColor(colors.HexColor("#555555"))
                c.drawString(125 * mm, y, label)
                c.setFillColor(colors.black)
                c.drawRightString(W - 20 * mm, y, val)
                y -= 4.8 * mm
        # Fußzeile
        c.setStrokeColor(colors.HexColor("#cccccc"))
        c.line(20 * mm, 24 * mm, W - 20 * mm, 24 * mm)
        c.setFont("TJ", 7.3)
        c.setFillColor(colors.HexColor("#555555"))
        col1 = [seller.get("name"), seller.get("owner"), seller.get("street"),
                f"{seller.get('zip', '')} {seller.get('city', '')}".strip()]
        col2 = [f"Tel.: {seller['phone']}" if seller.get("phone") else "",
                seller.get("email"), seller.get("website")]
        col3 = [f"Steuernummer: {seller['tax_number']}" if seller.get("tax_number") else "",
                f"USt-IdNr.: {seller['vat_id']}" if seller.get("vat_id") else ""]
        col4 = [seller.get("bank_name"), f"IBAN: {seller['iban']}" if seller.get("iban") else "",
                f"BIC: {seller['bic']}" if seller.get("bic") else ""]
        for i, col in enumerate([col1, col2, col3, col4]):
            y = 20 * mm
            for ln in filter(None, col):
                c.drawString(20 * mm + i * 44 * mm, y, ln)
                y -= 3.3 * mm
        c.drawRightString(W - 20 * mm, 8 * mm, f"Seite {doc.page}")
        c.restoreState()
    return draw


def _build(story, seller, info_rows, buyer) -> bytes:
    buf = io.BytesIO()
    W, H = A4
    doc = BaseDocTemplate(buf, pagesize=A4, title=info_rows[0][1] if info_rows else "",
                          author=seller.get("name", ""), creator="TJ-Rechnungen")
    first = Frame(20 * mm, 30 * mm, W - 40 * mm, H - 30 * mm - 98 * mm, id="first")
    later = Frame(20 * mm, 30 * mm, W - 40 * mm, H - 30 * mm - 42 * mm, id="later")
    deco = _page_decor(seller, info_rows, buyer)
    doc.addPageTemplates([PageTemplate("First", [first], onPage=deco, autoNextPageTemplate="Later"),
                          PageTemplate("Later", [later], onPage=deco)])
    doc.build(story)
    return buf.getvalue()


def _positions_table(positions, small_business, st, show_tax):
    head = ["Pos.", "Bezeichnung", "Menge", "Einzelpreis", "Gesamt"]
    widths = [13 * mm, 85 * mm, 24 * mm, 24 * mm, 24 * mm]
    if show_tax:
        head.insert(4, "USt")
        widths = [13 * mm, 75 * mm, 22 * mm, 24 * mm, 12 * mm, 24 * mm]
    data = [[Paragraph(h, st["cellb"] if i < 2 else st["cellrb"]) for i, h in enumerate(head)]]
    for i, p in enumerate(positions, 1):
        name = Paragraph(f"<b>{esc(p['name'])}</b>" + (f"<br/><font size=8.5 color='#555555'>{esc(p['description'])}</font>"
                                                       if p.get("description") else ""), st["cell"])
        row = [Paragraph(str(i), st["cell"]), name,
               Paragraph(f"{num(p['qty'])} {UNITS.get(p.get('unit') or 'C62', p.get('unit'))}", st["cellr"]),
               Paragraph(eur(p["price"]), st["cellr"]),
               Paragraph(eur(D(p["qty"]) * D(p["price"])), st["cellr"])]
        if show_tax:
            row.insert(4, Paragraph(f"{num(p['tax_rate'])} %", st["cellr"]))
        data.append(row)
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, ACCENT),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#dddddd")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _totals_table(positions, small_business, st):
    net, tax, gross, groups = compute_totals(positions, small_business)
    rows = []
    if small_business:
        rows.append(["Gesamtbetrag", eur(gross)])
    else:
        rows.append(["Summe netto", eur(net)])
        for (cat, rate), base in sorted(groups.items()):
            rows.append([f"zzgl. {num(rate)} % USt auf {eur(base)}", eur(base * rate / 100)])
        rows.append(["Gesamtbetrag", eur(gross)])
    data = [[Paragraph(esc(a), st["cellb"] if i == len(rows) - 1 else st["cell"]),
             Paragraph(b, st["cellrb"] if i == len(rows) - 1 else st["cellr"])] for i, (a, b) in enumerate(rows)]
    t = Table(data, colWidths=[70 * mm, 30 * mm], hAlign="RIGHT")
    t.setStyle(TableStyle([("LINEABOVE", (0, -1), (-1, -1), 0.8, ACCENT),
                           ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return t, gross


def salutation(buyer):
    return "Sehr geehrte Damen und Herren," if not buyer.get("contact") else f"Guten Tag {buyer['contact']},"


def render_document(doc: dict, positions: list, seller: dict, buyer: dict) -> bytes:
    """doc: kind (offer|invoice|credit), number, doc_date, delivery_date, due_date, valid_until,
    subject, intro, outro, small_business, buyer_reference, preceding_number"""
    st = _styles()
    kind = doc["kind"]
    sb = bool(doc.get("small_business"))
    title = {"offer": "Angebot", "invoice": "Rechnung", "credit": "Stornorechnung"}[kind]
    info = [(f"{title}snummer" if kind != "credit" else "Storno-Nr.", doc.get("number") or "ENTWURF"),
            ("Datum", de_date(doc.get("doc_date")))]
    if buyer.get("number"):
        info.append(("Kundennummer", buyer["number"]))
    if kind != "offer" and doc.get("delivery_date"):
        info.append(("Leistungsdatum", de_date(doc["delivery_date"])))
    if kind == "invoice" and doc.get("due_date"):
        info.append(("Zahlbar bis", de_date(doc["due_date"])))
    if kind == "offer" and doc.get("valid_until"):
        info.append(("Gültig bis", de_date(doc["valid_until"])))
    if doc.get("buyer_reference"):
        info.append(("Ihre Referenz", doc["buyer_reference"]))

    story = [Paragraph(f"{title} {esc(doc.get('number') or '(Entwurf)')}", st["title"])]
    if doc.get("subject"):
        story.append(Paragraph(esc(doc["subject"]), st["n"]))
    story.append(Spacer(1, 6 * mm))
    if kind == "credit" and doc.get("preceding_number"):
        story.append(Paragraph(f"Hiermit stornieren wir die Rechnung <b>{esc(doc['preceding_number'])}</b> "
                               f"vom {de_date(doc.get('preceding_date'))} vollständig.", st["n"]))
        story.append(Spacer(1, 4 * mm))
    elif doc.get("intro"):
        story.append(Paragraph(esc(salutation(buyer)), st["n"]))
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(esc(doc["intro"]), st["n"]))
        story.append(Spacer(1, 5 * mm))
    story.append(_positions_table(positions, sb, st, show_tax=not sb))
    story.append(Spacer(1, 3 * mm))
    tot, gross = _totals_table(positions, sb, st)
    story.append(tot)
    story.append(Spacer(1, 6 * mm))
    tail = []
    if sb:
        tail.append(Paragraph("Gemäß § 19 UStG wird keine Umsatzsteuer berechnet.", st["n"]))
        tail.append(Spacer(1, 3 * mm))
    if doc.get("outro"):
        tail.append(Paragraph(esc(doc["outro"].replace("{DUE}", de_date(doc.get("due_date")))), st["n"]))
    if kind == "invoice" and doc.get("format") in ("zugferd", "xrechnung"):
        tail.append(Spacer(1, 3 * mm))
        tail.append(Paragraph("Diese Rechnung enthält strukturierte Rechnungsdaten (E-Rechnung nach EN 16931)."
                              if doc.get("format") == "zugferd" else
                              "Sichtbelegdarstellung – maßgeblich ist die beigefügte XRechnung (XML).", st["s"]))
    story.append(KeepTogether(tail))
    return _build(story, seller, info, buyer)


DUN_TITLES = ["Zahlungserinnerung", "1. Mahnung", "2. Mahnung"]


def render_dunning(level: int, invoice: dict, seller: dict, buyer: dict, open_amount, fee, new_due, text) -> bytes:
    st = _styles()
    title = DUN_TITLES[min(level, len(DUN_TITLES)) - 1]
    info = [("Datum", de_date(date.today().isoformat())), ("Rechnungsnummer", invoice["number"])]
    if buyer.get("number"):
        info.append(("Kundennummer", buyer["number"]))
    story = [Paragraph(title, st["title"]), Spacer(1, 6 * mm),
             Paragraph(esc(salutation(buyer)), st["n"]), Spacer(1, 2 * mm),
             Paragraph(esc(text.replace("{DUE}", de_date(new_due))), st["n"]), Spacer(1, 6 * mm)]
    rows = [["Rechnung", "Datum", "Fällig seit", "Offen"],
            [invoice["number"], de_date(invoice["doc_date"]), de_date(invoice["due_date"]), eur(open_amount)]]
    total = D(open_amount)
    if D(fee) > 0:
        rows.append(["Mahngebühr", "", "", eur(fee)])
        total += D(fee)
    rows.append(["Zu zahlen", "", "", eur(total)])
    data = [[Paragraph(esc(c), st["cellb"] if (r == 0 or r == len(rows) - 1) else st["cell"]) if j < 3 else
             Paragraph(esc(c), st["cellrb"] if (r == 0 or r == len(rows) - 1) else st["cellr"])
             for j, c in enumerate(row)] for r, row in enumerate(rows)]
    t = Table(data, colWidths=[55 * mm, 35 * mm, 35 * mm, 45 * mm])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.8, ACCENT),
                           ("LINEABOVE", (0, -1), (-1, -1), 0.8, ACCENT)]))
    story += [t, Spacer(1, 6 * mm),
              Paragraph(f"Bitte überweisen Sie den Betrag auf das unten genannte Konto unter Angabe der "
                        f"Rechnungsnummer <b>{esc(invoice['number'])}</b>.", st["n"]), Spacer(1, 3 * mm),
              Paragraph("Sollten Sie die Zahlung bereits veranlasst haben, betrachten Sie dieses Schreiben bitte "
                        "als gegenstandslos.", st["n"]), Spacer(1, 6 * mm),
              Paragraph("Mit freundlichen Grüßen", st["n"]), Paragraph(esc(seller.get("name")), st["n"])]
    return _build(story, seller, info, buyer)
