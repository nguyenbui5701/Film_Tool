# FilmDubLab portable package

This archive contains FilmDubLab Python source, launchers, UI assets, and pinned
Python dependency lists. It does not contain media, job data, model weights,
virtual environments, CapCut projects, or the external CapCut helper modules.

## Requirements

- Windows 10/11 and Python 3.10 (64-bit).
- FFmpeg and ffprobe available on `PATH`.
- CapCut Desktop installed for project building.
- For building a project, provide a CapCut template project and a subtitle-look
  project containing `draft_content.json` and `draft_meta_info.json`.
- For CapCut export, provide the separately maintained helper directory
  containing `build_capcut_project.py`, `localize_capcut_draft.py`, and
  `validate_capcut_keyframe_draft.py`. Set `FILMDUB_CAPCUT_HELPERS` to it.
- PaddleOCR is optional for template-position projects. Per-caption OCR needs a
  separate PaddleOCR Python environment; set `FILMDUB_PADDLE_PYTHON`. The OCR
  worker currently requests GPU mode, so that environment requires a compatible
  Paddle GPU/CUDA installation. Other OCR workflow commands can also require the
  external Paddle tools script; set `FILMDUB_PADDLE_TOOLS` to its directory.

The external CapCut/Paddle helper code is intentionally not redistributed in
this archive. Obtain it from an authorized installation.

## Install

1. Extract the ZIP to a writable folder, for example `C:\FilmDubLab`.
2. Open PowerShell in that folder and install only the components you need:

   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass
   .\setup.ps1 -Component capcut -Python "C:\Path\To\Python310\python.exe"
   ```

   For voice synthesis, install `vieneu` or `zerotts` as needed. For ASR,
   separation, or alignment, use `asr`, `demucs`, or `alignment`. Use
   `-Component all` to install every environment. Setup creates isolated
   environments and keeps package/model caches inside the extracted folder.
   The first installation/model use needs internet access and disk space.

3. Configure the machine-specific paths in the current PowerShell session:

   ```powershell
   $env:FILMDUB_CAPCUT_HELPERS = "C:\Path\To\authorized\capcut-helper-folder"
   $env:FILMDUB_CAPCUT_TEMPLATE_PROJECT = "C:\Path\To\CapCut\template-project"
   $env:FILMDUB_CAPCUT_LOOK_PROJECT = "C:\Path\To\CapCut\subtitle-look-project"
   $env:FILMDUB_PADDLE_PYTHON = "C:\Path\To\Paddle\python.exe" # only for OCR
   ```

   You can also set `FILMDUB_CAPCUT_PROJECT_ROOT` to a different CapCut drafts
   directory. `FILMDUB_SOURCE_DIR` changes the default media directory.

## Run a Vietsub batch

1. Put each approved caption JSON and its source MP4 together in the media
   folder. Filenames must match, e.g. `clip01.json` and `clip01.mp4`.
2. Copy `voice_batch.example.json` to `voice_batch.json`, set `source_dir`,
   replace the example job ID with your real job IDs, and review the subtitle
   mode. `template` uses the selected CapCut template placement;
   `auto-per-caption` invokes Paddle OCR and must be reviewed.
3. With CapCut closed, run:

   ```powershell
   .\run_voice_batch.cmd all
   ```

   To run only selected jobs, append `--only clip01 clip02`. Reports are written
   under `batch-runs`; existing output projects are not overwritten.

For a single job, run `run_voice_pipeline.cmd prepare --job clip01` followed by
`run_voice_pipeline.cmd finish --job clip01`. Pass `--source-dir` and
`--template-project` when not using the configured defaults.

## Review and safety

The source video is read-only. Caption language, text, timing, speaker
attribution, masks, and generated takes still require human review. A successful
build is not approval of any of those items. This package does not clone actors,
perform lip-sync, or change source picture.
