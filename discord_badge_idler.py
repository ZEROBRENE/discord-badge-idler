# -*- coding: utf-8 -*-
"""
Discord Badge Idler
===================

Most bug fixes, including button placement errors, by ZEROBRENE (https://github.com/ZEROBRENE).
Original project by CW106 (https://github.com/CW106/discord-badge-idler). MIT License.

Keeps Discord's activity badges growing by running dummy "games" that Discord detects:
game hours (UNSHAKEABLE -> Eternal), games played (MAVERICK -> Universalist),
plus a window you can stream (streaming hours still need a real viewer).
Windows 10/11 + Python 3.8+ (with tkinter). No extra packages.
Run: double-click start.bat, or  python discord_badge_idler.py

How it works:
  1. Downloads Discord's public list of detectable games (the .exe name of each game).
  2. Compiles a tiny window program with the C# compiler built into Windows (csc.exe).
  3. Copies it under a game's exe name and runs it, so Discord shows "Playing".

Note: This may violate Discord's Terms of Service. Use at your own risk.
"""

from __future__ import annotations

import base64
import ctypes
import filecmp
import hashlib
import json
import math
import os
import platform
import queue
import random
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
import zlib
from pathlib import Path

try:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import messagebox, ttk
except ImportError:
    tk = None


# ============================================================================
# ============================================================================

VERSION = "1.6"

IS_FROZEN = bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()

DETECTABLE_SOURCES = [
    "https://discord.com/api/v9/applications/detectable",
    "https://raw.githubusercontent.com/OpenAsar/arrpc/main/src/process/detectable.json",
]
LIST_MAX_AGE = 24 * 3600
USER_CLOSED_EXIT_CODE = 2
MAX_PARALLEL = 100
AUTO_STOP_LIMITS = (0.5, 10000.0)
PICK_MODES = ("all", "opened", "unopened", "new")
OPENED_MARK = "✓ "
NEW_MARK = "★ "
NEW_GAME_DAYS = 14
GAME_RULES_VERSION = 1
LIST_CHECK_MS = 3600 * 1000
LIST_RETRY_SECONDS = 3 * 3600
DISCORD_PROCESS_NAMES = {"discord.exe", "discordptb.exe", "discordcanary.exe", "discorddevelopment.exe"}
DISCORD_INSTALLS = (("Discord", "Discord.exe"), ("DiscordPTB", "DiscordPTB.exe"), ("DiscordCanary", "DiscordCanary.exe"))
DISCORD_DOWNLOAD_URL = "https://discord.com/download"
DOTNET_DOWNLOAD_URL = "https://dotnet.microsoft.com/download/dotnet-framework/net48"

HOURS_TIERS = [("Casual", 1), ("Recreational", 5), ("Dedicated", 20), ("Committed", 75), ("Serious", 150),
               ("Devoted", 300), ("Seasoned", 500), ("Ironclad", 1000), ("Unshakeable", 2000), ("Eternal", 5000)]
GAMES_TIERS = [("Sampler", 2), ("Dabbler", 5), ("Enthusiast", 10), ("Ranger", 15), ("Explorer", 20),
               ("Adventurer", 30), ("Voyager", 40), ("Maverick", 60), ("Polymath", 80), ("Universalist", 100)]
STREAM_TIERS = [("Newcomer", 1), ("Fledgling", 5), ("Breakout", 20), ("Standout", 75), ("Trendsetter", 150),
                ("Headliner", 300), ("Star", 500), ("Sensation", 1000), ("Visionary", 2000), ("Phenomenon", 5000)]

DEFAULT_SETTINGS = {
    "hours_current": 0,
    "hours_parallel": 1,
    "hours_game_id": "",
    "games_current": 0,
    "games_target": 100,
    "games_buffer": 5,
    "minutes_per_game": 15,
    "variety_parallel": 1,
    "then_hours": True,
    "minimized": False,
    "auto_start": False,
    "auto_stop": False,
    "auto_stop_hours": 8.0,
    "stream_current": 0,
    "hours_pick": "all",
    "stream_pick": "all",
}

COLORS = {
    "root": "#1E1F22",
    "card": "#2B2D31",
    "panel": "#313338",
    "field": "#1E1F22",
    "hover": "#3B3D44",
    "line": "#3F4147",
    "text": "#DBDEE1",
    "bright": "#F2F3F5",
    "muted": "#949BA4",
    "accent": "#5865F2",
    "accent_hover": "#4752C4",
    "accent_press": "#3C45A5",
    "button": "#4E5058",
    "button_hover": "#6D6F78",
    "button_press": "#5C5E66",
    "danger": "#DA373C",
    "danger_hover": "#A12828",
    "danger_press": "#8F2424",
    "disabled": "#3A3C42",
    "disabled_text": "#80848E",
}
GREEN, RED, GRAY = "#23A55A", "#F23F42", "#949BA4"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def get_data_dir() -> Path:
    custom = os.environ.get("BADGE_IDLER_DATA")
    if custom:
        return Path(custom)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "DiscordBadgeIdler"


DATA_DIR = get_data_dir()
GAMES_DIR = DATA_DIR / "games"
RUNNER_DIR = DATA_DIR / "runner"
CACHE_FILE = DATA_DIR / "detectable.json"
SOURCE_FILE = DATA_DIR / "detectable_source.txt"
KNOWN_FILE = DATA_DIR / "known_games.json"
STATE_FILE = DATA_DIR / "state.json"
LOG_FILE = DATA_DIR / "log.txt"


# ============================================================================
# ============================================================================

STRINGS = {
    "app_name": "Discord Badge Idler",
    "sep": ", ",
    "dur_hm": "{h} h {m} min",
    "dur_h": "{h} h",
    "dur_m": "{m} min",
    "need_tkinter": ("Your Python doesn't include tkinter (the GUI module).\n"
                     "Reinstall Python from python.org and tick \"tcl/tk and IDLE\"."),
    "windows_only": "This app only runs on Windows.",
    "already_running": "The app is already running. Check your taskbar.",

    "list_format_bad": "The game list has an unexpected format",
    "dl_list": "Downloading the game list: {url}",
    "list_invalid": "The list content looks wrong",
    "dl_failed": "Download failed: {error}",
    "dl_no_cache": ("Couldn't download Discord's game list.\n"
                    "Check your internet connection, then click \"Reload list\"."),
    "using_cache": "Using the previously downloaded game list.",
    "no_usable_games": "No usable games were found in the list.",

    "csc_missing": ("Couldn't find the C# compiler that ships with Windows (csc.exe).\n"
                    "Make sure .NET Framework 4 is installed (it is by default on Windows 10/11), "
                    "or use the EXE build."),
    "runner_from_bundle": "Using the dummy game runner bundled with the app.",
    "ask_open_dotnet": "Open the .NET Framework 4.8 download page?",
    "fatal_error": "The app hit an error and can't continue:\n\n{error}\n\nDetails were saved to: {path}",
    "compiling": "First run: compiling the dummy game runner…",
    "compile_failed": "Failed to compile the dummy game runner:\n{output}",
    "compiled": "Dummy game runner compiled.",
    "runner_hint": "Use Stop in the main app to end",
    "unsafe_path": "Unsafe path: {exe}",
    "err_av": "{error} (probably blocked or quarantined by antivirus)",
    "err_policy": "{error} (blocked by a Windows security setting such as Smart App Control or Group Policy)",
    "err_locked": "{error} (the file is locked or access was denied; antivirus may be scanning it)",

    "runner_missing": ("The dummy game runner is missing (antivirus may have deleted it). "
                       "Close and reopen the app."),
    "launch_failed": "Couldn't start \"{name}\": {error}",
    "now_playing": "Now pretending to play: {name}",
    "none_started": "No dummy game could be started. See the errors above.",
    "hours_started": "Hours mode started ({count} at once).",
    "marked_bad": "Marked \"{name}\" as not detected; switching to another game.",
    "no_more_games": "There are no other games left to switch to.",
    "no_unplayed": "No never-opened games are left. You can clear the history on the Games played tab.",
    "only_n_left": "Only {count} new games are available.",
    "variety_started": "Games-played mode started: {total} games, {duration} each, {parallel} at once.",
    "too_many_failures": "Several games in a row failed to start, so it stopped. See the errors above.",
    "variety_finished": "Games-played mode finished! {done} done, {skipped} skipped.",
    "switch_to_hours": "Switching to hours mode automatically.",
    "last_summary": "Last games-played run: {done} done, {skipped} skipped.",
    "stopped_all": "Stopped all dummy games.",
    "user_closed": "You closed the \"{name}\" window, so that game was dropped.",
    "crash_loop": "\"{name}\" keeps exiting unexpectedly; skipping it.",
    "restarted": "\"{name}\" exited unexpectedly and was restarted.",
    "restart_failed": "Couldn't restart \"{name}\": {error}",
    "game_done": "Finished game #{count}: {name}",
    "hours_stopped_empty": "No dummy games are running anymore, so hours mode stopped.",
    "auto_stop_set": "Hours mode will stop automatically after {time} more of idling.",
    "auto_stop_off": "Auto-stop is off.",
    "auto_stopped": "The {time} you set is up, so hours mode stopped automatically.",
    "no_new_games_fallback": "No new games are available, so picking from all games instead.",

    "search_label": "Search games:",
    "random_pick": "Pick random",
    "list_loading": "Loading the game list…",
    "picked": "Selected: {name} (dummy file: {exe})",
    "search_count": "{count}{more} matching games. If you don't pick one, a random one from these is used.",
    "filter_label": "Show:",
    "filter_all": "All games",
    "filter_opened": "Opened before",
    "filter_unopened": "Never opened",
    "filter_new": "New games",
    "only_n_matched": "Only {count} games match the filter.",
    "no_match": "No games match the filter. Try switching to \"All games\".",

    "discord_checking": "Discord: checking…",
    "discord_running": "Discord: ● running",
    "discord_not_running": "Discord: ● not running (dummy games won't be counted)",
    "discord_unknown": "Discord: ● unknown",
    "runner_preparing": "Dummy game runner: preparing…",
    "runner_ready": "Dummy game runner: ● ready",
    "runner_failed_short": "Dummy game runner: ● failed",
    "library_loading": "Game list: loading…",
    "library_loaded": "Game list: {total:,} games on Discord, {usable:,} can be simulated",
    "library_failed_short": "Game list: ● failed to load",
    "reload_list": "Reload list",
    "stop_all": "Stop all",
    "log_title": "Log",
    "status_idle": "Status: idle",
    "status_hours": "Status: hours mode ({count} running) | this session {time}",
    "status_variety": "Status: games-played mode ({done}/{total} done) | this session {time}",
    "status_auto_stop": " | stops in {time}",
    "status_paused": " | Discord isn't running, timer paused",
    "status_streaming": " | stream window open",
    "total_idle": "Total idled by this app: {hours:.1f} h (only while Discord was running)",

    "tab_hours": "Game hours",
    "tab_variety": "Games played",
    "tab_stream": "Streaming",
    "tab_help": "Help",

    "hours_intro": ("Keeps a dummy game running so Discord adds to your play time "
                    "(UNSHAKEABLE → Eternal needs 5,000 hours). Keep the PC on and Discord open."),
    "parallel_label": "Run at once (experimental):",
    "games_unit": "games",
    "minimize_windows": "Minimize dummy game windows",
    "hours_current_label": "Current game hours on Discord:",
    "boot_start": "Open this app when Windows starts",
    "auto_start": "Start hours mode when the app opens",
    "auto_stop_label": "Stop automatically after",
    "auto_stop_unit": "hours of idling (time with Discord closed doesn't count)",
    "start_hours": "Start hours mode",
    "stop_hours": "Stop hours mode",
    "swap_game": "Not detected by Discord? Switch game",
    "running_list": "Running: {names}",
    "hours_calc": "→ Next: {tier} ({need:,} h), {left:,} h to go, about {days:.1f} days running 24/7",
    "hours_max": "→ You're already at the top tier, Eternal!",

    "variety_intro": ("Cycles through games the app has never opened, a few minutes each. "
                      "MAVERICK 60 games → Polymath 80 → Universalist 100+."),
    "games_current_label": "Games played on Discord now:",
    "games_target_label": "Target:",
    "games_buffer_label": "Extra games as a buffer (some may not count):",
    "minutes_label": "Minutes per game:",
    "variety_parallel_label": "Games at once (experimental):",
    "then_hours": "When finished, switch to hours mode automatically (using the Game hours tab settings)",
    "start_variety": "Start games-played mode",
    "stop_variety": "Stop games-played mode",
    "clear_played": "Clear opened history",
    "tier_games": "{tier} ({count} games)",
    "games_max": "already at the top tier",
    "variety_plan": ("Will run {total} games ({need} needed + {buffer} buffer), about {duration}.\n"
                     "Next tiers: {tiers}"),
    "variety_plan_done": "You've already reached the target. Next tiers: {tiers}",
    "variety_part": "{name} ({time} left)",
    "variety_info": "Now: {parts}\n{done} done, {skipped} skipped, {queued} queued | about {eta} left",
    "played_count": "{count} games recorded as opened (games-played mode won't pick them again).",

    "stream_intro": ("Hours \"streamed to others\" only count while someone is actually watching; "
                     "this app can't fake viewers.\n"
                     "1. Pick a game and click \"Open stream window\".\n"
                     "2. In a Discord voice channel, click \"Share Your Screen\" and pick that window.\n"
                     "3. Have a friend, or your own second account (for example on your phone), "
                     "join the same voice channel and open the stream."),
    "stream_current_label": "Current streaming hours on Discord:",
    "stream_calc": "→ Next: {tier} ({need:,} h), {left:,} more hours of streaming with viewers",
    "stream_max": "→ You're already at the top tier, Phenomenon!",
    "open_stream": "Open stream window",
    "close_stream": "Close stream window",
    "stream_open_info": "Stream window open: {name}",
    "stream_closed_info": "Stream window: not open",

    "open_folder": "Open data folder",
    "clear_bad": "Clear \"not detected\" list",
    "delete_files": "Delete all dummy game files",
    "help_text": ("""GETTING STARTED
1. Open the Discord desktop app and stay signed in.
2. On the "Game hours" tab, click "Start hours mode" (a random game is used if you don't pick one).
3. Wait about 30 seconds and check that Discord detects it:
   • your status under your avatar shows "Playing <game>", or
   • Discord Settings → Registered Games shows the detected game at the top.
4. If it does, you're set. If not, click "Not detected by Discord? Switch game".

THE THREE BADGES
• Game hours: with a dummy game running and Discord open, 1 hour idled is 1 hour. It can't be sped up.
• Games played: by default each game runs 15 minutes, then the next one starts.
  Every game the app opens is remembered, and this mode only picks games it has never opened.
• The game list's "Show" menu switches between all games, games opened before, games never
  opened, and new games. Random picks follow that choice.
• The game list updates itself every day. When Discord adds games, the app tells you, and new
  games are marked with ★ for {days} days.
• Streaming: only counts while someone is actually watching. This app only provides a window you can stream.

GOOD TO KNOW
• While idling, the app stops Windows from going to sleep on its own (the screen can still turn off).
  Manual sleep, closing a laptop lid, or shutting down will interrupt it.
• On the Game hours tab, "Stop automatically after N hours of idling" stops hours mode by itself
  when the time is up. Time with Discord closed doesn't count. If you turn it on or change it while
  hours mode is running, the countdown starts from that moment.
• Badge progress may not update right away; it can take a while (even a day).
• If a badge never goes up, check Discord Settings → Activity Privacy and make sure
  sharing your detected activity is turned on.
• Discord can change how detection works at any time, so there's no guarantee it counts.
• This may violate Discord's Terms of Service. In the worst case your badges could be reset
  or your account actioned. Use at your own risk.
• Closing this app stops all dummy games.

WHAT IS A "DUMMY GAME"?
On first launch, the app uses the C# compiler that comes with Windows (csc.exe) to build a tiny
window program, then copies it under a game's executable name (for example xxx.exe) and runs it.
Discord sees a program with that name and thinks you're playing that game. These files aren't
real games, never go online, and can be deleted at any time.
Location: {data_dir}

EXPERIMENTAL: RUNNING SEVERAL AT ONCE
Runs several dummy games at the same time. If Discord counts each game's time separately, hours add
up faster; it may also count only once. Try 2-3 games for a day, check whether your badge hours went
up more than usual, then decide.
"""),

    "started_app": "{app} v{version} started. Data folder: {folder}",
    "error_occurred": "An error occurred: {error}",
    "error_dialog": "An error occurred:\n{error}\n\nDetails were written to: {path}",
    "event_error": "Error while handling an event: {error}",
    "internal_error": "Internal error: {error}",
    "runner_failed": "Couldn't set up the dummy game runner:\n\n{error}",
    "runner_failed_log": "Couldn't set up the dummy game runner: {error}",
    "library_ready_log": "Game list loaded: {count:,} games can be simulated.",
    "library_failed_log": "Failed to load the game list: {error}",
    "list_auto_refresh": "The game list is over a day old, so it's being downloaded again.",
    "new_games_log": "Discord added {count} new games you can idle: {names}",
    "new_games_dialog": ("Discord added {count} new games you can idle:\n\n{names}\n\n"
                         "New games are marked with ★ in the list for {days} days.\n"
                         "Show only the new games in the Game hours list?"),
    "and_more": "…and {count} more",
    "auto_starting": "Starting hours mode automatically (as set).",
    "stream_window_closed": "The stream window was closed.",
    "runner_not_ready": "The dummy game runner is still being prepared. Please wait a few seconds.",
    "library_not_ready": "The game list is still loading. Please wait.",
    "open_discord": "Open Discord",
    "discord_launching": "Opening Discord…",
    "discord_launch_failed": "Couldn't open Discord: {error}",
    "discord_not_installed": ("The Discord desktop app doesn't seem to be installed.\n"
                              "Open the Discord download page?"),
    "ask_launch_discord": ("Discord isn't running, so dummy games won't be counted.\nOpen Discord for you?\n\n"
                           "Yes: open Discord and start\nNo: start anyway\nCancel: don't start yet"),
    "ask_open_discord_now": "Open Discord now?",
    "check_fix": "Check & repair",
    "checking": "Checking and repairing…",
    "check_title": "Check results",
    "check_all_ok": "Everything looks good!",
    "chk_app": "App: {detail}",
    "chk_app_exe": "EXE build (no separate Python needed)",
    "chk_app_py": "Python {version}, tkinter OK",
    "chk_folder_ok": "The data folder is writable",
    "chk_folder_fail": "Can't write to the data folder: {error}",
    "chk_runner_ok": "Dummy game runner OK",
    "chk_runner_fixed": "The dummy game runner was missing and has been rebuilt",
    "chk_runner_fail": "Couldn't build the dummy game runner: {error}",
    "chk_launch_ok": "Test launch of a dummy game worked (not blocked by antivirus)",
    "chk_launch_fail": "Test launch of a dummy game failed: {error}",
    "chk_list_ok": "Game list OK ({count:,} games)",
    "chk_list_fixed": "The game list wasn't loaded; downloaded it again ({count:,} games)",
    "chk_list_fail": "Couldn't load the game list: {error}",
    "chk_discord_running": "Discord is running",
    "chk_discord_closed": "Discord is installed but not running",
    "chk_discord_missing": "The Discord desktop app wasn't found",
    "chk_discord_unknown": "Couldn't tell whether Discord is running",
    "self_test_title": "Self test",
    "confirm_no_discord": ("Discord doesn't seem to be running, so dummy games won't be counted.\n"
                           "(The timer pauses while Discord is closed.)\n\nStart anyway?"),
    "confirm_stop_variety": "Games-played mode is running. Stop it and switch to hours mode?",
    "start_hours_first": "Click \"Start hours mode\" first.",
    "target_reached": "You've already reached the target. Raise the target to keep going.",
    "confirm_stop_hours": ("Hours mode is running. Stop it and switch to games-played mode?\n"
                           "(Hours still add up during games-played mode.)"),
    "no_played": "There's no opened history yet.",
    "confirm_clear_played": ("Clear the opened history for {count} games?\n"
                             "Games-played mode may pick them again afterwards."),
    "cleared_played": "Cleared the opened history.",
    "bad_empty": "The \"not detected\" list is empty.",
    "confirm_clear_bad": "Clear {count} games from the \"not detected\" list?",
    "cleared_bad": "Cleared the \"not detected\" list.",
    "stream_already_open": "The stream window is already open.",
    "stream_open_failed": "Couldn't open the stream window: {error}",
    "stream_opened": ("Opened the stream window: {name}. In a Discord voice channel, "
                      "click \"Share Your Screen\" and pick this window."),
    "stream_closed_log": "Closed the stream window.",
    "boot_on": "The app will now open when Windows starts.",
    "boot_off": "The app will no longer open when Windows starts.",
    "setting_failed": "Couldn't change the setting: {error}",
    "suggest_auto_start": ("Also turn on \"Start hours mode when the app opens\"?\n"
                           "Then idling resumes by itself after the PC restarts."),
    "stop_first": "Click \"Stop all\" first.",
    "confirm_delete_files": "Delete all dummy game files?\n(They're recreated automatically next time.)",
    "deleted_files": "Deleted all dummy game files.",
    "confirm_close": "Idling is still running. Closing the app stops all dummy games.\nClose anyway?",
}

