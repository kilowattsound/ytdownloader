#!/usr/bin/env python3
"""
YouTube Downloader - Terminal Edition
A command-line YouTube downloader with rich formatting (Pure Python).
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.metadata
import importlib.util
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

VERSION = "2.6.0"
REPO_URL = "kilowattsound/ytdownloader"
STARTUP_UPDATE_TIMEOUT = 4
DEFAULT_WEB_PORT = 8765
UI_SCALE_MIN = 0.75
UI_SCALE_MAX = 2.0
DEFAULT_UI_SCALE = 1.0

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
MONOLITH_METRICS = {
    "scale": 1.0,
    "minScale": UI_SCALE_MIN,
    "maxScale": UI_SCALE_MAX,
    "radius": 4,
    "borderWidth": 1,
    "telemetryHeight": 30,
    "sidebarWidth": 230,
}
MONOLITH_TYPOGRAPHY = {
    "mono": "JetBrains Mono",
    "sans": "Inter",
}
CLASSIC_BORDER = "#4A5568"
VALID_UI_MODES = ("classic", "monolith", "web")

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


def clamp_ui_scale(scale, min_scale=UI_SCALE_MIN, max_scale=UI_SCALE_MAX):
    """Clamp UI scale factor cleanly to [min_scale, max_scale] rounded to 2 decimals."""
    lo = min(min_scale, max_scale)
    hi = max(min_scale, max_scale)
    try:
        val = float(scale)
    except (TypeError, ValueError):
        return DEFAULT_UI_SCALE
    if not math.isfinite(val):
        return DEFAULT_UI_SCALE
    return round(max(lo, min(hi, val)), 2)


def format_playlist_items_range(start=0, end=0):
    """Build yt-dlp playlist_items range string from optional 1-based start/end bounds."""
    try:
        s = max(0, int(start or 0))
    except (TypeError, ValueError):
        s = 0
    try:
        e = max(0, int(end or 0))
    except (TypeError, ValueError):
        e = 0
    if s <= 0 and e <= 0:
        return None
    if s > 0 and e > 0:
        return f"{s}:{max(s, e)}"
    if s > 0:
        return f"{s}:"
    return f"1:{e}"


def load_monolith_ui_package(base_dir=None):
    """Safely load installed or local monolith-ui-v2 Python package if present."""
    try:
        import monolith_ui
        if monolith_ui is not None:
            return monolith_ui
    except Exception:
        pass

    candidates = []
    env_dir = os.environ.get("MONOLITH_UI_DIR")
    if env_dir:
        env_path = Path(env_dir).expanduser()
        candidates.extend([env_path, env_path / "packages" / "python"])
    root = Path(base_dir) if base_dir is not None else Path(os.path.realpath(__file__)).parent
    candidates.append(root / "monolith-ui-v2" / "packages" / "python")

    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            if (resolved / "monolith_ui" / "__init__.py").is_file():
                resolved_str = str(resolved)
                if resolved_str not in sys.path:
                    sys.path.insert(0, resolved_str)
                import monolith_ui
                return monolith_ui
        except Exception:
            continue
    return None


def _sync_monolith_tokens():
    """Sync design tokens from local/installed monolith_ui package when available."""
    pkg = load_monolith_ui_package()
    if pkg is None:
        return
    try:
        pkg_colors = getattr(pkg, "COLORS", None)
        if isinstance(pkg_colors, dict):
            for k, v in pkg_colors.items():
                if k in MONOLITH_COLORS and isinstance(v, str) and v:
                    MONOLITH_COLORS[k] = v
        pkg_metrics = getattr(pkg, "METRICS", None)
        if isinstance(pkg_metrics, dict):
            MONOLITH_METRICS.update(pkg_metrics)
        pkg_typo = getattr(pkg, "TYPOGRAPHY", None)
        if isinstance(pkg_typo, dict):
            MONOLITH_TYPOGRAPHY.update(pkg_typo)
    except Exception:
        pass


_sync_monolith_tokens()


def get_monolith_system_metrics(base_dir=None):
    """Return cross-OS telemetry dict via monolith_ui.telemetry or None if unavailable."""
    pkg = load_monolith_ui_package(base_dir=base_dir)
    if pkg is None:
        return None
    try:
        from monolith_ui import telemetry as _mono_telemetry
        metrics = _mono_telemetry.get_system_metrics()
        if metrics is None:
            return None
        data = metrics.to_dict() if hasattr(metrics, "to_dict") else dict(metrics)
        return {
            "mem_used_gb": float(data.get("mem_used_gb", 0.0)),
            "mem_total_gb": float(data.get("mem_total_gb", 0.0)),
            "mem_percent": float(data.get("mem_percent", 0.0)),
            "load_1m": float(data.get("load_1m", 0.0)),
        }
    except Exception:
        return None


def find_monolith_web_static_dir(base_dir=None):
    """Locate monolith-ui-v2 static assets (monolith.css / monolith.js) if present."""
    candidates = []
    env_dir = os.environ.get("MONOLITH_UI_DIR")
    if env_dir:
        env_path = Path(env_dir).expanduser()
        candidates.extend([
            env_path,
            env_path / "packages" / "python" / "monolith_ui" / "static",
            env_path / "packages" / "web",
        ])

    if base_dir is None:
        pkg = load_monolith_ui_package()
        if pkg is not None and hasattr(pkg, "get_static_dir"):
            try:
                candidates.append(Path(pkg.get_static_dir()))
            except Exception:
                pass

    root = Path(base_dir) if base_dir is not None else Path(os.path.realpath(__file__)).parent
    candidates.extend([
        root / "monolith-ui-v2" / "packages" / "python" / "monolith_ui" / "static",
        root / "monolith-ui-v2" / "packages" / "web",
    ])

    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            if (resolved / "monolith.css").is_file() and (resolved / "monolith.js").is_file():
                return resolved
        except OSError:
            continue
    return None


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


def is_safari_permission_error(exc):
    """Return True if an exception indicates macOS blocked Safari cookie access."""
    msg = str(exc).lower()
    if "cookies.binarycookies" in msg:
        return True
    return "com.apple.safari" in msg and (
        "operation not permitted" in msg or "permission denied" in msg
    )


def shorten_display_path(path, max_len=24):
    """Shorten a filesystem path with ~ and middle ellipsis for compact UI panels."""
    text = str(path or "").strip()
    if not text:
        return ""
    home = str(Path.home())
    if text == home:
        text = "~"
    elif text.startswith(home + os.sep):
        text = "~" + text[len(home):]
    if max_len < 5 or len(text) <= max_len:
        return text
    head_len = max(2, (max_len - 1) // 2)
    tail_len = max(2, max_len - 1 - head_len)
    return text[:head_len] + "…" + text[-tail_len:]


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

SelectOverlay {{
    background: {c['surface']};
    border: solid {c['accent']};
    color: {c['textPrimary']};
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

Switch > .switch--slider {{
    color: {c['textMuted']};
}}

Switch.-on {{
    border: solid {c['active']};
}}

Switch.-on > .switch--slider {{
    color: {c['active']};
}}

DataTable {{
    background: {c['canvas']};
    color: {c['textSecondary']};
    border: solid {c['border']};
    height: 18;
    margin-bottom: 1;
}}

DataTable > .datatable--header {{
    background: {c['elevated']};
    color: {c['accent']};
    text-style: bold;
}}

DataTable > .datatable--cursor {{
    background: {c['elevated']};
    color: {c['textPrimary']};
    text-style: bold;
}}

DataTable > .datatable--hover {{
    background: {c['surface']};
}}

.pill-note {{
    color: {c['hardware']};
    margin-bottom: 1;
}}

#console-header {{
    height: 1;
    align: left middle;
    margin-bottom: 0;
}}

#console-header.hidden {{
    display: none;
}}

#console-header-title {{
    color: {c['textMuted']};
    text-style: bold;
    width: 1fr;
}}

#btn-clear-log {{
    height: 1;
    min-width: 9;
    border: none;
    background: {c['elevated']};
    color: {c['textSecondary']};
    padding: 0 1;
    margin-right: 0;
}}

#btn-clear-log:hover {{
    background: {c['border']};
    color: {c['danger']};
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
        "tui_shortcuts_hint": "F1–F7  Views\nCtrl+L Console\nCtrl+Q Quit",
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
        "ui_mode_web": "Monolith Web UI (Browser)",
        "ui_mode_switched": "Switched interface to {}.",
        "web_server_started": "Monolith Web UI running at {}",
        "web_server_stop_hint": "Press Ctrl+C in terminal or click Shutdown in browser to stop.",
        "web_switching_ui": "Switching interface to {}...",
        "web_btn_shutdown": "Shutdown",
        "web_bulk_urls_label": "Paste YouTube URLs (one per line)",
        "web_framework_loaded": "Framework: monolith-ui-v2 (local)",
        "web_framework_fallback": "Framework: built-in Monolith fallback",
        "web_switch_now": "Save & Switch",
        "web_ui_scale": "UI Scale",
        "web_ui_scale_reset": "Reset 100%",
        "web_mode_standard": "Mode: Standard",
        "web_mode_expert": "Mode: Expert",
        "web_sys_telemetry": "System Telemetry",
        "web_sys_memory": "Memory",
        "web_sys_load": "CPU Load (1m)",
        "web_tab_paste": "Paste URLs",
        "web_tab_file": "Local .txt File",
        "web_tab_general": "General & Scale",
        "web_tab_auth_updates": "Cookies & Updates",
        "web_pl_range_note": "Expert: Playlist Item Range (0 = all)",
        "web_pl_start": "Start #",
        "web_pl_end": "End #",
        "web_confirm_shutdown_title": "Shutdown Web Server",
        "web_confirm_shutdown_msg": "Stop the local Monolith Web UI server and cancel any active download?",
        "web_confirm_clear_title": "Clear Download History",
        "web_fonts_offline": "Offline Fonts: Inter + JetBrains Mono",
        "web_fonts_system": "Fonts: System Fallback",
        "web_history_hint": "Click any row to load its URL into Video or Audio.",
        "safari_permission_hint": "macOS blocked Safari cookie access. Grant Full Disk Access to Terminal in System Settings -> Privacy & Security, or switch to Chrome/Firefox/cookies.txt in Settings.",
        "tui_btn_clear_log": "Clear",
        "tui_btn_load_url": "Load Selected URL",
        "tui_btn_uninstall": "Uninstall",
        "tui_playlist_format": "Playlist Format",
        "tui_console_header": "▸ TELEMETRY LOG",
        "tui_history_loaded": "Loaded URL from history.",
        "tui_history_empty_sel": "Select a history row first.",
        "tui_audio_tag_on": "Auto-Tagging: ON (Title, Artist & Cover)",
        "tui_audio_tag_off": "Auto-Tagging: OFF",
        "tui_audio_wav_hint": "WAV format: metadata tags only (no embedded cover art)",
        "about_text": f"""
Version: {VERSION} (Pure Python Edition)
Author: Terminal Edition
Powered by: yt-dlp, rich, textual, static-ffmpeg, and mutagen

