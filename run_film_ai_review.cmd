@echo off
setlocal
set "PY=%~dp0.venvs\control\Scripts\python.exe"
if /I "%~1"=="export" set "PY=%~dp0.venvs\capcut\Scripts\python.exe"
if not exist "%PY%" (
  echo [FILM] Missing Python environment: %PY%
  exit /b 2
)
"%PY%" -B -u -X utf8 "%~dp0film_ai_review.py" %*
exit /b %errorlevel%
