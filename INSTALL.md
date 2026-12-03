# Install Film_Tool

## Requirements

- Windows 10/11 x64, Python 3.10 x64, Git, FFmpeg and ffprobe on PATH.
- CapCut Desktop. Close it before project installation.
- Clone Meme_Tool as a sibling. Film_Tool imports its CapCut helpers and runs
  its canonical OCR script read-only, not a second fork of those modules.
- Locally created CapCut base template and, for subtitle/blur/mask mode, a look
  project with the desired text style, blur effect and rectangle mask/video layer.
  See CAPCUT_VOICE_ONLY.md and FILM_UI_HUONG_DAN.md. Templates contain local media
  and machine identities; they are NOT published. Create them on the new machine.

```powershell
git clone https://github.com/nguyenbui5701/Meme_Tool.git
git clone https://github.com/nguyenbui5701/Film_Tool.git
cd Film_Tool
Set-ExecutionPolicy -Scope Process Bypass
$Python310 = 'C:\Path\To\Python310\python.exe'
./setup.ps1 -Component control -Python $Python310
./setup.ps1 -Component capcut -Python $Python310
./configure-session.ps1 -MemeRoot ../Meme_Tool -TemplateProject "$env:LOCALAPPDATA/CapCut/User Data/Projects/com.lveditor.draft/Film Template" -LookProject "$env:LOCALAPPDATA/CapCut/User Data/Projects/com.lveditor.draft/Film Subtitle Look"
./smoke.ps1
```

Run subsequent CMD launchers from this SAME PowerShell window. Settings are
session-scoped; the UI inherits them when started. An existing compatible Paddle
environment can be selected with -PaddlePython 'C:\...\python.exe'.

For automatic placement/OCR, install Meme_Tool's isolated GPU OCR environment
using its INSTALL.md. Film workers currently request GPU mode; a CPU-only Paddle
install is not sufficient. CUDA/cuDNN DLLs must be available as documented there.
No shared venv upgrade is required.

| Environment Variable | Purpose |
|---|---|
| FILMDUB_CAPCUT_HELPERS | Meme_Tool/tools/local-paddleocr-server |
| FILMDUB_PADDLE_TOOLS | Same folder, canonical OCR script |
| FILMDUB_PADDLE_PYTHON | Meme_Tool/.venvs/ocr/Scripts/python.exe |
| FILMDUB_CAPCUT_TEMPLATE_PROJECT | Local base template |
| FILMDUB_CAPCUT_LOOK_PROJECT | Local text/blur/mask look |
| FILMDUB_CAPCUT_PROJECT_ROOT | Optional CapCut drafts folder override |
| FILMDUB_SOURCE_DIR | Optional voice-pipeline media directory |

Explicit workflow JSON paths can override defaults. Review the config. Examples
contain no stored lane approvals or personal jobs. A source checkout alone cannot
reconstruct an unprovided CapCut style/effect project.

## Optional Voice Environments

Install only components needed by your workflow:

```powershell
./setup.ps1 -Component vieneu -Python $Python310
./setup.ps1 -Component demucs -Python $Python310
./setup.ps1 -Component alignment -Python $Python310
# Optional reference ASR or alternate TTS:
# ./setup.ps1 -Component asr -Python $Python310
# ./setup.ps1 -Component zerotts -Python $Python310
```

`-Component all` includes alignment. Control uses the standard library; other
requirements are under requirements/. Each model gets a separate .venvs folder.
Weights download on first use into cache, never Git. Setup records pip freeze
under ignored locks/. First installation needs internet and sufficient disk.
No system driver/CUDA changes are performed.

Models/presets have independent licenses. Verify selected model/voice terms and
film/music rights before publication. No proprietary Vbee voice or key is bundled.

## Verification

./smoke.ps1 runs unit/integration fixtures and CLI help checks with Meme helpers.
It does not run full GPU inference, synthesize voices or install CapCut projects.
Optional browser diagnostics need Node/Playwright separately, not in model venvs.

User acceptance: short video -> reviewed placement -> selected voice if used ->
listen/render -> new CapCut project -> verify geometry, timing and audio.
Keep old jobs/renders/projects for rollback. Never auto-approve missing OCR,
background separation or uncertain karaoke to make a batch pass.
