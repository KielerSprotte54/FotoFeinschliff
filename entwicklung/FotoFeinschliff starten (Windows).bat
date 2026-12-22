@echo off
rem FotoFeinschliff – Start unter Windows. Beim ersten Start wird alles eingerichtet.
cd /d "%~dp0\.."
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist ".venv\Scripts\python.exe" (
  echo Erster Start: Richte FotoFeinschliff ein. Das dauert einige Minuten ...
  %PY% -m venv .venv || goto :keinpython
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fehler
)
start "" ".venv\Scripts\pythonw.exe" -m fotofeinschliff %*
exit /b 0
:keinpython
echo Python wurde nicht gefunden. Bitte Python 3.10 oder neuer von https://www.python.org installieren
echo (beim Installieren "Add python.exe to PATH" anhaken) und diese Datei erneut starten.
pause & exit /b 1
:fehler
echo Die Einrichtung ist fehlgeschlagen. Bitte Internetverbindung pruefen und erneut starten.
pause & exit /b 1
