@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PY=%~dp0.venvs\control\Scripts\python.exe"
if not exist "%PY%" (
  echo [FILM] Run setup.ps1 -Component control first.
  exit /b 2
)
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONPATH="
"%PY%" -B -X utf8 "%~dp0film_workflow.py" %*
exit /b %ERRORLEVEL%