* Features:
  • Three UI modes: Classic (--classic), Monolith TUI (--tui), and Monolith Web UI (--web)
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
  After installation, run: youtube (or youtube --tui / youtube --web / youtube --classic)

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
        "tui_shortcuts_hint": "F1–F7  Разделы\nCtrl+L Консоль\nCtrl+Q Выход",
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
        "ui_mode_web": "Monolith Web UI (Браузер)",
        "ui_mode_switched": "Интерфейс переключён на {}.",
        "web_server_started": "Monolith Web UI запущен по адресу {}",
        "web_server_stop_hint": "Нажмите Ctrl+C в терминале или «Завершить» в браузере для остановки.",
        "web_switching_ui": "Переключение интерфейса на {}...",
        "web_btn_shutdown": "Завершить",
        "web_bulk_urls_label": "Вставьте ссылки YouTube (по одной на строку)",
        "web_framework_loaded": "Фреймворк: monolith-ui-v2 (локальный)",
        "web_framework_fallback": "Фреймворк: встроенный Monolith fallback",
        "web_switch_now": "Сохранить и переключить",
        "web_ui_scale": "Масштаб интерфейса",
        "web_ui_scale_reset": "Сброс 100%",
        "web_mode_standard": "Режим: Стандарт",
        "web_mode_expert": "Режим: Эксперт",
        "web_sys_telemetry": "Системная телеметрия",
        "web_sys_memory": "Память",
        "web_sys_load": "Нагрузка CPU (1м)",
        "web_tab_paste": "Вставить ссылки",
        "web_tab_file": "Локальный .txt файл",
        "web_tab_general": "Основные и масштаб",
        "web_tab_auth_updates": "Cookies и обновления",
        "web_pl_range_note": "Эксперт: диапазон элементов плейлиста (0 = все)",
        "web_pl_start": "С №",
        "web_pl_end": "По №",
        "web_confirm_shutdown_title": "Остановить веб-сервер",
        "web_confirm_shutdown_msg": "Остановить локальный веб-сервер Monolith и отменить активную загрузку?",
        "web_confirm_clear_title": "Очистить историю загрузок",
        "web_fonts_offline": "Офлайн-шрифты: Inter + JetBrains Mono",
        "web_fonts_system": "Шрифты: системные",
        "web_history_hint": "Нажмите на строку, чтобы загрузить URL в раздел Видео или Аудио.",
        "safari_permission_hint": "macOS заблокировала доступ к cookies Safari. Выдайте Терминалу «Полный доступ к диску» в Системных настройках -> Конфиденциальность и безопасность или выберите Chrome/Firefox/cookies.txt в Настройках.",
        "tui_btn_clear_log": "Очистить",
        "tui_btn_load_url": "Загрузить выбранный URL",
        "tui_btn_uninstall": "Удалить",
        "tui_playlist_format": "Формат плейлиста",
        "tui_console_header": "▸ ЖУРНАЛ ТЕЛЕМЕТРИИ",
        "tui_history_loaded": "URL загружен из истории.",
        "tui_history_empty_sel": "Сначала выберите строку в истории.",
        "tui_audio_tag_on": "Авто-теги: ВКЛ (Название, Исполнитель, Обложка)",
        "tui_audio_tag_off": "Авто-теги: ВЫКЛ",
        "tui_audio_wav_hint": "Формат WAV: только метаданные (без встроенной обложки)",
        "about_text": f"""
Версия: {VERSION} (Pure Python Edition)
Автор: Terminal Edition
Работает на: yt-dlp, rich, textual, static-ffmpeg и mutagen

* Возможности:
  • Три режима интерфейса: Классический (--classic), Monolith TUI (--tui) и Monolith Web UI (--web)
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
  После установки запустите: youtube (или youtube --tui / youtube --web / youtube --classic)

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
        ui_scale=None,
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
        self.ui_scale = DEFAULT_UI_SCALE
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
        if ui_scale is not None:
            self.ui_scale = clamp_ui_scale(ui_scale)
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
            if "ui_scale" in config:
                self.ui_scale = clamp_ui_scale(config.get("ui_scale"))
            else:
                env_scale = os.environ.get("MONOLITH_UI_SCALE", "").strip()
                if env_scale:
                    self.ui_scale = clamp_ui_scale(env_scale)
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
            "ui_scale": self.ui_scale,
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
            if is_safari_permission_error(exc):
                self.print_color(f"✖ {self._t('safari_permission_hint')}", "red")
            elif is_youtube_auth_error(exc):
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
            if is_safari_permission_error(exc):
                self.print_color(f"ℹ {self._t('safari_permission_hint')}", "yellow")
            elif is_youtube_auth_error(exc):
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
            if is_safari_permission_error(exc):
                self.print_color(f"ℹ {self._t('safari_permission_hint')}", "yellow")
            elif is_youtube_auth_error(exc):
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
        if self.ui_mode == "monolith":
            return self._t("ui_mode_monolith")
        if self.ui_mode == "web":
            return self._t("ui_mode_web")
        return self._t("ui_mode_classic")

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
                self.console.print(f"  3. {_safe_escape(self._t('ui_mode_web'))}")
                default_ui_choice = "1"
                if self.ui_mode == "monolith":
                    default_ui_choice = "2"
                elif self.ui_mode == "web":
                    default_ui_choice = "3"
                ui_choice = Prompt.ask(
                    _safe_escape(self._t("select_option")),
                    choices=["1", "2", "3"],
                    default=default_ui_choice,
                )
                ui_map = {"1": "classic", "2": "monolith", "3": "web"}
                new_ui = ui_map[ui_choice]
                self.ui_mode = new_ui
                self.save_config()
                self.print_color(f"✔ {self._t('ui_mode_switched').format(self._format_ui_mode())}", "green")
                time.sleep(0.8)
                if new_ui != "classic":
                    self._switch_ui_requested = new_ui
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
            self._update_check_running = False
            self._updating_selects = False
            self.cancel_event = threading.Event()
            self.speed_samples = []
            self.video_info_cache = None
            self.audio_info_cache = None
            self.playlist_meta_cache = None
            self._history_rows = []
            self.pending_app_update = None
            self.pending_module_updates = {}

        def _t(self, key):
            return self.backend._t(key)

        def _safe_ui(self, fn, *args, **kwargs):
            """Dispatch a UI update safely from a background worker thread."""
            if not self.is_running:
                return
            try:
                self.call_from_thread(fn, *args, **kwargs)
            except RuntimeError:
                pass

        def _footer_text(self):
            c = MONOLITH_COLORS
            short_path = shorten_display_path(self.backend.download_path, 24)
            return f"[{c['textSecondary']}]{_safe_escape(short_path)}[/]\n[{c['textMuted']}]{_safe_escape(self._t('tui_shortcuts_hint'))}[/]"

        def _audio_tag_hint(self, audio_fmt="mp3"):
            if not self.backend.embed_metadata:
                return self._t("tui_audio_tag_off")
            if audio_fmt not in EMBED_THUMBNAIL_FORMATS:
                return self._t("tui_audio_wav_hint")
            return self._t("tui_audio_tag_on")

        def _telemetry_summary(self):
            c = MONOLITH_COLORS
            cookie_badge = self.backend.cookie_browser or ("file" if self.backend.cookie_file else "none")
            ff_color = c["active"] if self.backend.ffmpeg_available else c["danger"]
            ff_badge = "OK" if self.backend.ffmpeg_available else "MISSING"
            sys_part = ""
            sys_m = get_monolith_system_metrics()
            if sys_m and sys_m.get("mem_total_gb", 0) > 0:
                sys_part = (
                    f"[{c['textMuted']}]MEM[/] "
                    f"[{c['hardware']}]{sys_m['mem_used_gb']:.1f}/{sys_m['mem_total_gb']:.1f}G[/]   "
                )
            return (
                f"[{c['active']}]●[/] [{c['textMuted']}]YT-DLP[/] [{c['textPrimary']}]{_safe_escape(self.backend.ytdlp_version)}[/]   "
                f"[{ff_color}]●[/] [{c['textMuted']}]FFMPEG[/] [{ff_color}]{ff_badge}[/]   "
                f"[{c['hardware']}]●[/] [{c['textMuted']}]COOKIES[/] [{c['hardware']}]{_safe_escape(cookie_badge)}[/]   "
                f"{sys_part}"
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
                    yield Static(self._footer_text(), id="sidebar-footer")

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
                                yield Static("—", id="video-info-title", classes="info-title", markup=False)
                                with Horizontal(classes="metric-grid"):
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_channel").upper(), id="lbl-v-m-ch", classes="metric-k")
                                        yield Static("—", id="video-m-channel", classes="metric-v-hw", markup=False)
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_duration").upper(), id="lbl-v-m-dur", classes="metric-k")
                                        yield Static("—", id="video-m-duration", classes="metric-v-accent", markup=False)
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_views").upper(), id="lbl-v-m-views", classes="metric-k")
                                        yield Static("—", id="video-m-views", classes="metric-v-active", markup=False)
                                    with Vertical(classes="metric-tile-last"):
                                        yield Static(self._t("col_upload_date").upper(), id="lbl-v-m-date", classes="metric-k")
                                        yield Static("—", id="video-m-date", classes="metric-v-primary", markup=False)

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
                                yield Static(self._audio_tag_hint("mp3"), id="audio-tag-note", classes="pill-note", markup=False)
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("tui_btn_download"), id="btn-audio-download", classes="btn-primary")
                                    yield Button(self._t("tui_btn_cancel"), id="btn-audio-cancel", classes="btn-danger", disabled=True)
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("video_info").upper(), id="lbl-audio-info-head", classes="section-heading")
                                yield Static("—", id="audio-info-title", classes="info-title", markup=False)
                                with Horizontal(classes="metric-grid"):
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_channel").upper(), id="lbl-a-m-ch", classes="metric-k")
                                        yield Static("—", id="audio-m-channel", classes="metric-v-hw", markup=False)
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_duration").upper(), id="lbl-a-m-dur", classes="metric-k")
                                        yield Static("—", id="audio-m-duration", classes="metric-v-accent", markup=False)
                                    with Vertical(classes="metric-tile"):
                                        yield Static(self._t("col_views").upper(), id="lbl-a-m-views", classes="metric-k")
                                        yield Static("—", id="audio-m-views", classes="metric-v-active", markup=False)
                                    with Vertical(classes="metric-tile-last"):
                                        yield Static(self._t("col_upload_date").upper(), id="lbl-a-m-date", classes="metric-k")
                                        yield Static("—", id="audio-m-date", classes="metric-v-primary", markup=False)

                        # 3. Playlist view
                        with VerticalScroll(id="view-playlist", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("download_playlist").upper(), id="lbl-pl-heading", classes="section-heading")
                                yield Static(self._t("enter_url"), id="lbl-pl-url", classes="field-label")
                                with Horizontal(classes="url-row"):
                                    yield Input(placeholder="https://www.youtube.com/playlist?list=...", id="pl-url-input")
                                    yield Button(self._t("tui_btn_inspect"), id="btn-pl-inspect")
                                yield Static(self._t("tui_playlist_format"), id="lbl-pl-fmt", classes="field-label")
                                yield Select(
                                    [(self._t("bulk_video_best"), "video"), (self._t("bulk_audio_mp3"), "audio")],
                                    value="video",
                                    allow_blank=False,
                                    id="pl-format-select",
                                )
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("tui_btn_download"), id="btn-pl-download", classes="btn-primary")
                                    yield Button(self._t("tui_btn_cancel"), id="btn-pl-cancel", classes="btn-danger", disabled=True)
                                yield Static("—", id="pl-info-box", classes="muted-note", markup=False)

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
                                yield Static("—", id="bulk-status-box", classes="muted-note", markup=False)

                        # 5. History view
                        with VerticalScroll(id="view-history", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("history_title").upper(), id="lbl-hist-heading", classes="section-heading")
                                yield DataTable(id="history-table", cursor_type="row")
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("tui_btn_load_url"), id="btn-hist-load", classes="btn-primary")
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
                                        (self._t("ui_mode_web"), "web"),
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
                                    classes="" if initial_cookie_src == "file" else "hidden",
                                )
                                yield Button(self._t("tui_btn_save"), id="btn-set-save-cookies", classes="btn-primary")

                            with Vertical(classes="panel-card"):
                                with Horizontal(classes="btn-row"):
                                    yield Button(self._t("check_updates"), id="btn-check-libs")
                                    yield Button(self._t("check_github"), id="btn-check-app")
                                    yield Button(self._t("install_system"), id="btn-install-sys", classes="btn-success")
                                    yield Button(self._t("tui_btn_uninstall"), id="btn-uninstall-sys", classes="btn-danger")

                        # 7. About view
                        with VerticalScroll(id="view-about", classes="view-scroll"):
                            with Vertical(classes="panel-card"):
                                yield Static(self._t("about").upper(), id="lbl-about-heading", classes="section-heading")
                                yield Static(self._t("about_text"), id="about-body", classes="muted-note", markup=False)

            with Vertical(id="bottom-dock"):
                with Horizontal(id="progress-strip"):
                    yield Static(f"● {self._t('tui_status_idle')}", id="progress-status", classes="status-idle")
                    yield Static(render_segmented_bar(0, 30), id="progress-bar")
                    yield Static("0%  •  N/A  •  ETA: N/A", id="progress-meta")
                    yield Static(render_sparkline([], 24), id="progress-spark")
                    yield Button(self._t("tui_btn_toggle_log"), id="btn-toggle-console")
                with Horizontal(id="console-header"):
                    yield Static(self._t("tui_console_header"), id="console-header-title")
                    yield Button(self._t("tui_btn_clear_log"), id="btn-clear-log")
                yield RichLog(id="console-drawer", wrap=True, highlight=False, markup=True)

        def on_mount(self):
            table = self.query_one("#history-table", DataTable)
            table.add_columns("#", self._t("col_title"), self._t("col_format"), self._t("col_quality"), self._t("col_date"))
            self._populate_history_table()
            self._log(f"MONOLITH // YT-DOWNLOADER v{VERSION} ready ({self.backend.download_path})", level="ok")
            if self.backend.auto_check_updates and not self.backend._startup_checked:
                self.backend._startup_checked = True
                threading.Thread(target=self._run_startup_check_worker, daemon=True).start()

        def _log(self, msg, level="info"):
            c = MONOLITH_COLORS
            level_color = {
                "ok": c["active"],
                "error": c["danger"],
                "warn": c["accent"],
                "info": c["hardware"],
                "muted": c["textSecondary"],
            }.get(level, c["textSecondary"])
            ts = datetime.now().strftime("%H:%M:%S")
            self.query_one("#console-drawer", RichLog).write(
                f"[{c['textMuted']}][{ts}][/] [{level_color}]{_safe_escape(msg)}[/]"
            )

        def _refresh_telemetry(self):
            self.query_one("#telemetry-pill", Static).update(self._telemetry_summary())
            self.query_one("#sidebar-footer", Static).update(self._footer_text())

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
            self._history_rows = self.backend.load_history()[:50]
            for idx, item in enumerate(self._history_rows, 1):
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
            self._updating_selects = True
            try:
                for view_id, btn_id, label_key in self.NAV_ITEMS:
                    self.query_one(f"#{btn_id}", Button).label = self._t(label_key)
                self.query_one("#nav-ops-title", Static).update(self._t("tui_nav_operations"))
                self.query_one("#lbl-video-heading", Static).update(self._t("download_video").upper())
                self.query_one("#lbl-video-url", Static).update(self._t("enter_url"))
                self.query_one("#lbl-video-quality", Static).update(self._t("select_quality"))
                self.query_one("#lbl-video-info-head", Static).update(self._t("video_info").upper())
                self.query_one("#lbl-audio-heading", Static).update(self._t("download_audio").upper())
                self.query_one("#lbl-audio-url", Static).update(self._t("enter_url"))
                self.query_one("#lbl-audio-fmt", Static).update(self._t("select_audio_format"))
                self.query_one("#lbl-audio-info-head", Static).update(self._t("video_info").upper())
                self.query_one("#lbl-pl-heading", Static).update(self._t("download_playlist").upper())
                self.query_one("#lbl-pl-url", Static).update(self._t("enter_url"))
                self.query_one("#lbl-pl-fmt", Static).update(self._t("tui_playlist_format"))
                self.query_one("#lbl-bulk-heading", Static).update(self._t("bulk_download").upper())
                self.query_one("#lbl-bulk-prompt", Static).update(self._t("bulk_file_prompt"))
                self.query_one("#lbl-bulk-fmt", Static).update(self._t("bulk_select_format"))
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
                self.query_one("#btn-hist-load", Button).label = self._t("tui_btn_load_url")
                self.query_one("#btn-hist-refresh", Button).label = self._t("tui_btn_refresh")
                self.query_one("#btn-hist-clear", Button).label = self._t("tui_btn_clear_history")
                self.query_one("#btn-set-save-path", Button).label = self._t("tui_btn_save")
                self.query_one("#btn-set-save-cookies", Button).label = self._t("tui_btn_save")
                self.query_one("#btn-check-libs", Button).label = self._t("check_updates")
                self.query_one("#btn-check-app", Button).label = self._t("check_github")
                self.query_one("#btn-install-sys", Button).label = self._t("install_system")
                self.query_one("#btn-uninstall-sys", Button).label = self._t("tui_btn_uninstall")
                self.query_one("#btn-toggle-console", Button).label = self._t("tui_btn_toggle_log")
                self.query_one("#console-header-title", Static).update(self._t("tui_console_header"))
                self.query_one("#btn-clear-log", Button).label = self._t("tui_btn_clear_log")
                self.query_one("#btn-apply-app-upd", Button).label = self._t("tui_apply_app_update")
                self.query_one("#btn-apply-lib-upd", Button).label = self._t("tui_apply_lib_updates")
                self.query_one("#lbl-set-path", Static).update(self._t("download_path"))
                self.query_one("#lbl-set-ui-mode", Static).update(self._t("ui_mode"))
                self.query_one("#lbl-set-lang", Static).update(self._t("change_lang"))
                self.query_one("#lbl-set-meta", Static).update(self._t("embed_metadata"))
                self.query_one("#lbl-set-autoupd", Static).update(self._t("auto_check_updates"))
                self.query_one("#lbl-set-cookie-head", Static).update(self._t("youtube_cookies").upper())
                self.query_one("#lbl-set-cookie-note", Static).update(self._t("cookie_menu_note"))
                self.query_one("#lbl-set-cookie-src", Static).update(self._t("tui_select_browser"))

                audio_fmt = str(self.query_one("#audio-format-select", Select).value)
                self.query_one("#audio-tag-note", Static).update(self._audio_tag_hint(audio_fmt))

                for prefix in ("v", "a"):
                    self.query_one(f"#lbl-{prefix}-m-ch", Static).update(self._t("col_channel").upper())
                    self.query_one(f"#lbl-{prefix}-m-dur", Static).update(self._t("col_duration").upper())
                    self.query_one(f"#lbl-{prefix}-m-views", Static).update(self._t("col_views").upper())
                    self.query_one(f"#lbl-{prefix}-m-date", Static).update(self._t("col_upload_date").upper())

                # Refresh localized Select options without triggering change handlers
                ui_sel = self.query_one("#settings-ui-mode-select", Select)
                ui_sel.set_options([
                    (self._t("ui_mode_classic"), "classic"),
                    (self._t("ui_mode_monolith"), "monolith"),
                    (self._t("ui_mode_web"), "web"),
                ])
                ui_sel.value = self.backend.ui_mode

                cookie_sel = self.query_one("#settings-cookie-select", Select)
                cur_cookie_val = str(cookie_sel.value)
                cookie_sel.set_options([
                    (self._t("cookie_opt_none"), "none"),
                    ("Chrome", "chrome"),
                    ("Safari", "safari"),
                    ("Firefox", "firefox"),
                    ("Brave", "brave"),
                    ("Edge", "edge"),
                    (self._t("cookie_opt_file"), "file"),
                ])
                cookie_sel.value = cur_cookie_val

                for fmt_sel_id in ("#bulk-format-select", "#pl-format-select"):
                    fmt_sel = self.query_one(fmt_sel_id, Select)
                    cur_fmt_val = str(fmt_sel.value)
                    fmt_sel.set_options([(self._t("bulk_video_best"), "video"), (self._t("bulk_audio_mp3"), "audio")])
                    fmt_sel.value = cur_fmt_val

                table = self.query_one("#history-table", DataTable)
                table.clear(columns=True)
                table.add_columns("#", self._t("col_title"), self._t("col_format"), self._t("col_quality"), self._t("col_date"))
                self._populate_history_table()
                self._refresh_telemetry()
            finally:
                self._updating_selects = False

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
            self.query_one("#console-header").toggle_class("hidden")
            self.query_one("#console-drawer", RichLog).toggle_class("hidden")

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
                self._log(" | ".join(parts), level="warn")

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
            self._safe_ui(self._show_update_banner, rv, content, mods)

        def _start_fetch_info(self, url, target_mode):
            if self.job_running:
                return
            cleaned = clean_url(url)
            if not is_valid_youtube_url(cleaned):
                self._log(f"✖ {self._t('invalid_url')}", level="error")
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                return
            self.cancel_event.clear()
            self._set_job_state(True)
            self._update_progress_strip("tui_status_fetching", 0, "N/A", "N/A")
            self._log(f"{self._t('fetching_info')} ({cleaned})", level="info")

            def worker():
                try:
                    info = self.backend.extract_video_metadata(cleaned)
                    self._safe_ui(self._on_info_fetched, target_mode, cleaned, info, None)
                except Exception as exc:
                    self._safe_ui(self._on_info_fetched, target_mode, cleaned, None, exc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_info_fetched(self, target_mode, cleaned_url, info, err):
            self._set_job_state(False)
            if self.cancel_event.is_set():
                self._update_progress_strip("tui_status_cancelled", 0, "N/A", "N/A")
                return
            if err is not None:
                if is_safari_permission_error(err):
                    self._log(f"✖ {self._t('safari_permission_hint')}", level="error")
                elif is_youtube_auth_error(err):
                    self._log(f"✖ {self._t('youtube_auth_hint')}", level="error")
                else:
                    self._log(f"✖ {err}", level="error")
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                return
            if not info:
                self._log(f"⚠ {self._t('fetch_fallback_warn')}", level="warn")
                self._update_progress_strip("tui_status_idle", 0, "N/A", "N/A")
                return

            info_with_url = dict(info)
            info_with_url["url"] = cleaned_url
            if target_mode == "video":
                self.video_info_cache = info_with_url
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
                self.audio_info_cache = info_with_url
                self.query_one("#audio-info-title", Static).update(info["title"])
                self.query_one("#audio-m-channel", Static).update(info["uploader"])
                self.query_one("#audio-m-duration", Static).update(info["duration"])
                self.query_one("#audio-m-views", Static).update(info["views"])
                self.query_one("#audio-m-date", Static).update(info["upload_date"])

            self._update_progress_strip("tui_status_idle", 0, "N/A", "N/A")
            self._log(f"✔ {info['title']}", level="ok")

        def _start_single_download(self, raw_url, format_type, quality, audio_format, title_hint):
            if self.job_running:
                return
            cleaned = clean_url(raw_url)
            if not is_valid_youtube_url(cleaned):
                self._log(f"✖ {self._t('invalid_url')}", level="error")
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                return
            self.cancel_event.clear()
            self.speed_samples = []
            self._set_job_state(True)
            self._update_progress_strip("tui_status_downloading", 0, "0 B/s", "N/A")
            self._log(f"[↓] {cleaned} ({format_type}:{quality if format_type == 'video' else audio_format})", level="info")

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
                    self._safe_ui(
                        self._update_progress_strip,
                        "tui_status_downloading",
                        pct,
                        format_speed(spd),
                        format_eta(d.get("eta")),
                        spd,
                    )
                elif status == "finished":
                    self._safe_ui(
                        self._update_progress_strip,
                        "tui_status_downloading",
                        100.0,
                        self._t("status_postprocessing"),
                        "00:00",
                    )

            ydl_opts["progress_hooks"] = [progress_hook]

            def worker():
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        ydl.download([cleaned])
                    self._safe_ui(
                        self._on_download_done, True, None, raw_url, format_type, quality, title_hint
                    )
                except Exception as exc:
                    self._safe_ui(
                        self._on_download_done, False, exc, raw_url, format_type, quality, title_hint
                    )

            threading.Thread(target=worker, daemon=True).start()

        def _on_download_done(self, ok, err, raw_url, format_type, quality, title_hint):
            self._set_job_state(False)
            if ok:
                self._update_progress_strip("tui_status_complete", 100.0, self._t("tui_status_complete"), "00:00")
                self.backend.save_to_history(raw_url, format_type, quality, title_hint or raw_url)
                self._populate_history_table()
                self._log(f"✔ {self._t('download_complete')}", level="ok")
            elif self.cancel_event.is_set():
                self._update_progress_strip("tui_status_cancelled", 0.0, "N/A", "N/A")
                self._log(f"⚠ {self._t('download_interrupted')}", level="warn")
            else:
                self._update_progress_strip("tui_status_error", 0.0, "N/A", "N/A")
                self._log(f"✖ {err}", level="error")
                if err and is_safari_permission_error(err):
                    self._log(f"ℹ {self._t('safari_permission_hint')}", level="warn")
                elif err and is_youtube_auth_error(err):
                    self._log(f"ℹ {self._t('youtube_auth_hint')}", level="warn")

        def _start_playlist_inspect(self, raw_url):
            if self.job_running:
                return
            cleaned = clean_url(raw_url, preserve_playlist=True)
            if not is_valid_youtube_url(cleaned):
                self._log(f"✖ {self._t('invalid_url')}", level="error")
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                return
            self.cancel_event.clear()
            self._set_job_state(True)
            self._update_progress_strip("tui_status_fetching", 0, "N/A", "N/A")
            self._log(f"{self._t('fetching_info')} ({cleaned})", level="info")

            def worker():
                try:
                    meta = self.backend.extract_playlist_metadata(cleaned)
                    self._safe_ui(self._on_playlist_inspected, meta, None)
                except Exception as exc:
                    self._safe_ui(self._on_playlist_inspected, None, exc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_playlist_inspected(self, meta, err):
            self._set_job_state(False)
            if self.cancel_event.is_set():
                self._update_progress_strip("tui_status_cancelled", 0, "N/A", "N/A")
                return
            if err is not None:
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                self._log(f"✖ {err}", level="error")
                if is_safari_permission_error(err):
                    self._log(f"ℹ {self._t('safari_permission_hint')}", level="warn")
                elif is_youtube_auth_error(err):
                    self._log(f"ℹ {self._t('youtube_auth_hint')}", level="warn")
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
            self._log(f"✔ {meta['title']} ({meta['count']})", level="ok")

        def _start_playlist_download(self, raw_url, format_type="video"):
            if self.job_running:
                return
            cleaned = clean_url(raw_url, preserve_playlist=True)
            if not is_valid_youtube_url(cleaned):
                self._log(f"✖ {self._t('invalid_url')}", level="error")
                self._update_progress_strip("tui_status_error", 0, "N/A", "N/A")
                return
            self.cancel_event.clear()
            self.speed_samples = []
            self._set_job_state(True)
            self._update_progress_strip("tui_status_downloading", 0, "N/A", "N/A")
            self._log(f"[≡] {cleaned} ({format_type})", level="info")

            def worker():
                try:
                    meta = self.playlist_meta_cache
                    if not meta or meta["url"] != cleaned:
                        meta = self.backend.extract_playlist_metadata(cleaned)
                    if not meta or meta["count"] == 0:
                        raise ValueError(self._t("playlist_empty"))

                    total = meta["count"]
                    completed_ids = set()
                    anon_counter = [0]
                    lock = threading.Lock()
                    ydl_opts = build_ydl_opts(
                        download_path=self.backend.download_path,
                        format_type=format_type,
                        quality="best",
                        audio_format="mp3",
                        embed_metadata=self.backend.embed_metadata,
                        ffmpeg_available=self.backend.ffmpeg_available,
                        mutagen_available=MUTAGEN_AVAILABLE,
                        is_playlist=True,
                        cookie_browser=self.backend.cookie_browser,
                        cookie_file=self.backend.cookie_file,
                    )

                    def _mark(info_dict):
                        vid_id = (info_dict or {}).get("id")
                        with lock:
                            if not vid_id:
                                anon_counter[0] += 1
                                vid_id = f"anon_{anon_counter[0]}"
                            completed_ids.add(vid_id)
                            done = min(len(completed_ids), total)
                        pct = 100.0 * done / total
                        self._safe_ui(
                            self._update_progress_strip,
                            "tui_status_downloading",
                            pct,
                            f"{done}/{total}",
                            "N/A",
                        )

                    def p_hook(d):
                        if self.cancel_event.is_set():
                            raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
                        status = d.get("status")
                        if status == "downloading":
                            with lock:
                                done = min(len(completed_ids), total)
                            item_pct = compute_progress_percent(d) or 0.0
                            overall_pct = min(100.0, ((done + item_pct / 100.0) / total) * 100.0)
                            spd = d.get("speed")
                            self._safe_ui(
                                self._update_progress_strip,
                                "tui_status_downloading",
                                overall_pct,
                                f"{done + 1}/{total} • {format_speed(spd)}",
                                format_eta(d.get("eta")),
                                spd,
                            )
                        elif status == "finished" and not self.backend.ffmpeg_available:
                            _mark(d.get("info_dict"))

                    def pp_hook(d):
                        if d.get("status") == "finished":
                            _mark(d.get("info_dict"))

                    ydl_opts["progress_hooks"] = [p_hook]
                    if self.backend.ffmpeg_available:
                        ydl_opts["postprocessor_hooks"] = [pp_hook]

                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        ydl.download([meta["url"]])

                    self._safe_ui(
                        self._on_download_done, True, None, meta["url"], format_type, f"playlist ({total})", meta["title"]
                    )
                except Exception as exc:
                    self._safe_ui(self._on_download_done, False, exc, cleaned, format_type, "playlist", cleaned)

            threading.Thread(target=worker, daemon=True).start()

        def _start_bulk_download(self, raw_path, format_type):
            if self.job_running:
                return
            filepath = normalize_user_path(raw_path)
            if not filepath or not os.path.isfile(filepath):
                self._log(f"✖ {self._t('file_not_found')}", level="error")
                self.query_one("#bulk-status-box", Static).update(self._t("file_not_found"))
                return
            try:
                with open(filepath, "r", encoding="utf-8") as handle:
                    urls = [line.strip() for line in handle if line.strip() and not line.lstrip().startswith("#")]
            except OSError as exc:
                self._log(f"✖ {exc}", level="error")
                return
            if not urls:
                self.query_one("#bulk-status-box", Static).update(self._t("bulk_no_urls"))
                return

            self.cancel_event.clear()
            self.speed_samples = []
            self._set_job_state(True)
            self._update_progress_strip("tui_status_downloading", 0, f"0/{len(urls)}", "N/A")
            self._log(self._t("bulk_found_urls").format(len(urls)), level="info")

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

                    def bulk_hook(d, item_idx=idx):
                        if self.cancel_event.is_set():
                            raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
                        if d.get("status") == "downloading":
                            item_pct = compute_progress_percent(d) or 0.0
                            overall_pct = min(100.0, (((item_idx - 1) + item_pct / 100.0) / total) * 100.0)
                            spd = d.get("speed")
                            self._safe_ui(
                                self._update_progress_strip,
                                "tui_status_downloading",
                                overall_pct,
                                f"{item_idx}/{total} • {format_speed(spd)}",
                                format_eta(d.get("eta")),
                                spd,
                            )

                    opts["progress_hooks"] = [bulk_hook]
                    try:
                        with yt_dlp.YoutubeDL(opts) as ydl:
                            ydl.download([cleaned])
                        ok_cnt += 1
                        self.backend.save_to_history(raw_u, format_type, "best", raw_u)
                    except Exception:
                        if self.cancel_event.is_set():
                            break
                        fail_cnt += 1
                    pct = 100.0 * idx / total
                    self._safe_ui(
                        self._update_progress_strip, "tui_status_downloading", pct, f"{idx}/{total}", "N/A"
                    )

                summary = self._t("bulk_summary").format(ok_cnt, fail_cnt, skip_cnt)
                self._safe_ui(self._on_bulk_done, summary, self.cancel_event.is_set())

            threading.Thread(target=worker, daemon=True).start()

        def _on_bulk_done(self, summary, cancelled=False):
            self._set_job_state(False)
            if cancelled:
                self._update_progress_strip("tui_status_cancelled", 0.0, "N/A", "N/A")
                self._log(f"⚠ {self._t('download_interrupted')}", level="warn")
            else:
                self._update_progress_strip("tui_status_complete", 100.0, self._t("tui_status_complete"), "00:00")
                self._log(f"✔ {summary}", level="ok")
            self.query_one("#bulk-status-box", Static).update(summary)
            self._populate_history_table()

        def _run_manual_lib_check(self):
            if self._update_check_running:
                return
            self._update_check_running = True
            self._log(self._t("checking_updates"), level="info")

            def worker():
                try:
                    mods = fetch_module_updates(timeout=10, ignore_errors=False)
                    self._safe_ui(self._on_manual_lib_checked, mods, None)
                except Exception as exc:
                    self._safe_ui(self._on_manual_lib_checked, None, exc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_manual_lib_checked(self, mods, err):
            self._update_check_running = False
            if err is not None:
                self._log(f"✖ {self._t('updating_libs_check_error')}: {err}", level="error")
                return
            if not mods:
                self._log(f"✔ {self._t('up_to_date')}", level="ok")
                return
            self._show_update_banner(None, None, mods)

        def _run_manual_app_check(self):
            if self._update_check_running:
                return
            self._update_check_running = True
            self._log(self._t("checking_updates"), level="info")

            def worker():
                try:
                    rv, content = fetch_app_update(timeout=10)
                    self._safe_ui(self._on_manual_app_checked, rv, content, None)
                except Exception as exc:
                    self._safe_ui(self._on_manual_app_checked, None, None, exc)

            threading.Thread(target=worker, daemon=True).start()

        def _on_manual_app_checked(self, rv, content, err):
            self._update_check_running = False
            if err is not None:
                self._log(f"✖ {self._t('github_error')}: {err}", level="error")
                return
            if rv and content and parse_version(rv) > parse_version(VERSION):
                self._show_update_banner(rv, content, {})
            else:
                self._log(f"✔ {self._t('app_up_to_date')}", level="ok")

        def _load_selected_history_url(self):
            table = self.query_one("#history-table", DataTable)
            row_idx = table.cursor_row
            if row_idx is None or row_idx < 0 or row_idx >= len(self._history_rows):
                self._log(f"⚠ {self._t('tui_history_empty_sel')}", level="warn")
                return
            item = self._history_rows[row_idx]
            url = item.get("url") or ""
            if not url:
                self._log(f"⚠ {self._t('tui_history_empty_sel')}", level="warn")
                return
            if item.get("format") == "audio":
                self.query_one("#audio-url-input", Input).value = url
                self.action_switch_view("view-audio")
            else:
                self.query_one("#video-url-input", Input).value = url
                self.action_switch_view("view-video")
            self._log(f"✔ {self._t('tui_history_loaded')} ({url})", level="ok")

        def on_button_pressed(self, event):
            bid = event.button.id
            for view_id, nav_btn_id, _ in self.NAV_ITEMS:
                if bid == nav_btn_id:
                    self.action_switch_view(view_id)
                    return

            if bid == "btn-toggle-console":
                self.action_toggle_console()
            elif bid == "btn-clear-log":
                self.query_one("#console-drawer", RichLog).clear()
            elif bid == "btn-apply-app-upd" and self.pending_app_update:
                self.exit(("apply_app_update", self.pending_app_update[1]))
            elif bid == "btn-apply-lib-upd" and self.pending_module_updates:
                self.exit(("apply_lib_updates", list(self.pending_module_updates.keys())))
            elif bid == "btn-video-fetch":
                self._start_fetch_info(self.query_one("#video-url-input", Input).value, "video")
            elif bid == "btn-video-download":
                raw_url = self.query_one("#video-url-input", Input).value
                cleaned = clean_url(raw_url)
                quality = str(self.query_one("#video-quality-select", Select).value)
                title = (
                    self.video_info_cache["title"]
                    if self.video_info_cache and self.video_info_cache.get("url") == cleaned
                    else raw_url
                )
                self._start_single_download(raw_url, "video", quality, "mp3", title)
            elif bid == "btn-audio-fetch":
                self._start_fetch_info(self.query_one("#audio-url-input", Input).value, "audio")
            elif bid == "btn-audio-download":
                raw_url = self.query_one("#audio-url-input", Input).value
                cleaned = clean_url(raw_url)
                fmt = str(self.query_one("#audio-format-select", Select).value)
                title = (
                    self.audio_info_cache["title"]
                    if self.audio_info_cache and self.audio_info_cache.get("url") == cleaned
                    else raw_url
                )
                self._start_single_download(raw_url, "audio", "best", fmt, title)
            elif bid == "btn-pl-inspect":
                self._start_playlist_inspect(self.query_one("#pl-url-input", Input).value)
            elif bid == "btn-pl-download":
                fmt = str(self.query_one("#pl-format-select", Select).value)
                self._start_playlist_download(self.query_one("#pl-url-input", Input).value, format_type=fmt)
            elif bid == "btn-bulk-start":
                raw_path = self.query_one("#bulk-path-input", Input).value
                fmt = str(self.query_one("#bulk-format-select", Select).value)
                self._start_bulk_download(raw_path, fmt)
            elif bid in ("btn-video-cancel", "btn-audio-cancel", "btn-pl-cancel", "btn-bulk-cancel"):
                self.cancel_event.set()
                self._log(f"⚠ {self._t('download_interrupted')}", level="warn")
            elif bid == "btn-hist-load":
                self._load_selected_history_url()
            elif bid == "btn-hist-refresh":
                self._populate_history_table()
            elif bid == "btn-hist-clear":
                self.backend.clear_history()
                self._populate_history_table()
                self._log(f"✔ {self._t('history_cleared')}", level="ok")
            elif bid == "btn-set-save-path":
                new_path = normalize_user_path(self.query_one("#settings-path-input", Input).value)
                if new_path:
                    try:
                        os.makedirs(new_path, exist_ok=True)
                        self.backend.download_path = new_path
                        self.backend.save_config()
                        self._refresh_telemetry()
                        self._log(f"✔ {self._t('settings_saved')} ({new_path})", level="ok")
                    except OSError as exc:
                        self._log(f"✖ {self._t('error_creating_dir')}: {exc}", level="error")
            elif bid == "btn-set-save-cookies":
                src = str(self.query_one("#settings-cookie-select", Select).value)
                if src == "none":
                    self.backend.cookie_browser = None
                    self.backend.cookie_file = None
                elif src == "file":
                    cpath = normalize_user_path(self.query_one("#settings-cookie-file", Input).value)
                    if not cpath or not os.path.isfile(cpath):
                        self._log(f"✖ {self._t('file_not_found')}", level="error")
                        return
                    self.backend.cookie_file = cpath
                    self.backend.cookie_browser = None
                else:
                    self.backend.cookie_browser = src
                    self.backend.cookie_file = None
                self.backend.save_config()
                self._refresh_telemetry()
                self._log(f"✔ {self._t('tui_cookie_saved_short')}", level="ok")
            elif bid == "btn-check-libs":
                self._run_manual_lib_check()
            elif bid == "btn-check-app":
                self._run_manual_app_check()
            elif bid == "btn-install-sys":
                self.exit(("install_system", None))
            elif bid == "btn-uninstall-sys":
                self.exit(("uninstall_system", None))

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
            if self._updating_selects:
                return
            sid = event.select.id
            if sid == "settings-lang-select":
                new_lang = str(event.value)
                if new_lang in TRANSLATIONS and new_lang != self.backend.language:
                    self.backend.language = new_lang
                    self.backend.save_config()
                    self._apply_language_labels()
                    self._log(f"✔ {self._t('lang_name')}", level="ok")
            elif sid == "settings-ui-mode-select":
                new_mode = str(event.value)
                if new_mode in VALID_UI_MODES and new_mode != self.backend.ui_mode:
                    self.backend.ui_mode = new_mode
                    self.backend.save_config()
                    if new_mode != "monolith":
                        self.exit(("switch_ui", new_mode))
            elif sid == "settings-cookie-select":
                c_input = self.query_one("#settings-cookie-file", Input)
                if str(event.value) == "file":
                    c_input.remove_class("hidden")
                else:
                    c_input.add_class("hidden")
            elif sid == "audio-format-select":
                self.query_one("#audio-tag-note", Static).update(self._audio_tag_hint(str(event.value)))

        def on_switch_changed(self, event):
            sid = event.switch.id
            if sid == "switch-embed-meta":
                self.backend.embed_metadata = bool(event.value)
                self.backend.save_config()
                audio_fmt = str(self.query_one("#audio-format-select", Select).value)
                self.query_one("#audio-tag-note", Static).update(self._audio_tag_hint(audio_fmt))
            elif sid == "switch-auto-upd":
                self.backend.auto_check_updates = bool(event.value)
                self.backend.save_config()

    return MonolithYTApp(backend)


def launch_monolith_tui(backend):
    """Launch the full-screen Monolith v2 Textual TUI and return any exit action."""
    tui_app = _create_monolith_tui_app(backend)
    return tui_app.run()


_MONOLITH_FALLBACK_CSS = f"""
:root {{
  color-scheme: dark;
  --mono-canvas: {MONOLITH_COLORS['canvas']};
  --mono-surface: {MONOLITH_COLORS['surface']};
  --mono-elevated: {MONOLITH_COLORS['elevated']};
  --mono-border: {MONOLITH_COLORS['border']};
  --mono-border-hover: #373D4D;
  --mono-accent: {MONOLITH_COLORS['accent']};
  --mono-active: {MONOLITH_COLORS['active']};
  --mono-hardware: {MONOLITH_COLORS['hardware']};
  --mono-danger: {MONOLITH_COLORS['danger']};
  --mono-text: {MONOLITH_COLORS['textPrimary']};
  --mono-text-secondary: {MONOLITH_COLORS['textSecondary']};
  --mono-muted: {MONOLITH_COLORS['textMuted']};
  --mono-scale: 1.0;
  --mono-radius-base: 4px;
  --mono-border-w: 1px;
  --mono-telemetry-h-base: 30px;
  --mono-sidebar-w-base: 230px;
  --font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}}
