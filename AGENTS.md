# Development Rules: Film_Tool

## Task Workflow

1. Read AGENTS.md, HANDOFF.md and the user's specification under `Task/` first.
   If the task is missing or conflicting, ask; do not start roadmap work yourself.
2. Analyze the spec/design and code. Work on `task/<id>-<short-name>`.
3. Implement narrowly, add regression tests and update user-facing documentation.
4. Run `./smoke.ps1` before delivery/deployment; fix bugs and report test skips.
5. Deploy only the agreed scope. Notify the user of changes, commands, results,
   remaining risks and rollback; let the user test first.
6. Create a PR ONLY on explicit user request. Include task/spec, design decisions,
   compatibility, tests, acceptance and rollback notes for AI SA review.
   Source publication is NOT successful GPU/CapCut acceptance.

## Boundaries

- Independent film lab. Do not edit/install into Meme_Tool, Project1 or their
  environments. External CapCut/Paddle helpers are read-only dependencies.
- Source media, existing jobs/renders/projects and original audio are protected.
  Use new names/revisions; retain provenance, backups, approvals and cache keys.
- No actor cloning, lip-sync or silent source-audio fallback. Keep human review
  for uncertain language, timing, speaker, geometry, takes and separated background.
- Preserve job cast. Recent local preference is Ngoc Huyen; older pilots may use
  Truc Ly. Never silently switch voices, rewrite text or raise tempo defaults.
- Model environments remain isolated; no global pip, CUDA or driver upgrades.
- Never commit credentials, models, media, jobs or private config/CapCut data.
- Preserve user/Copilot edits. No force push or destructive reset.
- Preserve legacy flags and vietsub/voice/karaoke contracts unless task-approved.

## Tests

Run `./configure-session.ps1 -MemeRoot <clone>` before smoke. Include helper tests;
do not silently skip them due to missing sibling code. Heavy GPU/TTS/browser/
CapCut acceptance can be delegated with exact commands and a checklist. Never
claim those tests ran when they did not.
