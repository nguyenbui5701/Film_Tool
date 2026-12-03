# Two Commands For A Portrait Karaoke Project

For sequential multi-video runs, edit `voice_batch.json` and use
`run_voice_batch.cmd`; see [VOICE_BATCH.md](VOICE_BATCH.md).

For opt-in clearer speech, following-gap pacing and selective replacement
takes, see [VOICE_QUALITY.md](VOICE_QUALITY.md). The `pacing` stage works on
existing selected WAVs without repeating import/TTS/background separation.

Run in PowerShell from D:\Vibecode\FilmDubLab:

```powershell
$Job = 'a4'
.\run_voice_pipeline.cmd prepare --job $Job
.\run_voice_pipeline.cmd finish --job $Job
```

Default inputs: D:\youtube\xam\vd3\source\aff\JOB.json and JOB.mp4
(the actual default folder uses the existing accented name, as in your previous commands).
Use `--source-dir "PATH"` on prepare for a different folder.

- Prepare imports ChatGPT input, casts Ngoc Huyen, generates take 1, separates
  background and creates pace_v1 with max-tempo 2.8. The existing listening and
  background review prompt is retained. Answer y only after listening.
- Finish renders review_pace_v1, aligns karaoke, then asks you to check the
  preview and close CapCut before building project JOB. It uses sr14_end,
  9:16 subtitle format, karaoke preview, original gain -18 dB and dialogue +6 dB.
- Pacing failures stop the run. Alignment exit 3 is handled only as explicit
  karaoke preview: low-score valid timing gets warnings, invalid timing stays
  white. The builder still validates report freshness and full ID coverage.
- No outputs or existing projects are overwritten. No tasks run in parallel.

Resume explicitly after fixing a failed step:

```powershell
.\run_voice_pipeline.cmd prepare --job $Job --resume-from prepare --pacing pace_v2
.\run_voice_pipeline.cmd finish --job $Job --pacing pace_v2 --render review_pace_v2
.\run_voice_pipeline.cmd finish --job $Job --resume-from align
.\run_voice_pipeline.cmd finish --job $Job --resume-from build --project-name a4_v2
```

These are alternatives, not commands to run consecutively. Keep the same
`--pacing`, `--render` and `--max-tempo` overrides when resuming that run.
The first resume skips input import; existing pacing still requires a new name.
If only building fails, resume from build instead of rerendering or realigning.
Use `--template-project "PATH"` to choose another clean template.

## Vietsub Only (Opt-In)

Use `--vietsub` to keep the original video's audio at 100% (0 dB) and add only
Vietnamese subtitles plus the existing synchronized Blur/Rectangle mask.
Text is static yellow `#F0FF00`, with the same black stroke/shadow as karaoke.
There is no word highlighting, TTS, pacing, background separation, audio render
or karaoke alignment. Without the flag, the existing voice flow is unchanged.

For a NEW job, import matching JOB.json/JOB.mp4, then build:

```powershell
$Job = 'a4'
.\run_voice_pipeline.cmd prepare --job $Job --vietsub --source-dir "D:\path\to\inputs"
.\run_voice_pipeline.cmd finish --job $Job --vietsub --project-name "${Job}_vietsub"
```

If the job already exists, run only `finish --vietsub`. No render or WAVs are
required. Do not re-import an existing job. Existing projects are never
overwritten: use another `--project-name` if the name already exists.
The import step retains the existing source-audio extraction into original.wav;
that WAV is not added to the vietsub project and no models run.

The same layout options remain available:

```powershell
# Landscape source: keep template placement instead of the default portrait preset.
.\run_voice_pipeline.cmd finish --job $Job --vietsub --subtitle-format template --project-name "${Job}_vietsub"

# Opt-in sparse OCR to locate the subtitle/mask region.
.\run_voice_pipeline.cmd finish --job $Job --vietsub --subtitle-rect auto --project-name "${Job}_vietsub_auto"
```

