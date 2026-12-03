@echo off
setlocal
set "PY=%~dp0.venvs\control\Scripts\python.exe"
if not exist "%PY%" (
  echo [FILM] Missing control environment. Run setup.ps1 -Component control.
  exit /b 2
)
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
"%PY%" -B -X utf8 "%~dp0film_caption_fragments.py" %*
exit /b %ERRORLEVEL%