:root, [data-mono-scale], monolith-shell {{
  --mono-radius: calc(var(--mono-radius-base, 4px) * var(--mono-scale, 1));
  --mono-telemetry-h: calc(var(--mono-telemetry-h-base, 30px) * var(--mono-scale, 1));
  --mono-sidebar-w: calc(var(--mono-sidebar-w-base, 230px) * var(--mono-scale, 1));
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: var(--mono-canvas); color: var(--mono-text); font-family: var(--font-sans); height: 100%; }}
.expert-only, .expert-only-flex {{ display: none; }}
body.expert-mode .expert-only {{ display: block; }}
body.expert-mode .expert-only-flex {{ display: flex; }}
.mono-font {{ font-family: var(--font-mono); font-variant-numeric: tabular-nums; }}
.mono-stack {{ display: flex; flex-direction: column; gap: calc(12px * var(--mono-scale, 1)); }}
.mono-row {{ display: flex; align-items: center; gap: calc(8px * var(--mono-scale, 1)); flex-wrap: wrap; }}
.mono-divider {{ height: 1px; border: 0; background: var(--mono-border); margin: calc(8px * var(--mono-scale, 1)) 0; }}
.mono-section-title {{ font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; color: var(--mono-muted); }}
.mono-card {{ background: var(--mono-surface); border: 1px solid var(--mono-border); border-radius: var(--mono-radius); padding: calc(14px * var(--mono-scale, 1)); }}
.mono-form {{ display: flex; flex-direction: column; gap: calc(12px * var(--mono-scale, 1)); }}
.mono-form-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: calc(12px * var(--mono-scale, 1)); }}
.mono-field {{ display: flex; flex-direction: column; gap: calc(5px * var(--mono-scale, 1)); }}
.mono-label {{ font-family: var(--font-mono); font-size: calc(10px * var(--mono-scale, 1)); font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase; color: var(--mono-muted); }}
.mono-label--required::after {{ content: ' *'; color: var(--mono-danger); }}
.mono-hint {{ font-size: calc(11px * var(--mono-scale, 1)); color: var(--mono-muted); }}
.mono-error {{ font-family: var(--font-mono); font-size: calc(10px * var(--mono-scale, 1)); color: var(--mono-danger); min-height: calc(14px * var(--mono-scale, 1)); }}
.mono-input, .mono-select, .mono-textarea {{
  background: var(--mono-canvas); color: var(--mono-text); border: 1px solid var(--mono-border);
  border-radius: var(--mono-radius); padding: calc(6px * var(--mono-scale, 1)) calc(9px * var(--mono-scale, 1)); font-family: var(--font-mono); font-size: calc(12px * var(--mono-scale, 1));
}}
.mono-input, .mono-select {{ min-height: calc(28px * var(--mono-scale, 1)); }}
.mono-textarea {{ min-height: calc(76px * var(--mono-scale, 1)); resize: vertical; }}
.mono-input:focus, .mono-select:focus, .mono-textarea:focus {{ outline: none; border-color: var(--mono-accent); }}
.mono-input.is-invalid, .mono-select.is-invalid, .mono-textarea.is-invalid {{ border-color: var(--mono-danger); box-shadow: 0 0 0 2px rgba(242, 95, 92, 0.2); }}
.mono-input-group {{ display: flex; align-items: stretch; width: 100%; }}
.mono-input-group .mono-input, .mono-input-group > .mono-btn {{ border-radius: 0; }}
.mono-input-group .mono-input {{ flex: 1; min-width: 0; }}
.mono-input-group > .mono-btn:not(:first-child) {{ margin-left: -1px; }}
.mono-input-group > :first-child {{ border-top-left-radius: var(--mono-radius); border-bottom-left-radius: var(--mono-radius); }}
.mono-input-group > :last-child {{ border-top-right-radius: var(--mono-radius); border-bottom-right-radius: var(--mono-radius); }}
.mono-input-addon {{
  display: inline-flex; align-items: center; padding: 0 calc(9px * var(--mono-scale, 1)); font-family: var(--font-mono);
  font-size: calc(11px * var(--mono-scale, 1)); color: var(--mono-muted); background: var(--mono-elevated); border: 1px solid var(--mono-border);
}}
.mono-input-addon:first-child {{ border-right: 0; }}
.mono-input-addon:last-child {{ border-left: 0; }}
.mono-btn {{
  display: inline-flex; align-items: center; justify-content: center; gap: calc(6px * var(--mono-scale, 1)); min-height: calc(28px * var(--mono-scale, 1));
  font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); font-weight: 600; padding: calc(5px * var(--mono-scale, 1)) calc(12px * var(--mono-scale, 1));
  border-radius: var(--mono-radius); border: 1px solid var(--mono-border); background: var(--mono-surface); color: var(--mono-text); cursor: pointer;
}}
.mono-btn:hover {{ background: var(--mono-elevated); border-color: var(--mono-border-hover); }}
.mono-btn:disabled {{ opacity: 0.45; cursor: not-allowed; }}
.mono-btn--sm {{ min-height: calc(22px * var(--mono-scale, 1)); padding: calc(2px * var(--mono-scale, 1)) calc(8px * var(--mono-scale, 1)); font-size: calc(10px * var(--mono-scale, 1)); }}
.mono-btn-primary {{ background: var(--mono-accent); color: #000; border-color: var(--mono-accent); }}
.mono-btn-danger {{ background: rgba(242, 95, 92, 0.14); color: var(--mono-danger); border-color: rgba(242, 95, 92, 0.38); }}
.mono-btn-success {{ background: rgba(34, 197, 139, 0.14); color: var(--mono-active); border-color: rgba(34, 197, 139, 0.4); }}
.mono-btn-group {{ display: inline-flex; align-items: center; }}
.mono-btn-group .mono-btn {{ border-radius: 0; margin-left: -1px; }}
.mono-btn-group .mono-btn:first-child {{ margin-left: 0; border-top-left-radius: var(--mono-radius); border-bottom-left-radius: var(--mono-radius); }}
.mono-btn-group .mono-btn:last-child {{ border-top-right-radius: var(--mono-radius); border-bottom-right-radius: var(--mono-radius); }}
.mono-btn.is-loading {{ pointer-events: none; opacity: 0.72; }}
.mono-btn.is-loading::before {{ content: ''; width: 10px; height: 10px; border: 1.5px solid currentColor; border-top-color: transparent; border-radius: 50%; animation: mono-spin 0.7s linear infinite; }}
@keyframes mono-spin {{ to {{ transform: rotate(360deg); }} }}
.mono-kbd {{ display: inline-block; padding: 1px 5px; font-family: var(--font-mono); font-size: calc(10px * var(--mono-scale, 1)); color: var(--mono-text-secondary); background: var(--mono-elevated); border: 1px solid var(--mono-border); border-radius: 3px; }}
.mono-stepper {{
  display: inline-flex; align-items: center; justify-content: space-between; min-height: calc(28px * var(--mono-scale, 1));
  background: var(--mono-canvas); border: 1px solid var(--mono-border); border-radius: var(--mono-radius);
  padding: calc(4px * var(--mono-scale, 1)) calc(8px * var(--mono-scale, 1)); font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); user-select: none;
}}
.mono-toggle {{
  appearance: none; position: relative; width: calc(32px * var(--mono-scale, 1)); height: calc(18px * var(--mono-scale, 1)); margin: 0; border-radius: 999px;
  border: 1px solid var(--mono-border); background: var(--mono-canvas); cursor: pointer;
}}
.mono-toggle::after {{ content: ''; position: absolute; top: 2px; left: 2px; width: calc(12px * var(--mono-scale, 1)); height: calc(12px * var(--mono-scale, 1)); border-radius: 50%; background: var(--mono-muted); }}
.mono-toggle:checked {{ background: var(--mono-accent); border-color: var(--mono-accent); }}
.mono-toggle:checked::after {{ transform: translateX(calc(14px * var(--mono-scale, 1))); background: #000; }}
.mono-tabs {{ display: inline-flex; align-items: center; gap: 4px; padding: 3px; background: var(--mono-canvas); border: 1px solid var(--mono-border); border-radius: var(--mono-radius); }}
.mono-tab {{ font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); font-weight: 600; padding: 4px 10px; border: 1px solid transparent; border-radius: 3px; background: transparent; color: var(--mono-muted); cursor: pointer; }}
.mono-tab.is-active {{ color: var(--mono-accent); background: var(--mono-elevated); border-color: var(--mono-border); }}
.mono-badge {{
  display: inline-flex; align-items: center; gap: 5px; font-family: var(--font-mono); font-size: calc(10px * var(--mono-scale, 1));
  font-weight: 600; padding: 2px 6px; border-radius: 3px; background: var(--mono-elevated); color: var(--mono-hardware); border: 1px solid var(--mono-border);
}}
.mono-badge--active {{ background: rgba(34, 197, 139, 0.12); color: var(--mono-active); border-color: rgba(34, 197, 139, 0.35); }}
.mono-badge--accent {{ background: rgba(245, 165, 36, 0.12); color: var(--mono-accent); border-color: rgba(245, 165, 36, 0.35); }}
.mono-badge--danger {{ background: rgba(242, 95, 92, 0.12); color: var(--mono-danger); border-color: rgba(242, 95, 92, 0.35); }}
.mono-status-dot {{ display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--mono-muted); }}
.mono-status-dot--active {{ background: var(--mono-active); }}
.mono-status-dot--accent {{ background: var(--mono-accent); }}
.mono-status-dot--danger {{ background: var(--mono-danger); }}
.mono-status-dot--hardware {{ background: var(--mono-hardware); }}
.mono-table-wrap {{ width: 100%; overflow-x: auto; background: var(--mono-canvas); border: 1px solid var(--mono-border); border-radius: var(--mono-radius); }}
.mono-table {{ width: 100%; border-collapse: collapse; font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); }}
.mono-table th {{ text-align: left; padding: 7px 10px; color: var(--mono-muted); font-size: calc(10px * var(--mono-scale, 1)); border-bottom: 1px solid var(--mono-border); }}
.mono-table td {{ padding: 8px 10px; color: var(--mono-text-secondary); border-bottom: 1px solid var(--mono-border); }}
.mono-pagination {{ display: flex; align-items: center; justify-content: space-between; font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); color: var(--mono-muted); }}
.mono-empty {{ display: flex; align-items: center; justify-content: center; padding: 24px 16px; color: var(--mono-muted); font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); }}
dialog.mono-dialog {{ background: var(--mono-surface); color: var(--mono-text); border: 1px solid var(--mono-border); border-radius: var(--mono-radius); padding: 16px; max-width: 460px; width: calc(100% - 32px); }}
dialog.mono-dialog::backdrop {{ background: rgba(5, 7, 10, 0.72); }}
.mono-segmented-bar {{ display: flex; height: calc(9px * var(--mono-scale, 1)); width: 100%; background: var(--mono-elevated); border: 1px solid var(--mono-border); border-radius: 3px; overflow: hidden; }}
.mono-segmented-bar__seg {{ height: 100%; }}
.mono-console {{ background: var(--mono-surface); border: 1px solid var(--mono-border); border-radius: var(--mono-radius); padding: 6px 8px 8px; }}
.mono-console__header {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); color: var(--mono-muted); }}
.mono-console__output {{ background: var(--mono-canvas); border: 1px solid var(--mono-border); border-radius: var(--mono-radius); padding: 6px 10px; font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); min-height: 76px; max-height: 160px; overflow-y: auto; }}
.mono-console__line {{ color: var(--mono-text-secondary); white-space: pre-wrap; word-break: break-word; line-height: 1.45; }}
.mono-console__line--warn {{ color: var(--mono-accent); }}
.mono-console__line--err {{ color: var(--mono-danger); }}
.mono-toast-stack {{ position: fixed; right: 16px; bottom: 16px; display: flex; flex-direction: column; gap: 8px; z-index: 1000; }}
.mono-toast {{ font-family: var(--font-mono); font-size: calc(11px * var(--mono-scale, 1)); padding: 8px 12px; border-radius: var(--mono-radius); background: var(--mono-elevated); color: var(--mono-text); border: 1px solid var(--mono-border); }}
.mono-toast--active {{ border-color: rgba(34, 197, 139, 0.5); color: var(--mono-active); }}
.mono-toast--accent {{ border-color: rgba(245, 165, 36, 0.5); color: var(--mono-accent); }}
.mono-toast--danger {{ border-color: rgba(242, 95, 92, 0.5); color: var(--mono-danger); }}
""".strip()


_MONOLITH_FALLBACK_JS = r"""
class MonolithWeb {
  static clampScale(scale) {
    const n = Number(scale);
    if (!Number.isFinite(n)) return 1.0;
    return Math.round(Math.min(2.0, Math.max(0.75, n)) * 100) / 100;
  }
  static getScale(target = null) {
    const el = target || (typeof document !== 'undefined' ? document.documentElement : null);
    const raw = el && el.style ? el.style.getPropertyValue('--mono-scale') : '';
    const n = parseFloat(String(raw || '').trim());
    return Number.isFinite(n) ? MonolithWeb.clampScale(n) : 1.0;
  }
  static setScale(scale, options = {}) {
    const opts = options && typeof options === 'object' ? options : {};
    const el = opts.target || (typeof document !== 'undefined' ? document.documentElement : null);
    const clamped = MonolithWeb.clampScale(scale);
    if (el && el.style) el.style.setProperty('--mono-scale', String(clamped));
    if (opts.persist && typeof localStorage !== 'undefined') {
      try { localStorage.setItem(opts.storageKey || 'monolith-ui-scale', String(clamped)); } catch (_) {}
    }
    return clamped;
  }
  static restoreScale(options = {}) {
    if (typeof localStorage !== 'undefined') {
      try {
        const saved = localStorage.getItem((options && options.storageKey) || 'monolith-ui-scale');
        if (saved) return MonolithWeb.setScale(saved, options);
      } catch (_) {}
    }
    return MonolithWeb.getScale();
  }
  static resetScale(options = {}) {
    if (options && options.persist && typeof localStorage !== 'undefined') {
      try { localStorage.removeItem(options.storageKey || 'monolith-ui-scale'); } catch (_) {}
    }
    return MonolithWeb.setScale(1.0);
  }
  static toggleExpert() {
    document.body.classList.toggle('expert-mode');
    return document.body.classList.contains('expert-mode');
  }
  static validateForm(formEl) {
    const errors = {};
    const data = {};
    if (!formEl) return { valid: true, data, errors };
    const fields = Array.from(formEl.querySelectorAll('input, select, textarea'));
    for (const el of fields) {
      if (el.disabled || el.type === 'button' || el.type === 'submit') continue;
      const name = el.name || el.id;
      if (name) data[name] = el.type === 'checkbox' ? !!el.checked : el.value;
      let errMsg = '';
      if (el.required && !String(el.value || '').trim()) errMsg = 'This field is required.';
      else if (typeof el.checkValidity === 'function' && !el.checkValidity()) errMsg = el.validationMessage || 'Invalid value.';
      el.classList.toggle('is-invalid', Boolean(errMsg));
      const box = el.closest('.mono-field');
      const errEl = box ? box.querySelector('.mono-error') : null;
      if (errEl) errEl.textContent = errMsg;
      if (errMsg && name) errors[name] = errMsg;
    }
    return { valid: Object.keys(errors).length === 0, data, errors };
  }
  static confirm(options = {}) {
    const opts = options || {};
    if (typeof window !== 'undefined' && typeof window.confirm === 'function' && !document.createElement('dialog').showModal) {
      return Promise.resolve(window.confirm(opts.message || 'Proceed?'));
    }
    return new Promise((resolve) => {
      const dlg = document.createElement('dialog');
      dlg.className = 'mono-dialog';
      const title = document.createElement('div');
      title.className = 'mono-section-title';
      title.textContent = opts.title || 'Confirm';
      const msg = document.createElement('p');
      msg.style.fontSize = '12px';
      msg.textContent = opts.message || 'Proceed?';
      const row = document.createElement('div');
      row.className = 'mono-row';
      row.style.justifyContent = 'flex-end';
      const btnCancel = document.createElement('button');
      btnCancel.type = 'button';
      btnCancel.className = 'mono-btn';
      btnCancel.textContent = opts.cancelText || 'Cancel';
      const btnOk = document.createElement('button');
      btnOk.type = 'button';
      btnOk.className = opts.danger ? 'mono-btn mono-btn-danger' : 'mono-btn mono-btn-primary';
      btnOk.textContent = opts.confirmText || 'Confirm';
      const finish = (v) => { try { dlg.close(); } catch (_) {} dlg.remove(); resolve(v); };
      btnCancel.addEventListener('click', () => finish(false));
      btnOk.addEventListener('click', () => finish(true));
      row.append(btnCancel, btnOk);
      dlg.append(title, msg, row);
      document.body.appendChild(dlg);
      dlg.showModal();
    });
  }
  static renderSegmentedBar(container, segments, total = 100) {
    if (!container) return;
    const safeTotal = Number.isFinite(total) && total > 0 ? total : 100;
    container.textContent = '';
    const bar = document.createElement('div');
    bar.className = 'mono-segmented-bar';
    for (const seg of (Array.isArray(segments) ? segments : [])) {
      const val = Array.isArray(seg) ? seg[0] : (seg && seg.value) || 0;
      const color = (Array.isArray(seg) ? seg[1] : (seg && seg.color)) || '#22C58B';
      if (val <= 0) continue;
      const el = document.createElement('div');
      el.className = 'mono-segmented-bar__seg';
      el.style.width = `${Math.min(100, (val / safeTotal) * 100).toFixed(2)}%`;
      el.style.backgroundColor = color;
      bar.appendChild(el);
    }
    container.appendChild(bar);
  }
  static toast(message, options = {}) {
    const level = String((options && options.level) || 'INFO').toUpperCase();
    let stack = document.querySelector('.mono-toast-stack');
    if (!stack) {
      stack = document.createElement('div');
      stack.className = 'mono-toast-stack';
      document.body.appendChild(stack);
    }
    const el = document.createElement('div');
    el.className = 'mono-toast';
    if (level === 'ACTIVE' || level === 'OK') el.classList.add('mono-toast--active');
    else if (level === 'WARN') el.classList.add('mono-toast--accent');
    else if (level === 'ERR' || level === 'ERROR') el.classList.add('mono-toast--danger');
    el.textContent = String(message);
    stack.appendChild(el);
    setTimeout(() => el.remove(), 3000);
  }
}
MonolithWeb.SCALE_MIN = 0.75;
MonolithWeb.SCALE_MAX = 2.0;
MonolithWeb.SCALE_STORAGE_KEY = 'monolith-ui-scale';
if (!customElements.get('monolith-shell')) {
  customElements.define('monolith-shell', class extends HTMLElement {
    connectedCallback() {
      if (this._built) return;
      this._built = true;
      const root = this.attachShadow({ mode: 'open' });
      const style = document.createElement('style');
      style.textContent = `
        :host { display:flex; flex-direction:column; height:100vh; overflow:hidden; background:var(--mono-canvas); color:var(--mono-text); }
        * { box-sizing:border-box; }
        .hdr { height:var(--mono-telemetry-h, 30px); background:var(--mono-surface); border-bottom:1px solid var(--mono-border); padding:0 14px; display:flex; align-items:center; justify-content:space-between; font-family:var(--font-mono); font-size:calc(11px * var(--mono-scale, 1)); }
        .brand { color:var(--mono-accent); font-weight:600; }
        .body { flex:1; display:flex; overflow:hidden; }
        .side { width:var(--mono-sidebar-w, 230px); background:var(--mono-surface); border-right:1px solid var(--mono-border); padding:12px; overflow-y:auto; }
        .main { flex:1; padding:18px; overflow-y:auto; }
        @media (max-width:720px) { .body { flex-direction:column; } .side { width:auto; border-right:0; border-bottom:1px solid var(--mono-border); } }
      `;
      const hdr = document.createElement('header');
      hdr.className = 'hdr';
      const brand = document.createElement('span');
      brand.className = 'brand';
      brand.textContent = this.getAttribute('brand') || 'MONOLITH';
      const right = document.createElement('slot');
      right.name = 'telemetry-right';
      hdr.append(brand, right);
      const body = document.createElement('div');
      body.className = 'body';
      const side = document.createElement('aside');
      side.className = 'side';
      const sideSlot = document.createElement('slot');
      sideSlot.name = 'sidebar';
      side.appendChild(sideSlot);
      const main = document.createElement('main');
      main.className = 'main';
      main.appendChild(document.createElement('slot'));
      body.append(side, main);
      root.append(style, hdr, body);
    }
  });
}
if (!customElements.get('monolith-stepper')) {
  customElements.define('monolith-stepper', class extends HTMLElement {
    connectedCallback() {
      if (this._built) return;
      this._built = true;
      this.classList.add('mono-stepper');
      this._label = document.createElement('span');
      this._val = document.createElement('span');
      this._val.style.color = 'var(--mono-accent)';
      this.append(this._label, this._val);
      this._sync();
      this.addEventListener('wheel', (e) => {
        e.preventDefault();
        const step = parseFloat(this.getAttribute('step') || '1') || 1;
        this.value = this.value + (e.deltaY < 0 ? step : -step);
        this.dispatchEvent(new CustomEvent('monolith:change', { detail: { value: this.value }, bubbles: true }));
      }, { passive: false });
    }
    _sync() {
      if (this._label) this._label.textContent = (this.getAttribute('label') || 'VAL').toUpperCase() + ' ';
      const dec = parseInt(this.getAttribute('decimals') || '0', 10) || 0;
      if (this._val) this._val.textContent = Number(this.value).toFixed(dec);
    }
    get value() { return parseFloat(this.getAttribute('value') || this.getAttribute('min') || '0') || 0; }
    set value(v) {
      const lo = parseFloat(this.getAttribute('min') || '0');
      const hi = parseFloat(this.getAttribute('max') || '100');
      const dec = parseInt(this.getAttribute('decimals') || '0', 10) || 0;
      const clamped = Math.min(hi, Math.max(lo, Number(v) || 0));
      this.setAttribute('value', clamped.toFixed(dec));
      this._sync();
    }
  });
}
if (!customElements.get('monolith-bar')) {
  customElements.define('monolith-bar', class extends HTMLElement {
    constructor() { super(); this._total = 100; this._segments = []; }
    set total(v) { this._total = Number(v) || 100; MonolithWeb.renderSegmentedBar(this, this._segments, this._total); }
    set segments(s) { this._segments = Array.isArray(s) ? s : []; MonolithWeb.renderSegmentedBar(this, this._segments, this._total); }
    connectedCallback() { MonolithWeb.renderSegmentedBar(this, this._segments, this._total); }
  });
}
if (!customElements.get('monolith-sparkline')) {
  customElements.define('monolith-sparkline', class extends HTMLElement {
    constructor() { super(); this._values = []; }
    set values(v) { this._values = Array.isArray(v) ? v : []; }
    connectedCallback() { this.textContent = ''; }
  });
}
if (!customElements.get('monolith-table')) {
  customElements.define('monolith-table', class extends HTMLElement {
    constructor() { super(); this._columns = []; this._rows = []; }
    connectedCallback() {
      if (!this._table) {
        const wrap = document.createElement('div');
        wrap.className = 'mono-table-wrap';
        this._table = document.createElement('table');
        this._table.className = 'mono-table';
        this._thead = document.createElement('thead');
        this._tbody = document.createElement('tbody');
        this._table.append(this._thead, this._tbody);
        wrap.appendChild(this._table);
        this.appendChild(wrap);
      }
      this._render();
    }
    set columns(c) { this._columns = Array.isArray(c) ? c : []; this._render(); }
    set rows(r) { this._rows = Array.isArray(r) ? r : []; this._render(); }
    _render() {
      if (!this._thead) return;
      this._thead.textContent = '';
      this._tbody.textContent = '';
      const htr = document.createElement('tr');
      for (const col of this._columns) {
        const th = document.createElement('th');
        th.textContent = col.label || col.key || col;
        htr.appendChild(th);
      }
      this._thead.appendChild(htr);
      for (const row of this._rows) {
        const tr = document.createElement('tr');
        for (const col of this._columns) {
          const td = document.createElement('td');
          const key = col.key || col;
          td.textContent = row[key] == null ? '' : String(row[key]);
          tr.appendChild(td);
        }
        tr.addEventListener('click', () => this.dispatchEvent(new CustomEvent('monolith:row-click', { detail: { row }, bubbles: true })));
        this._tbody.appendChild(tr);
      }
    }
  });
}
if (!customElements.get('monolith-tabs')) {
  customElements.define('monolith-tabs', class extends HTMLElement {
    connectedCallback() {
      if (this._bar) return;
      this._bar = document.createElement('div');
      this._bar.className = 'mono-tabs';
      this.insertBefore(this._bar, this.firstChild);
      this._panels = Array.from(this.children).filter((c) => c.hasAttribute && c.hasAttribute('data-tab-panel'));
      this._active = this.getAttribute('active') || (this._panels[0] && this._panels[0].getAttribute('data-tab-panel')) || '';
      this._render();
    }
    setTabs(tabs) {
      this._customLabels = Object.fromEntries((tabs || []).map((t) => [t.id, t.label]));
      this._render();
    }
    _render() {
      if (!this._bar) return;
      this._bar.textContent = '';
      for (const p of (this._panels || [])) {
        const id = p.getAttribute('data-tab-panel');
        p.style.display = id === this._active ? 'block' : 'none';
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = id === this._active ? 'mono-tab is-active' : 'mono-tab';
        btn.textContent = (this._customLabels && this._customLabels[id]) || p.getAttribute('data-tab-label') || id;
        btn.addEventListener('click', () => { this._active = id; this._render(); });
        this._bar.appendChild(btn);
      }
    }
    get active() { return this._active; }
    set active(id) { this._active = id; this._render(); }
  });
}
if (!customElements.get('monolith-console')) {
  customElements.define('monolith-console', class extends HTMLElement {
    connectedCallback() {
      if (this._out) return;
      const box = document.createElement('div');
      box.className = 'mono-console';
      const hdr = document.createElement('div');
      hdr.className = 'mono-console__header';
      hdr.textContent = this.getAttribute('title') || 'CONSOLE';
      this._out = document.createElement('div');
      this._out.className = 'mono-console__output';
      box.append(hdr, this._out);
      this.appendChild(box);
    }
    log(line, level = 'INFO') {
      if (!this._out) this.connectedCallback();
      const row = document.createElement('div');
      row.className = 'mono-console__line';
      if (level === 'WARN') row.classList.add('mono-console__line--warn');
      else if (level === 'ERR') row.classList.add('mono-console__line--err');
      row.textContent = `[${level}] ${line}`;
      this._out.appendChild(row);
      this._out.scrollTop = this._out.scrollHeight;
    }
    clear() { if (this._out) this._out.textContent = ''; }
  });
}
window.MonolithWeb = MonolithWeb;
""".strip()


class _MonolithWebController:
    """Thread-safe controller backing the stdlib Monolith Web UI HTTP server."""

    def __init__(self, backend):
        self.backend = backend
        self.api_token = secrets.token_urlsafe(24)
        self.static_dir = find_monolith_web_static_dir()
        self.fonts_available = bool(self.static_dir and (self.static_dir / "fonts").is_dir())
        self.lock = threading.Lock()
        self.cancel_event = threading.Event()
        self.job_running = False
        self.status_key = "tui_status_idle"
        self.progress_pct = 0.0
        self.speed_str = "N/A"
        self.eta_str = "N/A"
        self.speed_samples = []
        self.mem_samples = []
        self.logs = []
        self._next_log_id = 1
        self.pending_app_update = None
        self.pending_module_updates = {}
        self.exit_action = None
        self.server = None
        self.add_log(f"MONOLITH // YT-DOWNLOADER v{VERSION} ready ({backend.download_path})", level="ok")

    def _t(self, key):
        return self.backend._t(key)

    def add_log(self, msg, level="info"):
        """Append a timestamped log entry capped to 200 items."""
        entry = {
            "id": self._next_log_id,
            "ts": datetime.now().strftime("%H:%M:%S"),
            "level": level,
            "msg": str(msg),
        }
        with self.lock:
            self._next_log_id += 1
            self.logs.append(entry)
            if len(self.logs) > 200:
                self.logs = self.logs[-200:]
        return entry

    def snapshot(self):
        """Return JSON-serializable state snapshot for GET /api/state."""
        sys_metrics = get_monolith_system_metrics()
        with self.lock:
            if sys_metrics and sys_metrics.get("mem_total_gb", 0) > 0:
                self.mem_samples.append(sys_metrics["mem_percent"])
                if len(self.mem_samples) > 30:
                    self.mem_samples = self.mem_samples[-30:]
            cookie_badge = self.backend.cookie_browser or (
                "file" if self.backend.cookie_file else "none"
            )
            return {
                "version": VERSION,
                "framework_loaded": self.static_dir is not None,
                "fonts_available": self.fonts_available,
                "config": {
                    "download_path": self.backend.download_path,
                    "language": self.backend.language,
                    "embed_metadata": self.backend.embed_metadata,
                    "auto_check_updates": self.backend.auto_check_updates,
                    "cookie_browser": self.backend.cookie_browser,
                    "cookie_file": self.backend.cookie_file,
                    "ui_mode": self.backend.ui_mode,
                    "ui_scale": self.backend.ui_scale,
                },
                "telemetry": {
                    "ytdlp_version": self.backend.ytdlp_version,
                    "ytdlp_available": self.backend.ytdlp_available,
                    "ffmpeg_available": self.backend.ffmpeg_available,
                    "cookie_badge": cookie_badge,
                    "system": sys_metrics,
                    "mem_samples": list(self.mem_samples),
                },
                "job": {
                    "running": self.job_running,
                    "status_key": self.status_key,
                    "status_label": self._t(self.status_key),
                    "progress_pct": round(self.progress_pct, 1),
                    "speed_str": self.speed_str,
                    "eta_str": self.eta_str,
                    "speed_samples": list(self.speed_samples),
                },
                "logs": list(self.logs),
                "history": self.backend.load_history()[:50],
                "updates": {
                    "app_version": self.pending_app_update[0] if self.pending_app_update else None,
                    "modules": [
                        {"name": pkg, "current": cur, "latest": lat}
                        for pkg, (cur, lat) in self.pending_module_updates.items()
                    ],
                },
                "translations": dict(TRANSLATIONS.get(self.backend.language, TRANSLATIONS["en"])),
            }

    def fetch_info(self, raw_url):
        """Fetch video metadata and available qualities synchronously for the HTTP API."""
        cleaned = clean_url(raw_url)
        if not is_valid_youtube_url(cleaned):
            raise ValueError(self._t("invalid_url"))
        self.add_log(f"{self._t('fetching_info')} ({cleaned})", level="info")
        try:
            info = self.backend.extract_video_metadata(cleaned)
        except Exception as exc:
            if is_safari_permission_error(exc):
                hint = self._t("safari_permission_hint")
                self.add_log(hint, level="error")
                raise ValueError(hint) from exc
            if is_youtube_auth_error(exc):
                hint = self._t("youtube_auth_hint")
                self.add_log(hint, level="error")
                raise ValueError(hint) from exc
            self.add_log(str(exc), level="error")
            raise
        if not info:
            raise ValueError(self._t("fetch_fallback_warn"))
        result = dict(info)
        result["url"] = cleaned
        self.add_log(f"✔ {result['title']}", level="ok")
        return result

    def inspect_playlist(self, raw_url):
        """Inspect playlist metadata synchronously for the HTTP API."""
        cleaned = clean_url(raw_url, preserve_playlist=True)
        if not is_valid_youtube_url(cleaned):
            raise ValueError(self._t("invalid_url"))
        self.add_log(f"{self._t('fetching_info')} ({cleaned})", level="info")
        try:
            meta = self.backend.extract_playlist_metadata(cleaned)
        except Exception as exc:
            if is_safari_permission_error(exc):
                hint = self._t("safari_permission_hint")
                self.add_log(hint, level="error")
                raise ValueError(hint) from exc
            if is_youtube_auth_error(exc):
                hint = self._t("youtube_auth_hint")
                self.add_log(hint, level="error")
                raise ValueError(hint) from exc
            self.add_log(str(exc), level="error")
            raise
        if not meta or meta.get("count", 0) == 0:
            raise ValueError(self._t("playlist_empty"))
        self.add_log(f"✔ {meta['title']} ({meta['count']})", level="ok")
        return {
            "url": meta["url"],
            "title": meta["title"],
            "count": meta["count"],
        }

    def _set_job_progress(self, status_key, pct, speed_str, eta_str, speed_bytes=None):
        with self.lock:
            self.status_key = status_key
            self.progress_pct = max(0.0, min(100.0, float(pct)))
            self.speed_str = speed_str
            self.eta_str = eta_str
            if speed_bytes is not None and speed_bytes > 0:
                self.speed_samples.append(round(float(speed_bytes) / (1024.0 * 1024.0), 3))
                if len(self.speed_samples) > 30:
                    self.speed_samples = self.speed_samples[-30:]

    def start_download(self, payload):
        """Validate and launch a background download job ('video', 'audio', 'playlist', 'bulk')."""
        kind = str(payload.get("kind") or "video").strip().lower()
        if kind not in ("video", "audio", "playlist", "bulk"):
            raise ValueError("Unsupported download kind.")

        with self.lock:
            if self.job_running:
                raise RuntimeError("A download job is already running.")
            self.job_running = True
            self.cancel_event.clear()
            self.status_key = "tui_status_downloading"
            self.progress_pct = 0.0
            self.speed_str = "0 B/s"
            self.eta_str = "N/A"
            self.speed_samples = []

        if kind in ("video", "audio"):
            raw_url = str(payload.get("url") or "").strip()
            cleaned = clean_url(raw_url)
            if not is_valid_youtube_url(cleaned):
                with self.lock:
                    self.job_running = False
                    self.status_key = "tui_status_error"
                raise ValueError(self._t("invalid_url"))
            quality = str(payload.get("quality") or "best")
            audio_format = str(payload.get("audio_format") or "mp3")
            title_hint = str(payload.get("title") or "").strip() or raw_url
            fmt_type = "audio" if kind == "audio" else "video"
            threading.Thread(
                target=self._single_download_worker,
                args=(raw_url, cleaned, fmt_type, quality, audio_format, title_hint),
                daemon=True,
            ).start()
        elif kind == "playlist":
            raw_url = str(payload.get("url") or "").strip()
            cleaned = clean_url(raw_url, preserve_playlist=True)
            if not is_valid_youtube_url(cleaned):
                with self.lock:
                    self.job_running = False
                    self.status_key = "tui_status_error"
                raise ValueError(self._t("invalid_url"))
            fmt_type = "audio" if payload.get("format_type") == "audio" else "video"
            playlist_items = format_playlist_items_range(
                payload.get("playlist_start", 0),
                payload.get("playlist_end", 0),
            )
            threading.Thread(
                target=self._playlist_download_worker,
                args=(cleaned, fmt_type, playlist_items),
                daemon=True,
            ).start()
        else:
            urls_text = str(payload.get("urls_text") or "")
            raw_file = str(payload.get("file_path") or "").strip()
            urls = [ln.strip() for ln in urls_text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
            if not urls and raw_file:
                fpath = normalize_user_path(raw_file)
                if not fpath or not os.path.isfile(fpath):
                    with self.lock:
                        self.job_running = False
                        self.status_key = "tui_status_error"
                    raise ValueError(self._t("file_not_found"))
                with open(fpath, "r", encoding="utf-8") as handle:
                    urls = [ln.strip() for ln in handle if ln.strip() and not ln.lstrip().startswith("#")]
            if not urls:
                with self.lock:
                    self.job_running = False
                    self.status_key = "tui_status_error"
                raise ValueError(self._t("bulk_no_urls"))
            fmt_type = "audio" if payload.get("format_type") == "audio" else "video"
            threading.Thread(
                target=self._bulk_download_worker,
                args=(urls, fmt_type),
                daemon=True,
            ).start()

        return {"started": True, "kind": kind}

    def _single_download_worker(self, raw_url, cleaned, format_type, quality, audio_format, title_hint):
        self.add_log(
            f"[↓] {cleaned} ({format_type}:{quality if format_type == 'video' else audio_format})",
            level="info",
        )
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
                self._set_job_progress(
                    "tui_status_downloading",
                    pct,
                    format_speed(spd),
                    format_eta(d.get("eta")),
                    speed_bytes=spd,
                )
            elif status == "finished":
                self._set_job_progress(
                    "tui_status_downloading",
                    100.0,
                    self._t("status_postprocessing"),
                    "00:00",
                )

        ydl_opts["progress_hooks"] = [progress_hook]
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([cleaned])
            hist_quality = audio_format.upper() if format_type == "audio" else quality
            self.backend.save_to_history(raw_url, format_type, hist_quality, title_hint)
            self._set_job_progress("tui_status_complete", 100.0, self._t("tui_status_complete"), "00:00")
            self.add_log(f"✔ {self._t('download_complete')}", level="ok")
        except Exception as exc:
            if self.cancel_event.is_set():
                self._set_job_progress("tui_status_cancelled", 0.0, "N/A", "N/A")
                self.add_log(f"⚠ {self._t('download_interrupted')}", level="warn")
            else:
                self._set_job_progress("tui_status_error", 0.0, "N/A", "N/A")
                self.add_log(f"✖ {exc}", level="error")
                if is_safari_permission_error(exc):
                    self.add_log(self._t("safari_permission_hint"), level="warn")
                elif is_youtube_auth_error(exc):
                    self.add_log(self._t("youtube_auth_hint"), level="warn")
        finally:
            with self.lock:
                self.job_running = False

    def _playlist_download_worker(self, cleaned, format_type, playlist_items=None):
        range_tag = f" items={playlist_items}" if playlist_items else ""
        self.add_log(f"[≡] {cleaned} ({format_type}{range_tag})", level="info")
        try:
            meta = self.backend.extract_playlist_metadata(cleaned)
            if not meta or meta["count"] == 0:
                raise ValueError(self._t("playlist_empty"))
            total = meta["count"]
            completed_ids = set()
            anon_counter = [0]
            lock = threading.Lock()
            ydl_opts = build_ydl_opts(
                download_path=self.backend.download_path,
                format_type=format_type,
                quality="best",
                audio_format="mp3",
                embed_metadata=self.backend.embed_metadata,
                ffmpeg_available=self.backend.ffmpeg_available,
                mutagen_available=MUTAGEN_AVAILABLE,
                is_playlist=True,
                cookie_browser=self.backend.cookie_browser,
                cookie_file=self.backend.cookie_file,
            )
            if playlist_items:
                ydl_opts["playlist_items"] = playlist_items

            def _mark(info_dict):
                vid_id = (info_dict or {}).get("id")
                with lock:
                    if not vid_id:
                        anon_counter[0] += 1
                        vid_id = f"anon_{anon_counter[0]}"
                    completed_ids.add(vid_id)
                    done = min(len(completed_ids), total)
                self._set_job_progress(
                    "tui_status_downloading",
                    100.0 * done / total,
                    f"{done}/{total}",
                    "N/A",
                )

            def p_hook(d):
                if self.cancel_event.is_set():
                    raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
                status = d.get("status")
                if status == "downloading":
                    with lock:
                        done = min(len(completed_ids), total)
                    item_pct = compute_progress_percent(d) or 0.0
                    overall_pct = min(100.0, ((done + item_pct / 100.0) / total) * 100.0)
                    spd = d.get("speed")
                    self._set_job_progress(
                        "tui_status_downloading",
                        overall_pct,
                        f"{done + 1}/{total} • {format_speed(spd)}",
                        format_eta(d.get("eta")),
                        speed_bytes=spd,
                    )
                elif status == "finished" and not self.backend.ffmpeg_available:
                    _mark(d.get("info_dict"))

            def pp_hook(d):
                if d.get("status") == "finished":
                    _mark(d.get("info_dict"))

            ydl_opts["progress_hooks"] = [p_hook]
            if self.backend.ffmpeg_available:
                ydl_opts["postprocessor_hooks"] = [pp_hook]

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([meta["url"]])

            self.backend.save_to_history(cleaned, format_type, f"Playlist ({total})", meta["title"])
            self._set_job_progress("tui_status_complete", 100.0, f"{total}/{total}", "00:00")
            self.add_log(f"✔ {self._t('playlist_complete')}", level="ok")
        except Exception as exc:
            if self.cancel_event.is_set():
                self._set_job_progress("tui_status_cancelled", 0.0, "N/A", "N/A")
                self.add_log(f"⚠ {self._t('download_interrupted')}", level="warn")
            else:
                self._set_job_progress("tui_status_error", 0.0, "N/A", "N/A")
                self.add_log(f"✖ {exc}", level="error")
        finally:
            with self.lock:
                self.job_running = False

    def _bulk_download_worker(self, urls, format_type):
        total = len(urls)
        succeeded = 0
        failed = 0
        skipped = 0
        self.add_log(self._t("bulk_found_urls").format(total), level="info")
        try:
            for idx, raw_url in enumerate(urls, 1):
                if self.cancel_event.is_set():
                    break
                cleaned = clean_url(raw_url)
                if not is_valid_youtube_url(cleaned):
                    skipped += 1
                    self.add_log(f"✖ [{idx}/{total}] {self._t('invalid_url')}: {raw_url}", level="warn")
                    continue
                self.add_log(self._t("bulk_processing").format(idx, total, cleaned), level="info")
                ydl_opts = build_ydl_opts(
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

                def bulk_hook(d, item_idx=idx):
                    if self.cancel_event.is_set():
                        raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
                    if d.get("status") == "downloading":
                        item_pct = compute_progress_percent(d) or 0.0
                        overall_pct = min(100.0, (((item_idx - 1) + item_pct / 100.0) / total) * 100.0)
                        spd = d.get("speed")
                        self._set_job_progress(
                            "tui_status_downloading",
                            overall_pct,
                            f"{item_idx}/{total} • {format_speed(spd)}",
                            format_eta(d.get("eta")),
                            speed_bytes=spd,
                        )

                ydl_opts["progress_hooks"] = [bulk_hook]
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        ydl.download([cleaned])
                    succeeded += 1
                    self.backend.save_to_history(raw_url, format_type, "best", raw_url)
                except Exception as exc:
                    if self.cancel_event.is_set():
                        break
                    failed += 1
                    self.add_log(f"✖ [{idx}/{total}] {exc}", level="error")

            if self.cancel_event.is_set():
                self._set_job_progress("tui_status_cancelled", 0.0, "N/A", "N/A")
                self.add_log(f"⚠ {self._t('download_interrupted')}", level="warn")
            else:
                summary = self._t("bulk_summary").format(succeeded, failed, skipped)
                self._set_job_progress("tui_status_complete", 100.0, f"{succeeded}/{total}", "00:00")
                self.add_log(f"✔ {summary}", level="ok")
        finally:
            with self.lock:
                self.job_running = False

    def cancel_job(self):
        self.cancel_event.set()
        self.add_log(f"⚠ {self._t('download_cancelled')}", level="warn")
        return {"cancelled": True}

    def update_settings(self, payload):
        """Update and persist backend settings; triggers UI switch if requested."""
        with self.lock:
            if "download_path" in payload:
                new_path = normalize_user_path(str(payload["download_path"]))
                if not new_path:
                    raise ValueError(self._t("error_creating_dir"))
                try:
                    os.makedirs(new_path, exist_ok=True)
                except OSError as exc:
                    raise ValueError(f"{self._t('error_creating_dir')}: {exc}") from exc
                self.backend.download_path = new_path

            if "language" in payload:
                lang = str(payload["language"])
                if lang in TRANSLATIONS:
                    self.backend.language = lang

            if "embed_metadata" in payload:
                self.backend.embed_metadata = bool(payload["embed_metadata"])

            if "auto_check_updates" in payload:
                self.backend.auto_check_updates = bool(payload["auto_check_updates"])

            if "ui_scale" in payload:
                self.backend.ui_scale = clamp_ui_scale(payload["ui_scale"])

            if "cookie_source" in payload:
                src = str(payload["cookie_source"] or "none").strip().lower()
                if src == "none":
                    self.backend.cookie_browser = None
                    self.backend.cookie_file = None
                elif src == "file":
                    cpath = normalize_user_path(str(payload.get("cookie_file") or ""))
                    if not cpath or not os.path.isfile(cpath):
                        raise ValueError(self._t("file_not_found"))
                    self.backend.cookie_file = cpath
                    self.backend.cookie_browser = None
                elif src in SUPPORTED_COOKIE_BROWSERS:
                    self.backend.cookie_browser = src
                    self.backend.cookie_file = None
                else:
                    raise ValueError("Unsupported cookie source.")

            switching_to = None
            if "ui_mode" in payload:
                new_mode = str(payload["ui_mode"])
                if new_mode not in VALID_UI_MODES:
                    raise ValueError(f"Invalid ui_mode: {new_mode}")
                self.backend.ui_mode = new_mode
                if payload.get("switch_now") and new_mode != "web":
                    switching_to = new_mode

            self.backend.save_config()

        self.add_log(f"✔ {self._t('settings_saved')}", level="ok")
        if switching_to:
            self.exit_action = ("switch_ui", switching_to)
            self.request_shutdown()
        return {"saved": True, "switching_to": switching_to}

    def run_startup_check(self):
        """Check GitHub + PyPI concurrently on startup when enabled."""
        def worker():
            self.check_updates(target="all", quiet=True)
        threading.Thread(target=worker, daemon=True).start()

    def check_updates(self, target="all", quiet=False):
        """Check for app and/or library updates in background."""
        if not quiet:
            self.add_log(f"★ {self._t('checking_updates')}", level="info")
        if target in ("all", "app"):
            try:
                rv, content = fetch_app_update(timeout=STARTUP_UPDATE_TIMEOUT if quiet else 10)
                if rv and content and parse_version(rv) > parse_version(VERSION):
                    with self.lock:
                        self.pending_app_update = (rv, content)
                    self.add_log(self._t("app_update_available").format(rv), level="warn")
                elif not quiet:
                    self.add_log(f"✔ {self._t('app_up_to_date')}", level="ok")
            except Exception as exc:
                if not quiet:
                    self.add_log(f"✖ {self._t('github_error')}: {exc}", level="error")

        if target in ("all", "libs"):
            try:
                mods = fetch_module_updates(
                    timeout=STARTUP_UPDATE_TIMEOUT if quiet else 10,
                    ignore_errors=quiet,
                )
                with self.lock:
                    self.pending_module_updates = mods
                if mods:
                    self.add_log(
                        self._t("tui_update_banner_libs").format(", ".join(mods.keys())),
                        level="warn",
                    )
                elif not quiet:
                    self.add_log(f"✔ {self._t('up_to_date')}", level="ok")
            except Exception as exc:
                if not quiet:
                    self.add_log(f"✖ {self._t('updating_libs_check_error')}: {exc}", level="error")

    def apply_update(self, target):
        """Trigger app or module update on server exit."""
        with self.lock:
            if target == "app" and self.pending_app_update:
                self.exit_action = ("apply_app_update", self.pending_app_update[1])
            elif target == "libs" and self.pending_module_updates:
                self.exit_action = ("apply_lib_updates", list(self.pending_module_updates.keys()))
            else:
                raise ValueError("No pending update available.")
        self.request_shutdown()
        return {"applying": target}

    def request_shutdown(self):
        """Shut down the local HTTP server gracefully after returning HTTP response."""
        self.cancel_event.set()
        srv = self.server
        if srv is not None:
            threading.Timer(0.15, srv.shutdown).start()


def build_monolith_web_html(controller):
    """Build the full Monolith UI v2.0 workbench page for YouTube Downloader."""
    token_json = json.dumps(controller.api_token)
    t_initial = controller._t
    brand = f"MONOLITH // YT-DOWNLOADER v{VERSION}"
    initial_scale = clamp_ui_scale(controller.backend.ui_scale)
    return f"""<!DOCTYPE html>
