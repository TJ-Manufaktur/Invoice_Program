# TJ-Rechnungen

Rechnungsprogramm für Windows mit E-Rechnung (ZUGFeRD und XRechnung), Angeboten, Mahnwesen,
Postfach-Abruf (Strato, Gmail) und automatisch sortiertem Belegarchiv.

## Installation

**Empfohlen – Installer**
1. Unter [Releases](https://github.com/TJ-Manufaktur/Invoice_Program/releases/latest) die Datei
   `TJ-Rechnungen-Setup.exe` herunterladen und starten.
2. Der Installer lädt die neueste Programmversion direkt von GitHub, prüft die Prüfsumme und installiert
   nach `%LOCALAPPDATA%\Programs\TJ-Rechnungen` (keine Admin-Rechte nötig).
3. Windows-SmartScreen warnt evtl. („Unbekannter Herausgeber“), weil der Installer nicht signiert ist:
   „Weitere Informationen“ → „Trotzdem ausführen“.

**Updates** kommen automatisch: Beim Programmstart wird GitHub auf eine neue Version geprüft
(abschaltbar unter Einstellungen → Updates). Nach Bestätigung wird der Installer im Hintergrund geladen,
das Programm beendet, aktualisiert und neu gestartet. Deine Daten bleiben unverändert.

**Neue Version veröffentlichen (für Entwickler)**
1. Änderungen machen, `APP_VERSION` in `app/config.py` erhöhen (z. B. `1.0.1`), Eintrag in `CHANGELOG.md`.
2. Auf `main` pushen. GitHub Actions baut .exe und Installer, führt den Selbsttest aus und veröffentlicht
   das Release `v1.0.1`. Alle installierten Programme bieten das Update beim nächsten Start an.

**Alternativ aus dem Quellcode:** Python 3.11+ installieren, `start.bat` doppelklicken
(oder `build_exe.bat` für eine lokale .exe).

## Erste Schritte
1. **Einstellungen → Firma:** Adresse, Telefon, E-Mail, Steuernummer, Haken „Kleinunternehmer“.
2. **Einstellungen → Bank & Zahlung:** IBAN, Zahlungsziel.
3. **Einstellungen → E-Mail:** „+ Strato“ und „+ Gmail“ anlegen.
   - Strato: normales Postfach-Passwort.
   - Gmail: **App-Passwort** (Google-Konto → Sicherheit → 2-Schritt-Verifizierung → App-Passwörter).
   - Passwörter landen verschlüsselt in der Windows-Anmeldeinformationsverwaltung, nicht in der Datenbank.
4. **Einstellungen → Kategorien & Regeln:** Kategorien und Regeln anpassen (z. B. Absender `amazon.de` → Privat).
5. **Kunden** und **Artikel & Leistungen** anlegen, danach die erste Rechnung schreiben.

## Funktionen
- **Rechnungen** als ZUGFeRD (PDF mit eingebetteter XML, EN 16931), XRechnung 3.0 (XML + Sichtbeleg-PDF) oder reines PDF.
  Vor dem Festschreiben werden die offiziellen EN-16931- und XRechnung-Regeln geprüft. Fehlerhafte E-Rechnungen werden nicht erstellt.
- **Festschreiben (GoBD):** fortlaufende Nummer, Datei schreibgeschützt mit SHA-256-Prüfsumme, Änderungen sind auch
  in der Datenbank gesperrt. Korrekturen gehen nur per **Storno** (Stornorechnung, Typ 381).
- **Angebote** → mit einem Klick **in eine Rechnung umwandeln**.
- **Zahlungen** erfassen (auch Teilzahlungen); bezahlte Rechnungen werden grün.
- **Mahnwesen:** Zahlungserinnerung → 1. Mahnung → 2. Mahnung, mit Gebühren, Fristen, PDF und E-Mail-Versand.
- **Versand per E-Mail** über Strato oder Gmail (SMTP); bei Strato landet eine Kopie in „Gesendet“.
- **Eingangsbelege:**
  - Postfächer werden **nur gelesen** (nichts wird gelöscht oder als gelesen markiert), automatisch alle 60 Minuten oder per Knopf.
  - PDF/XML-Anhänge aus Rechnungsmails werden importiert. AGB, Widerrufsbelehrung und ähnliche Anhänge werden übersprungen.
  - Eingehende E-Rechnungen (ZUGFeRD, XRechnung, auch UBL) werden erkannt; Lieferant, Nummer und Betrag werden ausgelesen und lesbar angezeigt.
  - Ablage in `Belege\<Jahr>\<Kategorie>\Datum_Absender_Datei.pdf`.
- **Ordnerpflege (automatisch):**
  - Dateien, die du in `Belege\_Neu` legst, werden importiert und einsortiert.
  - Belege, die du im Explorer in einen anderen Kategorie-Ordner verschiebst, übernimmt das Programm (danach mit 🔒 fixiert).
  - Neue oder geänderte Regeln sortieren nicht fixierte Belege neu ein; leere Ordner werden entfernt.
- **Archiv & Export:**
  - Integritätsprüfung (Dateien und Protokoll-Hashkette).
  - Jahres-ZIP für den Steuerberater (alle Belege plus CSV-Listen plus Protokoll).
  - Automatische Datensicherung der Datenbank bei jedem Start (die letzten 30 bleiben erhalten).

## Datenordner
Standard: `Dokumente\TJ-Rechnungen`
```
Archiv\Ausgangsrechnungen\<Jahr>\   festgeschriebene Rechnungen/Stornos (schreibgeschützt)
Archiv\Angebote\<Jahr>\
Archiv\Mahnungen\<Jahr>\
Belege\<Jahr>\<Kategorie>\          Eingangsbelege
Belege\_Neu\                        Ablage zum automatischen Einsortieren
Export\  Sicherungen\  rechnungen.db
```
**Wichtig:** Rechnungen und Buchungsbelege 8 Jahre aufbewahren. Den Datenordner zusätzlich extern sichern
(NAS, externe Platte oder einen Cloud-Ordner wie OneDrive bzw. Google Drive als Datenordner wählen).

## Hinweise
- Kleinunternehmer (§ 19 UStG) müssen keine E-Rechnungen ausstellen, dürfen es aber. Nach Auffassung der
  Finanzverwaltung braucht es dafür die Zustimmung des Empfängers. Pro Kunde lässt sich „Nur PDF“ als Format einstellen.
  Empfangen und archivieren können müssen alle Unternehmen E-Rechnungen seit 2025.
- Das Programm ersetzt keine Steuerberatung. Lass die Einstellungen und die erste Rechnung kurz vom Steuerberater prüfen.
- Selbsttest: `TJ-Rechnungen.exe --selftest` (oder `python main.py --selftest`).
- Prüfregeln: CEN EN 16931 (EUPL 1.2) und KoSIT XRechnung-Schematron (Apache 2.0), siehe `app\validation`.
