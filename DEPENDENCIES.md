# Cross-Repository Baseline

Film_Tool was smoke-tested against:

- Repository: https://github.com/nguyenbui5701/Meme_Tool
- Commit: `ad593d9707af36c9116ae09ea833dc3559607377`
- Helper directory: `tools/local-paddleocr-server`

Use this revision to reproduce the initial publication. Upgrading the sibling
checkout later requires re-running Film_Tool smoke tests. configure-session.ps1
sets the helper and Paddle paths; it does not checkout or modify Meme_Tool.

No helper/model code is vendored in Film_Tool. Keep the source directory read-only
from film tasks and implement shared changes as explicit coordinated tasks.
