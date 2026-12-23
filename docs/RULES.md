# Suite & Container Repository Rules

## General Repository Rules
1. **`~/DEV` Is Constant:** Do not move or delete `~/DEV`.
2. **Local Repo Storage:** All local repositories live under `~/DEV/github-repos/<repo>`.
3. **Project Notes:** Keep all project notes organized under `~/DEV/project-notes/<app>/` (separating active tasks from future/sit-on ideas).
4. **File Backups:** Save all `.bak` file snapshots under `~/BAK/<app>/`.

## Container & Application Rules
1. **Default Install Path:** `~/containers/<program>`
2. **Default Backup Path:** `~/backups/<program>`
3. **Prompted Install Script:** Use a simple, prompted `<program>-install.sh` script whenever possible.
4. **Inclusive & Non-Techy UX:** Keep all prompts, labels, and layouts simple, warm, and accessible—especially for children and users with special needs—without sounding "techy."
5. **Cross-Promote Companion Repos:** Link complementing repos in each project's `README.md` when designed to work together.
6. **Lifecycle Utilities:** Provide easy `--install`, `--upgrade`, `--backup`, and `--uninstall` commands in every installer.
7. **Polite User Feedback:** Always politely invite user feedback with an easy link or pre-filled form (`deadlinkuser@proton.me` in a new tab + GitHub Issues).
8. **New Project Staging:** All new projects start in `~/Projects/<app>` and move to `~/DEV/github-repos/<app>` upon GitHub upload.
9. **Always Include Release Tags:** Tag every release cleanly (e.g., `v0.1.0`).
10. **Plain-English Description:** Always include an easily understood repository description.
11. **Docker Desktop Clean Stop:** All containers must handle `SIGTERM` and stop cleanly inside Docker Desktop.
12. **First-String GUI Beta Tester:** All GUI changes go to **Chris** as first-string beta tester.
13. **Single-Line Pre-Built Image Pull (No Git Required):** Host all apps as pre-built container images (`ghcr.io/deadlinkuser/<app>:latest`) with a single-line `curl | bash` installer so end users never need to install `git` or clone a repo.
14. **Plain-English Hover Tooltips Everywhere:** Add simple, everyday `title="..."` hover descriptions across all buttons and controls to keep interfaces clutter-free while giving users instant help.