def t(key: str, **values) -> str:
    text = STRINGS[key]
    return text.format(**values) if values else text




# ============================================================================
# ============================================================================

def fmt_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def fmt_hours_minutes(seconds: float) -> str:
    total_minutes = int(math.ceil(max(0.0, seconds) / 60))
    hours, minutes = divmod(total_minutes, 60)
    if hours and minutes:
        return t("dur_hm", h=hours, m=minutes)
    if hours:
        return t("dur_h", h=hours)
    return t("dur_m", m=minutes)


def next_tier(value: int, tiers):
    for name, need in tiers:
        if value < need:
            return name, need
    return None


def write_log_file(line: str) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d ") + line + "\n")
    except OSError:
        pass


def rotate_log() -> None:
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000:
            os.replace(LOG_FILE, LOG_FILE.with_name("log.old.txt"))
    except OSError:
        pass


def decode_console(data: bytes) -> str:
    for encoding in ("oem", "utf-8"):
        try:
            return data.decode(encoding, errors="replace")
        except LookupError:
            continue
    return data.decode("latin-1")


def write_crash_log(details: str) -> Path:
    path = DATA_DIR / "crash_log.txt"
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("==== %Y-%m-%d %H:%M:%S ====\n") + details + "\n")
    except OSError:
        pass
    return path


def show_native_error(title: str, message: str) -> None:
    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
            return
        except Exception:
            pass
    if sys.stderr is not None:
        sys.stderr.write(message + "\n")


def bundled_file(name: str):
    folders = [Path(__file__).resolve().parent]
    if getattr(sys, "_MEIPASS", None):
        folders.append(Path(sys._MEIPASS))
    for folder in folders:
        path = folder / name
        if path.is_file():
            return path
    return None


def app_executable() -> str:
    if getattr(sys, "frozen", False):                  # PyInstaller
        return sys.executable
    compiled = globals().get("__compiled__")           # Nuitka
    original = getattr(compiled, "original_argv0", None)
    return os.path.abspath(original or sys.argv[0])


# ============================================================================
# ============================================================================

class Game:
    __slots__ = ("id", "name", "exe")

    def __init__(self, app_id: str, name: str, exe: str):
        self.id = app_id
        self.name = name
        self.exe = exe

    def __repr__(self) -> str:
        return f"Game({self.id!r}, {self.name!r}, {self.exe!r})"


_ID_RE = re.compile(r"\d{5,25}")
_BAD_PATH_CHARS = set('<>:"|?*')
_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


def normalize_exe_name(raw):
    if not isinstance(raw, str):
        return None
    name = raw.replace("\\", "/").lower()
    if not name or name.startswith(">") or name.startswith("/"):
        return None
    if len(name) > 120 or not name.endswith(".exe"):
        return None
    if any(ch in _BAD_PATH_CHARS or ord(ch) < 32 for ch in name):
        return None
    for part in name.split("/"):
        if part in ("", ".", ".."):
            return None
        if part != part.strip() or part.endswith("."):
            return None
        if part.split(".")[0] in _RESERVED_NAMES:
            return None
    return name


def match_key(raw):
    if not isinstance(raw, str):
        return None
    base = raw.strip().replace("\\", "/").lower().lstrip(">").rsplit("/", 1)[-1]
    for token in ("_64", ".x64", "x64", "64"):
        base = base.replace(token, "")
    return base or None


def pick_windows_exe(app: dict):
    for entry in app.get("executables") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("os") != "win32" or entry.get("is_launcher") or entry.get("arguments"):
            continue
        name = normalize_exe_name(entry.get("name"))
        if name:
            return name
    return None


def clean_game_name(raw) -> str:
    text = "".join(ch if ch.isprintable() else " " for ch in str(raw))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:80] or "Unknown"


class GameLibrary:

    def __init__(self, games, total_apps: int):
        self.games = sorted(games, key=lambda g: g.name.lower())
        self.by_id = {g.id: g for g in self.games}
        self.total_apps = total_apps
        self.source = ""

    @classmethod
    def from_raw(cls, raw, games_dir=None, max_path: int = 240) -> GameLibrary:
        if not isinstance(raw, list):
            raise ValueError(t("list_format_bad"))
        apps = [a for a in raw if isinstance(a, dict)]

        key_count = {}
        for app in apps:
            keys = set()
            for entry in app.get("executables") or []:
                if isinstance(entry, dict):
                    key = match_key(entry.get("name"))
                    if key:
                        keys.add(key)
            for key in keys:
                key_count[key] = key_count.get(key, 0) + 1

        prefix_len = len(str(games_dir)) if games_dir else 0
        games, seen = [], set()
        for app in apps:
            app_id = str(app.get("id", ""))
            name = app.get("name")
            if not _ID_RE.fullmatch(app_id) or app_id in seen:
                continue
            if not isinstance(name, str) or not name.strip():
                continue
            exe = pick_windows_exe(app)
            if not exe or key_count.get(match_key(exe), 0) != 1:
                continue
            if prefix_len and prefix_len + len(app_id) + len(exe) + 2 > max_path:
                continue
            seen.add(app_id)
            games.append(Game(app_id, clean_game_name(name), exe))
        return cls(games, len(apps))

    def search(self, text: str, limit: int = 300, keep=None):
        text = text.strip().lower()
        starts, contains = [], []
        for game in self.games:
            if keep is not None and not keep(game):
                continue
            if not text:
                starts.append(game)
                if len(starts) >= limit:
                    break
                continue
            lowered = game.name.lower()
            if lowered.startswith(text):
                starts.append(game)
            elif text in lowered:
                contains.append(game)
        return (starts + contains)[:limit]

    def pick_random(self, count: int, exclude=()):
        exclude = set(exclude)
        pool = [g for g in self.games if g.id not in exclude]
        return random.sample(pool, min(max(0, int(count)), len(pool)))


def download_list(url: str, timeout: float = 60) -> bytes:
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def remember_list_source(url: str) -> None:
    try:
        info = CACHE_FILE.stat()
        SOURCE_FILE.write_text(json.dumps({"url": url, "size": info.st_size, "mtime_ns": info.st_mtime_ns}),
                               encoding="utf-8")
    except OSError:
        pass


def cached_list_source() -> str:
    try:
        data = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
        info = CACHE_FILE.stat()
        if data.get("size") == info.st_size and data.get("mtime_ns") == info.st_mtime_ns:
            url = data.get("url")
            return url if isinstance(url, str) else ""
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return ""


def load_library(force_download: bool = False, log=print) -> GameLibrary:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    raw, source = None, ""
    fresh = CACHE_FILE.exists() and time.time() - CACHE_FILE.stat().st_mtime < LIST_MAX_AGE
    if force_download or not fresh:
        for url in DETECTABLE_SOURCES:
            try:
                log(t("dl_list", url=url))
                data = download_list(url)
                parsed = json.loads(data.decode("utf-8"))
                if not isinstance(parsed, list) or len(parsed) < 100:
                    raise ValueError(t("list_invalid"))
                temp = CACHE_FILE.with_suffix(".tmp")
                temp.write_bytes(data)
                os.replace(temp, CACHE_FILE)
                remember_list_source(url)
                raw, source = parsed, url
                break
            except Exception as exc:
                log(t("dl_failed", error=exc))
    if raw is None:
        if not CACHE_FILE.exists():
            raise RuntimeError(t("dl_no_cache"))
        if force_download or not fresh:
            log(t("using_cache"))
        raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        source = cached_list_source()
    library = GameLibrary.from_raw(raw, GAMES_DIR)
    library.source = source
    if not library.games:
        raise RuntimeError(t("no_usable_games"))
    return library


_known_lock = threading.Lock()


def find_new_games(library, path=None) -> list:
    if library.source != DETECTABLE_SOURCES[0]:
        return []
    path = KNOWN_FILE if path is None else path
    with _known_lock:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = None
        except ValueError:
            text = ""
        except OSError:
            return []
        known = set()
        if text:
            try:
                data = json.loads(text)
                ids = data.get("ids")
                if data.get("rules") == GAME_RULES_VERSION and isinstance(ids, list):
                    known = {str(x) for x in ids}
            except (ValueError, TypeError, AttributeError):
                pass
        current = {g.id for g in library.games}
        new_games = [g for g in library.games if g.id not in known] if known else []
        if not current <= known:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps({"rules": GAME_RULES_VERSION, "ids": sorted(known | current)}),
                                encoding="utf-8")
                os.replace(temp, path)
            except OSError:
                return []
        return new_games


