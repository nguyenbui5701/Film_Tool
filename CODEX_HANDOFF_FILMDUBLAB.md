# FilmDubLab Codex Handoff

This document is the project handoff for a new developer/Codex workspace. Read it
with `AGENTS.md` before changing code. It describes the current FilmDubLab tool;
it is not a request to rebuild the pipeline.

## Purpose and guardrails

FilmDubLab is a Windows, CPU-first pilot for Chinese-subtitle OCR, Vietnamese
translation, TTS, background separation, review rendering, and CapCut project
preparation. It is separate from the meme pipeline.

- Never modify source video or install into another project/environment.
- Preserve `paddle.timeline.json` as canonical OCR evidence. Corrections belong
  in review/candidate/job data with provenance; do not silently rewrite raw OCR.
- Do not clone actors, lip-sync, alter the source picture, or silently fall back
  to source speech when voice/background processing fails.
- AI/ASR output is evidence, not approval. Do not treat confidence, missing ASR,
  matching Vietnamese text, or repeated OCR text as proof by itself.
- Do not discard undecidable content. Keep it pending for a human review.
- Never overwrite a completed job, approved render, CapCut project, or source
  media. Use a new job/output name when the workflow requires a new revision.
- Keep each engine in its own venv and model caches inside this project root.
- Do not change meme code, upstream PaddleOCR/ProPainter, CUDA, or unrelated
  project environments.

## Current architecture

- `filmdub.py`: shared job/schema validation, path safety, media probes, take
  catalog, timing reports, render/mux checks, and CLI entry points.
- `film_workflow.py` / `run_film_workflow.cmd`: config-driven orchestration of
  prepare, OCR, export/import translation, audio, render, package, and CapCut.
- `film_ocr.py`: source/audit handling, Paddle timeline conversion, style/lane
  filtering, caption candidate creation, overlap rejection, and import.
- `film_subtitle_lanes.py`, `film_confirmed_lane.py`,
  `film_subtitle_style.py`, `film_temporal_roi.py`: lane discovery/confirmation,
  subtitle-vs-screen-text review, and conservative temporal crop filtering.
- `film_hybrid_review.py`: optional ASR comparison. ASR can flag an OCR caption
  for review; it must not replace Chinese source text, especially when ASR is
  Korean or uncertain.
- `film_ai_review.py`, `film_ai_review_bundles.py`,
  `film_ai_review_selection.py`, `film_ai_review_images.py`,
  `film_ai_review_gate.py`, `film_ui_ai_review.py`: optional offline ChatGPT
  review-package/response exchange, validation, UI integration, and final-review
  gate. No API or automatic upload is used.
- `film_ui.py`, `film_ui_edits.py`, `film_ui_tasks.py`, `film_ui_assets/`:
  local browser UI, revision-checked editing, task execution, and static assets.
- `film_translation.py`: strict translation request/response validation. The
  request ID binds the translation to the exact video/transcript revision.
- `worker.py` and `requirements/`: isolated ASR/TTS/background worker adapters
  and dependency pins.
- `build_film_capcut_project.py`, `film_capcut_look.py`,
  `prepare_capcut_film.py`, `export_subtitles.py`: CapCut package/project and
  subtitle outputs.
- `film_caption_*`, `film_ocr_recheck.py`, `film_ocr_repairs.py`:
  evidence-backed caption grouping, review, recheck, and repair. Recheck is
  read-only; applying a repair must preserve backup/history and invalidate stale
  approvals.

Tests are the `test_*.py` files. Browser/UI tests are separate and may require
Microsoft Edge and Playwright.

## Supported workflows

### Manual OCR workflow

1. Configure a fresh job; prepare video and review subtitle-lane samples.
2. Confirm the Chinese lane/ROI before OCR. Inspect style decisions and raw OCR
   evidence. Keep `subtitle`, `screen-text`, and `other-subtitle` distinct.
3. Import the audit into a new OCR job. Any overlap or unresolved required
   decision must be reviewed; do not bypass it by editing reports.
4. Review `dialogue.json`, line timing, text, OCR evidence and candidate repairs.
   Merge only when source frames support one continuous caption/utterance.
5. Export a translation request. Any source text, timing, ID, classification, or
   dubbing change makes the old request stale; export a new filename and
   translate that exact revision.
6. Import translation, review `spoken_vi` and `subtitle_vi`, then generate
   listening takes and separated background.
7. Human-review wording, speaker attribution, takes, background and timing.
   Render is blocked until required review/approval gates pass.
