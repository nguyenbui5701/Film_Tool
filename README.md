# Film_Tool

Independent Windows-first film dubbing/vietsub pipeline. This repository contains
Python CLIs, the localhost review UI, prompts, tests and install manifests.

## Supported Workflows

- **Vietsub only:** approved Chinese/Vietnamese JSON + original video -> per-caption
  placement/mask -> CapCut. Keeps original audio; no TTS, separation or karaoke.
- **Dubbing:** reviewed text -> chosen local voice -> pacing -> reviewed background
  -> render -> optional WAV-aligned karaoke -> CapCut.
- **OCR/UI:** discover Chinese subtitle lane -> Paddle audit -> review/repair ->
  manual ChatGPT translation -> voice/vietsub. ASR is optional reference, not a
  substitute for confirmed Chinese captions in a different spoken language.

No automatic upload to ChatGPT. No actor cloning or lip-sync. Never silently
treat a generated voice, mask, timing or separated background as approved.

## Start Here

1. [INSTALL.md](INSTALL.md): Python 3.10, FFmpeg, isolated model environments,
   Meme_Tool helpers and local CapCut templates.
2. [VOICE_BATCH.md](VOICE_BATCH.md) / [VOICE_PIPELINE.md](VOICE_PIPELINE.md):
   current CLI flow.
3. [FILM_UI_HUONG_DAN.md](FILM_UI_HUONG_DAN.md): local review UI.
4. [PIPELINE_FILM_HUONG_DAN.md](PIPELINE_FILM_HUONG_DAN.md): review/repair steps.
5. [HANDOFF.md](HANDOFF.md): published baseline, limitations and test scope.

After setup and session configuration, put matching clip01.mp4 and clip01.json
in media/ (ignored by Git). The JSON must use the importer schema documented in
[CHATGPT_INPUT_WORKFLOW.md](CHATGPT_INPUT_WORKFLOW.md), not an arbitrary SRT/JSON.

```powershell
./run_voice_pipeline.cmd prepare --job clip01 --vietsub --source-dir ./media
./run_voice_pipeline.cmd finish --job clip01 --vietsub --subtitle-rect auto-per-caption --project-name clip01-vietsub
```

Close CapCut before installing projects. Auto-per-caption requires the separate
Paddle GPU environment; it does not guarantee correct regions without visual
review. Omitting it uses configured template/preset placement, NOT automatic OCR.

For batch, copy voice_batch.example.json to voice_batch.json, set media/jobs and
subtitle mode, then run ./run_voice_batch.cmd all. Existing successful projects
are not overwritten. Do not commit your actual batch config.

For the UI, copy film_workflow.auto.example.json to film_workflow.json, configure
your video/template/look, then run ./run_film_ui.cmd from the configured shell.
Confirm the Chinese lane before OCR. No lane confirmation from another video is
included or reused.

Voice choice is job-specific. Recent users selected local VieNeu Ngoc Huyen;
older pilot defaults may still use Truc Ly. Audition, cast and approve explicitly.
The clear pacing profile defaults to 1.6x; increasing the ceiling can harm clarity.
See [VOICE_QUALITY.md](VOICE_QUALITY.md) and [PACING_HUONG_DAN.md](PACING_HUONG_DAN.md).

## Development

Read [AGENTS.md](AGENTS.md), [Task/README.md](Task/README.md) and
[UPGRADE_PLAN.md](UPGRADE_PLAN.md). Run ./smoke.ps1 before delivery. The user tests
the result; create a PR for AI SA review only when explicitly requested.

The original pilot README is retained in [PILOT_HISTORY.md](PILOT_HISTORY.md).
Older documents contain machine-specific example paths and historical decisions;
INSTALL.md is the fresh-clone installation entry point. No media, job JSON,
models, venvs, personal CapCut templates or user batches are included.
