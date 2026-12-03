# Publication Baseline - 2026-12-03

Clean source snapshot of FilmDubLab, published to nguyenbui5701/Film_Tool.
Includes CLIs, local review UI/assets, prompts, component requirements, tests,
batch tools and historical workflow documentation. Historical examples are not
current machine settings; start with README.md and INSTALL.md.

No media, jobs, models, caches, venvs, review decisions, personal batches or native
CapCut template projects are published. No new license grant for third-party
models/presets/assets is implied. Lucide license remains with the UI icons.

## Packaging Changes (No Voice/OCR Model Upgrade)

- Session configuration links to read-only Meme_Tool helpers, not private paths.
- Generic example configs replace personal runtime configs in the publication.
- Workflow tests read the committed example, not the user's film_workflow.json.
- Probe tolerates old reports without evidence; its test reflects the existing
  expanded diagnostic crop. No automatic acceptance of uncertain regions added.
- setup accepts a Python executable on PATH, includes alignment in all, and
  handles Windows native argument quoting. Each component remains isolated.
- Personal one-off CMDs are excluded; generic launchers and historical docs remain.

## Verification

- 466 tests run using Python 3.10 with configured Meme helpers and pixel libraries:
  465 passed, 1 optional real-source video smoke skipped (FILMDUB_TEST_SOURCE unset).
- Film CLI --help smoke passed. The CapCut-only environment also passed, with
  7 skips where pixel libraries/real video were unavailable.
- Common credential/private-key pattern scan found no matches.
- No fresh model install, heavy OCR/TTS, browser acceptance or CapCut project
  installation was run for this migration. Existing personal files are unchanged.

To include pixel tests in a clean installation, run smoke.ps1 with the Python from
Meme_Tool's control environment after configure-session.ps1; that environment has
Pillow, numpy and OpenCV. Normal Film runtime environments remain independent.

## Known Limits and Acceptance

- Auto/per-caption regions are evidence-based and can still need review for
  dynamic/curved text, mixed languages, low contrast or conflicting OCR geometry.
- Template/preset placement is not source OCR placement. Never switch modes to
  conceal a failed region audit. Verify mask/text mapping for source aspect ratio.
- A high tempo ceiling may reduce clarity. Keep job-selected cast and review WAVs.
- Keep source JSON/timing/translation revisions and karaoke alignment tied to the
  actual audio. Do not reuse stale approvals or old alignment after editing.
- CapCut templates/look projects are local prerequisites, not included fixtures.

Next: user acceptance, then a specific Task/ spec. No pull request until the user
asks. AI SA review should receive scope, implementation, tests, risks and rollback.