8. Inspect preview and package; use new output names rather than overwriting.

### Optional ChatGPT OCR review

The AI review flow is a separate optional branch, not a replacement for human
approval:

1. In the Film UI, export an AI review package from the selected OCR audit.
   Choose warning scope or all OCR as appropriate. The package contains request
   JSON and source-image evidence; it does not upload itself.
2. Manually send the listed JSON/images or ZIP to ChatGPT. Ask it to inspect the
   evidence and return the specified response JSON. A ZIP is only transport; do
   not claim its images were reviewed unless they were actually opened.
3. Import responses for every batch. The importer validates request/audit/lane
   revisions, coverage, IDs, duplicates, groups and evidence references. Partial
   batch import can be resumed; a job is created only after required batches
   are complete.
4. Create a new draft OCR job; do not overwrite an existing translated job.
5. Review AI-applied and pending decisions in the final review UI. AI confidence
   is not user approval. Resolve uncertain items, inspect source video, then
   translate, generate/listen, approve, render, and package.

AI review currently does not invent captions absent from OCR. A temporal recheck
can provide evidence for a suspected missing caption, but a person must review
it before repair.

## Data and revision rules

- `jobs/<job>/dialogue.json` is the current editable job; source jobs/audits hold
  provenance and raw OCR. Preserve backups and AI/manual edit histories.
- `ocr-review.json`, style reports, hybrid review, timing reports and AI review
  reports are diagnostics/evidence, not authoritative data to hand-edit.
- `caption-edits.ui.json` is revision-bound. If source, lane, raw OCR, or
  candidate revision changes, regenerate/review the patch rather than modifying
  its signature.
- Translation import requires an exact `request_id`, exact ordered line IDs,
  exact source text, and complete rows. After edits, regenerate the request;
  never force an old translation onto changed dialogue.
- Render uses actual take duration and checks slot/next-turn/video bounds. It
  must never trim words or silently move onset. `max_tempo` is a ceiling, not a
  fixed speed; listening review is still required.
- A `screen-text` item is not dubbed. `other-subtitle` means another subtitle
  lane and is not the same as screen text. Uncertain classification stays
  pending.

## Setup on a new Windows machine

Requirements: Python 3.10 x64, `ffmpeg`, and `ffprobe` on `PATH`. No CUDA is
required; Demucs is installed from the CPU PyTorch index.

```powershell
cd D:\Vibecode\FilmDubLab
$Python310 = (& py -3.10 -c "import sys; print(sys.executable)").Trim()
ffmpeg -version
ffprobe -version
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -Component all -Python $Python310
```

`setup.ps1` creates `.venvs\control`, `asr`, `vieneu`, `zerotts`, `demucs`, and
`capcut`; it writes actual `pip freeze` records under `locks/`. Model weights
download on first model use into `cache/`. No venv, cache, job, video, or
machine-specific config is included in the source transfer ZIP.

Package manifests currently pin ASR `faster-whisper==1.2.1`, VieNeu
`vieneu==3.8.3`, ZeroTTS `zerotts==0.1.5`, and CapCut/Pillow
`Pillow==11.3.0`. Demucs uses `demucs==4.0.1`, `torch==2.5.1`,
`torchaudio==2.5.1`, `numpy<2`, and `soundfile>=0.12,<0.14`.

After extraction, create a new config from `film_workflow.auto.example.json` or
use **Video mới** in the UI. The checked-in example is machine/job-specific in
this working copy: replace video, source/OCR job names, CapCut template paths,
project/output names, and lane-confirmation path before use. Do not copy
`film_workflow.json` or `configs/*.json` blindly to another machine.

Start the local UI:

```powershell
.\run_film_ui.cmd
```

It listens on loopback (`127.0.0.1`); do not expose it to LAN. CLI entry points
remain available via `run.cmd`, `run_film_ocr.cmd`,
`run_film_translation.cmd`, `run_film_workflow.cmd`, and
`run_film_ai_review.cmd`.

## Validation

Run the Python suite in the isolated environment:

```powershell
.\.venvs\capcut\Scripts\python.exe -B -m unittest discover -p "test_*.py"
```

Optional browser acceptance requires the UI server, Microsoft Edge, and the
Playwright setup used by `check_film_ui_browser.py` and
`check_film_ai_review_ui.cjs`.

For a code change, first identify the owning abstraction and a focused test.
Never use the source video or another user's job as a disposable fixture. Keep
the source image immutable and report any unverified visual/language decision.