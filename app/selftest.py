"""Selbsttest: erzeugt in einem Temp-Ordner Test-E-Rechnungen und prüft sie. Aufruf: TJ-Rechnungen.exe --selftest"""
import os
import tempfile


def run() -> bool:
    lines = []
    report = os.path.join(tempfile.gettempdir(), "tj_selftest.txt")

    def out(*a):
        lines.append(" ".join(str(x) for x in a))
        print(*a)
        with open(report, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    try:
        return _run(out)
    except Exception as e:
        out("SELBSTTEST FEHLGESCHLAGEN:", repr(e))
        return False


def _run(print) -> bool:
    tmp = tempfile.mkdtemp(prefix="tj_selftest_")
    os.environ["TJ_RECHNUNGEN_DATA"] = tmp
    from . import einvoice, validator
    from .services import Service
    svc = Service()
    for k, v in dict(street="Teststr. 1", zip="12345", city="Teststadt", phone="+49 30 123456",
                     email="test@example.com", tax_number="12/345/67890", iban="DE02120300000000202051").items():
        svc.db.set(k, v)
    cid = svc.save_customer(dict(name="Test GmbH", street="Weg 2", zip="54321", city="Ort", email="a@b.de",
                                 leitweg_id="991-12345-67"))
    ok = True
    for fmt in ("zugferd", "xrechnung"):
        did = svc.new_document("invoice", cid)
        svc.save_draft(did, {"format": fmt}, [dict(name="Test", qty=2, unit="C62", price=10, tax_rate=0)])
        doc = svc.finalize_invoice(did)
        xml = open(doc["xml_path"], "rb").read() if doc["xml_path"] else \
            einvoice.extract_from_pdf(open(doc["pdf_path"], "rb").read())
        res = validator.validate(xml, fmt)
        print(f"{fmt}: {doc['number']} – Regelprüfung {'ok' if res['checked'] and not res['errors'] else res}")
        ok &= res["checked"] and not res["errors"]
    print("Integrität:", svc.verify_integrity() or "ok")
    print("SELBSTTEST", "BESTANDEN" if ok else "FEHLGESCHLAGEN", "–", tmp)
    return ok
