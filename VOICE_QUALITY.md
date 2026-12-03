# Clear Speech And Replacement Takes

Opt-in only. Existing commands without `--pacing-profile clear` keep legacy
behavior. No changes to OCR, translations, voice selection, subtitle layout or
CapCut masks. Commands below run in PowerShell from `D:\Vibecode\FilmDubLab`.

## 1. Listen Before Regenerating

The comparison for f1_1 is already available:
`jobs/f1_1/voice-quality/repeat_check_v1/listen.html`.

It includes line_058, line_069 and line_072, with original TTS, fitted dialogue,
current mix and isolated background. Listen for unclear/repeated words in each.
Original WAVs are copied intact; excerpts are separate listening files. No ASR
is used. If the original is clear but only the mix is wrong, inspect background
leakage and mixing before spending time regenerating TTS.

For another render/job:

```powershell
$Job = 'f1_1'
.\run_voice_quality.cmd compare --job $Job --render review_pace_v1 --ids line_058 line_069 line_072 --name repeat_check_v2
```

An existing comparison name is never overwritten. Source/script must match the
render; changing the script first makes that old render unsuitable for this
comparison command.

## 2. Repace Existing Selected WAVs

```powershell
$Job = 'f1_1'
.\run_voice_pipeline.cmd pacing --job $Job --pacing pace_clear_v1 --pacing-profile clear
```

This runs only pacing, not import, TTS or background separation. Clear defaults
to **1.6x**. An explicit `--max-tempo` overrides it and is always printed.
Keep the same profile and ceiling for pacing and render.

The window includes the subtitle slot plus only the necessary following gap,
bounded by the next spoken line or end of the video. Onsets never move. A WAV
that fits plays at 1x; other WAVs speed up only enough to fit, with measured
FFmpeg output rounding and retries still constrained by the ceiling. There is
no trimming of speech, internal silence or suspected repeated words.

Open `jobs/JOB/pacing/pace_clear_v1/listen.html` and `pacing.json`.
Exit 3 means some lines still fail; the log lists all IDs, raw duration,
available window, required ratio and cause. For f1_1, approximately 30 lines
may still exceed 1.6x. Do not raise the ceiling just to bypass these issues:
listen, try another take, or review/reapprove the wording/timing.

## 3. Generate One Alternative For Selected IDs

Only do this for lines whose original WAV is problematic or too long:

```powershell
.\run_voice_quality.cmd regenerate --job $Job --ids line_058 line_072 --name retry_v1
```

Each ID gets one new take with a new cache key and seed, using its locked voice
and approved text. The backend may still produce similar audio; a new seed is
not an acting-quality guarantee. No take is automatically selected. The retry
folder contains dialogue/take-catalog backups, a receipt and `listen.html`.
Repeating the same command resumes the same trial and reuses completed WAVs.
Use another `--name` to request another alternative. A changed script or cast
requires a new trial name and valid script/audition approval.

After listening, run the exact `choose` command printed for the new key:

```powershell
.\run.cmd choose --job $Job --line line_058 --take "KEY_PRINTED_BY_REGENERATE" --for-review
```

Old takes remain selectable with the same command and their old keys, provided
the wording/cast still matches. Do not run `prepare` or `generate` to repace
manually selected alternatives: the legacy preparation flow selects take 1.
Use the `pacing` stage above instead, with a NEW name (e.g. `pace_clear_v2`).

## 4. Render, Then Align The New Audio

Once the current clear plan has no unresolved lines:

```powershell
.\run.cmd render --job $Job --name review_clear_v1 --for-review --background-gain-db -6 --timing-window following-gap --pacing pace_clear_v1 --pacing-profile clear
```

Listen to `jobs/JOB/renders/review_clear_v1/preview.vi.mp4`. No existing render
is replaced. New takes, source/script changes, different windows or a different
ceiling invalidate the clear plan; make a new pacing plan rather than editing
its JSON. A legacy plan cannot be used as a clear plan.

After the preview is acceptable, resume alignment/build for this NEW render:

```powershell
.\run_voice_pipeline.cmd finish --job $Job --resume-from align --render review_clear_v1 --pacing pace_clear_v1 --pacing-profile clear --subtitle-format template --project-name "${Job}_clear_v1"
```

The example keeps template placement for landscape f1_1. Keep your usual
`--subtitle-format` / `--subtitle-rect` and template options for other sources.
Close CapCut when prompted. Never copy karaoke timing from the previous audio;
the align step must run for the new render. Existing projects stay unchanged.

For a new job, `run_voice_pipeline.cmd prepare ... --pacing-profile clear`
forwards the ceiling to generation diagnostics and pacing, but still requires
the existing background listening confirmation. It does not auto-approve
clarity, pronunciation or repetition.
