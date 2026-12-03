# Verification & Acceptance v1.0
Status: PROPOSED. Source baseline HANDOFF.md reports 466 tests: 465 passed, 1 optional real-video skip; SA has not rerun. It also reports CLI help pass; fresh install, GPU/TTS, browser, CapCut acceptance not performed for publication.

## Gates
| Gate | Evidence | Owner |
|---|---|---|
| G0 Design | approved exact design + task, scope and repro | Owner/SA |
| G1 Unit | focused test red before fix where feasible, green after; edge tests | AI Code 2 / Codex |
| G2 Regression | configure-session + smoke.ps1; command/exit code/count/skips | Codex |
| G3 Runtime | private representative clip, applicable GPU/TTS/browser/CapCut, visual/audio approval | Codex/Owner |
| G4 Review | exact PR SHA, no blockers, evidence and rollback | SA |
| G5 Merge | Owner approval and final head verification | Owner |

Mandatory gates task-specific; untouched modes get regression coverage. Heavy stages may be NOT APPLICABLE with explicit rationale approved in task, not silently skipped. NOT VERIFIED is not PASS.

## Local command baseline
```powershell
./configure-session.ps1 -MemeRoot ../Meme_Tool
./smoke.ps1
# If pixel deps are required, use configured control Python with Pillow/numpy/OpenCV as documented in HANDOFF.md:
# ./smoke.ps1 -Python <compatible-python-path>
```
smoke checks PIL/helper/ffmpeg/ffprobe, unittest discover test_*.py and CLI --help. No full model inference or CapCut install implied. Record Python/FFmpeg/helper commit, model settings, GPU, OS; do not upgrade to make tests pass without approval. Use browser scripts and exact guide commands when UI changed.

## Proposed private regression matrix
| Case | Check |
|---|---|
| Portrait/landscape/4:3/VFR | ROI bounds, geometry, timing, output canvas |
| Film/anime/AI film | multiline, fragments, subtitle overlap, style, pacing |
| Cooking/vlog/game/affiliate | moving/overlay text vs spoken subtitle, mixed language, non-dialogue |
| Vietsub-only | original audio, mask/text placement, no voice/separation |
| Dubbing/voice-only | cast/take, sync, background, mode behavior |
| Karaoke | aligned actual rendered WAV, no stale alignment |
| Failure/recovery | bad JSON, stale revision, missing helper, failed OCR, cancel, name collision, safe repeat |

Use owned/authorized local clips; keep fixture identifiers, durations, aspect ratio and sanitized metric summaries in Git only. Do not claim all genres covered until run.
Measure OCR against manually reviewed reference: missed/false rows, text errors (CER when reference exists), boundary error and region coverage; translation semantic adequacy, no missing/repeated rows; voice timing overflow, clarity and selected take; render duration/A-V sync, placement visual inspection; stage runtime/cost. Compare same inputs, modes and settings; thresholds defined per task with Owner after baseline. No invented numerical targets.

## Evidence contract
Task ID, baseline/implementation/design SHA, exact command, env, input fixture ID, expected/actual, exit, test counts, PASS/FAIL/NOT VERIFIED/N/A, skips/reasons, manual acceptance owner, output path/hash where safe, rollback. Distinguish author reports vs independent review. Redact secrets and private paths/media. Any source/output mismatch or mandatory test failure blocks release. Rollback code by safe revert/new branch, artifacts by prior retained versions; never destructively reset or delete original media.
