@echo off
setlocal
"%~dp0.venvs\control\Scripts\python.exe" -B -u -X utf8 "%~dp0probe_caption_failures.py" %*
exit /b %errorlevel%
