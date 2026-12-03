# OCR lower-row padding guard

This FilmDubLab-only guard applies to `confirmed-lane` OCR runs. It does not
change the selected lane, source video, meme OCR, translations or TTS.

## Test with the UI

1. Restart the Film UI server after updating Python files.
2. Open the test_film3 config. Keep lane_001 and its Chinese-row confirmation.
3. Run OCR into a new audit using the normal OCR button. Reimporting an old
   audit cannot change the pixels that Paddle already recognized.
4. Inspect the new review, especially the opening subtitle and portions where
   the lower subtitle used to enter the crop. Keep uncertain items for review.

The crop dimensions and coordinates remain fixed. The green ROI rectangle may
therefore remain wide. A generated FFmpeg filter masks only lower padding during
supported time windows. `temporal-roi.json` in the new OCR audit lists observations,
windows and conflicting boundaries; `temporal-roi-filter.txt` is the applied
filter. The source video is never masked or overwritten.

Evidence is taken from simultaneous full-frame detections, including Latin text
ignored by Chinese lane discovery. Short intervals between stable neighboring
samples can share a boundary. Missing samples, large shifts and long gaps are
not extrapolated. Conflicting observed boundaries require review. Uncovered
frames retain the original crop, so this is not a guarantee that every lower-row
subtitle is removed. Sparse lane samples limit coverage; inspect real output
before relying on this guard for a new video.

Manual ROIs differing from the confirmed lane ROI retain their existing behavior.
Old reports without full-frame detections retain the previous lane validation.

## Focused tests

```powershell
cd D:\Vibecode\FilmDubLab
.\.venvs\capcut\Scripts\python.exe -B -m unittest test_film_temporal_roi test_film_confirmed_lane test_film_temporal_lane
```
