# Start from translated captions, without OCR/ASR

Input schema: `video` (filename), `segments` with numeric `start`/`end` seconds,
`text_zh`, `text_vi`, optional boolean `needs_review` and `review_note`.
All entries are spoken captions. Do not include names/logos as standalone entries.
The importer preserves text/timing, refuses overlaps/wrong video/out-of-range
timing and creates a NEW job atomically. It does not verify translation accuracy
or claim Chinese is the language spoken in the audio. No OCR or ASR runs.

## 1. Import

```powershell
cd D:\Vibecode\FilmDubLab
$Job = 'test_film5_chatgpt'
$JobDir = "D:\Vibecode\FilmDubLab\jobs\$Job"
.\run_chatgpt_input.cmd 'd:\youtube\xàm\vd3\source\meme\02_DICH_VI.json' `
  --video 'D:\Vibecode\FilmDubLab\video\test_film5.mp4' --job $Job
```

Replace these paths/job names for another video.
Add `--validate-only` for validation without creating files.
The existing OCR workflow/config is untouched. Keep the external JSON as the
input; use dialogue.json/UI for subsequent local changes, not reimport over a job.

### Optional speech editing prompt

Send `Prompt_film_chatgpt_speech_v2.txt` with your timed-caption JSON to ChatGPT.
Save the returned file under a NEW name, for example `02_DICH_VI.speech-v2.json`.
It retains `text_vi` as reference and adds `spoken_vi`, `subtitle_vi`, `direction`.
The importer uses explicit spoken/subtitle values; absent values fall back to
text_vi exactly as before. Invalid/empty explicit values are rejected, not hidden.
The full original segment remains in `external_segment` for comparison.

Direction is a listening note only; the TTS worker does not implement acting
control. Punctuation suggests pauses but does not guarantee measured durations.
Do not add hesitations or laughter that the scene does not support.

Existing translation, jobs and WAVs are NOT migrated or regenerated. For an A/B
test, import the new file under a new job name, then choose its voice explicitly:
a new import still starts with the legacy default, not a voice inherited from
another job. Your current test_film5_chatgpt cast remains unchanged.
Use the usual wording review, samples, pacing and render checks after editing.
The older request_id-based workflow still uses Prompt_film_translation_v1.txt;
its output contract is unchanged and now includes the same pacing guidance.

### Rollback for this update

Backup created before edits:
`backups/before-speech-prompt-20261024-050455-498.zip`.
An unpacked copy is beside it, with `code/`, `job-metadata/` and `sha256.csv`.
It contains code/config and current job top-level JSON metadata, NOT video,
models or WAVs. Those remain untouched in their original locations. This is a
rollback snapshot for this update, not a complete disaster-recovery backup.

To restore the edited existing files, stop running FilmDubLab tasks first:

```powershell
cd D:\Vibecode\FilmDubLab
$Before = 'D:\Vibecode\FilmDubLab\backups\before-speech-prompt-20261024-050455-498\code'
foreach ($File in @('Prompt_film_translation_v1.txt','film_chatgpt_input.py','test_film_chatgpt_input.py','CHATGPT_INPUT_WORKFLOW.md')) {
    Copy-Item -LiteralPath (Join-Path $Before $File) -Destination (Join-Path 'D:\Vibecode\FilmDubLab' $File)
}
```

Use this rollback only before making additional changes to these files, otherwise
compare and back up the newer versions first. Do not restore job-metadata over
new work; this update did not change the job. To return to the old prompt without
rolling back code, simply use your old text_vi-only JSON; it remains supported.

## 2. Listen before choosing a voice

After checking the imported Vietnamese wording:

```powershell
.\run.cmd approve-audition --job $Job
.\run.cmd voices --job $Job --engine vieneu
.\run.cmd sample-voice --job $Job --engine vieneu --voice 'Trúc Ly' `
  --ids line_001 line_010
Start-Process "$JobDir\listen.html"
```

Repeat sample-voice with another real preset ID from the catalog. No cast or
selected take is changed. A name alone does not establish region or similarity.
When you have listened and decided:

```powershell
.\run.cmd cast --job $Job --speaker narrator --engine vieneu --voice 'Trúc Ly'
```

Vbee is NOT an installed local engine or an implemented backend here. To hear
HN - Ngoc Huyen, select that voice on Vbee's website and use its listening preview
on a few lines from this JSON. Do not use downloaded Vbee samples to clone a local
voice. Using the real Vbee voice throughout needs a separate authorized API or
per-line audio import integration after choosing the voice. No credentials or
text are sent to Vbee by these commands.

## 3. Generate and separate background (existing commands)

```powershell
$Tempo = 1.4  # Explicit ceiling, not a fixed speed; change after listening.
.\run.cmd generate --job $Job --for-review --max-tempo $Tempo
.\run.cmd separate --job $Job
Start-Process "$JobDir\listen.cast.html"
```

One take per line; unchanged takes remain cached. Keep WAV timing checks and the
review notes from ChatGPT. A translation can be correct but longer than its slot.
Listen to the separated background before the next command; confirm ONLY when
source dialogue is absent and important effects are acceptable.

## 4. Render and package

```powershell
.\run.cmd review-background --job $Job --no-source-speech --effects-ok
.\run.cmd render --job $Job --name review_v1 --for-review `
  --background-gain-db -6 --timing-window following-gap --max-tempo $Tempo
.\.venvs\control\Scripts\python.exe -B -X utf8 prepare_capcut_film.py `
  --job $Job --render review_v1 --output "$JobDir\capcut-input.review_v1.json"
```

Use a new render/package name when a successful output already exists. No speech
is cut to fit. Review preview.vi.mp4 before building the CapCut project.

## 5. CapCut

Use the existing build_film_projects_batch.cmd with this new package and its
background/dialogue WAVs, original video and your film template. Use
`--subtitle-placement template`: this input has no bounding boxes. Position the
sample subtitle in the template where the Chinese subtitles need covering.
Original audio stays ON; mute it yourself in CapCut as before.

Skipped: lane discovery, Paddle, subtitle classification, OCR repairs, ASR
comparison, translation export/import round trip. Retained: input validation,
voice audition, timing checks, background listening, render review and CapCut.
