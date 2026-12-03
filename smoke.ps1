param([string]$Python = "$PSScriptRoot\.venvs\capcut\Scripts\python.exe")
$ErrorActionPreference = 'Continue'
Push-Location $PSScriptRoot
try {
    & $Python -B -X utf8 -c 'import PIL; import build_film_capcut_project as b; b.helpers(b.DEFAULT_HELPERS); import shutil; assert shutil.which(''ffmpeg'') and shutil.which(''ffprobe'')'
    if ($LASTEXITCODE -ne 0) { throw 'Missing Pillow, configured Meme_Tool helpers, or FFmpeg.' }
    & $Python -B -X utf8 -m unittest discover -p 'test_*.py'
    if ($LASTEXITCODE -ne 0) { throw 'Regression tests failed.' }
    foreach ($script in @('filmdub.py','voice_pipeline.py','voice_batch.py','film_ui.py','film_workflow.py','build_film_voice_project.py')) {
        & $Python -B -X utf8 $script --help
        if ($LASTEXITCODE -ne 0) { throw "CLI smoke failed: $script" }
    }
} finally { Pop-Location }