Portrait source can use the default `--subtitle-format 9:16`; manual regions
still use `--subtitle-format region --subtitle-rect X Y WIDTH HEIGHT`.
Mask timing follows the subtitle intervals, not the old dubbed WAV timing.
Use `subtitle_vi` when present, otherwise `spoken_vi`. Use original
`caption_start`/`caption_end` when present, otherwise line start/end; no
following-gap extension is applied. Speech captions remain included even if
their `dub` switch is off. Screen text needs its own verified OCR rectangle.
Missing/invalid translations, invalid timing and overlapping subtitle turns
are rejected rather than guessed. Review subtitles and close CapCut when
prompted. Inspect the resulting project before exporting.

Direct builder equivalent (with a reviewed job and your existing look/template):

```powershell
.\run_build_voice_project.cmd --job $Job --vietsub --template-project "$env:LOCALAPPDATA\CapCut\User Data\Projects\com.lveditor.draft\sr14_end" --project-name "${Job}_vietsub" --subtitle-format 9:16 --install
```

Do not combine `--vietsub` with `--karaoke`/`--karaoke-review`. Tempo, pacing and
render options are not used by the wrapper in vietsub mode. Original audio is
not ducked or muted; overlay video copies are muted to avoid doubling it.

## Source Aspect Ratio

`--subtitle-format 9:16` is the default for portrait source. For landscape
sources, use `--subtitle-format template` to disable the portrait subtitle/mask
preset and keep the existing look placement. This does NOT turn off subtitles,
mask or karaoke, and does not change the output canvas to landscape. The film
template canvas is still 9:16 with aspect-fit video inside it.

If only build failed, resume without rendering or aligning again:

```powershell
.\run_voice_pipeline.cmd finish --job $Job --pacing pace_v2 --max-tempo 3.2 --subtitle-format template --resume-from build
```

Check mask coverage for each source; template placement is not automatic OCR.

## Fixed Speech Bubble / Manual Region (Opt-In)

Use `--subtitle-format region --subtitle-rect X Y WIDTH HEIGHT` for a fixed
subtitle region in ANY source aspect ratio. Coordinates are original source
pixels, not screenshot or canvas pixels. The output keeps the existing template
canvas (currently 9:16) and aspect-fits the video. Both text and mask use the
region center. Mask dimensions match the region; full captions are measured
with the donor font and shrunk as needed before karaoke states are created.
No words, line breaks, speech, karaoke timing or source media are changed.
Missing font or an unusably small region fails instead of guessing font metrics.

For food1 (1440x1080), sampled frames place the speech bubble in this region:

```powershell
.\run_voice_pipeline.cmd finish --job food1 --resume-from build --render review_pace_v1 --subtitle-format region --subtitle-rect 448 954 464 60 --project-name food1_region_v1
```

Close CapCut first. Check the entire clip: these coordinates are a manually
selected starting region, not per-frame OCR. They must not be reused blindly for
other videos or moving subtitles. Existing `template` / `9:16` commands retain
their behavior. No TTS/render/alignment rerun is needed for this layout change.
The direct `run_build_voice_project.cmd` accepts the same format and rectangle.

## Automatic Region (Opt-In Sparse Paddle Probe)

```powershell
.\run_voice_pipeline.cmd finish --job $Job --resume-from build --subtitle-rect auto --project-name "${Job}_auto_v1"
```

`--subtitle-rect auto` selects region mode automatically for any source aspect
ratio, overriding the wrapper's default 9:16 subtitle format. Without this flag
the previous behavior is unchanged. The output canvas remains the template's
portrait canvas, not automatically the source aspect ratio.

This uses the existing installed Paddle environment read-only. It samples up to
32 caption midpoints across the video and matches OCR with the job's original
Chinese text, rather than choosing every text box in a lower-screen band. It
does not change source JSON, translations, selected takes, render or alignment.
At least three usable captions and 80% matching samples are required. Multiple
matching locations or unstable caption geometry stop the build rather than
guessing. Short/missing/unmatched Chinese text may require a manual rectangle.
Unrotated constant-frame-rate video is required for this first version.

The result is one fixed padded region enclosing matched captions. Evidence,
cache and three marked preview frames are saved under
`jobs/JOB/subtitle-rect-auto/SIGNATURE/`; see `region.html` and `region.json`.
This is sample-based positioning, not a guarantee for every frame. Check the
full CapCut output, especially unusually long captions or changing positions.
Failures include the report path; use the explicit region command above if
needed. Cached detection is reused only for the same source/captions/code.

