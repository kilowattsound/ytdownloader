#!/usr/bin/env python3
"""
YouTube Downloader - Terminal Edition
A command-line YouTube downloader with rich formatting (Pure Python).
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "2.4.0"
REPO_URL = "kilowattsound/ytdownloader"
STARTUP_UPDATE_TIMEOUT = 4

ALLOWED_YOUTUBE_HOSTS = frozenset({
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
})
EMBED_THUMBNAIL_FORMATS = frozenset({"mp3", "m4a", "flac"})
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
MANAGED_PACKAGES = ("yt-dlp", "rich", "textual", "static-ffmpeg", "mutagen")
SUPPORTED_COOKIE_BROWSERS = (
    "chrome",
    "safari",
    "firefox",
    "brave",
    "edge",
    "chromium",
    "opera",
    "vivaldi",
)
MONOLITH_COLORS = {
    "canvas": "#0B0D11",
    "surface": "#13161D",
    "elevated": "#1C202A",
    "border": "#272C38",
    "accent": "#F5A524",
    "active": "#22C58B",
    "hardware": "#38BDF8",
    "danger": "#F25F5C",
    "textPrimary": "#EDF0F5",
    "textSecondary": "#B2BAC8",
    "textMuted": "#838C9E",
}
CLASSIC_BORDER = "#4A5568"
VALID_UI_MODES = ("classic", "monolith")

# Lazy-loaded third-party references (populated in _load_third_party_modules)
Console = None
Progress = None
TextColumn = None
SpinnerColumn = None
Panel = None
Prompt = None
Confirm = None
IntPrompt = None
Table = None
box = None
Text = None
Align = None
escape = None
yt_dlp = None
static_ffmpeg = None
MUTAGEN_AVAILABLE = False
TEXTUAL_AVAILABLE = False


def _load_third_party_modules():
    """Import third-party libraries after dependency verification."""
    global Console, Progress, TextColumn, SpinnerColumn, Panel
    global Prompt, Confirm, IntPrompt, Table, box, Text, Align, escape
    global yt_dlp, static_ffmpeg, MUTAGEN_AVAILABLE, TEXTUAL_AVAILABLE

    from rich.console import Console as _Console
    from rich.progress import (
        Progress as _Progress,
        TextColumn as _TextColumn,
        SpinnerColumn as _SpinnerColumn,
    )
    from rich.panel import Panel as _Panel
    from rich.prompt import Prompt as _Prompt, Confirm as _Confirm, IntPrompt as _IntPrompt
    from rich.table import Table as _Table
    from rich import box as _box
    from rich.text import Text as _Text
    from rich.align import Align as _Align
    from rich.markup import escape as _escape
    import yt_dlp as _yt_dlp

    Console = _Console
    Progress = _Progress
    TextColumn = _TextColumn
    SpinnerColumn = _SpinnerColumn
    Panel = _Panel
    Prompt = _Prompt
    Confirm = _Confirm
    IntPrompt = _IntPrompt
    Table = _Table
    box = _box
    Text = _Text
    Align = _Align
    escape = _escape
    yt_dlp = _yt_dlp

    try:
        import static_ffmpeg as _static_ffmpeg
        static_ffmpeg = _static_ffmpeg
    except ImportError:
        static_ffmpeg = None

    MUTAGEN_AVAILABLE = importlib.util.find_spec("mutagen") is not None
    TEXTUAL_AVAILABLE = importlib.util.find_spec("textual") is not None


def _safe_escape(value):
    """Escape text for Rich markup when Rich is loaded."""
    text = str(value)
    if escape is not None:
        return escape(text)
    return text


def ensure_dependencies(require_textual=True):
    """Ensure required Python modules are installed."""
    required = [
        ("rich", "rich"),
        ("yt_dlp", "yt-dlp"),
        ("static_ffmpeg", "static-ffmpeg"),
        ("mutagen", "mutagen"),
    ]
    if require_textual:
        required.append(("textual", "textual"))
    missing = [pkg for mod, pkg in required if importlib.util.find_spec(mod) is None]

    if not missing:
        return

    print("\n" + "=" * 50)
    print("Dependency Check")
    print("=" * 50)
    print(f"Missing modules: {', '.join(missing)}")
    try:
        choice = (input("\nWould you like to install the missing modules? [y/n] (y): ").strip().lower() or "y")
    except (EOFError, KeyboardInterrupt):
        choice = "n"

    if choice == "y":
        print("\nInstalling modules... this may take a moment.")
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install"] + missing)
            print("\n✔ Modules installed successfully!")
            print("Restarting script...\n")
            os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception as exc:
            print(f"\n✖ Error installing modules: {exc}")
            print("If your Python environment is externally managed (PEP 668),")
            print("create a virtual environment or use pipx:")
            print(f"  python3 -m venv ~/.ytdl/venv && ~/.ytdl/venv/bin/pip install {' '.join(missing)}")
            sys.exit(1)
    else:
        print(f"\n✖ This script requires {', '.join(missing)} to run.")
        sys.exit(1)


def parse_version(version_str):
    """Parse a version string like 'v2.3.0' into a comparable tuple of ints."""
    if not version_str:
        return (0,)
    cleaned = str(version_str).strip().lstrip("vV")
    parts = []
    for segment in cleaned.split("."):
        match = re.match(r"^(\d+)", segment)
        if match:
            parts.append(int(match.group(1)))
    return tuple(parts) if parts else (0,)


def is_valid_youtube_url(url):
    """Validate that a URL uses http(s) and points to an allowed YouTube host."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return False

    if parsed.scheme.lower() not in ("http", "https"):
        return False

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_YOUTUBE_HOSTS:
        return False

    return bool(parsed.path.strip("/")) or bool(parsed.query)


def clean_url(url, preserve_playlist=False):
    """Normalize a YouTube URL while cleanly stripping tracking/timestamp params."""
    if not url:
        return ""
    url = url.strip()
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return url

    host = (parsed.hostname or "").lower()
    query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)

    if host in ("youtu.be", "www.youtu.be"):
        segments = [seg for seg in parsed.path.split("/") if seg]
        if not segments:
            return url
        video_id = segments[0]
        new_params = [("v", video_id)]
        if preserve_playlist:
            for key, val in query_pairs:
                if key == "list" and val:
                    new_params.append(("list", val))
                    break
        return urllib.parse.urlunparse((
            "https",
            "www.youtube.com",
            "/watch",
            "",
            urllib.parse.urlencode(new_params),
            "",
        ))

    drop_keys = {"t"} if preserve_playlist else {"t", "list", "index"}
    filtered = [(k, v) for k, v in query_pairs if k not in drop_keys]
    return urllib.parse.urlunparse((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        parsed.params,
        urllib.parse.urlencode(filtered),
        "",
    ))


def format_duration(seconds):
    """Format duration in seconds into a human-readable string."""
    if seconds is None:
        return "Unknown"
    try:
        total = int(seconds)
    except (TypeError, ValueError):
        return "Unknown"
    if total <= 0:
        return "Unknown"

    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes}m {secs}s"
    if minutes > 0:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def format_speed(speed_bytes):
    """Format numeric download speed in bytes/sec."""
    if speed_bytes is None:
        return "N/A"
    try:
        val = float(speed_bytes)
    except (TypeError, ValueError):
        return "N/A"
    if val <= 0:
        return "N/A"

    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if val < 1024.0 or unit == "GB/s":
            if unit == "B/s":
                return f"{int(val)} {unit}"
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return "N/A"


def format_eta(eta_seconds):
    """Format numeric ETA in seconds as MM:SS or H:MM:SS."""
    if eta_seconds is None:
        return "N/A"
    try:
        total = int(eta_seconds)
    except (TypeError, ValueError):
        return "N/A"
    if total < 0:
        return "N/A"

    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def compute_progress_percent(progress_dict):
    """Compute bounded [0.0, 100.0] download progress from yt-dlp hook dict."""
    if not isinstance(progress_dict, dict):
        return None

    downloaded = progress_dict.get("downloaded_bytes")
    total = progress_dict.get("total_bytes") or progress_dict.get("total_bytes_estimate")
    if downloaded is not None and total:
        try:
            total_f = float(total)
            if total_f > 0:
                pct = (float(downloaded) / total_f) * 100.0
                return max(0.0, min(100.0, pct))
        except (TypeError, ValueError):
            pass

    raw_pct = progress_dict.get("_percent_str")
    if isinstance(raw_pct, str):
        cleaned = ANSI_ESCAPE_RE.sub("", raw_pct).replace("%", "").strip()
        try:
            pct = float(cleaned)
            return max(0.0, min(100.0, pct))
        except ValueError:
            return None
    return None


def extract_available_qualities(formats):
    """Extract highest-bitrate video formats per resolution height, sorted descending."""
    available = {}
    for fmt in formats or []:
        if not isinstance(fmt, dict):
            continue
        height = fmt.get("height")
        if not isinstance(height, (int, float)) or height <= 0:
            continue
        if fmt.get("vcodec") == "none":
            continue

        height_int = int(height)
        tbr = fmt.get("tbr") or 0
        if height_int not in available or tbr > available[height_int]["tbr"]:
            available[height_int] = {
                "height": height_int,
                "tbr": tbr,
                "ext": fmt.get("ext") or "unknown",
                "vcodec": fmt.get("vcodec") or "unknown",
            }
    return sorted(available.values(), key=lambda x: x["height"], reverse=True)


def get_default_download_path():
    """Return platform-appropriate default download folder."""
    if sys.platform == "darwin":
        return str(Path.home() / "Movies" / "YouTube")
    return str(Path.home() / "Videos" / "YouTube")


def build_ssl_context():
    """Build a verified TLS SSLContext (using certifi if available)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def fetch_module_updates(timeout=10, ignore_errors=False):
    """Query PyPI concurrently for newer versions of managed packages."""
    ssl_ctx = build_ssl_context()

    def _check_pkg(pkg):
        try:
            installed_ver = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            return None

        req = urllib.request.Request(
            f"https://pypi.org/pypi/{pkg}/json",
            headers={"User-Agent": f"ytdownloader/{VERSION}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception:
            if ignore_errors:
                return None
            raise

        latest_ver = payload.get("info", {}).get("version")
        if latest_ver and parse_version(latest_ver) > parse_version(installed_ver):
            return (pkg, installed_ver, latest_ver)
        return None

    updates = {}
    with ThreadPoolExecutor(max_workers=len(MANAGED_PACKAGES)) as pool:
        for result in pool.map(_check_pkg, MANAGED_PACKAGES):
            if result is not None:
                pkg, installed_ver, latest_ver = result
                updates[pkg] = (installed_ver, latest_ver)
    return updates


def fetch_app_update(timeout=10):
    """Fetch remote script version and source from GitHub using verified TLS."""
    ssl_ctx = build_ssl_context()
    ref = "main"
    try:
        api_req = urllib.request.Request(
            f"https://api.github.com/repos/{REPO_URL}/releases/latest",
            headers={"User-Agent": f"ytdownloader/{VERSION}", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(api_req, timeout=timeout, context=ssl_ctx) as api_resp:
            release_data = json.loads(api_resp.read().decode("utf-8"))
        tag = release_data.get("tag_name")
        if tag:
            ref = tag
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise

    raw_url = f"https://raw.githubusercontent.com/{REPO_URL}/{ref}/ytdownloader.py"
    raw_req = urllib.request.Request(raw_url, headers={"User-Agent": f"ytdownloader/{VERSION}"})
    with urllib.request.urlopen(raw_req, timeout=timeout, context=ssl_ctx) as response:
        content = response.read().decode("utf-8")

    version_match = re.search(r'^VERSION\s*=\s*["\']([^"\']+)["\']', content, re.MULTILINE)
    if not version_match:
        return None, None
    return version_match.group(1), content


def atomic_write_text(path, content, encoding="utf-8", preserve_mode=False):
    """Atomically write text to a file via a same-directory temp file and os.replace."""
    target = os.path.abspath(path)
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".tmp", dir=parent or ".")
    try:
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if preserve_mode and os.path.exists(target):
            shutil.copymode(target, tmp_path)
        os.replace(tmp_path, target)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def normalize_user_path(raw):
    """Strip surrounding quotes, unescape spaces if unquoted, and expand ~."""
    text = (raw or "").strip()
    if len(text) >= 2 and ((text[0] == '"' and text[-1] == '"') or (text[0] == "'" and text[-1] == "'")):
        text = text[1:-1]
    else:
        text = text.replace("\\ ", " ")
    return os.path.expanduser(text)


class _SilentYdlLogger:
    """Suppress yt-dlp direct stdout/stderr prints so Rich UI stays clean."""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def is_youtube_auth_error(exc):
    """Return True if an exception indicates YouTube requested sign-in/cookies."""
    msg = str(exc).lower()
    return any(
        needle in msg
        for needle in (
            "sign in to confirm",
            "cookies-from-browser",
            "use --cookies",
            "confirm you're not a bot",
            "confirm you\u2019re not a bot",
        )
    )


def apply_cookie_opts(opts, cookie_browser=None, cookie_file=None):
    """Attach silent logger and optional browser/file cookie settings to yt-dlp opts."""
    opts.setdefault("logger", _SilentYdlLogger())
    if cookie_browser and isinstance(cookie_browser, str) and cookie_browser.strip():
        opts["cookiesfrombrowser"] = (cookie_browser.strip().lower(),)
    elif cookie_file and isinstance(cookie_file, str) and os.path.isfile(cookie_file):
        opts["cookiefile"] = cookie_file
    return opts


def build_ydl_opts(
    download_path,
    format_type,
    quality="best",
    audio_format="mp3",
    embed_metadata=True,
    ffmpeg_available=True,
    mutagen_available=True,
    is_playlist=False,
    cookie_browser=None,
    cookie_file=None,
):
    """Build yt-dlp options dictionary cleanly without insecure TLS flags."""
    if is_playlist:
        outtmpl = os.path.join(download_path, "%(playlist)s/%(playlist_index)s - %(title)s [%(id)s].%(ext)s")
    else:
        outtmpl = os.path.join(download_path, "%(title)s [%(id)s].%(ext)s")

    opts = {
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "color": {"stdout": "never", "stderr": "never"},
    }

    if is_playlist:
        opts["noplaylist"] = False
        opts["ignoreerrors"] = True

    if format_type == "audio":
        opts["format"] = "bestaudio/best"
        preferred_quality = "0" if audio_format in ("flac", "wav") else "192"
        postprocessors = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": audio_format,
            "preferredquality": preferred_quality,
        }]
        if embed_metadata:
            postprocessors.append({"key": "FFmpegMetadata"})
            if audio_format in EMBED_THUMBNAIL_FORMATS and mutagen_available:
                postprocessors.append({"key": "EmbedThumbnail"})
                opts["writethumbnail"] = True
        opts["postprocessors"] = postprocessors
    else:
        if ffmpeg_available:
            opts["format"] = (
                "bestvideo+bestaudio/best"
                if quality == "best"
                else f"bestvideo[height<={quality}]+bestaudio/best[height<={quality}]"
            )
            opts["merge_output_format"] = "mp4"
        else:
            opts["format"] = "best" if quality == "best" else f"best[height<={quality}]/best"

    return apply_cookie_opts(opts, cookie_browser=cookie_browser, cookie_file=cookie_file)


def render_segmented_bar(percent, segments=24):
    """Render a Monolith-style segmented bar (▰ / ▱) for 0..100%."""
    try:
        pct = float(percent)
    except (TypeError, ValueError):
        pct = 0.0
    pct = max(0.0, min(100.0, pct))
    total = max(1, int(segments))
    filled = max(0, min(total, int(round(total * pct / 100.0))))
    return "▰" * filled + "▱" * (total - filled)


def render_sparkline(samples, width=24):
    """Render a compact unicode sparkline (▁..█) from recent numeric speed samples."""
    chars = "▁▂▃▄▅▆▇█"
    target_w = max(1, int(width))
    clean = []
    for val in samples or ():
        try:
            num = float(val)
        except (TypeError, ValueError):
            num = 0.0
        clean.append(max(0.0, num))

    if len(clean) > target_w:
        clean = clean[-target_w:]
    elif len(clean) < target_w:
        clean = [0.0] * (target_w - len(clean)) + clean

    peak = max(clean) if clean else 0.0
    if peak <= 0.0:
        return chars[0] * target_w

    out = []
    for val in clean:
        idx = int((val / peak) * (len(chars) - 1))
        idx = max(0, min(len(chars) - 1, idx))
        out.append(chars[idx])
    return "".join(out)


def get_monolith_textual_css():
    """Return Textual CSS styled with the exact Monolith UI v2 design tokens."""
    c = MONOLITH_COLORS
    return f"""
Screen {{
    background: {c['canvas']};
    color: {c['textPrimary']};
    scrollbar-background: {c['canvas']};
    scrollbar-color: {c['border']};
    scrollbar-color-hover: {c['accent']};
    scrollbar-color-active: {c['accent']};
    scrollbar-size: 1 1;
}}

#telemetry-bar {{
    dock: top;
    height: 3;
    width: 100%;
    background: {c['surface']};
    border-bottom: solid {c['border']};
    padding: 0 2;
    align: left middle;
}}

.telemetry-title {{
    color: {c['accent']};
    text-style: bold;
    width: auto;
    margin-right: 2;
}}

.telemetry-pill {{
    color: {c['textSecondary']};
    width: 1fr;
    content-align: right middle;
}}

#workspace-body {{
    height: 1fr;
    width: 100%;
    background: {c['canvas']};
}}

#sidebar {{
    width: 28;
    height: 100%;
    background: {c['surface']};
    border-right: solid {c['border']};
    padding: 1 1;
}}

.nav-section-title {{
    color: {c['textMuted']};
    text-style: bold;
    padding: 0 1;
    margin-bottom: 1;
}}