<html lang="{controller.backend.language}" style="--mono-scale: {initial_scale};">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{brand}</title>
  <link rel="stylesheet" href="/monolith/monolith.css">
  <script src="/monolith/monolith.js" defer></script>
  <style>
    .yt-sidebar-wrap {{ display: flex; flex-direction: column; height: 100%; justify-content: space-between; gap: calc(10px * var(--mono-scale, 1)); }}
    .yt-nav-btn {{
      width: 100%; display: flex; align-items: center; justify-content: space-between; text-align: left; font-family: var(--font-mono);
      font-size: calc(11px * var(--mono-scale, 1)); padding: calc(7px * var(--mono-scale, 1)) calc(10px * var(--mono-scale, 1));
      border-radius: var(--mono-radius); border: 1px solid transparent; border-left: calc(3px * var(--mono-scale, 1)) solid transparent;
      background: transparent; color: var(--mono-text-secondary); cursor: pointer;
    }}
    .yt-nav-btn:hover {{ background: var(--mono-elevated); color: var(--mono-text); }}
    .yt-nav-btn.is-active {{ background: var(--mono-elevated); color: var(--mono-accent); border-color: var(--mono-border); border-left-color: var(--mono-accent); }}
    .yt-main-wrap {{ display: flex; flex-direction: column; gap: calc(14px * var(--mono-scale, 1)); max-width: calc(1080px * var(--mono-scale, 1)); margin: 0 auto; }}
    .yt-view {{ display: none; flex-direction: column; gap: calc(14px * var(--mono-scale, 1)); }}
    .yt-view.is-active {{ display: flex; }}
    .yt-metric-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(calc(150px * var(--mono-scale, 1)), 1fr)); gap: calc(10px * var(--mono-scale, 1)); }}
    .yt-metric-card {{ background: var(--mono-canvas); border: 1px solid var(--mono-border); border-radius: var(--mono-radius); padding: calc(9px * var(--mono-scale, 1)) calc(11px * var(--mono-scale, 1)); }}
    .yt-metric-k {{ font-family: var(--font-mono); font-size: calc(10px * var(--mono-scale, 1)); color: var(--mono-muted); text-transform: uppercase; }}
    .yt-metric-v {{ font-family: var(--font-mono); font-size: calc(13px * var(--mono-scale, 1)); font-weight: 600; color: var(--mono-hardware); margin-top: calc(3px * var(--mono-scale, 1)); word-break: break-word; }}
    .yt-hidden {{ display: none !important; }}
    .yt-banner {{ border-color: rgba(245, 165, 36, 0.55); background: var(--mono-elevated); }}
    .yt-dock {{ position: sticky; bottom: 0; background: var(--mono-surface); z-index: 10; }}
    .yt-pre {{ white-space: pre-wrap; font-family: var(--font-mono); font-size: calc(12px * var(--mono-scale, 1)); color: var(--mono-text-secondary); margin: 0; line-height: 1.5; }}
    .yt-tab-panel {{ margin-top: calc(10px * var(--mono-scale, 1)); }}
  </style>