# ============================================================================
# ============================================================================

RUNNER_SOURCE = r"""// Discord Badge Idler - dummy game window
// Compiled automatically by discord_badge_idler.py (C# 5 / .NET Framework 4)
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace BadgeIdler
{
    public class RunnerForm : Form
    {
        private readonly string gameTitle;
        private readonly string hintText;
        private readonly bool streamMode;
        private readonly DateTime startTime;
        private readonly System.Windows.Forms.Timer timer;
        private readonly Font titleFont;
        private readonly Font clockFont;
        private readonly Font hintFont;
        private readonly bool startMinimized;

        public bool ClosedByUser { get; private set; }

        [System.Runtime.InteropServices.DllImport("user32.dll", EntryPoint = "ShowWindow")]
        private static extern bool NativeShowWindow(IntPtr hWnd, int nCmdShow);

        public RunnerForm(string gameTitle, string hintText, int slot, bool streamMode, bool minimized)
        {
            this.gameTitle = gameTitle;
            this.hintText = hintText;
            this.streamMode = streamMode;
            this.startMinimized = minimized;
            this.startTime = DateTime.Now;

            Text = gameTitle;
            DoubleBuffered = true;
            ResizeRedraw = true;
            BackColor = Color.FromArgb(30, 31, 34);
            ForeColor = Color.White;

            string fontName = "Segoe UI";
            if (streamMode)
            {
                titleFont = new Font(fontName, 30f, FontStyle.Bold);
                clockFont = new Font(fontName, 54f, FontStyle.Regular);
                hintFont = new Font(fontName, 12f, FontStyle.Regular);
                FormBorderStyle = FormBorderStyle.Sizable;
                ClientSize = new Size(1280, 720);
                StartPosition = FormStartPosition.CenterScreen;
            }
            else
            {
                titleFont = new Font(fontName, 11f, FontStyle.Bold);
                clockFont = new Font(fontName, 18f, FontStyle.Regular);
                hintFont = new Font(fontName, 8f, FontStyle.Regular);
                FormBorderStyle = FormBorderStyle.FixedSingle;
                MaximizeBox = false;
                ClientSize = new Size(340, 110);
                StartPosition = FormStartPosition.Manual;
                Rectangle area = Screen.PrimaryScreen.WorkingArea;
                int w = Width + 8;
                int h = Height + 8;
                int perColumn = Math.Max(1, (area.Height - 8) / h);
                int columns = Math.Max(1, (area.Width - 8) / w);
                int perLayer = perColumn * columns;
                int layer = slot / perLayer;
                int index = slot % perLayer;
                int col = index / perColumn;
                int row = index % perColumn;
                int offset = (layer % 8) * 24;
                int x = Math.Max(area.Left, area.Right - w * (col + 1) - offset);
                int y = Math.Max(area.Top, area.Bottom - h * (row + 1) - offset);
                Location = new Point(x, y);
            }
            timer = new System.Windows.Forms.Timer();
            timer.Interval = streamMode ? 40 : 1000;
            timer.Tick += OnTimerTick;
            timer.Start();
        }

        protected override bool ShowWithoutActivation
        {
            get { return !streamMode; }
        }

        // Minimize with SW_SHOWMINNOACTIVE so the window that is in use keeps the focus
        protected override void OnShown(EventArgs e)
        {
            base.OnShown(e);
            if (startMinimized)
            {
                NativeShowWindow(Handle, 7);
            }
        }

        private void OnTimerTick(object sender, EventArgs e)
        {
            Invalidate();
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (e.CloseReason == CloseReason.UserClosing || e.CloseReason == CloseReason.TaskManagerClosing)
            {
                ClosedByUser = true;
            }
            base.OnFormClosing(e);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            Graphics g = e.Graphics;
            int w = ClientSize.Width;
            int h = ClientSize.Height;
            TimeSpan t = DateTime.Now - startTime;
            string clock = string.Format("{0:00}:{1:00}:{2:00}", (int)t.TotalHours, t.Minutes, t.Seconds);

            if (streamMode)
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                double s = t.TotalSeconds;
                for (int i = 0; i < 6; i++)
                {
                    double a = s * (0.25 + i * 0.07) + i * 1.7;
                    int r = Math.Max(20, h / 8 + i * h / 30);
                    int cx = (int)(w / 2 + Math.Cos(a) * w / 3);
                    int cy = (int)(h / 2 + Math.Sin(a * 1.3) * h / 3);
                    using (SolidBrush b = new SolidBrush(Color.FromArgb(60, 88 + i * 25, 101, 242)))
                    {
                        g.FillEllipse(b, cx - r, cy - r, r * 2, r * 2);
                    }
                }
                DrawLine(g, gameTitle, titleFont, h / 2 - 110, 70);
                DrawLine(g, clock, clockFont, h / 2 - 30, 100);
                DrawLine(g, "Discord Badge Idler", hintFont, h - 40, 30);
            }
            else
            {
                DrawLine(g, gameTitle, titleFont, 8, 28);
                DrawLine(g, clock, clockFont, 36, 40);
                DrawLine(g, hintText, hintFont, 80, 22);
            }
        }

        private void DrawLine(Graphics g, string text, Font font, int y, int height)
        {
            Rectangle rect = new Rectangle(8, y, ClientSize.Width - 16, height);
            TextRenderer.DrawText(g, text, font, rect, Color.White,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                timer.Dispose();
                titleFont.Dispose();
                clockFont.Dispose();
                hintFont.Dispose();
            }
            base.Dispose(disposing);
        }

        // When the Python app exits or crashes, stdin breaks and this window closes itself (no orphans).
        private static void WatchStdin()
        {
            try
            {
                using (System.IO.Stream input = Console.OpenStandardInput())
                {
                    byte[] buffer = new byte[256];
                    while (input.Read(buffer, 0, buffer.Length) > 0)
                    {
                    }
                }
            }
            catch (Exception)
            {
            }
            Environment.Exit(0);
        }

        [STAThread]
        public static int Main(string[] args)
        {
            string title = "Game";
            string hint = "Use Stop in the main app to end";
            int slot = 0;
            bool stream = false;
            bool minimized = false;
            bool watchStdin = false;
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (a == "--title" && i + 1 < args.Length)
                {
                    i++;
                    title = args[i];
                }
                else if (a == "--hint" && i + 1 < args.Length)
                {
                    i++;
                    hint = args[i];
                }
                else if (a == "--slot" && i + 1 < args.Length)
                {
                    i++;
                    int.TryParse(args[i], out slot);
                }
                else if (a == "--stream")
                {
                    stream = true;
                }
                else if (a == "--min")
                {
                    minimized = true;
                }
                else if (a == "--watch-stdin")
                {
                    watchStdin = true;
                }
            }
            if (slot < 0)
            {
                slot = 0;
            }

            if (watchStdin)
            {
                System.Threading.Thread watcher = new System.Threading.Thread(new System.Threading.ThreadStart(WatchStdin));
                watcher.IsBackground = true;
                watcher.Start();
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            RunnerForm form = new RunnerForm(title, hint, slot, stream, minimized);
            Application.Run(form);
            return form.ClosedByUser ? 2 : 0;
        }
    }
}
"""

RUNNER_VERSION = hashlib.sha1(RUNNER_SOURCE.encode("utf-8")).hexdigest()[:12]


def find_csc():
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for sub in ("Framework64", "Framework"):
        path = Path(windir) / "Microsoft.NET" / sub / "v4.0.30319" / "csc.exe"
        if path.is_file():
            return path
    return None


class CscMissingError(RuntimeError):
    pass


def build_runner(log=print) -> Path:
    RUNNER_DIR.mkdir(parents=True, exist_ok=True)
    exe = RUNNER_DIR / "BadgeIdlerRunner.exe"
    stamp = RUNNER_DIR / "version.txt"
    if exe.is_file() and stamp.is_file() and stamp.read_text(encoding="utf-8").strip() == RUNNER_VERSION:
        return exe
    bundled = bundled_file("BadgeIdlerRunner.exe") if IS_FROZEN else None
    if bundled is not None:
        shutil.copyfile(str(bundled), str(exe))
        stamp.write_text(RUNNER_VERSION, encoding="utf-8")
        log(t("runner_from_bundle"))
        return exe
    csc = find_csc()
    if csc is None:
        raise CscMissingError(t("csc_missing"))
    log(t("compiling"))
    source = RUNNER_DIR / "BadgeIdlerRunner.cs"
    source.write_text(RUNNER_SOURCE, encoding="utf-8-sig")
    command = [str(csc), "/nologo", "/noconfig", "/target:winexe", "/optimize+", "/codepage:65001",
               "/r:System.dll", "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll",
               "/out:" + str(exe), str(source)]
    result = subprocess.run(command, capture_output=True, timeout=180, creationflags=CREATE_NO_WINDOW)
    if result.returncode != 0 or not exe.is_file():
        output = decode_console(result.stdout + result.stderr).strip()
        raise RuntimeError(t("compile_failed", output=output[-1500:]))
    stamp.write_text(RUNNER_VERSION, encoding="utf-8")
    log(t("compiled"))
    return exe


_ENVIRONMENT_WINERRORS = {5, 32, 225, 226, 1260, 4551}


def explain_launch_error(exc) -> str:
    code = getattr(exc, "winerror", None)
    if code in (225, 226):
        return t("err_av", error=exc)
    if code in (1260, 4551):
        return t("err_policy", error=exc)
    if code in (5, 32):
        return t("err_locked", error=exc)
    return str(exc)


def fake_exe_path(game: Game, games_dir=None) -> Path:
    base = Path(games_dir) if games_dir else GAMES_DIR
    path = base.joinpath(game.id, *game.exe.split("/"))
    base_abs = os.path.abspath(str(base))
    if os.path.commonpath([base_abs, os.path.abspath(str(path))]) != base_abs:
        raise ValueError(t("unsafe_path", exe=game.exe))
    return path


class FakeGame:

    def __init__(self, game: Game, runner, slot: int = 0, minimized: bool = False,
                 stream: bool = False, games_dir=None):
        self.game = game
        self.runner = Path(runner)
        self.slot = slot
        self.minimized = minimized
        self.stream = stream
        self.games_dir = games_dir
        self.proc = None
        self.play_seconds = 0.0
        self.crash_times = []

    @property
    def exe_path(self) -> Path:
        return fake_exe_path(self.game, self.games_dir)

    def start(self) -> None:
        path = self.exe_path
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or not filecmp.cmp(str(self.runner), str(path), shallow=False):
            shutil.copy(str(self.runner), str(path))
        args = [str(path), "--title", self.game.name, "--slot", str(self.slot),
                "--hint", t("runner_hint"), "--watch-stdin"]
        if self.minimized:
            args.append("--min")
        if self.stream:
            args.append("--stream")
        self._close_pipe()
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, cwd=str(path.parent))

    def exit_code(self):
        if self.proc is None:
            return -1
        return self.proc.poll()

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
        self._close_pipe()

    def _close_pipe(self) -> None:
        if self.proc is not None and self.proc.stdin is not None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass


def self_test_launch(runner, seconds: float = 2.0, games_dir=None):
    game = Game("1000000000000000000", t("self_test_title"), "selftest/badge_idler_selftest.exe")
    fake = FakeGame(game, runner, minimized=True, games_dir=games_dir)
    try:
        fake.start()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return explain_launch_error(exc)
    try:
        time.sleep(seconds)
        code = fake.exit_code()
        return None if code is None else f"exit code {code}"
    finally:
        fake.stop()


# ============================================================================
# ============================================================================

