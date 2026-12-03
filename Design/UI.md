# UI Design — Film_Tool v1.0
Status: PROPOSED; current layout from film_ui_assets/index.html and FILM_UI_HUONG_DAN.md; browser not run by SA.

## AS-IS
Local browser at 127.0.0.1:8790 (or server-selected port). Header: config selection, open, video new, refresh. Five tabs, task footer with stop/log/history. No LAN or automatic external upload.
| Tab | Existing controls/workflow | Guardrail |
|---|---|---|
| 1 Cấu hình | video/job, ROI, lane, tempo, template, output, save | Validate paths/config; preserve values; do not overwrite another job |
| 2 OCR | Prepare, lane report, confirm Chinese lane, OCR, ASR, audit import, style classification, AI review export/import/new job | Require lane decision; retain audit and provenance; show review required separately from failure |
| 3 Dịch / Câu thoại | export request/prompt, import JSON, search/filter warnings, preview, edit, merge, recheck | Stable ID, validated timing/revision; no silent merge/translation; audit edits must be imported |
| 4 Âm thanh | synthesize, timing, hybrid, listen to takes/background, reports, approve background | Explicit approval, preserve cast; no false ready if audio stale |
| 5 Render / CapCut | AI final gate where needed, render, rebuild, package, project, output names, preview/issues | Gate server-side; no overwrite; output mode clear |

Existing guide notes no manual insertion of a wholly missing caption in current UI; this is a documented limitation, not a confirmed Owner bug. Voice defaults differ across historical guides/jobs: display actual job selection rather than hardcoding a preference.

## Target UX rules
Maintain Vietnamese labels, existing order and shortcuts unless Owner approves redesign. Each action shows stage/job/revision, state, result, next safe action; proposed common semantics:
- NOT READY (missing prerequisite), READY, RUNNING, REVIEW REQUIRED, FAILED, STOPPED, DONE, STALE (changed upstream). These are design semantics, not claims of existing enum/API values.
- One processing task per workspace; refresh does not cancel; Stop controls only owned process tree. Prevent repeated click/reentrant mutation; do not imply cancellation rolled back everything.
- Clearly separate warnings from blockers and approvals from successful computation. Backend always enforces gates even with direct HTTP calls.
- Inline errors include row ID/timecode where available and safe recovery. Keep raw audit/video, show old/current revision; never silently skip bad rows.
- Keep UI responsive on long jobs and avoid loading entire videos into DOM memory; use existing seek/preview path. Respect keyboard focus, labels, text legibility and contrast.
- No wholesale UI rewrite. Add controls only with task-approved data flow, state table, endpoint validation, screenshots/browser tests and backward compatibility.

## Acceptance
Verify normal path, incorrect lane, stale response, edit/merge/invalid timing, busy/stop/refresh, voice approval and render gate, output name collision. Check vietsub-only and dubbing separately. Browser checks: check_film_ui_browser.* and check_film_ai_review_ui.*; exact commands from FILM_UI_HUONG_DAN.md / FILM_AI_REVIEW_HUONG_DAN.md. Local visual acceptance is Owner/Codex responsibility; no screenshot fabricated.
