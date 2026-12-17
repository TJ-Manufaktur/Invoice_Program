@echo off
REM Baut TJ-Rechnungen.exe (Ordner dist\TJ-Rechnungen)
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
.venv\Scripts\pyinstaller --noconfirm --clean --windowed --name TJ-Rechnungen --icon app\icon.ico ^
  --add-data "app\fonts;fonts" --add-data "app\validation;validation" --add-data "app\icon.ico;." ^
  --collect-all saxonche --collect-all facturx --collect-data iso4217 --collect-data stdnum ^
  --exclude-module pkg_resources --hidden-import keyring.backends.Windows main.py
echo.
echo Selbsttest der fertigen Anwendung:
start /wait "" dist\TJ-Rechnungen\TJ-Rechnungen.exe --selftest
type "%TEMP%\tj_selftest.txt"
echo.
echo Fertig: dist\TJ-Rechnungen\TJ-Rechnungen.exe
pause