class State:
    def __init__(self, path: Path):
        self.path = path
        self.played_ids = set()
        self.opened_ids = set()
        self.bad_ids = set()
        self.new_games = {}
        self.total_seconds = 0.0
        self.settings = dict(DEFAULT_SETTINGS)

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        self.played_ids = {str(x) for x in data.get("played_ids", []) if isinstance(x, (str, int))}
        self.bad_ids = {str(x) for x in data.get("bad_ids", []) if isinstance(x, (str, int))}
        self.opened_ids = {str(x) for x in data.get("opened_ids", []) if isinstance(x, (str, int))}
        self.opened_ids |= self.played_ids
        try:
            self.total_seconds = float(data.get("total_seconds", 0) or 0)
        except (TypeError, ValueError):
            self.total_seconds = 0.0
        new_games = data.get("new_games")
        if isinstance(new_games, dict):
            self.new_games = {key: float(value) for key, value in new_games.items()
                              if _ID_RE.fullmatch(str(key)) and type(value) in (int, float) and math.isfinite(value)}
        self.prune_new_games()
        settings = data.get("settings")
        if isinstance(settings, dict):
            for key, default in DEFAULT_SETTINGS.items():
                value = settings.get(key, default)
                if type(value) is type(default):
                    self.settings[key] = value
        for key in ("hours_pick", "stream_pick"):
            if self.settings[key] not in PICK_MODES:
                self.settings[key] = "all"
        low, high = AUTO_STOP_LIMITS
        if not low <= self.settings["auto_stop_hours"] <= high:
            self.settings["auto_stop_hours"] = DEFAULT_SETTINGS["auto_stop_hours"]

    def save(self) -> None:
        data = {
            "played_ids": sorted(self.played_ids),
            "bad_ids": sorted(self.bad_ids),
            "opened_ids": sorted(self.opened_ids),
            "new_games": {key: round(value) for key, value in sorted(self.new_games.items())},
            "total_seconds": round(self.total_seconds, 1),
            "settings": self.settings,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError:
            pass

    def add_new_games(self, games, now=None) -> None:
        now = time.time() if now is None else now
        for game in games:
            self.new_games.setdefault(game.id, now)
        self.prune_new_games(now)

    def prune_new_games(self, now=None) -> None:
        now = time.time() if now is None else now
        limit = NEW_GAME_DAYS * 86400
        self.new_games = {key: found for key, found in self.new_games.items() if now - found < limit}


# ============================================================================
# ============================================================================

class Idler:
    def __init__(self, state: State, log):
        self.state = state
        self.log = log
        self.runner = None
        self.library = None
        self.games_dir = None
        self.discord_running = True
        self.mode = None                  # None / "hours" / "variety"
        self.slots = []
        self.parallel = 1
        self.minimized = False
        self.pick_mode = "all"
        self.stop_after = None
        self.stop_limit = None
        self.auto_stopped = None
        self.session_seconds = 0.0
        self.queue = []
        self.variety_total = 0
        self.variety_done = 0
        self.variety_skipped = 0
        self.variety_seconds = 900.0
        self.then_hours = None
        self.last_result = None
        self._launch_failures = 0
        self._last_tick = None
        self._last_save = 0.0

    @property
    def ready(self) -> bool:
        return self.runner is not None and self.library is not None

    def running_ids(self):
        return {fg.game.id for fg in self.slots}

    def pick_games(self, count: int, pick_mode: str = "all", exclude=()):
        exclude = set(exclude) | self.state.bad_ids
        opened = self.state.opened_ids
        pool = []
        for game in self.library.games:
            if game.id in exclude:
                continue
            if pick_mode == "opened" and game.id not in opened:
                continue
            if pick_mode == "unopened" and game.id in opened:
                continue
            if pick_mode == "new" and game.id not in self.state.new_games:
                continue
            pool.append(game)
        return random.sample(pool, min(max(0, int(count)), len(pool)))

    def _free_slot(self) -> int:
        used = {fg.slot for fg in self.slots}
        slot = 0
        while slot in used:
            slot += 1
        return slot

    def _launch(self, game: Game, slot=None):
        if not Path(self.runner).is_file():
            self._launch_failures += 3
            self.log(t("runner_missing"))
            return None
        fake = FakeGame(game, self.runner, slot=self._free_slot() if slot is None else slot,
                        minimized=self.minimized, games_dir=self.games_dir)
        try:
            fake.start()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self._launch_failures += 1
            if getattr(exc, "winerror", None) not in _ENVIRONMENT_WINERRORS:
                self.state.bad_ids.add(game.id)
            self.log(t("launch_failed", name=game.name, error=explain_launch_error(exc)))
            return None
        self._launch_failures = 0
        self.slots.append(fake)
        self.state.opened_ids.add(game.id)
        self.log(t("now_playing", name=game.name))
        return fake

    def _begin(self) -> None:
        self.session_seconds = 0.0
        self._last_tick = None
        self._set_awake(True)

    def start_hours(self, main_game=None, parallel: int = 1, minimized: bool = False,
                    pick_mode: str = "all", stop_after=None) -> bool:
        if not self.ready:
            return False
        self.stop(quiet=True)
        self.auto_stopped = None
        self.parallel = max(1, min(MAX_PARALLEL, int(parallel)))
        self.minimized = bool(minimized)
        self.pick_mode = pick_mode if pick_mode in PICK_MODES else "all"
        games = [main_game] if main_game is not None else []
        need = self.parallel - len(games)
        picks = self.pick_games(need, self.pick_mode, {g.id for g in games})
        if not games and not picks and self.pick_mode == "new":
            self.log(t("no_new_games_fallback"))
            self.pick_mode = "all"
            picks = self.pick_games(need, self.pick_mode)
        if len(picks) < need:
            self.log(t("only_n_matched", count=len(picks)))
        games += picks
        if not games:
            self.log(t("no_match"))
            return False
        self.mode = "hours"
        for game in games:
            self._launch(game)
        if not self.slots:
            self.log(t("none_started"))
            self.stop(quiet=True)
            return False
        self._begin()
        self.log(t("hours_started", count=len(self.slots)))
        self.set_stop_after(stop_after)
        return True

    def set_stop_after(self, seconds) -> None:
        seconds = float(seconds) if seconds else None
        if seconds == self.stop_limit:
            return
        self.stop_limit = seconds
        self.stop_after = None if seconds is None else self.session_seconds + seconds
        if self.mode == "hours":
            self.log(t("auto_stop_set", time=fmt_hours_minutes(seconds)) if seconds else t("auto_stop_off"))

    def replace_main(self):
        if self.mode != "hours" or not self.slots:
            return None
        old = self.slots[0]
        old.stop()
        self.slots.remove(old)
        self.state.bad_ids.add(old.game.id)
        self.log(t("marked_bad", name=old.game.name))
        picks = self.pick_games(1, self.pick_mode, self.running_ids())
        if not picks:
            self.log(t("no_more_games"))
            return None
        fake = self._launch(picks[0], slot=old.slot)
        if fake is not None:
            self.slots.remove(fake)
            self.slots.insert(0, fake)
        return fake

    def start_variety(self, count: int, minutes: float, parallel: int = 1,
                      minimized: bool = False, then_hours=None) -> bool:
        if not self.ready:
            return False
        self.stop(quiet=True)
        self.auto_stopped = None
        picks = self.pick_games(count, "unopened", self.state.played_ids)
        if not picks:
            self.log(t("no_unplayed"))
            return False
        if len(picks) < count:
            self.log(t("only_n_left", count=len(picks)))
        self.mode = "variety"
        self.queue = list(picks)
        self.variety_total = len(picks)
        self.variety_done = 0
        self.variety_skipped = 0
        self.variety_seconds = max(1.0, float(minutes) * 60.0)
        self.parallel = max(1, min(MAX_PARALLEL, int(parallel)))
        self.minimized = bool(minimized)
        self.then_hours = then_hours
        self._launch_failures = 0
        self._begin()
        self.log(t("variety_started", total=self.variety_total,
                   duration=fmt_hours_minutes(self.variety_seconds), parallel=self.parallel))
        self._fill_variety()
        return self.mode == "variety"

    def _fill_variety(self) -> None:
        while self.mode == "variety" and len(self.slots) < self.parallel and self.queue:
            game = self.queue.pop(0)
            if self._launch(game) is None:
                self.variety_skipped += 1
                if self._launch_failures >= 3:
                    self.log(t("too_many_failures"))
                    self.stop(quiet=True)
                    return

    def _finish_variety(self) -> None:
        then = self.then_hours
        self.stop(quiet=True)
        done, skipped = self.last_result
        self.log(t("variety_finished", done=done, skipped=skipped))
        if then is not None:
            self.log(t("switch_to_hours"))
            self.start_hours(then.get("game"), then.get("parallel", 1), then.get("minimized", False),
                             then.get("pick_mode", "all"), then.get("stop_after"))

    def variety_eta_seconds(self) -> float:
        if self.mode != "variety":
            return 0.0
        remaining = sum(max(0.0, self.variety_seconds - fg.play_seconds) for fg in self.slots)
        remaining += len(self.queue) * self.variety_seconds
        return remaining / max(1, self.parallel)

    def stop(self, quiet: bool = False) -> None:
        was_running = self.mode is not None
        if self.mode == "variety":
            self.last_result = (self.variety_done, self.variety_skipped)
        for fake in self.slots:
            fake.stop()
        self.slots = []
        self.queue = []
        self.mode = None
        self.then_hours = None
        self.stop_after = None
        self.stop_limit = None
        self._set_awake(False)
        self.state.save()
        if was_running and not quiet:
            self.log(t("stopped_all"))

    def tick(self, now=None) -> None:
        now = time.monotonic() if now is None else now
        if self.mode is None:
            self._last_tick = now
            return
        dt = 0.0 if self._last_tick is None else min(max(now - self._last_tick, 0.0), 5.0)
        self._last_tick = now
        counting = bool(self.discord_running)

        for fake in list(self.slots):
            code = fake.exit_code()
            if code is None:
                if counting:
                    fake.play_seconds += dt
                continue
            if code == USER_CLOSED_EXIT_CODE:
                self.log(t("user_closed", name=fake.game.name))
                self._drop(fake)
                continue
            fake.crash_times = [x for x in fake.crash_times if now - x < 60] + [now]
            if len(fake.crash_times) >= 3:
                self.log(t("crash_loop", name=fake.game.name))
                self.state.bad_ids.add(fake.game.id)
                self._drop(fake)
                continue
            try:
                fake.start()
                self.log(t("restarted", name=fake.game.name))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.log(t("restart_failed", name=fake.game.name, error=explain_launch_error(exc)))
                self._drop(fake)

        if self.slots and counting:
            self.session_seconds += dt
            self.state.total_seconds += dt

        if self.mode == "hours" and self.stop_after is not None and self.session_seconds >= self.stop_after:
            limit = self.stop_limit
            self.stop(quiet=True)
            self.auto_stopped = limit
            self.log(t("auto_stopped", time=fmt_hours_minutes(limit)))
            return

        if self.mode == "variety":
            for fake in list(self.slots):
                if fake.play_seconds >= self.variety_seconds:
                    fake.stop()
                    self.slots.remove(fake)
                    self.state.played_ids.add(fake.game.id)
                    self.variety_done += 1
                    self.log(t("game_done", count=self.variety_done, name=fake.game.name))
            self._fill_variety()
            if self.mode == "variety" and not self.slots and not self.queue:
                self._finish_variety()
                return
        elif self.mode == "hours" and not self.slots:
            self.log(t("hours_stopped_empty"))
            self.stop(quiet=True)
            return

        if now - self._last_save >= 60:
            self.state.save()
            self._last_save = now

    def _drop(self, fake: FakeGame) -> None:
        fake.stop()
        if fake in self.slots:
            self.slots.remove(fake)
        if self.mode == "variety":
            self.variety_skipped += 1

    @staticmethod
    def _set_awake(on: bool) -> None:
        if os.name != "nt":
            return
        try:
            set_state = ctypes.windll.kernel32.SetThreadExecutionState
            set_state.argtypes = [ctypes.c_uint32]
            set_state.restype = ctypes.c_uint32
            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            set_state(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
        except Exception:
            pass


# ============================================================================
# ============================================================================

def is_discord_running():
    if os.name != "nt":
        return None
    try:
        output = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=30,
                                creationflags=CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    text = output.decode("ascii", errors="ignore")
    if not text.strip():
        return None
    for line in text.splitlines():
        name = line.split(",", 1)[0].strip().strip('"').lower()
        if name in DISCORD_PROCESS_NAMES:
            return True
    return False


def find_discord():
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    for folder, exe_name in DISCORD_INSTALLS:
        updater = Path(base) / folder / "Update.exe"
        if updater.is_file():
            return updater, exe_name
    return None


def launch_discord() -> bool:
    found = find_discord()
    if found is None:
        return False
    updater, exe_name = found
    subprocess.Popen([str(updater), "--processStart", exe_name], creationflags=CREATE_NO_WINDOW)
    return True


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "DiscordBadgeIdler"


def autostart_command() -> str:
    if IS_FROZEN:
        return f'"{app_executable()}" --autostart'
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    if windowless.is_file():
        exe = windowless
    return f'"{exe}" "{Path(__file__).resolve()}" --autostart'


def get_autostart() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
        return True
    except (ImportError, OSError):
        return False


def set_autostart(enabled: bool) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


_instance_mutex = None


def acquire_single_instance() -> bool:
    global _instance_mutex
    if os.name != "nt":
        return True
    try:
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, "Local\\DiscordBadgeIdler")
        if handle and ctypes.get_last_error() == 183:      # ERROR_ALREADY_EXISTS
            return False
        _instance_mutex = handle
    except Exception:
        pass
    return True


def _png_bytes(width: int, height: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) \
        + chunk(b"IEND", b"")


def _hex_rgb(color: str):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _inside_crossings(crossings, x: float) -> bool:
    inside = False
    for crossing in crossings:
        if x < crossing:
            break
        inside = not inside
    return inside


def _in_rounded_rect(x: float, y: float, left: float, top: float, right: float, bottom: float, radius: float) -> bool:
    if x < left or x > right or y < top or y > bottom:
        return False
    nx = min(max(x, left + radius), right - radius)
    ny = min(max(y, top + radius), bottom - radius)
    return (x - nx) ** 2 + (y - ny) ** 2 <= radius * radius


def _distance_to_segment(px: float, py: float, a, b) -> float:
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    k = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - k * dx, py - ay - k * dy)


def _render_png(width: int, height: int, paint, steps: int = 4) -> bytes:
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            r = g = b = a = 0.0
            for sy in range(steps):
                for sx in range(steps):
                    pr, pg, pb, pa = paint(x + (sx + 0.5) / steps, y + (sy + 0.5) / steps)
                    r, g, b, a = r + pr * pa, g + pg * pa, b + pb * pa, a + pa
            raw += bytes((round(r / a), round(g / a), round(b / a), round(255 * a / steps ** 2))) if a else bytes(4)
    return _png_bytes(width, height, raw)


def make_checkbox_png(size: int, checked: bool, hover: bool = False, gap: int = 0) -> bytes:
    box = _hex_rgb(COLORS["accent_hover" if hover else "accent"] if checked else COLORS["field"])
    edge = box if checked else _hex_rgb("#B5BAC1" if hover else "#6D6F78")
    radius, border, margin = size * 0.24, max(1.0, size / 11), 0.5
    tick = [(0.27 * size, 0.52 * size), (0.43 * size, 0.68 * size), (0.74 * size, 0.35 * size)]
    stroke = size * 0.13

    def paint(x, y):
        if not _in_rounded_rect(x, y, margin, margin, size - margin, size - margin, radius):
            return 0, 0, 0, 0.0
        if checked:
            near = min(_distance_to_segment(x, y, tick[0], tick[1]), _distance_to_segment(x, y, tick[1], tick[2]))
            return (255, 255, 255, 1.0) if near <= stroke / 2 else box + (1.0,)
        inner = _in_rounded_rect(x, y, margin + border, margin + border, size - margin - border,
                                 size - margin - border, max(radius - border, 0.0))
        return (box if inner else edge) + (1.0,)
    return _render_png(size + gap, size, paint)


def make_icon_png(size: int = 64) -> bytes:
    accent = _hex_rgb(COLORS["accent"])
    radius = size * 0.23
    cx, cy = size / 2, size * 0.53
    outer, inner = size * 0.34, size * 0.145
    star = []
    for i in range(10):
        r = outer if i % 2 == 0 else inner
        angle = math.pi / 2 + i * math.pi / 5
        star.append((cx + r * math.cos(angle), cy - r * math.sin(angle)))
    edges = list(zip(star, star[1:] + star[:1]))
    steps = 4
    raw = bytearray()
    for y in range(size):
        cover, white = [0] * size, [0] * size
        for sy in range(steps):
            py = y + (sy + 0.5) / steps
            dy = max(radius - py, py - (size - radius), 0.0)
            if dy >= radius:
                continue
            left = radius - math.sqrt(radius * radius - dy * dy)
            right = size - left
            crossings = sorted(x1 + (py - y1) * (x2 - x1) / (y2 - y1)
                               for (x1, y1), (x2, y2) in edges if (y1 <= py) != (y2 <= py))
            for x in range(size):
                for sx in range(steps):
                    px = x + (sx + 0.5) / steps
                    if left <= px <= right:
                        cover[x] += 1
                        if _inside_crossings(crossings, px):
                            white[x] += 1
        raw.append(0)
        for x in range(size):
            mix = white[x] / cover[x] if cover[x] else 0.0
            raw += bytes([round(c + (255 - c) * mix) for c in accent] + [round(255 * cover[x] / steps ** 2)])
    return _png_bytes(size, size, raw)


def make_icon_ico(sizes=(256, 64, 48, 32, 16)) -> bytes:
    images = [make_icon_png(size) for size in sizes]
    offset = 6 + 16 * len(images)
    entries = b""
    for size, data in zip(sizes, images):
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(images)