</head>
<body>
  <monolith-shell id="shell" brand="{brand}" status="READY">
    <div slot="telemetry-right" class="mono-row" style="gap:calc(8px * var(--mono-scale, 1));">
      <span class="mono-status-dot mono-status-dot--active" id="sys-dot"></span>
      <span class="mono-badge yt-hidden" id="badge-sys"></span>
      <span class="mono-badge" id="badge-ytdlp">YT-DLP</span>
      <span class="mono-badge" id="badge-ffmpeg">FFMPEG</span>
      <span class="mono-badge" id="badge-cookies">COOKIES</span>
      <span class="mono-badge mono-badge--accent" id="badge-lang">EN</span>
      <button type="button" class="mono-btn mono-btn-danger mono-btn--sm" id="btn-shutdown">{t_initial('web_btn_shutdown')}</button>
    </div>

    <div slot="sidebar" class="yt-sidebar-wrap">
      <div class="mono-stack" style="gap:calc(5px * var(--mono-scale, 1));">
        <div class="mono-section-title" id="nav-ops-title">{t_initial('tui_nav_operations')}</div>
        <button type="button" class="yt-nav-btn is-active" data-view="view-video" id="nav-video"><span class="yt-nav-lbl"></span><span class="mono-kbd">1</span></button>
        <button type="button" class="yt-nav-btn" data-view="view-audio" id="nav-audio"><span class="yt-nav-lbl"></span><span class="mono-kbd">2</span></button>
        <button type="button" class="yt-nav-btn" data-view="view-playlist" id="nav-playlist"><span class="yt-nav-lbl"></span><span class="mono-kbd">3</span></button>
        <button type="button" class="yt-nav-btn" data-view="view-bulk" id="nav-bulk"><span class="yt-nav-lbl"></span><span class="mono-kbd">4</span></button>
        <button type="button" class="yt-nav-btn" data-view="view-history" id="nav-history"><span class="yt-nav-lbl"></span><span class="mono-kbd">5</span></button>
        <button type="button" class="yt-nav-btn" data-view="view-settings" id="nav-settings"><span class="yt-nav-lbl"></span><span class="mono-kbd">6</span></button>
        <button type="button" class="yt-nav-btn" data-view="view-about" id="nav-about"><span class="yt-nav-lbl"></span><span class="mono-kbd">7</span></button>
      </div>
      <div class="mono-stack" style="gap:calc(6px * var(--mono-scale, 1)); border-top:1px solid var(--mono-border); padding-top:calc(10px * var(--mono-scale, 1));">
        <button type="button" class="mono-btn mono-btn--sm" id="btn-toggle-expert">{t_initial('web_mode_standard')}</button>
        <div class="mono-hint mono-font" id="sidebar-path" style="word-break:break-all;"></div>
        <div class="mono-hint mono-font" id="sidebar-fw"></div>
        <div class="mono-hint mono-font" id="sidebar-fonts"></div>
      </div>
    </div>

    <div class="yt-main-wrap">
      <section class="mono-card yt-banner yt-hidden" id="update-banner">
        <div class="mono-row" style="justify-content:space-between;">
          <span class="mono-font" style="color:var(--mono-accent); font-size:calc(12px * var(--mono-scale, 1));" id="update-banner-text"></span>
          <div class="mono-row">
            <button type="button" class="mono-btn mono-btn-primary mono-btn--sm yt-hidden" id="btn-apply-app"></button>
            <button type="button" class="mono-btn mono-btn-success mono-btn--sm yt-hidden" id="btn-apply-libs"></button>
          </div>
        </div>
      </section>

      <!-- Expert System Telemetry Card -->
      <section class="mono-card mono-stack expert-only" id="expert-telemetry-card" style="background:var(--mono-elevated);">
        <div class="mono-row" style="justify-content:space-between;">
          <div class="mono-section-title" id="lbl-sys-telemetry"></div>
          <span class="mono-badge" id="badge-sys-scale">100%</span>
        </div>
        <div class="yt-metric-grid">
          <div class="yt-metric-card">
            <div class="yt-metric-k" id="lbl-sys-mem"></div>
            <div class="yt-metric-v" id="val-sys-mem">—</div>
            <monolith-bar id="sys-mem-bar" total="100" style="margin-top:6px;"></monolith-bar>
          </div>
          <div class="yt-metric-card">
            <div class="yt-metric-k" id="lbl-sys-load"></div>
            <div class="yt-metric-v" id="val-sys-load" style="color:var(--mono-active);">—</div>
          </div>
          <div class="yt-metric-card">
            <div class="yt-metric-k">RAM %</div>
            <monolith-sparkline id="sys-mem-spark" color="var(--mono-hardware)" width="100%" height="26"></monolith-sparkline>
          </div>
        </div>
      </section>

      <!-- Video View -->
      <section class="yt-view is-active" id="view-video">
        <form id="form-video" class="mono-card mono-form" novalidate>
          <div class="mono-section-title" id="lbl-video-head"></div>
          <div class="mono-field">
            <label class="mono-label mono-label--required" for="video-url" id="lbl-video-url"></label>
            <div class="mono-input-group">
              <span class="mono-input-addon">URL</span>
              <input id="video-url" name="url" class="mono-input" type="url" placeholder="https://www.youtube.com/watch?v=..." required>
              <button type="button" class="mono-btn" id="btn-video-fetch"></button>
            </div>
            <div class="mono-error"></div>
          </div>
          <div class="mono-field">
            <label class="mono-label" for="video-quality" id="lbl-video-quality"></label>
            <select id="video-quality" name="quality" class="mono-select"></select>
            <div class="mono-error"></div>
          </div>
          <div class="mono-row">
            <button type="submit" class="mono-btn mono-btn-primary" id="btn-video-dl"></button>
            <button type="button" class="mono-btn mono-btn-danger" id="btn-video-cancel" disabled></button>
          </div>
        </form>
        <div class="mono-card mono-stack">
          <div class="mono-section-title" id="lbl-video-info-head"></div>
          <div id="video-title" style="font-weight:600; color:var(--mono-text);">—</div>
          <div class="yt-metric-grid">
            <div class="yt-metric-card"><div class="yt-metric-k" id="lbl-vm-ch"></div><div class="yt-metric-v" id="vm-ch">—</div></div>
            <div class="yt-metric-card"><div class="yt-metric-k" id="lbl-vm-dur"></div><div class="yt-metric-v" id="vm-dur" style="color:var(--mono-accent);">—</div></div>
            <div class="yt-metric-card"><div class="yt-metric-k" id="lbl-vm-views"></div><div class="yt-metric-v" id="vm-views" style="color:var(--mono-active);">—</div></div>
            <div class="yt-metric-card"><div class="yt-metric-k" id="lbl-vm-date"></div><div class="yt-metric-v" id="vm-date" style="color:var(--mono-text);">—</div></div>
          </div>
        </div>
      </section>

      <!-- Audio View -->
      <section class="yt-view" id="view-audio">
        <form id="form-audio" class="mono-card mono-form" novalidate>
          <div class="mono-section-title" id="lbl-audio-head"></div>
          <div class="mono-field">
            <label class="mono-label mono-label--required" for="audio-url" id="lbl-audio-url"></label>
            <div class="mono-input-group">
              <span class="mono-input-addon">URL</span>
              <input id="audio-url" name="url" class="mono-input" type="url" placeholder="https://www.youtube.com/watch?v=..." required>
              <button type="button" class="mono-btn" id="btn-audio-fetch"></button>
            </div>
            <div class="mono-error"></div>
          </div>
          <div class="mono-field">
            <label class="mono-label" for="audio-fmt" id="lbl-audio-fmt"></label>
            <select id="audio-fmt" name="audio_format" class="mono-select">
              <option value="mp3">MP3</option>
              <option value="m4a">M4A</option>
              <option value="flac">FLAC</option>
              <option value="wav">WAV</option>
            </select>
            <div class="mono-error"></div>
          </div>
          <div class="mono-hint" id="audio-tag-note"></div>
          <div class="mono-row">
            <button type="submit" class="mono-btn mono-btn-primary" id="btn-audio-dl"></button>
            <button type="button" class="mono-btn mono-btn-danger" id="btn-audio-cancel" disabled></button>
          </div>
        </form>
        <div class="mono-card mono-stack">
          <div class="mono-section-title" id="lbl-audio-info-head"></div>
          <div id="audio-title" style="font-weight:600; color:var(--mono-text);">—</div>
          <div class="yt-metric-grid">
            <div class="yt-metric-card"><div class="yt-metric-k" id="lbl-am-ch"></div><div class="yt-metric-v" id="am-ch">—</div></div>
            <div class="yt-metric-card"><div class="yt-metric-k" id="lbl-am-dur"></div><div class="yt-metric-v" id="am-dur" style="color:var(--mono-accent);">—</div></div>
            <div class="yt-metric-card"><div class="yt-metric-k" id="lbl-am-views"></div><div class="yt-metric-v" id="am-views" style="color:var(--mono-active);">—</div></div>
            <div class="yt-metric-card"><div class="yt-metric-k" id="lbl-am-date"></div><div class="yt-metric-v" id="am-date" style="color:var(--mono-text);">—</div></div>
          </div>
        </div>
      </section>

      <!-- Playlist View -->
      <section class="yt-view" id="view-playlist">
        <form id="form-playlist" class="mono-card mono-form" novalidate>
          <div class="mono-section-title" id="lbl-pl-head"></div>
          <div class="mono-field">
            <label class="mono-label mono-label--required" for="pl-url" id="lbl-pl-url"></label>
            <div class="mono-input-group">
              <span class="mono-input-addon">LIST</span>
              <input id="pl-url" name="url" class="mono-input" type="url" placeholder="https://www.youtube.com/playlist?list=..." required>
              <button type="button" class="mono-btn" id="btn-pl-inspect"></button>
            </div>
            <div class="mono-error"></div>
          </div>
          <div class="mono-field">
            <label class="mono-label" for="pl-fmt" id="lbl-pl-fmt"></label>
            <select id="pl-fmt" name="format_type" class="mono-select">
              <option value="video"></option>
              <option value="audio"></option>
            </select>
            <div class="mono-error"></div>
          </div>
          <div class="mono-card expert-only" style="background:var(--mono-canvas);">
            <div class="mono-hint" id="lbl-pl-range-note" style="margin-bottom:8px;"></div>
            <div class="mono-row">
              <monolith-stepper id="step-pl-start" label="Start" value="0" min="0" max="9999" step="1" decimals="0"></monolith-stepper>
              <monolith-stepper id="step-pl-end" label="End" value="0" min="0" max="9999" step="1" decimals="0"></monolith-stepper>
            </div>
          </div>
          <div class="mono-font" id="pl-info-box" style="font-size:calc(12px * var(--mono-scale, 1)); color:var(--mono-hardware);">—</div>
          <div class="mono-row">
            <button type="submit" class="mono-btn mono-btn-primary" id="btn-pl-dl"></button>
            <button type="button" class="mono-btn mono-btn-danger" id="btn-pl-cancel" disabled></button>
          </div>
        </form>
      </section>

      <!-- Bulk View -->
      <section class="yt-view" id="view-bulk">
        <div class="mono-card mono-stack">
          <div class="mono-section-title" id="lbl-bulk-head"></div>
          <monolith-tabs id="bulk-tabs" active="tab-paste">
            <div data-tab-panel="tab-paste" data-tab-label="Paste URLs" class="yt-tab-panel">
              <div class="mono-field">
                <label class="mono-label" for="bulk-urls" id="lbl-bulk-urls"></label>
                <textarea id="bulk-urls" class="mono-textarea" placeholder="https://youtu.be/...&#10;https://www.youtube.com/watch?v=..."></textarea>
              </div>
            </div>
            <div data-tab-panel="tab-file" data-tab-label="Local .txt File" class="yt-tab-panel" style="display:none;">
              <div class="mono-field">
                <label class="mono-label" for="bulk-file" id="lbl-bulk-file"></label>
                <input id="bulk-file" class="mono-input" type="text" placeholder="/path/to/urls.txt">
              </div>
            </div>
          </monolith-tabs>
          <div class="mono-field">
            <label class="mono-label" for="bulk-fmt" id="lbl-bulk-fmt"></label>
            <select id="bulk-fmt" class="mono-select">
              <option value="video"></option>
              <option value="audio"></option>
            </select>
          </div>
          <div class="mono-row">
            <button type="button" class="mono-btn mono-btn-primary" id="btn-bulk-start"></button>
            <button type="button" class="mono-btn mono-btn-danger" id="btn-bulk-cancel" disabled></button>
          </div>
        </div>
      </section>

      <!-- History View -->
      <section class="yt-view" id="view-history">
        <div class="mono-card mono-stack">
          <div class="mono-row" style="justify-content:space-between;">
            <div>
              <div class="mono-section-title" id="lbl-hist-head"></div>
              <div class="mono-hint" id="lbl-hist-hint" style="margin-top:3px;"></div>
            </div>
            <div class="mono-row">
              <button type="button" class="mono-btn mono-btn--sm" id="btn-hist-refresh"></button>
              <button type="button" class="mono-btn mono-btn-danger mono-btn--sm" id="btn-hist-clear"></button>
            </div>
          </div>
          <monolith-table id="hist-table" searchable page-size="10"></monolith-table>
        </div>
      </section>

      <!-- Settings View -->
      <section class="yt-view" id="view-settings">
        <div class="mono-card mono-stack">
          <div class="mono-section-title" id="lbl-set-head"></div>
          <monolith-tabs id="settings-tabs" active="tab-general">
            <div data-tab-panel="tab-general" data-tab-label="General & Scale" class="yt-tab-panel mono-stack">
              <div class="mono-field">
                <label class="mono-label" for="set-path" id="lbl-set-path"></label>
                <div class="mono-input-group">
                  <span class="mono-input-addon">DIR</span>
                  <input id="set-path" class="mono-input" type="text">
                  <button type="button" class="mono-btn mono-btn-primary" id="btn-set-path"></button>
                </div>
              </div>
              <div class="mono-form-grid">
                <div class="mono-field">
                  <label class="mono-label" for="set-ui-mode" id="lbl-set-ui"></label>
                  <div class="mono-row">
                    <select id="set-ui-mode" class="mono-select" style="flex:1;"></select>
                    <button type="button" class="mono-btn mono-btn-primary" id="btn-set-ui-switch"></button>
                  </div>
                </div>
                <div class="mono-field">
                  <label class="mono-label" for="set-lang" id="lbl-set-lang"></label>
                  <select id="set-lang" class="mono-select">
                    <option value="en">English</option>
                    <option value="ru">Русский</option>
                  </select>
                </div>
              </div>
              <div class="mono-field">
                <label class="mono-label" id="lbl-set-scale"></label>
                <div class="mono-row">
                  <monolith-stepper id="step-ui-scale" label="Scale" value="{initial_scale:.2f}" min="0.75" max="2.00" step="0.05" decimals="2"></monolith-stepper>
                  <div class="mono-btn-group" role="group" aria-label="UI scale presets">
                    <button type="button" class="mono-btn mono-btn--sm" data-scale="0.85">85%</button>
                    <button type="button" class="mono-btn mono-btn--sm" data-scale="1.00">100%</button>
                    <button type="button" class="mono-btn mono-btn--sm" data-scale="1.25">125%</button>
                    <button type="button" class="mono-btn mono-btn--sm" data-scale="1.50">150%</button>
                  </div>
                  <button type="button" class="mono-btn mono-btn--sm" id="btn-scale-reset"></button>
                </div>
              </div>
              <div class="mono-row" style="gap:calc(20px * var(--mono-scale, 1));">
                <label class="mono-row" style="cursor:pointer; font-size:calc(12px * var(--mono-scale, 1));">
                  <input id="set-meta" class="mono-toggle" type="checkbox">
                  <span id="lbl-set-meta"></span>
                </label>
                <label class="mono-row" style="cursor:pointer; font-size:calc(12px * var(--mono-scale, 1));">
                  <input id="set-autoupd" class="mono-toggle" type="checkbox">
                  <span id="lbl-set-autoupd"></span>
                </label>
              </div>
            </div>

            <div data-tab-panel="tab-auth-updates" data-tab-label="Cookies & Updates" class="yt-tab-panel mono-stack" style="display:none;">
              <div class="mono-section-title" id="lbl-cookie-head"></div>
              <div class="mono-hint" id="lbl-cookie-note"></div>
              <div class="mono-form-grid">
                <div class="mono-field">
                  <label class="mono-label" for="set-cookie-src" id="lbl-cookie-src"></label>
                  <select id="set-cookie-src" class="mono-select"></select>
                </div>
                <div class="mono-field yt-hidden" id="cookie-file-wrap">
                  <label class="mono-label" for="set-cookie-file">cookies.txt</label>
                  <input id="set-cookie-file" class="mono-input" type="text" placeholder="/path/to/cookies.txt">
                </div>
              </div>
              <div class="mono-row">
                <button type="button" class="mono-btn mono-btn-primary" id="btn-set-cookies"></button>
                <button type="button" class="mono-btn" id="btn-check-libs"></button>
                <button type="button" class="mono-btn" id="btn-check-app"></button>
              </div>
            </div>
          </monolith-tabs>
        </div>
      </section>

      <!-- About View -->
      <section class="yt-view" id="view-about">
        <div class="mono-card mono-stack">
          <div class="mono-section-title" id="lbl-about-head"></div>
          <pre class="yt-pre" id="about-body"></pre>
        </div>
      </section>

      <!-- Live Telemetry & Console Dock -->
      <section class="mono-card mono-stack yt-dock">
        <div class="mono-row" style="justify-content:space-between;">
          <div class="mono-row" style="flex:1; min-width:240px;">
            <span class="mono-badge" id="dl-status-badge">IDLE</span>
            <div style="flex:1; min-width:140px;">
              <monolith-bar id="dl-bar" total="100"></monolith-bar>
            </div>
            <span class="mono-font" style="font-size:calc(11px * var(--mono-scale, 1)); color:var(--mono-hardware);" id="dl-meta">0% • N/A • ETA: N/A</span>
          </div>
          <monolith-sparkline id="dl-spark" color="var(--mono-hardware)" width="170" height="24"></monolith-sparkline>
        </div>
        <monolith-console id="dl-console" title="MONOLITH TELEMETRY LOG" max-lines="200"></monolith-console>
      </section>
    </div>
  </monolith-shell>

  <script>
  (function () {{
    const TOKEN = {token_json};
    let state = null;
    let lastLogId = 0;
    let lastHistorySig = '';
    let cachedVideoTitle = '';
    let cachedAudioTitle = '';
    let settingsInitialized = false;

    const $ = (id) => document.getElementById(id);

    function toast(msg, level = 'INFO') {{
      if (window.MonolithWeb && typeof window.MonolithWeb.toast === 'function') {{
        window.MonolithWeb.toast(msg, {{ level }});
      }}
    }}

    async function confirmAction(opts) {{
      if (window.MonolithWeb && typeof window.MonolithWeb.confirm === 'function') {{
        return await window.MonolithWeb.confirm(opts);
      }}
      return true;
    }}

    function validateFormEl(formEl) {{
      if (window.MonolithWeb && typeof window.MonolithWeb.validateForm === 'function') {{
        return window.MonolithWeb.validateForm(formEl);
      }}
      return {{ valid: true, data: {{}}, errors: {{}} }};
    }}

    function syncScaleUI(scaleVal) {{
      const s = window.MonolithWeb && typeof window.MonolithWeb.clampScale === 'function'
        ? window.MonolithWeb.clampScale(scaleVal)
        : Number(scaleVal) || 1.0;
      if (window.MonolithWeb && typeof window.MonolithWeb.setScale === 'function') {{
        window.MonolithWeb.setScale(s, {{ persist: true }});
      }} else {{
        document.documentElement.style.setProperty('--mono-scale', String(s));
      }}
      const st = $('step-ui-scale');
      if (st && Math.abs(Number(st.value) - s) > 0.005) st.value = s;
      const pct = Math.round(s * 100);
      $('badge-sys-scale').textContent = `${{pct}}%`;
      document.querySelectorAll('[data-scale]').forEach((btn) => {{
        const match = Math.abs(parseFloat(btn.dataset.scale) - s) < 0.015;
        btn.classList.toggle('mono-btn-primary', match);
      }});
    }}

    async function apiGet(path) {{
      const res = await fetch(path, {{ cache: 'no-store' }});
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || res.statusText);
      return data;
    }}

    async function apiPost(path, body = {{}}) {{
      const res = await fetch(path, {{
        method: 'POST',
        headers: {{
          'Content-Type': 'application/json',
          'X-Monolith-Token': TOKEN,
        }},
        body: JSON.stringify(body),
      }});
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || res.statusText);
      return data;
    }}

    function t(key) {{
      return (state && state.translations && state.translations[key]) || key;
    }}

    function switchView(viewId) {{
      document.querySelectorAll('.yt-view').forEach((el) => el.classList.toggle('is-active', el.id === viewId));
      document.querySelectorAll('.yt-nav-btn').forEach((btn) => btn.classList.toggle('is-active', btn.dataset.view === viewId));
    }}

    function updateAudioTagHint() {{
      if (!state) return;
      const fmt = $('audio-fmt').value;
      const noteEl = $('audio-tag-note');
      if (!state.config.embed_metadata) noteEl.textContent = t('tui_audio_tag_off');
      else if (fmt === 'wav') noteEl.textContent = t('tui_audio_wav_hint');
      else noteEl.textContent = t('tui_audio_tag_on');
    }}

    function populateSelectOptions(selectEl, items, preserveValue) {{
      const cur = preserveValue !== undefined ? preserveValue : selectEl.value;
      selectEl.textContent = '';
      for (const [label, value] of items) {{
        const opt = document.createElement('option');
        opt.value = value;
        opt.textContent = label;
        selectEl.appendChild(opt);
      }}
      if (items.some((x) => x[1] === cur)) selectEl.value = cur;
    }}

    function renderHistoryTable(rows) {{
      const tbl = $('hist-table');
      if (!tbl) return;
      const sig = JSON.stringify([state && state.config.language, rows || []]);
      if (sig === lastHistorySig) return;
      lastHistorySig = sig;
      const badgeTone = {{}};
      badgeTone[t('video_label')] = 'hardware';
      badgeTone[t('audio_label')] = 'accent';
      tbl.columns = [
        {{ key: 'num', label: '#', numeric: true }},
        {{ key: 'title', label: t('col_title') }},
        {{ key: 'format', label: t('col_format'), badge: badgeTone }},
        {{ key: 'quality', label: t('col_quality') }},
        {{ key: 'date', label: t('col_date') }},
      ];
      tbl.setAttribute('empty-text', t('no_history'));
      tbl.rows = (rows || []).map((item, idx) => ({{
        num: idx + 1,
        title: item.title || item.url || 'Unknown',
        format: item.format === 'audio' ? t('audio_label') : t('video_label'),
        quality: String(item.quality || 'best'),
        date: String(item.timestamp || '').slice(0, 10),
        _url: item.url || '',
        _fmt: item.format || 'video',
      }}));
    }}

    function applyLabelsAndState(s) {{
      state = s;
      document.documentElement.lang = s.config.language;

      const navMap = [
        ['nav-video', 'tui_nav_video'], ['nav-audio', 'tui_nav_audio'],
        ['nav-playlist', 'tui_nav_playlist'], ['nav-bulk', 'tui_nav_bulk'],
        ['nav-history', 'tui_nav_history'], ['nav-settings', 'tui_nav_settings'],
        ['nav-about', 'tui_nav_about'],
      ];
      for (const [id, key] of navMap) {{
        const lbl = $(id).querySelector('.yt-nav-lbl');
        const cleanText = t(key).replace(/^F\\d+\\s+/, '');
        if (lbl) lbl.textContent = cleanText;
        else $(id).textContent = cleanText;
      }}

      $('nav-ops-title').textContent = t('tui_nav_operations');
      $('btn-shutdown').textContent = t('web_btn_shutdown');
      $('btn-toggle-expert').textContent = document.body.classList.contains('expert-mode') ? t('web_mode_expert') : t('web_mode_standard');
      $('sidebar-path').textContent = s.config.download_path;
      $('sidebar-fw').textContent = s.framework_loaded ? t('web_framework_loaded') : t('web_framework_fallback');
      $('sidebar-fonts').textContent = s.fonts_available ? t('web_fonts_offline') : t('web_fonts_system');

      const ytdlpB = $('badge-ytdlp');
      ytdlpB.textContent = `YT-DLP ${{s.telemetry.ytdlp_version}}`;
      ytdlpB.className = s.telemetry.ytdlp_available ? 'mono-badge mono-badge--active' : 'mono-badge mono-badge--danger';

      const ffB = $('badge-ffmpeg');
      ffB.textContent = s.telemetry.ffmpeg_available ? 'FFMPEG OK' : 'FFMPEG MISSING';
      ffB.className = s.telemetry.ffmpeg_available ? 'mono-badge mono-badge--active' : 'mono-badge mono-badge--danger';

      $('badge-cookies').textContent = `COOKIES ${{s.telemetry.cookie_badge}}`;
      $('badge-lang').textContent = s.config.language.toUpperCase();

      // Host System Telemetry (monolith_ui.telemetry)
      const sys = s.telemetry && s.telemetry.system;
      const sysBadge = $('badge-sys');
      if (sys && sys.mem_total_gb > 0) {{
        sysBadge.classList.remove('yt-hidden');
        sysBadge.textContent = `MEM ${{sys.mem_used_gb.toFixed(1)}}/${{sys.mem_total_gb.toFixed(1)}}G | LOAD ${{sys.load_1m.toFixed(2)}}`;
        $('val-sys-mem').textContent = `${{sys.mem_used_gb.toFixed(1)}} / ${{sys.mem_total_gb.toFixed(1)}} GB (${{sys.mem_percent.toFixed(0)}}%)`;
        $('val-sys-load').textContent = `${{sys.load_1m.toFixed(2)}}`;
        const memBar = $('sys-mem-bar');
        if (memBar && 'segments' in memBar) {{
          memBar.total = 100;
          memBar.segments = [[sys.mem_percent, sys.mem_percent > 85 ? '#F25F5C' : '#38BDF8']];
        }}
        const memSpark = $('sys-mem-spark');
        if (memSpark && 'values' in memSpark) {{
          memSpark.values = Array.isArray(s.telemetry.mem_samples) ? s.telemetry.mem_samples : [];
        }}
      }} else {{
        sysBadge.classList.add('yt-hidden');
      }}

      $('lbl-sys-telemetry').textContent = t('web_sys_telemetry');
      $('lbl-sys-mem').textContent = t('web_sys_memory');
      $('lbl-sys-load').textContent = t('web_sys_load');

      $('lbl-video-head').textContent = t('download_video').toUpperCase();
      $('lbl-video-url').textContent = t('enter_url');
      $('btn-video-fetch').textContent = t('tui_btn_fetch');
      $('lbl-video-quality').textContent = t('select_quality');
      $('btn-video-dl').textContent = t('tui_btn_download');
      $('btn-video-cancel').textContent = t('tui_btn_cancel');
      $('lbl-video-info-head').textContent = t('video_info').toUpperCase();
      $('lbl-vm-ch').textContent = t('col_channel');
      $('lbl-vm-dur').textContent = t('col_duration');
      $('lbl-vm-views').textContent = t('col_views');
      $('lbl-vm-date').textContent = t('col_upload_date');
      if ($('video-quality').options.length === 0) {{
        populateSelectOptions($('video-quality'), [[t('best_quality'), 'best'], ['4K (2160p)', '2160'], ['1080p', '1080'], ['720p', '720']], 'best');
      }} else {{
        $('video-quality').options[0].textContent = t('best_quality');
      }}

      $('lbl-audio-head').textContent = t('download_audio').toUpperCase();
      $('lbl-audio-url').textContent = t('enter_url');
      $('btn-audio-fetch').textContent = t('tui_btn_fetch');
      $('lbl-audio-fmt').textContent = t('select_audio_format');
      $('btn-audio-dl').textContent = t('tui_btn_download');
      $('btn-audio-cancel').textContent = t('tui_btn_cancel');
      $('lbl-audio-info-head').textContent = t('video_info').toUpperCase();
      $('lbl-am-ch').textContent = t('col_channel');
      $('lbl-am-dur').textContent = t('col_duration');
      $('lbl-am-views').textContent = t('col_views');
      $('lbl-am-date').textContent = t('col_upload_date');
      updateAudioTagHint();

      $('lbl-pl-head').textContent = t('download_playlist').toUpperCase();
      $('lbl-pl-url').textContent = t('enter_url');
      $('btn-pl-inspect').textContent = t('tui_btn_inspect');
      $('lbl-pl-fmt').textContent = t('tui_playlist_format');
      $('lbl-pl-range-note').textContent = t('web_pl_range_note');
      $('step-pl-start').setAttribute('label', t('web_pl_start'));
      $('step-pl-end').setAttribute('label', t('web_pl_end'));
      populateSelectOptions($('pl-fmt'), [[t('bulk_video_best'), 'video'], [t('bulk_audio_mp3'), 'audio']]);
      $('btn-pl-dl').textContent = t('tui_btn_download');
      $('btn-pl-cancel').textContent = t('tui_btn_cancel');

      $('lbl-bulk-head').textContent = t('bulk_download').toUpperCase();
      if ($('bulk-tabs') && typeof $('bulk-tabs').setTabs === 'function') {{
        $('bulk-tabs').setTabs([
          {{ id: 'tab-paste', label: t('web_tab_paste') }},
          {{ id: 'tab-file', label: t('web_tab_file') }},
        ]);
      }}
      $('lbl-bulk-urls').textContent = t('web_bulk_urls_label');
      $('lbl-bulk-file').textContent = t('file_path');
      $('lbl-bulk-fmt').textContent = t('bulk_select_format');
      populateSelectOptions($('bulk-fmt'), [[t('bulk_video_best'), 'video'], [t('bulk_audio_mp3'), 'audio']]);
      $('btn-bulk-start').textContent = t('tui_btn_start_bulk');
      $('btn-bulk-cancel').textContent = t('tui_btn_cancel');

      $('lbl-hist-head').textContent = t('history_title').toUpperCase();
      $('lbl-hist-hint').textContent = t('web_history_hint');
      $('btn-hist-refresh').textContent = t('tui_btn_refresh');
      $('btn-hist-clear').textContent = t('tui_btn_clear_history');
      renderHistoryTable(s.history);

      $('lbl-set-head').textContent = t('settings').toUpperCase();
      if ($('settings-tabs') && typeof $('settings-tabs').setTabs === 'function') {{
        $('settings-tabs').setTabs([
          {{ id: 'tab-general', label: t('web_tab_general') }},
          {{ id: 'tab-auth-updates', label: t('web_tab_auth_updates') }},
        ]);
      }}
      $('lbl-set-path').textContent = t('download_path');
      $('btn-set-path').textContent = t('tui_btn_save');
      $('lbl-set-ui').textContent = t('ui_mode');
      $('btn-set-ui-switch').textContent = t('web_switch_now');
      $('lbl-set-lang').textContent = t('change_lang');
      $('lbl-set-scale').textContent = t('web_ui_scale');
      $('step-ui-scale').setAttribute('label', t('web_ui_scale'));
      $('btn-scale-reset').textContent = t('web_ui_scale_reset');
      $('lbl-set-meta').textContent = t('embed_metadata');
      $('lbl-set-autoupd').textContent = t('auto_check_updates');
      $('lbl-cookie-head').textContent = t('youtube_cookies').toUpperCase();
      $('lbl-cookie-note').textContent = t('cookie_menu_note');
      $('lbl-cookie-src').textContent = t('tui_select_browser');
      $('btn-set-cookies').textContent = t('tui_btn_save');
      $('btn-check-libs').textContent = t('check_updates');
      $('btn-check-app').textContent = t('check_github');

      populateSelectOptions(
        $('set-ui-mode'),
        [[t('ui_mode_classic'), 'classic'], [t('ui_mode_monolith'), 'monolith'], [t('ui_mode_web'), 'web']],
        settingsInitialized ? undefined : s.config.ui_mode
      );
      populateSelectOptions(
        $('set-cookie-src'),
        [
          [t('cookie_opt_none'), 'none'], ['Chrome', 'chrome'], ['Safari', 'safari'],
          ['Firefox', 'firefox'], ['Brave', 'brave'], ['Edge', 'edge'], [t('cookie_opt_file'), 'file'],
        ],
        settingsInitialized ? undefined : (s.config.cookie_browser || (s.config.cookie_file ? 'file' : 'none'))
      );

      if (!settingsInitialized) {{
        $('set-path').value = s.config.download_path;
        $('set-lang').value = s.config.language;
        $('set-meta').checked = !!s.config.embed_metadata;
        $('set-autoupd').checked = !!s.config.auto_check_updates;
        $('set-cookie-file').value = s.config.cookie_file || '';
        $('cookie-file-wrap').classList.toggle('yt-hidden', $('set-cookie-src').value !== 'file');
        syncScaleUI(s.config.ui_scale || 1.0);
        settingsInitialized = true;
      }}

      $('lbl-about-head').textContent = t('about').toUpperCase();
      $('about-body').textContent = t('about_text');

      // Update banner
      const updParts = [];
      $('btn-apply-app').classList.toggle('yt-hidden', !s.updates.app_version);
      $('btn-apply-libs').classList.toggle('yt-hidden', !(s.updates.modules && s.updates.modules.length));
      if (s.updates.app_version) {{
        updParts.push(t('tui_update_banner_app').replace('{{}}', s.updates.app_version));
        $('btn-apply-app').textContent = t('tui_apply_app_update');
      }}
      if (s.updates.modules && s.updates.modules.length) {{
        updParts.push(t('tui_update_banner_libs').replace('{{}}', s.updates.modules.map((m) => m.name).join(', ')));
        $('btn-apply-libs').textContent = t('tui_apply_lib_updates');
      }}
      $('update-banner-text').textContent = updParts.join('  |  ');
      $('update-banner').classList.toggle('yt-hidden', updParts.length === 0);

      // Job buttons & live telemetry dock
      const running = !!s.job.running;
      ['btn-video-fetch', 'btn-video-dl', 'btn-audio-fetch', 'btn-audio-dl', 'btn-pl-inspect', 'btn-pl-dl', 'btn-bulk-start'].forEach((id) => {{
        $(id).disabled = running;
      }});
      ['btn-video-cancel', 'btn-audio-cancel', 'btn-pl-cancel', 'btn-bulk-cancel'].forEach((id) => {{
        $(id).disabled = !running;
      }});

      const stBadge = $('dl-status-badge');
      const shell = $('shell');
      stBadge.textContent = s.job.status_label;
      if (s.job.status_key === 'tui_status_error') {{
        stBadge.className = 'mono-badge mono-badge--danger';
        shell.setAttribute('status', 'ERROR');
        $('sys-dot').className = 'mono-status-dot mono-status-dot--danger';
      }} else if (s.job.status_key === 'tui_status_downloading') {{
        stBadge.className = 'mono-badge mono-badge--active';
        shell.setAttribute('status', 'ACTIVE');
        $('sys-dot').className = 'mono-status-dot mono-status-dot--active';
      }} else if (s.job.status_key === 'tui_status_complete') {{
        stBadge.className = 'mono-badge mono-badge--active';
        shell.setAttribute('status', 'DONE');
        $('sys-dot').className = 'mono-status-dot mono-status-dot--active';
      }} else if (s.job.status_key === 'tui_status_fetching' || s.job.status_key === 'tui_status_cancelled') {{
        stBadge.className = 'mono-badge mono-badge--accent';
        shell.setAttribute('status', 'WAIT');
        $('sys-dot').className = 'mono-status-dot mono-status-dot--accent';
      }} else {{
        stBadge.className = 'mono-badge';
        shell.setAttribute('status', 'READY');
        $('sys-dot').className = 'mono-status-dot mono-status-dot--active';
      }}

      const barEl = $('dl-bar');
      if (barEl && 'segments' in barEl) {{
        const barColor = s.job.status_key === 'tui_status_error' ? '#F25F5C' : '#22C58B';
        barEl.total = 100;
        barEl.segments = [[s.job.progress_pct || 0, barColor]];
      }}
      $('dl-meta').textContent = `${{Math.round(s.job.progress_pct || 0)}}% • ${{s.job.speed_str}} • ETA: ${{s.job.eta_str}}`;

      const sparkEl = $('dl-spark');
      if (sparkEl && 'values' in sparkEl) {{
        sparkEl.values = Array.isArray(s.job.speed_samples) ? s.job.speed_samples : [];
      }}

      const consoleEl = $('dl-console');
      if (consoleEl && typeof consoleEl.log === 'function' && Array.isArray(s.logs)) {{
        const levelMap = {{ ok: 'INFO', info: 'INFO', warn: 'WARN', error: 'ERR' }};
        for (const entry of s.logs) {{
          if (entry.id > lastLogId) {{
            consoleEl.log(`${{entry.ts}} ${{entry.msg}}`, levelMap[entry.level] || 'INFO');
            lastLogId = entry.id;
          }}
        }}
      }}
    }}

    async function refreshState() {{
      try {{
        const s = await apiGet('/api/state');
        applyLabelsAndState(s);
      }} catch (_) {{}}
    }}

    async function pollLoop() {{
      await refreshState();
      const delay = state && state.job && state.job.running ? 450 : 2500;
      setTimeout(pollLoop, delay);
    }}

    document.addEventListener('DOMContentLoaded', () => {{
      document.querySelectorAll('.yt-nav-btn').forEach((btn) => {{
        btn.addEventListener('click', () => switchView(btn.dataset.view));
      }});

      document.addEventListener('keydown', (e) => {{
        const tag = e.target && e.target.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.metaKey || e.ctrlKey || e.altKey) return;
        const viewOrder = ['view-video', 'view-audio', 'view-playlist', 'view-bulk', 'view-history', 'view-settings', 'view-about'];
        const idx = parseInt(e.key, 10) - 1;
        if (idx >= 0 && idx < viewOrder.length) switchView(viewOrder[idx]);
      }});

      $('btn-toggle-expert').addEventListener('click', () => {{
        const isExpert = window.MonolithWeb && typeof window.MonolithWeb.toggleExpert === 'function'
          ? window.MonolithWeb.toggleExpert()
          : document.body.classList.toggle('expert-mode');
        $('btn-toggle-expert').textContent = isExpert ? t('web_mode_expert') : t('web_mode_standard');
      }});

      async function persistScale(nextScale) {{
        syncScaleUI(nextScale);
        try {{
          await apiPost('/api/settings', {{ ui_scale: Number(nextScale) }});
        }} catch (_) {{}}
      }}

      $('step-ui-scale').addEventListener('monolith:change', (e) => {{
        if (e.detail && Number.isFinite(e.detail.value)) persistScale(e.detail.value);
      }});
      document.querySelectorAll('[data-scale]').forEach((btn) => {{
        btn.addEventListener('click', () => persistScale(parseFloat(btn.dataset.scale)));
      }});
      $('btn-scale-reset').addEventListener('click', () => persistScale(1.0));

      $('audio-fmt').addEventListener('change', updateAudioTagHint);

      $('hist-table').addEventListener('monolith:row-click', (e) => {{
        const row = e.detail && e.detail.row;
        if (!row || !row._url) return;
        if (row._fmt === 'audio') {{
          $('audio-url').value = row._url;
          switchView('view-audio');
        }} else {{
          $('video-url').value = row._url;
          switchView('view-video');
        }}
        toast(t('tui_history_loaded'), 'ACTIVE');
      }});

      $('btn-video-fetch').addEventListener('click', async () => {{
        const res = validateFormEl($('form-video'));
        if (!res.valid) return;
        const btn = $('btn-video-fetch');
        btn.classList.add('is-loading');
        try {{
          const info = await apiPost('/api/info', {{ url: $('video-url').value }});
          cachedVideoTitle = info.title;
          $('video-title').textContent = info.title;
          $('vm-ch').textContent = info.uploader;
          $('vm-dur').textContent = info.duration;
          $('vm-views').textContent = info.views;
          $('vm-date').textContent = info.upload_date;
          const opts = [[t('best_quality'), 'best']];
          for (const q of (info.available_qualities || [])) {{
            const br = q.tbr > 1000 ? `${{(q.tbr / 1000).toFixed(1)}} Mbps` : (q.tbr > 0 ? `${{Math.round(q.tbr)}} kbps` : 'N/A');
            opts.push([`${{q.height}}p (${{br}})`, String(q.height)]);
          }}
          populateSelectOptions($('video-quality'), opts, 'best');
          await refreshState();
        }} catch (err) {{
          toast(err.message, 'ERR');
          await refreshState();
        }} finally {{
          btn.classList.remove('is-loading');
        }}
      }});

      $('btn-audio-fetch').addEventListener('click', async () => {{
        const res = validateFormEl($('form-audio'));
        if (!res.valid) return;
        const btn = $('btn-audio-fetch');
        btn.classList.add('is-loading');
        try {{
          const info = await apiPost('/api/info', {{ url: $('audio-url').value }});
          cachedAudioTitle = info.title;
          $('audio-title').textContent = info.title;
          $('am-ch').textContent = info.uploader;
          $('am-dur').textContent = info.duration;
          $('am-views').textContent = info.views;
          $('am-date').textContent = info.upload_date;
          await refreshState();
        }} catch (err) {{
          toast(err.message, 'ERR');
          await refreshState();
        }} finally {{
          btn.classList.remove('is-loading');
        }}
      }});

      $('form-video').addEventListener('submit', async (e) => {{
        e.preventDefault();
        if (!validateFormEl($('form-video')).valid) return;
        try {{
          await apiPost('/api/download', {{
            kind: 'video',
            url: $('video-url').value,
            quality: $('video-quality').value,
            title: cachedVideoTitle,
          }});
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('form-audio').addEventListener('submit', async (e) => {{
        e.preventDefault();
        if (!validateFormEl($('form-audio')).valid) return;
        try {{
          await apiPost('/api/download', {{
            kind: 'audio',
            url: $('audio-url').value,
            audio_format: $('audio-fmt').value,
            title: cachedAudioTitle,
          }});
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('btn-pl-inspect').addEventListener('click', async () => {{
        if (!validateFormEl($('form-playlist')).valid) return;
        const btn = $('btn-pl-inspect');
        btn.classList.add('is-loading');
        try {{
          const meta = await apiPost('/api/playlist/inspect', {{ url: $('pl-url').value }});
          $('pl-info-box').textContent = `${{meta.title}}  •  ${{meta.count}}`;
          await refreshState();
        }} catch (err) {{
          toast(err.message, 'ERR');
          await refreshState();
        }} finally {{
          btn.classList.remove('is-loading');
        }}
      }});

      $('form-playlist').addEventListener('submit', async (e) => {{
        e.preventDefault();
        if (!validateFormEl($('form-playlist')).valid) return;
        try {{
          await apiPost('/api/download', {{
            kind: 'playlist',
            url: $('pl-url').value,
            format_type: $('pl-fmt').value,
            playlist_start: Number($('step-pl-start').value || 0),
            playlist_end: Number($('step-pl-end').value || 0),
          }});
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('btn-bulk-start').addEventListener('click', async () => {{
        const bulkTabs = $('bulk-tabs');
        const activeTab = (bulkTabs && bulkTabs.active) || 'tab-paste';
        try {{
          await apiPost('/api/download', {{
            kind: 'bulk',
            urls_text: activeTab === 'tab-paste' ? $('bulk-urls').value : '',
            file_path: activeTab === 'tab-file' ? $('bulk-file').value : '',
            format_type: $('bulk-fmt').value,
          }});
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      ['btn-video-cancel', 'btn-audio-cancel', 'btn-pl-cancel', 'btn-bulk-cancel'].forEach((id) => {{
        $(id).addEventListener('click', async () => {{
          try {{ await apiPost('/api/cancel', {{}}); await refreshState(); }}
          catch (err) {{ toast(err.message, 'ERR'); }}
        }});
      }});

      $('btn-hist-refresh').addEventListener('click', refreshState);
      $('btn-hist-clear').addEventListener('click', async () => {{
        const ok = await confirmAction({{
          title: t('web_confirm_clear_title'),
          message: t('clear_history_prompt'),
          confirmText: t('tui_btn_clear_history'),
          cancelText: t('tui_btn_cancel'),
          danger: true,
        }});
        if (!ok) return;
        try {{
          await apiPost('/api/history/clear', {{}});
          lastHistorySig = '';
          toast(t('history_cleared'), 'ACTIVE');
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('btn-set-path').addEventListener('click', async () => {{
        try {{
          await apiPost('/api/settings', {{ download_path: $('set-path').value }});
          toast(t('settings_saved'), 'ACTIVE');
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('set-lang').addEventListener('change', async () => {{
        try {{
          await apiPost('/api/settings', {{ language: $('set-lang').value }});
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('set-meta').addEventListener('change', async () => {{
        try {{
          await apiPost('/api/settings', {{ embed_metadata: $('set-meta').checked }});
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('set-autoupd').addEventListener('change', async () => {{
        try {{
          await apiPost('/api/settings', {{ auto_check_updates: $('set-autoupd').checked }});
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('set-cookie-src').addEventListener('change', () => {{
        $('cookie-file-wrap').classList.toggle('yt-hidden', $('set-cookie-src').value !== 'file');
      }});

      $('btn-set-cookies').addEventListener('click', async () => {{
        try {{
          await apiPost('/api/settings', {{
            cookie_source: $('set-cookie-src').value,
            cookie_file: $('set-cookie-file').value,
          }});
          toast(t('tui_cookie_saved_short'), 'ACTIVE');
          await refreshState();
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('btn-set-ui-switch').addEventListener('click', async () => {{
        const target = $('set-ui-mode').value;
        try {{
          const res = await apiPost('/api/settings', {{ ui_mode: target, switch_now: target !== 'web' }});
          if (res.switching_to) {{
            toast(t('web_switching_ui').replace('{{}}', target), 'WARN');
            $('shell').setAttribute('status', 'SWITCHING');
          }} else {{
            toast(t('settings_saved'), 'ACTIVE');
          }}
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('btn-check-libs').addEventListener('click', async () => {{
        const btn = $('btn-check-libs');
        btn.classList.add('is-loading');
        try {{ await apiPost('/api/updates/check', {{ target: 'libs' }}); await refreshState(); }}
        catch (err) {{ toast(err.message, 'ERR'); }}
        finally {{ btn.classList.remove('is-loading'); }}
      }});

      $('btn-check-app').addEventListener('click', async () => {{
        const btn = $('btn-check-app');
        btn.classList.add('is-loading');
        try {{ await apiPost('/api/updates/check', {{ target: 'app' }}); await refreshState(); }}
        catch (err) {{ toast(err.message, 'ERR'); }}
        finally {{ btn.classList.remove('is-loading'); }}
      }});

      $('btn-apply-app').addEventListener('click', async () => {{
        try {{
          await apiPost('/api/updates/apply', {{ target: 'app' }});
          toast(t('updating_app'), 'WARN');
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('btn-apply-libs').addEventListener('click', async () => {{
        try {{
          await apiPost('/api/updates/apply', {{ target: 'libs' }});
          toast(t('updating_libs'), 'WARN');
        }} catch (err) {{ toast(err.message, 'ERR'); }}
      }});

      $('btn-shutdown').addEventListener('click', async () => {{
        const ok = await confirmAction({{
          title: t('web_confirm_shutdown_title'),
          message: t('web_confirm_shutdown_msg'),
          confirmText: t('web_btn_shutdown'),
          cancelText: t('tui_btn_cancel'),
          danger: true,
        }});
        if (!ok) return;
        try {{
          await apiPost('/api/shutdown', {{}});
          toast(t('confirm_exit'), 'WARN');
          $('shell').setAttribute('status', 'STOPPED');
        }} catch (_) {{}}
      }});

      pollLoop();
    }});
  }})();
  </script>
</body>
</html>
"""


def _make_monolith_web_handler(controller):
    """Build an HTTP request handler bound to a _MonolithWebController instance."""
    static_root = controller.static_dir.resolve() if controller.static_dir is not None else None

    class MonolithWebHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_bytes(self, status, body, content_type, extra_headers=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status, data):
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, raw, "application/json; charset=utf-8")

        def _read_json_body(self):
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError as exc:
                raise ValueError("Invalid Content-Length") from exc
            if length < 0 or length > 1024 * 1024:
                raise ValueError("Request body too large")
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("Invalid JSON payload") from exc
            if not isinstance(parsed, dict):
                raise ValueError("JSON body must be an object")
            return parsed

        def _verify_token(self):
            hdr = self.headers.get("X-Monolith-Token") or ""
            return secrets.compare_digest(hdr, controller.api_token)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path in ("/", "/index.html"):
                html = build_monolith_web_html(controller).encode("utf-8")
                self._send_bytes(200, html, "text/html; charset=utf-8")
                return

            if path.startswith("/monolith/"):
                rel = urllib.parse.unquote(path[len("/monolith/"):]).lstrip("/")
                if not rel or "\x00" in rel or ".." in Path(rel).parts:
                    self._send_json(403, {"error": "Forbidden asset path"})
                    return
                if static_root is None:
                    if rel == "monolith.css":
                        self._send_bytes(200, _MONOLITH_FALLBACK_CSS.encode("utf-8"), "text/css; charset=utf-8")
                        return
                    if rel == "monolith.js":
                        self._send_bytes(200, _MONOLITH_FALLBACK_JS.encode("utf-8"), "application/javascript; charset=utf-8")
                        return
                    self._send_json(404, {"error": "Not found"})
                    return

                candidate = (static_root / rel).resolve()
                if not candidate.is_relative_to(static_root):
                    self._send_json(403, {"error": "Forbidden asset path"})
                    return
                if not candidate.is_file():
                    self._send_json(404, {"error": "Not found"})
                    return

                ext = candidate.suffix.lower()
                mime_overrides = {
                    ".css": "text/css; charset=utf-8",
                    ".js": "application/javascript; charset=utf-8",
                    ".mjs": "application/javascript; charset=utf-8",
                    ".ttf": "font/ttf",
                    ".otf": "font/otf",
                    ".woff2": "font/woff2",
                    ".svg": "image/svg+xml",
                    ".txt": "text/plain; charset=utf-8",
                    ".json": "application/json; charset=utf-8",
                }
                ctype = mime_overrides.get(ext)
                if not ctype:
                    guessed, _ = mimetypes.guess_type(str(candidate))
                    if guessed and (guessed.startswith("text/") or guessed == "application/javascript"):
                        ctype = f"{guessed}; charset=utf-8"
                    else:
                        ctype = guessed or "application/octet-stream"
                extra = {"Cache-Control": "public, max-age=3600"} if rel.startswith("fonts/") else None
                with open(candidate, "rb") as handle:
                    self._send_bytes(200, handle.read(), ctype, extra_headers=extra)
                return

            if path == "/api/state":
                self._send_json(200, controller.snapshot())
                return

            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if not path.startswith("/api/"):
                self._send_json(404, {"error": "Not found"})
                return
            if not self._verify_token():
                self._send_json(403, {"error": "Invalid session token"})
                return
            try:
                payload = self._read_json_body()
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return

            try:
                if path == "/api/info":
                    self._send_json(200, controller.fetch_info(payload.get("url", "")))
                elif path == "/api/playlist/inspect":
                    self._send_json(200, controller.inspect_playlist(payload.get("url", "")))
                elif path == "/api/download":
                    self._send_json(200, controller.start_download(payload))
                elif path == "/api/cancel":
                    self._send_json(200, controller.cancel_job())
                elif path == "/api/history/clear":
                    controller.backend.clear_history()
                    controller.add_log(controller._t("history_cleared"), level="warn")
                    self._send_json(200, {"cleared": True})
                elif path == "/api/settings":
                    self._send_json(200, controller.update_settings(payload))
                elif path == "/api/updates/check":
                    target = str(payload.get("target") or "all")
                    threading.Thread(
                        target=controller.check_updates,
                        args=(target, False),
                        daemon=True,
                    ).start()
                    self._send_json(200, {"checking": True})
                elif path == "/api/updates/apply":
                    self._send_json(200, controller.apply_update(str(payload.get("target") or "")))
                elif path == "/api/shutdown":
                    self._send_json(200, {"stopping": True})
                    controller.request_shutdown()
                else:
                    self._send_json(404, {"error": "Not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except RuntimeError as exc:
                self._send_json(409, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

    return MonolithWebHandler


class _MonolithHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_monolith_web_server(backend, host="127.0.0.1", port=DEFAULT_WEB_PORT):
    """Create and bind the local Monolith Web UI HTTP server without blocking."""
    controller = _MonolithWebController(backend)
    handler_cls = _make_monolith_web_handler(controller)

    candidate_ports = [0] if port == 0 else list(range(port, port + 11)) + [0]
    last_exc = None
    server = None
    for candidate in candidate_ports:
        try:
            server = _MonolithHTTPServer((host, candidate), handler_cls)
            break
        except OSError as exc:
            last_exc = exc
            continue
    if server is None:
        raise last_exc or OSError("Failed to bind Monolith Web UI HTTP server")

    controller.server = server
    return server, controller


def launch_monolith_web(backend, port=DEFAULT_WEB_PORT, open_browser=True):
    """Launch the local Monolith v2 Web UI HTTP server and return any exit action."""
    server, controller = create_monolith_web_server(backend, host="127.0.0.1", port=port)
    bound_port = server.server_address[1]
    url = f"http://127.0.0.1:{bound_port}/"

    backend.clear_screen()
    backend.show_header()
    backend.print_color(f"✔ {backend._t('web_server_started').format(url)}", "green", bold=True)
    fw_msg = backend._t("web_framework_loaded") if controller.static_dir else backend._t("web_framework_fallback")
    backend.print_color(f"ℹ {fw_msg}", "cyan")
    backend.print_color(f"ℹ {backend._t('web_server_stop_hint')}", "yellow")

    if backend.auto_check_updates and not backend._startup_checked:
        backend._startup_checked = True
        controller.run_startup_check()

    if open_browser:
        threading.Timer(0.25, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        controller.cancel_event.set()
    finally:
        try:
            server.server_close()
        except Exception:
            pass

    return controller.exit_action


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
        "--web",
        action="store_true",
        help="Launch local Monolith v2 Web UI in browser for this session",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_WEB_PORT,
        help=f"Port for local Web UI server (default: {DEFAULT_WEB_PORT})",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the browser in --web mode",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=None,
        help="UI scale factor for Web UI (0.75 to 2.0, default: saved setting)",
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
        cli_ui_mode = (
            "web"
            if args.web
            else ("monolith" if args.tui else ("classic" if args.classic else None))
        )
        app = TerminalYouTubeDownloader(
            auto_check_updates=False if args.no_update_check else None,
            cookie_browser=args.cookies_from_browser,
            cookie_file=cookie_file,
            ui_mode=cli_ui_mode,
            ui_scale=args.scale,
        )
        active_mode = cli_ui_mode or app.ui_mode

        while True:
            if active_mode == "web":
                exit_action = launch_monolith_web(
                    app,
                    port=args.port,
                    open_browser=not args.no_browser,
                )
                if isinstance(exit_action, tuple) and len(exit_action) == 2:
                    action_name, payload = exit_action
                    if action_name == "switch_ui" and payload in VALID_UI_MODES:
                        active_mode = payload
                        continue
                    if action_name == "apply_app_update":
                        app.apply_app_update(payload)
                    elif action_name == "apply_lib_updates":
                        app.apply_updates(payload)
                return 0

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
                    elif action_name == "uninstall_system":
                        app.uninstall_from_system()
                return 0

            classic_action = app.run()
            if (
                isinstance(classic_action, tuple)
                and len(classic_action) == 2
                and classic_action[0] == "switch_ui"
                and classic_action[1] in VALID_UI_MODES
            ):
                active_mode = classic_action[1]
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