.nav-btn {{
    width: 100%;
    height: 3;
    background: {c['surface']};
    color: {c['textSecondary']};
    border: none;
    border-left: solid transparent;
    content-align: left middle;
    text-align: left;
    padding: 0 2;
    margin: 0;
}}

.nav-btn:hover {{
    background: {c['elevated']};
    color: {c['textPrimary']};
}}

.nav-btn.nav-active {{
    background: {c['elevated']};
    color: {c['accent']};
    border-left: heavy {c['accent']};
    text-style: bold;
}}

#sidebar-spacer {{
    height: 1fr;
}}

#sidebar-footer {{
    height: auto;
    color: {c['textMuted']};
    border-top: solid {c['border']};
    padding: 1 1 0 1;
}}

#main-area {{
    background: {c['canvas']};
    width: 1fr;
    height: 100%;
    padding: 1 2;
}}

#update-banner {{
    background: {c['elevated']};
    border: solid {c['accent']};
    padding: 0 1;
    margin-bottom: 1;
    height: auto;
    align: left middle;
}}

#update-banner.hidden {{
    display: none;
}}

#update-banner-text {{
    color: {c['accent']};
    text-style: bold;
    width: 1fr;
}}

#main-switcher {{
    height: 1fr;
    background: {c['canvas']};
}}

.view-scroll {{
    height: 1fr;
    background: {c['canvas']};
    overflow-y: auto;
}}

.panel-card {{
    background: {c['surface']};
    border: solid {c['border']};
    padding: 1 2;
    margin-bottom: 1;
    height: auto;
}}

.section-heading {{
    color: {c['accent']};
    text-style: bold;
    margin-bottom: 1;
}}

.field-label {{
    color: {c['textSecondary']};
    margin-bottom: 0;
}}

.muted-note {{
    color: {c['textMuted']};
    margin-bottom: 1;
}}

.info-title {{
    color: {c['textPrimary']};
    text-style: bold;
    margin-bottom: 1;
}}

.metric-grid {{
    height: auto;
    margin-top: 0;
}}

.metric-tile {{
    width: 1fr;
    height: auto;
    background: {c['canvas']};
    border: solid {c['border']};
    padding: 0 1;
    margin-right: 1;
}}

.metric-tile-last {{
    width: 1fr;
    height: auto;
    background: {c['canvas']};
    border: solid {c['border']};
    padding: 0 1;
    margin-right: 0;
}}

.metric-k {{
    color: {c['textMuted']};
}}

.metric-v-hw {{
    color: {c['hardware']};
    text-style: bold;
}}

.metric-v-accent {{
    color: {c['accent']};
    text-style: bold;
}}

.metric-v-active {{
    color: {c['active']};
    text-style: bold;
}}

.metric-v-primary {{
    color: {c['textPrimary']};
    text-style: bold;
}}

.url-row {{
    height: auto;
    margin-bottom: 1;
    align: left middle;
}}

.url-row Input {{
    width: 1fr;
    margin-bottom: 0;
    margin-right: 1;
}}

.url-row Button {{
    margin-right: 0;
}}

Input {{
    background: {c['canvas']};
    color: {c['textPrimary']};
    border: solid {c['border']};
    margin-bottom: 1;
}}

Input:focus {{
    border: solid {c['accent']};
}}

Select {{
    background: {c['canvas']};
    color: {c['textPrimary']};
    margin-bottom: 1;
}}

SelectCurrent {{
    background: {c['canvas']};
    color: {c['textPrimary']};
    border: solid {c['border']};
}}

Select:focus SelectCurrent {{
    border: solid {c['accent']};
}}

.btn-row {{
    height: auto;
    margin-bottom: 1;
}}

Button {{
    background: {c['elevated']};
    color: {c['textPrimary']};
    border: none;
    height: 3;
    min-width: 16;
    padding: 0 2;
    content-align: center middle;
    margin-right: 2;
}}

Button:hover {{
    background: {c['border']};
    color: {c['textPrimary']};
}}

Button:disabled {{
    background: {c['canvas']};
    color: {c['textMuted']};
}}

Button.btn-primary {{
    background: {c['accent']};
    color: {c['canvas']};
    border: none;
    text-style: bold;
}}

Button.btn-primary:hover {{
    background: {c['accent']};
    color: {c['canvas']};
}}

Button.btn-danger {{
    background: #3B1A1F;
    color: {c['danger']};
    border: none;
    text-style: bold;
}}

Button.btn-danger:hover {{
    background: {c['danger']};
    color: {c['canvas']};
}}

Button.btn-danger:disabled {{
    background: #2A171B;
    color: #B56B6E;
}}

Button.btn-success {{
    background: #122620;
    color: {c['active']};
    border: none;
    text-style: bold;
}}

Button.btn-success:hover {{
    background: {c['active']};
    color: {c['canvas']};
}}

.switch-row {{
    height: 3;
    align: left middle;
    margin-bottom: 1;
}}

.switch-label {{
    width: 1fr;
    color: {c['textPrimary']};
}}

Switch {{
    background: {c['canvas']};
    border: solid {c['border']};
}}

Switch.-on {{
    border: solid {c['active']};
}}

DataTable {{
    background: {c['canvas']};
    color: {c['textSecondary']};
    border: solid {c['border']};
    height: 18;
    margin-bottom: 1;
}}

#bottom-dock {{
    dock: bottom;
    height: auto;
    width: 100%;
    background: {c['surface']};
    border-top: solid {c['border']};
    padding: 0 2;
}}

#progress-strip {{
    height: 3;
    align: left middle;
}}

#progress-status {{
    color: {c['textMuted']};
    text-style: bold;
    width: 16;
}}

#progress-status.status-fetching,
#progress-status.status-cancelled {{
    color: {c['accent']};
}}

#progress-status.status-downloading,
#progress-status.status-complete {{
    color: {c['active']};
}}

#progress-status.status-error {{
    color: {c['danger']};
}}

#progress-bar {{
    color: {c['active']};
    width: 32;
}}

#progress-meta {{
    color: {c['hardware']};
    width: 1fr;
}}

#progress-spark {{
    color: {c['hardware']};
    width: 26;
    content-align: right middle;
    margin-right: 1;
}}

#btn-toggle-console {{
    height: 1;
    min-width: 11;
    border: none;
    background: {c['elevated']};
    color: {c['textSecondary']};
    padding: 0 2;
    margin-right: 0;
}}

#btn-toggle-console:hover {{
    background: {c['border']};
    color: {c['accent']};
}}

#console-drawer {{
    background: {c['canvas']};
    color: {c['textSecondary']};
    border: solid {c['border']};
    height: 7;
    margin-bottom: 1;
}}

#console-drawer.hidden {{
    display: none;
}}

.hidden {{
    display: none;
}}
"""


TRANSLATIONS = {
    "en": {
        "title": "YouTube Downloader",
        "subtitle": f"Terminal Edition v{VERSION}",
        "main_menu": "Main Menu",
        "download_video": "Download Video",
        "download_audio": "Download Audio Only",
        "download_playlist": "Download Playlist",
        "view_history": "View Download History",
        "settings": "Settings",
        "about": "About",
        "bulk_download": "Bulk Download",
        "exit": "Exit",
        "select_option": "Select an option",
        "enter_url": "Enter YouTube URL",
        "fetching_info": "Fetching video information...",
        "video_info": "Video Information",
        "property": "Property",
        "value": "Value",
        "option": "Option",
        "description": "Description",
        "col_title": "Title",
        "col_channel": "Channel",
        "col_duration": "Duration",
        "col_upload_date": "Upload Date",
        "col_views": "Views",
        "col_likes": "Likes",
        "col_format": "Format",
        "col_quality": "Quality",
        "col_date": "Date",
        "col_package": "Package",
        "col_current": "Current",
        "col_latest": "Latest",
        "select_quality": "Select Quality",
        "best_quality": "Best Quality",
        "your_choice": "Your choice",
        "start_download": "Start download?",
        "saving_to": "Saving to",
        "download_complete": "Download completed successfully!",
        "download_failed": "Download failed!",
        "download_interrupted": "Download cancelled by user.",
        "press_enter": "Press Enter to continue...",
        "no_url": "No URL provided!",
        "invalid_url": "Invalid YouTube URL!",
        "download_path": "Download Path",
        "change_path": "Change download location",
        "current_path": "Current path",
        "enter_new_path": "Enter new download path",
        "settings_saved": "Settings saved!",
        "error_creating_dir": "Error creating directory",
        "check_updates": "Check for library updates",
        "check_github": "Check for app updates (GitHub)",
        "auto_check_updates": "Auto-Check Updates on Startup",
        "auto_check_updates_toggled": "Startup Update Check: {}",
        "checking_startup_updates": "Checking for app & library updates...",
        "youtube_cookies": "YouTube Cookies (Auth)",
        "cookie_browser_label": "Browser: {}",
        "cookie_file_label": "File: {}",
        "cookie_menu_title": "Configure YouTube Authentication Cookies",
        "cookie_menu_note": "Sign into YouTube in your browser first, then select that browser (or a Netscape cookies.txt file).",
        "cookie_opt_none": "Disabled (No cookies)",
        "cookie_opt_file": "Custom cookies.txt file",
        "cookie_file_prompt": "Enter path to cookies.txt",
        "cookie_saved": "YouTube cookies setting saved!",
        "youtube_auth_hint": "YouTube requires sign-in for this video. Go to Settings -> YouTube Cookies (Auth) to use your signed-in browser or cookies.txt.",
        "change_lang": "Change Language",
        "embed_metadata": "Audio Auto-Tagging",
        "embed_metadata_desc": "Embed title, artist & thumbnail in supported audio files",
        "embed_metadata_toggled": "Audio Auto-Tagging {}",
        "enabled": "Enabled",
        "disabled": "Disabled",
        "connected": "Connected",
        "missing": "Missing",
        "install_system": "Install to System (Global Alias)",
        "install_success": 'Successfully installed! You can now run "youtube" from any terminal.',
        "install_fail": "Installation failed. You might need sudo permissions.",
        "already_installed": 'The "youtube" command is already installed!',
        "windows_install_unsupported": "Global /usr/local/bin symlink install is for macOS/Linux. On Windows, install with: pip install .",
        "back_to_menu": "Back to main menu",
        "lang_name": "English",
        "history_title": "Download History",
        "history_showing": "Showing {} of {} saved entries.",
        "no_history": "No download history yet.",
        "clear_history_prompt": "Clear download history?",
        "history_cleared": "Download history cleared.",
        "video_label": "Video",
        "audio_label": "Audio",
        "bulk_file_prompt": "Enter the path to your .txt file containing YouTube URLs (one per line).",
        "file_path": "File Path",
        "file_not_found": "File not found!",
        "bulk_no_urls": "No URLs found in the file.",
        "bulk_found_urls": "Found {} URLs. Initiating bulk download...",
        "bulk_select_format": "Download Format",
        "bulk_video_best": "Video (Best Quality)",
        "bulk_audio_mp3": "Audio Only (MP3)",
        "bulk_processing": "[{}/{}] Processing: {}",
        "bulk_summary": "Bulk download finished: {} succeeded, {} failed, {} skipped (invalid URL).",
        "bulk_read_error": "Error reading file",
        "confirm_exit": "Goodbye!",
        "downloading": "Downloading...",
        "status_postprocessing": "Finalizing...",
        "download_cancelled": "Download cancelled.",
        "checking_updates": "Checking for updates...",
        "up_to_date": "All libraries are up to date!",
        "updates_available": "Updates Available",
        "install_updates_prompt": "Install updates now?",
        "updating_libs": "Updating libraries...",
        "updates_installed": "Libraries updated successfully!",
        "updating_libs_check_error": "Error checking for updates",
        "pep668_hint": "Your Python environment is externally managed (PEP 668). Upgrade inside your virtualenv or via pipx.",
        "restarting": "Restarting application...",
        "select_language": "Select Language",
        "settings_options": "Options",
        "invalid_choice": "Invalid choice.",
        "uninstall_system": "Uninstall from System",
        "uninstall_confirm": "Are you sure you want to uninstall YouTube Downloader?",
        "uninstall_success": "YouTube Downloader has been uninstalled from your system.",
        "uninstall_data_prompt": "Also delete configuration and download history?",
        "uninstall_not_installed": "YouTube Downloader is not installed on this system.",
        "removed_item": "Removed {}",
        "remove_failed": "Could not remove {}: {}",
        "app_up_to_date": "YouTube Downloader is up to date!",
        "app_update_available": "New version available: v{}",
        "update_app_prompt": "Would you like to update the application now?",
        "updating_app": "Updating script... please wait.",
        "app_updated": "Application updated successfully!",
        "parse_version_error": "Could not parse remote version information.",
        "update_validation_error": "Downloaded update failed integrity/syntax verification.",
        "github_error": "Error checking GitHub",
        "ssl_cert_hint": "TLS certificate verification failed. Ensure your system CA certificates or 'certifi' are up to date.",
        "select_audio_format": "Select Audio Format",
        "fetch_fallback_warn": "Could not fetch video details; attempting download with selected fallback...",
        "wav_thumbnail_note": "Note: WAV containers do not support embedded thumbnails; skipping thumbnail embed.",
        "mutagen_missing_note": "Note: 'mutagen' is not installed; skipping thumbnail embed.",
        "ffmpeg_missing_warn": "Warning: ffmpeg is unavailable. Falling back to single-stream download (audio extraction may fail).",
        "playlist_count": "Playlist contains {} videos",
        "playlist_empty": "Playlist is empty or unavailable.",
        "playlist_confirm": "Download entire playlist ({} videos)?",
        "playlist_fetch_error": "Could not fetch playlist details!",
        "playlist_downloading": "Downloading playlist...",
        "playlist_downloading_item": "Downloading: {}/{}",
        "playlist_complete": "Playlist download complete",
        "tui_nav_operations": "OPERATIONS",
        "tui_nav_video": "F1  ↓ Video",
        "tui_nav_audio": "F2  ♪ Audio",
        "tui_nav_playlist": "F3  ≡ Playlist",
        "tui_nav_bulk": "F4  ≣ Bulk",
        "tui_nav_history": "F5  ◷ History",
        "tui_nav_settings": "F6  ⚙ Settings",
        "tui_nav_about": "F7  ℹ About",
        "tui_btn_fetch": "Fetch Info",
        "tui_btn_download": "Download",
        "tui_btn_cancel": "Cancel",
        "tui_btn_inspect": "Inspect Playlist",
        "tui_btn_start_bulk": "Start Bulk",
        "tui_btn_refresh": "Refresh",
        "tui_btn_clear_history": "Clear History",
        "tui_btn_save": "Save",
        "tui_btn_toggle_log": "Console",
        "tui_status_idle": "IDLE",
        "tui_status_fetching": "FETCHING",
        "tui_status_downloading": "ACTIVE",
        "tui_status_complete": "DONE",
        "tui_status_error": "ERROR",
        "tui_status_cancelled": "CANCELLED",
        "tui_console_title": "MONOLITH TELEMETRY LOG",
        "tui_shortcuts_hint": "F1-F7 Views  •  Ctrl+L Console  •  Ctrl+Q Quit",
        "tui_update_banner_app": "App update v{} available!",
        "tui_update_banner_libs": "Library updates available: {}",
        "tui_apply_app_update": "Update App",
        "tui_apply_lib_updates": "Update Libs",
        "tui_select_browser": "Cookie Source",
        "tui_cookie_saved_short": "Cookies updated.",
        "tui_fallback_classic": "Textual is unavailable; falling back to classic Rich mode.",
        "ui_mode": "Interface Mode",
        "ui_mode_classic": "Classic (Rich)",
        "ui_mode_monolith": "Monolith TUI (Textual)",
        "ui_mode_switched": "Switched interface to {}.",
        "about_text": f"""
Version: {VERSION} (Pure Python Edition)
Author: Terminal Edition
Powered by: yt-dlp, rich, textual, static-ffmpeg, and mutagen

* Features:
  • Full-screen Monolith v2 TUI & classic scrolling terminal mode (--classic)
  • Download videos in multiple qualities (4K, 1080p, 720p, etc.)
  • Extract audio as MP3, M4A, FLAC, or WAV with auto-tagging
  • Download entire playlists and bulk URL lists
  • Download history tracking & live telemetry sparkline
  • Self-managing dependencies

📦 Dependencies:
  • yt-dlp (Video extraction engine)
  • rich & textual (Monolith Terminal UI)
  • static-ffmpeg (Bundled ffmpeg fallback)
  • mutagen (Audio thumbnail & metadata tagging)

[⚙] Installation:
  Install globally from Settings -> Install to System
  or install as a package via: pip install .
  After installation, simply run: youtube (classic mode: youtube --classic)

💡 Support:
  https://github.com/yt-dlp/yt-dlp

