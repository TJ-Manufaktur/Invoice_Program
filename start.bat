@echo off
REM TJ-Rechnungen direkt aus dem Quellcode starten (richtet beim ersten Mal alles ein)
cd /d "%~dp0"
if not exist .venv (
  echo Richte Python-Umgebung ein ...
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw.exe main.py
