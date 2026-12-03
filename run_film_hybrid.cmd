@echo off
setlocal
set "PY=%~dp0.venvs\control\Scripts\python.exe"
if not exist "%PY%" (
  echo [FILM] Run setup.ps1 -Component control first.
  exit /b 2
)
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
"%PY%" -B -X utf8 "%~dp0film_hybrid_review.py" %*
exit /b %ERRORLEVEL%
