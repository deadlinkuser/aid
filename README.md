# AID — All Inclusive Dashboard

A self-hosted, rootless-container home server hub designed for clarity, keyboard & voice navigation, and low-vision / motor-impairment comfort.

## Key Features
- **One Home Screen for Everything:** Launch, start, stop, and update **Jellyfin**, **ABR**, **AVE**, and **AVF** from one clean dashboard—stopped apps wake up automatically when clicked.
- **Built-In Jellyfin Management Drawer:** Create cold database backups, restore archives, pull image updates, and view recent logs without opening a terminal.
- **Accessibility First:** Unified slide-out `☰ Menu` drawer, `A-` / `A+` text-size scaling, wide scrollbar toggle, colorblind-safe status badges, confirmation prompts on destructive actions, and 4 languages (`EN`, `DE`, `FR`, `ES`).
- **Live Ops Summary & Quiet Mode:** Toggle live processor, memory, and drive usage or throttle background transcodes during video calls and movie nights.
- **Quick Folders & Outside Apps:** One-click copyable folder paths (`~/containers/ave/watch`, `~/backups/jellyfin`, etc.) plus custom bookmarks or containers.

## Quick Start
Run as your standard user (do **not** use `sudo`):

```bash
curl -fsSL https://raw.githubusercontent.com/deadlinkuser/aid/main/aid-install.sh -o ~/aid-install.sh
bash ~/aid-install.sh
```

Then open **http://127.0.0.1:8480** in your browser.

### Everyday Lifecycle Commands
```bash
~/aid-install.sh --upgrade     # Backs up data/, pulls latest image, and restarts AID
~/aid-install.sh --backup      # Saves a lightweight backup archive to ~/backups/aid/
~/aid-install.sh --uninstall   # Removes container/service while keeping ~/containers/aid safe
```

## Companion Projects

* **[easy-jellyfin-setup](https://https://github.comdeadlinkuser/easy-jellyfin-setup):** Rootless container installer and backup utility for Jellyfin Media Server.
* **[ABR — Automatic Batch Renamer](https://https://github.comdeadlinkuser/abr):** Batch-rename Jellyfin and Plex media libraries with reusable saved rules and live previews.
* **[AVE — Automatic Video Encoder](https://https://github.comdeadlinkuser/ave):** Predictable watch-to-output video transcoding queue with optional VAAPI hardware acceleration.
* **[AVF — Automatic Video Finder](https://https://github.comdeadlinkuser/avf):** Read-only media scanner that finds oversized or legacy-codec folders and queues them into AVE.

## Accessibility & Ease-of-Use

* **Designed for Physical & Cognitive Comfort:** Built for low vision, motor impairments/tremors, color blindness, keyboard navigation, and Speech-to-Text voice control.
* **Unified Suite Interface:** Features a single slide-out `☰ Menu` drawer, `44px+` tap targets, confirmation prompts on destructive actions, wide scrollbars, and zero horizontal scrolling.

## Feedback & Support

* **GitHub Issues:** https://github.com/deadlinkuser/aid/issues
* **No GitHub Account?** Email **`deadlinkuser [at] proton [dot] me`** (or click **Email Feedback** inside the Web UI).

---

## Credits & Contributors
* **Vi** — Systems & Suite Integration (cross-app workflow integration, repository coordination, and release testing)
* **adman99** — Lead UX Testing & Feature Design (workflow feedback and real-world release testing)
