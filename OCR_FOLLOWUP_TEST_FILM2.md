# test_film2: OCR follow-up

Status: recognition review and dark-on-light recovery implemented in the
confirmed-lane classifier. Korean ASR coverage remains pending.
No job/audit edits or approvals.

## Korean caption accepted as Chinese

- Audit: jobs/test_film2_source/ocr-run-2l100q_j
- Report: subtitle-style-be1b36828e3ee482/report.json
- Job: test_film2_ocr_v1, line_003, source ocr_003.
- Frames 115-117, 24 FPS, approximately 4.79-4.92 seconds.
- Full-frame evidence: ocr_003-116-full.jpg. The OCR box encloses Korean;
  the Chinese name is above it. Paddle outputs mixed Latin/Han text (PY plus
  one Han character) with medium confidence.
- The classifier accepts centered, white-outline text in the confirmed lane
  without requiring high recognition confidence or checking suspicious script
  mixtures. A confirmed lane is spatial evidence, not a language guarantee.
- Implemented: subtitle-like candidates with medium/low confidence, explicit
  Korean/Japanese script, or brief mixed Latin/Han wording require review.
  They cannot bypass review through spatial grouping or style recovery.
  This does not identify every hallucinated Han glyph or automatically delete
  Chinese captions containing legitimate Latin names.
- For this job, the user can mark line_003 as other-subtitle / excluded.
  Do not replace it with a guessed Chinese name or silently extend its bbox.

## Korean ASR reference coverage

- User permits deferring these warnings for the current manual trial, not
  disabling them globally or treating this note as listening approval.
- ASR language is already ko, model medium; 14 ASR segments were produced.
- The current caption warning pass finds 7 warnings across 25 OCR dialogue rows.
- Example: first ASR segment spans 1.28-13.56 seconds, but its word timestamps
  end at 3.54 seconds and resume at 12.40 seconds. The warning pass uses word
  spans when all word records are structurally valid; it therefore sees a gap
  even though the enclosing ASR segment spans that interval.
- A complete ASR run does not prove every spoken word was transcribed.
  Different spoken/subtitle languages alone do not invalidate timestamp matching.
- Separate follow-up: examine original audio, VAD and word timestamp coverage;
  distinguish missing reference from confirmed silence. Do not use Korean words
  to replace Chinese subtitles, and do not blindly fill every enclosing segment
  gap because it may contain real pauses.

## Bright-background appearance fix

- ocr_005 is real Chinese text on a bright background but measured dark-on-light.
- The user manually selected subtitle. Recovery now also handles dark-on-light
  with at least two valid bright samples and a direct, high-confidence outlined
  neighbor of identical wording, matching geometry and at most two missing frames.
- In-memory checks on the existing report recover ocr_005 using ocr_004/006;
  ocr_003 becomes review. No source wording or timing is changed.
- Existing decisions and the current job are preserved. Reanalysis creates a
  new report signature; old decisions must not be copied into that signature.
