# Upgrade Roadmap v1.0
Status: PROPOSED / NOT AUTHORIZED FOR IMPLEMENTATION.
Source references: UPGRADE_PLAN.md, HANDOFF.md, FILM_UI_HUONG_DAN.md. This is a triage framework, not a list of reproduced defects.

| Priority | Workstream | Trigger |
|---|---|---|
| P0 | Preserve working baseline and backups | Before any code change; pin source/helper and evidence |
| P1 | Owner-reported small bugs | Reproduce exact symptom, then scoped fix and regression |
| P1 | OCR lane / timing / fragmentation / mixed-language / geometry | Only when private clip shows issue; reuse raw audit |
| P1 | Translation / approval / stale artifact consistency | Verified incorrect behavior or mandatory gate gap |
| P1 | Voice clarity / pacing / karaoke / background | Reviewed WAV or timing evidence |
| P2 | UI usability / diagnostics / recovery | Owner pain point; no broad redesign |
| P2 | Fresh clone reproducibility / performance | Baseline evidence and approved task |
| P3 | New workflow/features | After stability and explicit scope approval |

## Intake (Owner provides one bug or feature at a time)
Mode, job/clip identifier (private), timecode, action, expected vs actual, screenshot/log sanitized, reproducibility, priority. SA checks whether known limitation or defect, identifies responsible layer, proposes smallest safe design and alternatives, tests, rollback. Owner approves exact design then SA issues TASK-001 or next unused ID; existing Task template stays intact.

## Initial state
No specific defect supplied yet. No active task authorized. Do not start algorithm upgrade, UI redesign, model migration or new workflow based solely on this roadmap. Baseline source review is partial; historical test report not independent verification. Next: Owner review Design v1.0 and report first issue; SA writes targeted design and task.
