"""Prüft E-Rechnungen gegen die EN-16931-Regeln (CEN) und die XRechnung-Regeln (KoSIT)."""
import os
import tempfile

from lxml import etree

from . import config

SVRL = {"svrl": "http://purl.oclc.org/dsdl/svrl"}
_proc = None
_compiled = {}


def available() -> bool:
    try:
        import saxonche  # noqa: F401
        return True
    except Exception:
        return False


def _exe(name):
    global _proc
    from saxonche import PySaxonProcessor
    if _proc is None:
        _proc = PySaxonProcessor(license=False)
    if name not in _compiled:
        x = _proc.new_xslt30_processor()
        _compiled[name] = x.compile_stylesheet(stylesheet_file=str(config.app_dir() / "validation" / name))
    return _compiled[name]


def validate(xml: bytes, profile: str) -> dict:
    """Gibt {'errors': [...], 'warnings': [...], 'checked': bool} zurück."""
    if not available():
        return {"errors": [], "warnings": ["Prüfmodul (saxonche) nicht installiert – Regelprüfung übersprungen."],
                "checked": False}
    sheets = ["EN16931-CII-validation.xslt"]
    if profile == "xrechnung":
        sheets.append("XRechnung-CII-validation.xsl")
    errors, warnings = [], []
    fd, tmp = tempfile.mkstemp(suffix=".xml")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(xml)
        for s in sheets:
            out = _exe(s).transform_to_string(source_file=tmp)
            root = etree.fromstring(out.encode("utf-8"))
            for fa in root.xpath("//svrl:failed-assert", namespaces=SVRL):
                msg = " ".join(fa.xpath("string(svrl:text)", namespaces=SVRL).split())
                (errors if fa.get("flag", "fatal") in ("fatal", "error") else warnings).append(msg)
    finally:
        os.unlink(tmp)
    return {"errors": errors, "warnings": warnings, "checked": True}
