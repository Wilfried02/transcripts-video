@echo off
setlocal
title Transcripts video
cd /d "%~dp0"

rem Deja prepare, avec les bonnes bibliotheques ? On ouvre directement la fenetre.
".venv\Scripts\python.exe" -c "" >nul 2>nul
if errorlevel 1 goto creer
fc /b requirements.txt ".venv\pret.txt" >nul 2>nul
if errorlevel 1 goto installer
goto ouvrir

:creer
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if errorlevel 1 goto sans_python
echo.
echo  Preparation du programme...
py -3 -m venv --clear ".venv"
if errorlevel 1 goto echec

:installer
echo.
echo  Installation des bibliotheques : environ 25 Mo a telecharger, une seule fois.
echo  Avec une connexion lente, cela peut prendre plusieurs minutes.
echo  Ne ferme pas cette fenetre.
echo.
".venv\Scripts\python.exe" -m pip install --upgrade --disable-pip-version-check --timeout 120 --retries 10 -r requirements.txt
if errorlevel 1 goto echec
copy /y requirements.txt ".venv\pret.txt" >nul

:ouvrir
start "" ".venv\Scripts\pythonw.exe" "%~dp0fenetre.py"
exit /b 0

:sans_python
echo  Python 3.11 ou plus recent est introuvable sur ce PC.
echo  Installe-le depuis https://www.python.org/downloads/ puis relance ce fichier.
echo.
pause
exit /b 1

:echec
echo.
echo  La preparation n'a pas pu se terminer. Verifie ta connexion internet,
echo  puis double-clique de nouveau sur ce fichier : il recommencera.
echo.
pause
exit /b 1
