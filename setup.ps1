param(
    [ValidateSet('control','asr','vieneu','zerotts','demucs','capcut','alignment','all')]
    [string]$Component = 'control',
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
function Invoke-Checked([string]$exe, [string[]]$arguments) {
    $ErrorActionPreference = 'Continue'
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $exe $arguments" }
}
if (!(Get-Command $Python -ErrorAction SilentlyContinue)) { throw 'Supply a Python 3.10 executable with -Python.' }
Invoke-Checked $Python @('-c', 'import sys; assert sys.version_info[:2] == (3,10), ''Use Python 3.10 for this isolated pilot''')
foreach ($tool in @('ffmpeg','ffprobe')) {
    if (!(Get-Command $tool -ErrorAction SilentlyContinue)) { throw "$tool must be available on PATH." }
}
$components = if ($Component -eq 'all') { @('control','asr','vieneu','zerotts','demucs','capcut','alignment') } else { @($Component) }
$keys = @('PIP_CACHE_DIR','HF_HOME','TORCH_HOME','XDG_CACHE_HOME','PYTHONNOUSERSITE','PYTHONPATH')
$old = @{}
foreach ($key in $keys) { $old[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
try {
    $env:PIP_CACHE_DIR = Join-Path $root 'cache\pip'
    $env:HF_HOME = Join-Path $root 'cache\huggingface'
    $env:TORCH_HOME = Join-Path $root 'cache\torch'
    $env:XDG_CACHE_HOME = Join-Path $root 'cache'
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONPATH = ''
    foreach ($name in $components) {
        $venv = Join-Path $root ".venvs\$name"
        $exe = Join-Path $venv 'Scripts\python.exe'
        Write-Host "[film-setup] $name -> $venv"
        if (!(Test-Path -LiteralPath $exe)) { Invoke-Checked $Python @('-m','venv',$venv) }
        Invoke-Checked $exe @('-c', 'import pathlib,sys; assert pathlib.Path(sys.prefix).resolve() == pathlib.Path(sys.argv[1]).resolve()', $venv)
        if ($name -ne 'control') {
            Invoke-Checked $exe @('-m','pip','install','--upgrade','pip')
            if ($name -eq 'demucs' -or $name -eq 'alignment') {
                Invoke-Checked $exe @('-m','pip','install','torch==2.5.1','torchaudio==2.5.1','--index-url','https://download.pytorch.org/whl/cpu')
            }
            Invoke-Checked $exe @('-m','pip','install','-r',(Join-Path $root "requirements\$name.txt"))
            Invoke-Checked $exe @('-m','pip','check')
        }
        New-Item -ItemType Directory -Force -Path (Join-Path $root 'locks') | Out-Null
        $freeze = & $exe -m pip freeze
        if ($LASTEXITCODE -ne 0) { throw 'pip freeze failed' }
        $freeze | Set-Content -Encoding utf8 -LiteralPath (Join-Path $root "locks\$name.freeze.txt")
    }
} finally {
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $old[$key], 'Process') }
}
Write-Host '[film-setup] Ready. Weights download only when a model command first runs.'
