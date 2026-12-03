param(
    [Parameter(Mandatory=$true)][string]$MemeRoot,
    [string]$PaddlePython,
    [string]$TemplateProject,
    [string]$LookProject
)
$ErrorActionPreference = 'Stop'
$meme = (Resolve-Path -LiteralPath $MemeRoot).Path
$helpers = Join-Path $meme 'tools\local-paddleocr-server'
foreach ($name in @('build_capcut_project.py','localize_capcut_draft.py',
    'validate_capcut_keyframe_draft.py','video_ocr_timeline_v4_smooth_fix3_no_flicker.py')) {
    if (!(Test-Path -LiteralPath (Join-Path $helpers $name))) { throw "Missing helper: $name" }
}
if (!$PaddlePython) { $PaddlePython = Join-Path $meme '.venvs\ocr\Scripts\python.exe' }
$env:FILMDUB_CAPCUT_HELPERS = $helpers
$env:FILMDUB_PADDLE_TOOLS = $helpers
$env:FILMDUB_PADDLE_PYTHON = $PaddlePython
if ($TemplateProject) { $env:FILMDUB_CAPCUT_TEMPLATE_PROJECT = $TemplateProject }
if ($LookProject) { $env:FILMDUB_CAPCUT_LOOK_PROJECT = $LookProject }
Write-Host '[film-setup] Session paths configured. Run launchers from this PowerShell window.'
Write-Host "[film-setup] Helpers: $helpers"
if (!(Test-Path -LiteralPath $PaddlePython)) { Write-Warning 'Paddle environment not installed yet; OCR will be unavailable.' }
