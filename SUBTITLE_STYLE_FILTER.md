# Visual subtitle filtering

This opt-in FilmDubLab step reads original video pixels after OCR. It does not
modify the Paddle implementation, raw timeline, translations, or source media.
It samples up to three interior frames per raw OCR segment. No OCR is repeated.
The existing OCR Python is used read-only for OpenCV/NumPy; no installation or
GPU model is needed for this check.

## Enable for new videos

Add `"subtitle_filter": "white-outline"` to the workflow config. Existing configs
without this key retain the old behavior (`off`). Run the ordinary OCR stage.
This profile is intended for white, dark-outlined, approximately centered static
subtitles. It is not a font recognizer or an audio/speech classifier.

Reliable white-outline samples establish a typical height and position. Clear
color/geometry disagreements become screen text. Fades, unstable geometry,
moving captions, insufficient anchors, and mixed evidence require human review.
The classifier can still confuse visually identical signs with subtitles; review
all dialogue before translation. Do not lower thresholds merely to remove a stop.

## Reuse existing f02 OCR

From `D:\Vibecode\FilmDubLab`:

```powershell
.\run_film_ocr.cmd import `
  --job f02_source `
  --new-job f02_ocr `
  --audit-dir ".\jobs\f02_source\ocr-run-xazt8fil" `
  --roi 0 918 2520 138 `
  --subtitle-filter white-outline
```

This analyzes the current `paddle.timeline.json`, including any manual deletions;
it does not restore a backup. The destination job must not already exist.

## Review uncertain items

Open `subtitle-style.html` inside the audit folder. It links to a versioned report
with OCR IDs, text, crops, classification, and reasons. Before publishing a job,
all uncertain items must have an explicit decision.

Copy `decisions.example.json` from the reported `subtitle-style-*` folder to a new
filename. Keep its `signature` unchanged. Replace each `review` value with either
`subtitle` (include in dialogue) or `screen-text` (exclude from speech). You can
also add any other raw OCR ID to override its automatic classification.

Run the same import command again, adding:

```powershell
  --subtitle-decisions "D:\path\to\decisions.reviewed.json"
```

Unchanged OCR/source/filter code reuses the cached visual report. Changed input
requires a new report and decisions. Unresolved items stop publication; they are
not silently deleted or included in TTS. Remaining timing overlaps still stop
publication and need separate review.

`screen-text.json` preserves excluded original segments with bbox and timing for
later screen-text translation. These are ROI-local coordinates; the source ROI
offset is included. This file is an audit, not automatically a CapCut input.

After successful publication, review the new dialogue and run the ordinary
`export --captions-reviewed` workflow stage. Line IDs may change: export a new
translation request instead of reusing an older translation by line ID.
