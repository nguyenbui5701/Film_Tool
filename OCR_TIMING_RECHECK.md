# Targeted OCR recheck after a timing failure

Do not speed up a WAV to compensate for a fragmented or incorrect OCR timeline.
Consecutive lines can represent one continuous source subtitle, especially when
an old crop clipped the top of glyphs. Repeated OCR text alone does not prove
one utterance: blank frames, scene changes and repeated speech need review.

## Existing f01 job

```powershell
cd D:\Vibecode\FilmDubLab
.\run_f01_timing_recheck.cmd
```

The prepared plan covers 39 render failures plus their related neighbors:
21 windows, 3,268 frames, about 54.5 seconds of source video. This is content
duration, NOT an estimate of processing time. The expanded ROI is
`[0,894,1920,186]`. Paddle loads once, processes every frame without reuse,
and maps observations to the original frame/time coordinates.

Output directory:
`jobs/f01_ocr/ocr-recheck-20261005-214101-810177/`

- `plan.json`: source/script identity, selected lines, frame windows and ROI.
- `window_*.json`: per-frame raw OCR, including frames without detections.
- `review.json`: old lines versus newly observed runs and merge candidates.
- `review.html`: comparison and up to five source crops per window.

No full crop movie, frame ZIP or TTS is generated. The same command reuses
completed matching windows. An interrupted window is rerun; partial evidence
is never treated as a complete result. Progress is printed each 60 frames.

The tool DOES NOT edit `dialogue.json`, translations, take selection, WAVs,
render limits or approvals. It does not automatically approve/apply merges.
After recheck, review the observed source words and timing before deciding
which old lines to replace. Different translations within a proposed merge
must be reconciled explicitly; matching Vietnamese wording is not merge proof.
Runs touching the edges of the sampled window may need a wider recheck.
Unresolved OCR gaps/variants stay visible in the report, not silently bridged.

## Other jobs / new render reports

```powershell
.\run_film_ocr_recheck.cmd plan --job YOUR_JOB
# Use the exact plan.json path printed above:
.\run_film_ocr_recheck.cmd run --plan "D:\Vibecode\FilmDubLab\jobs\YOUR_JOB\ocr-recheck-TIMESTAMP\plan.json"
```

To inspect specific lines instead of all current failures:

```powershell
.\run_film_ocr_recheck.cmd plan --job YOUR_JOB --line line_338 --line line_339 --padding 1.0
```

`--roi X Y W H` overrides the default vertically expanded existing ROI. Review
it for bilingual/multiline videos to avoid including the other subtitle lane.
The timing report must match the current dialogue revision. If wording/timing
changed since render, generate a fresh render report and plan first. The run
also refuses a plan for a modified source/script.

This evidence pass checks only the requested problematic windows. It is not
a guarantee that all other captions in a long film are accurate. The separate
Paddle/meme implementation is imported nowhere and is not modified.

## Reviewed f01 repair proposal

Open `jobs/f01_ocr/ocr-recheck-20261005-214101-810177/repairs.v1.html`.
The 23 proposed changes reduce 876 spoken rows to 838 without renumbering
unrelated IDs. The original dialogue is NOT yet changed by preview.

Two wording changes need new audio:

- `line_230`: source is `诶？`, not `送？`; Vietnamese changes from `Tặng?` to `Hả?`.
- `line_328`: source is `今天我过生日`, but its 0.567s slot is genuinely short;
  try `Hôm nay sinh nhật tôi.` without the filler `là`, then measure the new WAV.

For `line_361` the donor is `line_362` (`Hừ.` rather than `Ting.`).
For `line_691` the donor is `line_692`, retaining the character name Nhất Nhất.
Same-spec donor WAVs are verified by hash and copied only to a new cache key;
the original WAVs are never overwritten. Other unchanged lines retain their IDs.

Timing caveats remain in the preview: `line_672` was already visible before
the recheck window began, so its new onset is a conservative observed bound,
not the exact start of the fade-in. The end of `line_598` is retained from the
original timeline; the recheck did not cover that final edge.

After reviewing the proposal:

```powershell
cd D:\Vibecode\FilmDubLab
.\apply_f01_ocr_repairs.cmd --reviewed
.\run.cmd approve-audition --job f01_ocr
.\run.cmd generate --job f01_ocr --for-review
```

Apply backs up `dialogue.json`, `takes.json` and the patch under
`jobs/f01_ocr/ocr-repair-backup-TIMESTAMP`. It refuses stale patches,
overlapping replacements, changed donor audio or existing conflicting WAVs.
The old take catalog entries and all WAVs are preserved. Script/take approvals
are cleared so they cannot silently carry over to changed timings or wording.
The ordinary generate command reuses verified cache entries; normally only
the two wording changes above synthesize again. Do not re-import the old
translation file, which describes the previous rows.

Listen to the two new takes and inspect the timing report before rendering.
The preview predicts no remaining failures among reusable takes at the user's
existing 2.0x limit. This excludes pending TTS and is not a claim that all
speech sounds natural, nor that the new WAVs will necessarily fit.
No render settings, source video, background track or meme code are changed.

## Keep diagnostic and render tempo limits consistent

The standalone generate command defaults to 1.4x. Pass the same limit as render;
workflow `audio` now forwards the config's `max_tempo` automatically. This is
only a diagnostic ceiling, not a fixed synthesis speed or listening approval.

```powershell
.\run.cmd generate --job f01_ocr --for-review --max-tempo 2.0
# Re-measure existing takes without generating or rendering:
.\run.cmd timing --job f01_ocr --max-tempo 2.0
```

Use `selected: true` takes when reading the report; old stale cache entries
are retained intentionally. The summary separates selected failures from old
takes. `needs_speedup` can still sound rushed and needs listening review.

The first shortened line_328 take was 1.28s in a 0.567s slot (2.259x), so it
still exceeded the current 2.0x ceiling. The user subsequently approved
`Nay sinh nhật tôi.`. Only that line's spoken/subtitle wording was changed,
with a dialogue backup. Regenerate and measure it; no timing/tempo limit was
changed and the original WAVs remain available.
