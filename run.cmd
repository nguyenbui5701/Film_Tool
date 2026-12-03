@echo off
setlocal
set "PY=%~dp0.venvs\control\Scripts\python.exe"
if not exist "%PY%" (
  echo [film-dub] Run setup.ps1 -Component control first.
  exit /b 2
)
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
"%PY%" "%~dp0filmdub.py" %*
exit /b %ERRORLEVEL%
