@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PY=%~dp0.venvs\capcut\Scripts\python.exe"
if not exist "%PY%" (
  echo [FILM] Run setup.ps1 -Component capcut first.
  exit /b 2
)
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
"%PY%" -B -X utf8 "%~dp0build_film_voice_project.py" %*
exit /b %ERRORLEVEL%
