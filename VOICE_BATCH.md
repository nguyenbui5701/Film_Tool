# Chay Nhieu Video Tuan Tu

Run PowerShell in `D:\Vibecode\FilmDubLab`. No additional packages are needed.
The batch uses the existing single-video pipeline. Jobs run one at a time;
it never automatically approves listening, subtitle review or CapCut checks.

## List And Settings

Edit `voice_batch.json`. Replace the example `video_01` / `video_02` with your
real basenames. Each job uses `source_dir/JOB.mp4` and `source_dir/JOB.json`.

```json
{
  "defaults": {
    "source_dir": "D:/videos",
    "vietsub": true,
    "subtitle_format": "template",
    "project_name": "{job}_vietsub"
  },
  "jobs": ["a1", "a2", "a3"]
}
```

The supplied configuration is **vietsub only**, not voice generation. To use
dubbing, set `vietsub` to `false` and change `project_name`, for example to
`"{job}_voice"`. The old voice default is still legacy pacing with a 2.8x ceiling.
Set `pacing_profile: "clear"` for clear speech (default ceiling 1.6x); an explicit
`max_tempo` overrides that ceiling. Keep matching settings for prepare/finish.

Per-video objects override defaults. Direct MP4 paths are also supported;
the JSON must be beside the video with the same filename stem:

```json
{
  "defaults": {"vietsub": true, "project_name": "{job}_vietsub"},
  "jobs": [
    {"video": "D:/videos/a1.mp4", "subtitle_format": "9:16"},
    {"video": "D:/other folder/a2.mp4", "subtitle_format": "template"},
    {"job": "a3", "source_dir": "D:/videos", "subtitle_rect": "auto"}
  ]
}
```

Allowed settings: `source_dir`, `vietsub`, `pacing`, `render`, `max_tempo`,
`pacing_profile`, `subtitle_format`, `subtitle_rect`, `project_name`,
`template_project`, `resume_from`. For a manual region use
`subtitle_format: "region"` and `subtitle_rect: [x, y, width, height]`.
`subtitle_rect: "auto"` opts into the existing sparse OCR probe.
Template paths support `%LOCALAPPDATA%`; config-relative paths resolve beside
the config file. CLI paths resolve from the shell's current directory.
Use forward slashes or escaped backslashes in JSON.

## Run

Inspect the planned commands first (does not process or validate media files):

```powershell
.\run_voice_batch.cmd all --dry-run
```

For NEW jobs, run the entire list in one invocation:

```powershell
.\run_voice_batch.cmd all
```

For vietsub: import then build each video. Confirm reviewed subtitles and close
CapCut when prompted. For dubbing: import, prepare, then finish each video;
background listening and preview confirmations still occur for each video.
No automatic "yes" is sent to any process.

To split preparation and finishing, especially for dubbed videos:

```powershell
.\run_voice_batch.cmd prepare
# Listen/review the generated audio before finishing.
.\run_voice_batch.cmd finish
```

**If jobs are already imported, do not use `all` or normal `prepare`: run
`finish` instead.** Existing jobs, pacing plans, renders and CapCut projects
are not overwritten or silently skipped. Choosing a new project name does not
make existing renders reusable automatically; resume at the appropriate step.

CLI options override defaults and per-video settings. Examples:

```powershell
# Another config file.
.\run_voice_batch.cmd finish --config "D:\lists\portrait.json"

# Force vietsub mode for the list.
.\run_voice_batch.cmd finish --vietsub --project-name "{job}_vietsub_v2"

# Repace selected WAVs only; no JSON import, TTS or background separation.
.\run_voice_batch.cmd pacing --no-vietsub --pacing-profile clear --pacing pace_clear_v1

# Dubbing, an explicit ceiling, and new outputs.
.\run_voice_batch.cmd finish --no-vietsub --pacing-profile clear --max-tempo 2.8 --pacing pace_clear_v2 --render review_clear_v2 --project-name "{job}_clear_v2"
```

The last command requires a matching clear pacing plan already prepared at
2.8x. `pacing` is not valid in vietsub mode. Subtitle layout options work exactly
as for `run_voice_pipeline.cmd`; the default portrait preset is not suitable
for every landscape source.

## Failure And Resume

By default, a failed job stops its remaining steps and the batch moves to the
next video. Exit 3 is a review checkpoint, not a successful completed job.
Use `--stop-on-error` to stop the whole list at the first non-success result.
Ctrl+C always stops the batch; later jobs are not started.

Each actual run writes `batch-runs/<run-id>/report.json`, updated after every
step. It includes config snapshot, resolved arguments, child command/exit
codes, stopped stage, elapsed time and final summary. Console output remains
live so native prompts work. Reports do not replace the existing per-job
timing/alignment diagnostics. A forcibly killed process may leave a `running`
entry: inspect its outputs before resuming; nothing auto-resumes.

Examples after fixing the relevant issue:

```powershell
# Only these jobs, with their existing imported JSON. Vietsub needs build only.
.\run_voice_batch.cmd finish --only a2 a3

# Voice preparation failed AFTER import; do not import again.
.\run_voice_batch.cmd prepare --only a2 --no-vietsub --resume-from prepare --pacing pace_v2 --max-tempo 2.8

# Voice render already succeeded; restart alignment/build, preserving its name.
.\run_voice_batch.cmd finish --only a2 --no-vietsub --resume-from align --render review_pace_v1

# Project build alone failed. Preserve matching layout/mode settings.
.\run_voice_batch.cmd finish --only a2 --resume-from build --project-name "{job}_v2"
```

`--only` selects exact job IDs and retains their order in the config.
`--resume-from` is not used with `all`; use the specific stage instead.
Do not rerun voice preparation merely to change pacing after selecting alternate
takes: legacy preparation selects take 1. Use the `pacing` stage in that case.

Exit codes: 0 = all attempted jobs succeeded; 3 = review needed with no hard
failure; 2 = at least one hard failure/config error; 130 = interrupted.
Mixed video lists can have different per-item settings, but IDs and destination
project names must be unique (Windows case-insensitive).
# Per-Caption Automatic Masks

Set `"subtitle_rect": "auto-per-caption"` in defaults or a job entry, or pass
`--subtitle-rect auto-per-caption` to the batch command. This overrides the
subtitle-format preset with separate OCR-matched regions, one per caption.
No change applies to jobs that do not opt in. See `VOICE_PIPELINE.md` for
sampling limits, review reports and a single-job command to test first.

## Diagnostic Crop Probe

If a batch stops at finish because OCR cannot match some captions, collect a
small diagnostic probe rather than rerunning every video:

```powershell
.\run_probe_caption_failures.cmd "batch-runs\RUN_ID\report.json"
```

This reads failed jobs' latest region reports and probes the original sampled
frames with localized 2x/3x crops. The crop candidate is only a diagnostic
proposal, not an approved position. Output is a new `caption-crop-probe`
directory beneath the batch run, containing `report.json` and `review.html`.
No job, source JSON, translation, audio, project or region cache is changed.
Prepare failures are not OCR failures and are excluded from this probe.