🎉 Enjoy downloading!
""",
    },
    "ru": {
        "title": "YouTube Загрузчик",
        "subtitle": f"Терминальная версия v{VERSION}",
        "main_menu": "Главное меню",
        "download_video": "Скачать видео",
        "download_audio": "Скачать только аудио",
        "download_playlist": "Скачать плейлист",
        "view_history": "История загрузок",
        "settings": "Настройки",
        "about": "О программе",
        "bulk_download": "Массовая загрузка",
        "exit": "Выход",
        "select_option": "Выберите опцию",
        "enter_url": "Введите URL YouTube",
        "fetching_info": "Получение информации о видео...",
        "video_info": "Информация о видео",
        "property": "Свойство",
        "value": "Значение",
        "option": "Опция",
        "description": "Описание",
        "col_title": "Название",
        "col_channel": "Канал",
        "col_duration": "Длительность",
        "col_upload_date": "Дата загрузки",
        "col_views": "Просмотры",
        "col_likes": "Лайки",
        "col_format": "Формат",
        "col_quality": "Качество",
        "col_date": "Дата",
        "col_package": "Пакет",
        "col_current": "Текущая",
        "col_latest": "Последняя",
        "select_quality": "Выберите качество",
        "best_quality": "Лучшее качество",
        "your_choice": "Ваш выбор",
        "start_download": "Начать загрузку?",
        "saving_to": "Сохранение в",
        "download_complete": "Загрузка успешно завершена!",
        "download_failed": "Ошибка загрузки!",
        "download_interrupted": "Загрузка отменена пользователем.",
        "press_enter": "Нажмите Enter, чтобы продолжить...",
        "no_url": "URL не указан!",
        "invalid_url": "Неверный URL YouTube!",
        "download_path": "Путь загрузки",
        "change_path": "Изменить путь сохранения",
        "current_path": "Текущий путь",
        "enter_new_path": "Введите новый путь сохранения",
        "settings_saved": "Настройки сохранены!",
        "error_creating_dir": "Ошибка создания каталога",
        "check_updates": "Проверить обновления библиотек",
        "check_github": "Проверить обновления приложения (GitHub)",
        "auto_check_updates": "Автопроверка обновлений при запуске",
        "auto_check_updates_toggled": "Автопроверка обновлений при запуске: {}",
        "checking_startup_updates": "Проверка обновлений приложения и библиотек...",
        "youtube_cookies": "Cookies YouTube (Авторизация)",
        "cookie_browser_label": "Браузер: {}",
        "cookie_file_label": "Файл: {}",
        "cookie_menu_title": "Настройка cookies для авторизации YouTube",
        "cookie_menu_note": "Сначала войдите в YouTube в браузере, затем выберите этот браузер (или файл cookies.txt в формате Netscape).",
        "cookie_opt_none": "Отключено (без cookies)",
        "cookie_opt_file": "Указать файл cookies.txt",
        "cookie_file_prompt": "Введите путь к файлу cookies.txt",
        "cookie_saved": "Настройка cookies YouTube сохранена!",
        "youtube_auth_hint": "YouTube требует вход в аккаунт для этого видео. Перейдите в Настройки -> Cookies YouTube (Авторизация), чтобы выбрать браузер или cookies.txt.",
        "change_lang": "Сменить язык",
        "embed_metadata": "Авто-теги аудио",
        "embed_metadata_desc": "Встраивать название, исполнителя и обложку в поддерживаемые аудиофайлы",
        "embed_metadata_toggled": "Авто-теги аудио: {}",
        "enabled": "Включено",
        "disabled": "Отключено",
        "connected": "Подключено",
        "missing": "Отсутствует",
        "install_system": "Установить в систему (Глобальная команда)",
        "install_success": 'Успешно установлено! Теперь вы можете запускать "youtube" из любого терминала.',
        "install_fail": "Ошибка установки. Возможно, потребуются права sudo.",
        "already_installed": 'Команда "youtube" уже установлена!',
        "windows_install_unsupported": "Глобальная символическая ссылка /usr/local/bin предназначена для macOS/Linux. В Windows установите через: pip install .",
        "back_to_menu": "Назад в главное меню",
        "lang_name": "Русский",
        "history_title": "История загрузок",
        "history_showing": "Показано {} из {} сохранённых записей.",
        "no_history": "История загрузок пуста.",
        "clear_history_prompt": "Очистить историю загрузок?",
        "history_cleared": "История загрузок очищена.",
        "video_label": "Видео",
        "audio_label": "Аудио",
        "bulk_file_prompt": "Введите путь к .txt файлу с URL YouTube (один на строку).",
        "file_path": "Путь к файлу",
        "file_not_found": "Файл не найден!",
        "bulk_no_urls": "В файле не найдено URL.",
        "bulk_found_urls": "Найдено URL: {}. Начинаем массовую загрузку...",
        "bulk_select_format": "Формат загрузки",
        "bulk_video_best": "Видео (Лучшее качество)",
        "bulk_audio_mp3": "Только аудио (MP3)",
        "bulk_processing": "[{}/{}] Обработка: {}",
        "bulk_summary": "Массовая загрузка завершена: успешно {}, ошибок {}, пропущено (неверный URL) {}.",
        "bulk_read_error": "Ошибка чтения файла",
        "confirm_exit": "До свидания!",
        "downloading": "Загрузка...",
        "status_postprocessing": "Завершение...",
        "download_cancelled": "Загрузка отменена.",
        "checking_updates": "Проверка обновлений...",
        "up_to_date": "Все библиотеки обновлены!",
        "updates_available": "Доступны обновления",
        "install_updates_prompt": "Установить обновления сейчас?",
        "updating_libs": "Обновление библиотек...",
        "updates_installed": "Библиотеки успешно обновлены!",
        "updating_libs_check_error": "Ошибка проверки обновлений",
        "pep668_hint": "Среда Python управляется извне (PEP 668). Обновляйте пакеты внутри виртуального окружения или через pipx.",
        "restarting": "Перезапуск приложения...",
        "select_language": "Выберите язык",
        "settings_options": "Опции",
        "invalid_choice": "Неверный выбор.",
        "uninstall_system": "Удалить из системы",
        "uninstall_confirm": "Вы уверены, что хотите удалить YouTube Downloader?",
        "uninstall_success": "YouTube Downloader удалён из вашей системы.",
        "uninstall_data_prompt": "Также удалить конфигурацию и историю загрузок?",
        "uninstall_not_installed": "YouTube Downloader не установлен в этой системе.",
        "removed_item": "Удалено: {}",
        "remove_failed": "Не удалось удалить {}: {}",
        "app_up_to_date": "YouTube Downloader обновлён!",
        "app_update_available": "Доступна новая версия: v{}",
        "update_app_prompt": "Хотите обновить приложение сейчас?",
        "updating_app": "Обновление скрипта... пожалуйста, подождите.",
        "app_updated": "Приложение успешно обновлено!",
        "parse_version_error": "Не удалось разобрать информацию о версии.",
        "update_validation_error": "Загруженное обновление не прошло проверку целостности/синтаксиса.",
        "github_error": "Ошибка проверки GitHub",
        "ssl_cert_hint": "Ошибка проверки TLS-сертификата. Убедитесь, что системные сертификаты или пакет 'certifi' актуальны.",
        "select_audio_format": "Выберите формат аудио",
        "fetch_fallback_warn": "Не удалось получить сведения о видео; выполняется загрузка с выбранным резервным качеством...",
        "wav_thumbnail_note": "Примечание: контейнеры WAV не поддерживают встраивание обложки; обложка будет пропущена.",
        "mutagen_missing_note": "Примечание: пакет 'mutagen' не установлен; встраивание обложки пропущено.",
        "ffmpeg_missing_warn": "Предупреждение: ffmpeg недоступен. Выполняется загрузка одним потоком (извлечение аудио может не сработать).",
        "playlist_count": "В плейлисте найдено видео: {}",
        "playlist_empty": "Плейлист пуст или недоступен.",
        "playlist_confirm": "Скачать весь плейлист ({} видео)?",
        "playlist_fetch_error": "Не удалось получить данные плейлиста!",
        "playlist_downloading": "Загрузка плейлиста...",
        "playlist_downloading_item": "Загрузка: {}/{}",
        "playlist_complete": "Загрузка плейлиста завершена",
        "tui_nav_operations": "ОПЕРАЦИИ",
        "tui_nav_video": "F1  ↓ Видео",
        "tui_nav_audio": "F2  ♪ Аудио",
        "tui_nav_playlist": "F3  ≡ Плейлист",
        "tui_nav_bulk": "F4  ≣ Массовая",
        "tui_nav_history": "F5  ◷ История",
        "tui_nav_settings": "F6  ⚙ Настройки",
        "tui_nav_about": "F7  ℹ О программе",
        "tui_btn_fetch": "Получить данные",
        "tui_btn_download": "Скачать",
        "tui_btn_cancel": "Отмена",
        "tui_btn_inspect": "Проверить плейлист",
        "tui_btn_start_bulk": "Начать загрузку",
        "tui_btn_refresh": "Обновить",
        "tui_btn_clear_history": "Очистить историю",
        "tui_btn_save": "Сохранить",
        "tui_btn_toggle_log": "Консоль",
        "tui_status_idle": "ОЖИДАНИЕ",
        "tui_status_fetching": "АНАЛИЗ",
        "tui_status_downloading": "ЗАГРУЗКА",
        "tui_status_complete": "ГОТОВО",
        "tui_status_error": "ОШИБКА",
        "tui_status_cancelled": "ОТМЕНЕНО",
        "tui_console_title": "ЖУРНАЛ ТЕЛЕМЕТРИИ MONOLITH",
        "tui_shortcuts_hint": "F1-F7 Разделы  •  Ctrl+L Консоль  •  Ctrl+Q Выход",
        "tui_update_banner_app": "Доступно обновление приложения v{}!",
        "tui_update_banner_libs": "Доступны обновления библиотек: {}",
        "tui_apply_app_update": "Обновить",
        "tui_apply_lib_updates": "Обновить пакеты",
        "tui_select_browser": "Источник cookies",
        "tui_cookie_saved_short": "Cookies обновлены.",
        "tui_fallback_classic": "Пакет textual не найден; запуск в классическом режиме Rich.",
        "ui_mode": "Режим интерфейса",
        "ui_mode_classic": "Классический (Rich)",
        "ui_mode_monolith": "Monolith TUI (Textual)",
        "ui_mode_switched": "Интерфейс переключён на {}.",
        "about_text": f"""
Версия: {VERSION} (Pure Python Edition)
Автор: Terminal Edition
Работает на: yt-dlp, rich, textual, static-ffmpeg и mutagen

* Возможности:
  • Полноэкранный интерфейс Monolith v2 и классический режим (--classic)
  • Скачивание видео в разных качествах (4K, 1080p, 720p и т.д.)
  • Извлечение аудио в MP3, M4A, FLAC и WAV с авто-тегами
  • Скачивание целых плейлистов и списков URL из файла
  • Отслеживание истории загрузок и живой график скорости
  • Самоуправляемые зависимости

📦 Зависимости:
  • yt-dlp (движок загрузки)
  • rich & textual (терминальный интерфейс Monolith)
  • static-ffmpeg (встроенный резервный ffmpeg)
  • mutagen (теги и обложки для аудио)

[⚙] Установка:
  Установите глобально: Настройки -> Установить в систему
  или как пакет: pip install .
  После установки запустите: youtube (классический режим: youtube --classic)

💡 Поддержка:
  https://github.com/yt-dlp/yt-dlp

