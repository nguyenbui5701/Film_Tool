# AI Collaboration Rules v1.0
Status: PROPOSED; Owner approval required. Existing AGENTS.md / HANDOFF.md / Task/README.md apply. Conflict → STOP and Owner decision. All decisions/handoffs/evidence recorded in GitHub; chat is a convenience, not source of truth.

## Roles & scope
- Owner: requirements, priority, design approval, local acceptance, explicit PR request, final merge/release. Only Owner can authorize scope expansion or override gates.
- SA: read source; design/solutions, interfaces, risk/acceptance, task assignment, independent review. Writes primarily Design/, plus assigned Task/ specs and review follow-ups. No implementation changes or merge without distinct Owner authorization.
- AI Code 1 (Codex): integration lead, local checkout/setup, branch coordination, tests, deployment only agreed scope, PR after explicit Owner request. Owns integration branch.
- AI Code 2 (ChatGPT): narrow file/module/test generation on separate branch from pinned parent; read only relevant interfaces/tests + required rules; no claim of local validation. Returns commit, paths, tests/skips, limitations to Codex via Git. No editing same paths concurrently, integration/merge by Codex only.

## Git & design lifecycle
1. SA reads latest remote main, AGENTS.md, Design index, relevant docs/source and Owner request. Record exact base SHA; never assume previous head current.
2. SA documents options, selected approach, non-goals, acceptance, affected files and rollback in Design/. Commit/push each coherent document revision; docs-only commits may go to main if Owner permits and branch unchanged; otherwise design/<id> branch. No force push/reset, no overwrite of others' work. Do not change AGENTS.md or existing templates without approval.
3. Owner approves exact design commit and scope in GitHub. SA creates Task/TASK-<number>-<slug>.md using existing template, with approval link, design SHA, source SHA, read list, per-agent allowed files, interfaces, tests, acceptance and rollback. No task execution while proposed. Roadmap is not authorization.
4. Codex creates task/<id>-<slug>; ChatGPT subtask branches ai/<id>-<module> from coordinated commit. No direct source commits to main. Commit small coherent changes; Codex integrates exact commits, resolves conflicts, runs regression and local acceptance. Do not give both agents ownership of same file. If dependency/API changes, stop and coordinate SA design update.
5. Preserve existing workflow: smoke → Owner local acceptance → explicit Owner PR request → SA review → Owner merge. PR contains task link, design/base/head SHAs, changed files, tests/skips, output evidence, known risks, rollback. Do not create PR automatically.
6. SA checks remote PR base/head, scope, diff + relevant full source, test evidence, regression/compatibility, security/privacy, error paths, and no source/media/job mutations. Review pinned HEAD; re-review if head changes. Post review on PR (not only chat).
7. Owner merges; SA checks closure record. Git history + PR retain task details after deletion.

## Review workspace isolation
Canonical spelling: ReviewPR/ (user's Review PR refers to same directory). Local-only under Film_Tool workspace, or separate Owner-approved review root; never commit checkout/media. Prefer detached git worktree at exact PR head, e.g. from repo root (PowerShell; adapt number/SHA):
```powershell
git fetch origin refs/pull/123/head
git rev-parse FETCH_HEAD
# Compare with independently read PR head SHA before continuing.
git worktree add --detach "ReviewPR/PR-123" <verified-head-SHA>
git -C "ReviewPR/PR-123" status --short
```
First exclude /ReviewPR/ in local .git/info/exclude (not tracked); verify destination absent. Do not checkout/reset Codex working tree. For fork/changed HEAD verify PR ref and SHA again; use separate revision workspace if needed. No test writes outside isolated sandbox except authorized local tests. If SA only has GitHub connector and cannot create local checkout, review pinned remote files/diff and explicitly disclose limitation; Codex/Owner can run isolated local review commands. Never pretend checkout or deletion happened.

## Severity / disposition
| Severity | Meaning | Result |
|---|---|---|
| P0 | data loss, secrets, security, destructive action | REQUEST_CHANGES |
| P1 | incorrect result, broken gate, major regression, missing required acceptance | REQUEST_CHANGES |
| P2 | minor non-blocking defect with workaround | comment + risk |
| P3 | optional improvement | comment |
Missing mandatory evidence is HOLD / NOT VERIFIED, never PASS. If same-account GitHub prevents formal APPROVE/REQUEST_CHANGES, post top-level SA verdict and disclose restriction; Owner retains merge control.

After PR review posted successfully:
- P0/P1 or mandatory verification missing: keep SA-owned ReviewPR workspace; append findings to same Task file with ID, severity, file/line, expected/actual, fix scope, retest, reviewed SHA; commit. Do not close PR automatically.
- No blocker and mandatory gates satisfied: post APPROVE/SA_PASS with P2/P3 noted; remove only SA-created clean review worktree using git worktree remove (no --force; if dirty or untracked evidence, retain and report). Delete only the completed task spec through a separate SA commit after review, with Owner merge still pending if applicable; never delete shared Task README/TEMPLATE or another active task. Record task revision and review URL in deletion commit; coordinate if file is not on main or changed. No deletion if review post failed, head moved, acceptance unresolved or ownership uncertain. Never remove unrelated review folders. Git history preserves task. If workspace inaccessible, state cleanup outstanding.
- Re-review new HEAD using same criteria; no automatic merge or release.

## Efficiency and security
Read AGENTS.md, this file, approved task and linked relevant files first; avoid whole-repo token ingestion. Share exact path, interface, fixture and expected behavior; Codex runs actual integration rather than asking ChatGPT to fabricate tests. Use minimal diff, no gratuitous formatting/refactor. Never commit secrets, media, user job/cache, private paths/configs, CapCut native projects, models or logs with PII; repository is public. Never alter sibling Meme_Tool or existing model environments. No destructive Git command, silent fallback, approval bypass or invented evidence. Record blockers and decisions in PR/task.
