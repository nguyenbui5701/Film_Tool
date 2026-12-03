# Manual repair of split captions

Generate/timing and render print possible OCR split warnings and write
`caption-fragments.json`. The same candidates are embedded in timing reports.
Warnings do NOT prove continuous speech: watch the original video before merging.
Detection currently covers adjacent identical source text, similar geometry,
a gap up to 0.35 seconds, and at least one exposure under 0.4 seconds.
Variants and longer gaps may still need targeted OCR recheck.

## Scan without generating or rendering

```powershell
cd D:\Vibecode\FilmDubLab
.\run_caption_fragments.cmd scan --job f02_ocr
```

## Preview a manual merge

```powershell
.\run_caption_fragments.cmd preview --job f02_ocr `
  --line line_036 --line line_037 --max-tempo 2
```

The command prints a new `caption-merge-TIMESTAMP/merge.html` and `merge.json`.
Preview does not modify dialogue, takes, approvals or source media. It retains
the earliest member ID and defaults to the union of the existing intervals.
This is not a claim that the OCR interval captures the full subtitle exposure.
Check the source near 334.3-335 seconds for this example.

After visually checking the subtitle, optional `--start SECONDS --end SECONDS`
sets the absolute interval explicitly. End is exclusive. The interval must stay
within the video and cannot overlap other spoken lines. If Vietnamese wording
differs between members, `--spoken-vi "reviewed sentence"` is required. Different
source texts must be reviewed first. If the source image clearly confirms an
OCR typo and one continuous caption, back up dialogue.json, correct only the
wrong `original`, preserve `ocr_raw_texts`, and record the evidence in
`review_note`. Then create a NEW preview; earlier patches are stale. Do not
make different utterances identical merely to pass validation. If uncertain,
use the existing OCR recheck/repair workflow. Different speakers are not merged.

## Apply only after review

```powershell
.\run_caption_fragments.cmd apply --job f02_ocr `
  --patch "D:\path\printed\caption-merge-TIMESTAMP\merge.json" `
  --reviewed --max-tempo 2
.\run.cmd approve-audition --job f02_ocr
.\run.cmd generate --job f02_ocr --for-review --max-tempo 2
```

Apply refuses a stale patch, creates an `ocr-repair-backup-TIMESTAMP` directory,
and preserves all original WAVs. It reuses take 1 only when the voice, wording,
direction and WAV hash match. Unchanged line IDs are not renumbered. Script and
take approvals are cleared; `generate` refreshes selections and produces only
missing/changed takes. Final listening and timing are not automatically approved.

Do not edit diagnostic reports to change timing: the live file is dialogue.json,
and the reviewed merge command updates it safely. Old translation imports and
renders are not rewritten. If a CapCut package/project already exists, create
a fresh render/package/project after the merge; do not reuse stale outputs.
