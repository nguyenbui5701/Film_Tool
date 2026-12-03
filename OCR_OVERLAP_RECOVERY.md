# Recover a completed film OCR run

The film adapter now has an opt-in `--caption-layout centered` mode. The
existing default (`legacy`) and the external meme/Paddle pipeline are unchanged.

For the completed f01 run, use PowerShell:

```powershell
cd D:\Vibecode\FilmDubLab
.\recover_f01_ocr.cmd
```

This imports `jobs/f01_source/ocr-run-9f7no50h/paddle.timeline.json`, without
running Paddle or encoding another crop. It creates `f01_ocr` only if that job
does not exist. It keeps the source, raw OCR, and crop video. Generated
`dialogue.candidates.json` and `ocr-review.json` in the audit are refreshed.

Centered layout uses repeated reliable full captions to establish geometry.
It joins synchronized parts, suppresses contained duplicate detections, and
audits likely background lettering separately. It does not simply remove all
overlaps. Ambiguous concurrent turns still block publication. Brief conflicting
reads are kept in `source_review`; original texts and IDs remain traceable.
No source-text correction is inferred from a translation model.

Review these fields before exporting a NEW translation request:

- `excluded_from_dialogue`: excluded signs, packaging, duplicate detections.
- `crop_boundary_candidates`: raw text boxes touching the vertical crop edge.
- `source_review`: questionable wording, clipping or very short exposures.
- `rejected`: the existing kana/no-Han filter; mixed Chinese/stylized kana
  such as the Japanese character U+306E still require manual review.
- `overlapping_lines`: must be empty to publish; this alone does not prove
  transcript accuracy or complete speech coverage.

## f01 limitations

The saved ROI `[0,938,1920,122]` clips the top of some later captions. Source
images around 1226 seconds demonstrate missing glyph strokes. The sampled
lane report also contains a higher subtitle band. A larger, reviewed ROI is
needed to recover those words from the original video. Do not change the ROI
when importing this saved crop: its coordinate mapping must remain unchanged.

Future `prepare` lane proposals now unite slightly shifted, similarly sized,
centered bands when the sampled frames never show both together. Bands seen
simultaneously remain separate. This only updates proposals on a new prepare;
the saved f01 ROI/report/config is not silently replaced. Review the union
across the whole film before choosing it.

The derived results in `ocr-run-9f7no50h/overlap-audit/cleaned.*.json` are for
inspection only, not translation inputs. Review the short turn around 583.85s
and the conflicting single glyph around 1005s against the original picture.
The importer intentionally preserves uncertain readings rather than guessing.

For FUTURE centered-caption videos, add `"caption_layout": "centered"` to
the workflow config. Review the chosen ROI across the whole video first;
centered layout does not automatically widen a crop. For bilingual or changing
layout videos, keep `legacy` until the correct subtitle region is reviewed.

Use the normal export stage only after reviewing the newly published dialogue.
Do not reuse old translations or TTS by line ID: merging renumbers the lines.
