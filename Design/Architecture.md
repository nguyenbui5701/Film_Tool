# Architecture — Film_Tool v1.0
Status: PROPOSED; AS-IS dựa trên cây source, tài liệu và module/interface đã đọc tại baseline; chưa chạy runtime.

## Context
Local Windows workspace → Python CLI + browser UI loopback → isolated workers/FFmpeg + read-only Meme_Tool OCR/CapCut helpers → local jobs/media/CapCut. ChatGPT trao đổi bằng request/prompt/response JSON (hoặc review bundle) do người dùng chủ động chuyển; không API upload tự động.

```mermaid
flowchart TD
 A[Video + config] --> B[Prepare / confirm lane]
 B --> C[OCR audit / style decisions]
 C --> D[Review / repair / optional ASR or AI review]
 D --> E[Dialogue revision]
 E --> F[Export / manual translate / import]
 F --> G[Reviewed Vietnamese]
 G --> H[Vietsub only]
 G --> I[TTS / pacing / background review]
 I --> J[Render / optional karaoke]
 H --> K[Package / CapCut]
 J --> K
```

Sơ đồ logic, không thay thế các nhánh voice-only, input JSON trực tiếp hoặc các CLI hiện hữu.

## Module map / ownership boundaries
| Boundary | Source và entry points | Responsibility |
|---|---|---|
| UI | film_ui.py, film_ui_assets/index.html, app.js, app.css, ai-review.js; film_ui_edits.py, film_ui_ai_review.py, film_ui_tasks.py | HTTP localhost, config, review/edit, single task, process tree, state |
| Orchestration | film_workflow.py (Workflow.execute, require_review), voice_pipeline.py, voice_batch.py, run_*.cmd | Stage sequencing, gates, process invocation |
| OCR & geometry | film_ocr.py, film_subtitle_lanes.py, film_confirmed_lane.py, film_caption_regions.py, film_caption_geometry.py, film_temporal_roi.py, film_subtitle_style.py, film_auto_subtitle_rect.py | Lane, ROI, classification, evidence and source mapping |
| Repair/review | film_ocr_recheck.py, film_ocr_repairs.py, film_caption_cleanup.py, film_caption_fragments.py, film_caption_groups.py, film_caption_witness.py, film_hybrid_review.py, film_screen_text.py | Proposals, audit correction, fragments, ASR references |
| AI review | film_ai_review.py, film_ai_review_bundles.py, film_ai_review_gate.py, film_ai_review_images.py, film_ai_review_selection.py | Bundle identity, decision review, new job, final revision |
| Translation | film_translation.py (request_payload/imported_dialogue), film_chatgpt_input.py, Prompt_*.txt, PROMPT_*.txt | Export/import validation and text contract |
| Core/audio | filmdub.py, worker.py, prepare_voice.py, film_pacing.py, voice_quality.py, voice_failure_report.py | Job validation, voice, take/cache, FFmpeg, separation, timing, render |
| Export | export_subtitles.py, prepare_capcut_film.py, build_film_capcut_project.py, build_film_voice_project.py, film_capcut_look.py, film_capcut_karaoke.py, film_karaoke_align.py | Subtitle/audio package, native templates, geometry and alignment |
| Setup | setup.ps1, configure-session.ps1, requirements/, smoke.ps1 | Isolated deps, session paths and regression |

## Data contracts / invariants
- Source identity, confirmed lane/ROI, raw OCR and candidate revision bind audit and edits; source/media raw immutable.
- dialogue.json is a job artifact; stable row IDs, start/end in seconds, original text, approved translation, subtitle and spoken intent. Read current validators before changing exact field schema.
- Translation request/response bind source, IDs, text and revision. Never transfer approval across another audit.
- TTS cache keys must include actual synthesis inputs/voice/engine/take as implemented; edits invalidate affected approvals and downstream artifacts. Verify exact dependency in the task.
- Review audio/background, timing and AI final gates before render when applicable; karaoke tied to actual WAV; package/project names unique.
- filmdub.atomic_json, digest, file_hash, validate_dialogue, safe_id and script_signature are existing primitives; reuse rather than duplicate; maintain legacy behavior.
- UI and CLI share workflow/core; no second implementation of validation in UI. Server validates even if client disables actions.

## Deployment / boundaries
Python 3.10, FFmpeg/ffprobe, isolated control/capcut/vieneu/zerotts/asr/demucs/alignment as needed; canonical GPU OCR is external read-only Meme_Tool with session config. Local CapCut template/look and model weights not versioned. UI uses stdlib HTTP server, assets without production Node dependency. See INSTALL.md for actual prerequisites.

## Target direction (not approved implementation)
Preserve boundaries; fix at the responsible module, extract a helper only when needed and testable; prefer pure functions + narrow adapter integration, revision-based invalidation, observable failure and idempotent retry of safe stages. No speculative package restructuring, microservices, dependency swaps or parallel runtime changes. Inspect actual callers, schema and tests at pinned task SHA before specifying signatures. Record per-task ADR for contract changes and migration/rollback.