def use_dark_title_bar(window) -> None:
    if os.name != "nt":
        return
    try:
        user32, dwmapi = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
        dwmapi.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]
        window.update_idletasks()
        hwnd = int(window.wm_frame(), 16)
        on = ctypes.c_int(1)
        for attribute in (20, 19):
            if dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(on), ctypes.sizeof(on)) == 0:
                break
        color = ctypes.c_int(0x00221F1E)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), ctypes.sizeof(color))
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020)
    except Exception:
        pass


def enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# ============================================================================
# ============================================================================

_TkFrame = ttk.Frame if tk is not None else object


class ScrollableTab(_TkFrame):

    def __init__(self, master, padding=(16, 14)):
        super().__init__(master)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, background=COLORS["panel"], highlightthickness=0, borderwidth=0,
                                yscrollincrement=30)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.bar.grid(row=0, column=1, sticky="ns")
        self.bar.grid_remove()
        self.body = ttk.Frame(self.canvas, padding=padding)
        self._window = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._fit)
        self.canvas.bind("<Configure>", self._fit)

    def _fit(self, event=None) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        need = self.body.winfo_reqheight()
        full = max(need, height)
        self.canvas.itemconfigure(self._window, width=width, height=full)
        self.canvas.configure(scrollregion=(0, 0, width, full))
        if need > height + 1:
            self.bar.grid()
        else:
            self.bar.grid_remove()
            self.canvas.yview_moveto(0)

    def scrollable(self) -> bool:
        return self.body.winfo_reqheight() > self.canvas.winfo_height() + 1

    def scroll(self, event) -> None:
        if self.scrollable() and event.delta:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")


class GamePicker(_TkFrame):
    MAX_SHOW = 300

    def __init__(self, master, app, height: int = 7, mode_key=None):
        super().__init__(master)
        self.app = app
        self.mode_key = mode_key
        self.shown = []
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *args: self.refresh())

        row = ttk.Frame(self)
        row.pack(fill="x")
        app.translate(ttk.Label(row), "search_label").pack(side="left")
        ttk.Entry(row, textvariable=self.search_var).pack(side="left", fill="x", expand=True, padx=(6, 12))
        app.translate(ttk.Label(row), "filter_label").pack(side="left", padx=(0, 6))
        self.cmb_filter = ttk.Combobox(row, state="readonly", width=12)
        self.cmb_filter.pack(side="left", padx=(0, 8))
        self.cmb_filter.bind("<<ComboboxSelected>>", self._on_filter_changed)
        app.translate(ttk.Button(row, command=self.pick_random, style="Small.TButton"), "random_pick").pack(side="left")

        self.hint = ttk.Label(self, text=t("list_loading"), style="Muted.TLabel")
        self.hint.pack(side="bottom", anchor="w", pady=(6, 0))
        box = ttk.Frame(self, style="Field.TFrame")
        box.pack(fill="both", expand=True, pady=(8, 0))
        self.listbox = tk.Listbox(box, height=height, exportselection=False, activestyle="none",
                                  font=app.font_normal, **app._text_colors(COLORS["field"]))
        bar = ttk.Scrollbar(box, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=bar.set)
        self.listbox.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=6)
        bar.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", lambda event: self.update_hint())

        saved = app.state.settings.get(mode_key, "all") if mode_key else "all"
        if saved == "new" and not app.state.new_games:
            saved = "all"
            app.state.settings[mode_key] = saved
        self.cmb_filter.configure(values=self._filter_labels())
        self.cmb_filter.current(PICK_MODES.index(saved) if saved in PICK_MODES else 0)

    @staticmethod
    def _filter_labels():
        return [t("filter_all"), t("filter_opened"), t("filter_unopened"), t("filter_new")]

    def mode(self) -> str:
        index = self.cmb_filter.current()
        return PICK_MODES[index] if 0 <= index < len(PICK_MODES) else "all"

    def set_mode(self, mode: str, clear_search: bool = True) -> None:
        keep = None if clear_search else self._selected_now()
        self.cmb_filter.current(PICK_MODES.index(mode))
        if clear_search:
            self.search_var.set("")
        if self.mode_key:
            self.app.state.settings[self.mode_key] = self.mode()
            self.app.state.save()
        self.refresh(ensure=keep)

    def update_texts(self) -> None:
        index = self.cmb_filter.current()
        self.cmb_filter.configure(values=self._filter_labels())
        self.cmb_filter.current(index if 0 <= index < len(PICK_MODES) else 0)
        self.update_hint()

    def _on_filter_changed(self, event=None) -> None:
        if self.mode_key:
            self.app.state.settings[self.mode_key] = self.mode()
            self.app.state.save()
        self.refresh()

    def _keep(self, game: Game) -> bool:
        mode = self.mode()
        if mode == "opened":
            return game.id in self.app.state.opened_ids
        if mode == "unopened":
            return game.id not in self.app.state.opened_ids
        if mode == "new":
            return game.id in self.app.state.new_games
        return True

    def refresh(self, ensure=None) -> None:
        library = self.app.library
        self.listbox.delete(0, "end")
        self.shown = []
        if library is None:
            self.update_hint()
            return
        results = library.search(self.search_var.get(), self.MAX_SHOW, keep=self._keep)
        if ensure is not None and all(g.id != ensure.id for g in results):
            results = [ensure] + results[: self.MAX_SHOW - 1]
        self.shown = results
        opened, new_games = self.app.state.opened_ids, self.app.state.new_games
        for game in results:
            marks = (OPENED_MARK if game.id in opened else "") + (NEW_MARK if game.id in new_games else "")
            self.listbox.insert("end", marks + game.name)
        if ensure is not None:
            for index, game in enumerate(results):
                if game.id == ensure.id:
                    self.listbox.selection_clear(0, "end")
                    self.listbox.selection_set(index)
                    self.listbox.see(index)
                    break
        self.update_hint()

    def update_hint(self) -> None:
        if self.app.library is None:
            self.hint.configure(text=t("list_loading"))
            return
        game = self.selected()
        if game is not None:
            self.hint.configure(text=t("picked", name=game.name, exe=game.exe))
        else:
            more = "+" if len(self.shown) >= self.MAX_SHOW else ""
            self.hint.configure(text=t("search_count", count=len(self.shown), more=more))

    def selected(self):
        selection = self.listbox.curselection()
        if not selection:
            return None
        index = int(selection[0])
        return self.shown[index] if 0 <= index < len(self.shown) else None

    def select_game(self, game: Game) -> None:
        self.refresh(ensure=game)

    def _selected_now(self):
        game = self.selected()
        library = self.app.library
        if game is not None and library is not None:
            game = library.by_id.get(game.id)
        return game

    def refresh_keep(self) -> None:
        self.refresh(ensure=self._selected_now())

    def pick_random(self) -> None:
        if self.app.library is None:
            return
        picks = self.app.idler.pick_games(1, self.mode())
        if picks:
            self.select_game(picks[0])
        else:
            messagebox.showinfo(t("app_name"), t("no_match"))


