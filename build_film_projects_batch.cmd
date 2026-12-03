@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Fill in your FILM template, not the meme template. Close CapCut first.
set "TEMPLATE_PROJECT=%LOCALAPPDATA%\CapCut\User Data\Projects\com.lveditor.draft\ai_film_template"
set "PROJECT_ROOT=%LOCALAPPDATA%\CapCut\User Data\Projects\com.lveditor.draft"
set "PY=%~dp0.venvs\capcut\Scripts\python.exe"
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
if not defined TEMPLATE_PROJECT (
  echo [FILM] Set TEMPLATE_PROJECT to your film project folder in this file.
  exit /b 2
)
if not exist "%PY%" (
  echo [FILM] Run: powershell -ExecutionPolicy Bypass -File "%~dp0setup.ps1" -Component capcut
  exit /b 2
)
set /a JOBS=0,FAILED=0
rem Add call :build lines: subtitles JSON, video, background WAV, dialogue WAV, project name.
rem Use the prepared subtitle package matching these WAVs, not ChatGPT translations.
rem call :build "D:\Media\capcut-input.json" "D:\Media\clip01.mp4" "D:\Media\background.wav" "D:\Media\dialogue.wav" "clip01-film"
goto :summary

:build
set /a JOBS+=1
echo [FILM] Building %~5
"%PY%" -X utf8 "%~dp0build_film_capcut_project.py" "%~1" --video "%~2" --background "%~3" --dialogue "%~4" --template-project "%TEMPLATE_PROJECT%" --project-root "%PROJECT_ROOT%" --project-name "%~5" --original-audio keep --layout-mode template --install
if errorlevel 1 set /a FAILED+=1
exit /b 0

:summary
echo [FILM] Total=%JOBS% Failed=%FAILED%
echo [FILM] Original video audio is ON. Mute it manually before listening or exporting.
if %FAILED% GTR 0 exit /b 1
exit /b 0