## Separate Automatic Regions Per Caption

ChatGPT input segments may explicitly set `"kind": "screen-text"` for labels
or commentary overlapping spoken captions. Import preserves their IDs/timing
and disables reading them. Other segments remain speech by default; overlapping
speech is still rejected. This is an explicit reviewed classification, never
inferred from wording. With `--vietsub --subtitle-rect auto-per-caption`, the
builder also locates screen-text and places it on its own text track. It does
not give it the dialogue blur/mask, or move it to the dialogue subtitle lane.
Without automatic positioning, screen-text still needs a reviewed OCR bbox.

For captions that change position between sentences, opt in to separate masks:

```powershell
.\run_voice_pipeline.cmd finish --job f2_1 --vietsub --subtitle-rect auto-per-caption --project-name f2_1_vietsub_regions_v1
```

For a voice/karaoke project, omit `--vietsub` and add `--resume-from build`
with the existing `--render` name. The direct `run_build_voice_project.cmd`
also accepts `--subtitle-rect auto-per-caption`.

The probe first samples three frames (20%, 50%, 80%) inside EVERY source caption.
Compatible previous raw OCR frames are reused; only missing frames run Paddle.
At least two distinct matching frames per caption are required. Each caption
gets a small padded mask around its Chinese text, with the Vietnamese text
centered there. Vietnamese font size is fitted to video bounds independently
of mask width. The existing template canvas and aspect-fit are retained.

If exactly one initial frame matches, the tool probes up to four nearby frames
(two/four frames before and after the match), strictly within the same caption.
This handles subtitles that disappear before the JSON interval ends, without
accepting a single-frame guess or borrowing another caption's box. Existing
raw OCR is reused, including recovery frames. Successful recovery prints a
visibility/timing warning: subtitle and mask timing are NOT shortened. Check
the interval in CapCut. Zero matches, ambiguous text or moving geometry still
require review; there is no global threshold reduction or full-video OCR rerun.

Short captions normally use exact text matches (spacing/punctuation ignored),
OCR confidence at least 0.95 and two distinct matching frames. Literal matches
also support numbers and symbols from the JSON, e.g. a Chinese phrase with
`26` or `~`. Literal recognition at 0.8-0.95 requires three distinct frames.
The older fixed `auto` mode is unchanged.

For captions of at least three Chinese characters, if the normal 88% matcher
has fewer than two matching frames and no ambiguity, per-caption mode can use
a 70% position-only fallback. It requires OCR confidence >=0.95, comparable
text lengths (0.8-1.25 ratio), the same observed variant in at least two frames,
stable geometry and no competing qualifying location. Reports record the observed variant and score;
the source text, Vietnamese translation and timing are never rewritten. A
fallback is positional evidence, not approval that the translation is correct.

If text matching still fails, position-only mode uses a subtitle lane supported
by at least three nearby, text-matched captions. Paddle boxes in that lane may
be used even when recognized words/confidence differ from JSON. Box location,
height, width stability and distinct frames are checked; a clearly competing
box or moving caption is not silently accepted. No rectangle is copied from
another caption. Screen-text is not assigned to the spoken subtitle lane.

If no usable box exists, only the affected source frames are cropped around
the inferred lane, enlarged and sent to Paddle with recognition DISABLED.
Detector polygons are mapped back to source coordinates; the search crop itself
is never used as the mask. These results are cached under `subtitle-detection`.
Missing positions now get at most two scale retries: lane crops at 2x then 3x.
Frames already yielding usable lane boxes are not retried. Without a reliable
lane (including screen-text), recognition retries use full-frame input at
0.75x then 1.25x; Paddle's detector size limit still applies. No subtitle text,
timing or translation is replaced. Already successful captions are untouched.
Failure at both scales remains a review issue, not a fabricated rectangle.
Warnings and the region report identify position-only choices. Review them in
CapCut: clothing/sign text can still be mistaken for a caption. Original text,
translation, classification, audio and timing are not modified by positioning.

This is NOT continuous tracking. If text moves within one caption, appears at
multiple matching locations, or lacks enough matching frames, the build stops
and prints affected IDs. Inspect
`jobs/JOB/subtitle-regions/SIGNATURE/regions.json` and `review.html`; do not
enlarge one global blur to bypass the warning. No source JSON is edited.