class App:
    def __init__(self, root, autostart: bool = False):
        self.root = root
        self.autostart = autostart
        self.events = queue.Queue()
        self.state = State(STATE_FILE)
        self.state.load()
        self.library = None
        self.library_error = None
        self.runner = None
        self.runner_error = None
        self.discord_running = None
        self.discord_checked = False
        self.stream_game = None
        self._auto_started = False
        self._opened_seen = -1
        self._checking = False
        self._library_loading = True
        self._library_loaded_at = time.time()
        self._new_games_dialog_open = False
        self._auto_stop_job = None
        self._text_updaters = []
        self.idler = Idler(self.state, self.log)

        self._init_vars()
        self._build_ui()
        self._bind_traces()
        self.apply_texts()
        self.root.report_callback_exception = self._report_error
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)

        if self.var_boot.get():
            try:
                set_autostart(True)
            except Exception:
                pass

        self.log(t("started_app", app=t("app_name"), version=VERSION, folder=DATA_DIR))
        threading.Thread(target=self._setup_worker, daemon=True).start()
        threading.Thread(target=self._discord_worker, daemon=True).start()
        self.root.after(200, self._poll_events)
        self.root.after(1000, self._tick)
        self.root.after(LIST_CHECK_MS, self._auto_refresh_library)
        self.root.after(50, lambda: use_dark_title_bar(self.root))

    def _on_mousewheel(self, event) -> None:
        try:
            widget = self.root.winfo_containing(event.x_root, event.y_root)
        except (KeyError, tk.TclError):
            return
        if widget is None or widget.winfo_class() in ("Listbox", "Text", "TCombobox", "TSpinbox"):
            return
        while widget is not None:
            if isinstance(widget, ScrollableTab):
                widget.scroll(event)
                return
            widget = getattr(widget, "master", None)

    def _init_vars(self) -> None:
        s = self.state.settings
        self.var_hours_current = tk.IntVar(value=s["hours_current"])
        self.var_hours_parallel = tk.IntVar(value=s["hours_parallel"])
        self.var_games_current = tk.IntVar(value=s["games_current"])
        self.var_games_target = tk.IntVar(value=s["games_target"])
        self.var_games_buffer = tk.IntVar(value=s["games_buffer"])
        self.var_minutes = tk.IntVar(value=s["minutes_per_game"])
        self.var_variety_parallel = tk.IntVar(value=s["variety_parallel"])
        self.var_then_hours = tk.BooleanVar(value=s["then_hours"])
        self.var_minimized = tk.BooleanVar(value=s["minimized"])
        self.var_auto_start = tk.BooleanVar(value=s["auto_start"])
        self.var_auto_stop = tk.BooleanVar(value=s["auto_stop"])
        self.var_auto_stop_hours = tk.DoubleVar(value=s["auto_stop_hours"])
        self.var_boot = tk.BooleanVar(value=get_autostart())
        self.var_stream_current = tk.IntVar(value=s["stream_current"])

    def _bind_traces(self) -> None:
        for var in (self.var_hours_current, self.var_games_current, self.var_games_target,
                    self.var_games_buffer, self.var_minutes, self.var_variety_parallel,
                    self.var_stream_current):
            var.trace_add("write", lambda *args: self._refresh_calcs())
        self.var_auto_stop_hours.trace_add("write", self._apply_auto_stop)

    @staticmethod
    def _int(var, default: int, low: int, high: int) -> int:
        try:
            value = int(var.get())
        except (tk.TclError, ValueError, TypeError):
            return default
        return max(low, min(high, value))

    def _read_auto_stop_hours(self):
        try:
            value = float(self.var_auto_stop_hours.get())
        except (tk.TclError, ValueError, TypeError):
            return None
        low, high = AUTO_STOP_LIMITS
        return value if math.isfinite(value) and low <= value <= high else None

    def _auto_stop_seconds(self):
        if not self.var_auto_stop.get():
            return None
        hours = self._read_auto_stop_hours()
        if hours is None:
            hours = self.state.settings["auto_stop_hours"]
        return hours * 3600

    def translate(self, widget, key: str):
        def update():
            widget.configure(text=t(key))
        update()
        self._text_updaters.append(update)
        return widget

    def _add_tab(self, notebook, tab, key: str) -> None:
        notebook.add(tab, text=t(key))
        self._text_updaters.append(lambda: notebook.tab(tab, text=t(key)))

    def apply_texts(self) -> None:
        self.root.title(f"{t('app_name')} v{VERSION}")
        for update in self._text_updaters:
            update()
        self._render_top_labels()
        self._render_help()
        self.picker_hours.update_texts()
        self.picker_stream.update_texts()
        self._refresh_calcs()
        self._refresh_status()

    def _setup_fonts(self) -> None:
        families = set(tkfont.families(self.root))
        family = next((f for f in ("Segoe UI",) if f in families), None)
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
            try:
                font = tkfont.nametofont(name)
                if family:
                    font.configure(family=family, size=10)
            except tk.TclError:
                pass
        self.font_normal = tkfont.nametofont("TkDefaultFont")
        self.font_bold = self.font_normal.copy()
        self.font_bold.configure(weight="bold")
        self.font_small = self.font_normal.copy()
        self.font_small.configure(size=9)
        self.font_small_bold = self.font_normal.copy()
        self.font_small_bold.configure(size=9, weight="bold")
        self.font_status = self.font_normal.copy()
        self.font_status.configure(size=11, weight="bold")
        self.font_title = self.font_normal.copy()
        self.font_title.configure(size=15, weight="bold")

    def _setup_theme(self) -> None:
        c = COLORS
        root = self.root
        root.configure(background=c["root"])
        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=c["panel"], foreground=c["text"], fieldbackground=c["field"],
                        bordercolor=c["line"], lightcolor=c["panel"], darkcolor=c["panel"],
                        troughcolor=c["field"], focuscolor=c["accent"], selectbackground=c["accent"],
                        selectforeground="#FFFFFF", insertcolor=c["bright"], arrowcolor=c["muted"],
                        font=self.font_normal)

        style.configure("TFrame", background=c["panel"])
        style.configure("Root.TFrame", background=c["root"])
        style.configure("Card.TFrame", background=c["card"])
        style.configure("Field.TFrame", background=c["field"])
        style.configure("TLabel", background=c["panel"], foreground=c["text"])
        style.configure("Muted.TLabel", background=c["panel"], foreground=c["muted"])
        style.configure("Root.TLabel", background=c["root"], foreground=c["text"])
        style.configure("RootMuted.TLabel", background=c["root"], foreground=c["muted"], font=self.font_small)
        style.configure("Section.TLabel", background=c["root"], foreground=c["muted"], font=self.font_small_bold)
        style.configure("Title.TLabel", background=c["root"], foreground=c["bright"], font=self.font_title)
        style.configure("Pill.TLabel", background=c["accent"], foreground="#FFFFFF", font=self.font_small_bold,
                        padding=(8, 1))
        style.configure("Card.TLabel", background=c["card"], foreground=c["text"])
        style.configure("CardMuted.TLabel", background=c["card"], foreground=c["muted"])
        style.configure("Status.TLabel", background=c["card"], foreground=c["bright"], font=self.font_status)
        style.configure("TSeparator", background=c["line"])

        style.layout("TButton", [("Button.border", {"sticky": "nswe", "border": "1", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        for name, normal, hover, press in (("TButton", "button", "button_hover", "button_press"),
                                           ("Accent.TButton", "accent", "accent_hover", "accent_press"),
                                           ("Danger.TButton", "danger", "danger_hover", "danger_press")):
            colors = [("disabled", c["disabled"]), ("pressed", c[press]), ("active", c[hover])]
            style.configure(name, background=c[normal], foreground="#FFFFFF", bordercolor=c[normal],
                            lightcolor=c[normal], darkcolor=c[normal], relief="flat", padding=(16, 6),
                            anchor="center", font=self.font_bold)
            style.map(name, background=colors, bordercolor=colors, lightcolor=colors, darkcolor=colors,
                      foreground=[("disabled", c["disabled_text"])])
        style.configure("Small.TButton", padding=(12, 3), font=self.font_normal)

        indicator = "Checkbutton.indicator"
        try:
            size, gap = max(14, round(16 * self.ui_scale)), round(7 * self.ui_scale)
            images = {}
            for name, checked, hover in (("off", False, False), ("off_hover", False, True),
                                         ("on", True, False), ("on_hover", True, True)):
                png = make_checkbox_png(size, checked, hover, gap)
                images[name] = tk.PhotoImage(master=root, data=base64.b64encode(png).decode("ascii"))
            self._check_images = images
            style.element_create("Badge.Checkbutton.indicator", "image", images["off"],
                                 ("selected", "active", images["on_hover"]), ("selected", images["on"]),
                                 ("active", images["off_hover"]), sticky="")
            indicator = "Badge.Checkbutton.indicator"
        except Exception:
            write_log_file("[ERROR] " + traceback.format_exc())
        style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
            (indicator, {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])
        style.configure("TCheckbutton", background=c["panel"], foreground=c["text"], indicatorbackground=c["field"],
                        indicatorforeground="#FFFFFF", upperbordercolor=c["line"], lowerbordercolor=c["line"],
                        indicatormargin=(0, 0, 8, 0), padding=(0, 2))
        style.map("TCheckbutton", background=[("active", c["panel"])],
                  foreground=[("disabled", c["disabled_text"]), ("active", c["bright"])],
                  indicatorbackground=[("selected", c["accent"]), ("active", c["hover"])],
                  upperbordercolor=[("selected", c["accent"])], lowerbordercolor=[("selected", c["accent"])])

        for name in ("TEntry", "TSpinbox", "TCombobox"):
            style.configure(name, fieldbackground=c["field"], foreground=c["bright"], background=c["field"],
                            bordercolor=c["line"], lightcolor=c["field"], darkcolor=c["field"],
                            arrowcolor=c["muted"], insertcolor=c["bright"], padding=(6, 3))
            style.map(name, bordercolor=[("focus", c["accent"])], lightcolor=[("focus", c["field"])],
                      fieldbackground=[("disabled", c["disabled"]), ("readonly", c["field"])],
                      foreground=[("disabled", c["disabled_text"])], arrowcolor=[("active", c["bright"])],
                      background=[("pressed", c["hover"]), ("active", c["hover"])])
        style.map("TCombobox", selectbackground=[("readonly", c["field"])],
                  selectforeground=[("readonly", c["bright"])])
        for option, value in (("background", c["card"]), ("foreground", c["text"]),
                              ("selectBackground", c["accent"]), ("selectForeground", "#FFFFFF"),
                              ("font", self.font_normal), ("borderWidth", 0), ("relief", "flat")):
            root.option_add("*TCombobox*Listbox." + option, value)

        style.configure("TNotebook", background=c["root"], borderwidth=0, bordercolor=c["root"],
                        lightcolor=c["root"], darkcolor=c["root"], tabmargins=(0, 0, 0, 0))
        style.layout("TNotebook.Tab", [("Notebook.tab", {"sticky": "nswe", "children": [
            ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [
                ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
        style.configure("TNotebook.Tab", background=c["root"], foreground=c["muted"], padding=(18, 8),
                        bordercolor=c["root"], lightcolor=c["root"], darkcolor=c["root"], font=self.font_bold)
        tab_colors = [("selected", c["panel"]), ("active", c["card"])]
        style.map("TNotebook.Tab", background=tab_colors, bordercolor=tab_colors, lightcolor=tab_colors,
                  darkcolor=tab_colors, foreground=[("selected", c["bright"]), ("active", c["text"])],
                  padding=[("selected", (18, 8))], expand=[("selected", (0, 0, 0, 0))])

        style.configure("Horizontal.TProgressbar", troughcolor=c["field"], background=c["accent"],
                        bordercolor=c["field"], lightcolor=c["accent"], darkcolor=c["accent"], thickness=10)
        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        for name, trough in (("Vertical.TScrollbar", c["field"]), ("Card.Vertical.TScrollbar", c["card"])):
            style.configure(name, troughcolor=trough, background=c["button"], bordercolor=trough,
                            lightcolor=c["button"], darkcolor=c["button"], arrowsize=10, gripcount=0)
            thumb = [("pressed", c["button_hover"]), ("active", c["button_hover"])]
            style.map(name, background=thumb, lightcolor=thumb, darkcolor=thumb)

    @staticmethod
    def _text_colors(background: str) -> dict:
        c = COLORS
        return {"background": background, "foreground": c["text"], "selectbackground": c["accent"],
                "selectforeground": "#FFFFFF", "relief": "flat", "borderwidth": 0, "highlightthickness": 0}

    def _make_icons(self) -> None:
        self.icon_large = self.icon_small = None
        try:
            self.icon_large = tk.PhotoImage(master=self.root, data=base64.b64encode(make_icon_png(64)).decode("ascii"))
            self.icon_small = tk.PhotoImage(master=self.root, data=base64.b64encode(make_icon_png(32)).decode("ascii"))
            self.root.iconphoto(True, self.icon_large, self.icon_small)
        except Exception:
            write_log_file("[ERROR] " + traceback.format_exc())

    def _build_ui(self) -> None:
        root = self.root
        try:
            factor = max(1.0, float(root.tk.call("tk", "scaling")) / (96 / 72))
            width = min(int(880 * factor), root.winfo_screenwidth() - 40)
            height = min(int(820 * factor), root.winfo_screenheight() - 80)
        except (tk.TclError, ValueError, TypeError):
            factor, width, height = 1.0, 880, 820
        self.wrap = int(800 * factor)
        self.ui_scale = factor
        root.geometry(f"{width}x{height}")
        root.minsize(min(780, width), min(640, height))
        self._setup_fonts()
        self._setup_theme()
        self._make_icons()

        header = ttk.Frame(root, style="Root.TFrame", padding=(16, 12, 16, 2))
        header.pack(fill="x")
        if self.icon_small is not None:
            ttk.Label(header, image=self.icon_small, style="Root.TLabel").pack(side="left", padx=(0, 10))
        self.translate(ttk.Label(header, style="Title.TLabel"), "app_name").pack(side="left")
        ttk.Label(header, text="v" + VERSION, style="Pill.TLabel").pack(side="left", padx=(10, 0))

        card = ttk.Frame(root, style="Card.TFrame", padding=(16, 12))
        card.pack(fill="x", padx=12, pady=(10, 0))
        card.columnconfigure(0, weight=1)
        self.lbl_status = ttk.Label(card, style="Status.TLabel")
        self.lbl_status.grid(row=0, column=0, sticky="w")
        self.lbl_total = ttk.Label(card, text="", style="CardMuted.TLabel")
        self.lbl_total.grid(row=1, column=0, sticky="w", pady=(2, 0))
        self.btn_stop_all = self.translate(ttk.Button(card, command=self.stop_all, style="Danger.TButton"),
                                           "stop_all")
        self.btn_stop_all.grid(row=0, column=1, rowspan=2, sticky="e")
        ttk.Separator(card).grid(row=2, column=0, columnspan=2, sticky="ew", pady=10)
        chips = ttk.Frame(card, style="Card.TFrame")
        chips.grid(row=3, column=0, columnspan=2, sticky="ew")
        chips.columnconfigure(3, weight=1)
        self.lbl_discord = ttk.Label(chips, style="Card.TLabel")
        self.lbl_discord.grid(row=0, column=0, sticky="w")
        self.btn_discord = self.translate(ttk.Button(chips, command=self.open_discord, style="Small.TButton"),
                                          "open_discord")
        self.btn_discord.grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.lbl_runner = ttk.Label(chips, style="Card.TLabel")
        self.lbl_runner.grid(row=0, column=2, sticky="w", padx=(28, 0))
        self.lbl_library = ttk.Label(chips, style="CardMuted.TLabel")
        self.lbl_library.grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.btn_reload = self.translate(ttk.Button(chips, command=self.reload_library, state="disabled",
                                                    style="Small.TButton"), "reload_list")
        self.btn_reload.grid(row=1, column=3, sticky="e", pady=(6, 0))

        log_box = ttk.Frame(root, style="Root.TFrame", padding=(12, 0, 12, 12))
        log_box.pack(side="bottom", fill="x")
        self.translate(ttk.Label(log_box, style="Section.TLabel"), "log_title").pack(anchor="w", pady=(0, 4))
        log_card = ttk.Frame(log_box, style="Card.TFrame")
        log_card.pack(fill="x")
        self.txt_log = tk.Text(log_card, height=5, wrap="word", state="disabled", font=self.font_small,
                               padx=12, pady=8, **self._text_colors(COLORS["card"]))
        scroll = ttk.Scrollbar(log_card, orient="vertical", command=self.txt_log.yview,
                               style="Card.Vertical.TScrollbar")
        self.txt_log.configure(yscrollcommand=scroll.set)
        self.txt_log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y", pady=4)

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=12, pady=(12, 12))
        self.notebook = notebook
        self._build_hours_tab(notebook)
        self._build_variety_tab(notebook)
        self._build_stream_tab(notebook)
        self._build_help_tab(notebook)

    def _build_hours_tab(self, notebook) -> None:
        outer = ScrollableTab(notebook)
        tab = outer.body
        self.tab_hours = outer
        self._add_tab(notebook, outer, "tab_hours")
        self.translate(ttk.Label(tab, justify="left", wraplength=self.wrap, style="Muted.TLabel"),
                       "hours_intro").pack(anchor="w")

        self.lbl_hours_info = ttk.Label(tab, text="", wraplength=self.wrap, justify="left", style="Muted.TLabel")
        self.lbl_hours_info.pack(side="bottom", anchor="w", pady=(8, 0))

        row = ttk.Frame(tab)
        row.pack(side="bottom", fill="x", pady=(14, 0))
        self.btn_hours = ttk.Button(row, command=self.toggle_hours, style="Accent.TButton")
        self.btn_hours.pack(side="left")
        self.btn_swap = self.translate(ttk.Button(row, command=self.swap_hours_game, state="disabled"), "swap_game")
        self.btn_swap.pack(side="left", padx=(8, 0))

        row = ttk.Frame(tab)
        row.pack(side="bottom", fill="x", pady=(8, 0))
        self.translate(ttk.Checkbutton(row, variable=self.var_boot, command=self.toggle_boot),
                       "boot_start").pack(side="left")
        self.translate(ttk.Checkbutton(row, variable=self.var_auto_start, command=self._save_settings),
                       "auto_start").pack(side="left", padx=(24, 0))

        row = ttk.Frame(tab)
        row.pack(side="bottom", fill="x", pady=(8, 0))
        self.translate(ttk.Checkbutton(row, variable=self.var_auto_stop, command=self._apply_auto_stop),
                       "auto_stop_label").pack(side="left")
        low, high = AUTO_STOP_LIMITS
        spin = ttk.Spinbox(row, from_=low, to=high, increment=0.5, width=7, textvariable=self.var_auto_stop_hours)
        spin.pack(side="left", padx=(6, 0))
        spin.bind("<FocusOut>", self._tidy_auto_stop_text)
        self.translate(ttk.Label(row), "auto_stop_unit").pack(side="left", padx=(6, 0))

        row = ttk.Frame(tab)
        row.pack(side="bottom", fill="x", pady=(8, 0))
        self.translate(ttk.Label(row), "hours_current_label").pack(side="left")
        ttk.Spinbox(row, from_=0, to=1000000, width=8, textvariable=self.var_hours_current).pack(side="left",
                                                                                               padx=(6, 0))
        self.lbl_hours_calc = ttk.Label(row, text="", style="Muted.TLabel")
        self.lbl_hours_calc.pack(side="left", padx=(10, 0))

        row = ttk.Frame(tab)
        row.pack(side="bottom", fill="x", pady=(10, 0))
        self.translate(ttk.Label(row), "parallel_label").pack(side="left")
        ttk.Spinbox(row, from_=1, to=MAX_PARALLEL, width=4, textvariable=self.var_hours_parallel).pack(side="left",
                                                                                                     padx=(6, 0))
        self.translate(ttk.Label(row), "games_unit").pack(side="left", padx=(6, 24))
        self.translate(ttk.Checkbutton(row, variable=self.var_minimized), "minimize_windows").pack(side="left")

        self.picker_hours = GamePicker(tab, self, height=6, mode_key="hours_pick")
        self.picker_hours.pack(fill="both", expand=True, pady=(12, 0))

    def _build_variety_tab(self, notebook) -> None:
        outer = ScrollableTab(notebook)
        tab = outer.body
        self._add_tab(notebook, outer, "tab_variety")
        self.translate(ttk.Label(tab, justify="left", wraplength=self.wrap, style="Muted.TLabel"),
                       "variety_intro").pack(anchor="w")

        # LOCAL PATCH: the Start/Stop button row used to sit below the settings, where it could be clipped
        # on small or high-scaling screens. It now sits right under the intro text so it is always visible.
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(12, 0))
        self.btn_variety = ttk.Button(row, command=self.toggle_variety, style="Accent.TButton")
        self.btn_variety.pack(side="left")
        self.translate(ttk.Button(row, command=self.clear_played), "clear_played").pack(side="left", padx=(8, 0))

        grid = ttk.Frame(tab)
        grid.pack(fill="x", pady=(12, 0))
        fields = [
            ("games_current_label", self.var_games_current, 0, 100000),
            ("games_target_label", self.var_games_target, 1, 100000),
            ("games_buffer_label", self.var_games_buffer, 0, 100),
            ("minutes_label", self.var_minutes, 1, 240),
            ("variety_parallel_label", self.var_variety_parallel, 1, MAX_PARALLEL),
        ]
        for index, (key, var, low, high) in enumerate(fields):
            self.translate(ttk.Label(grid), key).grid(row=index, column=0, sticky="w", pady=3)
            ttk.Spinbox(grid, from_=low, to=high, width=8, textvariable=var).grid(row=index, column=1, sticky="w",
                                                                                  padx=(10, 0), pady=3)

        self.lbl_variety_plan = ttk.Label(tab, text="", wraplength=self.wrap, justify="left")
        self.lbl_variety_plan.pack(anchor="w", pady=(10, 0))
        self.translate(ttk.Checkbutton(tab, variable=self.var_then_hours), "then_hours").pack(anchor="w", pady=(8, 0))

        self.progress = ttk.Progressbar(tab, mode="determinate", maximum=1)
        self.progress.pack(fill="x", pady=(14, 0))
        self.lbl_variety_info = ttk.Label(tab, text="", wraplength=self.wrap, justify="left")
        self.lbl_variety_info.pack(anchor="w", pady=(8, 0))
        self.lbl_played = ttk.Label(tab, text="", style="Muted.TLabel")
        self.lbl_played.pack(anchor="w", pady=(4, 0))

    def _build_stream_tab(self, notebook) -> None:
        outer = ScrollableTab(notebook)
        tab = outer.body
        self._add_tab(notebook, outer, "tab_stream")
        self.translate(ttk.Label(tab, justify="left", wraplength=self.wrap, style="Muted.TLabel"),
                       "stream_intro").pack(anchor="w")

        self.lbl_stream_info = ttk.Label(tab, text="", style="Muted.TLabel")
        self.lbl_stream_info.pack(side="bottom", anchor="w", pady=(8, 0))

        row = ttk.Frame(tab)
        row.pack(side="bottom", fill="x", pady=(14, 0))
        self.btn_stream_open = self.translate(ttk.Button(row, command=self.open_stream, style="Accent.TButton"),
                                              "open_stream")
        self.btn_stream_open.pack(side="left")
        self.btn_stream_close = self.translate(ttk.Button(row, command=self.close_stream, state="disabled"),
                                               "close_stream")
        self.btn_stream_close.pack(side="left", padx=(8, 0))

        row = ttk.Frame(tab)
        row.pack(side="bottom", fill="x", pady=(10, 0))
        self.translate(ttk.Label(row), "stream_current_label").pack(side="left")
        ttk.Spinbox(row, from_=0, to=1000000, width=8, textvariable=self.var_stream_current).pack(side="left",
                                                                                                padx=(6, 0))
        self.lbl_stream_calc = ttk.Label(row, text="", style="Muted.TLabel")
        self.lbl_stream_calc.pack(side="left", padx=(10, 0))

        self.picker_stream = GamePicker(tab, self, height=6, mode_key="stream_pick")
        self.picker_stream.pack(fill="both", expand=True, pady=(12, 0))

    def _build_help_tab(self, notebook) -> None:
        tab = ttk.Frame(notebook, padding=(16, 14))
        self._add_tab(notebook, tab, "tab_help")
        row = ttk.Frame(tab)
        row.pack(side="bottom", fill="x", pady=(12, 0))
        self.btn_check = self.translate(ttk.Button(row, command=self.run_self_check, style="Accent.TButton"),
                                        "check_fix")
        self.btn_check.pack(side="left", padx=(0, 8))
        self.translate(ttk.Button(row, command=self.open_data_dir), "open_folder").pack(side="left")
        self.translate(ttk.Button(row, command=self.clear_bad), "clear_bad").pack(side="left", padx=(8, 0))
        self.translate(ttk.Button(row, command=self.delete_fake_files), "delete_files").pack(side="left", padx=(8, 0))

        box = ttk.Frame(tab, style="Field.TFrame")
        box.pack(fill="both", expand=True)
        self.txt_help = tk.Text(box, wrap="word", font=self.font_normal, height=12, state="disabled",
                                padx=14, pady=10, spacing1=1, spacing3=1, **self._text_colors(COLORS["field"]))
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.txt_help.yview)
        self.txt_help.configure(yscrollcommand=scroll.set)
        self.txt_help.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def _render_help(self) -> None:
        text = t("help_text", data_dir=DATA_DIR, days=NEW_GAME_DAYS)
        self.txt_help.configure(state="normal")
        self.txt_help.delete("1.0", "end")
        self.txt_help.insert("1.0", text)
        self.txt_help.tag_configure("heading", font=self.font_bold, foreground=COLORS["bright"], spacing1=4)
        for number, line in enumerate(text.splitlines(), start=1):      # all-caps headings are bold
            line = line.strip()
            if line and line.isupper():
                self.txt_help.tag_add("heading", f"{number}.0", f"{number}.end")
        self.txt_help.configure(state="disabled")

    def _render_top_labels(self) -> None:
        if self.discord_running is True:
            text, color = t("discord_running"), GREEN
        elif self.discord_running is False:
            text, color = t("discord_not_running"), RED
        elif self.discord_checked:
            text, color = t("discord_unknown"), GRAY
        else:
            text, color = t("discord_checking"), ""
        self.lbl_discord.configure(text=text, foreground=color)
        self.btn_discord.configure(state="disabled" if self.discord_running is True else "normal")

        if self.runner is not None:
            text, color = t("runner_ready"), GREEN
        elif self.runner_error:
            text, color = t("runner_failed_short"), RED
        else:
            text, color = t("runner_preparing"), ""
        self.lbl_runner.configure(text=text, foreground=color)

        if self.library is not None:
            text, color = t("library_loaded", total=self.library.total_apps, usable=len(self.library.games)), ""
        elif self.library_error:
            text, color = t("library_failed_short"), RED
        else:
            text, color = t("library_loading"), ""
        self.lbl_library.configure(text=text, foreground=color)

    def log(self, message: str) -> None:
        if threading.current_thread() is not threading.main_thread():
            self.events.put(("log", message))
            return
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        write_log_file(line)
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", line + "\n")
        lines = int(self.txt_log.index("end-1c").split(".")[0])
        if lines > 500:
            self.txt_log.delete("1.0", f"{lines - 500}.0")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _report_error(self, exc_type, exc_value, exc_tb) -> None:
        details = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        write_log_file("[ERROR] " + details)
        try:
            self.log(t("error_occurred", error=exc_value))
        except Exception:
            pass
        messagebox.showerror(t("app_name"), t("error_dialog", error=exc_value, path=LOG_FILE))

    def _setup_worker(self, force_download: bool = False, build: bool = True, quiet: bool = False) -> None:
        post = self.events.put
        if build:
            try:
                post(("runner_ok", build_runner(log=lambda m: post(("log", m)))))
            except Exception as exc:
                post(("runner_error", (str(exc), isinstance(exc, CscMissingError))))
        try:
            self._load_library_job(force_download, post)
        except Exception as exc:
            post(("library_error", (str(exc), quiet)))

    @staticmethod
    def _load_library_job(force_download: bool, post):
        library = load_library(force_download, log=lambda m: post(("log", m)))
        post(("library_ok", library))
        try:
            new_games = find_new_games(library)
        except Exception:
            write_log_file("[ERROR] " + traceback.format_exc())
            new_games = []
        if new_games:
            post(("new_games", new_games))
        return library

    def _start_library_load(self, force_download: bool, quiet: bool = False) -> None:
        self._library_loading = True
        self._library_loaded_at = time.time()
        self.btn_reload.configure(state="disabled")
        threading.Thread(target=self._setup_worker, daemon=True,
                         kwargs={"force_download": force_download, "build": False, "quiet": quiet}).start()

    def _auto_refresh_library(self) -> None:
        try:
            before = len(self.state.new_games)
            self.state.prune_new_games()
            if len(self.state.new_games) != before and self.library is not None:
                for picker in (self.picker_hours, self.picker_stream):
                    if picker.mode() == "new" and not self.state.new_games:
                        picker.set_mode("all", clear_search=False)
                    else:
                        picker.refresh_keep()
            try:
                age = time.time() - CACHE_FILE.stat().st_mtime
            except OSError:
                age = float("inf")
            since_try = time.time() - self._library_loaded_at
            retry = 3600 if self.library is None else LIST_RETRY_SECONDS
            if age >= LIST_MAX_AGE and since_try >= retry and not self._library_loading:
                self.log(t("list_auto_refresh"))
                self._start_library_load(force_download=False, quiet=True)
        finally:
            self.root.after(LIST_CHECK_MS, self._auto_refresh_library)

    def _discord_worker(self) -> None:
        while True:
            self.events.put(("discord", is_discord_running()))
            time.sleep(15)

    def _poll_events(self) -> None:
        try:
            while True:
                try:
                    kind, payload = self.events.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle_event(kind, payload)
                except Exception as exc:
                    write_log_file("[ERROR] " + traceback.format_exc())
                    self.log(t("event_error", error=exc))
        finally:
            self.root.after(200, self._poll_events)

    def _handle_event(self, kind: str, payload) -> None:
        if kind == "log":
            self.log(payload)
        elif kind == "runner_ok":
            self.runner = payload
            self.idler.runner = payload
            self.runner_error = None
            self._render_top_labels()
            self._maybe_autostart()
        elif kind == "runner_error":
            message, csc_missing = payload
            self.runner_error = message
            self._render_top_labels()
            self.log(t("runner_failed_log", error=message))
            messagebox.showerror(t("app_name"), t("runner_failed", error=message))
            if csc_missing and messagebox.askyesno(t("app_name"), t("ask_open_dotnet")):
                webbrowser.open(DOTNET_DOWNLOAD_URL)
        elif kind == "library_ok":
            first = self.library is None
            self.library = payload
            self.library_error = None
            self.idler.library = payload
            self._library_loading = False
            self.btn_reload.configure(state="normal")
            self._render_top_labels()
            if first:
                self.picker_hours.refresh()
                self.picker_stream.refresh()
                saved = payload.by_id.get(self.state.settings.get("hours_game_id", ""))
                if saved is not None:
                    self.picker_hours.select_game(saved)
            else:
                self.picker_hours.refresh_keep()
                self.picker_stream.refresh_keep()
            self.log(t("library_ready_log", count=len(payload.games)))
            self._maybe_autostart()
        elif kind == "library_error":
            message, quiet = payload
            self._library_loading = False
            self.btn_reload.configure(state="normal")
            self.library_error = message
            self._render_top_labels()
            self.log(t("library_failed_log", error=message))
            if not quiet:
                messagebox.showerror(t("app_name"), message)
        elif kind == "new_games":
            self._on_new_games(payload)
        elif kind == "discord":
            self.discord_running = payload
            self.discord_checked = True
            self.idler.discord_running = payload is not False
            self._render_top_labels()
        elif kind == "selfcheck_done":
            self._show_self_check(*payload)

    def _maybe_autostart(self) -> None:
        if self._auto_started or self.runner is None or self.library is None:
            return
        self._auto_started = True
        if self.var_auto_start.get() and self.idler.mode is None:
            self.log(t("auto_starting"))
            if self.discord_running is False and find_discord() is not None:
                self.open_discord()
            self.start_hours(confirm=False)

    def reload_library(self) -> None:
        self._start_library_load(force_download=True)

    def _on_new_games(self, games) -> None:
        games = [game for game in games if game.id not in self.state.new_games]
        if not games:
            return
        self.state.add_new_games(games)
        self.state.save()
        self.picker_hours.refresh_keep()
        self.picker_stream.refresh_keep()
        names = [game.name for game in games]
        short = t("sep").join(names[:10]) + (t("and_more", count=len(names) - 10) if len(names) > 10 else "")
        self.log(t("new_games_log", count=len(names), names=short))
        self.root.after(0, self._ask_show_new_games, names)

    def _ask_show_new_games(self, names) -> None:
        if self._new_games_dialog_open:
            return
        listed = "\n".join("• " + name for name in names[:15])
        if len(names) > 15:
            listed += "\n" + t("and_more", count=len(names) - 15)
        self._new_games_dialog_open = True
        try:
            show = messagebox.askyesno(t("app_name"), t("new_games_dialog", count=len(names), names=listed,
                                                        days=NEW_GAME_DAYS))
        finally:
            self._new_games_dialog_open = False
        if show:
            self.show_new_games()

    def show_new_games(self) -> None:
        self.notebook.select(self.tab_hours)
        self.picker_hours.set_mode("new")

    def _tick(self) -> None:
        try:
            self.idler.tick()
            if self.stream_game is not None and self.stream_game.exit_code() is not None:
                self.stream_game.stop()
                self.stream_game = None
                self.log(t("stream_window_closed"))
            if self.library is not None and len(self.state.opened_ids) != self._opened_seen:
                self._opened_seen = len(self.state.opened_ids)
                self.picker_hours.refresh_keep()
                self.picker_stream.refresh_keep()
            self._refresh_status()
        except Exception as exc:
            write_log_file("[ERROR] " + traceback.format_exc())
            self.log(t("internal_error", error=exc))
        finally:
            self.root.after(1000, self._tick)

    def _refresh_calcs(self) -> None:
        hours = self._int(self.var_hours_current, 0, 0, 10 ** 6)
        tier = next_tier(hours, HOURS_TIERS)
        if tier:
            left = tier[1] - hours
            self.lbl_hours_calc.configure(text=t("hours_calc", tier=tier[0], need=tier[1], left=left,
                                                 days=left / 24))
        else:
            self.lbl_hours_calc.configure(text=t("hours_max"))

        current = self._int(self.var_games_current, 0, 0, 10 ** 6)
        target = self._int(self.var_games_target, 100, 1, 10 ** 6)
        buffer = self._int(self.var_games_buffer, 0, 0, 1000)
        minutes = self._int(self.var_minutes, 15, 1, 240)
        parallel = self._int(self.var_variety_parallel, 1, 1, MAX_PARALLEL)
        need = max(0, target - current)
        upcoming = [t("tier_games", tier=name, count=count) for name, count in GAMES_TIERS if count > current][:2]
        upcoming_text = t("sep").join(upcoming) if upcoming else t("games_max")
        if need:
            total = need + buffer
            seconds = math.ceil(total / parallel) * minutes * 60
            plan = t("variety_plan", total=total, need=need, buffer=buffer,
                     duration=fmt_hours_minutes(seconds), tiers=upcoming_text)
        else:
            plan = t("variety_plan_done", tiers=upcoming_text)
        self.lbl_variety_plan.configure(text=plan)

        streamed = self._int(self.var_stream_current, 0, 0, 10 ** 6)
        tier = next_tier(streamed, STREAM_TIERS)
        if tier:
            self.lbl_stream_calc.configure(text=t("stream_calc", tier=tier[0], need=tier[1], left=tier[1] - streamed))
        else:
            self.lbl_stream_calc.configure(text=t("stream_max"))

    def _refresh_status(self) -> None:
        idler = self.idler
        session = fmt_duration(idler.session_seconds)
        if idler.mode == "hours":
            text = t("status_hours", count=len(idler.slots), time=session)
            if idler.stop_after is not None:
                text += t("status_auto_stop", time=fmt_hours_minutes(idler.stop_after - idler.session_seconds))
        elif idler.mode == "variety":
            text = t("status_variety", done=idler.variety_done, total=idler.variety_total, time=session)
        else:
            text = t("status_idle")
        if idler.mode is not None and not idler.discord_running:
            text += t("status_paused")
        if self.stream_game is not None:
            text += t("status_streaming")
        self.lbl_status.configure(text=text)
        self.lbl_total.configure(text=t("total_idle", hours=self.state.total_seconds / 3600))
        busy = idler.mode is not None or self.stream_game is not None
        self.btn_stop_all.configure(state="normal" if busy else "disabled",
                                    style="Danger.TButton" if busy else "TButton")

        if idler.mode == "hours":
            names = t("sep").join(fake.game.name for fake in idler.slots)
            self.lbl_hours_info.configure(text=t("running_list", names=names))
            self.btn_hours.configure(text=t("stop_hours"), style="Danger.TButton")
            self.btn_swap.configure(state="normal")
        else:
            stopped = t("auto_stopped", time=fmt_hours_minutes(idler.auto_stopped)) if idler.auto_stopped else ""
            self.lbl_hours_info.configure(text=stopped)
            self.btn_hours.configure(text=t("start_hours"), style="Accent.TButton")
            self.btn_swap.configure(state="disabled")

        if idler.mode == "variety":
            parts = [t("variety_part", name=fake.game.name,
                       time=fmt_duration(idler.variety_seconds - fake.play_seconds)) for fake in idler.slots]
            self.progress.configure(maximum=max(1, idler.variety_total),
                                    value=idler.variety_done + idler.variety_skipped)
            self.lbl_variety_info.configure(text=t(
                "variety_info", parts=t("sep").join(parts) or "—", done=idler.variety_done,
                skipped=idler.variety_skipped, queued=len(idler.queue),
                eta=fmt_hours_minutes(idler.variety_eta_seconds())))
            self.btn_variety.configure(text=t("stop_variety"), style="Danger.TButton")
        else:
            if idler.last_result is not None:
                done, skipped = idler.last_result
                self.lbl_variety_info.configure(text=t("last_summary", done=done, skipped=skipped))
            else:
                self.lbl_variety_info.configure(text="")
            self.btn_variety.configure(text=t("start_variety"), style="Accent.TButton")
        self.lbl_played.configure(text=t("played_count", count=len(self.state.opened_ids)))

        if self.stream_game is not None:
            self.btn_stream_open.configure(state="disabled")
            self.btn_stream_close.configure(state="normal")
            self.lbl_stream_info.configure(text=t("stream_open_info", name=self.stream_game.game.name))
        else:
            self.btn_stream_open.configure(state="normal")
            self.btn_stream_close.configure(state="disabled")
            self.lbl_stream_info.configure(text=t("stream_closed_info"))

    def _check_ready(self) -> bool:
        if self.runner is None:
            if self.runner_error:
                messagebox.showerror(t("app_name"), t("runner_failed", error=self.runner_error))
            else:
                messagebox.showinfo(t("app_name"), t("runner_not_ready"))
            return False
        if self.library is None:
            messagebox.showinfo(t("app_name"), t("library_not_ready"))
            return False
        return True

    def _confirm_discord(self) -> bool:
        if self.discord_running is not False:
            return True
        if find_discord() is None:
            return messagebox.askyesno(t("app_name"), t("confirm_no_discord"))
        answer = messagebox.askyesnocancel(t("app_name"), t("ask_launch_discord"))
        if answer is None:
            return False
        if answer:
            self.open_discord()
        return True

    def open_discord(self) -> None:
        try:
            launched = launch_discord()
        except OSError as exc:
            messagebox.showerror(t("app_name"), t("discord_launch_failed", error=exc))
            return
        if launched:
            self.log(t("discord_launching"))
            threading.Thread(target=self._wait_for_discord, daemon=True).start()
        elif messagebox.askyesno(t("app_name"), t("discord_not_installed")):
            webbrowser.open(DISCORD_DOWNLOAD_URL)

    def _wait_for_discord(self) -> None:
        for _ in range(6):
            time.sleep(5)
            running = is_discord_running()
            self.events.put(("discord", running))
            if running:
                return

    def run_self_check(self) -> None:
        if self._checking:
            return
        self._checking = True
        self.btn_check.configure(state="disabled")
        self.log(t("checking"))
        threading.Thread(target=self._self_check_worker, args=(self.library,), daemon=True).start()

    def _self_check_worker(self, library) -> None:
        post = self.events.put
        results = []
        actions = []
        detail = t("chk_app_exe") if IS_FROZEN else t("chk_app_py", version=platform.python_version())
        results.append(("✓", t("chk_app", detail=detail)))

        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            probe = DATA_DIR / "write_test.tmp"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            results.append(("✓", t("chk_folder_ok")))
        except OSError as exc:
            results.append(("✗", t("chk_folder_fail", error=exc)))

        missing = not (RUNNER_DIR / "BadgeIdlerRunner.exe").is_file()
        try:
            runner = build_runner(log=lambda m: post(("log", m)))
            post(("runner_ok", runner))
            results.append(("✓", t("chk_runner_fixed") if missing else t("chk_runner_ok")))
            error = self_test_launch(runner)
            results.append(("✓", t("chk_launch_ok")) if error is None else ("✗", t("chk_launch_fail", error=error)))
        except Exception as exc:
            results.append(("✗", t("chk_runner_fail", error=exc)))
            if isinstance(exc, CscMissingError):
                actions.append("dotnet")

        if library is None:
            try:
                library = self._load_library_job(True, post)
                results.append(("✓", t("chk_list_fixed", count=len(library.games))))
            except Exception as exc:
                results.append(("✗", t("chk_list_fail", error=exc)))
        else:
            results.append(("✓", t("chk_list_ok", count=len(library.games))))

        running = is_discord_running()                         # 4) Discord
        post(("discord", running))
        if running is True:
            results.append(("✓", t("chk_discord_running")))
        elif find_discord() is None:
            results.append(("✗", t("chk_discord_missing")))
            actions.append("discord_download")
        elif running is False:
            results.append(("!", t("chk_discord_closed")))
            actions.append("discord_launch")
        else:
            results.append(("!", t("chk_discord_unknown")))
        post(("selfcheck_done", (results, actions)))

    def _show_self_check(self, results, actions) -> None:
        self._checking = False
        self.btn_check.configure(state="normal")
        lines = [f"{mark} {text}" for mark, text in results]
        for line in lines:
            self.log(line)
        if all(mark == "✓" for mark, _ in results):
            lines += ["", t("check_all_ok")]
        messagebox.showinfo(t("check_title"), "\n".join(lines))
        if "dotnet" in actions and messagebox.askyesno(t("app_name"), t("ask_open_dotnet")):
            webbrowser.open(DOTNET_DOWNLOAD_URL)
        if "discord_launch" in actions and messagebox.askyesno(t("app_name"), t("ask_open_discord_now")):
            self.open_discord()
        if "discord_download" in actions and messagebox.askyesno(t("app_name"), t("discord_not_installed")):
            webbrowser.open(DISCORD_DOWNLOAD_URL)

    def toggle_hours(self) -> None:
        if self.idler.mode == "hours":
            self.idler.stop()
        else:
            self.start_hours()
        self._refresh_status()

    def start_hours(self, confirm: bool = True) -> None:
        if not self._check_ready():
            return
        if confirm:
            if self.idler.mode == "variety" and not messagebox.askyesno(t("app_name"), t("confirm_stop_variety")):
                return
            if not self._confirm_discord():
                return
        game = self.picker_hours.selected()
        parallel = self._int(self.var_hours_parallel, 1, 1, MAX_PARALLEL)
        if self.idler.start_hours(game, parallel, self.var_minimized.get(), self.picker_hours.mode(),
                                  self._auto_stop_seconds()):
            self._save_settings()
        self._refresh_status()

    def _apply_auto_stop(self, *args) -> None:
        if self._auto_stop_job is not None:
            self.root.after_cancel(self._auto_stop_job)
        self._auto_stop_job = self.root.after(800, self._apply_auto_stop_now)

    def _apply_auto_stop_now(self) -> None:
        self._auto_stop_job = None
        self._save_settings()
        seconds = self._auto_stop_seconds()
        if self.idler.mode == "hours":
            self.idler.set_stop_after(seconds)
        elif self.idler.mode == "variety" and self.idler.then_hours is not None:
            self.idler.then_hours["stop_after"] = seconds
        self._refresh_status()

    def _tidy_auto_stop_text(self, event=None) -> None:
        if self._read_auto_stop_hours() is None:
            self.var_auto_stop_hours.set(self.state.settings["auto_stop_hours"])

    def swap_hours_game(self) -> None:
        if self.idler.mode != "hours":
            messagebox.showinfo(t("app_name"), t("start_hours_first"))
            return
        fake = self.idler.replace_main()
        if fake is not None:
            self.picker_hours.select_game(fake.game)
            self._save_settings()
        self._refresh_status()

    def toggle_variety(self) -> None:
        if self.idler.mode == "variety":
            self.idler.stop()
        else:
            self.start_variety()
        self._refresh_status()

    def start_variety(self) -> None:
        if not self._check_ready():
            return
        current = self._int(self.var_games_current, 0, 0, 10 ** 6)
        target = self._int(self.var_games_target, 100, 1, 10 ** 6)
        buffer = self._int(self.var_games_buffer, 0, 0, 1000)
        minutes = self._int(self.var_minutes, 15, 1, 240)
        parallel = self._int(self.var_variety_parallel, 1, 1, MAX_PARALLEL)
        need = max(0, target - current)
        if need == 0:
            messagebox.showinfo(t("app_name"), t("target_reached"))
            return
        if self.idler.mode == "hours" and not messagebox.askyesno(t("app_name"), t("confirm_stop_hours")):
            return
        if not self._confirm_discord():
            return
        then = None
        if self.var_then_hours.get():
            then = {"game": self.picker_hours.selected(),
                    "parallel": self._int(self.var_hours_parallel, 1, 1, MAX_PARALLEL),
                    "minimized": self.var_minimized.get(),
                    "pick_mode": self.picker_hours.mode(),
                    "stop_after": self._auto_stop_seconds()}
        if self.idler.start_variety(need + buffer, minutes, parallel, self.var_minimized.get(), then):
            self._save_settings()
        self._refresh_status()

    def clear_played(self) -> None:
        count = len(self.state.opened_ids | self.state.played_ids)
        if count == 0:
            messagebox.showinfo(t("app_name"), t("no_played"))
            return
        if messagebox.askyesno(t("app_name"), t("confirm_clear_played", count=count)):
            self.state.played_ids.clear()
            self.state.opened_ids.clear()
            self.state.save()
            self.log(t("cleared_played"))
            self._refresh_status()

    def clear_bad(self) -> None:
        count = len(self.state.bad_ids)
        if count == 0:
            messagebox.showinfo(t("app_name"), t("bad_empty"))
            return
        if messagebox.askyesno(t("app_name"), t("confirm_clear_bad", count=count)):
            self.state.bad_ids.clear()
            self.state.save()
            self.log(t("cleared_bad"))

    def open_stream(self) -> None:
        if not self._check_ready():
            return
        if self.stream_game is not None:
            messagebox.showinfo(t("app_name"), t("stream_already_open"))
            return
        game = self.picker_stream.selected()
        if game is None:
            picks = self.idler.pick_games(1, self.picker_stream.mode())
            if not picks:
                messagebox.showinfo(t("app_name"), t("no_match"))
                return
            game = picks[0]
            self.picker_stream.select_game(game)
        fake = FakeGame(game, self.runner, stream=True)
        try:
            fake.start()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            messagebox.showerror(t("app_name"), t("stream_open_failed", error=explain_launch_error(exc)))
            return
        self.stream_game = fake
        self.state.opened_ids.add(game.id)
        self.log(t("stream_opened", name=game.name))
        self._refresh_status()

    def close_stream(self) -> None:
        if self.stream_game is not None:
            self.stream_game.stop()
            self.stream_game = None
            self.log(t("stream_closed_log"))
        self._refresh_status()

    def stop_all(self) -> None:
        self.idler.stop()
        self.close_stream()

    def toggle_boot(self) -> None:
        want = self.var_boot.get()
        try:
            set_autostart(want)
            self.log(t("boot_on") if want else t("boot_off"))
        except Exception as exc:
            self.var_boot.set(not want)
            messagebox.showerror(t("app_name"), t("setting_failed", error=exc))
            return
        if want and not self.var_auto_start.get() and messagebox.askyesno(t("app_name"), t("suggest_auto_start")):
            self.var_auto_start.set(True)
            self._save_settings()

    def open_data_dir(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(DATA_DIR))

    def delete_fake_files(self) -> None:
        if self.idler.mode is not None or self.stream_game is not None:
            messagebox.showinfo(t("app_name"), t("stop_first"))
            return
        if messagebox.askyesno(t("app_name"), t("confirm_delete_files")):
            shutil.rmtree(GAMES_DIR, ignore_errors=True)
            self.log(t("deleted_files"))

    def _save_settings(self) -> None:
        s = self.state.settings
        s["hours_current"] = self._int(self.var_hours_current, s["hours_current"], 0, 10 ** 6)
        s["hours_parallel"] = self._int(self.var_hours_parallel, s["hours_parallel"], 1, MAX_PARALLEL)
        s["games_current"] = self._int(self.var_games_current, s["games_current"], 0, 10 ** 6)
        s["games_target"] = self._int(self.var_games_target, s["games_target"], 1, 10 ** 6)
        s["games_buffer"] = self._int(self.var_games_buffer, s["games_buffer"], 0, 1000)
        s["minutes_per_game"] = self._int(self.var_minutes, s["minutes_per_game"], 1, 240)
        s["variety_parallel"] = self._int(self.var_variety_parallel, s["variety_parallel"], 1, MAX_PARALLEL)
        s["stream_current"] = self._int(self.var_stream_current, s["stream_current"], 0, 10 ** 6)
        s["then_hours"] = bool(self.var_then_hours.get())
        s["minimized"] = bool(self.var_minimized.get())
        s["auto_start"] = bool(self.var_auto_start.get())
        s["auto_stop"] = bool(self.var_auto_stop.get())
        hours = self._read_auto_stop_hours()
        if hours is not None:
            s["auto_stop_hours"] = hours
        if self.idler.mode == "hours" and self.idler.slots:
            s["hours_game_id"] = self.idler.slots[0].game.id
        else:
            game = self.picker_hours.selected()
            if game is not None:
                s["hours_game_id"] = game.id
        self.state.save()

    def on_close(self) -> None:
        busy = self.idler.mode is not None or self.stream_game is not None
        if busy and not messagebox.askyesno(t("app_name"), t("confirm_close")):
            return
        self._save_settings()
        self.idler.stop(quiet=True)
        if self.stream_game is not None:
            self.stream_game.stop()
            self.stream_game = None
        self.root.destroy()


# ============================================================================
# ============================================================================

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if tk is None:
        show_native_error(t("app_name"), t("need_tkinter"))
        return 1
    if os.name != "nt":
        show_native_error(t("app_name"), t("windows_only"))
        return 1
    enable_dpi_awareness()
    if not acquire_single_instance():
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(t("app_name"), t("already_running"))
        root.destroy()
        return 0
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    rotate_log()
    root = tk.Tk()
    App(root, autostart="--autostart" in argv)
    if "--autostart" in argv:
        root.iconify()
    root.mainloop()
    return 0


def run() -> int:
    try:
        return main()
    except KeyboardInterrupt:
        return 130
    except SystemExit:
        raise
    except BaseException:
        details = traceback.format_exc()
        if sys.stderr is not None:
            sys.stderr.write(details)
        path = write_crash_log(details)
        last_line = details.strip().splitlines()[-1] if details.strip() else "?"
        show_native_error(t("app_name"), t("fatal_error", error=last_line, path=path))
        return 1


if __name__ == "__main__":
    sys.exit(run())