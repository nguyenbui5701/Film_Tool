@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
"%~dp0.venvs\asr\Scripts\python.exe" "%~dp0probe_mixed_language.py"
exit /b %ERRORLEVEL%
