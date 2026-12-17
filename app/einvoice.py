"""E-Rechnung nach EN 16931: Erzeugen (ZUGFeRD/Factur-X und XRechnung, Syntax CII)
und Einlesen eingehender E-Rechnungen (CII und UBL, auch aus ZUGFeRD-PDFs)."""
from decimal import Decimal, ROUND_HALF_UP
from lxml import etree

NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
}
GUIDELINE = {
    "zugferd": "urn:cen.eu:en16931:2017",
    "xrechnung": "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0",
}
SMALL_BUSINESS_REASON = "Kein Ausweis von Umsatzsteuer, da Kleinunternehmer gemäß § 19 UStG"

# Einheiten (UN/ECE Recommendation 20)
UNITS = {
    "C62": "Stück", "H87": "Stück", "HUR": "Std.", "MIN": "Min.", "DAY": "Tag(e)",
    "KGM": "kg", "GRM": "g", "MTR": "m", "MTK": "m²", "LTR": "l", "LS": "pauschal", "SET": "Set",
}


def D(x) -> Decimal:
    return Decimal(str(x or 0))


def money(x) -> Decimal:
    return D(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt(x) -> str:
    return str(money(x))


def dec(x, min_places=0) -> str:
    """Dezimalzahl ohne wissenschaftliche Schreibweise (z. B. 10 statt 1E+1)."""
    s = format(D(x).quantize(Decimal("0.0001")).normalize(), "f")
    if "." not in s:
        s += "." if min_places else ""
    whole, _, frac = s.partition(".")
    frac = frac.ljust(min_places, "0")
    return f"{whole}.{frac}" if frac else whole


def compute_totals(positions, small_business: bool):
    """Gibt (Netto, Steuer, Brutto, Steuergruppen {(Kategorie, Satz): Basis}) zurück."""
    groups = {}
    net = Decimal("0")
    for p in positions:
        line = money(D(p["qty"]) * D(p["price"]))
        net += line
        if small_business:
            key = ("E", Decimal("0"))
        else:
            rate = D(p["tax_rate"])
            key = ("S" if rate > 0 else "Z", rate)
        groups[key] = groups.get(key, Decimal("0")) + line
    tax = sum((money(base * rate / 100) for (_, rate), base in groups.items()), Decimal("0"))
    return money(net), money(tax), money(net + tax), groups


def _sub(parent, tag, text=None, **attrs):
    prefix, name = tag.split(":")
    el = etree.SubElement(parent, f"{{{NS[prefix]}}}{name}", **attrs)
    if text is not None:
        el.text = str(text)
    return el


def _date(parent, tag, iso):
    el = _sub(parent, tag)
    _sub(el, "udt:DateTimeString", iso.replace("-", ""), format="102")


def _party(parent, tag, p, is_seller, profile):
    tp = _sub(parent, tag)
    if p.get("number") and not is_seller:
        _sub(tp, "ram:ID", p["number"])
    if is_seller and not p.get("vat_id") and (p.get("seller_id") or p.get("tax_number")):
        # BR-CO-26: ohne USt-IdNr. (z. B. Kleinunternehmer) braucht es eine Verkäuferkennung (BT-29)
        _sub(tp, "ram:ID", p.get("seller_id") or p["tax_number"])
    _sub(tp, "ram:Name", p["name"])
    if is_seller and (p.get("contact_name") or p.get("phone") or p.get("email")):
        c = _sub(tp, "ram:DefinedTradeContact")
        _sub(c, "ram:PersonName", p.get("contact_name") or p["name"])
        if p.get("phone"):
            t = _sub(c, "ram:TelephoneUniversalCommunication")
            _sub(t, "ram:CompleteNumber", p["phone"])
        if p.get("email"):
            e = _sub(c, "ram:EmailURIUniversalCommunication")
            _sub(e, "ram:URIID", p["email"])
    elif not is_seller and p.get("contact"):
        c = _sub(tp, "ram:DefinedTradeContact")
        _sub(c, "ram:PersonName", p["contact"])
    a = _sub(tp, "ram:PostalTradeAddress")
    if p.get("zip"):
        _sub(a, "ram:PostcodeCode", p["zip"])
    if p.get("street"):
        _sub(a, "ram:LineOne", p["street"])
    if p.get("city"):
        _sub(a, "ram:CityName", p["city"])
    _sub(a, "ram:CountryID", (p.get("country") or "DE").upper())
    e_addr = p.get("e_address") or p.get("email")
    if e_addr:
        u = _sub(tp, "ram:URIUniversalCommunication")
        _sub(u, "ram:URIID", e_addr, schemeID="EM")
    if is_seller:
        if p.get("vat_id"):
            r = _sub(tp, "ram:SpecifiedTaxRegistration")
            _sub(r, "ram:ID", p["vat_id"], schemeID="VA")
        if p.get("tax_number"):
            r = _sub(tp, "ram:SpecifiedTaxRegistration")
            _sub(r, "ram:ID", p["tax_number"], schemeID="FC")
    elif p.get("vat_id"):
        r = _sub(tp, "ram:SpecifiedTaxRegistration")
        _sub(r, "ram:ID", p["vat_id"], schemeID="VA")


def build_cii(doc: dict, positions: list, seller: dict, buyer: dict, profile: str = "zugferd") -> bytes:
    """Erzeugt das CII-XML. doc: number, kind, doc_date, delivery_date, due_date,
    buyer_reference, small_business, note, payment_terms, preceding (Nummer, Datum)."""
    sb = bool(doc.get("small_business"))
    net, tax, gross, groups = compute_totals(positions, sb)
    paid = money(doc.get("prepaid", 0))

    root = etree.Element(f"{{{NS['rsm']}}}CrossIndustryInvoice", nsmap=NS)
    ctx = _sub(root, "rsm:ExchangedDocumentContext")
    if profile == "xrechnung":
        bp = _sub(ctx, "ram:BusinessProcessSpecifiedDocumentContextParameter")
        _sub(bp, "ram:ID", "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0")
    g = _sub(ctx, "ram:GuidelineSpecifiedDocumentContextParameter")
    _sub(g, "ram:ID", GUIDELINE[profile])

    ed = _sub(root, "rsm:ExchangedDocument")
    _sub(ed, "ram:ID", doc["number"])
    _sub(ed, "ram:TypeCode", "381" if doc.get("kind") == "credit" else "380")
    idt = _sub(ed, "ram:IssueDateTime")
    _sub(idt, "udt:DateTimeString", doc["doc_date"].replace("-", ""), format="102")
    notes = []
    if doc.get("subject"):
        notes.append(doc["subject"])
    if sb:
        notes.append(SMALL_BUSINESS_REASON)
    for n in notes:
        nn = _sub(ed, "ram:IncludedNote")
        _sub(nn, "ram:Content", n)

    tx = _sub(root, "rsm:SupplyChainTradeTransaction")
    for i, p in enumerate(positions, 1):
        li = _sub(tx, "ram:IncludedSupplyChainTradeLineItem")
        ld = _sub(li, "ram:AssociatedDocumentLineDocument")
        _sub(ld, "ram:LineID", str(i))
        pr = _sub(li, "ram:SpecifiedTradeProduct")
        _sub(pr, "ram:Name", p["name"] or "Position")
        if p.get("description"):
            _sub(pr, "ram:Description", p["description"])
        la = _sub(li, "ram:SpecifiedLineTradeAgreement")
        np_ = _sub(la, "ram:NetPriceProductTradePrice")
        _sub(np_, "ram:ChargeAmount", dec(p["price"], 2))
        ldv = _sub(li, "ram:SpecifiedLineTradeDelivery")
        _sub(ldv, "ram:BilledQuantity", dec(p["qty"]),
             unitCode=p.get("unit") or "C62")
        ls = _sub(li, "ram:SpecifiedLineTradeSettlement")
        t = _sub(ls, "ram:ApplicableTradeTax")
        _sub(t, "ram:TypeCode", "VAT")
        if sb:
            _sub(t, "ram:CategoryCode", "E")
            _sub(t, "ram:RateApplicablePercent", "0")
        else:
            rate = D(p["tax_rate"])
            _sub(t, "ram:CategoryCode", "S" if rate > 0 else "Z")
            _sub(t, "ram:RateApplicablePercent", dec(rate))
        lsum = _sub(ls, "ram:SpecifiedTradeSettlementLineMonetarySummation")
        _sub(lsum, "ram:LineTotalAmount", fmt(D(p["qty"]) * D(p["price"])))

    ag = _sub(tx, "ram:ApplicableHeaderTradeAgreement")
    if doc.get("buyer_reference"):
        _sub(ag, "ram:BuyerReference", doc["buyer_reference"])
    elif profile == "xrechnung":
        _sub(ag, "ram:BuyerReference", buyer.get("number") or "n/a")
    _party(ag, "ram:SellerTradeParty", seller, True, profile)
    _party(ag, "ram:BuyerTradeParty", buyer, False, profile)

    dl = _sub(tx, "ram:ApplicableHeaderTradeDelivery")
    if doc.get("delivery_date"):
        ev = _sub(dl, "ram:ActualDeliverySupplyChainEvent")
        _date(ev, "ram:OccurrenceDateTime", doc["delivery_date"])

    st = _sub(tx, "ram:ApplicableHeaderTradeSettlement")
    _sub(st, "ram:PaymentReference", doc["number"])
    _sub(st, "ram:InvoiceCurrencyCode", "EUR")
    if seller.get("iban"):
        pm = _sub(st, "ram:SpecifiedTradeSettlementPaymentMeans")
        _sub(pm, "ram:TypeCode", "58")
        acc = _sub(pm, "ram:PayeePartyCreditorFinancialAccount")
        _sub(acc, "ram:IBANID", seller["iban"].replace(" ", ""))
        if seller.get("account_holder"):
            _sub(acc, "ram:AccountName", seller["account_holder"])
        if seller.get("bic"):
            inst = _sub(pm, "ram:PayeeSpecifiedCreditorFinancialInstitution")
            _sub(inst, "ram:BICID", seller["bic"].replace(" ", ""))
    else:
        pm = _sub(st, "ram:SpecifiedTradeSettlementPaymentMeans")
        _sub(pm, "ram:TypeCode", "1")
    for (cat, rate), base in sorted(groups.items()):
        t = _sub(st, "ram:ApplicableTradeTax")
        _sub(t, "ram:CalculatedAmount", fmt(base * rate / 100))
        _sub(t, "ram:TypeCode", "VAT")
        if cat == "E":
            _sub(t, "ram:ExemptionReason", SMALL_BUSINESS_REASON)
        _sub(t, "ram:BasisAmount", fmt(base))
        _sub(t, "ram:CategoryCode", cat)
        _sub(t, "ram:RateApplicablePercent", dec(rate))
    if doc.get("delivery_date"):
        bp = _sub(st, "ram:BillingSpecifiedPeriod")
        _date(bp, "ram:StartDateTime", doc["delivery_date"])
        _date(bp, "ram:EndDateTime", doc["delivery_date"])
    pt = _sub(st, "ram:SpecifiedTradePaymentTerms")
    _sub(pt, "ram:Description", doc.get("payment_terms") or "Zahlbar ohne Abzug")
    if doc.get("due_date"):
        _date(pt, "ram:DueDateDateTime", doc["due_date"])
    ms = _sub(st, "ram:SpecifiedTradeSettlementHeaderMonetarySummation")
    _sub(ms, "ram:LineTotalAmount", fmt(net))
    _sub(ms, "ram:TaxBasisTotalAmount", fmt(net))
    _sub(ms, "ram:TaxTotalAmount", fmt(tax), currencyID="EUR")
    _sub(ms, "ram:GrandTotalAmount", fmt(gross))
    if paid:
        _sub(ms, "ram:TotalPrepaidAmount", fmt(paid))
    _sub(ms, "ram:DuePayableAmount", fmt(gross - paid))
    if doc.get("preceding_number"):
        rd = _sub(st, "ram:InvoiceReferencedDocument")
        _sub(rd, "ram:IssuerAssignedID", doc["preceding_number"])
        if doc.get("preceding_date"):
            fd = _sub(rd, "ram:FormattedIssueDateTime")
            _sub(fd, "qdt:DateTimeString", doc["preceding_date"].replace("-", ""), format="102")
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def check_required(doc, seller, buyer, profile) -> list:
    """Prüft Pflichtangaben vorab und liefert verständliche Hinweise."""
    errs = []
    for k, label in [("company_name", "Firmenname"), ("street", "Straße"), ("zip", "PLZ"), ("city", "Ort")]:
        if not seller.get(k if k != "company_name" else "name"):
            errs.append(f"Eigene Daten: {label} fehlt (Einstellungen)")
    if not (seller.get("tax_number") or seller.get("vat_id")):
        errs.append("Eigene Daten: Steuernummer oder USt-IdNr. fehlt (Einstellungen)")
    if not buyer.get("name"):
        errs.append("Kunde: Name fehlt")
    if not buyer.get("city"):
        errs.append("Kunde: Ort fehlt")
    if profile == "xrechnung":
        if not (seller.get("phone") and seller.get("email")):
            errs.append("XRechnung: eigene Telefonnummer und E-Mail sind Pflicht (Einstellungen)")
        if not doc.get("buyer_reference"):
            errs.append("XRechnung: Leitweg-ID / Käuferreferenz des Kunden fehlt")
        if not (buyer.get("e_address") or buyer.get("email")):
            errs.append("XRechnung: E-Mail/elektronische Adresse des Kunden fehlt")
    return errs


# ------------------------------------------------------------------ Einlesen
def _t(node, path, ns):
    r = node.xpath(path, namespaces=ns)
    if not r:
        return ""
    v = r[0]
    return (v.text if hasattr(v, "text") else str(v)) or ""


def _d102(s):
    s = (s or "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s[:10]


def parse_xml(xml: bytes) -> dict:
    root = etree.fromstring(xml)
    tag = etree.QName(root).localname
    if tag == "CrossIndustryInvoice":
        return _parse_cii(root)
    if tag in ("Invoice", "CreditNote"):
        return _parse_ubl(root, tag)
    raise ValueError(f"Unbekanntes XML-Format: {tag}")


def _parse_cii(root):
    ns = NS
    ag = "rsm:SupplyChainTradeTransaction/ram:ApplicableHeaderTradeAgreement"
    st = "rsm:SupplyChainTradeTransaction/ram:ApplicableHeaderTradeSettlement"
    guideline = _t(root, "rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", ns)
    lines = []
    for li in root.xpath("rsm:SupplyChainTradeTransaction/ram:IncludedSupplyChainTradeLineItem", namespaces=ns):
        lines.append({
            "name": _t(li, "ram:SpecifiedTradeProduct/ram:Name", ns),
            "qty": _t(li, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", ns),
            "unit": li.xpath("ram:SpecifiedLineTradeDelivery/ram:BilledQuantity/@unitCode", namespaces=ns)[0]
            if li.xpath("ram:SpecifiedLineTradeDelivery/ram:BilledQuantity/@unitCode", namespaces=ns) else "",
            "price": _t(li, "ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice/ram:ChargeAmount", ns),
            "total": _t(li, "ram:SpecifiedLineTradeSettlement/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount", ns),
            "tax_rate": _t(li, "ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:RateApplicablePercent", ns),
        })
    return {
        "syntax": "CII",
        "format": "XRechnung" if "xrechnung" in guideline.lower() else "ZUGFeRD/Factur-X",
        "guideline": guideline,
        "number": _t(root, "rsm:ExchangedDocument/ram:ID", ns),
        "type": _t(root, "rsm:ExchangedDocument/ram:TypeCode", ns),
        "date": _d102(_t(root, "rsm:ExchangedDocument/ram:IssueDateTime/udt:DateTimeString", ns)),
        "seller": _t(root, f"{ag}/ram:SellerTradeParty/ram:Name", ns),
        "seller_address": " ".join(filter(None, [
            _t(root, f"{ag}/ram:SellerTradeParty/ram:PostalTradeAddress/ram:LineOne", ns),
            _t(root, f"{ag}/ram:SellerTradeParty/ram:PostalTradeAddress/ram:PostcodeCode", ns),
            _t(root, f"{ag}/ram:SellerTradeParty/ram:PostalTradeAddress/ram:CityName", ns)])),
        "buyer": _t(root, f"{ag}/ram:BuyerTradeParty/ram:Name", ns),
        "currency": _t(root, f"{st}/ram:InvoiceCurrencyCode", ns) or "EUR",
        "net": _t(root, f"{st}/ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxBasisTotalAmount", ns),
        "tax": _t(root, f"{st}/ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxTotalAmount", ns),
        "gross": _t(root, f"{st}/ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:GrandTotalAmount", ns),
        "due_amount": _t(root, f"{st}/ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:DuePayableAmount", ns),
        "due_date": _d102(_t(root, f"{st}/ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime/udt:DateTimeString", ns)),
        "iban": _t(root, f"{st}/ram:SpecifiedTradeSettlementPaymentMeans/ram:PayeePartyCreditorFinancialAccount/ram:IBANID", ns),
        "payment_reference": _t(root, f"{st}/ram:PaymentReference", ns),
        "notes": [n.text for n in root.xpath("rsm:ExchangedDocument/ram:IncludedNote/ram:Content", namespaces=ns) if n.text],
        "lines": lines,
    }


def _parse_ubl(root, tag):
    ns = {"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
          "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}
    line_tag = "cac:InvoiceLine" if tag == "Invoice" else "cac:CreditNoteLine"
    qty_tag = "cbc:InvoicedQuantity" if tag == "Invoice" else "cbc:CreditedQuantity"
    lines = []
    for li in root.xpath(line_tag, namespaces=ns):
        q = li.xpath(qty_tag, namespaces=ns)
        lines.append({
            "name": _t(li, "cac:Item/cbc:Name", ns),
            "qty": q[0].text if q else "",
            "unit": q[0].get("unitCode", "") if q else "",
            "price": _t(li, "cac:Price/cbc:PriceAmount", ns),
            "total": _t(li, "cbc:LineExtensionAmount", ns),
            "tax_rate": _t(li, "cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", ns),
        })
    cust = _t(root, "cbc:CustomizationID", ns)
    return {
        "syntax": "UBL",
        "format": "XRechnung" if "xrechnung" in cust.lower() else "UBL (Peppol/EN16931)",
        "guideline": cust,
        "number": _t(root, "cbc:ID", ns),
        "type": _t(root, "cbc:InvoiceTypeCode", ns) or _t(root, "cbc:CreditNoteTypeCode", ns),
        "date": _t(root, "cbc:IssueDate", ns),
        "seller": _t(root, "cac:AccountingSupplierParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName", ns)
        or _t(root, "cac:AccountingSupplierParty/cac:Party/cac:PartyName/cbc:Name", ns),
        "seller_address": " ".join(filter(None, [
            _t(root, "cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:StreetName", ns),
            _t(root, "cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:PostalZone", ns),
            _t(root, "cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:CityName", ns)])),
        "buyer": _t(root, "cac:AccountingCustomerParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName", ns)
        or _t(root, "cac:AccountingCustomerParty/cac:Party/cac:PartyName/cbc:Name", ns),
        "currency": _t(root, "cbc:DocumentCurrencyCode", ns) or "EUR",
        "net": _t(root, "cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount", ns),
        "tax": _t(root, "cac:TaxTotal/cbc:TaxAmount", ns),
        "gross": _t(root, "cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount", ns),
        "due_amount": _t(root, "cac:LegalMonetaryTotal/cbc:PayableAmount", ns),
        "due_date": _t(root, "cbc:DueDate", ns),
        "iban": _t(root, "cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID", ns),
        "payment_reference": _t(root, "cac:PaymentMeans/cbc:PaymentID", ns),
        "notes": [n.text for n in root.xpath("cbc:Note", namespaces=ns) if n.text],
        "lines": lines,
    }


def extract_from_pdf(pdf_bytes: bytes):
    """Holt die eingebettete XML aus einer ZUGFeRD/Factur-X-PDF (oder None)."""
    try:
        from facturx import get_xml_from_pdf
        _name, xml = get_xml_from_pdf(pdf_bytes, check_xsd=False)
        return xml or None
    except Exception:
        return None


def to_html(data: dict) -> str:
    """Lesbare Ansicht einer E-Rechnung (für reine XML-Dateien wie XRechnung)."""
    def esc(s):
        return (str(s or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    rows = "".join(
        f"<tr><td>{esc(l['name'])}</td><td align=right>{esc(l['qty'])} {esc(UNITS.get(l['unit'], l['unit']))}</td>"
        f"<td align=right>{esc(l['price'])}</td><td align=right>{esc(l['tax_rate'])}%</td>"
        f"<td align=right>{esc(l['total'])}</td></tr>" for l in data["lines"])
    kind = "Gutschrift/Storno" if data.get("type") in ("381", "384") else "Rechnung"
    notes = "<br>".join(esc(n) for n in data.get("notes", []))
    return f"""<h2>{kind} {esc(data['number'])}</h2>
<p><b>Format:</b> {esc(data['format'])} ({esc(data['syntax'])})<br>
<b>Datum:</b> {esc(data['date'])} &nbsp; <b>Fällig:</b> {esc(data['due_date'])}</p>
<p><b>Von:</b> {esc(data['seller'])}<br>{esc(data['seller_address'])}<br>
<b>An:</b> {esc(data['buyer'])}</p>
<table border=1 cellspacing=0 cellpadding=4 width=100%>
<tr><th>Bezeichnung</th><th>Menge</th><th>Einzelpreis</th><th>USt</th><th>Gesamt</th></tr>{rows}</table>
<p align=right>Netto: {esc(data['net'])} {esc(data['currency'])}<br>
USt: {esc(data['tax'])} {esc(data['currency'])}<br>
<b>Gesamt: {esc(data['gross'])} {esc(data['currency'])}</b><br>
Zahlbetrag: {esc(data['due_amount'])} {esc(data['currency'])}</p>
<p><b>IBAN:</b> {esc(data['iban'])} &nbsp; <b>Verwendungszweck:</b> {esc(data['payment_reference'])}</p>
<p>{notes}</p>"""
