# 📺 YouTube Downloader (Terminal Edition)

A terminal-based YouTube downloader built with **Pure Python**, featuring a full-screen **Monolith v2** terminal interface (`textual`) as well as a classic scrolling mode (`rich`).

![Terminal Interface](https://img.shields.io/badge/UI-Monolith_v2_TUI-F5A524?style=flat-square)
![Pure Python](https://img.shields.io/badge/Python-3.9+-yellow?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)

---

## ✨ Key Features

*   **🖥️ Three Interface Modes**: Choose **Classic (Rich)** (default), **Monolith TUI (`textual`)**, or **Monolith Web UI** (local browser workbench with live UI scaling `0.75×–2.0×`, Expert telemetry mode, searchable history table, and playlist range controls) in **Settings → Interface Mode** — `youtube` launches whichever mode you selected in Settings, or override per session with `--classic`, `--tui`, or `--web`.
*   **⚡ Dynamic Quality Selection**: Fetches available resolutions (4K, 2K, 1080p, etc.) with **actual bitrates** displayed in the menu.
*   **🌍 Multilingual Support**: Localized in **English** and **Russian**.
*   **📦 Self-Managed or Pip-Installable**: Automatically checks for required libraries (`yt-dlp`, `rich`, `textual`, `static-ffmpeg`, `mutagen`) or installs cleanly via `pip` / `pipx`.
*   **🔄 Automatic Startup Updates**: Checks both the app (GitHub) and Python modules (PyPI) at startup (can be toggled in Settings or skipped with `--no-update-check`).
*   **💻 System Integration**: Install globally as the `youtube` command from any terminal window.
*   **🎧 Pro Audio Mode**: Extract audio in **MP3, M4A, FLAC, or WAV** with automatic metadata and thumbnail tagging.
*   **📂 Playlist & Bulk Support**: Download entire playlists or batches of URLs from a `.txt` file.
*   **📜 History Tracking**: View and manage your recent downloads.

---

## 🚀 Quick Start & Installation

### Option 1: Package Install (`pip` / `pipx` — Recommended)

```bash
git clone https://github.com/kilowattsound/ytdownloader.git
cd ytdownloader
pip install .
# Or isolated with pipx:
pipx install .
```

### Option 2: Installer Script (macOS / Linux)

> **Security Tip:** Inspect `install.sh` before piping it directly to `bash`.

```bash
curl -fsSL https://raw.githubusercontent.com/kilowattsound/ytdownloader/main/install.sh -o install.sh
less install.sh
bash install.sh
```

Or run from a local clone:

```bash
git clone https://github.com/kilowattsound/ytdownloader.git
cd ytdownloader
chmod +x install.sh
./install.sh
```

Once installed, launch from anywhere:

```bash
youtube
youtube --tui
youtube --web
youtube --web --port 9000 --no-browser --scale 1.25
youtube --classic
youtube --version
youtube --no-update-check
```

### Interface Modes
-   By default, `youtube` starts whichever mode you saved under **Settings → Interface Mode** (**Classic (Rich)** on first run).
-   Switch anytime between **Classic (Rich)**, **Monolith TUI (Textual)**, and **Monolith Web UI (Browser)** in **Settings → Interface Mode**.
-   Override for a single session using `youtube --classic`, `youtube --tui`, or `youtube --web` (optionally with `--port <PORT>`, `--no-browser`, and `--scale <0.75..2.0>`).
-   In **Monolith Web UI**, you can scale the interface live (`0.75×–2.0×`), toggle **Mode: Expert** for system CPU/RAM telemetry and playlist item range (`Start #` / `End #`), and search or click rows in the **Download History** table to reload URLs.

### TUI Keyboard Shortcuts
-   `F1`–`F7`: Switch views (Video, Audio, Playlist, Bulk, History, Settings, About)
-   `Ctrl+L`: Toggle telemetry console drawer
-   `Ctrl+Q`: Quit

### Option 3: Run Directly Without Global Install

```bash
git clone https://github.com/kilowattsound/ytdownloader.git
cd ytdownloader
pip install yt-dlp rich textual static-ffmpeg mutagen
python3 ytdownloader.py
```

---

## ⚙️ Configuration & Paths

-   **Downloads**: Saved to `~/Movies/YouTube` on macOS or `~/Videos/YouTube` on Linux/Windows by default (customizable in Settings).
-   **Config/History**: Stored in `~/.ytdl/` for persistence across sessions.
-   **Auto-Update Check**: Enabled by default on startup; toggle under **Settings → Auto-Check Updates on Startup** or bypass once with `--no-update-check`.
-   **YouTube Sign-In Cookies**: If YouTube asks to sign in (`"Sign in to confirm you're not a bot"`), configure cookies under **Settings → YouTube Cookies (Auth)** (using your signed-in browser or a `cookies.txt` file), or pass `--cookies-from-browser chrome` / `--cookies /path/to/cookies.txt`.

---

## 🙌 Credits

This project builds on these open-source libraries:
-   [yt-dlp](https://github.com/yt-dlp/yt-dlp) - Media extraction engine.
-   [rich](https://github.com/Textualize/rich) - Terminal formatting and classic UI components.
-   [textual](https://github.com/Textualize/textual) - Full-screen terminal UI framework.
-   [static-ffmpeg](https://github.com/zackees/static-ffmpeg) - Self-contained `ffmpeg` fallback.
-   [mutagen](https://github.com/quodlibet/mutagen) - Audio metadata and thumbnail embedding.
