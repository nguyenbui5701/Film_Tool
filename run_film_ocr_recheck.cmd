@echo off
setlocal
set "PY=%~dp0.venvs\control\Scripts\python.exe"
if not exist "%PY%" (
  echo [FILM OCR RECHECK] Run setup.ps1 -Component control first.
  exit /b 2
)
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONPATH="
"%PY%" -B -X utf8 "%~dp0film_ocr_recheck.py" %*
exit /b %ERRORLEVEL%