🎉 Приятного скачивания!
""",
    },
}


class TerminalYouTubeDownloader:
    """Interactive terminal YouTube downloader powered by yt-dlp and Rich."""

    def __init__(
        self,
        console=None,
        config_dir=None,
        download_path=None,
        check_deps=True,
        auto_check_updates=None,
        cookie_browser=None,
        cookie_file=None,
        ui_mode=None,
    ):
        self.download_path = download_path or get_default_download_path()
        os.makedirs(self.download_path, exist_ok=True)

        self.config_dir = config_dir or os.path.join(os.path.expanduser("~"), ".ytdl")
        os.makedirs(self.config_dir, exist_ok=True)

        self.history_file = os.path.join(self.config_dir, "history.json")
        self.config_file = os.path.join(self.config_dir, "config.json")

        # Migration from legacy home-directory dotfiles
        old_history = os.path.join(os.path.expanduser("~"), ".yt_downloader_history.json")
        old_config = os.path.join(os.path.expanduser("~"), ".yt_downloader_config.json")
        if os.path.exists(old_history) and not os.path.exists(self.history_file):
            shutil.move(old_history, self.history_file)
        if os.path.exists(old_config) and not os.path.exists(self.config_file):
            shutil.move(old_config, self.config_file)

        self.ytdlp_available = False
        self.ytdlp_version = "Unknown"
        self.ffmpeg_available = False
        self.language = "en"
        self.embed_metadata = True
        self.auto_check_updates = True
        self.cookie_browser = None
        self.cookie_file = None
        self.ui_mode = "classic"
        self._switch_ui_requested = None
        self._startup_checked = False
        self._last_info_auth_error = False

        self.console = console if console is not None else Console()
        self.load_config()
        if auto_check_updates is not None:
            self.auto_check_updates = bool(auto_check_updates)
        if cookie_browser is not None:
            self.cookie_browser = cookie_browser
            self.cookie_file = None
        elif cookie_file is not None:
            self.cookie_file = cookie_file
            self.cookie_browser = None
        if ui_mode in VALID_UI_MODES:
            self.ui_mode = ui_mode
        if check_deps:
            self.check_dependencies()

    def _t(self, key):
        """Translate a key to the active language."""
        return TRANSLATIONS.get(self.language, TRANSLATIONS["en"]).get(key, key)

    def print_color(self, text, color="white", bold=False):
        """Print styled text safely using Monolith v2 color tokens without Rich markup."""
        color_map = {
            "white": MONOLITH_COLORS["textPrimary"],
            "dim": MONOLITH_COLORS["textMuted"],
            "yellow": MONOLITH_COLORS["accent"],
            "green": MONOLITH_COLORS["active"],
            "cyan": MONOLITH_COLORS["hardware"],
            "blue": MONOLITH_COLORS["hardware"],
            "red": MONOLITH_COLORS["danger"],
        }
        hex_color = color_map.get(color, color)
        style = f"bold {hex_color}" if bold else hex_color
        self.console.print(str(text), style=style, markup=False)

    def clear_screen(self):
        """Clear terminal screen using Rich Console."""
        self.console.clear()

    def check_dependencies(self):
        """Detect yt-dlp version and system or static ffmpeg availability."""
        self.ytdlp_available = yt_dlp is not None
        if yt_dlp is not None and getattr(yt_dlp, "version", None) is not None:
            self.ytdlp_version = yt_dlp.version.__version__
        self.ffmpeg_available = False

        try:
            result = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                self.ffmpeg_available = True
        except Exception:
            pass

        if not self.ffmpeg_available and static_ffmpeg is not None:
            try:
                static_ffmpeg.add_paths()
                self.ffmpeg_available = True
            except Exception:
                pass

    def load_config(self):
        """Load saved configuration from config.json."""
        if not os.path.exists(self.config_file):
            return
        try:
            with open(self.config_file, "r", encoding="utf-8") as handle:
                config = json.load(handle)
            self.download_path = config.get("download_path", self.download_path)
            lang = config.get("language", "en")
            self.language = lang if lang in TRANSLATIONS else "en"
            self.embed_metadata = bool(config.get("embed_metadata", True))
            self.auto_check_updates = bool(config.get("auto_check_updates", True))
            self.cookie_browser = config.get("cookie_browser") or None
            self.cookie_file = config.get("cookie_file") or None
            saved_ui = config.get("ui_mode", "classic")
            self.ui_mode = saved_ui if saved_ui in VALID_UI_MODES else "classic"
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            self.print_color(f"⚠ Failed to load config: {exc}", "yellow")

    def save_config(self):
        """Persist configuration atomically."""
        config = {
            "download_path": self.download_path,
            "language": self.language,
            "embed_metadata": self.embed_metadata,
            "auto_check_updates": self.auto_check_updates,
            "cookie_browser": self.cookie_browser,
            "cookie_file": self.cookie_file,
            "ui_mode": self.ui_mode,
        }
        try:
            atomic_write_text(self.config_file, json.dumps(config, indent=2, ensure_ascii=False))
        except OSError as exc:
            self.print_color(f"⚠ Failed to save config: {exc}", "yellow")

    def load_history(self):
        """Load download history list from history.json."""
        if not os.path.exists(self.history_file):
            return []
        try:
            with open(self.history_file, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def save_to_history(self, url, format_type, quality, title):
        """Prepend a download entry and persist up to 100 entries atomically."""
        history = self.load_history()
        history.insert(0, {
            "url": url,
            "title": title,
            "timestamp": datetime.now().isoformat(),
            "format": format_type,
            "quality": quality,
        })
        history = history[:100]
        try:
            atomic_write_text(self.history_file, json.dumps(history, indent=2, ensure_ascii=False))
        except OSError as exc:
            self.print_color(f"⚠ Failed to save history: {exc}", "yellow")

    def clear_history(self):
        """Clear saved download history."""
        try:
            atomic_write_text(self.history_file, "[]")
        except OSError as exc:
            self.print_color(f"⚠ Failed to clear history: {exc}", "yellow")

    def extract_video_metadata(self, url):
        """Fetch raw video metadata dict (raises on failure, sets _last_info_auth_error)."""
        self._last_info_auth_error = False
        cleaned = clean_url(url)
        ydl_opts = apply_cookie_opts(
            {
                "quiet": True,
                "no_warnings": True,
                "color": {"stdout": "never", "stderr": "never"},
            },
            cookie_browser=self.cookie_browser,
            cookie_file=self.cookie_file,
        )
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info_dict = ydl.extract_info(cleaned, download=False)
        except Exception as exc:
            if is_youtube_auth_error(exc):
                self._last_info_auth_error = True
            raise

        if not info_dict:
            return None

        upload_date = info_dict.get("upload_date")
        if isinstance(upload_date, str) and len(upload_date) == 8 and upload_date.isdigit():
            upload_date = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"
        elif not upload_date:
            upload_date = "N/A"

        view_count = info_dict.get("view_count")
        like_count = info_dict.get("like_count")

        return {
            "title": info_dict.get("title") or "Unknown",
            "duration": format_duration(info_dict.get("duration")),
            "uploader": info_dict.get("uploader") or "Unknown",
            "upload_date": upload_date,
            "views": f"{view_count:,}" if view_count is not None else "N/A",
            "likes": f"{like_count:,}" if like_count is not None else "N/A",
            "available_qualities": extract_available_qualities(info_dict.get("formats")),
        }

    def extract_playlist_metadata(self, url):
        """Fetch flat playlist entries and return normalized URL + title + entries."""
        normalized = clean_url(url, preserve_playlist=True)
        if "list=" in normalized and "watch?" in normalized:
            parsed = urllib.parse.urlparse(normalized)
            params = urllib.parse.parse_qs(parsed.query)
            if "list" in params:
                normalized = f"https://www.youtube.com/playlist?list={params['list'][0]}"

        ydl_opts_info = apply_cookie_opts(
            {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": True,
                "noplaylist": False,
                "color": {"stdout": "never", "stderr": "never"},
            },
            cookie_browser=self.cookie_browser,
            cookie_file=self.cookie_file,
        )
        with yt_dlp.YoutubeDL(ydl_opts_info) as ydl:
            playlist_info = ydl.extract_info(normalized, download=False)

        if not playlist_info or "entries" not in playlist_info:
            return None

        entries = [e for e in (playlist_info.get("entries") or []) if e is not None]
        return {
            "url": normalized,
            "title": playlist_info.get("title") or f"Playlist ({len(entries)} videos)",
            "count": len(entries),
            "entries": entries,
        }

    def get_video_info(self, url):
        """Fetch video metadata and available resolutions via yt-dlp with Rich spinner."""
        try:
            with self.console.status(
                f"[bold {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('fetching_info'))}[/]",
                spinner="dots",
            ):
                return self.extract_video_metadata(url)
        except Exception as exc:
            if is_youtube_auth_error(exc):
                self._last_info_auth_error = True
                self.print_color(f"✖ {self._t('youtube_auth_hint')}", "red")
            else:
                self.print_color(f"⚠ {self._t('fetching_info')} Error: {exc}", "yellow")
            return None

    def show_video_info(self, info):
        """Display video metadata in a clean Rich table."""
        table = Table(
            title=f"▶ {_safe_escape(self._t('video_info'))}",
            title_style=f"bold not italic {MONOLITH_COLORS['accent']}",
            title_justify="left",
            box=box.ROUNDED,
            border_style=CLASSIC_BORDER,
            header_style=f"bold {MONOLITH_COLORS['textSecondary']}",
            padding=(0, 1),
            min_width=64,
        )
        table.add_column(self._t("property"), style=f"bold {MONOLITH_COLORS['hardware']}", no_wrap=True)
        table.add_column(self._t("value"), style=MONOLITH_COLORS["textPrimary"])

        table.add_row(self._t("col_title"), _safe_escape(info["title"]))
        table.add_row(self._t("col_channel"), _safe_escape(info["uploader"]))
        table.add_row(self._t("col_duration"), _safe_escape(info["duration"]))
        table.add_row(self._t("col_upload_date"), _safe_escape(info["upload_date"]))
        table.add_row(self._t("col_views"), _safe_escape(info["views"]))
        table.add_row(self._t("col_likes"), _safe_escape(info["likes"]))

        self.console.print()
        self.console.print(table)

    def download_with_progress(self, url, format_type, quality, audio_format="mp3"):
        """Download a single video or audio stream with a Rich progress bar."""
        cleaned = clean_url(url)

        if not self.ffmpeg_available:
            self.print_color(f"⚠ {self._t('ffmpeg_missing_warn')}", "yellow")

        if format_type == "audio" and self.embed_metadata:
            if audio_format not in EMBED_THUMBNAIL_FORMATS:
                self.print_color(f"ℹ {self._t('wav_thumbnail_note')}", "cyan")
            elif not MUTAGEN_AVAILABLE:
                self.print_color(f"ℹ {self._t('mutagen_missing_note')}", "cyan")

        ydl_opts = build_ydl_opts(
            download_path=self.download_path,
            format_type=format_type,
            quality=quality,
            audio_format=audio_format,
            embed_metadata=self.embed_metadata,
            ffmpeg_available=self.ffmpeg_available,
            mutagen_available=MUTAGEN_AVAILABLE,
            is_playlist=False,
            cookie_browser=self.cookie_browser,
            cookie_file=self.cookie_file,
        )

        progress_data = {
            "percent": 0.0,
            "speed": "N/A",
            "eta": "N/A",
            "status": "preparing",
        }
        cancel_event = threading.Event()

        def progress_hook(d):
            if cancel_event.is_set():
                raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
            status = d.get("status")
            if status == "downloading":
                progress_data["status"] = "downloading"
                pct = compute_progress_percent(d)
                if pct is not None:
                    progress_data["percent"] = pct
                progress_data["speed"] = format_speed(d.get("speed"))
                progress_data["eta"] = format_eta(d.get("eta"))
            elif status == "finished":
                progress_data["status"] = "finished"
                progress_data["percent"] = 100.0

        ydl_opts["progress_hooks"] = [progress_hook]

        try:
            with Progress(
                SpinnerColumn(spinner_name="dots12", style=MONOLITH_COLORS["accent"]),
                TextColumn("[progress.description]{task.description}"),
                TextColumn(f"[{MONOLITH_COLORS['active']}]{{task.fields[custom_bar]}}[/]"),
                TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
                console=self.console,
                transient=True,
            ) as progress:
                task = progress.add_task(
                    f"[↓] {_safe_escape(self._t('downloading'))}",
                    total=100,
                    custom_bar=render_segmented_bar(0, 20),
                )

                dl_error = {"error": None}

                def run_download():
                    try:
                        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                            ydl.download([cleaned])
                    except Exception as exc:
                        dl_error["error"] = exc

                download_thread = threading.Thread(target=run_download, daemon=True)
                download_thread.start()

                try:
                    while download_thread.is_alive():
                        pct = max(0.0, min(100.0, progress_data["percent"]))
                        bar_str = render_segmented_bar(pct, 20)
                        if progress_data["status"] == "finished":
                            desc = f"[↓] {_safe_escape(self._t('status_postprocessing'))}"
                        else:
                            desc = (
                                f"[↓] {_safe_escape(self._t('downloading'))} "
                                f"[{MONOLITH_COLORS['hardware']}]{progress_data['speed']} • ETA: {progress_data['eta']}[/]"
                            )
                        progress.update(task, completed=pct, custom_bar=bar_str, description=desc)
                        time.sleep(0.1)
                except KeyboardInterrupt:
                    cancel_event.set()
                    download_thread.join(timeout=2.0)
                    self.print_color(f"\n⚠ {self._t('download_interrupted')}", "yellow")
                    return 1

                if dl_error["error"]:
                    raise dl_error["error"]

                progress.update(
                    task,
                    completed=100,
                    custom_bar=render_segmented_bar(100, 20),
                    description=f"✔ {_safe_escape(self._t('download_complete'))}",
                )
            return 0
        except Exception as exc:
            self.print_color(f"✖ Error: {exc}", "red")
            if is_youtube_auth_error(exc):
                self.print_color(f"ℹ {self._t('youtube_auth_hint')}", "yellow")
            return 1

    def show_header(self):
        """Display Monolith v2 instrument header banner."""
        if Text is None or Panel is None or Align is None:
            self.print_color(f"{self._t('title')} - {self._t('subtitle')}", "blue", bold=True)
            return
        header_text = Text()
        header_text.append("◆ MONOLITH // ", style=f"bold {MONOLITH_COLORS['accent']}")
        header_text.append(self._t("title").upper(), style=f"bold {MONOLITH_COLORS['textPrimary']}")
        header_text.append(f"  v{VERSION}", style=MONOLITH_COLORS["hardware"])

        cookie_badge = self.cookie_browser or ("file" if self.cookie_file else "none")
        telemetry = Text()
        telemetry.append("YT-DLP ", style=MONOLITH_COLORS["textMuted"])
        telemetry.append(f"{self.ytdlp_version}", style=MONOLITH_COLORS["active"] if self.ytdlp_available else MONOLITH_COLORS["danger"])
        telemetry.append("  •  FFMPEG ", style=MONOLITH_COLORS["textMuted"])
        telemetry.append("OK" if self.ffmpeg_available else "MISSING", style=MONOLITH_COLORS["active"] if self.ffmpeg_available else MONOLITH_COLORS["danger"])
        telemetry.append("  •  COOKIES ", style=MONOLITH_COLORS["textMuted"])
        telemetry.append(cookie_badge, style=MONOLITH_COLORS["hardware"])
        telemetry.append("  •  LANG ", style=MONOLITH_COLORS["textMuted"])
        telemetry.append(self.language.upper(), style=MONOLITH_COLORS["accent"])

        body = Text.assemble(header_text, "\n", telemetry)
        header_panel = Panel(
            Align.center(body),
            box=box.ROUNDED,
            border_style=CLASSIC_BORDER,
            padding=(0, 2),
        )
        self.console.print(header_panel)
        self.console.print()

    def show_menu(self):
        """Display clean classic main menu table."""
        table = Table(
            title=_safe_escape(self._t("main_menu")).upper(),
            title_style=f"bold not italic {MONOLITH_COLORS['accent']}",
            title_justify="left",
            box=box.ROUNDED,
            border_style=CLASSIC_BORDER,
            header_style=f"bold {MONOLITH_COLORS['textSecondary']}",
            padding=(0, 1),
            min_width=64,
        )
        table.add_column(self._t("option"), style=f"bold {MONOLITH_COLORS['accent']}", no_wrap=True)
        table.add_column(self._t("description"), style=MONOLITH_COLORS["textPrimary"])

        table.add_row("1", f"[{MONOLITH_COLORS['hardware']}]↓[/] {_safe_escape(self._t('download_video'))}")
        table.add_row("2", f"[{MONOLITH_COLORS['active']}]♪[/] {_safe_escape(self._t('download_audio'))}")
        table.add_row("3", f"[{MONOLITH_COLORS['accent']}]≡[/] {_safe_escape(self._t('download_playlist'))}")
        table.add_row("4", f"[{MONOLITH_COLORS['textSecondary']}]◷[/] {_safe_escape(self._t('view_history'))}")
        table.add_row("5", f"[{MONOLITH_COLORS['textSecondary']}]⚙[/] {_safe_escape(self._t('settings'))}")
        table.add_row("6", f"[{MONOLITH_COLORS['hardware']}]ℹ[/] {_safe_escape(self._t('about'))}")
        table.add_row("7", f"[{MONOLITH_COLORS['hardware']}]≣[/] {_safe_escape(self._t('bulk_download'))}")
        table.add_row("8", f"[{MONOLITH_COLORS['danger']}]✖[/] {_safe_escape(self._t('exit'))}")

        self.console.print(table)

    def _pause(self):
        """Wait for user to press Enter without crashing on EOF."""
        try:
            input(f"\n{self._t('press_enter')}")
        except (EOFError, KeyboardInterrupt):
            pass

    def download_video(self, audio_only=False):
        """Download a single video or audio track."""
        self.clear_screen()
        self.show_header()

        url = Prompt.ask(f"\n[bold {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('enter_url'))}[/]")
        if not url or not url.strip():
            self.print_color(f"✖ {self._t('no_url')}", "red")
            time.sleep(1.5)
            return

        original_url = url.strip()
        url = clean_url(original_url)

        if not is_valid_youtube_url(url):
            self.print_color(f"✖ {self._t('invalid_url')}", "red")
            time.sleep(1.5)
            return

        info = self.get_video_info(url)
        if info:
            self.show_video_info(info)
        elif self._last_info_auth_error:
            self._pause()
            return
        else:
            self.print_color(f"⚠ {self._t('fetch_fallback_warn')}", "yellow")

        if not audio_only:
            qualities = []
            if info and info.get("available_qualities"):
                qualities.append((f"★ {_safe_escape(self._t('best_quality'))}", "best"))
                for q in info["available_qualities"]:
                    h = q["height"]
                    tbr = q["tbr"]
                    if tbr > 1000:
                        bitrate_str = f"{tbr / 1000:.1f} Mbps"
                    elif tbr > 0:
                        bitrate_str = f"{int(tbr)} kbps"
                    else:
                        bitrate_str = "N/A"

                    name = f"{h}p"
                    if h == 2160:
                        name = "4K (2160p)"
                    elif h == 1440:
                        name = "2K (1440p)"
                    elif h == 1080:
                        name = "1080p FHD"
                    elif h == 720:
                        name = "720p HD"
                    qualities.append(
                        (
                            f"[{MONOLITH_COLORS['textPrimary']}]▶ {name:<11}[/] [{MONOLITH_COLORS['hardware']}]{bitrate_str}[/]",
                            str(h),
                        )
                    )
            else:
                qualities = [
                    (f"[{MONOLITH_COLORS['accent']}]★ {_safe_escape(self._t('best_quality'))}[/]", "best"),
                    (f"[{MONOLITH_COLORS['textPrimary']}]▶ 4K (2160p)[/]", "2160"),
                    (f"[{MONOLITH_COLORS['textPrimary']}]▶ 2K (1440p)[/]", "1440"),
                    (f"[{MONOLITH_COLORS['textPrimary']}]▶ 1080p[/]", "1080"),
                    (f"[{MONOLITH_COLORS['textPrimary']}]▶ 720p[/]", "720"),
                    (f"[{MONOLITH_COLORS['textPrimary']}]▶ 480p[/]", "480"),
                    (f"[{MONOLITH_COLORS['textPrimary']}]▶ 360p[/]", "360"),
                ]

            self.print_color(f"\n{self._t('select_quality')}:", "yellow", bold=True)
            for idx, (label, _) in enumerate(qualities, 1):
                self.console.print(f"  [bold {MONOLITH_COLORS['accent']}]{idx:>2}.[/] {label}", highlight=False)

            valid_choices = [str(i) for i in range(1, len(qualities) + 1)]
            choice_str = Prompt.ask(
                f"[bold {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('your_choice'))}[/]",
                choices=valid_choices,
                default="1",
            )
            quality = qualities[int(choice_str) - 1][1]
        else:
            quality = "best"

        audio_format = "mp3"
        if audio_only:
            formats = [("MP3", "mp3"), ("M4A", "m4a"), ("FLAC", "flac"), ("WAV", "wav")]
            self.print_color(f"\n{self._t('select_audio_format')}:", "yellow", bold=True)
            for idx, (label, _) in enumerate(formats, 1):
                self.console.print(
                    f"  [bold {MONOLITH_COLORS['accent']}]{idx}.[/] [{MONOLITH_COLORS['textPrimary']}]{label}[/]",
                    highlight=False,
                )

            fmt_choice = Prompt.ask(
                f"[bold {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('your_choice'))}[/]",
                choices=["1", "2", "3", "4"],
                default="1",
            )
            audio_format = formats[int(fmt_choice) - 1][1]

        confirm = Confirm.ask(f"\n[bold {MONOLITH_COLORS['active']}]{_safe_escape(self._t('start_download'))}[/]", default=True)
        if not confirm:
            self.print_color(self._t("download_cancelled"), "yellow")
            time.sleep(1)
            return

        self.print_color(f"\n[>] {self._t('saving_to')}: {self.download_path}", "cyan")
        self.console.print()
        format_type = "audio" if audio_only else "video"

        return_code = self.download_with_progress(url, format_type, quality, audio_format=audio_format)

        self.console.print()
        if return_code == 0:
            self.print_color(f"✔ {self._t('download_complete')}", "green")
            self.save_to_history(original_url, format_type, quality, info["title"] if info else "Unknown")
        else:
            self.print_color(f"✖ {self._t('download_failed')}", "red")

        self._pause()

    def download_playlist(self):
        """Download an entire playlist with deduplicated per-video progress."""
        self.clear_screen()
        self.show_header()

        url = Prompt.ask(f"\n[bold {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('enter_url'))}[/]")
        if not url or not url.strip():
            self.print_color(f"✖ {self._t('no_url')}", "red")
            time.sleep(1.5)
            return

        url = clean_url(url, preserve_playlist=True)
        if not is_valid_youtube_url(url):
            self.print_color(f"✖ {self._t('invalid_url')}", "red")
            time.sleep(1.5)
            return

        if "list=" in url and "watch?" in url:
            parsed = urllib.parse.urlparse(url)
            params = urllib.parse.parse_qs(parsed.query)
            if "list" in params:
                url = f"https://www.youtube.com/playlist?list={params['list'][0]}"

        try:
            with self.console.status(
                f"[bold {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('fetching_info'))}[/]",
                spinner="dots",
            ):
                pl_meta = self.extract_playlist_metadata(url)

            if not pl_meta:
                self.print_color(f"✖ {self._t('playlist_fetch_error')}", "red")
                time.sleep(2)
                return

            url = pl_meta["url"]
            video_count = pl_meta["count"]
            if video_count == 0:
                self.print_color(f"⚠ {self._t('playlist_empty')}", "yellow")
                time.sleep(2)
                return

            self.print_color(f"\n[≡] {self._t('playlist_count').format(video_count)}", "green")

            confirm = Confirm.ask(
                f"\n[bold {MONOLITH_COLORS['active']}]{_safe_escape(self._t('playlist_confirm').format(video_count))}[/]",
                default=False,
            )
            if not confirm:
                self.print_color(self._t("download_cancelled"), "yellow")
                time.sleep(1)
                return

            if not self.ffmpeg_available:
                self.print_color(f"⚠ {self._t('ffmpeg_missing_warn')}", "yellow")

            self.print_color(f"\n[>] {self._t('saving_to')}: {self.download_path}", "cyan")
            self.console.print()

            ydl_opts = build_ydl_opts(
                download_path=self.download_path,
                format_type="video",
                quality="best",
                ffmpeg_available=self.ffmpeg_available,
                is_playlist=True,
                cookie_browser=self.cookie_browser,
                cookie_file=self.cookie_file,
            )

            completed_ids = set()
            seen_counter = [0]
            lock = threading.Lock()
            cancel_event = threading.Event()

            def _record_completion(info_dict):
                vid_id = (info_dict or {}).get("id")
                with lock:
                    if vid_id:
                        completed_ids.add(vid_id)
                    else:
                        seen_counter[0] += 1
                        completed_ids.add(f"_anon_{seen_counter[0]}")

            def progress_hook(d):
                if cancel_event.is_set():
                    raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
                if d.get("status") == "finished" and not self.ffmpeg_available:
                    _record_completion(d.get("info_dict"))

            def postprocessor_hook(d):
                if d.get("status") == "finished":
                    _record_completion(d.get("info_dict"))

            ydl_opts["progress_hooks"] = [progress_hook]
            if self.ffmpeg_available:
                ydl_opts["postprocessor_hooks"] = [postprocessor_hook]

            with Progress(
                SpinnerColumn(spinner_name="dots12", style=MONOLITH_COLORS["accent"]),
                TextColumn("[progress.description]{task.description}"),
                TextColumn(f"[{MONOLITH_COLORS['active']}]{{task.fields[custom_bar]}}[/]"),
                TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
                console=self.console,
                transient=True,
            ) as progress:
                task = progress.add_task(
                    f"[≡] {_safe_escape(self._t('playlist_downloading'))}",
                    total=video_count,
                    custom_bar=render_segmented_bar(0, 20),
                )

                dl_error = {"error": None}

                def run_dl():
                    try:
                        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                            ydl.download([url])
                    except Exception as exc:
                        dl_error["error"] = exc

                dl_thread = threading.Thread(target=run_dl, daemon=True)
                dl_thread.start()

                try:
                    while dl_thread.is_alive():
                        with lock:
                            completed = min(len(completed_ids), video_count)
                        pct = (100.0 * completed / video_count) if video_count > 0 else 0.0
                        bar_str = render_segmented_bar(pct, 20)
                        current_idx = min(completed + 1, video_count)
                        desc = f"[≡] {_safe_escape(self._t('playlist_downloading_item').format(current_idx, video_count))}"
                        progress.update(task, completed=completed, custom_bar=bar_str, description=desc)
                        time.sleep(0.25)
                except KeyboardInterrupt:
                    cancel_event.set()
                    dl_thread.join(timeout=2.0)
                    self.print_color(f"\n⚠ {self._t('download_interrupted')}", "yellow")
                    self._pause()
                    return

                if dl_error["error"]:
                    raise dl_error["error"]

                progress.update(
                    task,
                    completed=video_count,
                    custom_bar=render_segmented_bar(100, 20),
                    description=f"✔ {_safe_escape(self._t('playlist_complete'))}",
                )

            self.console.print()
            self.print_color(f"✔ {self._t('download_complete')}", "green")
            self.save_to_history(url, "video", f"playlist ({video_count})", pl_meta["title"])
        except Exception as exc:
            self.print_color(f"\n✖ {self._t('download_failed')} {exc}", "red")
            if is_youtube_auth_error(exc):
                self.print_color(f"ℹ {self._t('youtube_auth_hint')}", "yellow")

        self._pause()

    def show_history(self):
        """Display recent download history and optionally allow clearing it."""
        self.clear_screen()
        self.show_header()

        history = self.load_history()
        if not history:
            self.print_color(f"[-] {self._t('no_history')}", "yellow")
            time.sleep(1.5)
            return

        table = Table(
            title=f"◷ {_safe_escape(self._t('history_title'))}",
            title_style=f"bold not italic {MONOLITH_COLORS['accent']}",
            title_justify="left",
            box=box.ROUNDED,
            border_style=CLASSIC_BORDER,
            header_style=f"bold {MONOLITH_COLORS['textSecondary']}",
            padding=(0, 1),
            min_width=64,
        )
        table.add_column("#", style=f"bold {MONOLITH_COLORS['accent']}", no_wrap=True)
        table.add_column(self._t("col_title"), style=MONOLITH_COLORS["textPrimary"])
        table.add_column(self._t("col_format"), style=MONOLITH_COLORS["active"])
        table.add_column(self._t("col_quality"), style=MONOLITH_COLORS["hardware"])
        table.add_column(self._t("col_date"), style=MONOLITH_COLORS["textMuted"])

        shown = history[:20]
        for idx, item in enumerate(shown, 1):
            raw_title = item.get("title") or "Unknown"
            title = raw_title[:60] + ("..." if len(raw_title) > 60 else "")
            fmt_label = f"[♪] {_safe_escape(self._t('audio_label'))}" if item.get("format") == "audio" else f"▶ {_safe_escape(self._t('video_label'))}"
            table.add_row(
                str(idx),
                _safe_escape(title),
                fmt_label,
                _safe_escape(item.get("quality", "best")),
                _safe_escape(str(item.get("timestamp", ""))[:10]),
            )

        self.console.print(table)
        self.print_color(self._t("history_showing").format(len(shown), len(history)), "dim")

        if Confirm.ask(f"\n{_safe_escape(self._t('clear_history_prompt'))}", default=False):
            self.clear_history()
            self.print_color(f"✔ {self._t('history_cleared')}", "green")
            time.sleep(1.2)
            return

        self._pause()

    def _format_cookie_status(self):
        """Return a localized summary of the active cookie source."""
        if self.cookie_browser:
            return self._t("cookie_browser_label").format(self.cookie_browser)
        if self.cookie_file:
            return self._t("cookie_file_label").format(self.cookie_file)
        return self._t("disabled")

    def configure_cookies(self):
        """Configure YouTube authentication cookies via browser or Netscape file."""
        self.clear_screen()
        self.show_header()

        self.print_color(self._t("cookie_menu_title"), "cyan", bold=True)
        self.print_color(self._t("cookie_menu_note"), "yellow")
        self.console.print()

        browsers = [("chrome", "Chrome"), ("safari", "Safari"), ("firefox", "Firefox"), ("brave", "Brave"), ("edge", "Edge")]
        self.console.print(f"  1. {_safe_escape(self._t('cookie_opt_none'))}")
        for idx, (_, label) in enumerate(browsers, 2):
            self.console.print(f"  {idx}. {label}")
        self.console.print(f"  7. {_safe_escape(self._t('cookie_opt_file'))}")

        choice = Prompt.ask(
            f"\n{_safe_escape(self._t('select_option'))}",
            choices=["1", "2", "3", "4", "5", "6", "7"],
            default="1",
        )

        if choice == "1":
            self.cookie_browser = None
            self.cookie_file = None
        elif choice in ("2", "3", "4", "5", "6"):
            self.cookie_browser = browsers[int(choice) - 2][0]
            self.cookie_file = None
        elif choice == "7":
            raw_path = Prompt.ask(f"\n{_safe_escape(self._t('cookie_file_prompt'))}")
            cookie_path = normalize_user_path(raw_path)
            if not cookie_path or not os.path.isfile(cookie_path):
                self.print_color(f"✖ {self._t('file_not_found')}", "red")
                time.sleep(1.5)
                return
            self.cookie_file = cookie_path
            self.cookie_browser = None

        self.save_config()
        self.print_color(f"✔ {self._t('cookie_saved')}", "green")
        time.sleep(1.2)

    def _format_ui_mode(self):
        """Return localized label for the active interface mode."""
        return self._t("ui_mode_monolith") if self.ui_mode == "monolith" else self._t("ui_mode_classic")

    def show_settings(self):
        """Display and interactively edit application settings in a loop."""
        while True:
            self.clear_screen()
            self.show_header()

            table = Table(
                title=f"⚙ {_safe_escape(self._t('settings'))}",
                title_style=f"bold not italic {MONOLITH_COLORS['accent']}",
                title_justify="left",
                box=box.ROUNDED,
                border_style=CLASSIC_BORDER,
                header_style=f"bold {MONOLITH_COLORS['textSecondary']}",
                padding=(0, 1),
                min_width=64,
            )
            table.add_column(self._t("property"), style=f"bold {MONOLITH_COLORS['hardware']}", no_wrap=True)
            table.add_column(self._t("value"), style=MONOLITH_COLORS["textPrimary"])

            table.add_row(self._t("download_path"), _safe_escape(self.download_path))
            ytdlp_status = (
                f"[{MONOLITH_COLORS['active']}]✔ v{_safe_escape(self.ytdlp_version)}[/]"
                if self.ytdlp_available
                else f"[{MONOLITH_COLORS['danger']}]✖ {_safe_escape(self._t('missing'))}[/]"
            )
            ffmpeg_status = (
                f"[{MONOLITH_COLORS['active']}]✔ {_safe_escape(self._t('connected'))}[/]"
                if self.ffmpeg_available
                else f"[{MONOLITH_COLORS['danger']}]✖ {_safe_escape(self._t('missing'))}[/]"
            )
            table.add_row("yt-dlp", ytdlp_status)
            table.add_row("ffmpeg", ffmpeg_status)
            table.add_row(self._t("change_lang"), _safe_escape(self._t("lang_name")))
            meta_status = (
                f"[{MONOLITH_COLORS['active']}]✔ {_safe_escape(self._t('enabled'))}[/]"
                if self.embed_metadata
                else f"[{MONOLITH_COLORS['danger']}]✖ {_safe_escape(self._t('disabled'))}[/]"
            )
            table.add_row(self._t("embed_metadata"), meta_status)
            auto_upd_status = (
                f"[{MONOLITH_COLORS['active']}]✔ {_safe_escape(self._t('enabled'))}[/]"
                if self.auto_check_updates
                else f"[{MONOLITH_COLORS['danger']}]✖ {_safe_escape(self._t('disabled'))}[/]"
            )
            table.add_row(self._t("auto_check_updates"), auto_upd_status)
            table.add_row(self._t("youtube_cookies"), _safe_escape(self._format_cookie_status()))
            table.add_row(self._t("ui_mode"), _safe_escape(self._format_ui_mode()))

            self.console.print(table)

            self.print_color(f"\n{self._t('settings_options')}:", "yellow")
            self.console.print(f"  1. {_safe_escape(self._t('change_path'))}")
            self.console.print(f"  2. {_safe_escape(self._t('check_updates'))}")
            self.console.print(f"  3. {_safe_escape(self._t('check_github'))}")
            self.console.print(f"  4. {_safe_escape(self._t('change_lang'))}")
            self.console.print(f"  5. {_safe_escape(self._t('embed_metadata'))} ({'✔' if self.embed_metadata else '✖'})")
            self.console.print(f"  6. {_safe_escape(self._t('auto_check_updates'))} ({'✔' if self.auto_check_updates else '✖'})")
            self.console.print(f"  7. {_safe_escape(self._t('youtube_cookies'))}")
            self.console.print(f"  8. {_safe_escape(self._t('ui_mode'))} ({_safe_escape(self._format_ui_mode())})")
            self.console.print(f"  9. {_safe_escape(self._t('install_system'))}")
            self.console.print(f" 10. [red]{_safe_escape(self._t('uninstall_system'))}[/red]")
            self.console.print(f" 11. {_safe_escape(self._t('back_to_menu'))}")

            choice = Prompt.ask(
                f"\n{_safe_escape(self._t('select_option'))}",
                choices=["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"],
                default="11",
            )

            if choice == "1":
                self.print_color(f"\n{self._t('current_path')}: {self.download_path}", "cyan")
                raw_path = Prompt.ask(_safe_escape(self._t("enter_new_path")), default=self.download_path)
                new_path = normalize_user_path(raw_path)
                if new_path:
                    try:
                        os.makedirs(new_path, exist_ok=True)
                    except OSError as exc:
                        self.print_color(f"✖ {self._t('error_creating_dir')}: {exc}", "red")
                        time.sleep(2)
                        continue
                    self.download_path = new_path
                    self.save_config()
                    self.print_color(f"✔ {self._t('settings_saved')}", "green")
                    time.sleep(1.2)
            elif choice == "2":
                self.check_for_updates()
            elif choice == "3":
                self.check_github_updates()
            elif choice == "4":
                self.print_color(f"\n{self._t('select_language')}:", "cyan")
                self.console.print("  1. English")
                self.console.print("  2. Русский")
                lang_choice = Prompt.ask(
                    _safe_escape(self._t("select_option")),
                    choices=["1", "2"],
                    default="1" if self.language == "en" else "2",
                )
                self.language = "en" if lang_choice == "1" else "ru"
                self.save_config()
                self.print_color(f"✔ {self._t('lang_name')}!", "green")
                time.sleep(1.2)
            elif choice == "5":
                self.embed_metadata = not self.embed_metadata
                self.save_config()
                status = self._t("enabled") if self.embed_metadata else self._t("disabled")
                self.print_color(f"✔ {self._t('embed_metadata_toggled').format(status)}", "green")
                time.sleep(1.2)
            elif choice == "6":
                self.auto_check_updates = not self.auto_check_updates
                self.save_config()
                status = self._t("enabled") if self.auto_check_updates else self._t("disabled")
                self.print_color(f"✔ {self._t('auto_check_updates_toggled').format(status)}", "green")
                time.sleep(1.2)
            elif choice == "7":
                self.configure_cookies()
            elif choice == "8":
                self.print_color(f"\n{self._t('ui_mode')}:", "cyan")
                self.console.print(f"  1. {_safe_escape(self._t('ui_mode_classic'))}")
                self.console.print(f"  2. {_safe_escape(self._t('ui_mode_monolith'))}")
                ui_choice = Prompt.ask(
                    _safe_escape(self._t("select_option")),
                    choices=["1", "2"],
                    default="1" if self.ui_mode == "classic" else "2",
                )
                new_ui = "classic" if ui_choice == "1" else "monolith"
                self.ui_mode = new_ui
                self.save_config()
                self.print_color(f"✔ {self._t('ui_mode_switched').format(self._format_ui_mode())}", "green")
                time.sleep(0.8)
                if new_ui == "monolith":
                    self._switch_ui_requested = "monolith"
                    return
            elif choice == "9":
                self.install_to_system()
            elif choice == "10":
                self.uninstall_from_system()
            elif choice == "11":
                return

    def install_to_system(self, dest_path="/usr/local/bin/youtube", script_path=None):
        """Install the script globally via symlink using realpath to avoid symlink loops."""
        self.clear_screen()
        self.show_header()

        if os.name == "nt":
            self.print_color(f"ℹ {self._t('windows_install_unsupported')}", "yellow")
            self._pause()
            return

        resolved_script = os.path.realpath(script_path or __file__)
        self.print_color(f"★ {self._t('install_system')}: {dest_path}", "yellow")

        try:
            os.chmod(resolved_script, 0o755)
            dest_parent = os.path.dirname(dest_path)
            if dest_parent and not os.path.exists(dest_parent):
                os.makedirs(dest_parent, exist_ok=True)

            if os.path.lexists(dest_path):
                if os.path.islink(dest_path) and os.path.realpath(dest_path) == resolved_script:
                    self.print_color(f"\n✔ {self._t('already_installed')}", "green")
                    time.sleep(1.5)
                    return
                try:
                    os.remove(dest_path)
                except PermissionError:
                    self.print_color(
                        f"\n✖ {self._t('install_fail')}\nsudo ln -sf {resolved_script} {dest_path}",
                        "red",
                    )
                    self._pause()
                    return

            os.symlink(resolved_script, dest_path)
            self.print_color(f"\n✔ {self._t('install_success')}", "green")
        except PermissionError:
            self.print_color(
                f"\n✖ {self._t('install_fail')}\nsudo ln -sf {resolved_script} {dest_path}",
                "red",
            )
        except Exception as exc:
            self.print_color(f"\n✖ Error: {exc}", "red")

        self._pause()

    def uninstall_from_system(self):
        """Uninstall global symlinks and optionally remove ~/.ytdl data."""
        self.clear_screen()
        self.show_header()

        candidate_links = [
            "/usr/local/bin/youtube",
            os.path.join(os.path.expanduser("~"), ".local", "bin", "youtube"),
        ]
        script_dir = os.path.join(os.path.expanduser("~"), ".ytdl", "bin")
        found_links = [p for p in candidate_links if os.path.lexists(p)]

        if not found_links and not os.path.exists(script_dir):
            self.print_color(f"\n[-] {self._t('uninstall_not_installed')}", "yellow")
            self._pause()
            return

        if not Confirm.ask(f"\n[bold red]{_safe_escape(self._t('uninstall_confirm'))}[/bold red]", default=False):
            return

        for link_path in found_links:
            try:
                try:
                    os.remove(link_path)
                except PermissionError:
                    subprocess.run(["sudo", "rm", link_path], check=True)
                self.print_color(f"✔ {self._t('removed_item').format(link_path)}", "green")
            except Exception as exc:
                self.print_color(f"✖ {self._t('remove_failed').format(link_path, exc)}", "red")

        running_real = os.path.realpath(__file__)
        removed_self = False
        if os.path.exists(script_dir):
            try:
                removed_self = running_real.startswith(os.path.realpath(script_dir) + os.sep)
                shutil.rmtree(script_dir)
                self.print_color(f"✔ {self._t('removed_item').format(script_dir)}", "green")
            except Exception as exc:
                self.print_color(f"✖ {self._t('remove_failed').format(script_dir, exc)}", "red")

        if os.path.exists(self.config_dir) and Confirm.ask(
            f"\n{_safe_escape(self._t('uninstall_data_prompt'))}", default=False
        ):
            try:
                shutil.rmtree(self.config_dir)
                self.print_color(f"✔ {self._t('removed_item').format(self.config_dir)}", "green")
            except Exception as exc:
                self.print_color(f"✖ {self._t('remove_failed').format(self.config_dir, exc)}", "red")

        self.print_color(f"\n✔ {self._t('uninstall_success')}", "green")
        if removed_self:
            sys.exit(0)
        self._pause()

    def _display_module_updates(self, updates):
        """Render available Python module updates as a Rich table or plain list."""
        if Table is not None and box is not None:
            table = Table(
                title=f"! {_safe_escape(self._t('updates_available'))}",
                title_style=f"bold not italic {MONOLITH_COLORS['accent']}",
                title_justify="left",
                box=box.ROUNDED,
                border_style=CLASSIC_BORDER,
                header_style=f"bold {MONOLITH_COLORS['textSecondary']}",
                padding=(0, 1),
                min_width=64,
            )
            table.add_column(self._t("col_package"), style=f"bold {MONOLITH_COLORS['hardware']}")
            table.add_column(self._t("col_current"), style=MONOLITH_COLORS["textSecondary"])
            table.add_column(self._t("col_latest"), style=f"bold {MONOLITH_COLORS['active']}")

            for pkg, (current, latest) in updates.items():
                table.add_row(pkg, _safe_escape(current), _safe_escape(latest))

            self.console.print(table)
        else:
            self.print_color(f"\n[!] {self._t('updates_available')}:", "yellow", bold=True)
            for pkg, (current, latest) in updates.items():
                self.print_color(f"  • {pkg}: {current} -> {latest}", "cyan")

    def check_startup_updates(self):
        """Automatically check for app and library updates at startup."""
        if not self.auto_check_updates:
            return

        def _fetch_all():
            with ThreadPoolExecutor(max_workers=2) as pool:
                app_future = pool.submit(fetch_app_update, STARTUP_UPDATE_TIMEOUT)
                mod_future = pool.submit(fetch_module_updates, STARTUP_UPDATE_TIMEOUT, True)

                try:
                    remote_version, app_content = app_future.result()
                except Exception:
                    remote_version, app_content = None, None

                try:
                    module_updates = mod_future.result()
                except Exception:
                    module_updates = {}

            return remote_version, app_content, module_updates

        if hasattr(self.console, "status"):
            with self.console.status(
                f"[bold yellow]{_safe_escape(self._t('checking_startup_updates'))}[/bold yellow]",
                spinner="dots",
            ):
                remote_version, app_content, module_updates = _fetch_all()
        else:
            remote_version, app_content, module_updates = _fetch_all()

        has_app_update = bool(
            remote_version
            and app_content
            and parse_version(remote_version) > parse_version(VERSION)
        )
        if not has_app_update and not module_updates:
            return

        if has_app_update:
            self.print_color(f"\n[!] {self._t('app_update_available').format(remote_version)}", "yellow", bold=True)
            if Confirm.ask(f"\n{_safe_escape(self._t('update_app_prompt'))}", default=True):
                self.apply_app_update(app_content)

        if module_updates:
            self._display_module_updates(module_updates)
            if Confirm.ask(f"\n{_safe_escape(self._t('install_updates_prompt'))}", default=True):
                self.apply_updates(list(module_updates.keys()))

    def check_for_updates(self):
        """Check PyPI directly for updates to managed Python dependencies."""
        self.clear_screen()
        self.show_header()
        self.print_color(f"★ {self._t('checking_updates')}", "yellow")

        try:
            updates = fetch_module_updates(timeout=10, ignore_errors=False)

            if not updates:
                self.print_color(f"\n✔ {self._t('up_to_date')}", "green")
                time.sleep(1.5)
                return

            self._display_module_updates(updates)
            if Confirm.ask(f"\n{_safe_escape(self._t('install_updates_prompt'))}", default=True):
                self.apply_updates(list(updates.keys()))
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, ssl.SSLError):
                self.print_color(f"\n✖ {self._t('ssl_cert_hint')}", "red")
            else:
                self.print_color(f"\n✖ {self._t('updating_libs_check_error')}: {exc}", "red")
            time.sleep(2.5)
        except Exception as exc:
            self.print_color(f"\n✖ {self._t('updating_libs_check_error')}: {exc}", "red")
            time.sleep(2.5)

    def apply_updates(self, packages):
        """Upgrade outdated packages via pip and restart."""
        self.print_color(f"\n[>] {self._t('updating_libs')}", "cyan")
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "--upgrade"] + packages)
            self.print_color(f"\n✔ {self._t('updates_installed')}", "green")
            self.print_color(self._t("restarting"), "yellow")
            time.sleep(1.5)
            os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception as exc:
            self.print_color(f"\n✖ {exc}", "red")
            self.print_color(self._t("pep668_hint"), "yellow")
            self._pause()

    def check_github_updates(self):
        """Check GitHub Releases (falling back to main) using verified TLS."""
        self.clear_screen()
        self.show_header()
        self.print_color(f"★ {self._t('checking_updates')}", "yellow")

        try:
            remote_version, content = fetch_app_update(timeout=10)
            if not remote_version:
                self.print_color(f"\n✖ {self._t('parse_version_error')}", "red")
                time.sleep(2)
                return

            if parse_version(remote_version) > parse_version(VERSION):
                self.print_color(f"\n[!] {self._t('app_update_available').format(remote_version)}", "yellow", bold=True)
                if Confirm.ask(f"\n{_safe_escape(self._t('update_app_prompt'))}", default=True):
                    self.apply_app_update(content)
            else:
                self.print_color(f"\n✔ {self._t('app_up_to_date')}", "green")
                time.sleep(2)
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, ssl.SSLError):
                self.print_color(f"\n✖ {self._t('ssl_cert_hint')}", "red")
            else:
                self.print_color(f"\n✖ {self._t('github_error')}: {exc}", "red")
            time.sleep(3)
        except Exception as exc:
            self.print_color(f"\n✖ {self._t('github_error')}: {exc}", "red")
            time.sleep(3)

    def apply_app_update(self, content):
        """Validate Python syntax/header, atomically write update, and restart."""
        self.print_color(f"\n[>] {self._t('updating_app')}", "cyan")
        try:
            if not content.lstrip("\ufeff").startswith("#!/usr/bin/env python3"):
                raise ValueError(self._t("update_validation_error"))
            compile(content, "ytdownloader.py", "exec")

            script_path = os.path.realpath(__file__)
            atomic_write_text(script_path, content, encoding="utf-8", preserve_mode=True)

            self.print_color(f"\n✔ {self._t('app_updated')}", "green")
            self.print_color(self._t("restarting"), "yellow")
            time.sleep(1.5)
            os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception as exc:
            self.print_color(f"\n✖ {exc}", "red")
            self._pause()

    def show_about(self):
        """Show application details and dependency info."""
        self.clear_screen()
        self.show_header()

        self.console.print(
            Panel(
                _safe_escape(self._t("about_text")),
                title=f"[bold not italic {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('about'))}[/]",
                title_align="left",
                box=box.ROUNDED,
                border_style=CLASSIC_BORDER,
                padding=(0, 2),
            )
        )
        self._pause()

    def download_bulk(self):
        """Batch download URLs from a UTF-8 text file."""
        self.clear_screen()
        self.show_header()

        self.print_color(self._t("bulk_file_prompt"), "cyan")
        raw_path = Prompt.ask(f"\n[bold {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('file_path'))}[/]")
        filepath = normalize_user_path(raw_path)

        if not filepath or not os.path.isfile(filepath):
            self.print_color(f"✖ {self._t('file_not_found')}", "red")
            time.sleep(2)
            return

        try:
            with open(filepath, "r", encoding="utf-8") as handle:
                urls = [line.strip() for line in handle if line.strip() and not line.lstrip().startswith("#")]
        except OSError as exc:
            self.print_color(f"✖ {self._t('bulk_read_error')}: {exc}", "red")
            time.sleep(2)
            return

        if not urls:
            self.print_color(f"⚠ {self._t('bulk_no_urls')}", "yellow")
            time.sleep(2)
            return

        self.print_color(self._t("bulk_found_urls").format(len(urls)), "green")

        self.print_color(f"\n{self._t('bulk_select_format')}:", "cyan")
        self.console.print(f"  1. ▶ {_safe_escape(self._t('bulk_video_best'))}")
        self.console.print(f"  2. [♪] {_safe_escape(self._t('bulk_audio_mp3'))}")

        choice = Prompt.ask(self._t("your_choice"), choices=["1", "2"], default="1")
        format_type = "audio" if choice == "2" else "video"

        succeeded = 0
        failed = 0
        skipped = 0

        for idx, raw_url in enumerate(urls, 1):
            self.print_color("\n" + "=" * 45, "cyan")
            self.print_color(self._t("bulk_processing").format(idx, len(urls), raw_url), "blue", bold=True)
            cleaned = clean_url(raw_url)
            if not is_valid_youtube_url(cleaned):
                self.print_color(f"✖ {self._t('invalid_url')}", "red")
                skipped += 1
                continue

            rc = self.download_with_progress(cleaned, format_type, "best", audio_format="mp3")
            if rc == 0:
                succeeded += 1
                self.save_to_history(raw_url, format_type, "best", raw_url)
            else:
                failed += 1

        self.print_color(f"\n✔ {self._t('bulk_summary').format(succeeded, failed, skipped)}", "green")
        self._pause()

    def run(self):
        """Run the main interactive menu loop."""
        self._switch_ui_requested = None
        if not self._startup_checked:
            self._startup_checked = True
            self.clear_screen()
            self.show_header()
            self.check_startup_updates()

        while True:
            self.clear_screen()
            self.show_header()
            self.show_menu()

            try:
                choice = Prompt.ask(
                    f"\n[bold {MONOLITH_COLORS['accent']}]{_safe_escape(self._t('select_option'))}[/]",
                    choices=["1", "2", "3", "4", "5", "6", "7", "8"],
                    default="1",
                )
            except (EOFError, KeyboardInterrupt):
                self.print_color(f"\n\n👋 {self._t('confirm_exit')}", "green")
                return None

            if choice == "1":
                self.download_video(audio_only=False)
            elif choice == "2":
                self.download_video(audio_only=True)
            elif choice == "3":
                self.download_playlist()
            elif choice == "4":
                self.show_history()
            elif choice == "5":
                self.show_settings()
                if self._switch_ui_requested:
                    target = self._switch_ui_requested
                    self._switch_ui_requested = None
                    return ("switch_ui", target)
            elif choice == "6":
                self.show_about()
            elif choice == "7":
                self.download_bulk()
            elif choice == "8":
                self.print_color(f"\n👋 {self._t('confirm_exit')}", "green")
                return None


def _create_monolith_tui_app(backend):
    """Lazily import Textual and build the full-screen Monolith v2 TUI app."""
    from textual.app import App
    from textual.containers import Horizontal, Vertical, VerticalScroll
    from textual.widgets import (
        Button,
        ContentSwitcher,
        DataTable,
        Input,
        RichLog,
        Select,
        Static,
        Switch,
    )

    class MonolithYTApp(App):
        """Full-screen Monolith v2 instrument UI for YouTube Downloader."""

        CSS = get_monolith_textual_css()
        TITLE = f"MONOLITH // YT-DOWNLOADER v{VERSION}"
        BINDINGS = [
            ("f1", "switch_view('view-video')", "Video"),
            ("f2", "switch_view('view-audio')", "Audio"),
            ("f3", "switch_view('view-playlist')", "Playlist"),
            ("f4", "switch_view('view-bulk')", "Bulk"),
            ("f5", "switch_view('view-history')", "History"),
            ("f6", "switch_view('view-settings')", "Settings"),
            ("f7", "switch_view('view-about')", "About"),
            ("ctrl+l", "toggle_console", "Console"),
            ("ctrl+q", "quit_app", "Quit"),
        ]

        NAV_ITEMS = (
            ("view-video", "nav-video", "tui_nav_video"),
            ("view-audio", "nav-audio", "tui_nav_audio"),
            ("view-playlist", "nav-playlist", "tui_nav_playlist"),
            ("view-bulk", "nav-bulk", "tui_nav_bulk"),
            ("view-history", "nav-history", "tui_nav_history"),
            ("view-settings", "nav-settings", "tui_nav_settings"),
            ("view-about", "nav-about", "tui_nav_about"),
        )

        def __init__(self, dl_backend):
            super().__init__()
            self.backend = dl_backend
            self.current_view = "view-video"
            self.job_running = False
            self.cancel_event = threading.Event()
            self.speed_samples = []
            self.video_info_cache = None
            self.audio_info_cache = None
            self.playlist_meta_cache = None
            self.pending_app_update = None
            self.pending_module_updates = {}

        def _t(self, key):
            return self.backend._t(key)

        def _telemetry_summary(self):
            c = MONOLITH_COLORS
            cookie_badge = self.backend.cookie_browser or ("file" if self.backend.cookie_file else "none")
            ff_color = c["active"] if self.backend.ffmpeg_available else c["danger"]
            ff_badge = "OK" if self.backend.ffmpeg_available else "MISSING"
            return (
                f"[{c['active']}]●[/] [{c['textMuted']}]YT-DLP[/] [{c['textPrimary']}]{_safe_escape(self.backend.ytdlp_version)}[/]   "
                f"[{ff_color}]●[/] [{c['textMuted']}]FFMPEG[/] [{ff_color}]{ff_badge}[/]   "
                f"[{c['hardware']}]●[/] [{c['textMuted']}]COOKIES[/] [{c['hardware']}]{_safe_escape(cookie_badge)}[/]   "
                f"[{c['textMuted']}]LANG[/] [{c['accent']}]{_safe_escape(self.backend.language.upper())}[/]"
            )

        def compose(self):
            with Horizontal(id="telemetry-bar"):
                yield Static(f"◆ MONOLITH // YT-DOWNLOADER v{VERSION}", classes="telemetry-title")
                yield Static(self._telemetry_summary(), id="telemetry-pill", classes="telemetry-pill")

            with Horizontal(id="workspace-body"):
                with Vertical(id="sidebar"):
                    yield Static(self._t("tui_nav_operations"), id="nav-ops-title", classes="nav-section-title")
                    for view_id, btn_id, label_key in self.NAV_ITEMS:
                        classes = "nav-btn nav-active" if view_id == "view-video" else "nav-btn"
                        yield Button(self._t(label_key), id=btn_id, classes=classes)
                    yield Static("", id="sidebar-spacer")
                    yield Static(
                        f"{self.backend.download_path}\n{self._t('tui_shortcuts_hint')}",
                        id="sidebar-footer",
                    )

                with Vertical(id="main-area"):
                    with Horizontal(id="update-banner", classes="hidden"):
                        yield Static("", id="update-banner-text")
                        yield Button(self._t("tui_apply_app_update"), id="btn-apply-app-upd", classes="btn-primary hidden")
                        yield Button(self._t("tui_apply_lib_updates"), id="btn-apply-lib-upd", classes="btn-success hidden")

                    with ContentSwitcher(id="main-switcher", initial="view-video"):
                        # 1. Video view
                        with VerticalScroll(id="view-video", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("download_video").upper(), id="lbl-video-heading", classes="section-heading")
                                yield Static(self._t("enter_url"), id="lbl-video-url", classes="field-label")
                                with Horizontal(classes="url-row"):
                                    yield Input(placeholder="https://www.youtube.com/watch?v=...", id="video-url-input")
                                    yield Button(self._t("tui_btn_fetch"), id="btn-video-fetch")
                                yield Static(self._t("select_quality"), id="lbl-video-quality", classes="field-label")
                                yield Select(
                                    [(self._t("best_quality"), "best"), ("4K (2160p)", "2160"), ("1080p", "1080"), ("720p", "720")],
                                    value="best",
                                    allow_blank=False,
                                    id="video-quality-select",
                                )
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("tui_btn_download"), id="btn-video-download", classes="btn-primary")
                                    yield Button(self._t("tui_btn_cancel"), id="btn-video-cancel", classes="btn-danger", disabled=True)
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("video_info").upper(), id="lbl-video-info-head", classes="section-heading")
                                yield Static("—", id="video-info-title", classes="info-title")
                                with Horizontal(classes="metric-grid"):
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_channel").upper(), id="lbl-v-m-ch", classes="metric-k")
                                        yield Static("—", id="video-m-channel", classes="metric-v-hw")
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_duration").upper(), id="lbl-v-m-dur", classes="metric-k")
                                        yield Static("—", id="video-m-duration", classes="metric-v-accent")
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_views").upper(), id="lbl-v-m-views", classes="metric-k")
                                        yield Static("—", id="video-m-views", classes="metric-v-active")
                                    with Vertical(classes="metric-tile-last"):
                                        yield Static(self._t("col_upload_date").upper(), id="lbl-v-m-date", classes="metric-k")
                                        yield Static("—", id="video-m-date", classes="metric-v-primary")

                        # 2. Audio view
                        with VerticalScroll(id="view-audio", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("download_audio").upper(), id="lbl-audio-heading", classes="section-heading")
                                yield Static(self._t("enter_url"), id="lbl-audio-url", classes="field-label")
                                with Horizontal(classes="url-row"):
                                    yield Input(placeholder="https://www.youtube.com/watch?v=...", id="audio-url-input")
                                    yield Button(self._t("tui_btn_fetch"), id="btn-audio-fetch")
                                yield Static(self._t("select_audio_format"), id="lbl-audio-fmt", classes="field-label")
                                yield Select(
                                    [("MP3", "mp3"), ("M4A", "m4a"), ("FLAC", "flac"), ("WAV", "wav")],
                                    value="mp3",
                                    allow_blank=False,
                                    id="audio-format-select",
                                )
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("tui_btn_download"), id="btn-audio-download", classes="btn-primary")
                                    yield Button(self._t("tui_btn_cancel"), id="btn-audio-cancel", classes="btn-danger", disabled=True)
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("video_info").upper(), id="lbl-audio-info-head", classes="section-heading")
                                yield Static("—", id="audio-info-title", classes="info-title")
                                with Horizontal(classes="metric-grid"):
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_channel").upper(), id="lbl-a-m-ch", classes="metric-k")
                                        yield Static("—", id="audio-m-channel", classes="metric-v-hw")
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_duration").upper(), id="lbl-a-m-dur", classes="metric-k")
                                        yield Static("—", id="audio-m-duration", classes="metric-v-accent")
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_views").upper(), id="lbl-a-m-views", classes="metric-k")
                                        yield Static("—", id="audio-m-views", classes="metric-v-active")
                                    with Vertical(classes="metric-tile-last"):
                                        yield Static(self._t("col_upload_date").upper(), id="lbl-a-m-date", classes="metric-k")
                                        yield Static("—", id="audio-m-date", classes="metric-v-primary")

                        # 3. Playlist view
                        with VerticalScroll(id="view-playlist", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("download_playlist").upper(), id="lbl-pl-heading", classes="section-heading")
                                yield Static(self._t("enter_url"), id="lbl-pl-url", classes="field-label")
                                with Horizontal(classes="url-row"):
                                    yield Input(placeholder="https://www.youtube.com/playlist?list=...", id="pl-url-input")
                                    yield Button(self._t("tui_btn_inspect"), id="btn-pl-inspect")
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("tui_btn_download"), id="btn-pl-download", classes="btn-primary")
                                    yield Button(self._t("tui_btn_cancel"), id="btn-pl-cancel", classes="btn-danger", disabled=True)
                                yield Static("—", id="pl-info-box", classes="muted-note")

                        # 4. Bulk view
                        with VerticalScroll(id="view-bulk", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("bulk_download").upper(), id="lbl-bulk-heading", classes="section-heading")
                                yield Static(self._t("bulk_file_prompt"), id="lbl-bulk-prompt", classes="muted-note")
                                yield Input(placeholder="/path/to/urls.txt", id="bulk-path-input")
                                yield Static(self._t("bulk_select_format"), id="lbl-bulk-fmt", classes="field-label")
                                yield Select(
                                    [(self._t("bulk_video_best"), "video"), (self._t("bulk_audio_mp3"), "audio")],
                                    value="video",
                                    allow_blank=False,
                                    id="bulk-format-select",
                                )
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("tui_btn_start_bulk"), id="btn-bulk-start", classes="btn-primary")
                                    yield Button(self._t("tui_btn_cancel"), id="btn-bulk-cancel", classes="btn-danger", disabled=True)
                                yield Static("—", id="bulk-status-box", classes="muted-note")

                        # 5. History view
                        with VerticalScroll(id="view-history", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("history_title").upper(), id="lbl-hist-heading", classes="section-heading")
                                yield DataTable(id="history-table")
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("tui_btn_refresh"), id="btn-hist-refresh")
                                    yield Button(self._t("tui_btn_clear_history"), id="btn-hist-clear", classes="btn-danger")

                        # 6. Settings view
                        with VerticalScroll(id="view-settings", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("settings").upper(), id="lbl-set-heading", classes="section-heading")
                                yield Static(self._t("download_path"), id="lbl-set-path", classes="field-label")
                                with Horizontal(classes="url-row"):
                                    yield Input(value=self.backend.download_path, id="settings-path-input")
                                    yield Button(self._t("tui_btn_save"), id="btn-set-save-path", classes="btn-primary")

                            with Vertical(classes="panel-card"):
                                yield Static(self._t("ui_mode"), id="lbl-set-ui-mode", classes="field-label")
                                yield Select(
                                    [
                                        (self._t("ui_mode_classic"), "classic"),
                                        (self._t("ui_mode_monolith"), "monolith"),
                                    ],
                                    value=self.backend.ui_mode,
                                    allow_blank=False,
                                    id="settings-ui-mode-select",
                                )
                                yield Static(self._t("change_lang"), id="lbl-set-lang", classes="field-label")
                                yield Select(
                                    [("English", "en"), ("Русский", "ru")],
                                    value=self.backend.language,
                                    allow_blank=False,
                                    id="settings-lang-select",
                                )
                                with Horizontal(classes="switch-row"):
                                    yield Static(self._t("embed_metadata"), id="lbl-set-meta", classes="switch-label")
                                    yield Switch(value=self.backend.embed_metadata, id="switch-embed-meta")
                                with Horizontal(classes="switch-row"):
                                    yield Static(self._t("auto_check_updates"), id="lbl-set-autoupd", classes="switch-label")
                                    yield Switch(value=self.backend.auto_check_updates, id="switch-auto-upd")

                            with Vertical(classes="panel-card"):
                                yield Static(self._t("youtube_cookies").upper(), id="lbl-set-cookie-head", classes="section-heading")
                                yield Static(self._t("cookie_menu_note"), id="lbl-set-cookie-note", classes="muted-note")
                                yield Static(self._t("tui_select_browser"), id="lbl-set-cookie-src", classes="field-label")
                                initial_cookie_src = (
                                    self.backend.cookie_browser
                                    if self.backend.cookie_browser
                                    else ("file" if self.backend.cookie_file else "none")
                                )
                                yield Select(
                                    [
                                        (self._t("cookie_opt_none"), "none"),
                                        ("Chrome", "chrome"),
                                        ("Safari", "safari"),
                                        ("Firefox", "firefox"),
                                        ("Brave", "brave"),
                                        ("Edge", "edge"),
                                        (self._t("cookie_opt_file"), "file"),
                                    ],
                                    value=initial_cookie_src,
                                    allow_blank=False,
                                    id="settings-cookie-select",
                                )
                                yield Input(
                                    value=self.backend.cookie_file or "",
                                    placeholder="/path/to/cookies.txt",
                                    id="settings-cookie-file",
                                )
                                yield Button(self._t("tui_btn_save"), id="btn-set-save-cookies", classes="btn-primary")

                            with Vertical(classes="panel-card"):
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("check_updates"), id="btn-check-libs")
                                    yield Button(self._t("check_github"), id="btn-check-app")
                                    yield Button(self._t("install_system"), id="btn-install-sys", classes="btn-success")

                        # 7. About view
                        with VerticalScroll(id="view-about", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("about").upper(), id="lbl-about-heading", classes="section-heading")
                                yield Static(self._t("about_text"), id="about-body", classes="muted-note")

            with Vertical(id="bottom-dock"):
                with Horizontal(id="progress-strip"):
                    yield Static(f"● {self._t('tui_status_idle')}", id="progress-status")
                    yield Static(render_segmented_bar(0, 30), id="progress-bar")
                    yield Static("0%  •  N/A  •  ETA: N/A", id="progress-meta")
                    yield Static(render_sparkline([], 24), id="progress-spark")
                    yield Button(self._t("tui_btn_toggle_log"), id="btn-toggle-console")
                yield RichLog(id="console-drawer", wrap=True, highlight=False, markup=False)

        def on_mount(self):
            table = self.query_one("#history-table", DataTable)
            table.add_columns("#", self._t("col_title"), self._t("col_format"), self._t("col_quality"), self._t("col_date"))
            self._populate_history_table()
            self._log(f"MONOLITH // YT-DOWNLOADER v{VERSION} ready ({self.backend.download_path})")
            if self.backend.auto_check_updates:
                threading.Thread(target=self._run_startup_check_worker, daemon=True).start()

        def _log(self, msg):
            ts = datetime.now().strftime("%H:%M:%S")
            self.query_one("#console-drawer", RichLog).write(f"[{ts}] {msg}")

        def _refresh_telemetry(self):
            self.query_one("#telemetry-pill", Static).update(self._telemetry_summary())
            self.query_one("#sidebar-footer", Static).update(
                f"{self.backend.download_path}\n{self._t('tui_shortcuts_hint')}"
            )

        def _set_job_state(self, running):
            self.job_running = running
            for start_id in (
                "#btn-video-fetch",
                "#btn-video-download",
                "#btn-audio-fetch",
                "#btn-audio-download",
                "#btn-pl-inspect",
                "#btn-pl-download",
                "#btn-bulk-start",
            ):
                self.query_one(start_id, Button).disabled = running
            for cancel_id in ("#btn-video-cancel", "#btn-audio-cancel", "#btn-pl-cancel", "#btn-bulk-cancel"):
                self.query_one(cancel_id, Button).disabled = not running

        def _update_progress_strip(self, status_key, pct, speed_str, eta_str, speed_bytes=None):
            if speed_bytes is not None and speed_bytes > 0:
                self.speed_samples.append(speed_bytes)
                if len(self.speed_samples) > 24:
                    self.speed_samples = self.speed_samples[-24:]
            status_widget = self.query_one("#progress-status", Static)
            for cls in ("status-idle", "status-fetching", "status-downloading", "status-complete", "status-error", "status-cancelled"):
                status_widget.remove_class(cls)
            cls_map = {
                "tui_status_idle": "status-idle",
                "tui_status_fetching": "status-fetching",
                "tui_status_downloading": "status-downloading",
                "tui_status_complete": "status-complete",
                "tui_status_error": "status-error",
                "tui_status_cancelled": "status-cancelled",
            }
            status_widget.add_class(cls_map.get(status_key, "status-idle"))
            status_widget.update(f"● {self._t(status_key)}")
            self.query_one("#progress-bar", Static).update(render_segmented_bar(pct, 30))
            self.query_one("#progress-meta", Static).update(f"{pct:3.0f}%  •  {speed_str}  •  ETA: {eta_str}")
            self.query_one("#progress-spark", Static).update(render_sparkline(self.speed_samples, 24))

        def _populate_history_table(self):
            table = self.query_one("#history-table", DataTable)
            table.clear(columns=False)
            for idx, item in enumerate(self.backend.load_history()[:50], 1):
                raw_title = item.get("title") or "Unknown"
                title = raw_title[:52] + ("..." if len(raw_title) > 52 else "")
                fmt_label = self._t("audio_label") if item.get("format") == "audio" else self._t("video_label")
                table.add_row(
                    str(idx),
                    title,
                    fmt_label,
                    str(item.get("quality", "best")),
                    str(item.get("timestamp", ""))[:10],
                )

        def _apply_language_labels(self):
            for view_id, btn_id, label_key in self.NAV_ITEMS:
                self.query_one(f"#{btn_id}", Button).label = self._t(label_key)
            self.query_one("#nav-ops-title", Static).update(self._t("tui_nav_operations"))
            self.query_one("#lbl-video-heading", Static).update(self._t("download_video").upper())
            self.query_one("#lbl-audio-heading", Static).update(self._t("download_audio").upper())
            self.query_one("#lbl-pl-heading", Static).update(self._t("download_playlist").upper())
            self.query_one("#lbl-bulk-heading", Static).update(self._t("bulk_download").upper())
            self.query_one("#lbl-hist-heading", Static).update(self._t("history_title").upper())
            self.query_one("#lbl-set-heading", Static).update(self._t("settings").upper())
            self.query_one("#lbl-about-heading", Static).update(self._t("about").upper())
            self.query_one("#about-body", Static).update(self._t("about_text"))
            self.query_one("#btn-video-fetch", Button).label = self._t("tui_btn_fetch")
            self.query_one("#btn-video-download", Button).label = self._t("tui_btn_download")
            self.query_one("#btn-video-cancel", Button).label = self._t("tui_btn_cancel")
            self.query_one("#btn-audio-fetch", Button).label = self._t("tui_btn_fetch")
            self.query_one("#btn-audio-download", Button).label = self._t("tui_btn_download")
            self.query_one("#btn-audio-cancel", Button).label = self._t("tui_btn_cancel")
            self.query_one("#btn-pl-inspect", Button).label = self._t("tui_btn_inspect")
            self.query_one("#btn-pl-download", Button).label = self._t("tui_btn_download")
            self.query_one("#btn-pl-cancel", Button).label = self._t("tui_btn_cancel")
            self.query_one("#btn-bulk-start", Button).label = self._t("tui_btn_start_bulk")
            self.query_one("#btn-bulk-cancel", Button).label = self._t("tui_btn_cancel")
            self.query_one("#btn-hist-refresh", Button).label = self._t("tui_btn_refresh")
            self.query_one("#btn-hist-clear", Button).label = self._t("tui_btn_clear_history")
            self.query_one("#btn-set-save-path", Button).label = self._t("tui_btn_save")
            self.query_one("#btn-set-save-cookies", Button).label = self._t("tui_btn_save")
            self.query_one("#btn-check-libs", Button).label = self._t("check_updates")
            self.query_one("#btn-check-app", Button).label = self._t("check_github")
            self.query_one("#btn-install-sys", Button).label = self._t("install_system")
            self.query_one("#btn-toggle-console", Button).label = self._t("tui_btn_toggle_log")
            self.query_one("#lbl-set-path", Static).update(self._t("download_path"))
            self.query_one("#lbl-set-ui-mode", Static).update(self._t("ui_mode"))
            self.query_one("#lbl-set-lang", Static).update(self._t("change_lang"))
            self.query_one("#lbl-set-meta", Static).update(self._t("embed_metadata"))
            self.query_one("#lbl-set-autoupd", Static).update(self._t("auto_check_updates"))
            self.query_one("#lbl-set-cookie-head", Static).update(self._t("youtube_cookies").upper())
            self.query_one("#lbl-set-cookie-note", Static).update(self._t("cookie_menu_note"))
            self.query_one("#lbl-set-cookie-src", Static).update(self._t("tui_select_browser"))
            for prefix in ("v", "a"):
                self.query_one(f"#lbl-{prefix}-m-ch", Static).update(self._t("col_channel").upper())
                self.query_one(f"#lbl-{prefix}-m-dur", Static).update(self._t("col_duration").upper())
                self.query_one(f"#lbl-{prefix}-m-views", Static).update(self._t("col_views").upper())
                self.query_one(f"#lbl-{prefix}-m-date", Static).update(self._t("col_upload_date").upper())
            self._refresh_telemetry()

        def action_switch_view(self, view_id):
            self.current_view = view_id
            self.query_one("#main-switcher", ContentSwitcher).current = view_id
            for v_id, btn_id, _ in self.NAV_ITEMS:
                btn = self.query_one(f"#{btn_id}", Button)
                if v_id == view_id:
                    btn.add_class("nav-active")
                else:
                    btn.remove_class("nav-active")
            if view_id == "view-history":
                self._populate_history_table()

        def action_toggle_console(self):
            drawer = self.query_one("#console-drawer", RichLog)
            drawer.toggle_class("hidden")

        def action_quit_app(self):
            self.cancel_event.set()
            self.exit(None)

        def _show_update_banner(self, remote_version, app_content, module_updates):
            parts = []
            if remote_version and app_content and parse_version(remote_version) > parse_version(VERSION):
                self.pending_app_update = (remote_version, app_content)
                parts.append(self._t("tui_update_banner_app").format(remote_version))
                self.query_one("#btn-apply-app-upd", Button).remove_class("hidden")
            if module_updates:
                self.pending_module_updates = module_updates
                parts.append(self._t("tui_update_banner_libs").format(", ".join(module_updates.keys())))
                self.query_one("#btn-apply-lib-upd", Button).remove_class("hidden")
            if parts:
                self.query_one("#update-banner-text", Static).update("  |  ".join(parts))
                self.query_one("#update-banner").remove_class("hidden")
                self._log(" | ".join(parts))

        def _run_startup_check_worker(self):
            with ThreadPoolExecutor(max_workers=2) as pool:
                app_fut = pool.submit(fetch_app_update, STARTUP_UPDATE_TIMEOUT)
                mod_fut = pool.submit(fetch_module_updates, STARTUP_UPDATE_TIMEOUT, True)
                try:
                    rv, content = app_fut.result()
                except Exception:
                    rv, content = None, None
                try:
                    mods = mod_fut.result()
                except Exception:
                    mods = {}
            self.call_from_thread(self._show_update_banner, rv, content, mods)

        def _start_fetch_info(self, url, target_mode):
            cleaned = clean_url(url)
            if not is_valid_youtube_url(cleaned):
                self._log(f"✖ {self._t('invalid_url')}")
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                return
            self._set_job_state(True)
            self._update_progress_strip("tui_status_fetching", 0, "N/A", "N/A")
            self._log(f"{self._t('fetching_info')} ({cleaned})")

            def worker():
                try:
                    info = self.backend.extract_video_metadata(cleaned)
                    self.call_from_thread(self._on_info_fetched, target_mode, info, None)
                except Exception as exc:
                    self.call_from_thread(self._on_info_fetched, target_mode, None, exc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_info_fetched(self, target_mode, info, err):
            self._set_job_state(False)
            if err is not None:
                if is_youtube_auth_error(err):
                    self._log(f"✖ {self._t('youtube_auth_hint')}")
                else:
                    self._log(f"✖ {err}")
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                return
            if not info:
                self._log(f"⚠ {self._t('fetch_fallback_warn')}")
                self._update_progress_strip("tui_status_idle", 0, "N/A", "N/A")
                return

            if target_mode == "video":
                self.video_info_cache = info
                self.query_one("#video-info-title", Static).update(info["title"])
                self.query_one("#video-m-channel", Static).update(info["uploader"])
                self.query_one("#video-m-duration", Static).update(info["duration"])
                self.query_one("#video-m-views", Static).update(info["views"])
                self.query_one("#video-m-date", Static).update(info["upload_date"])
                options = [(self._t("best_quality"), "best")]
                for q in info.get("available_qualities", []):
                    h = q["height"]
                    tbr = q["tbr"]
                    br = f"{tbr / 1000:.1f} Mbps" if tbr > 1000 else (f"{int(tbr)} kbps" if tbr > 0 else "N/A")
                    options.append((f"{h}p ({br})", str(h)))
                q_sel = self.query_one("#video-quality-select", Select)
                q_sel.set_options(options)
                q_sel.value = "best"
            else:
                self.audio_info_cache = info
                self.query_one("#audio-info-title", Static).update(info["title"])
                self.query_one("#audio-m-channel", Static).update(info["uploader"])
                self.query_one("#audio-m-duration", Static).update(info["duration"])
                self.query_one("#audio-m-views", Static).update(info["views"])
                self.query_one("#audio-m-date", Static).update(info["upload_date"])

            self._update_progress_strip("tui_status_idle", 0, "N/A", "N/A")
            self._log(f"✔ {info['title']}")

        def _start_single_download(self, raw_url, format_type, quality, audio_format, title_hint):
            cleaned = clean_url(raw_url)
            if not is_valid_youtube_url(cleaned):
                self._log(f"✖ {self._t('invalid_url')}")
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                return
            self.cancel_event.clear()
            self.speed_samples = []
            self._set_job_state(True)
            self._update_progress_strip("tui_status_downloading", 0, "0 B/s", "N/A")
            self._log(f"[↓] {cleaned} ({format_type}:{quality if format_type == 'video' else audio_format})")

            ydl_opts = build_ydl_opts(
                download_path=self.backend.download_path,
                format_type=format_type,
                quality=quality,
                audio_format=audio_format,
                embed_metadata=self.backend.embed_metadata,
                ffmpeg_available=self.backend.ffmpeg_available,
                mutagen_available=MUTAGEN_AVAILABLE,
                is_playlist=False,
                cookie_browser=self.backend.cookie_browser,
                cookie_file=self.backend.cookie_file,
            )

            def progress_hook(d):
                if self.cancel_event.is_set():
                    raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
                status = d.get("status")
                if status == "downloading":
                    pct = compute_progress_percent(d) or 0.0
                    spd = d.get("speed")
                    self.call_from_thread(
                        self._update_progress_strip,
                        "tui_status_downloading",
                        pct,
                        format_speed(spd),
                        format_eta(d.get("eta")),
                        spd,
                    )
                elif status == "finished":
                    self.call_from_thread(self._update_progress_strip, "tui_status_downloading", 100.0, "Finalizing", "00:00")

            ydl_opts["progress_hooks"] = [progress_hook]

            def worker():
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        ydl.download([cleaned])
                    self.call_from_thread(
                        self._on_download_done, True, None, raw_url, format_type, quality, title_hint
                    )
                except Exception as exc:
                    self.call_from_thread(
                        self._on_download_done, False, exc, raw_url, format_type, quality, title_hint
                    )

            threading.Thread(target=worker, daemon=True).start()

        def _on_download_done(self, ok, err, raw_url, format_type, quality, title_hint):
            self._set_job_state(False)
            if ok:
                self._update_progress_strip("tui_status_complete", 100.0, "Done", "00:00")
                self.backend.save_to_history(raw_url, format_type, quality, title_hint or raw_url)
                self._populate_history_table()
                self._log(f"✔ {self._t('download_complete')}")
            elif self.cancel_event.is_set():
                self._update_progress_strip("tui_status_cancelled", 0.0, "N/A", "N/A")
                self._log(f"⚠ {self._t('download_interrupted')}")
            else:
                self._update_progress_strip("tui_status_error", 0.0, "N/A", "N/A")
                self._log(f"✖ {err}")
                if err and is_youtube_auth_error(err):
                    self._log(f"ℹ {self._t('youtube_auth_hint')}")

        def _start_playlist_inspect(self, raw_url):
            cleaned = clean_url(raw_url, preserve_playlist=True)
            if not is_valid_youtube_url(cleaned):
                self._log(f"✖ {self._t('invalid_url')}")
                return
            self._set_job_state(True)
            self._update_progress_strip("tui_status_fetching", 0, "N/A", "N/A")

            def worker():
                try:
                    meta = self.backend.extract_playlist_metadata(cleaned)
                    self.call_from_thread(self._on_playlist_inspected, meta, None)
                except Exception as exc:
                    self.call_from_thread(self._on_playlist_inspected, None, exc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_playlist_inspected(self, meta, err):
            self._set_job_state(False)
            if err is not None:
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                self._log(f"✖ {err}")
                if is_youtube_auth_error(err):
                    self._log(f"ℹ {self._t('youtube_auth_hint')}")
                return
            if not meta or meta["count"] == 0:
                self._update_progress_strip("tui_status_idle", 0, "N/A", "N/A")
                self.query_one("#pl-info-box", Static).update(self._t("playlist_empty"))
                return
            self.playlist_meta_cache = meta
            self.query_one("#pl-info-box", Static).update(
                f"{meta['title']}  •  {self._t('playlist_count').format(meta['count'])}"
            )
            self._update_progress_strip("tui_status_idle", 0, "N/A", "N/A")
            self._log(f"✔ {meta['title']} ({meta['count']})")

        def _start_playlist_download(self, raw_url):
            cleaned = clean_url(raw_url, preserve_playlist=True)
            if not is_valid_youtube_url(cleaned):
                self._log(f"✖ {self._t('invalid_url')}")
                return
            self.cancel_event.clear()
            self.speed_samples = []
            self._set_job_state(True)
            self._update_progress_strip("tui_status_downloading", 0, "N/A", "N/A")

            def worker():
                try:
                    meta = self.playlist_meta_cache
                    if not meta or meta["url"] != cleaned:
                        meta = self.backend.extract_playlist_metadata(cleaned)
                    if not meta or meta["count"] == 0:
                        raise ValueError(self._t("playlist_empty"))

                    total = meta["count"]
                    completed_ids = set()
                    lock = threading.Lock()
                    ydl_opts = build_ydl_opts(
                        download_path=self.backend.download_path,
                        format_type="video",
                        quality="best",
                        ffmpeg_available=self.backend.ffmpeg_available,
                        is_playlist=True,
                        cookie_browser=self.backend.cookie_browser,
                        cookie_file=self.backend.cookie_file,
                    )

                    def _mark(info_dict):
                        vid_id = (info_dict or {}).get("id") or f"anon_{len(completed_ids)}"
                        with lock:
                            completed_ids.add(vid_id)
                            done = min(len(completed_ids), total)
                        pct = 100.0 * done / total
                        self.call_from_thread(
                            self._update_progress_strip,
                            "tui_status_downloading",
                            pct,
                            f"{done}/{total}",
                            "N/A",
                        )

                    def p_hook(d):
                        if self.cancel_event.is_set():
                            raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
                        if d.get("status") == "finished" and not self.backend.ffmpeg_available:
                            _mark(d.get("info_dict"))

                    def pp_hook(d):
                        if d.get("status") == "finished":
                            _mark(d.get("info_dict"))

                    ydl_opts["progress_hooks"] = [p_hook]
                    if self.backend.ffmpeg_available:
                        ydl_opts["postprocessor_hooks"] = [pp_hook]

                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        ydl.download([meta["url"]])

                    self.call_from_thread(
                        self._on_download_done, True, None, meta["url"], "video", f"playlist ({total})", meta["title"]
                    )
                except Exception as exc:
                    self.call_from_thread(self._on_download_done, False, exc, cleaned, "video", "playlist", cleaned)

            threading.Thread(target=worker, daemon=True).start()

        def _start_bulk_download(self, raw_path, format_type):
            filepath = normalize_user_path(raw_path)
            if not filepath or not os.path.isfile(filepath):
                self._log(f"✖ {self._t('file_not_found')}")
                self.query_one("#bulk-status-box", Static).update(self._t("file_not_found"))
                return
            try:
                with open(filepath, "r", encoding="utf-8") as handle:
                    urls = [line.strip() for line in handle if line.strip() and not line.lstrip().startswith("#")]
            except OSError as exc:
                self._log(f"✖ {exc}")
                return
            if not urls:
                self.query_one("#bulk-status-box", Static).update(self._t("bulk_no_urls"))
                return

            self.cancel_event.clear()
            self._set_job_state(True)
            self._update_progress_strip("tui_status_downloading", 0, "0/" + str(len(urls)), "N/A")

            def worker():
                ok_cnt, fail_cnt, skip_cnt = 0, 0, 0
                total = len(urls)
                for idx, raw_u in enumerate(urls, 1):
                    if self.cancel_event.is_set():
                        break
                    cleaned = clean_url(raw_u)
                    if not is_valid_youtube_url(cleaned):
                        skip_cnt += 1
                        continue
                    opts = build_ydl_opts(
                        download_path=self.backend.download_path,
                        format_type=format_type,
                        quality="best",
                        audio_format="mp3",
                        embed_metadata=self.backend.embed_metadata,
                        ffmpeg_available=self.backend.ffmpeg_available,
                        mutagen_available=MUTAGEN_AVAILABLE,
                        is_playlist=False,
                        cookie_browser=self.backend.cookie_browser,
                        cookie_file=self.backend.cookie_file,
                    )
                    try:
                        with yt_dlp.YoutubeDL(opts) as ydl:
                            ydl.download([cleaned])
                        ok_cnt += 1
                        self.backend.save_to_history(raw_u, format_type, "best", raw_u)
                    except Exception:
                        fail_cnt += 1
                    pct = 100.0 * idx / total
                    self.call_from_thread(
                        self._update_progress_strip, "tui_status_downloading", pct, f"{idx}/{total}", "N/A"
                    )

                summary = self._t("bulk_summary").format(ok_cnt, fail_cnt, skip_cnt)
                self.call_from_thread(self._on_bulk_done, summary)

            threading.Thread(target=worker, daemon=True).start()

        def _on_bulk_done(self, summary):
            self._set_job_state(False)
            self._update_progress_strip("tui_status_complete", 100.0, "Done", "00:00")
            self.query_one("#bulk-status-box", Static).update(summary)
            self._populate_history_table()
            self._log(f"✔ {summary}")

        def _run_manual_lib_check(self):
            self._log(self._t("checking_updates"))

            def worker():
                try:
                    mods = fetch_module_updates(timeout=10, ignore_errors=False)
                    self.call_from_thread(self._on_manual_lib_checked, mods, None)
                except Exception as exc:
                    self.call_from_thread(self._on_manual_lib_checked, None, exc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_manual_lib_checked(self, mods, err):
            if err is not None:
                self._log(f"✖ {self._t('updating_libs_check_error')}: {err}")
                return
            if not mods:
                self._log(f"✔ {self._t('up_to_date')}")
                return
            self._show_update_banner(None, None, mods)

        def _run_manual_app_check(self):
            self._log(self._t("checking_updates"))

            def worker():
                try:
                    rv, content = fetch_app_update(timeout=10)
                    self.call_from_thread(self._on_manual_app_checked, rv, content, None)
                except Exception as exc:
                    self.call_from_thread(self._on_manual_app_checked, None, None, exc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_manual_app_checked(self, rv, content, err):
            if err is not None:
                self._log(f"✖ {self._t('github_error')}: {err}")
                return
            if rv and content and parse_version(rv) > parse_version(VERSION):
                self._show_update_banner(rv, content, {})
            else:
                self._log(f"✔ {self._t('app_up_to_date')}")

        def on_button_pressed(self, event):
            bid = event.button.id
            for view_id, nav_btn_id, _ in self.NAV_ITEMS:
                if bid == nav_btn_id:
                    self.action_switch_view(view_id)
                    return

            if bid == "btn-toggle-console":
                self.action_toggle_console()
            elif bid == "btn-apply-app-upd" and self.pending_app_update:
                self.exit(("apply_app_update", self.pending_app_update[1]))
            elif bid == "btn-apply-lib-upd" and self.pending_module_updates:
                self.exit(("apply_lib_updates", list(self.pending_module_updates.keys())))
            elif bid == "btn-video-fetch":
                self._start_fetch_info(self.query_one("#video-url-input", Input).value, "video")
            elif bid == "btn-video-download":
                url = self.query_one("#video-url-input", Input).value
                quality = str(self.query_one("#video-quality-select", Select).value)
                title = self.video_info_cache["title"] if self.video_info_cache else url
                self._start_single_download(url, "video", quality, "mp3", title)
            elif bid == "btn-audio-fetch":
                self._start_fetch_info(self.query_one("#audio-url-input", Input).value, "audio")
            elif bid == "btn-audio-download":
                url = self.query_one("#audio-url-input", Input).value
                fmt = str(self.query_one("#audio-format-select", Select).value)
                title = self.audio_info_cache["title"] if self.audio_info_cache else url
                self._start_single_download(url, "audio", "best", fmt, title)
            elif bid == "btn-pl-inspect":
                self._start_playlist_inspect(self.query_one("#pl-url-input", Input).value)
            elif bid == "btn-pl-download":
                self._start_playlist_download(self.query_one("#pl-url-input", Input).value)
            elif bid == "btn-bulk-start":
                raw_path = self.query_one("#bulk-path-input", Input).value
                fmt = str(self.query_one("#bulk-format-select", Select).value)
                self._start_bulk_download(raw_path, fmt)
            elif bid in ("btn-video-cancel", "btn-audio-cancel", "btn-pl-cancel", "btn-bulk-cancel"):
                self.cancel_event.set()
                self._log(f"⚠ {self._t('download_interrupted')}")
            elif bid == "btn-hist-refresh":
                self._populate_history_table()
            elif bid == "btn-hist-clear":
                self.backend.clear_history()
                self._populate_history_table()
                self._log(f"✔ {self._t('history_cleared')}")
            elif bid == "btn-set-save-path":
                new_path = normalize_user_path(self.query_one("#settings-path-input", Input).value)
                if new_path:
                    try:
                        os.makedirs(new_path, exist_ok=True)
                        self.backend.download_path = new_path
                        self.backend.save_config()
                        self._refresh_telemetry()
                        self._log(f"✔ {self._t('settings_saved')} ({new_path})")
                    except OSError as exc:
                        self._log(f"✖ {self._t('error_creating_dir')}: {exc}")
            elif bid == "btn-set-save-cookies":
                src = str(self.query_one("#settings-cookie-select", Select).value)
                if src == "none":
                    self.backend.cookie_browser = None
                    self.backend.cookie_file = None
                elif src == "file":
                    cpath = normalize_user_path(self.query_one("#settings-cookie-file", Input).value)
                    if not cpath or not os.path.isfile(cpath):
                        self._log(f"✖ {self._t('file_not_found')}")
                        return
                    self.backend.cookie_file = cpath
                    self.backend.cookie_browser = None
                else:
                    self.backend.cookie_browser = src
                    self.backend.cookie_file = None
                self.backend.save_config()
                self._refresh_telemetry()
                self._log(f"✔ {self._t('tui_cookie_saved_short')}")
            elif bid == "btn-check-libs":
                self._run_manual_lib_check()
            elif bid == "btn-check-app":
                self._run_manual_app_check()
            elif bid == "btn-install-sys":
                self.exit(("install_system", None))

        def on_input_submitted(self, event):
            if self.job_running:
                return
            iid = event.input.id
            if iid == "video-url-input":
                self._start_fetch_info(event.value, "video")
            elif iid == "audio-url-input":
                self._start_fetch_info(event.value, "audio")
            elif iid == "pl-url-input":
                self._start_playlist_inspect(event.value)
            elif iid == "bulk-path-input":
                fmt = str(self.query_one("#bulk-format-select", Select).value)
                self._start_bulk_download(event.value, fmt)

        def on_select_changed(self, event):
            sid = event.select.id
            if sid == "settings-lang-select":
                new_lang = str(event.value)
                if new_lang in TRANSLATIONS and new_lang != self.backend.language:
                    self.backend.language = new_lang
                    self.backend.save_config()
                    self._apply_language_labels()
                    self._log(f"✔ {self._t('lang_name')}")
            elif sid == "settings-ui-mode-select":
                new_mode = str(event.value)
                if new_mode in VALID_UI_MODES and new_mode != self.backend.ui_mode:
                    self.backend.ui_mode = new_mode
                    self.backend.save_config()
                    if new_mode == "classic":
                        self.exit(("switch_ui", "classic"))

        def on_switch_changed(self, event):
            sid = event.switch.id
            if sid == "switch-embed-meta":
                self.backend.embed_metadata = bool(event.value)
                self.backend.save_config()
            elif sid == "switch-auto-upd":
                self.backend.auto_check_updates = bool(event.value)
                self.backend.save_config()

    return MonolithYTApp(backend)


def launch_monolith_tui(backend):
    """Launch the full-screen Monolith v2 Textual TUI and return any exit action."""
    tui_app = _create_monolith_tui_app(backend)
    return tui_app.run()


def parse_cli_args(argv=None):
    """Parse command-line options before third-party imports."""
    parser = argparse.ArgumentParser(
        prog="youtube",
        description="YouTube Downloader - Terminal Edition",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="store_true",
        help="Show application version and exit",
    )
    parser.add_argument(
        "--classic",
        action="store_true",
        help="Use classic scrolling Rich terminal menu for this session",
    )
    parser.add_argument(
        "--tui",
        action="store_true",
        help="Launch full-screen Monolith v2 TUI for this session",
    )
    parser.add_argument(
        "--no-update-check",
        action="store_true",
        help="Skip automatic app and library update checks on startup",
    )
    parser.add_argument(
        "--cookies-from-browser",
        choices=SUPPORTED_COOKIE_BROWSERS,
        default=None,
        help="Load YouTube authentication cookies from a local browser",
    )
    parser.add_argument(
        "--cookies",
        default=None,
        help="Path to a Netscape-format cookies.txt file for YouTube authentication",
    )
    return parser.parse_args(argv)


def main(argv=None):
    """Application entrypoint."""
    args = parse_cli_args(argv)
    if args.version:
        print(f"YouTube Downloader v{VERSION}")
        return 0

    try:
        ensure_dependencies(require_textual=False)
        _load_third_party_modules()
        cookie_file = normalize_user_path(args.cookies) if args.cookies else None
        cli_ui_mode = "classic" if args.classic else ("monolith" if args.tui else None)
        app = TerminalYouTubeDownloader(
            auto_check_updates=False if args.no_update_check else None,
            cookie_browser=args.cookies_from_browser,
            cookie_file=cookie_file,
            ui_mode=cli_ui_mode,
        )
        active_mode = cli_ui_mode or app.ui_mode

        while True:
            if active_mode == "monolith":
                if not TEXTUAL_AVAILABLE:
                    ensure_dependencies(require_textual=True)
                    _load_third_party_modules()
                if not TEXTUAL_AVAILABLE:
                    app.print_color(f"ℹ {app._t('tui_fallback_classic')}", "yellow")
                    active_mode = "classic"
                    continue

                exit_action = launch_monolith_tui(app)
                if isinstance(exit_action, tuple) and len(exit_action) == 2:
                    action_name, payload = exit_action
                    if action_name == "switch_ui" and payload in VALID_UI_MODES:
                        active_mode = payload
                        continue
                    if action_name == "apply_app_update":
                        app.apply_app_update(payload)
                    elif action_name == "apply_lib_updates":
                        app.apply_updates(payload)
                    elif action_name == "install_system":
                        app.install_to_system()
                return 0

            classic_action = app.run()
            if isinstance(classic_action, tuple) and classic_action == ("switch_ui", "monolith"):
                active_mode = "monolith"
                continue
            return 0
    except KeyboardInterrupt:
        print("\n\n👋 Goodbye!")
        return 0
    except Exception as exc:
        print(f"\n✖ Error: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