Existing `auto`, manual rectangles and commands without this new flag keep
their previous behavior. Source video, translations, audio and old projects
are not changed. Use a new project name and check coverage in CapCut, including
caption starts/ends that are not among the three sampled frames.

### Aspect Ratio And Coordinates

Source-positioned subtitles now use the centered, uncropped aspect-fit video
created by the builder. The scale is `min(canvas_width/source_width,
canvas_height/source_height)`, for all source ratios, not a hardcoded 4:3 branch.
For 1440x1080 on a 1080x1920 canvas, scale is 0.75 and the visible image is
1080x810. Text centers are mapped into that image; Rectangle mask centers and
sizes remain normalized to the source video. Their normalized numbers differ,
but their visible positions coincide. Native 9:16-on-9:16 placement is unchanged.
The builder prints source size, canvas size and mapping scale.

When template mode has some manually reviewed `caption_bbox` values, the voice
wrapper now completes remaining caption regions using Paddle/cache before
building. It never alternates manual placement with the donor's old placement.
Direct builder calls reject incomplete manual layouts rather than silently
mixing them. Existing manual boxes are still authoritative: this does not
correct a wrong manually entered rectangle or mismatched video/translation.
No existing project is rewritten. Use a new project name to test the correction.

### One-Line Subtitle Frames

For single-line source captions with single-line Vietnamese text, FilmDub builds
native `text` materials (auto-sized frame) instead of auto-wrapping `subtitle`
materials. The old 0.82 line-width limit becomes 1.0, fixed text dimensions are
cleared and truncation stays off. This expands the text box, not the characters:
no increase in font size or horizontal clip scale, and no position/mask changes.
Existing proportional shrink-to-fit still applies to overly long region captions.
Explicit Vietnamese line breaks, multiline source captions and screen-text retain
their previous layout. Karaoke copies the same one-line settings for every state.
Old input packages without source-line metadata use the Vietnamese line breaks.

### Concise Batch Errors

`auto-per-caption` also matches vertically stacked caption blocks (for example,
two-line captions or ingredient lists). Rows must be adjacent, aligned, similar
in height and collectively match the source; explicit multiline inputs require
every row. At least two distinct frames and the existing geometry checks remain
required. Padding uses individual text height, not total block height.

Decorative supplementary emoji can be ignored for position matching; letters,
digits and operators are not stripped. The mask covers detected text, not an
adjacent emoji graphic. Source words, translations and timing are never edited.
New matching reports reuse compatible raw OCR caches. A missing `caption_bbox`
does not require manual input when those cached observations establish a region.

Every `run_voice_batch.cmd` run writes `batch-runs/TIMESTAMP/errors.md` alongside
`report.json`. It is updated after each job and contains only failed/review jobs,
failed stage, relevant error messages, current caption report/review paths,
line IDs, source text, frame bounds, attempted scales and a retry command.
Give this one file to Copilot; a full console log is not required. The console
still streams output and accepts existing interactive prompts. Original media
and JSON are not copied into this summary. Successful jobs are omitted.

For already imported vietsub jobs, rerun only finish (choose a fresh project name):

```powershell
.\run_voice_batch.cmd finish --vietsub --subtitle-rect auto-per-caption --project-name "{job}_vietsub_retry_v1"
```

Add `--only f7_1 f8` to limit retries to selected IDs in the batch config.

## Pacing Failure / Changing The Ceiling

The final pacing log lists every failed line, its WAV duration, slot duration,
minimum required ratio and error reason. That ratio is a duration lower bound,
not a guarantee of natural speech or an exact FFmpeg output duration.
No ceiling is changed automatically. For example, to try 3.2 instead of 2.8:

```powershell
.\run_voice_pipeline.cmd prepare --job a6 --resume-from prepare --pacing pace_v2 --max-tempo 3.2
.\run_voice_pipeline.cmd finish --job a6 --pacing pace_v2 --max-tempo 3.2
```

Existing valid takes are cached by the preparation steps; input import is
skipped. Listen again before confirming background/preview. If a render already
exists, add a new `--render review_pace_v2` to finish. A higher maximum is a
ceiling, not a fixed speed applied to all lines. Keep pace_v1 for comparison.
