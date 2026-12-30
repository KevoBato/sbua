#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys

# Validate before importing GUI dependencies or performing startup work.
def require_batocera():
    markers = (
        "/usr/share/batocera/batocera.version",
        "/usr/share/batocera/batocera.arch",
    )
    utilities = (
        "/usr/bin/batocera-settings-get",
        "/usr/bin/batocera-save-overlay",
    )
    try:
        supported = (
            all(os.path.isfile(path) and os.path.getsize(path) > 0 for path in markers)
            and all(os.path.isfile(path) and os.access(path, os.X_OK) for path in utilities)
        )
    except OSError:
        supported = False
    if not supported:
        sys.exit("ERROR: SBUA is only supported on Batocera Linux.")


if __name__ == "__main__":
    require_batocera()

import threading
import subprocess
import signal
import pygame
import json
import math
import base64
import io
import re
import pty
import fcntl
import termios
from datetime import datetime, timezone
from urllib.parse import urlparse
import urllib.error
import urllib.request
import urllib.parse
import time
from typing import Dict, List, Tuple
import hashlib
import atexit
import shutil

# ------------------------------
# Live Update Block
# ------------------------------
# This code runs on EVERY launch before the main app loads.
# Use this for one-time setup tasks, migrations, or live fixes.
# Keep it lightweight - heavy operations will slow down app startup.

def live_update_block():
    """
    Code block that runs on every app launch.

    Use cases:
    - Install/update system services (like custom_service_handler)
    - Perform migrations or one-time fixes
    - Update configuration files
    - Check/install dependencies

    IMPORTANT: Keep this fast! It runs on EVERY launch.
    """
    try:
        setup_custom_service_handler()
        setup_window_rules()
        check_symlink_manager_and_warn()
        live_update()

    except Exception as e:
        print(f"[BUA] Live update block error: {e}")

# ------------------------------
# Translation System
# ------------------------------

# Translation cache
TRANSLATIONS: Dict[str, Dict[str, str]] = {}
CURRENT_LANGUAGE = "en"
LANGUAGE_FILE = "/userdata/system/add-ons/sbua_language.txt"
RESOLUTION_FILE = "/userdata/system/add-ons/sbua_resolution.txt"
CARDS_PER_PAGE_FILE = "/userdata/system/add-ons/sbua_cards_per_page.txt"
CHANGELOG_HASH_FILE = "/userdata/system/add-ons/sbua_changelog_hash.txt"
TRANSLATION_CACHE_FILE = "/userdata/system/add-ons/sbua_translation_cache.json"
SPLASH_CACHE_FILE = "/userdata/system/add-ons/sbua_splash.mp4"

# Default and current cards per page setting
DEFAULT_CARDS_PER_PAGE = "auto"  # "auto" or a number like "3", "5", "7", etc.
CARDS_PER_PAGE = DEFAULT_CARDS_PER_PAGE

# Cache for available languages (to avoid checking GitHub every time)
AVAILABLE_LANGUAGES_CACHE: List[Tuple[str, str, str]] = []
LANGUAGES_CACHE_CHECKED = False

# Directories to search for translation files (local fallback)
TRANSLATION_DIRS = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "translations", "Verified"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "translations"),
    "/userdata/system/add-ons/translations/Verified",
    "/userdata/system/add-ons/translations",
    "translations/Verified",
    "translations",
]

# GitHub URL for translations
TRANSLATION_BASE_URL = "https://raw.githubusercontent.com/KevoBato/sbua/main/app/translation"

class _IPv4HTTPSHandler(urllib.request.HTTPSHandler):
    """https over IPv4 only: an IPv6 address can't be reached from an IPv4
    source address, so the connection goes on to the IPv4 ones."""

    def https_open(self, req):
        import http.client

        def connection(host, **kwargs):
            return http.client.HTTPSConnection(host, source_address=("0.0.0.0", 0), **kwargs)
        return self.do_open(connection, req)


def _open_ipv4(request, timeout: float):
    return urllib.request.build_opener(_IPv4HTTPSHandler()).open(request, timeout=timeout)


def fetch_url_with_retry(url: str, headers: dict, timeout: int = 5, retries: int = 2) -> bytes:
    """
    Fetch URL with exponential backoff retry logic.
    The last retry uses IPv4: on some home networks GitHub drops many IPv6
    connections. Returns the response bytes or raises an exception after all
    retries fail.
    Set retries=0 for a single attempt with no error logging (useful for silent fallbacks).
    """
    import time
    import urllib.error
    last_error = None
    silent_mode = (retries == 0)  # Silent mode when no retries requested

    for attempt in range(retries + 1):
        try:
            if attempt > 0:
                wait_time = (2 ** attempt)  # Exponential backoff: 2s, 4s
                print(f"[BUA] Retry {attempt}/{retries} after {wait_time}s...")
                time.sleep(wait_time)

            req = urllib.request.Request(url, headers=headers)
            open_url = _open_ipv4 if retries and attempt == retries else urllib.request.urlopen
            with open_url(req, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as e:
            last_error = e
            if attempt < retries and not silent_mode:
                print(f"[BUA] HTTP Error {e.code}: {e.reason} - {url}")
            continue
        except urllib.error.URLError as e:
            last_error = e
            if attempt < retries and not silent_mode:
                print(f"[BUA] Network error: {e.reason} - {url}")
            continue
        except Exception as e:
            last_error = e
            if attempt < retries and not silent_mode:
                print(f"[BUA] Error: {e} - {url}")
            continue

    # All retries failed
    if not silent_mode:
        print(f"[BUA] Failed to fetch after {retries + 1} attempts: {url}")
    raise last_error

def load_translation_cache() -> Dict[str, Dict[str, str]]:
    """Load all cached translations from disk"""
    try:
        if os.path.exists(TRANSLATION_CACHE_FILE):
            with open(TRANSLATION_CACHE_FILE, 'r', encoding='utf-8') as f:
                cache = json.load(f)
                print(f"[BUA] Loaded translation cache with {len(cache)} languages")
                return cache
    except Exception as e:
        print(f"[BUA] Could not load translation cache: {e}")
    return {}

def save_translation_cache(cache: Dict[str, Dict[str, str]]):
    """Save all translations to disk cache"""
    try:
        os.makedirs(os.path.dirname(TRANSLATION_CACHE_FILE), exist_ok=True)
        with open(TRANSLATION_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False)
        print(f"[BUA] Saved translation cache with {len(cache)} languages")
    except Exception as e:
        print(f"[BUA] Could not save translation cache: {e}")

def load_translation_file(lang_code: str) -> Dict[str, str]:
    """Load a translation JSON file from GitHub, falling back to the disk cache"""
    cache = load_translation_cache()

    # Always try GitHub first, so strings added since the last run show up.
    # With a cached copy to fall back on, try once, so a slow network
    # doesn't hold up the start.
    try:
        github_url = f"{TRANSLATION_BASE_URL}/{lang_code}.json"
        print(f"[BUA] Downloading translation from: {github_url}")

        data_bytes = fetch_url_with_retry(
            github_url,
            headers={"User-Agent": "BUA-Installer"},
            timeout=5,
            retries=0 if lang_code in cache else 2
        )

        data = json.loads(data_bytes.decode('utf-8'))
        print(f"[BUA] Successfully downloaded translation {lang_code} ({len(data)} keys)")

        # Save to cache
        if cache.get(lang_code) != data:
            cache[lang_code] = data
            save_translation_cache(cache)

        return data
    except Exception as e:
        if lang_code in cache:
            print(f"[BUA] Could not download translation {lang_code} ({e}), using cached copy ({len(cache[lang_code])} keys)")
            return cache[lang_code]
        print(f"[BUA] ERROR: Could not load translation {lang_code} after retries: {e}")
        print(f"[BUA] Continuing with empty translation (English fallback)")
        return {}

def get_batocera_language() -> str:
    """Read system language from batocera.conf"""
    batocera_conf = "/userdata/system/batocera.conf"
    if os.path.exists(batocera_conf):
        try:
            with open(batocera_conf, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line.startswith('system.language='):
                        # Extract language code (e.g., "en_US" -> "en")
                        lang_value = line.split('=', 1)[1].strip()
                        # Map batocera locale codes to our language codes
                        if lang_value.startswith('en_'):
                            return 'en'
                        elif lang_value.startswith('es_'):
                            return 'es'
                        elif lang_value.startswith('fr_'):
                            return 'fr'
                        elif lang_value.startswith('de_'):
                            return 'de'
                        elif lang_value.startswith('it_'):
                            return 'it'
                        elif lang_value.startswith('pt_BR'):
                            return 'pt_BR'
                        elif lang_value.startswith('pt_'):
                            return 'pt'
                        elif lang_value.startswith('ru_'):
                            return 'ru'
                        elif lang_value.startswith('ja_'):
                            return 'ja'
                        elif lang_value.startswith('zh_CN'):
                            return 'zh'
                        elif lang_value.startswith('zh_TW'):
                            return 'zh_TW'
                        elif lang_value.startswith('ko_'):
                            return 'ko'
                        elif lang_value.startswith('ar_'):
                            return 'ar'
                        elif lang_value.startswith('nl_'):
                            return 'nl'
                        elif lang_value.startswith('pl_'):
                            return 'pl'
                        elif lang_value.startswith('tr_'):
                            return 'tr'
                        elif lang_value.startswith('vi_'):
                            return 'vi'
                        elif lang_value.startswith('th_'):
                            return 'th'
                        elif lang_value.startswith('sv_'):
                            return 'sv'
                        elif lang_value.startswith('no_'):
                            return 'no'
                        elif lang_value.startswith('da_'):
                            return 'da'
                        elif lang_value.startswith('fi_'):
                            return 'fi'
                        elif lang_value.startswith('cs_'):
                            return 'cs'
                        elif lang_value.startswith('hu_'):
                            return 'hu'
                        elif lang_value.startswith('ro_'):
                            return 'ro'
                        elif lang_value.startswith('uk_'):
                            return 'uk'
                        elif lang_value.startswith('el_'):
                            return 'el'
                        elif lang_value.startswith('he_'):
                            return 'he'
                        elif lang_value.startswith('hi_'):
                            return 'hi'
                        elif lang_value.startswith('id_'):
                            return 'id'
                        elif lang_value.startswith('ms_'):
                            return 'ms'
        except Exception as e:
            print(f"Error reading batocera.conf: {e}")
    return "en"

def load_language():
    """Load saved language preference"""
    global CURRENT_LANGUAGE, TRANSLATIONS

    # Priority 1: Check if user has manually set a language in BUA
    user_set_language = False
    try:
        if os.path.exists(LANGUAGE_FILE):
            with open(LANGUAGE_FILE, 'r') as f:
                lang = f.read().strip()
                if lang:
                    CURRENT_LANGUAGE = lang
                    user_set_language = True
    except Exception:
        pass

    # Priority 2: If no user preference, use batocera.conf language
    if not user_set_language:
        CURRENT_LANGUAGE = get_batocera_language()

    # Load English as fallback
    if "en" not in TRANSLATIONS:
        TRANSLATIONS["en"] = load_translation_file("en")

    # Load current language
    if CURRENT_LANGUAGE != "en" and CURRENT_LANGUAGE not in TRANSLATIONS:
        TRANSLATIONS[CURRENT_LANGUAGE] = load_translation_file(CURRENT_LANGUAGE)

def save_language(lang: str):
    """Save language preference and reload translations"""
    global CURRENT_LANGUAGE, TRANSLATIONS
    try:
        os.makedirs(os.path.dirname(LANGUAGE_FILE), exist_ok=True)
        with open(LANGUAGE_FILE, 'w') as f:
            f.write(lang)
    except Exception:
        pass

    # Update current language
    CURRENT_LANGUAGE = lang

    # Load the new language if not already loaded or force reload
    TRANSLATIONS[lang] = load_translation_file(lang)

def t(key: str) -> str:
    """Translate a key to the current language"""
    # Try current language
    if CURRENT_LANGUAGE in TRANSLATIONS:
        value = TRANSLATIONS[CURRENT_LANGUAGE].get(key)
        if value:
            return value

    # Fallback to English
    if "en" in TRANSLATIONS:
        value = TRANSLATIONS["en"].get(key)
        if value:
            return value

    # Then strings built into BUA, then the key itself
    return BUILTIN_STRINGS.get(key, key)


# English for keys newer than the translation files on GitHub
BUILTIN_STRINGS: Dict[str, str] = {
    "whats_new": "What's New",
    "whats_new_desc": "The newest add-ons",
    "dash_added_on": "Added {date}",
    "emulators": "Emulators",
    "emulators_desc": "Install emulators that add systems to EmulationStation",
    "utilities": "Utilities",
    "utilities_desc": "Install game related add-ons",
    "updater_cannot_check": "Can't check for updates right now ({error}). Check the internet connection and try again.",
    "theme": "Theme",
    "theme_desc": "Change BUA's color palette",
    "theme_blue": "Blue",
    "theme_green": "Green",
    "theme_red": "Red",
    "theme_orange": "Orange",
    "theme_pink": "Pink",
    "theme_purple": "Purple",
    "theme_yellow": "Yellow",
    "theme_gray": "Gray",
    "theme_white": "White",
    "dash_install": "Install",
    "dash_reinstall": "Reinstall",
    "dash_add_queue": "Add to queue",
    "dash_remove_queue": "Remove from queue",
    "dash_details": "Details",
    "dash_category": "Category",
    "dash_menu": "Menu",
    "dash_in_queue": "In queue",
    "dash_added": "Added to queue",
    "dash_removed": "Removed from queue",
    "dash_installed_of": "{installed} of {total} installed",
    "dash_script_updated": "Installer updated",
    "run_title": "Installing {count} add-ons",
    "run_title_one": "Installing 1 add-on",
    "run_done": "done",
    "run_running": "installing",
    "run_waiting": "waiting",
    "run_output": "Installer output",
    "dash_view_all": "View all",
    "dash_view_all_desc": "Open {category} as a library, with details and filters.",
    "dash_open": "Open",
    "dash_empty_desc": "No add-ons here yet. New ones will show up here as they're added.",
    "lib_all": "All",
    "lib_not_installed": "Not installed",
    "lib_filter": "Filter",
    "lib_status": "Status",
    "lib_categories": "Categories",
    "nav_home": "Home",
    "nav_catalog": "Catalog",
    "nav_library": "Library",
    "nav_downloads": "Downloads",
    "nav_collapse": "Collapse",
    "nav_expand": "Expand",
    "nav_page": "Page",
    "home_new": "New",
    "home_whats_new": "What's New",
    "home_whats_new_desc": "Add-ons whose installers changed most recently",
    "home_loading": "Checking for updated add-ons...",
    "updated_on": "Updated {date}",
    "catalog_desc": "Every add-on SBUA can install. You bring the games.",
    "catalog_count": "{count} add-ons",
    "sort_label": "Sort",
    "sort_newest": "Newest",
    "sort_updated": "Recently updated",
    "sort_az": "A to Z",
    "lib_installed": "Installed",
    "lib_update_ready": "Update ready",
    "lib_update": "Update",
    "lib_update_all": "Update all ({count})",
    "lib_queued_updates": "{count} updates added to the queue",
    "lib_installed_on": "Installed {date}",
    "lib_empty": "Nothing installed yet. Find add-ons in the Catalog.",
    "lib_no_updates": "Everything is up to date.",
    "library_desc": "{count} installed. An add-on has an update when its installer changed after you installed it.",
    "dl_desc": "{count} waiting. Start installs them one after another.",
    "dl_empty": "Nothing in the queue.",
    "dl_empty_hint": "Press X on any add-on to add it to the queue, then start them all from here.",
    "dl_start": "Start install",
    "dl_clear": "Clear",
    "dl_cleared": "Queue cleared",
    "det_close": "Close",
    "det_added": "Added {date}",
    "det_installed_on": "Installed {date}",
    "det_prev_next": "Previous / next",
    "det_uninstall_q": "Uninstall {app}?",
    "card_queue": "Add to queue",
}

def check_language_exists(lang_data: Tuple[str, str, str], results: list, lock: threading.Lock):
    """Check if a language file exists on GitHub (threaded helper)"""
    name, code, native = lang_data
    github_url = f"{TRANSLATION_BASE_URL}/{code}.json"
    try:
        req = urllib.request.Request(github_url, headers={"User-Agent": "BUA-Installer"}, method='HEAD')
        with urllib.request.urlopen(req, timeout=2) as response:
            if response.status == 200:
                with lock:
                    results.append((name, code, native))
    except Exception:
        # File doesn't exist on GitHub, skip it
        pass

def get_available_languages() -> List[Tuple[str, str, str]]:
    """Get list of available languages as (name, code, native_name) tuples from GitHub"""
    global AVAILABLE_LANGUAGES_CACHE, LANGUAGES_CACHE_CHECKED

    # Return cached result if already checked
    if LANGUAGES_CACHE_CHECKED:
        return AVAILABLE_LANGUAGES_CACHE

    # All potential languages - will be filtered to only show what exists on GitHub
    # Format: (English name, code, native name)
    all_languages = [
        ("Arabic", "ar", "العربية"),
        ("Chinese (Simplified)", "zh", "简体中文"),
        ("Chinese (Traditional)", "zh_TW", "繁體中文"),
        ("Czech", "cs", "Čeština"),
        ("Danish", "da", "Dansk"),
        ("Dutch", "nl", "Nederlands"),
        ("English", "en", "English"),
        ("Finnish", "fi", "Suomi"),
        ("French", "fr", "Français"),
        ("German", "de", "Deutsch"),
        ("Greek", "el", "Ελληνικά"),
        ("Hebrew", "he", "עברית"),
        ("Hindi", "hi", "हिन्दी"),
        ("Hungarian", "hu", "Magyar"),
        ("Indonesian", "id", "Bahasa Indonesia"),
        ("Italian", "it", "Italiano"),
        ("Japanese", "ja", "日本語"),
        ("Korean", "ko", "한국어"),
        ("Malay", "ms", "Bahasa Melayu"),
        ("Norwegian", "no", "Norsk"),
        ("Polish", "pl", "Polski"),
        ("Portuguese", "pt", "Português"),
        ("Portuguese (Brazil)", "pt_BR", "Português (Brasil)"),
        ("Romanian", "ro", "Română"),
        ("Russian", "ru", "Русский"),
        ("Spanish", "es", "Español"),
        ("Swedish", "sv", "Svenska"),
        ("Thai", "th", "ไทย"),
        ("Turkish", "tr", "Türkçe"),
        ("Ukrainian", "uk", "Українська"),
        ("Vietnamese", "vi", "Tiếng Việt"),
    ]

    # Check which languages actually exist on GitHub (in parallel for speed)
    available_languages = []
    lock = threading.Lock()
    threads = []

    for lang_data in all_languages:
        thread = threading.Thread(target=check_language_exists, args=(lang_data, available_languages, lock))
        thread.daemon = True
        thread.start()
        threads.append(thread)

    # Wait for all checks to complete (max 3 seconds total)
    for thread in threads:
        thread.join(timeout=3)

    # Always ensure English is available as fallback
    if not any(lang[1] == "en" for lang in available_languages):
        available_languages.append(("English", "en", "English"))

    # Cache the result
    AVAILABLE_LANGUAGES_CACHE = sorted(available_languages, key=lambda x: x[0])
    LANGUAGES_CACHE_CHECKED = True

    return AVAILABLE_LANGUAGES_CACHE

# Language will be loaded during splash screen
# load_language() - moved to play_splash_and_load()

# ------------------------------
# Installation History Manager
# ------------------------------

HISTORY_FILE = "/userdata/system/add-ons/bua_history.json"

def load_history() -> Dict:
    """Load installation history from file"""
    try:
        if os.path.exists(HISTORY_FILE):
            with open(HISTORY_FILE, 'r') as f:
                return json.load(f)
    except Exception as e:
        print(f"Error loading history: {e}")
    return {}

def save_history(history: Dict):
    """Save installation history to file"""
    try:
        os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
        with open(HISTORY_FILE, 'w') as f:
            json.dump(history, f, indent=2)
    except Exception as e:
        print(f"Error saving history: {e}")

def mark_installed(app_name: str, success: bool):
    """Mark an app as installed in history"""
    history = load_history()
    if app_name not in history:
        history[app_name] = []
    
    history[app_name].append({
        'date': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'success': success
    })
    save_history(history)

def is_installed(app_name: str) -> bool:
    """Check if app has been successfully installed"""
    history = load_history()
    if app_name in history:
        # Check if any installation was successful
        return any(entry['success'] for entry in history[app_name])
    return False

def scan_installed_addons_directory() -> dict:
    """Scan /userdata/system/add-ons directory for installed apps.
    Returns dict mapping app_name -> directory modification timestamp (or None if not found)."""
    addons_dir = "/userdata/system/add-ons"
    found_apps = {}

    try:
        if not os.path.exists(addons_dir):
            return {}

        # List all items in add-ons directory
        items = os.listdir(addons_dir)

        # Match directory/file names against known app names
        for app_name in APPS.keys():
            dir_path = None
            # Check if app name exists as directory or file
            if app_name in items:
                dir_path = os.path.join(addons_dir, app_name)
            # Also check with common variations
            elif app_name.replace(' ', '_') in items:
                dir_path = os.path.join(addons_dir, app_name.replace(' ', '_'))
            elif app_name.replace(' ', '-') in items:
                dir_path = os.path.join(addons_dir, app_name.replace(' ', '-'))

            if dir_path and os.path.exists(dir_path):
                try:
                    # Get modification time of the directory
                    mtime = os.path.getmtime(dir_path)
                    found_apps[app_name] = mtime
                except Exception:
                    found_apps[app_name] = None
    except Exception:
        pass

    return found_apps

def get_last_install_date(app_name: str) -> str:
    """Get the last successful installation date"""
    history = load_history()
    if app_name in history:
        successful = [e for e in history[app_name] if e['success']]
        if successful:
            return successful[-1]['date']
    return None

def mark_uninstalled(app_name: str):
    """Remove an app from installation history"""
    history = load_history()
    if app_name in history:
        del history[app_name]
        save_history(history)

# ------------------------------
# Apps and Install Commands
# ------------------------------
# The app list is app/apps_x86.json in the repo. Add, change or remove apps
# (and the changelog shown after an update) there, not here.

# Base URL for BUA repository scripts
BUA_BASE_URL = "https://raw.githubusercontent.com/KevoBato/sbua/main"

APPS_JSON_URL = f"{BUA_BASE_URL}/app/apps_x86.json"

def load_app_list() -> dict:
    """Download the app list from the repo."""
    try:
        print(f"[BUA] Downloading app list from: {APPS_JSON_URL}")
        data_bytes = fetch_url_with_retry(
            APPS_JSON_URL,
            headers={"User-Agent": "BUA-Installer"},
            timeout=10
        )
        data = json.loads(data_bytes.decode('utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get("apps"), list):
            raise ValueError("not an app list")
        return data
    except Exception as e:
        print(f"[BUA] ERROR: Could not load the app list: {e}")
        return {}

def build_app_tables(app_list: dict):
    """Turn the app list into the APPS, DESCRIPTIONS, CATEGORIES and
    UNINSTALL tables the menu uses. The app name is the key in each."""
    apps: Dict[str, str] = {}
    descriptions: Dict[str, str] = {}
    categories: Dict[str, List[str]] = {}
    uninstall: Dict[str, str] = {}
    for entry in app_list.get("apps", []):
        try:
            name = entry["name"]
            apps[name] = entry["install"]
        except (KeyError, TypeError):
            continue
        if entry.get("description"):
            descriptions[name] = entry["description"]
        for category in entry.get("categories", []):
            categories.setdefault(category, []).append(name)
        if entry.get("uninstall"):
            uninstall[name] = entry["uninstall"]
    return apps, descriptions, categories, uninstall

# The app list is downloaded while the splash plays (load_app_tables), so a
# slow network doesn't hold up the window opening. These stay the same
# objects and are filled in place, so code holding them sees the list.
APP_LIST: dict = {}
CHANGELOG = ""
APPS: Dict[str, str] = {}
DESCRIPTIONS: Dict[str, str] = {}
CATEGORIES: Dict[str, List[str]] = {}
UNINSTALL: Dict[str, str] = {}
# Logos named in the app list ("logo": image URL), for add-ons whose
# installer and files live outside this repo
LOGO_URLS: Dict[str, str] = {}
# Heroes named in the app list ("hero": image URL): the larger picture shown
# in the home screen's banner and the library's details panel
HERO_URLS: Dict[str, str] = {}
# The What's New tab: not a category in the app list, but the newest add-ons
# by their "added" date (YYYY-MM-DD), newest first
WHATS_NEW = "What's New"
WHATS_NEW_COUNT = 12
ADDED_DATES: Dict[str, str] = {}
NEW_APPS: List[str] = []


def load_app_tables():
    """Download the app list and fill the tables the menu uses."""
    global CHANGELOG
    data = load_app_list()
    apps, descriptions, categories, uninstall = build_app_tables(data)
    APP_LIST.clear(); APP_LIST.update(data)
    APPS.clear(); APPS.update(apps)
    DESCRIPTIONS.clear(); DESCRIPTIONS.update(descriptions)
    CATEGORIES.clear(); CATEGORIES.update(categories)
    UNINSTALL.clear(); UNINSTALL.update(uninstall)
    LOGO_URLS.clear()
    LOGO_URLS.update({e["name"]: e["logo"] for e in data.get("apps", [])
                      if isinstance(e, dict) and e.get("name") and e.get("logo")})
    HERO_URLS.clear()
    HERO_URLS.update({e["name"]: e["hero"] for e in data.get("apps", [])
                      if isinstance(e, dict) and e.get("name") and e.get("hero")})
    CHANGELOG = str(data.get("changelog", "")).strip()
    ADDED_DATES.clear()
    ADDED_DATES.update({e["name"]: str(e["added"]) for e in data.get("apps", [])
                        if isinstance(e, dict) and e.get("name") in APPS
                        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(e.get("added", "")))})
    NEW_APPS[:] = sorted(ADDED_DATES, key=lambda a: (ADDED_DATES[a], a.lower()), reverse=True)[:WHATS_NEW_COUNT]


def category_apps(cat: str) -> List[str]:
    """The add-ons a tab shows: What's New newest first, the others A-Z."""
    if cat == WHATS_NEW:
        return list(NEW_APPS)
    return sorted(CATEGORIES.get(cat, []), key=str.lower)


def added_label(app: str) -> str:
    """'Added Nov 28, 2026' for an add-on with an added date, else ''."""
    date = ADDED_DATES.get(app)
    if not date:
        return ""
    try:
        d = time.strptime(date, "%Y-%m-%d")
    except ValueError:
        return ""
    return t("dash_added_on").format(date=f"{time.strftime('%b', d)} {d.tm_mday}, {d.tm_year}")

def get_top_level() -> List[Tuple[str, str]]:
    """Generate top-level menu items with current language translations"""
    return [
        (t("emulators"), t("emulators_desc")),
        (t("utilities"), t("utilities_desc")),
        (t("system_utilities"), t("system_utilities_desc")),
        (t("developer_tools"), t("developer_tools_desc")),
        (t("docker_menu"), t("docker_menu_desc")),
        (t("custom_wine"), t("custom_wine_desc")),
        (t("updater"), t("updater_desc")),
        (t("doctor"), t("doctor_desc")),
        (t("settings"), t("settings_desc")),
        (t("exit"), t("exit_desc")),
    ]

# TOP_LEVEL will be initialized after translations load in play_splash_and_load()
TOP_LEVEL = None

# Supa Doc (main screen): it has its own screens; this runs it as a script instead
DOCTOR_CMD = "curl -fsSL https://github.com/KevoBato/sbua/raw/refs/heads/main/supa-doc/supa-doc.sh | bash"

SPECIAL_TOPLEVEL_RUN: Dict[str, str] = {
    # "Docker Menu" is a category in the UI
}

# ------------------------------
# Pygame UI helpers
# ------------------------------

pygame.init()
pygame.mouse.set_visible(False)
# Window caption will be set after translations load in play_splash_and_load()

def load_saved_cards_per_page():
    """Load saved cards per page preference"""
    global CARDS_PER_PAGE
    try:
        if os.path.exists(CARDS_PER_PAGE_FILE):
            with open(CARDS_PER_PAGE_FILE, 'r') as f:
                value = f.read().strip()
                if value:
                    CARDS_PER_PAGE = value
                    return value
    except Exception:
        pass
    return DEFAULT_CARDS_PER_PAGE

def save_cards_per_page(value: str):
    """Save cards per page preference (e.g., 'auto', '3', '5', '7')"""
    global CARDS_PER_PAGE
    try:
        os.makedirs(os.path.dirname(CARDS_PER_PAGE_FILE), exist_ok=True)
        with open(CARDS_PER_PAGE_FILE, 'w') as f:
            f.write(value)
        CARDS_PER_PAGE = value
    except Exception:
        pass

def load_saved_resolution():
    """Load saved resolution preference"""
    try:
        if os.path.exists(RESOLUTION_FILE):
            with open(RESOLUTION_FILE, 'r') as f:
                res = f.read().strip()
                if res and 'x' in res:
                    parts = res.split('x')
                    return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return None

def save_resolution(width: int, height: int):
    """Save resolution preference"""
    try:
        os.makedirs(os.path.dirname(RESOLUTION_FILE), exist_ok=True)
        with open(RESOLUTION_FILE, 'w') as f:
            f.write(f"{width}x{height}")
    except Exception:
        pass

def get_visible_items(list_h: int, item_h: int) -> int:
    """Calculate number of visible items based on user preference.
    If CARDS_PER_PAGE is 'auto', calculate based on available space.
    Otherwise, use the specified number."""
    global CARDS_PER_PAGE
    try:
        if CARDS_PER_PAGE == "auto":
            return max(1, list_h // item_h)
        else:
            return max(1, int(CARDS_PER_PAGE))
    except Exception:
        return max(1, list_h // item_h)

def should_show_changelog() -> bool:
    """Check if changelog should be shown (has content and hasn't been shown for this version)."""
    if not CHANGELOG or not CHANGELOG.strip():
        return False

    # Hash the current changelog content
    current_hash = hashlib.md5(CHANGELOG.encode('utf-8')).hexdigest()

    # Check if we've shown this version before
    try:
        if os.path.exists(CHANGELOG_HASH_FILE):
            with open(CHANGELOG_HASH_FILE, 'r') as f:
                shown_hash = f.read().strip()
                if shown_hash == current_hash:
                    return False  # Already shown this changelog
    except Exception:
        pass

    return True

def mark_changelog_shown():
    """Mark the current changelog as shown by saving its hash."""
    try:
        current_hash = hashlib.md5(CHANGELOG.encode('utf-8')).hexdigest()
        os.makedirs(os.path.dirname(CHANGELOG_HASH_FILE), exist_ok=True)
        with open(CHANGELOG_HASH_FILE, 'w') as f:
            f.write(current_hash)
    except Exception:
        pass

# Safe exit function that properly releases KMS/DRM resources
def clean_exit(code=0):
    pygame.display.quit()
    pygame.quit()
    sys.exit(code)

# Safe display initialization that never corrupts the Batocera framebuffer
def init_display():
    global screen, W, H, UI_SCALE

    # Windowed mode for development/testing if needed
    if os.environ.get("BUA_WINDOWED"):
        size = (1280, 720)
        screen = pygame.display.set_mode(size, pygame.RESIZABLE)
    else:
        # Use native resolution (matches working display.py approach)
        display_info = pygame.display.Info()
        screen_width = display_info.current_w
        screen_height = display_info.current_h
        # Borderless, anchored at the top-left: a plain window gets a
        # title bar from the window manager, which pushes a screen-sized
        # window down so its bottom (the button hints) is cut off.
        # NOFRAME covers the screen without changing the video mode;
        # BUA_FULLSCREEN=1 asks for real fullscreen instead.
        os.environ.setdefault("SDL_VIDEO_WINDOW_POS", "0,0")
        flags = pygame.FULLSCREEN if os.environ.get("BUA_FULLSCREEN") == "1" else pygame.NOFRAME
        screen = pygame.display.set_mode((screen_width, screen_height), flags)

    W, H = screen.get_size()
    UI_SCALE = max(1.0, min(W / 1280.0, H / 720.0))

def S(n: int) -> int:
    return int(round(n * UI_SCALE))

init_display()
clock = pygame.time.Clock()

def load_fonts():
    # DejaVu Sans for primary UI - good Latin/Cyrillic/Greek coverage
    # Note: DejaVu Sans doesn't support Arabic, Hebrew, CJK, Indic scripts
    # Those will show as squares in language names, but that's acceptable
    # since we show "English (Native)" format anyway

    primary = pygame.font.SysFont("DejaVu Sans", 24)
    small = pygame.font.SysFont("DejaVu Sans", 18)
    big = pygame.font.SysFont("DejaVu Sans", 36, bold=True)
    return primary, small, big

FONT, FONT_SMALL, FONT_BIG = load_fonts()

# Rounder, more modern faces that ship with Batocera's EmulationStation.
MODERN_FONT_BOLD = (
    "/usr/share/emulationstation/themes/es-theme-carbon/art/fonts/Cabin-Bold.ttf",
    "/usr/share/emulationstation/resources/Rubik-Regular.ttf",
)
MODERN_FONT_REGULAR = (
    "/usr/share/emulationstation/resources/Rubik-Regular.ttf",
    "/usr/share/emulationstation/themes/es-theme-carbon/art/fonts/Cabin-Regular.ttf",
)


def sys_font(size: int, bold: bool = False):
    """A console-style font, scaled with the screen."""
    for path in (MODERN_FONT_BOLD if bold else MODERN_FONT_REGULAR):
        if os.path.exists(path):
            try:
                return pygame.font.Font(path, S(size))
            except Exception:
                pass
    return pygame.font.SysFont("DejaVu Sans", S(size), bold=bold)


def load_console_fonts():
    """Fonts for the console-style home and app grids. Unlike load_fonts(),
    these scale with the screen, so tiles look the same at 720p and 4K."""
    return {
        "hero": sys_font(30, bold=True),
        "display": sys_font(42, bold=True),
        "button": sys_font(16, bold=True),
        "tile": sys_font(20, bold=True),
        "body": sys_font(17),
        "small": sys_font(14),
        "monogram": sys_font(34, bold=True),
        "monogram_small": sys_font(18, bold=True),
        "monogram_big": sys_font(48, bold=True),
    }

UI_FONTS = load_console_fonts()

# Batocera brand-inspired palette
# Near-black blue background, raised slate tiles, bright blue accent.
# These are the "blue" theme. Settings > Theme changes them through
# apply_theme(); drawing code reads them every frame, so a change shows at once.
BG = (10, 13, 18)
CARD = (27, 35, 45)
CARD_HI = (36, 48, 62)
ACCENT = (58, 166, 255)
FG = (236, 242, 248)
MUTED = (139, 152, 166)
SELECT = (58, 166, 255)
SUCCESS = (76, 205, 140)
FOOTER_BG = (6, 8, 12)
BG_TOP = (16, 22, 32)         # top of the background gradient
PANEL_DARK = (17, 23, 31)     # message boxes, unselected options
LINE = (34, 45, 58)           # footer separator
DIALOG_FILL = (24, 31, 41)
DIALOG_BORDER = (48, 62, 80)
TRACK = (44, 58, 74)          # progress tracks, separators
FIELD = (14, 19, 26)          # text fields, log panel
ICON_IDLE = (172, 184, 198)   # icons on unselected rows
QUEUE_IDLE = (30, 64, 104)    # "Start install" button when not selected
CHIP_FG = (205, 230, 255)     # "Queued" chip
CHIP_BG = (26, 70, 120)
TEXT_SOFT = (196, 206, 218)   # dialog and log text
TEXT_MSG = (210, 215, 225)
TEXT_FAINT = (92, 108, 126)   # placeholders
LOGO_PANEL = (16, 22, 30)     # behind add-on logos
ON_ACCENT = FG                # text drawn on an accent fill

# The neutrals above, as the blue theme has them; other themes tint these
_BLUE_NEUTRALS = {name: globals()[name] for name in (
    "BG", "CARD", "CARD_HI", "FG", "MUTED", "FOOTER_BG", "BG_TOP", "PANEL_DARK",
    "LINE", "DIALOG_FILL", "DIALOG_BORDER", "TRACK", "FIELD", "ICON_IDLE",
    "QUEUE_IDLE", "CHIP_FG", "CHIP_BG", "TEXT_SOFT", "TEXT_MSG", "TEXT_FAINT",
    "LOGO_PANEL")}

# The blue theme's own neutrals: deep navy panels, like a game launcher
_NAVY_NEUTRALS = {
    "BG": (10, 18, 48), "BG_TOP": (24, 42, 104), "CARD": (26, 42, 100), "CARD_HI": (36, 60, 136),
    "FG": (240, 244, 255), "MUTED": (150, 166, 208), "FOOTER_BG": (7, 13, 36), "PANEL_DARK": (16, 30, 78),
    "LINE": (40, 62, 128), "DIALOG_FILL": (22, 38, 94), "DIALOG_BORDER": (56, 84, 160), "TRACK": (42, 66, 138),
    "FIELD": (12, 24, 64), "ICON_IDLE": (176, 192, 232), "QUEUE_IDLE": (28, 70, 150), "CHIP_FG": (8, 40, 48),
    "CHIP_BG": (64, 214, 232), "TEXT_SOFT": (200, 212, 242), "TEXT_MSG": (214, 222, 244),
    "TEXT_FAINT": (100, 120, 172), "LOGO_PANEL": (14, 26, 70),
}

THEME_FILE = "/userdata/system/add-ons/sbua_theme.txt"
DEFAULT_THEME = "red"  # SBUA: red by default; Settings > Theme offers the navy blue and the rest
# Theme name -> accent color. The dark neutrals take the accent's hue;
# gray and white use plain grays.
THEMES: Dict[str, Tuple[int, int, int]] = {
    "blue": (64, 214, 232),  # cyan on navy
    "green": (46, 204, 113),
    "red": (240, 72, 72),  # SBUA's red
    "orange": (255, 140, 40),
    "pink": (255, 92, 170),
    "purple": (155, 100, 255),
    "yellow": (250, 204, 50),
    "gray": (150, 158, 168),
    "white": (240, 242, 246),
}
THEME = DEFAULT_THEME


def _luminance(rgb) -> float:
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _tint(rgb, hue: float, sat_scale: float):
    import colorsys
    _h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    r, g, b = colorsys.hsv_to_rgb(hue, s * sat_scale, v)
    return (round(r * 255), round(g * 255), round(b * 255))


def apply_theme(name: str):
    """Switch the palette to a theme (unknown names fall back to the default)."""
    global THEME, ACCENT, SELECT, ON_ACCENT
    import colorsys
    if name not in THEMES:
        name = DEFAULT_THEME
    THEME = name
    accent = THEMES[name]
    if name == "blue":
        neutrals = dict(_NAVY_NEUTRALS)
    else:
        hue = colorsys.rgb_to_hsv(*(c / 255 for c in accent))[0]
        sat = 0.0 if name in ("gray", "white") else 1.0
        neutrals = {k: _tint(v, hue, sat) for k, v in _BLUE_NEUTRALS.items()}
    globals().update(neutrals)
    ACCENT = accent
    # Light accents (green, orange, yellow, white) get dark text on them, and
    # selected options, which carry white text, a darker shade of the accent
    if _luminance(accent) > 0.4:
        ON_ACCENT = neutrals["BG"]
        SELECT = tuple(round(a * 0.45 + b * 0.55) for a, b in zip(accent, neutrals["BG"]))
    else:
        ON_ACCENT = neutrals["FG"]
        SELECT = accent
    if BACKGROUND_SURF is not None:
        build_background()


def load_saved_theme():
    try:
        with open(THEME_FILE, "r") as f:
            apply_theme(f.read().strip())
    except Exception:
        apply_theme(DEFAULT_THEME)


def save_theme(name: str):
    try:
        os.makedirs(os.path.dirname(THEME_FILE), exist_ok=True)
        with open(THEME_FILE, "w") as f:
            f.write(name)
    except Exception as e:
        print(f"[BUA] Could not save theme: {e}")

# ---------- Assets & Background ----------
LOGO_SURF = None
WHEEL_SURF = None
BACKGROUND_SURF = None  # Will be created in init_assets()
BUTTON_ICONS: Dict[str, pygame.Surface] = {}
# You can point to hosted images via per-key envs (e.g. BUA_BTN_A_URL)
# or set a common base URL via BUA_BTN_BASE_URL where files are named as below.
DEFAULT_BUTTONS_BASE_URL = os.environ.get("BUA_BTN_BASE_URL") or \
    "https://raw.githubusercontent.com/KevoBato/sbua/main/app/extra"

# Controller style detection and mapping
PAD_STYLE = "xbox"  # xbox | playstation | nintendo | generic | keyboard
# Optional user override set from Settings (None => auto/detect/env)
PAD_STYLE_USER_OVERRIDE: str | None = None
# Map logical A/B/X/Y prompts to icon keys by style (for rendering)
STYLE_ICON_MAP: Dict[str, Dict[str, str]] = {
    "xbox": {"A": "A", "B": "B", "X": "X", "Y": "Y"},
    "playstation": {"A": "CROSS", "B": "CIRCLE", "X": "SQUARE", "Y": "TRIANGLE"},
    # For Nintendo, physical labels are A(right), B(bottom), X(top), Y(left).
    # Map logical buttons to Nintendo icons by position: A(bottom)->B, B(back)->A, X(left)->Y, Y(top)->X.
    "nintendo": {"A": "B", "B": "A", "X": "Y", "Y": "X"},
    "generic": {"A": "A", "B": "B", "X": "X", "Y": "Y"},
    "keyboard": {"A": "A", "B": "B", "X": "X", "Y": "Y"},
}

# Runtime joystick button mapping (for input)
# This normalizes diverse controller layouts into logical buttons.
# Values can be overridden with environment variables, e.g. BUA_BTN_START=9
BTN_A = 0
BTN_B = 1
BTN_X = 2
BTN_Y = 3
BTN_LB = 4
BTN_RB = 5
BTN_BACK = 6
BTN_START = 7

def _env_int(name: str, default: int) -> int:
    try:
        val = os.environ.get(name)
        if val is None:
            return default
        return int(val)
    except Exception:
        return default

def update_button_mapping():
    """Update global BTN_* constants from environment variables only.
    No default mappings - buttons must be set via manual mapping or env vars."""
    global BTN_A, BTN_B, BTN_X, BTN_Y, BTN_LB, BTN_RB, BTN_BACK, BTN_START
    # Only use environment variables, no fallback defaults
    BTN_A    = _env_int("BUA_BTN_A",    0)
    BTN_B    = _env_int("BUA_BTN_B",    1)
    BTN_X    = _env_int("BUA_BTN_X",    2)
    BTN_Y    = _env_int("BUA_BTN_Y",    3)
    BTN_LB   = _env_int("BUA_BTN_LB",   4)
    BTN_RB   = _env_int("BUA_BTN_RB",   5)
    BTN_BACK = _env_int("BUA_BTN_BACK", 6)
    BTN_START= _env_int("BUA_BTN_START",7)

# ------------------------------
# Optional: manual button mapper
# ------------------------------

# Where to persist a manual button map
CONTROLS_FILE = "/userdata/system/add-ons/sbua_controls.json"

def _load_saved_button_map() -> dict:
    try:
        if os.path.exists(CONTROLS_FILE):
            with open(CONTROLS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}

def _apply_saved_button_map_if_any() -> bool:
    """If a manual mapping exists, apply it by setting env vars and updating globals.
    Returns True if applied.
    """
    data = _load_saved_button_map()
    required = ["A","B","X","Y","LB","RB","BACK","START"]
    if all(k in data and isinstance(data[k], int) for k in required):
        os.environ["BUA_BTN_A"] = str(data["A"])  # type: ignore[arg-type]
        os.environ["BUA_BTN_B"] = str(data["B"])  # type: ignore[arg-type]
        os.environ["BUA_BTN_X"] = str(data["X"])  # type: ignore[arg-type]
        os.environ["BUA_BTN_Y"] = str(data["Y"])  # type: ignore[arg-type]
        os.environ["BUA_BTN_LB"] = str(data["LB"])  # type: ignore[arg-type]
        os.environ["BUA_BTN_RB"] = str(data["RB"])  # type: ignore[arg-type]
        os.environ["BUA_BTN_BACK"] = str(data["BACK"])  # type: ignore[arg-type]
        os.environ["BUA_BTN_START"] = str(data["START"])  # type: ignore[arg-type]
        # Lock into a generic style label to avoid flipping icons unexpectedly
        os.environ["BUA_PAD_STYLE"] = os.environ.get("BUA_PAD_STYLE", "generic")
        # Recompute globals
        update_button_mapping()
        return True
    return False

def _save_button_map(mapping: dict) -> None:
    try:
        os.makedirs(os.path.dirname(CONTROLS_FILE), exist_ok=True)
        with open(CONTROLS_FILE, "w", encoding="utf-8") as f:
            json.dump(mapping, f, indent=2)
    except Exception:
        pass

def run_manual_button_mapper() -> bool:
    """Blocking mini-wizard to manually map controller buttons.
    Returns True if a complete map was saved and applied.
    """
    if pygame.joystick.get_count() <= 0:
        return False

    order = [
        ("A", t("btn_desc_a")),
        ("B", t("btn_desc_b")),
        ("X", t("btn_desc_x")),
        ("Y", t("btn_desc_y")),
        ("LB", t("btn_desc_lb")),
        ("RB", t("btn_desc_rb")),
        ("BACK", t("btn_desc_back")),
        ("START", t("btn_desc_start")),
    ]
    mapping: dict[str,int] = {}

    hold_ms_required = 500
    last = None
    progress = 0
    start_ts = 0

    # Simple overlay panel renderer
    def draw_panel(title: str, desc: str, prog: float):
        draw_background(screen)
        cx, cy = W//2, H//2
        box_w, box_h = min(S(700), W - S(80)), S(280)
        rect = pygame.Rect(cx - box_w//2, cy - box_h//2, box_w, box_h)
        pygame.draw.rect(screen, CARD, rect, border_radius=12)
        pygame.draw.rect(screen, SELECT, rect, width=3, border_radius=12)
        draw_text(screen, t("controller_setup"), FONT_BIG, FG, (rect.x + S(16), rect.y + S(12)))
        draw_text(screen, title, FONT, FG, (rect.x + S(16), rect.y + S(64)))
        draw_text(screen, desc, FONT_SMALL, MUTED, (rect.x + S(16), rect.y + S(96)))
        # progress bar
        bar_x, bar_y, bar_w, bar_h = rect.x + S(16), rect.y + box_h - S(60), box_w - S(32), S(20)
        pygame.draw.rect(screen, PANEL_DARK, (bar_x, bar_y, bar_w, bar_h), border_radius=6)
        fill_w = int(bar_w * max(0.0, min(1.0, prog)))
        if fill_w > 0:
            pygame.draw.rect(screen, ACCENT, (bar_x, bar_y, fill_w, bar_h), border_radius=6)
        pygame.draw.rect(screen, (200,200,210), (bar_x, bar_y, bar_w, bar_h), width=2, border_radius=6)
        pygame.display.flip()

    idx = 0
    # Consume stale events
    pygame.event.get()
    while idx < len(order):
        label, desc = order[idx]
        title = t("hold_button_for").format(label=label)
        draw_panel(title, desc, progress/hold_ms_required)
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                return False
            # Allow cancel with Escape or B/Back
            if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
                return False
            if e.type == pygame.JOYBUTTONDOWN:
                if last is None:
                    last = (e.button, pygame.time.get_ticks())
                    start_ts = last[1]
                elif last and last[0] != e.button:
                    # restart hold if changed
                    last = (e.button, pygame.time.get_ticks())
                    start_ts = last[1]
            if e.type == pygame.JOYBUTTONUP:
                if last and e.button == last[0]:
                    last = None
                    progress = 0
        if last is not None:
            now = pygame.time.get_ticks()
            progress = now - start_ts
            draw_panel(title, desc, progress/hold_ms_required)
            if progress >= hold_ms_required:
                mapping[label] = last[0]
                last = None
                progress = 0
                idx += 1
                # small debounce delay
                pygame.time.wait(200)
        pygame.time.wait(10)

    # Persist and apply
    _save_button_map(mapping)
    _apply_saved_button_map_if_any()
    return True

def set_pad_style_choice(choice: str) -> None:
    """Set or clear the user-selected controller layout.
    choice: 'auto', 'xbox', 'playstation', 'nintendo', 'generic'
    """
    global PAD_STYLE_USER_OVERRIDE, PAD_STYLE
    choice = (choice or "").strip().lower()
    if choice == "auto":
        PAD_STYLE_USER_OVERRIDE = None
        PAD_STYLE = detect_pad_style()
    elif choice in ("xbox", "playstation", "nintendo", "generic"):
        PAD_STYLE_USER_OVERRIDE = choice
        PAD_STYLE = choice
    else:
        # Ignore invalid, keep current
        return
    update_button_mapping()

# Keyboard hint mapping for visible prompts when no gamepad
KEYBOARD_HINT_MAP: Dict[str, str] = {
    "A": "Enter",
    "B": "Esc",
    "X": "X",
    "Y": "A",  # Select all
    "START": "Space",
    "LB": "PgUp",
    "RB": "PgDn",
    "BACK": "AltGr",
}
def _try_load(path: str):
    try:
        return pygame.image.load(path).convert_alpha()
    except Exception:
        return None


# UI images (logo, button icons) are kept on disk, so a launch loads them
# from there instead of downloading each one again. They are refreshed in
# the background, and a changed image shows from the next launch on.
UI_CACHE_DIR = "/userdata/system/add-ons/sbua_ui_cache"
_ui_cache_hits: set = set()
_ui_fresh: set = set()      # downloaded during this launch
_ui_cache_lock = threading.Lock()


def _ui_cache_path(url: str) -> str:
    return os.path.join(UI_CACHE_DIR, hashlib.md5(url.encode("utf-8")).hexdigest())


def _ui_download(url: str) -> bytes:
    """Download a UI image and store it in the cache. Raises on failure."""
    data = fetch_url_with_retry(
        url,
        headers={"User-Agent": "BUA-Icons"},
        timeout=5,
        retries=0  # No retries for icons - fail fast and try next fallback
    )
    path = _ui_cache_path(url)
    try:
        os.makedirs(UI_CACHE_DIR, exist_ok=True)
        tmp = f"{path}.{threading.get_ident()}.tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)  # readers see the old file or the new one, never half
        with _ui_cache_lock:
            _ui_fresh.add(url)
    except OSError:
        pass
    return data


def _ui_image_bytes(url: str) -> bytes:
    """The cached copy of a UI image if there is one, else download it."""
    try:
        with open(_ui_cache_path(url), "rb") as f:
            data = f.read()
        if data:
            with _ui_cache_lock:
                _ui_cache_hits.add(url)
            return data
    except OSError:
        pass
    return _ui_download(url)


def _ui_prefetch(urls: List[str]):
    """Get the images the UI is known to use at once, in parallel, so loading
    them one by one afterwards finds them on disk."""
    missing = [u for u in urls if not os.path.exists(_ui_cache_path(u))]
    if not missing:
        return
    from concurrent.futures import ThreadPoolExecutor

    def get(u):
        try:
            _ui_download(u)
        except Exception:
            pass
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(get, missing))


def _ui_refresh_cached():
    """Download again, in the background, the images this launch took from
    the cache, so changes in the repo reach the next launch."""
    def worker():
        with _ui_cache_lock:
            urls = list(_ui_cache_hits - _ui_fresh)
        from concurrent.futures import ThreadPoolExecutor

        def get(u):
            try:
                _ui_download(u)
            except Exception:
                pass
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(get, urls))
    threading.Thread(target=worker, daemon=True).start()


def _from_url(url: str | None, verbose: bool = False):
    """
    Load an image from URL, using the on-disk UI cache.
    Set verbose=True to print error messages (useful for critical resources).
    By default, errors are silent since this is often used with fallback URLs.
    """
    if not url:
        return None
    try:
        data = _ui_image_bytes(url)
        if verbose:
            print(f"[BUA] Successfully downloaded: {url}")
        return pygame.image.load(io.BytesIO(data)).convert_alpha()
    except Exception:
        # Silent failure - this is expected when trying multiple fallback URLs
        return None

def init_assets():
    global LOGO_SURF, WHEEL_SURF, BACKGROUND_SURF, BUTTON_ICONS
    LOGO_SURF = None
    WHEEL_SURF = None
    BUTTON_ICONS = {}
    if DEFAULT_BUTTONS_BASE_URL:
        _base = DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/"
        _ui_prefetch([_base + n for n in (
            "batocera-unofficial-addons.png", "batocera-unofficial-addons-wheel.png",
            "btn_A.png", "btn_B.png", "btn_X.png", "btn_Y.png",
            "btn_cro.png", "btn_cir.png", "btn_squ.png", "btn_tri.png",
            "play-button.png", "btn_sel.png", "btn_lb.png", "btn_rb.png",
        )])
    # Preferred watermark/background logo (try hosted first)
    if DEFAULT_BUTTONS_BASE_URL:
        remote_logo = _from_url(DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/batocera-unofficial-addons.png")
        if remote_logo is not None:
            LOGO_SURF = remote_logo
    if LOGO_SURF is None:
        logo_candidates = [
            os.path.join(os.sep, "images", "BatoceraUnofficialAddons.png"),
            os.path.join("images", "BatoceraUnofficialAddons.png"),
            os.path.join("assets", "logo.png"),
            "logo.png",
            os.path.join("assets", "images", "logo.png"),
            os.path.join("images", "batocera-unofficial-addons.png"),
        ]
        for p in logo_candidates:
            if os.path.exists(p):
                surf = _try_load(p)
                if surf is not None:
                    LOGO_SURF = surf
                    break

    # Top bar text-replacement (Wheel) image
    if DEFAULT_BUTTONS_BASE_URL:
        remote_wheel = _from_url(DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/batocera-unofficial-addons-wheel.png")
        if remote_wheel is not None:
            WHEEL_SURF = remote_wheel
    if WHEEL_SURF is None:
        wheel_candidates = [
            os.path.join(os.sep, "images", "BatoceraUnofficialAddons_Wheel.png"),
            os.path.join("images", "BatoceraUnofficialAddons_Wheel.png"),
            os.path.join("images", "batocera-unofficial-addons-wheel.png"),
        ]
        for p in wheel_candidates:
            if os.path.exists(p):
                surf = _try_load(p)
                if surf is not None:
                    WHEEL_SURF = surf
                    break

    # Optional ABXY icons
    # 1) Try explicit per-key hosted URLs
    for key in ("A", "B", "X", "Y"):
        if key in BUTTON_ICONS:
            continue
        env_url = os.environ.get(f"BUA_BTN_{key}_URL")
        surf = _from_url(env_url)
        if surf is not None:
            BUTTON_ICONS[key] = surf

    # 2) Try files if not provided by base64
    base_dirs = [
        os.path.join(os.sep, "images", "buttons"),
        os.path.join("images", "buttons"),
        os.path.join("assets", "buttons"),
        "images",
        "assets",
        os.curdir,
    ]
    name_patterns = [
        "btn_{k}.png",
        "button_{k}.png",
        "{k}.png",
        "abxy_{k}.png",
    ]
    for key in ("a", "b", "x", "y"):
        if key.upper() in BUTTON_ICONS:
            continue
        env_key = os.environ.get(f"BUA_BTN_{key.upper()}")
        surf = None
        if env_key and os.path.exists(env_key):
            surf = _try_load(env_key)
        if surf is None:
            for d in base_dirs:
                for pat in name_patterns:
                    p = os.path.join(d, pat.format(k=key))
                    if os.path.exists(p):
                        surf = _try_load(p)
                        if surf is not None:
                            break
                if surf is not None:
                    break
        if surf is not None:
            BUTTON_ICONS[key.upper()] = surf

    # 2b) Try a common hosted base URL if provided
    if DEFAULT_BUTTONS_BASE_URL:
        for key in ("a", "b", "x", "y"):
            kU = key.upper()
            if kU in BUTTON_ICONS:
                continue
            # include uppercase/hyphen variants preferred by the repo
            repo_names = [
                f"btn_{key.upper()}.png",
                f"btn-{key.upper()}.png",
            ]
            tried = repo_names + name_patterns
            for pat in tried:
                # pat may already be a full name
                if "{k}" in pat:
                    fname = pat.format(k=key)
                else:
                    fname = pat
                url = DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/" + fname
                surf = _from_url(url)
                if surf is not None:
                    BUTTON_ICONS[kU] = surf
                    break

    # Load PlayStation synonyms (CROSS/CIRCLE/SQUARE/TRIANGLE) from URLs/files
    ps_keys = ["CROSS", "CIRCLE", "SQUARE", "TRIANGLE"]
    # per-key URL
    for key in ps_keys:
        if key in BUTTON_ICONS:
            continue
        env_url = os.environ.get(f"BUA_BTN_{key}_URL")
        surf = _from_url(env_url)
        if surf is not None:
            BUTTON_ICONS[key] = surf
    # common base URL
    if DEFAULT_BUTTONS_BASE_URL:
        # Exact names from the provided repo
        direct_map = {
            "cross": "btn_cro.png",
            "circle": "btn_cir.png",
            "square": "btn_squ.png",
            "triangle": "btn_tri.png",
        }
        ps_name_patterns = [
            "ps_{k}.png",
            "playstation_{k}.png",
            "button_{k}.png",
        ]
        for key in ["cross", "circle", "square", "triangle"]:
            kU = key.upper()
            if kU in BUTTON_ICONS:
                continue
            # try exact repo filename first
            url = DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/" + direct_map[key]
            surf = _from_url(url)
            if surf is not None:
                BUTTON_ICONS[kU] = surf
                continue
            for pat in ps_name_patterns:
                url = DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/" + pat.format(k=key)
                surf = _from_url(url)
                if surf is not None:
                    BUTTON_ICONS[kU] = surf
                    break

    # 3) As a final fallback, procedurally draw simple ABXY icons
    def make_icon(fill_dir: str) -> pygame.Surface:
        size = 96
        surf = pygame.Surface((size, size), pygame.SRCALPHA)
        cx, cy = size // 2, size // 2
        r = size // 2 - 2
        # Diamond (rotated square)
        pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
        pygame.draw.polygon(surf, (255, 255, 255), pts)
        pygame.draw.polygon(surf, (0, 0, 0), pts, width=4)
        # Circle positions
        off = r - 22
        positions = {
            "Y": (cx, cy - off),
            "B": (cx + off, cy),
            "A": (cx, cy + off),
            "X": (cx - off, cy),
        }
        for k, (px, py) in positions.items():
            if k == fill_dir:
                pygame.draw.circle(surf, (0, 0, 0), (px, py), 14)
                pygame.draw.circle(surf, (0, 0, 0), (px, py), 14, width=2)
            else:
                pygame.draw.circle(surf, (0, 0, 0), (px, py), 14, width=3)
                pygame.draw.circle(surf, (255, 255, 255), (px, py), 13, width=0)
        return surf

    for key in ("A", "B", "X", "Y"):
        if key not in BUTTON_ICONS:
            BUTTON_ICONS[key] = make_icon(key)

    # Load Start/Play icon for Start button if available
    if "START" not in BUTTON_ICONS:
        # Try hosted play-button.png first
        play_url = DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/play-button.png" if DEFAULT_BUTTONS_BASE_URL else None
        start_surf = _from_url(play_url)
        if start_surf is None:
            # Look in local common paths
            for p in [
                os.path.join("images", "play-button.png"),
                os.path.join("assets", "play-button.png"),
                "play-button.png",
            ]:
                if os.path.exists(p):
                    start_surf = _try_load(p)
                    if start_surf is not None:
                        break
        if start_surf is not None:
            BUTTON_ICONS["START"] = start_surf

    # Load Back/Select icon if available (e.g., btn_sel.png on the hosted repo)
    if "BACK" not in BUTTON_ICONS:
        back_candidates = [
            "btn_sel.png",
            "select.png",
            "btn_back.png",
            "back.png",
        ]
        back_surf = None
        # Try hosted first
        if DEFAULT_BUTTONS_BASE_URL:
            for n in back_candidates:
                url = DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/" + n
                back_surf = _from_url(url)
                if back_surf is not None:
                    break
        # Local fallbacks
        if back_surf is None:
            for n in back_candidates:
                for p in [os.path.join("images", n), os.path.join("assets", n), n]:
                    if os.path.exists(p):
                        back_surf = _try_load(p)
                        if back_surf is not None:
                            break
                if back_surf is not None:
                    break
        if back_surf is not None:
            BUTTON_ICONS["BACK"] = back_surf

    # Load shoulder button icons (LB/RB) if available
    if "LB" not in BUTTON_ICONS or "RB" not in BUTTON_ICONS:
        def try_load_button(filename: str):
            # Try remote URL first
            if DEFAULT_BUTTONS_BASE_URL:
                url = DEFAULT_BUTTONS_BASE_URL.rstrip("/") + "/" + filename
                surf = _from_url(url)
                if surf is not None:
                    return surf
            # Local fallbacks
            for p in [os.path.join("images", filename), os.path.join("assets", filename), filename]:
                if os.path.exists(p):
                    s = _try_load(p)
                    if s is not None:
                        return s
            return None

        if "LB" not in BUTTON_ICONS:
            lb_surf = try_load_button("btn_lb.png")
            if lb_surf is not None:
                BUTTON_ICONS["LB"] = lb_surf
        if "RB" not in BUTTON_ICONS:
            rb_surf = try_load_button("btn_rb.png")
            if rb_surf is not None:
                BUTTON_ICONS["RB"] = rb_surf

    build_background()
    _ui_refresh_cached()


def build_background():
    """A dark vertical gradient in the theme's hue with a soft accent glow in
    the top-left corner, like a console dashboard."""
    global BACKGROUND_SURF
    surf = pygame.Surface((W, H)).convert()
    top, bottom = BG_TOP, BG
    for i in range(H):
        f = i / max(1, H - 1)
        color = tuple(int(top[c] + (bottom[c] - top[c]) * f) for c in range(3))
        pygame.draw.line(surf, color, (0, i), (W, i))
    # Drawn small and scaled up, so the glow comes out smooth and cheap
    glow_small = pygame.Surface((64, 36), pygame.SRCALPHA)
    for r in range(28, 0, -1):
        pygame.draw.circle(glow_small, (*ACCENT, int(5 * (28 - r) / 28) + 1), (8, 4), r)
    surf.blit(pygame.transform.smoothscale(glow_small, (W, H)), (0, 0))
    BACKGROUND_SURF = surf

def draw_background(surf):
    if BACKGROUND_SURF is not None:
        surf.blit(BACKGROUND_SURF, (0, 0))
    else:
        # Fallback if assets haven't loaded yet
        surf.fill(BG)

# Assets will be loaded during splash screen
# init_assets() - moved to play_splash_and_load()

# Handle window resizing (windowed mode only - safe for testing)
def handle_resize(new_w: int, new_h: int):
    if not os.environ.get("BUA_WINDOWED"):
        return
    global screen, W, H, UI_SCALE, FONT, FONT_SMALL, FONT_BIG, UI_FONTS
    # Safe for windowed mode - does not affect KMS/DRM
    screen = pygame.display.set_mode((new_w, new_h), pygame.RESIZABLE)
    W, H = screen.get_size()
    UI_SCALE = max(1.0, min(W / 1280.0, H / 720.0))
    FONT, FONT_SMALL, FONT_BIG = load_fonts()
    UI_FONTS = load_console_fonts()
    init_assets()

# Controller support
pygame.joystick.init()
JOYS = [pygame.joystick.Joystick(i) for i in range(pygame.joystick.get_count())]
for j in JOYS:
    j.init()
LAST_JOY_COUNT = pygame.joystick.get_count()

# Analog stick support for navigation (for arcade cabinets without dpad)
ANALOG_DEADZONE = 0.5  # Threshold for detecting stick movement
ANALOG_REPEAT_DELAY = 0.15  # Seconds between repeated inputs when holding stick
last_analog_vertical_time = 0.0  # Track timing for vertical stick movement
last_analog_horizontal_time = 0.0  # Track timing for horizontal stick movement
last_analog_vertical_state = 0  # -1 (up), 0 (neutral), 1 (down)
last_analog_horizontal_state = 0  # -1 (left), 0 (neutral), 1 (right)


def detect_pad_style() -> str:
    # If user picked a style in Settings, prefer that here
    if PAD_STYLE_USER_OVERRIDE in ("xbox", "playstation", "nintendo", "generic"):
        return PAD_STYLE_USER_OVERRIDE
    forced = os.environ.get("BUA_PAD_STYLE", "").strip().lower()
    if forced in ("xbox", "playstation", "nintendo", "generic"):
        return forced
    # Heuristic from connected joystick names
    try:
        if pygame.joystick.get_count() == 0:
            return "keyboard"
        names = []
        for i in range(pygame.joystick.get_count()):
            try:
                js = pygame.joystick.Joystick(i)
                nm = js.get_name() or ""
                names.append(nm.lower())
            except Exception:
                pass
        s = " ".join(names)
        if any(k in s for k in ["sony", "playstation", "dualsense", "dualshock", "ps4", "ps5"]):
            return "playstation"
        if any(k in s for k in ["xbox", "xinput", "microsoft", "360", "one", "series"]):
            return "xbox"
        if any(k in s for k in ["nintendo", "switch", "pro controller"]):
            return "nintendo"
    except Exception:
        pass
    return "keyboard" if pygame.joystick.get_count() == 0 else "xbox"


# Decide pad style (updates dynamically on connect/disconnect)
PAD_STYLE = detect_pad_style()
update_button_mapping()

def input_style_label() -> str:
    """Return a concise label of the current input device.
    - If a gamepad is connected: show its reported device name (first device).
    - If multiple pads: append "+N" for additional devices.
    - If no gamepad: show "Keyboard".
    """
    try:
        count = pygame.joystick.get_count()
        if count <= 0:
            return "Keyboard"
        name = JOYS[0].get_name() if JOYS else "Controller"
        name = name or "Controller"
        if count > 1:
            return f"{name} (+{count-1})"
        return name
    except Exception:
        return "Keyboard"


def process_analog_navigation(events) -> tuple:
    """
    Process analog stick events for navigation (supports arcade cabinets).
    Returns tuple: (vertical_movement, horizontal_movement)
    - vertical_movement: -1 (up), 0 (none), 1 (down)
    - horizontal_movement: -1 (left), 0 (none), 1 (right)

    Uses deadzone and repeat delay to prevent accidental inputs.
    """
    global last_analog_vertical_time, last_analog_horizontal_time
    global last_analog_vertical_state, last_analog_horizontal_state

    vertical = 0
    horizontal = 0
    current_time = pygame.time.get_ticks() / 1000.0

    for e in events:
        if e.type == pygame.JOYAXISMOTION:
            # Axis 0 = Left stick X (horizontal), Axis 1 = Left stick Y (vertical)
            if e.axis == 1:  # Vertical axis (left stick Y)
                if e.value < -ANALOG_DEADZONE:  # Up
                    new_state = -1
                elif e.value > ANALOG_DEADZONE:  # Down
                    new_state = 1
                else:
                    new_state = 0
                    last_analog_vertical_state = 0

                # Only trigger if state changed or enough time passed
                if new_state != 0:
                    if (new_state != last_analog_vertical_state or
                        current_time - last_analog_vertical_time >= ANALOG_REPEAT_DELAY):
                        vertical = new_state
                        last_analog_vertical_time = current_time
                        last_analog_vertical_state = new_state

            elif e.axis == 0:  # Horizontal axis (left stick X)
                if e.value < -ANALOG_DEADZONE:  # Left
                    new_state = -1
                elif e.value > ANALOG_DEADZONE:  # Right
                    new_state = 1
                else:
                    new_state = 0
                    last_analog_horizontal_state = 0

                # Only trigger if state changed or enough time passed
                if new_state != 0:
                    if (new_state != last_analog_horizontal_state or
                        current_time - last_analog_horizontal_time >= ANALOG_REPEAT_DELAY):
                        horizontal = new_state
                        last_analog_horizontal_time = current_time
                        last_analog_horizontal_state = new_state

    return (vertical, horizontal)


def draw_text(surf, text, font, color, pos):
    img = font.render(text, True, color)
    surf.blit(img, pos)


def split_long_word(word: str, width: int, font) -> List[str]:
    """Pieces of a word too wide for one line (a path, a URL), split after a
    slash where possible, else wherever the line is full."""
    pieces = []
    while word and font.size(word)[0] > width:
        cut = 1
        while cut < len(word) and font.size(word[:cut + 1])[0] <= width:
            cut += 1
        slash = word.rfind("/", 0, cut)
        if slash > 0:
            cut = slash + 1
        pieces.append(word[:cut])
        word = word[cut:]
    if word:
        pieces.append(word)
    return pieces


def wrap(text: str, width: int, font) -> List[str]:
    words = text.split()
    lines, line = [], ""
    for w in words:
        test = (line + " " + w).strip()
        if font.size(test)[0] <= width:
            line = test
        else:
            if line:
                lines.append(line)
            pieces = split_long_word(w, width, font)
            lines.extend(pieces[:-1])
            line = pieces[-1] if pieces else ""
    if line:
        lines.append(line)
    return lines


ICON_RENDER_CACHE: Dict[tuple, pygame.Surface] = {}


def _scale_and_style_icon(icon: pygame.Surface, w: int, h: int) -> pygame.Surface:
    """Scale icon and optionally invert colors for visibility.
    Uses cache keyed by (id(icon), w, h, mode).
    Control with env var BUA_ICON_INVERT: '0' (off), '1' (force), 'auto' (default).
    """
    mode = (os.environ.get("BUA_ICON_INVERT", "auto") or "auto").lower()
    key = (id(icon), w, h, mode)
    cached = ICON_RENDER_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        scaled = pygame.transform.smoothscale(icon, (w, h))
    except Exception:
        scaled = pygame.transform.scale(icon, (w, h))

    def avg_luma(s: pygame.Surface) -> float:
        # Sample every 2px to keep it fast and skip transparent pixels
        w_, h_ = s.get_size()
        total = 0
        count = 0
        for yy in range(0, h_, 2):
            for xx in range(0, w_, 2):
                r, g, b, a = s.get_at((xx, yy))
                if a < 10:
                    continue
                total += 0.2126 * r + 0.7152 * g + 0.0722 * b
                count += 1
        return (total / max(1, count)) if count else 255.0

    def invert_inplace(s: pygame.Surface) -> None:
        w_, h_ = s.get_size()
        s.lock()
        try:
            for yy in range(h_):
                for xx in range(w_):
                    r, g, b, a = s.get_at((xx, yy))
                    if a == 0:
                        continue
                    s.set_at((xx, yy), (255 - r, 255 - g, 255 - b, a))
        finally:
            s.unlock()

    if mode == "1" or mode == "true" or mode == "on":
        out = scaled.copy()
        invert_inplace(out)
        ICON_RENDER_CACHE[key] = out
        return out
    if mode == "auto":
        l = avg_luma(scaled)
        # If icon is dark (low luma), invert to brighten on dark background
        if l < 90.0:
            out = scaled.copy()
            invert_inplace(out)
            ICON_RENDER_CACHE[key] = out
            return out
    ICON_RENDER_CACHE[key] = scaled
    return scaled


def draw_hints_line(surf, hint_text: str, font, color, pos, sep_text: str = " | "):
    """Draw a hint line, replacing A/B/X/Y with icons when available.
    Accepts separators '|' or ',' and segments like 'A=toggle'.
    Returns the x where the line ends.
    """
    x, y = pos
    segments = [s.strip() for s in re.split(r"[|,]", hint_text) if s.strip()]
    # Layout tuning
    icon_label_gap = 8  # px between icon/keycap and label
    segment_gap_extra = 4  # extra px after separator
    for i, seg in enumerate(segments):
        seg_x = x
        if "=" in seg:
            key, label = seg.split("=", 1)
            key = key.strip().upper()
 
            raw_label = label.strip()
 
            def capfirst(s: str) -> str:
 
                return s[:1].upper() + s[1:] if s else s
 
            label = capfirst(raw_label)
            # Remap logical key to current controller style
            mapped = STYLE_ICON_MAP.get(PAD_STYLE, STYLE_ICON_MAP["generic"]).get(key, key)
            if key == "START":
                mapped = "START"
            icon = BUTTON_ICONS.get(mapped) or BUTTON_ICONS.get(key)
            # Keyboard style: draw keycaps instead of icons
            if PAD_STYLE == "keyboard":
                kb = KEYBOARD_HINT_MAP.get(key) or KEYBOARD_HINT_MAP.get(mapped)
                if kb:
                    # Support combos like Ctrl+A
                    tokens = [t.strip() for t in kb.split("+")]
                    for t_i, tok in enumerate(tokens):
                        # draw keycap
                        pad_x = 6
                        pad_y = 2
                        txt_img = font.render(tok, True, (30, 34, 42))  # dark on the light keycap
                        kw, kh = txt_img.get_width() + pad_x*2, txt_img.get_height() + pad_y*2
                        rect = pygame.Rect(x, y + (font.get_height() - kh)//2, kw, kh)
                        pygame.draw.rect(surf, (240, 243, 248), rect, border_radius=6)
                        pygame.draw.rect(surf, (120, 130, 150), rect, width=2, border_radius=6)
                        surf.blit(txt_img, (rect.x + pad_x, rect.y + pad_y))
                        x += kw
                        if t_i < len(tokens) - 1:
                            plus_img = font.render("+", True, color)
                            surf.blit(plus_img, (x + 4, y))
                            x += plus_img.get_width() + 8
                    if label:
                        # small gap before label text
                        x += icon_label_gap
                        img = font.render(label, True, color)
                        surf.blit(img, (x, y))
                        x += img.get_width()
                    _note_hint(surf, key, seg_x, x, y, font)
                    # done with this segment — draw separator here to keep spacing
                    if i < len(segments) - 1:
                        sep_img = font.render(sep_text, True, color)
                        surf.blit(sep_img, (x, y))
                        x += sep_img.get_width() + segment_gap_extra
                    continue
                # If no kb mapping, fall back to icon/text below
            combo = [BUTTON_ICONS.get(part.strip()) for part in key.split("+")] if "+" in key else []
            if combo and all(c is not None for c in combo):
                h = max(16, int(font.get_height() * 0.9))
                for c_i, c_icon in enumerate(combo):
                    w = max(1, int(c_icon.get_width() * (h / (c_icon.get_height() or 1))))
                    surf.blit(_scale_and_style_icon(c_icon, w, h), (x, y - (h - font.get_height()) // 2))
                    x += w
                    if c_i < len(combo) - 1:
                        plus_img = font.render("+", True, color)
                        surf.blit(plus_img, (x + 4, y))
                        x += plus_img.get_width() + 8
                x += icon_label_gap
                if label:
                    img = font.render(label, True, color)
                    surf.blit(img, (x, y))
                    x += img.get_width()
            elif icon is not None:
                # Preserve aspect ratio: scale by target height and derive width
                h = max(16, int(font.get_height() * 0.9))
                iw, ih = icon.get_width(), icon.get_height() or 1
                w = max(1, int(iw * (h / ih)))
                icon_s = _scale_and_style_icon(icon, w, h)
                surf.blit(icon_s, (x, y - (h - font.get_height()) // 2))
                x += w + icon_label_gap
                if label:
                    img = font.render(label, True, color)
                    surf.blit(img, (x, y))
                    x += img.get_width()
            else:
                txt = f"{key}={label}" if label else key
                img = font.render(txt, True, color)
                surf.blit(img, (x, y))
                x += img.get_width()
        else:
            img = font.render(seg, True, color)
            surf.blit(img, (x, y))
            x += img.get_width()
        if "=" in seg:
            _note_hint(surf, key, seg_x, x, y, font)
        if i < len(segments) - 1:
            sep_img = font.render(sep_text, True, color)
            surf.blit(sep_img, (x, y))
            x += sep_img.get_width() + segment_gap_extra
    return x

def draw_hints_block_right(surf, hint_text: str, font, color, pos, line_gap: int = 6):
    """Draw hints one per line, right-aligned to pos.x.
    Supports the same syntax as draw_hints_line for segments: 'A=Action | B=Back'.
    """
    rx, y = pos
    segments = [s.strip() for s in re.split(r"[|,]", hint_text) if s.strip()]

    def measure_and_draw(seg: str, draw: bool, y_draw: int) -> int:
        x_local = 0
        # Copy of single-segment rendering from draw_hints_line
        if "=" in seg:
            key, label = seg.split("=", 1)
            key = key.strip().upper()
            raw_label = label.strip()
            def capfirst(s: str) -> str:
                return s[:1].upper() + s[1:] if s else s
            label = capfirst(raw_label)
            mapped = STYLE_ICON_MAP.get(PAD_STYLE, STYLE_ICON_MAP["generic"]).get(key, key)
            if key == "START":
                mapped = "START"
            icon = BUTTON_ICONS.get(mapped) or BUTTON_ICONS.get(key)
            if PAD_STYLE == "keyboard":
                kb = KEYBOARD_HINT_MAP.get(key) or KEYBOARD_HINT_MAP.get(mapped)
                if kb:
                    tokens = [t.strip() for t in kb.split("+")]
                    for t_i, tok in enumerate(tokens):
                        txt_img = font.render(tok, True, (30, 34, 42))  # dark on the light keycap
                        kw, kh = txt_img.get_width() + 12, txt_img.get_height() + 4
                        if draw:
                            rect = pygame.Rect(rx - (kw + x_local), y_draw + (font.get_height() - kh)//2, kw, kh)
                            pygame.draw.rect(surf, (240,243,248), rect, border_radius=6)
                            pygame.draw.rect(surf, (120,130,150), rect, width=2, border_radius=6)
                            surf.blit(txt_img, (rect.x + 6, rect.y + 2))
                        x_local += kw
                        if t_i < len(tokens) - 1:
                            plus_img = font.render("+", True, color)
                            if draw:
                                surf.blit(plus_img, (rx - (x_local + plus_img.get_width() + 8), y_draw))
                            x_local += plus_img.get_width() + 8
                    if label:
                        img = font.render(label, True, color)
                        if draw:
                            surf.blit(img, (rx - (x_local + 8 + img.get_width()), y_draw))
                        x_local += 8 + img.get_width()
                    return x_local
            if icon is not None:
                h = max(16, int(font.get_height() * 0.9))
                iw, ih = icon.get_width(), icon.get_height() or 1
                w = max(1, int(iw * (h / ih)))
                if draw:
                    icon_s = _scale_and_style_icon(icon, w, h)
                    surf.blit(icon_s, (rx - (x_local + w), y_draw - (h - font.get_height()) // 2))
                x_local += w + 8
                if label:
                    img = font.render(label, True, color)
                    if draw:
                        surf.blit(img, (rx - (x_local + img.get_width()), y_draw))
                    x_local += img.get_width()
                return x_local
            # fallback text
            txt = f"{key}={label}" if label else key
            img = font.render(txt, True, color)
            if draw:
                surf.blit(img, (rx - (x_local + img.get_width()), y_draw))
            x_local += img.get_width()
            return x_local
        else:
            img = font.render(seg, True, color)
            if draw:
                surf.blit(img, (rx - img.get_width(), y_draw))
            return img.get_width()

    y_cursor = y
    for seg in segments:
        w = measure_and_draw(seg, False, y_cursor)
        measure_and_draw(seg, True, y_cursor)
        y_cursor += font.get_height() + line_gap


def draw_persistent_hints(surf) -> None:
    """Draw persistent hints - currently disabled as hints are shown inline on each screen."""
    pass

# ------------------------------
# Console-style UI components
# ------------------------------

# Monogram tile colours. Each app gets one from its name, so it keeps the
# same colour everywhere.
MONOGRAM_COLORS = [
    (64, 116, 214), (136, 92, 214), (206, 92, 138), (214, 118, 62),
    (40, 156, 136), (92, 148, 58), (190, 150, 36), (52, 138, 186),
]

# Home tile icons by English category name
HOME_ICONS = {
    "What's New": "star",
    "Emulators": "games",
    "Utilities": "toolbox",
    "System Utilities": "monitor",
    "Developer Tools": "code",
    "Docker Menu": "docker",
}


def fit_text(text: str, font, max_w: int) -> str:
    """Shorten text with an ellipsis so it fits in max_w pixels."""
    if font.size(text)[0] <= max_w:
        return text
    while text and font.size(text + "...")[0] > max_w:
        text = text[:-1]
    return text.rstrip() + "..."


def monogram_color(name: str):
    digest = hashlib.md5(name.encode("utf-8")).hexdigest()
    return MONOGRAM_COLORS[int(digest, 16) % len(MONOGRAM_COLORS)]


def monogram_text(name: str) -> str:
    """Two letters for an app tile: initials, or the start of a one-word name."""
    words = re.findall(r"[A-Za-z0-9]+", name)
    if not words:
        return name[:1].upper() or "?"
    if len(words) == 1:
        return words[0][:2].capitalize()
    return (words[0][0] + words[1][0]).upper()


def draw_tile(surf, rect, selected: bool = False, radius: int | None = None, fill=None, accent=None):
    """A raised rounded tile with a soft shadow; selected tiles are lighter and outlined."""
    radius = S(14) if radius is None else radius
    shadow = pygame.Surface(rect.size, pygame.SRCALPHA)
    pygame.draw.rect(shadow, (0, 0, 0, 110), shadow.get_rect(), border_radius=radius)
    surf.blit(shadow, rect.move(0, S(5)))
    pygame.draw.rect(surf, fill or (CARD_HI if selected else CARD), rect, border_radius=radius)
    if selected:
        pygame.draw.rect(surf, accent or ACCENT, rect, width=max(2, S(3)), border_radius=radius)


def draw_monogram(surf, rect, name: str, font):
    pygame.draw.rect(surf, monogram_color(name), rect, border_radius=max(4, rect.w // 5))
    img = font.render(monogram_text(name), True, (255, 255, 255))
    surf.blit(img, img.get_rect(center=rect.center))


# ------------------------------
# App logos
# ------------------------------
# BUA finds each app's logo: the one the app list names ("logo"), else an
# image its installer downloads, else the best-named image in its folder of
# the repo. Logos download in the
# background and are kept in LOGO_DIR; until one arrives, the app shows its
# monogram.

LOGO_DIR = "/userdata/system/add-ons/sbua_logos"  # SBUA's own: BUA's cache resolves against BUA's repo
LOGO_INDEX_FILE = os.path.join(LOGO_DIR, "index.json")
# Every image in the SBUA repo with its git hash, written to main by a
# workflow (.github/workflows/repo-images.yml). Read once per run, instead of
# asking the GitHub API for the repo's file list, and used to notice a saved
# logo that has changed in the repo (its hash changes).
REPO_IMAGES_URL = f"{BUA_BASE_URL}/app/repo-images.json"
# A logo from outside the SBUA repo can't be checked for changes: it is
# downloaded again after a week
LOGO_EXTERNAL_MAX_AGE = 7 * 24 * 3600
# Images that are not logos: key maps, controller pictures, backgrounds
LOGO_SKIP = re.compile(r"(key|joy|acima|abaixo|direita|esquerda|button|screenshot|controller|wallpaper|background|splash|(?<![a-z])hero(?![a-z]))", re.I)
# "hero" as a word of its own in a file name: celeste-hero.jpg, hero.png;
# not clonehero.png or heroic-logo.png
HERO_WORD = re.compile(r"(?<![a-z])hero(?![a-z])", re.I)

_logo_lock = threading.Lock()
_logo_index: Dict[str, str] = {}      # app -> logo file, or "" when none was found
_logo_meta: Dict[str, dict] = {}      # app -> {"url", "sha", "time"} of its saved logo
_logo_loaded = False
_logo_checked = False                 # saved logos checked against the repo this run
_logo_pending: List[str] = []
_logo_requested: set = set()
_logo_surfaces: Dict[tuple, pygame.Surface | None] = {}
_repo_image_list: Dict[str, str] | None = None   # repo path -> git hash, once per run
_logo_thread: threading.Thread | None = None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _load_logo_index():
    """Saved logos. Only logos found and still on disk are kept: "no logo" is
    never saved, so a logo added to the repo shows up the next time BUA
    starts. Logos from the repo are checked against its image list each run
    (_check_saved_logos); others are kept for a week."""
    global _logo_loaded
    _logo_loaded = True
    try:
        with open(LOGO_INDEX_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("schema") != 2:
            return  # an older index has no hashes: look every logo up again once
        now = time.time()
        for app, entry in data.get("apps", {}).items():
            if not isinstance(entry, dict):
                continue
            path = entry.get("file")
            if not path or not os.path.exists(path):
                continue
            if not entry.get("sha") and now - (entry.get("time") or 0) >= LOGO_EXTERNAL_MAX_AGE:
                continue
            _logo_index[app] = path
            _logo_meta[app] = {k: entry.get(k) for k in ("url", "sha", "time")}
    except Exception:
        pass


def _save_logo_index():
    try:
        os.makedirs(LOGO_DIR, exist_ok=True)
        with _logo_lock:
            data = {"schema": 2,
                    "apps": {k: dict(_logo_meta.get(k, {}), file=v)
                             for k, v in _logo_index.items() if v}}
        tmp = LOGO_INDEX_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, LOGO_INDEX_FILE)
    except Exception as e:
        print(f"[BUA] Could not save logo index: {e}")


def _app_folder(app: str) -> str | None:
    m = re.search(r"KevoBato/sbua/(?:raw/refs/heads/main|raw/main|refs/heads/main|main)/([^/\s]+)/", APPS.get(app, ""))
    return m.group(1) if m else None


def _script_slug(app: str) -> str:
    """The installer script's name, e.g. "dka" for .../windows/dka.sh."""
    m = re.search(r"/([^/\s]+)\.sh\b", APPS.get(app, ""))
    return _slug(m.group(1)) if m else ""


def _skip_image(name: str) -> bool:
    """Key maps, controller pictures, backgrounds... A name with "logo" in it
    is still a logo ("Stremio-logo-dark-background.png")."""
    return bool(LOGO_SKIP.search(name)) and "logo" not in name.lower()


def _image_core(name: str) -> str:
    """A file name without its extension and the words logo/icon/thumb/marquee."""
    return re.sub(r"(logo|icon|thumb|marquee)", "", _slug(name.rsplit(".", 1)[0]))


def _image_named(name: str, app: str) -> bool:
    """Whether an image file is named after the app, or after its installer
    script (windows/extra/dka.png for windows/dka.sh)."""
    core, app_slug, script = _image_core(name), _slug(app), _script_slug(app)
    if len(core) < 3:
        return False
    return core in app_slug or app_slug in core or (len(script) >= 3 and core == script)


def _logo_score(path: str) -> int:
    """How much an image path looks like a logo; 0 means not at all."""
    low = path.lower()
    return 3 if "logo" in low else 2 if "icon" in low else 1 if "thumb" in low else 0


def _explicit_logo_url(app: str) -> str | None:
    """extra/<add-on>-logo.png, named after the add-on: the add-on's own
    (transparent) logo, used ahead of any image its installer names."""
    folder = _app_folder(app)
    if not folder:
        return None
    for path in _repo_images():
        if not path.startswith(folder + "/extra/"):
            continue
        name = path.rsplit("/", 1)[-1]
        if name.lower().endswith("-logo.png") and _image_named(name, app):
            return f"{BUA_BASE_URL}/{urllib.parse.quote(path)}"
    return None


def _listed_logo_url(app: str) -> str | None:
    """The logo the app list names for the app, if any."""
    return LOGO_URLS.get(app)


_installer_sources: Dict[str, str] = {}


def _installer_logo_url(app: str, last_resort: bool = False) -> str | None:
    """The logo or icon image the app's installer downloads, if it names one.
    An image named neither logo/icon/thumb nor after the app (often a
    screenshot) is only returned as a last resort, after the repo folder."""
    m = re.search(r"https?://\S+?\.sh\b", APPS.get(app, ""))
    if not m:
        return None
    if m.group(0) not in _installer_sources:
        _installer_sources[m.group(0)] = fetch_url_with_retry(
            m.group(0), {"User-Agent": "BUA"}, timeout=8, retries=1).decode("utf-8", "replace")
    src = _installer_sources[m.group(0)]
    # Fill in shell variables such as ${APPNAME,,} from the script's own assignments
    shell_vars = dict(re.findall(r'^\s*([A-Za-z_]\w*)="?([^"\s$]+)"?\s*$', src, re.M))

    def expand(url: str) -> str:
        url = re.sub(r"\$\{(\w+),,\}", lambda v: shell_vars.get(v.group(1), "$").lower(), url)
        return re.sub(r"\$\{(\w+)\}|\$(\w+)", lambda v: shell_vars.get(v.group(1) or v.group(2), "$"), url)

    best, best_rank = None, None
    for url in re.findall(r"https?://[^\s\"'<>()]+?\.(?:png|jpe?g)\b", src, re.I):
        url = expand(url)
        if "$" in url:
            continue
        # A GitHub page link (/blob/) to the file itself (/raw/)
        url = re.sub(r"^(https?://github\.com/[^/]+/[^/]+)/blob/", r"\1/raw/", url)
        path = urllib.parse.urlparse(url).path
        name = urllib.parse.unquote(path.rsplit("/", 1)[-1])
        if _skip_image(name):
            continue
        if LOGO_SKIP.search(name):
            rank = (0, False)  # a logo on a background or the like: last resort
        else:
            rank = (_logo_score(path.replace("batocera-unofficial-addons", "")), _image_named(name, app))
        if best_rank is None or rank > best_rank:
            best, best_rank = url, rank
    if best_rank is None or (best_rank == (0, False) and not last_resort):
        return None
    return best


def _repo_image_hashes() -> Dict[str, str]:
    """Every image in the BUA repo with its git hash (app/repo-images.json on
    main), downloaded once per run. Raises when it can't be downloaded."""
    global _repo_image_list
    if _repo_image_list is None:
        data = json.loads(fetch_url_with_retry(
            REPO_IMAGES_URL, {"User-Agent": "BUA", "Cache-Control": "no-cache"}, timeout=10))
        images = data.get("images") if isinstance(data, dict) else None
        if not isinstance(images, dict):
            raise ValueError("repo-images.json has no image list")
        _repo_image_list = {str(p): str(h) for p, h in images.items()}
    return _repo_image_list


def _repo_images() -> List[str]:
    """Paths of every PNG/JPEG/WebP in the repo."""
    return [p for p in _repo_image_hashes() if re.search(r"\.(png|jpe?g|webp)$", p, re.I)]


_REPO_FILE_URL = re.compile(
    r"^https://(?:raw\.githubusercontent\.com/KevoBato/sbua"
    r"|github\.com/KevoBato/sbua/raw)"
    r"/(?:refs/heads/)?main/([^?#]+)")


def _repo_path(url: str) -> str | None:
    """The repo path of a file URL on SBUA's main branch, else None."""
    m = _REPO_FILE_URL.match(url or "")
    return urllib.parse.unquote(m.group(1)) if m else None


def _logo_hash(url: str) -> str | None:
    """The repo's git hash for a logo URL on BUA's main branch; None for
    logos from elsewhere, or when the image list can't be downloaded."""
    path = _repo_path(url)
    if not path:
        return None
    try:
        return _repo_image_hashes().get(path)
    except Exception:
        return None


def _preferred_art_url(key: str) -> str | None:
    """The art the app list or repo now names first for a logo (key: app) or
    banner (key: hero:app): a listed URL, extra/<add-on>-logo.png, or a
    -hero image. None when only a slower lookup (the installer) would tell."""
    try:
        if key.startswith(HERO_PREFIX):
            app = key[len(HERO_PREFIX):]
            return HERO_URLS.get(app) or _repo_hero_url(app)
        return _listed_logo_url(key) or _explicit_logo_url(key)
    except Exception:
        return None


def _check_saved_logos():
    """Forget saved logos from the repo whose image has changed or gone since
    they were downloaded, or that a better one has replaced (a -logo.png or
    -hero image added after an icon was saved), so they are downloaded again.
    Without the image list (offline) the saved logos are kept."""
    try:
        hashes = _repo_image_hashes()
    except Exception as e:
        print(f"[BUA] Could not check saved logos: {e}")
        return
    changed = []
    with _logo_lock:
        for app, meta in list(_logo_meta.items()):
            path = _repo_path(meta.get("url") or "")
            better = _preferred_art_url(app)
            if (path and hashes.get(path) != meta.get("sha")) or (better and better != meta.get("url")):
                changed.append(app)
                _logo_index.pop(app, None)
                _logo_meta.pop(app, None)
                _logo_requested.discard(app)
    if changed:
        print(f"[BUA] Logos changed in the repo, downloading again: {', '.join(changed)}")
        _save_logo_index()


def _repo_logo_url(app: str) -> str | None:
    """The best-named image in the app's folder. In a folder several apps
    share, the file name must also match the app's name."""
    folder = _app_folder(app)
    if not folder:
        return None
    shared = sum(1 for k in APPS if _app_folder(k) == folder) > 1
    best, best_score = None, 0
    for path in _repo_images():
        if not path.startswith(folder + "/"):
            continue
        name = path.rsplit("/", 1)[-1]
        base = name.rsplit(".", 1)[0]
        if _skip_image(base):
            continue
        named = _image_named(name, app)
        # A plain logo.png / icon.png is the folder's own, fine for all its apps
        generic = _image_core(name) == ""
        if shared and not (named or generic):
            continue
        score = 4 * named + _logo_score(base) + ("/extra/" in path) - ("marquee" in base.lower())
        if score > best_score:
            best, best_score = path, score
    return f"{BUA_BASE_URL}/{urllib.parse.quote(best)}" if best else None


def _download_logo(url: str) -> str:
    data = fetch_url_with_retry(url, {"User-Agent": "BUA"}, timeout=10, retries=0)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        ext = ".png"
    elif data[:3] == b"\xff\xd8\xff":
        ext = ".jpg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ext = ".webp"
    elif data[:4] == b"GIF8":
        ext = ".gif"
    else:
        return ""
    os.makedirs(LOGO_DIR, exist_ok=True)
    path = os.path.join(LOGO_DIR, hashlib.md5(url.encode("utf-8")).hexdigest() + ext)
    with open(path, "wb") as f:
        f.write(data)
    return path


HERO_PREFIX = "hero:"  # heroes share the logo index and worker under this key


def _repo_hero_url(app: str) -> str | None:
    """An image with "hero" in its name in the app's folder (/extra first).
    In a folder several apps share, the name must also match the app's."""
    folder = _app_folder(app)
    if not folder:
        return None
    shared = sum(1 for k in APPS if _app_folder(k) == folder) > 1
    best, best_score = None, 0
    for path in _repo_images():
        if not path.startswith(folder + "/"):
            continue
        name = path.rsplit("/", 1)[-1]
        if not HERO_WORD.search(name):
            continue
        named = _image_named(HERO_WORD.sub("", name), app)
        if shared and not named:
            continue
        score = 1 + 4 * named + ("/extra/" in path)
        if score > best_score:
            best, best_score = path, score
    return f"{BUA_BASE_URL}/{urllib.parse.quote(best)}" if best else None


def _find_hero(app: str) -> Tuple[str, str | None]:
    """Download the app's hero and return its file and URL, or ("", None)
    when it has none. Like _find_logo, a failed download raises so it is
    tried again later."""
    failed = None
    for url in (HERO_URLS.get(app), _repo_hero_url(app)):
        if not url:
            continue
        try:
            path = _download_logo(url)
        except urllib.error.HTTPError as e:
            path, failed = "", e
        if path:
            return path, url
    if failed is not None:
        raise failed
    return "", None


def _find_logo(app: str) -> Tuple[str, str | None]:
    """Download the app's logo and return its file and URL, or ("", None)
    when there is none.
    A logo the app list or installer names that turns out missing or not an
    image falls back to the next way of finding one. If one failed to
    download and nothing else turned up, this raises instead of returning "",
    so the app is looked up again next time rather than remembered as having
    no logo (a file just added can 404 for a while)."""
    failed = None
    for finder in (_listed_logo_url, _explicit_logo_url, _installer_logo_url, _repo_logo_url,
                   lambda a: _installer_logo_url(a, last_resort=True)):
        url = finder(app)
        if not url:
            continue
        try:
            path = _download_logo(url)
        except urllib.error.HTTPError as e:
            path, failed = "", e
        if path:
            return path, url
    if failed is not None:
        raise failed
    return "", None


def _logo_worker():
    global _logo_checked
    if not _logo_checked:
        _logo_checked = True
        _check_saved_logos()
    while True:
        with _logo_lock:
            # Newest request first: that's what is on screen now
            app = _logo_pending.pop() if _logo_pending else None
        if app is None:
            return
        try:
            if app.startswith(HERO_PREFIX):
                path, url = _find_hero(app[len(HERO_PREFIX):])
            else:
                path, url = _find_logo(app)
        except Exception as e:
            # Probably offline: guess again next time BUA starts
            print(f"[BUA] No logo for {app} yet: {e}")
            continue
        meta = {"url": url, "sha": _logo_hash(url), "time": time.time()} if path else None
        with _logo_lock:
            _logo_index[app] = path
            if meta:
                _logo_meta[app] = meta
        if path:
            _save_logo_index()


def _art_file(key: str) -> str | None:
    """The downloaded file for a logo (key: app) or hero (key: hero:app),
    asking the worker for it the first time; None until it is known, ""
    when there is none."""
    global _logo_thread
    if not _logo_loaded:
        _load_logo_index()
    path = _logo_index.get(key)
    wanted = path is None and key not in _logo_requested
    if wanted:
        _logo_requested.add(key)
        with _logo_lock:
            _logo_pending.append(key)
    # The worker also checks saved logos against the repo, once per run
    if (wanted or not _logo_checked) and (_logo_thread is None or not _logo_thread.is_alive()):
        _logo_thread = threading.Thread(target=_logo_worker, daemon=True)
        _logo_thread.start()
    return path


def app_hero(app: str, size: Tuple[int, int], radius: int = 0):
    """The app's hero cropped to cover a box (w, h), with rounded corners,
    or None while it is unknown, downloading, or missing."""
    path = _art_file(HERO_PREFIX + app)
    if not path:
        return None
    key = (HERO_PREFIX + app, path, (_logo_meta.get(HERO_PREFIX + app) or {}).get("sha"), size, radius)
    if key not in _logo_surfaces:
        try:
            img = pygame.image.load(path).convert_alpha()
            w, h = size
            scale = max(w / img.get_width(), h / img.get_height())
            img = pygame.transform.smoothscale(img, (max(w, int(img.get_width() * scale) + 1),
                                                     max(h, int(img.get_height() * scale) + 1)))
            cover = pygame.Surface((w, h), pygame.SRCALPHA)
            cover.blit(img, ((w - img.get_width()) // 2, (h - img.get_height()) // 2))
            if radius:
                mask = pygame.Surface((w, h), pygame.SRCALPHA)
                pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=radius)
                cover.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
            _logo_surfaces[key] = cover
        except Exception:
            _logo_surfaces[key] = None
    return _logo_surfaces[key]


def app_logo(app: str, box: Tuple[int, int]):
    """The app's logo scaled to fit a box (w, h), or None while it is
    unknown, downloading, or missing."""
    path = _art_file(app)
    if not path:
        return None
    # The hash is in the key: a logo downloaded again into the same file
    # after a change in the repo is loaded again
    key = (app, path, (_logo_meta.get(app) or {}).get("sha"), box)
    if key not in _logo_surfaces:
        try:
            img = pygame.image.load(path).convert_alpha()
            scale = min(box[0] / img.get_width(), box[1] / img.get_height())
            _logo_surfaces[key] = pygame.transform.smoothscale(
                img, (max(1, int(img.get_width() * scale)), max(1, int(img.get_height() * scale))))
        except Exception:
            _logo_surfaces[key] = None
    return _logo_surfaces[key]


def draw_app_icon(surf, rect, key: str, font, align_left: bool = False):
    """The app's logo on a dark rounded panel filling rect, or, until a logo
    is found, its monogram as a square (centred, or at the left of rect)."""
    side = min(rect.w, rect.h)
    pad = max(4, side // 10)
    logo = app_logo(key, (rect.w - 2 * pad, rect.h - 2 * pad))
    if logo is None:
        square = pygame.Rect(0, 0, side, side)
        if align_left:
            square.midleft = rect.midleft
        else:
            square.center = rect.center
        draw_monogram(surf, square, key, font)
        return
    pygame.draw.rect(surf, LOGO_PANEL, rect, border_radius=max(4, side // 5))
    surf.blit(logo, logo.get_rect(center=rect.center))


def draw_check_badge(surf, center, radius: int, fill):
    """A filled circle with a tick, for installed or selected apps. White,
    or dark on a light theme's accent."""
    pygame.draw.circle(surf, fill, center, radius)
    cx, cy = center
    w = max(2, radius // 4)
    pts = [(cx - radius * 0.45, cy), (cx - radius * 0.1, cy + radius * 0.35), (cx + radius * 0.5, cy - radius * 0.35)]
    tick = ON_ACCENT if tuple(fill) == tuple(ACCENT) and _luminance(ACCENT) > 0.4 else (255, 255, 255)
    pygame.draw.lines(surf, tick, False, [(int(x), int(y)) for x, y in pts], w)


def draw_cross_badge(surf, center, radius: int, fill):
    """A filled circle with a white cross, for failed installs."""
    pygame.draw.circle(surf, fill, center, radius)
    cx, cy = center
    a = int(radius * 0.4)
    w = max(2, radius // 4)
    pygame.draw.line(surf, (255, 255, 255), (cx - a, cy - a), (cx + a, cy + a), w)
    pygame.draw.line(surf, (255, 255, 255), (cx + a, cy - a), (cx - a, cy + a), w)


def draw_spinner(surf, center, radius: int, color):
    """A rotating arc; call every frame."""
    rect = pygame.Rect(0, 0, 2 * radius, 2 * radius)
    rect.center = center
    angle = (pygame.time.get_ticks() / 1000.0) * 6.0
    pygame.draw.arc(surf, color, rect, angle, angle + 4.2, max(2, radius // 4))


def draw_chip(surf, text: str, font, pos, fg, bg):
    """A small rounded label; returns its rect."""
    img = font.render(text, True, fg)
    rect = pygame.Rect(pos[0], pos[1], img.get_width() + S(20), img.get_height() + S(8))
    pygame.draw.rect(surf, bg, rect, border_radius=rect.h // 2)
    surf.blit(img, (rect.x + S(10), rect.y + S(4)))
    return rect


_ICON_CACHE: Dict[tuple, pygame.Surface] = {}
ICON_SUPERSAMPLE = 4


def draw_icon(surf, kind: str, center, size: int, color):
    """Simple line icons drawn with pygame, so no image files are needed.
    Each is drawn at 4x and scaled down smoothly, so its edges are
    anti-aliased, and kept for reuse."""
    key = (kind, int(size), tuple(color))
    img = _ICON_CACHE.get(key)
    if img is None:
        ss = ICON_SUPERSAMPLE
        big = max(8, int(size * 1.5)) * ss
        canvas = pygame.Surface((big, big), pygame.SRCALPHA)
        _draw_icon_shape(canvas, kind, (big // 2, big // 2), int(size) * ss, color)
        img = pygame.transform.smoothscale(canvas, (big // ss, big // ss))
        if len(_ICON_CACHE) > 512:
            _ICON_CACHE.clear()
        _ICON_CACHE[key] = img
    surf.blit(img, img.get_rect(center=(int(center[0]), int(center[1]))))


def _arc_band(surf, color, center, radius: float, start_deg: float, end_deg: float, width: float,
              round_caps: bool = True):
    """A thick arc as one filled shape (pygame's own thick arc leaves gaps),
    from start_deg to end_deg counter-clockwise, 0 degrees pointing right."""
    cx, cy = center
    steps = max(12, int(abs(end_deg - start_deg) / 4))
    outer, inner = [], []
    for k in range(steps + 1):
        a = math.radians(start_deg + (end_deg - start_deg) * k / steps)
        outer.append((cx + (radius + width / 2) * math.cos(a), cy - (radius + width / 2) * math.sin(a)))
        inner.append((cx + (radius - width / 2) * math.cos(a), cy - (radius - width / 2) * math.sin(a)))
    pygame.draw.polygon(surf, color, outer + inner[::-1])
    if round_caps:
        for deg in (start_deg, end_deg):
            a = math.radians(deg)
            pygame.draw.circle(surf, color, (cx + radius * math.cos(a), cy - radius * math.sin(a)), width / 2)


def _round_line(surf, color, a, b, width: float):
    """A thick line with rounded ends."""
    pygame.draw.line(surf, color, a, b, max(1, int(width)))
    for p in (a, b):
        pygame.draw.circle(surf, color, p, width / 2)


def _poly_line(surf, color, pts, width: float, closed: bool = False):
    """Thick connected lines with rounded joins and ends."""
    seq = list(pts) + [pts[0]] if closed else list(pts)
    for a, b in zip(seq, seq[1:]):
        _round_line(surf, color, a, b, width)


def _draw_icon_shape(surf, kind: str, center, size: int, color):
    cx, cy = center
    half = size / 2
    w = max(2, size // 12)

    def P(x, y):
        return (int(cx + x * half), int(cy + y * half))

    if kind == "games":
        body = pygame.Rect(0, 0, int(size * 0.92), int(size * 0.54))
        body.center = (cx, cy)
        pygame.draw.rect(surf, color, body, width=w, border_radius=int(size * 0.24))
        dx, dy = P(-0.46, 0)
        a = int(size * 0.11)
        pygame.draw.line(surf, color, (dx - a, dy), (dx + a, dy), w)
        pygame.draw.line(surf, color, (dx, dy - a), (dx, dy + a), w)
        for bx, by in ((0.36, -0.08), (0.52, 0.08)):
            pygame.draw.circle(surf, color, P(bx, by), max(2, int(size * 0.055)))
    elif kind == "star":
        pts = []
        for k in range(10):
            r = 0.82 if k % 2 == 0 else 0.36
            a = math.radians(-90 + k * 36)
            pts.append(P(r * math.cos(a), r * math.sin(a) + 0.06))
        pygame.draw.polygon(surf, color, pts, w)
        for q in pts:
            pygame.draw.circle(surf, color, q, max(1, w // 2))
    elif kind == "windows":
        gap = max(2, int(size * 0.07))
        q = int(size * 0.34)
        for ix in (-1, 1):
            for iy in (-1, 1):
                r = pygame.Rect(0, 0, q, q)
                r.center = (cx + ix * (q + gap) // 2, cy + iy * (q + gap) // 2)
                pygame.draw.rect(surf, color, r, border_radius=max(1, int(size * 0.04)))
    elif kind == "toolbox":
        box = pygame.Rect(0, 0, int(size * 0.88), int(size * 0.52))
        box.midbottom = (cx, cy + int(size * 0.34))
        pygame.draw.rect(surf, color, box, width=w, border_radius=int(size * 0.07))
        handle = pygame.Rect(0, 0, int(size * 0.36), int(size * 0.22))
        handle.midbottom = (cx, box.top + w)
        pygame.draw.rect(surf, color, handle, width=w, border_radius=int(size * 0.05))
        mid = box.top + box.h // 3
        pygame.draw.line(surf, color, (box.left, mid), (box.right - 1, mid), w)
    elif kind == "monitor":
        scr = pygame.Rect(0, 0, int(size * 0.9), int(size * 0.58))
        scr.midtop = (cx, cy - int(size * 0.38))
        pygame.draw.rect(surf, color, scr, width=w, border_radius=int(size * 0.06))
        foot = scr.bottom + int(size * 0.16)
        pygame.draw.line(surf, color, (cx, scr.bottom), (cx, foot), w)
        pygame.draw.line(surf, color, (cx - int(size * 0.22), foot), (cx + int(size * 0.22), foot), w)
    elif kind == "code":
        for sign in (-1, 1):
            pygame.draw.lines(surf, color, False, [P(sign * 0.32, -0.34), P(sign * 0.7, 0), P(sign * 0.32, 0.34)], w)
        pygame.draw.line(surf, color, P(0.14, -0.44), P(-0.14, 0.44), w)
    elif kind == "docker":
        q = int(size * 0.24)
        gap = max(2, int(size * 0.06))
        bw = max(2, w - 1)
        for ix in (-1, 0, 1):
            r = pygame.Rect(0, 0, q, q)
            r.center = (cx + ix * (q + gap), cy + (q + gap) // 2)
            pygame.draw.rect(surf, color, r, width=bw, border_radius=max(1, q // 6))
        for ix in (-0.5, 0.5):
            r = pygame.Rect(0, 0, q, q)
            r.center = (int(cx + ix * (q + gap)), cy - (q + gap) // 2)
            pygame.draw.rect(surf, color, r, width=bw, border_radius=max(1, q // 6))
    elif kind == "wine":
        # A labelled bottle tipped up at the top left, pouring a stream
        # straight down into a wine glass at the bottom right
        lw = size * 0.075
        u = size * 0.7                      # the bottle's length
        tilt = math.radians(115)            # neck pointing down-right
        bx, by = cx - size * 0.1, cy - size * 0.21  # the bottle's centre

        def bottle(inset):
            """The bottle's outline, upright and centred on 0, shrunk by inset."""
            nw, bw = 0.095 * u - inset, 0.26 * u - inset
            top, neck_end, body_top = -0.47 * u + inset, -0.2 * u, 0.0
            bottom, rad = 0.47 * u - inset, 0.07 * u
            right = [(nw, top), (nw, neck_end)]
            for i in range(1, 13):          # shoulder: a smooth S from neck to body
                t = i / 12
                right.append((nw + (bw - nw) * t * t * (3 - 2 * t), neck_end + (body_top - neck_end) * t))
            right.append((bw, bottom - rad))
            for i in range(1, 7):           # rounded bottom corner
                a = math.radians(15 * i)
                right.append((bw - rad + rad * math.cos(a), bottom - rad + rad * math.sin(a)))
            return right + [(-x, y) for x, y in reversed(right)]

        def placed(pts):
            c, s = math.cos(tilt), math.sin(tilt)
            return [(bx + x * c - y * s, by + x * s + y * c) for x, y in pts]

        # Filled, then the inset shape cut out: a clean outline with smooth corners
        pygame.draw.polygon(surf, color, placed(bottle(0)))
        pygame.draw.polygon(surf, (0, 0, 0, 0), placed(bottle(lw)))
        label = [(-0.17 * u, 0.1 * u), (0.17 * u, 0.1 * u), (0.17 * u, 0.3 * u), (-0.17 * u, 0.3 * u)]
        pygame.draw.polygon(surf, color, placed(label))
        mouth = placed([(0, -0.47 * u)])[0]
        # The glass: a bowl with wine in its lower half, a stem and a foot
        gx, gy, r = cx + size * 0.25, cy + size * 0.14, size * 0.13
        rim = gy - size * 0.1
        _arc_band(surf, color, (gx, gy), r, 180, 360, lw)
        _round_line(surf, color, (gx - r, gy), (gx - r - size * 0.01, rim), lw)
        _round_line(surf, color, (gx + r, gy), (gx + r + size * 0.01, rim), lw)
        pygame.draw.polygon(surf, color, [
            (gx + (r - lw / 2) * math.cos(math.radians(a)), gy + size * 0.01 - (r - lw / 2) * math.sin(math.radians(a)))
            for a in range(180, 361, 6)])
        _round_line(surf, color, (gx, gy + r), (gx, cy + size * 0.42), lw)
        _round_line(surf, color, (gx - size * 0.11, cy + size * 0.44), (gx + size * 0.11, cy + size * 0.44), lw)
        # The pour
        x = mouth[0] + size * 0.015
        _round_line(surf, color, (x, mouth[1] + size * 0.08), (x, gy - size * 0.03), lw * 0.7)
    elif kind == "update":
        # A circular arrow: an open ring with its head pointing into the gap
        rad = size * 0.34
        lw = size * 0.1
        head = 35  # degrees: where the arrowhead sits (upper right)
        _arc_band(surf, color, (cx, cy), rad, head + 12, head + 300, lw)
        th = math.radians(head)
        px, py = cx + rad * math.cos(th), cy - rad * math.sin(th)
        tx, ty = math.sin(th), math.cos(th)    # clockwise along the ring
        nx, ny = math.cos(th), -math.sin(th)   # outwards
        hl, hw = size * 0.2, size * 0.17
        pygame.draw.polygon(surf, color, [
            (px + tx * hl * 0.55, py + ty * hl * 0.55),
            (px - tx * hl * 0.45 + nx * hw, py - ty * hl * 0.45 + ny * hw),
            (px - tx * hl * 0.45 - nx * hw, py - ty * hl * 0.45 - ny * hw),
        ])
    elif kind == "gear":
        # Settings as three sliders, each knob at a different place
        lw = size * 0.09
        r = size * 0.095
        x0, x1 = cx - size * 0.38, cx + size * 0.38
        for dy, knob in ((-0.3, 0.18), (0.0, -0.2), (0.3, 0.06)):
            y = cy + dy * size
            kx = cx + knob * size
            _round_line(surf, color, (x0, y), (kx - r - lw * 0.6, y), lw)
            _round_line(surf, color, (kx + r + lw * 0.6, y), (x1, y), lw)
            _arc_band(surf, color, (kx, y), r, 0, 360, lw, round_caps=False)
    elif kind == "doctor":
        # A heart with a pulse line through it
        lw = size * 0.085
        sc = size * 0.028
        heart = []
        for k in range(90):
            t = 2 * math.pi * k / 90
            x = 16 * math.sin(t) ** 3
            y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
            heart.append((cx + x * sc, cy - y * sc - size * 0.04))
        _poly_line(surf, color, heart, lw, closed=True)
        pulse = [(-0.5, 0), (-0.2, 0), (-0.09, -0.22), (0.05, 0.2), (0.15, -0.06), (0.2, 0), (0.5, 0)]
        pulse = [(cx + x * size, cy + size * 0.02 + y * size) for x, y in pulse]
        # Clear a gap around the pulse line where it crosses the heart
        # (this draws on draw_icon's own transparent canvas)
        _poly_line(surf, (0, 0, 0, 0), pulse, lw * 2.6)
        _poly_line(surf, color, pulse, lw)
    elif kind == "power":
        # The power symbol: a ring open at the top, and a stem through the gap
        lw = size * 0.1
        _arc_band(surf, color, (cx, cy + size * 0.04), size * 0.36, 125, 415, lw)
        _round_line(surf, color, (cx, cy - size * 0.44), (cx, cy - size * 0.02), lw)
    elif kind == "globe":
        radius = int(size * 0.42)
        pygame.draw.circle(surf, color, (cx, cy), radius, w)
        meridian = pygame.Rect(0, 0, radius, 2 * radius)
        meridian.center = (cx, cy)
        pygame.draw.ellipse(surf, color, meridian, w)
        pygame.draw.line(surf, color, (cx - radius, cy), (cx + radius, cy), w)
    elif kind == "trash":
        can = pygame.Rect(0, 0, int(size * 0.56), int(size * 0.62))
        can.midtop = (cx, cy - int(size * 0.24))
        pygame.draw.rect(surf, color, can, width=w, border_radius=int(size * 0.06))
        lid_y = can.top - int(size * 0.06)
        pygame.draw.line(surf, color, (cx - int(size * 0.4), lid_y), (cx + int(size * 0.4), lid_y), w)
        knob_y = lid_y - int(size * 0.1)
        pygame.draw.line(surf, color, (cx - int(size * 0.1), knob_y), (cx + int(size * 0.1), knob_y), w)
        for dx in (-0.12, 0.12):
            px = cx + int(size * dx)
            pygame.draw.line(surf, color, (px, can.top + int(size * 0.12)), (px, can.bottom - int(size * 0.12)), w)
    elif kind == "home":
        pygame.draw.lines(surf, color, False, [P(-0.72, -0.02), P(0, -0.68), P(0.72, -0.02)], w + 1)
        pygame.draw.lines(surf, color, False, [P(-0.5, -0.2), P(-0.5, 0.62), P(0.5, 0.62), P(0.5, -0.2)], w)
        door = pygame.Rect(0, 0, int(size * 0.24), int(size * 0.34))
        door.midbottom = P(0, 0.62)
        pygame.draw.rect(surf, color, door, width=w, border_radius=max(1, int(size * 0.05)))
    elif kind == "grid":
        q = int(size * 0.36)
        gap = int(size * 0.12)
        for ix in (-1, 1):
            for iy in (-1, 1):
                r = pygame.Rect(0, 0, q, q)
                r.center = (cx + ix * (q + gap) // 2, cy + iy * (q + gap) // 2)
                pygame.draw.rect(surf, color, r, width=w, border_radius=max(1, int(size * 0.07)))
    elif kind == "download":
        pygame.draw.line(surf, color, P(0, -0.7), P(0, 0.24), w + 1)
        pygame.draw.lines(surf, color, False, [P(-0.36, -0.1), P(0, 0.26), P(0.36, -0.1)], w + 1)
        pygame.draw.line(surf, color, P(-0.66, 0.62), P(0.66, 0.62), w + 1)
    elif kind in ("chevron_left", "chevron_right"):
        d = -1 if kind == "chevron_left" else 1
        pygame.draw.lines(surf, color, False, [P(-0.18 * d, -0.42), P(0.2 * d, 0), P(-0.18 * d, 0.42)], w + 1)
    elif kind == "collapse":
        box = pygame.Rect(0, 0, int(size * 0.9), int(size * 0.74))
        box.center = (cx, cy)
        pygame.draw.rect(surf, color, box, width=w, border_radius=max(1, int(size * 0.1)))
        pygame.draw.line(surf, color, (box.x + box.w // 3, box.y), (box.x + box.w // 3, box.bottom - 1), w)
    elif kind == "search":
        radius = int(size * 0.3)
        lens = (int(cx - size * 0.1), int(cy - size * 0.1))
        pygame.draw.circle(surf, color, lens, radius, w)
        pygame.draw.line(surf, color, (lens[0] + radius * 0.72, lens[1] + radius * 0.72), P(0.46, 0.46), w + 1)
    elif kind == "backspace":
        body = [P(-0.62, 0), P(-0.24, -0.4), P(0.6, -0.4), P(0.6, 0.4), P(-0.24, 0.4)]
        pygame.draw.polygon(surf, color, body, w)
        pygame.draw.line(surf, color, P(-0.02, -0.16), P(0.32, 0.16), w)
        pygame.draw.line(surf, color, P(-0.02, 0.16), P(0.32, -0.16), w)
    else:
        pygame.draw.circle(surf, color, (cx, cy), int(size * 0.35), w)


def draw_button_glyph(surf, key: str, center, size: int, fallback_fill=None, fallback_fg=None, dark: bool = False):
    """One controller button (A, B, X, Y, LB, RB, START) as the current
    controller draws it: its icon when there is one, else a keycap. dark
    draws the icon in a dark color, for a light background."""
    mapped = STYLE_ICON_MAP.get(PAD_STYLE, STYLE_ICON_MAP["generic"]).get(key, key)
    icon = BUTTON_ICONS.get("START" if key == "START" else mapped) or BUTTON_ICONS.get(key)
    text = key
    if PAD_STYLE == "keyboard":
        icon = None
        text = KEYBOARD_HINT_MAP.get(key) or KEYBOARD_HINT_MAP.get(mapped) or key
    if icon is not None:
        w = max(1, int(icon.get_width() * size / max(1, icon.get_height())))
        img = _scale_and_style_icon(icon, w, size)  # lightens dark icons, as the hint bar does
        if dark:
            img = img.copy()
            img.fill((30, 34, 42, 255), special_flags=pygame.BLEND_RGBA_MIN)
        surf.blit(img, img.get_rect(center=center))
        return img.get_width()
    font = UI_FONTS["small"]
    label = font.render(text, True, fallback_fg or FG)
    w = max(size, label.get_width() + S(12))
    cap = pygame.Rect(0, 0, w, size)
    cap.center = center
    pygame.draw.rect(surf, fallback_fill or CARD_HI, cap, border_radius=size // 2)
    surf.blit(label, label.get_rect(center=cap.center))
    return w


def slim_footer_height() -> int:
    """A footer bar just taller than its button hints (the home screen's)."""
    return UI_FONTS["body"].get_height() + S(14)


# (hints, screen size, pad style) -> how draw_footer() fits them
FOOTER_FITS: Dict[tuple, tuple] = {}


def fit_footer_hints(hints: str):
    """(font, separator, side margin, width) that fits the hints in one row.
    A narrow (portrait) screen gets tighter gaps first, then smaller text."""
    key = (hints, W, H, PAD_STYLE)
    if key not in FOOTER_FITS:
        scratch = pygame.Surface((1, 1), pygame.SRCALPHA)
        body = UI_FONTS["body"]
        for size, sep, margin in ((17, 5, 48), (17, 3, 24), (16, 3, 24), (15, 3, 24),
                                  (14, 3, 24), (14, 2, 12), (13, 2, 12), (12, 2, 12),
                                  (11, 2, 12), (10, 1, 8)):
            font = body if size == 17 else sys_font(size)
            width = draw_hints_line(scratch, hints, font, FG, (0, 0), sep_text=" " * sep)
            if width <= W - 2 * S(margin):
                break
        if len(FOOTER_FITS) > 200:
            FOOTER_FITS.clear()
        FOOTER_FITS[key] = (font, " " * sep, S(margin), width)
    return FOOTER_FITS[key]


def draw_footer(surf, hints: str, status: str = "", height: int = 0) -> int:
    """Bottom button bar: status text on the left, button hints on the right.
    Returns the bar height."""
    h = height or S(54)
    bar = pygame.Surface((W, h), pygame.SRCALPHA)
    bar.fill((*FOOTER_BG, 215))
    surf.blit(bar, (0, H - h))
    pygame.draw.line(surf, LINE, (0, H - h), (W, H - h), 1)
    font = UI_FONTS["body"]
    y = H - h + (h - font.get_height()) // 2
    # The hints are measured first so they can be right-aligned
    hints_font, sep, margin, hints_w = fit_footer_hints(hints)
    hints_x = max(margin, W - margin - hints_w)
    if status:
        draw_text(surf, fit_text(status, font, max(0, hints_x - S(96))), font, MUTED, (S(48), y))
    hints_y = H - h + (h - hints_font.get_height()) // 2
    draw_hints_line(surf, hints, hints_font, FG, (hints_x, hints_y), sep_text=sep)
    return h


def grid_move(rects, idx: int, dx: int, dy: int) -> int:
    """Index of the nearest rect in direction (dx, dy) from rects[idx], or idx.
    Left/right stay on the same row; up/down pick the closest tile above/below."""
    if not rects or idx >= len(rects) or rects[idx] is None:
        return idx
    cur = rects[idx]
    best, best_score = idx, None
    for i, r in enumerate(rects):
        if i == idx or r is None:
            continue
        ddx, ddy = r.centerx - cur.centerx, r.centery - cur.centery
        primary = ddx * dx + ddy * dy
        if primary <= 0:
            continue
        if dx and not (r.top < cur.bottom and r.bottom > cur.top):
            continue
        score = primary + 2 * (abs(ddy) if dx else abs(ddx))
        if best_score is None or score < best_score:
            best, best_score = i, score
    return best


def draw_screen_header(title: str, subtitle: str = "") -> int:
    """Title and optional subtitle at the top-left of a screen.
    Returns the y where the screen's content starts."""
    f = UI_FONTS
    margin = S(48)
    y = S(28)
    draw_text(screen, fit_text(title, f["hero"], W - 2 * margin), f["hero"], FG, (margin, y))
    y += f["hero"].get_height() + S(4)
    if subtitle:
        draw_text(screen, fit_text(subtitle, f["body"], W - 2 * margin), f["body"], MUTED, (margin, y))
        y += f["body"].get_height()
    return y + S(24)


def draw_toast(message: str):
    """A short message in an accent pill at the top-right of the screen."""
    f = UI_FONTS
    img = f["body"].render(message, True, ON_ACCENT)
    chip = pygame.Rect(0, 0, img.get_width() + S(28), img.get_height() + S(14))
    chip.topright = (W - S(48), S(34))
    pygame.draw.rect(screen, ACCENT, chip, border_radius=chip.h // 2)
    screen.blit(img, img.get_rect(center=chip.center))


def list_window(count: int, idx: int, top_y: int, pitch: int, bottom_y: int | None = None):
    """Which rows of a list fit between top_y and the button bar, keeping idx
    in view. Returns (first index, number of rows)."""
    bottom_y = (H - S(54) - S(16)) if bottom_y is None else bottom_y
    rows = max(1, min(count, (bottom_y - top_y) // pitch))
    first = 0 if count <= rows else max(0, min(idx - rows // 2, count - rows))
    return first, rows


def draw_list_row(rect, selected: bool, title: str, subtitle: str = "", right_text: str = "", icon: str = "",
                  accent=None, current: bool = False):
    """A rounded row for menus and settings: optional icon, title, subtitle, a
    value on the right, and a tick when it is the current choice."""
    f = UI_FONTS
    accent = accent or ACCENT
    draw_tile(screen, rect, selected, radius=S(12), accent=accent)
    x = rect.x + S(20)
    if icon:
        isz = min(S(30), rect.h - S(20))
        draw_icon(screen, icon, (x + isz // 2, rect.centery), isz, accent if selected else ICON_IDLE)
        x += isz + S(16)
    right_w = 0
    if current:
        badge_r = S(12)
        draw_check_badge(screen, (rect.right - S(20) - badge_r, rect.centery), badge_r, ACCENT)
        right_w = 2 * badge_r + S(16)
    if right_text:
        img = f["body"].render(right_text, True, accent if selected else MUTED)
        screen.blit(img, (rect.right - S(20) - right_w - img.get_width(), rect.centery - img.get_height() // 2))
        right_w += img.get_width() + S(16)
    text_w = rect.right - S(20) - right_w - x
    if subtitle and rect.h >= S(56):
        y = rect.centery - (f["tile"].get_height() + f["small"].get_height() + S(2)) // 2
        draw_text(screen, fit_text(title, f["tile"], text_w), f["tile"], FG, (x, y))
        draw_text(screen, fit_text(subtitle, f["small"], text_w), f["small"], MUTED, (x, y + f["tile"].get_height() + S(2)))
    else:
        draw_text(screen, fit_text(title, f["tile"], text_w), f["tile"], FG, (x, rect.centery - f["tile"].get_height() // 2))


def draw_app_row(rect, key: str, selected: bool, checked: bool = False, installed: bool = False, right_text: str = "",
                 subtitle: str | None = None, subtitle_color=None):
    """An app in a list: monogram, name, description (or subtitle), and
    installed/selected badges."""
    f = UI_FONTS
    draw_tile(screen, rect, selected, radius=S(12))
    mono = rect.h - S(16)
    mono_rect = pygame.Rect(rect.x + S(8), rect.y + S(8), int(mono * 1.6), mono)
    draw_app_icon(screen, mono_rect, key, f["monogram_small"], align_left=True)
    x = mono_rect.right + S(16)
    badge_r = S(11)
    right = rect.right - S(16)
    if checked:
        draw_check_badge(screen, (right - badge_r, rect.centery), badge_r, ACCENT)
        right -= 2 * badge_r + S(10)
    if installed:
        draw_check_badge(screen, (right - badge_r, rect.centery), badge_r, SUCCESS)
        right -= 2 * badge_r + S(10)
    if right_text:
        img = f["body"].render(right_text, True, MUTED)
        screen.blit(img, (right - img.get_width(), rect.centery - img.get_height() // 2))
        right -= img.get_width() + S(12)
    text_w = right - x
    desc = DESCRIPTIONS.get(key, "") if subtitle is None else subtitle
    if desc and rect.h >= S(56):
        y = rect.centery - (f["tile"].get_height() + f["small"].get_height() + S(2)) // 2
        draw_text(screen, fit_text(key, f["tile"], text_w), f["tile"], FG, (x, y))
        draw_text(screen, fit_text(desc, f["small"], text_w), f["small"], subtitle_color or MUTED,
                  (x, y + f["tile"].get_height() + S(2)))
    else:
        draw_text(screen, fit_text(key, f["tile"], text_w), f["tile"], FG, (x, rect.centery - f["tile"].get_height() // 2))


def draw_dialog_backdrop(dialog):
    """Draw the screen a dialog was opened from, dimmed, so the dialog floats over it."""
    under = None
    if dialog in SCREENS:
        i = SCREENS.index(dialog)
        if i > 0:
            under = SCREENS[i - 1]
    if under is None:
        draw_background(screen)
    else:
        try:
            under.draw()
        except Exception:
            draw_background(screen)
    shade = pygame.Surface((W, H), pygame.SRCALPHA)
    shade.fill((0, 0, 0, 165))
    screen.blit(shade, (0, 0))


def draw_dialog_panel(rect, accent=None):
    """The dialog box itself: a raised panel with a thin border."""
    draw_tile(screen, rect, radius=S(20), fill=DIALOG_FILL)
    pygame.draw.rect(screen, accent or DIALOG_BORDER, rect, width=max(1, S(2)), border_radius=S(20))


def draw_app_tile(surf, rect, key: str, selected: bool, checked: bool, installed: bool):
    """One app in a category grid: monogram, name, and installed/selected badges."""
    f = UI_FONTS
    if selected:
        rect = rect.inflate(S(10), S(10))
    draw_tile(surf, rect, selected)
    mono = max(S(32), min(rect.w - S(48), rect.h - f["body"].get_height() - S(48)))
    mono_rect = pygame.Rect(rect.x + S(14), rect.y + S(18), rect.w - S(28), mono)
    draw_app_icon(surf, mono_rect, key, f["monogram"])
    name = f["body"].render(fit_text(key, f["body"], rect.w - S(20)), True, FG)
    surf.blit(name, name.get_rect(midtop=(rect.centerx, mono_rect.bottom + S(12))))
    badge_r = S(12)
    if installed:
        draw_check_badge(surf, (rect.x + S(18), rect.y + S(18)), badge_r, SUCCESS)
    if checked:
        draw_check_badge(surf, (rect.right - S(18), rect.y + S(18)), badge_r, ACCENT)
    elif selected:
        pygame.draw.circle(surf, MUTED, (rect.right - S(18), rect.y + S(18)), badge_r, max(2, S(2)))


def draw_app_details(surf, panel, key: str):
    """Details of the selected app, in the panel beside the grid."""
    f = UI_FONTS
    draw_tile(surf, panel, radius=S(18))
    pad = S(24)
    x = panel.x + pad
    inner_w = panel.w - 2 * pad
    mono = pygame.Rect(x, panel.y + pad, inner_w, S(120))
    draw_app_icon(surf, mono, key, f["monogram_big"], align_left=True)
    y = mono.bottom + S(18)
    for line in wrap(key, inner_w, f["hero"])[:2]:
        draw_text(surf, line, f["hero"], FG, (x, y))
        y += f["hero"].get_height()
    y += S(12)

    # Status chips
    chip_x = x
    if is_installed(key):
        chip = draw_chip(surf, t("installed"), f["small"], (chip_x, y), (196, 245, 218), (24, 82, 54))
        chip_x = chip.right + S(8)
    if any(k == key for k, _cmd in INSTALL_QUEUE):
        chip = draw_chip(surf, t("queued"), f["small"], (chip_x, y), CHIP_FG, CHIP_BG)
        chip_x = chip.right + S(8)
    if SELECTED_APPS.get(key, False):
        badge_r = (f["small"].get_height() + S(8)) // 2
        draw_check_badge(surf, (chip_x + badge_r, y + badge_r), badge_r, ACCENT)
        chip_x += 2 * badge_r + S(8)
    if chip_x != x:
        y += f["small"].get_height() + S(20)

    if is_installed(key):
        draw_text(surf, fit_text(f"{t('last_installed')} {get_last_install_date(key)}", f["small"], inner_w),
                  f["small"], MUTED, (x, y))
        y += f["small"].get_height() + S(6)
    # When the add-on's script last changed, so an older install can be spotted
    updated = script_date(key)
    if updated:
        draw_text(surf, fit_text(f"{t('script_updated')}: {updated}", f["small"], inner_w), f["small"], MUTED, (x, y))
        y += f["small"].get_height() + S(6)
    if is_installed(key) or updated:
        y += S(8)

    # Description, as many lines as fit
    line_h = f["body"].get_height() + S(4)
    max_lines = max(0, (panel.bottom - pad - y) // line_h)
    for line in wrap(DESCRIPTIONS.get(key, ""), inner_w, f["body"])[:max_lines]:
        draw_text(surf, line, f["body"], TEXT_SOFT, (x, y))
        y += line_h

# ------------------------------
# Process runner with live log
# ------------------------------

class Runner:
    def __init__(self):
        self.lines: List[str] = []
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.done = False
        self.returncode: int | None = None
        self.error_output: str = ""
        self.last_dialog_title: str | None = None
        self.last_dialog_text: str | None = None
        self.last_dialog_type: str | None = None  # Type of dialog (msgbox, yesno, menu)
        self.last_dialog_items: List[str] = []  # Menu items (tag|description pairs)
        self.last_dialog_resp_file: str | None = None  # Response file path
        self.detected_urls: List[str] = []  # URLs found during installation
        self.url_shown = False  # Track if we've already shown the URL dialog
        self.last_line: str = ""  # Track previous line for context
        self.menu_request: dict | None = None  # Menu selection request
        self.menu_response: str | None = None  # User's menu selection response

    def append(self, text: str):
        with self.lock:
            for ln in text.splitlines():
                # Intercept dialog markers emitted by our wrapper
                if ln.startswith("__BUA_DIALOG__"):
                    # Expected formats:
                    # __BUA_DIALOG__ type=<type> title_b64=<...> text_b64=<...> items_b64=<...> resp=<file>
                    # or fallback: __BUA_DIALOG__ type=<type> title=<...> text=<...> items=<...> resp=<file>
                    print(f"[BUA Python] Detected __BUA_DIALOG__ marker: {ln[:100]}")
                    try:
                        parts = ln.split()
                        kv = {}
                        for p in parts[1:]:
                            if "=" in p:
                                k, v = p.split("=", 1)
                                kv[k] = v

                        # Extract dialog type
                        self.last_dialog_type = kv.get("type", "msgbox")
                        print(f"[BUA Python] Parsed dialog type: {self.last_dialog_type}, resp_file: {kv.get('resp')}")

                        # Extract title
                        if "title_b64" in kv:
                            self.last_dialog_title = base64.b64decode(kv["title_b64"]).decode("utf-8", "ignore")
                        elif "title" in kv:
                            self.last_dialog_title = kv["title"]

                        # Extract text
                        if "text_b64" in kv:
                            decoded_text = base64.b64decode(kv["text_b64"]).decode("utf-8", "ignore")
                            self.last_dialog_text = decoded_text.replace("\\n", "\n")
                        elif "text" in kv:
                            self.last_dialog_text = kv["text"].replace("\\n", "\n")

                        # Extract menu items (pipe-separated)
                        if "items_b64" in kv:
                            decoded_items = base64.b64decode(kv["items_b64"]).decode("utf-8", "ignore")
                            self.last_dialog_items = decoded_items.split("|") if decoded_items else []
                        elif "items" in kv:
                            self.last_dialog_items = kv["items"].split("|") if kv["items"] else []

                        # Extract response file path
                        self.last_dialog_resp_file = kv.get("resp")

                    except Exception as e:
                        # If parsing fails, log the error
                        print(f"[BUA Python] Error parsing dialog marker: {e}")
                        import traceback
                        traceback.print_exc()
                    continue

                # Intercept menu selection requests
                if ln.startswith("__BUA_MENU__"):
                    # Format: __BUA_MENU__ title=<...> options=<key1:Label1,key2:Label2,...>
                    try:
                        parts = ln.split(None, 1)[1]  # Get everything after __BUA_MENU__
                        import shlex
                        kv = {}
                        for token in shlex.split(parts):
                            if "=" in token:
                                k, v = token.split("=", 1)
                                kv[k] = v

                        if "title" in kv and "options" in kv:
                            # Parse options: "key1:Label1,key2:Label2"
                            options = []
                            for opt in kv["options"].split(","):
                                if ":" in opt:
                                    key, label = opt.split(":", 1)
                                    options.append((key.strip(), label.strip()))

                            self.menu_request = {
                                "title": kv["title"],
                                "options": options
                            }
                    except Exception as e:
                        print(f"Error parsing menu request: {e}")
                    continue
                self.lines.append(ln)

                # Detect important URLs in output (authentication links, etc.)
                if ("http://" in ln or "https://" in ln) and ln.strip():
                    # Check if this is an important URL (authentication, login, visit, etc.)
                    ln_lower = ln.lower()
                    # Look for auth-related keywords in current or previous line
                    is_important = any(keyword in ln_lower or keyword in self.last_line.lower()
                                     for keyword in ["authenticate", "login", "visit", "authorization", "auth", "setup"])

                    # Exclude warning/config/download URLs and wget/curl output
                    is_excluded = any(keyword in ln_lower for keyword in [
                        "warning", "see http", "config",
                        "download", "downloading", "fetching", "getting",
                        "curl", "wget", "github.com", "raw.githubusercontent",
                        "resolving", "connecting", "saving to", "http request sent",
                        "wohlsoft.ru", "sourceforge.net",
                        ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico"
                    ]) or ln.strip().startswith("--20")  # Exclude wget timestamps like --2025-11-13

                    if is_important and not is_excluded:
                        # Include context if previous line had relevant text
                        if "authenticate" in self.last_line.lower() or "visit" in self.last_line.lower():
                            self.detected_urls.append(self.last_line.strip())
                        self.detected_urls.append(ln.strip())

                self.last_line = ln

                # keep log manageable
                if len(self.lines) > 1000:
                    self.lines = self.lines[-1000:]

    def run(self, cmd: str):
        # Execute the command and wait for completion
        # Add 'wait' to ensure all background processes finish
        # Keep the job's exit code: 'wait' on its own always returns 0
        # The job runs in its own terminal (below), which is closed when the job
        # ends. That sends SIGHUP to anything the job left running, so a service
        # an installer starts in the background (Sunshine's supervisor, for one)
        # stopped as soon as its install finished, until the next reboot. The
        # job ignores SIGHUP, and so does everything it starts.
        full_cmd = f"trap '' HUP; ({cmd}); bua_rc=$?; wait; exit $bua_rc"

        # Create a PTY so the subprocess has a controlling terminal.
        # Scripts that redirect to /dev/tty need a controlling
        # terminal — without one bash errors with
        # "No such device or address".
        master_fd, slave_fd = pty.openpty()

        def set_controlling_tty():
            os.setsid()
            fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)

        self.proc = subprocess.Popen(
            ["bash", "-c", full_cmd],
            stdin=slave_fd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            preexec_fn=set_controlling_tty,
            text=True,
            bufsize=1,
        )
        os.close(slave_fd)
        self._pty_master = master_fd  # keep open so slave doesn't get SIGHUP
        output_lines = []
        def reader():
            assert self.proc and self.proc.stdout
            for line in self.proc.stdout:
                if self.done:
                    # Keep draining so a background process never blocks on a full pipe
                    continue
                stripped = line.rstrip("\n")
                self.append(stripped)
                output_lines.append(stripped)
        def waiter():
            assert self.proc
            self.proc.wait()
            # The job is over when its shell exits. Background processes it
            # started (nohup, setsid) inherit the output pipe and keep it open,
            # so don't wait for EOF: give the reader a moment to catch up.
            t.join(timeout=2)
            self.returncode = self.proc.returncode
            # Store last 10 lines for error display
            self.error_output = "\n".join(output_lines[-10:])
            try:
                os.close(self._pty_master)
            except Exception:
                pass
            self.done = True
        t = threading.Thread(target=reader, daemon=True)
        t.start()
        threading.Thread(target=waiter, daemon=True).start()

    def kill(self):
        # Stop the whole job, not just its shell: the job ignores SIGHUP (see
        # run()), so what it started would otherwise keep running after the
        # terminal closes, and a cancelled install would go on in the
        # background. The job has its own process group; BUA's is never hit.
        if self.proc and self.proc.poll() is None:
            try:
                pgid = os.getpgid(self.proc.pid)
                if pgid != os.getpgid(0):
                    os.killpg(pgid, signal.SIGTERM)
                    return
            except Exception:
                pass
            try:
                self.proc.terminate()
            except Exception:
                pass


PERCENT_RE = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s?%")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def job_progress(runner: Runner):
    """What the running job is doing: (fraction 0-1 from a percentage in its
    newest line, as curl and wget print them, or None; its newest output line)."""
    with runner.lock:
        lines = [ANSI_RE.sub("", ln).strip() for ln in runner.lines[-20:]]
    lines = [ln for ln in lines if ln and not ln.startswith("[BUA]")]
    last = lines[-1] if lines else ""
    found = PERCENT_RE.findall(last)
    if not found:
        return None, last
    return max(0.0, min(1.0, float(found[-1].replace(",", ".")) / 100)), last


# ------------------------------
# Screens
# ------------------------------

class BaseScreen:
    def handle(self, events):
        pass
    def update(self):
        pass
    def draw(self):
        pass


def search_apps(query: str) -> List[str]:
    """Add-ons whose name or description contains the query, sorted."""
    q = query.lower().strip()
    if not q:
        return []
    return sorted(k for k in APPS if q in k.lower() or q in DESCRIPTIONS.get(k, "").lower())


class MenuScreen(BaseScreen):
    def __init__(self, title: str, items: List[Tuple[str, str]]):
        self.title = title
        # Keep an immutable copy for filtering
        self.all_items = list(items)
        self.items = list(items)
        self.idx = 0
        self.stats = self.calculate_stats() if title == "Batocera Unofficial Add-Ons" else None
        self.search_mode = False
        self.search_query = ""
        self.keyboard = OnScreenKeyboard()
        self.rects = []  # tile positions from the last draw, for grid navigation

    def move(self, dx: int, dy: int):
        if self.rects:
            self.idx = grid_move(self.rects, self.idx, dx, dy)
        elif dx or dy:
            self.idx = (self.idx + (dx or dy)) % len(self.items)

    def calculate_stats(self):
        """Calculate installation statistics"""
        history = load_history()
        total_installed = len([k for k in history if any(e['success'] for e in history[k])])
        
        # Count by category
        category_stats = {}
        for cat_name, app_list in CATEGORIES.items():
            installed = sum(1 for app in app_list if is_installed(app))
            category_stats[cat_name] = (installed, len(app_list))
        
        return {
            'total_installed': total_installed,
            'total_available': len(APPS),
            'category_stats': category_stats
        }

    def handle(self, events):
        # If in search mode, route input to on-screen keyboard
        if self.search_mode:
            key = self.keyboard.handle(events)
            if key:
                if key == "BACKSPACE":
                    self.search_query = self.search_query[:-1]
                elif key == "ENTER":
                    # Submit global search
                    q = self.search_query.lower().strip()
                    self.search_mode = False
                    if q:
                        results = search_apps(q)
                        if results:
                            push_screen(GlobalSearchScreen(query=self.search_query, app_keys=results))
                        else:
                            push_screen(NoResultsScreen(self.search_query))
                    else:
                        # Empty query: just close keyboard
                        pass
                elif key == "EXIT":
                    # Cancel search entirely
                    self.search_mode = False
                    self.search_query = ""
                else:
                    self.search_query += key
            # While typing, ignore other inputs
            return

        # Process analog stick for navigation (arcade cabinet support)
        analog_v, analog_h = process_analog_navigation(events)
        if analog_v or analog_h:
            self.move(analog_h, analog_v)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                # Toggle search on the main menu with X
                if e.key == pygame.K_x:
                    self.search_mode = True
                    self.search_query = ""
                    return
                if e.key == pygame.K_DOWN:
                    self.move(0, 1)
                if e.key == pygame.K_UP:
                    self.move(0, -1)
                if e.key == pygame.K_LEFT:
                    self.move(-1, 0)
                if e.key == pygame.K_RIGHT:
                    self.move(1, 0)
                # Keyboard A -> Enter (activate per hints)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.activate()
                if e.key == pygame.K_ESCAPE:
                    if self.title != "Batocera Unofficial Add-Ons":
                        pop_screen()
                    else:
                        clean_exit(0)
            if e.type == pygame.JOYHATMOTION:
                # D-Pad (hat y is +1 for up, the screen's y runs down)
                x, y = e.value
                if x or y:
                    self.move(x, -y)
            if e.type == pygame.JOYBUTTONDOWN:
                # Normalize to logical buttons via BTN_*
                if e.button in (BTN_A,):
                    self.activate()
                if e.button in (BTN_B, BTN_BACK):
                    if self.title != "Batocera Unofficial Add-Ons":
                        pop_screen()
                if e.button in (BTN_START,):
                    self.activate()
                # X button enters search
                if e.button == BTN_X:
                    self.search_mode = True
                    self.search_query = ""
                    return

    def filter_items(self):
        """(Unused during global search) Retained for potential future filtering."""
        self.items = list(self.all_items)
        self.idx = 0

    def activate(self):
        name, _desc = self.items[self.idx]
        # Map translated names back to English category keys
        category_map = {
            t("emulators"): "Emulators",
            t("utilities"): "Utilities",
            t("system_utilities"): "System Utilities",
            t("developer_tools"): "Developer Tools",
            t("docker_menu"): "Docker Menu",
        }

        if name == t("exit"):
            clean_exit(0)
        if name in SPECIAL_TOPLEVEL_RUN:
            cmd = SPECIAL_TOPLEVEL_RUN[name]
            push_screen(RunListScreen([(name, cmd)], title=name))
            return
        if name == t("custom_wine"):
            push_screen(WineTypeMenu())
            return
        if name == t("settings"):
            push_screen(SettingsScreen())
            return
        if name == t("updater"):
            # The Updater runs from main. If it couldn't be downloaded when
            # BUA started, try again now, and say so if it still can't.
            if UPDATER_LOAD_ERROR and not load_updater_package():
                push_screen(InfoDialog(t("updater"), [
                    t("updater_cannot_check").replace("{error}", UPDATER_LOAD_ERROR[:160])]))
                return
            push_screen(UpdaterScreen())
            return
        if name == t("doctor"):
            try:
                push_screen(SupaDocScreen())
            except Exception as e:
                print(f"[BUA] Supa Doc screen failed, running it as a script: {e}")
                push_screen(RunListScreen([(name, DOCTOR_CMD)], title=name))
            return
        # category -> check list screen
        english_name = category_map.get(name, name)
        if english_name in CATEGORIES:
            apps = sorted(CATEGORIES[english_name])
            push_screen(ChecklistScreen(category=name, app_keys=apps))

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        margin = S(48)
        top_y = S(28)
        header_h = S(56)

        # Header: logo on the left, overall progress on the right
        drew_logo = False
        if WHEEL_SURF is not None:
            try:
                trimmed = WHEEL_SURF.subsurface(WHEEL_SURF.get_bounding_rect()).copy()
                scale = header_h / trimmed.get_height()
                logo = pygame.transform.smoothscale(trimmed, (int(trimmed.get_width() * scale), header_h))
                screen.blit(logo, (margin, top_y))
                drew_logo = True
            except Exception:
                pass
        if not drew_logo:
            draw_text(screen, self.title, f["hero"], FG, (margin, top_y + (header_h - f["hero"].get_height()) // 2))
        if self.stats:
            inst, total = self.stats['total_installed'], self.stats['total_available']
            label = f"{t('installed')}: {inst} {t('of')} {total} {t('addons')}"
            img = f["body"].render(label, True, FG)
            bar = pygame.Rect(0, 0, max(img.get_width(), S(240)), S(6))
            bar.topright = (W - margin, top_y + header_h // 2 + S(6))
            screen.blit(img, (bar.right - img.get_width(), bar.top - img.get_height() - S(6)))
            pygame.draw.rect(screen, CARD_HI, bar, border_radius=bar.h // 2)
            if total and inst:
                done = bar.copy()
                done.w = max(bar.h, int(bar.w * inst / total))
                pygame.draw.rect(screen, SUCCESS, done, border_radius=bar.h // 2)

        # Create reverse mapping from translated to English category names
        category_map = {
            t("emulators"): "Emulators",
            t("utilities"): "Utilities",
            t("system_utilities"): "System Utilities",
            t("developer_tools"): "Developer Tools",
            t("docker_menu"): "Docker Menu",
        }

        # Categories get big tiles; Custom Wine, Updater, Settings and Exit a row of small ones
        big = [i for i, (name, _d) in enumerate(self.items) if category_map.get(name, name) in CATEGORIES]
        small = [i for i in range(len(self.items)) if i not in big]
        footer_h = S(54)
        desc_h = S(44)
        gap = S(18)
        small_h = S(76) if small else 0
        grid_top = top_y + header_h + S(30)
        grid_bottom = H - footer_h - desc_h - (small_h + gap if small else 0)
        cols = 3 if len(big) > 4 else max(1, len(big))
        rows = math.ceil(len(big) / cols) if big else 0
        tile_w = (W - 2 * margin - (cols - 1) * gap) // cols
        tile_h = max(S(110), min(S(200), (grid_bottom - grid_top - (rows - 1) * gap) // max(1, rows)))

        rects = [None] * len(self.items)
        for n, i in enumerate(big):
            r, c = divmod(n, cols)
            rects[i] = pygame.Rect(margin + c * (tile_w + gap), grid_top + r * (tile_h + gap), tile_w, tile_h)
        if small:
            small_y = grid_top + rows * (tile_h + gap) if rows else grid_top
            small_w = (W - 2 * margin - (len(small) - 1) * gap) // len(small)
            for n, i in enumerate(small):
                rects[i] = pygame.Rect(margin + n * (small_w + gap), small_y, small_w, small_h)
        self.rects = rects

        icons = dict(HOME_ICONS)
        icons.update({"Custom Wine": "wine", "Updater": "update", "Doctor": "doctor", "Settings": "gear", "Exit": "power"})
        special = {t("custom_wine"): "Custom Wine", t("updater"): "Updater", t("doctor"): "Doctor",
                   t("settings"): "Settings", t("exit"): "Exit"}

        # Selected tile last, so its enlarged outline sits on top of its neighbours
        for i in [i for i in range(len(self.items)) if i != self.idx] + [self.idx]:
            name, _desc = self.items[i]
            selected = i == self.idx
            rect = rects[i].inflate(S(10), S(10)) if selected else rects[i]
            draw_tile(screen, rect, selected)
            english = category_map.get(name, special.get(name, name))
            kind = icons.get(english, "")
            icon_color = ACCENT if selected else ICON_IDLE
            if english == "Exit" and selected:
                icon_color = (240, 96, 96)
            if i in big:
                isz = S(52)
                pad = S(24)
                draw_icon(screen, kind, (rect.x + pad + isz // 2, rect.y + pad + isz // 2), isz, icon_color)
                draw_text(screen, fit_text(name, f["tile"], rect.w - 2 * pad), f["tile"], FG,
                          (rect.x + pad, rect.bottom - S(64)))
                if self.stats and english in self.stats['category_stats']:
                    inst, total = self.stats['category_stats'][english]
                    count = f["small"].render(f"{inst} / {total}", True, SUCCESS if inst else MUTED)
                    bar = pygame.Rect(rect.x + pad, rect.bottom - S(28), rect.w - 2 * pad - count.get_width() - S(12), S(5))
                    pygame.draw.rect(screen, TRACK, bar, border_radius=bar.h // 2)
                    if total and inst:
                        done = bar.copy()
                        done.w = max(bar.h, int(bar.w * inst / total))
                        pygame.draw.rect(screen, SUCCESS, done, border_radius=bar.h // 2)
                    screen.blit(count, (bar.right + S(12), bar.centery - count.get_height() // 2))
            else:
                isz = S(36)
                pad = S(20)
                draw_icon(screen, kind, (rect.x + pad + isz // 2, rect.centery), isz, icon_color)
                label_x = rect.x + pad + isz + S(16)
                draw_text(screen, fit_text(name, f["tile"], rect.right - pad - label_x), f["tile"], FG,
                          (label_x, rect.centery - f["tile"].get_height() // 2))

        # Description of the selected tile, above the button bar
        desc = self.items[self.idx][1]
        desc_y = H - footer_h - desc_h + (desc_h - f["body"].get_height()) // 2
        draw_text(screen, fit_text(desc, f["body"], W - 2 * margin), f["body"], MUTED, (margin, desc_y))

        draw_footer(screen, f"A={t('hint_open')} | X={t('hint_search')} | Back={t('hint_back_settings')}",
                    f"{t('input')}: {input_style_label()}")

        # Search keyboard over the dimmed home screen
        if self.search_mode:
            self.keyboard.draw(screen, self.search_query)

# The categories the dashboard shows as tabs, in this order
DASH_CATEGORIES = [
    (WHATS_NEW, "whats_new"),
    ("Emulators", "emulators"),
    ("Utilities", "utilities"),
    ("System Utilities", "system_utilities"),
    ("Developer Tools", "developer_tools"),
    ("Docker Menu", "docker_menu"),
]


def app_category_label(app: str) -> str:
    """The (translated) name of the first category an add-on is in, or ""."""
    for cat, key in DASH_CATEGORIES:
        if app in CATEGORIES.get(cat, []):
            return t(key)
    return ""


# Install status is read from the history file; screens that show many
# add-ons at once read it through this, at most twice a second.
_installed_cache = {"time": 0.0, "history": {}}


def installed_cached(app: str) -> bool:
    now = time.time()
    if now - _installed_cache["time"] > 0.5:
        _installed_cache["history"] = load_history()
        _installed_cache["time"] = now
    return any(e.get("success") for e in _installed_cache["history"].get(app, []))


def queued(app: str) -> bool:
    return app in APPS and (app, APPS[app]) in INSTALL_QUEUE


def addon_install(owner, key: str):
    """Install an add-on now; asks first when it is already installed. The
    confirmation closes itself after its callback, so the install starts from
    owner.update() (owner.pending_install) once the dialog is gone."""
    if key == "Custom Wine" and "WineTypeMenu" in globals():  # not on arm64
        push_screen(globals()["WineTypeMenu"]())
        return
    if key not in APPS:
        return
    if is_installed(key):
        def again():
            owner.pending_install = key
        push_screen(ConfirmDialog(t("reinstall_confirmation"), [
            f"{key} {t('previously_installed')}",
            f"{t('last_installed')} {get_last_install_date(key)}",
            "",
            t("install_again"),
        ], again, lambda: None))
    else:
        push_screen(RunListScreen([(key, APPS[key])], title=key))


def addon_start_pending(owner):
    if getattr(owner, "pending_install", None):
        key, owner.pending_install = owner.pending_install, None
        if key in APPS:
            push_screen(RunListScreen([(key, APPS[key])], title=key))


def addon_toggle_queue(key: str) -> str:
    """Add the add-on to the queue, or take it out; returns the message."""
    if key not in APPS:
        return ""
    item = (key, APPS[key])
    if item in INSTALL_QUEUE:
        INSTALL_QUEUE.remove(item)
        return f"{t('dash_removed')}: {key}"
    INSTALL_QUEUE.append(item)
    return f"{t('dash_added')}: {key}"


def addon_details(key: str, apps: List[str] | None = None, owner=None):
    """The add-on's details page, over the current screen. apps is the list
    it is in, for LB/RB to flip through."""
    apps = list(apps) if apps and key in apps else [key]
    push_screen(DetailsPopup(owner or (SCREENS[-1] if SCREENS else None), apps, apps.index(key)))


def draw_toast_at(message: str, topright):
    f = UI_FONTS
    img = f["body"].render(message, True, ON_ACCENT)
    chip = pygame.Rect(0, 0, img.get_width() + S(32), img.get_height() + S(16))
    chip.topright = topright
    pygame.draw.rect(screen, ACCENT, chip, border_radius=chip.h // 2)
    screen.blit(img, img.get_rect(center=chip.center))


def draw_action_button(rect, key: str, label: str, primary: bool, centered: bool = False, font_key: str = "tile"):
    """An action button: the controller button, then its label."""
    f = UI_FONTS
    text = f[font_key].render(label, True, ON_ACCENT if primary else FG)
    h = rect.h
    glyph = h - S(14) if font_key != "tile" else h - S(16)
    if primary:
        pygame.draw.rect(screen, ACCENT, rect, border_radius=h // 2)
    else:
        pygame.draw.rect(screen, CARD_HI, rect, border_radius=h // 2)
        pygame.draw.rect(screen, DIALOG_BORDER, rect, width=max(1, S(1)), border_radius=h // 2)
    content = glyph + S(12) + text.get_width()
    x = rect.x + (rect.w - content) // 2 if centered else rect.x + S(8)
    # On a light accent (white, yellow, cyan...) the button's symbol is dark, like its label
    draw_button_glyph(screen, key, (x + glyph // 2, rect.centery), glyph,
                      dark=primary and _luminance(ACCENT) > 0.4)
    screen.blit(text, (x + glyph + S(12), rect.centery - text.get_height() // 2))


def action_button_width(label: str, font_key: str = "tile", h: int | None = None) -> int:
    h = h or S(48)
    glyph = h - S(14) if font_key != "tile" else h - S(16)
    return S(8) + glyph + S(12) + UI_FONTS[font_key].size(label)[0] + S(20)


_FADE_CACHE: Dict[tuple, pygame.Surface] = {}


def hero_fade(size: Tuple[int, int], radius: int) -> pygame.Surface:
    """A left-to-right fade in the background color: nearly solid behind the
    text on the left, lighter on the right so the hero shows."""
    key = (size, radius, tuple(BG))
    fade = _FADE_CACHE.get(key)
    if fade is None:
        w, h = size
        fade = pygame.Surface((w, h), pygame.SRCALPHA)
        for x in range(w):
            f = x / max(1, w - 1)
            alpha = int(242 - 150 * min(1.0, max(0.0, (f - 0.15) / 0.75)))
            pygame.draw.line(fade, (*BG, alpha), (x, 0), (x, h))
        if radius:
            mask = pygame.Surface((w, h), pygame.SRCALPHA)
            pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=radius)
            fade.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        _FADE_CACHE[key] = fade
    return fade


# ------------------------------
# Launcher: a sidebar (Home, Catalog, Library, Downloads, then the tools) and
# the page it picks. This is SBUA's home screen.
# ------------------------------

LAUNCHER_PAGES = [  # (id, label key, icon)
    ("home", "nav_home", "home"),
    ("catalog", "nav_catalog", "search"),
    ("library", "nav_library", "grid"),
    ("downloads", "nav_downloads", "download"),
]
CAROUSEL_COUNT = 6          # newly added add-ons in the Home carousel
CAROUSEL_SECONDS = 7.0      # time on each slide before the next
WHATS_NEW_ROW = 12          # recently updated add-ons in the What's New row
CATALOG_SORTS = ("sort_newest", "sort_updated", "sort_az")
LIBRARY_FILTERS = ("lib_installed", "lib_update_ready", "dash_in_queue")

_GRAD_CACHE: Dict[tuple, pygame.Surface] = {}


def launcher_gradient(size, left, right, radius: int = 0, vertical: bool = False):
    """A rounded box filled with a smooth two-color gradient, cached."""
    key = (tuple(size), tuple(left), tuple(right), radius, vertical)
    img = _GRAD_CACHE.get(key)
    if img is None:
        w, h = max(1, size[0]), max(1, size[1])
        g = pygame.Surface((1, 2) if vertical else (2, 1), pygame.SRCALPHA)
        g.set_at((0, 0), (*left, 255))
        g.set_at((0, 1) if vertical else (1, 0), (*right, 255))
        img = pygame.transform.smoothscale(g, (w, h))
        if radius:
            mask = pygame.Surface((w, h), pygame.SRCALPHA)
            pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=radius)
            img.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        if len(_GRAD_CACHE) > 128:
            _GRAD_CACHE.clear()
        _GRAD_CACHE[key] = img
    return img


def mix(a, b, f: float):
    """a blended toward b by f (0..1)."""
    return tuple(int(x + (y - x) * f) for x, y in zip(a, b))


def nice_date(date: str) -> str:
    """'2026-12-12' -> 'Dec 12, 2026' ('' stays '')."""
    try:
        d = time.strptime(date[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        return ""
    return f"{time.strftime('%b', d)} {d.tm_mday}, {d.tm_year}"


def last_install_cached(app: str) -> str:
    """The date (YYYY-MM-DD) of the app's last successful install, or ''."""
    installed_cached(app)  # refreshes the history twice a second at most
    done = [e for e in _installed_cache["history"].get(app, []) if e.get("success")]
    return str(done[-1].get("date", ""))[:10] if done else ""


def update_ready(app: str) -> bool:
    """Installed, and its installer changed after the last install."""
    if not installed_cached(app):
        return False
    changed, installed = script_date(app), last_install_cached(app)
    return bool(changed and installed and changed > installed)


_UPDATED_CACHE = {"time": -10.0, "apps": []}


def recently_updated() -> List[str]:
    """Add-ons by the date their installer last changed, newest first."""
    now = time.time()
    if now - _UPDATED_CACHE["time"] > 2.0:
        dated = [(script_date(a), a) for a in APPS]
        _UPDATED_CACHE["apps"] = [a for d, a in sorted((x for x in dated if x[0]), key=lambda x: (x[0], x[1].lower()),
                                                       reverse=True)]
        _UPDATED_CACHE["time"] = now
    return _UPDATED_CACHE["apps"]


def draw_poster(rect, app: str, on: bool, subtitle: str = "", badge: str = ""):
    """An add-on card: its art on a panel, the name and a subtitle below."""
    f = UI_FONTS
    art = pygame.Rect(rect.x, rect.y, rect.w, rect.w)
    if on:
        art = art.inflate(S(8), S(8))
    radius = max(S(10), art.w // 10)
    shadow = pygame.Surface(art.size, pygame.SRCALPHA)
    pygame.draw.rect(shadow, (0, 0, 0, 120), shadow.get_rect(), border_radius=radius)
    screen.blit(shadow, art.move(0, S(6)))
    tint = monogram_color(app)
    screen.blit(launcher_gradient(art.size, mix(CARD_HI, tint, 0.22), mix(CARD, BG, 0.3), radius, vertical=True),
                art.topleft)
    logo = app_logo(app, (int(art.w * 0.7), int(art.h * 0.7)))
    if logo is not None:
        screen.blit(logo, logo.get_rect(center=art.center))
    else:
        mono = pygame.Rect(0, 0, int(art.w * 0.56), int(art.w * 0.56))
        mono.center = art.center
        draw_monogram(screen, mono, app, f["monogram"])
    if on:
        pygame.draw.rect(screen, FG, art, width=max(2, S(3)), border_radius=radius)
    if badge:
        img = f["small"].render(badge, True, CHIP_FG)
        chip = pygame.Rect(0, 0, img.get_width() + S(18), img.get_height() + S(8))
        chip.topright = (art.right - S(10), art.y + S(10))
        pygame.draw.rect(screen, CHIP_BG, chip, border_radius=chip.h // 2)
        screen.blit(img, img.get_rect(center=chip.center))
    if queued(app):
        draw_chip(screen, t("queued"), f["small"], (art.x + S(10), art.y + S(10)), ON_ACCENT, ACCENT)
    y = art.bottom + S(10)
    name = fit_text(app, f["tile"], rect.w - (S(26) if installed_cached(app) else 0))
    draw_text(screen, name, f["tile"], FG if on else TEXT_SOFT, (rect.x, y))
    if installed_cached(app):
        draw_check_badge(screen, (rect.x + f["tile"].size(name)[0] + S(14), y + f["tile"].get_height() // 2),
                         S(9), SUCCESS)
    if subtitle:
        draw_text(screen, fit_text(subtitle, f["small"], rect.w), f["small"], MUTED,
                  (rect.x, y + f["tile"].get_height() + S(2)))


def poster_height(w: int) -> int:
    f = UI_FONTS
    return w + S(10) + f["tile"].get_height() + S(2) + f["small"].get_height()


class LauncherScreen(MenuScreen):
    """SBUA's home: a sidebar and four pages.

    Home: a carousel of the newest add-ons, then What's New (add-ons whose
    installer changed most recently). Catalog: every add-on, with search,
    category chips and sort. Library: installed add-ons, with the ones that
    have an update. Downloads: the install queue.

    Left from a page's first column, or B, goes to the sidebar; Right or A
    goes back. LB/RB change page anywhere, START opens Downloads and X on the
    sidebar or the Search chip opens search."""

    def __init__(self):
        super().__init__(t("main_title"), TOP_LEVEL or get_top_level())
        self.stats = self.calculate_stats()
        self.page = 0
        self.zone = "content"     # "side" or "content"
        self.side_idx = 0
        self.collapsed = None     # None: collapsed only on narrow screens
        now = pygame.time.get_ticks() / 1000.0
        self.slide, self.slide_time = 0, now
        self.home_zone = "hero"   # "hero" or "row"
        self.row_idx, self.row_first = 0, 0
        self.bar = {"catalog": False, "library": False, "downloads": True}  # focus on the toolbar
        self.bar_idx = {"catalog": 1, "library": 0, "downloads": 0}
        self.grid_idx = {"catalog": 0, "library": 0, "downloads": 0}
        self.grid_scroll = {"catalog": 0, "library": 0, "downloads": 0}
        self.grid_cols = {"catalog": 1, "library": 1, "downloads": 1}
        self.cat_filter = 0       # 0 = All, else DASH_CATEGORIES[i] (What's New skipped)
        self.sort = 0
        self.lib_filter = 0
        self.toast, self.toast_time = "", 0.0
        self.pending_install = None

    # ---- data

    def page_id(self) -> str:
        return LAUNCHER_PAGES[self.page][0]

    def tools(self) -> List[Tuple[str, str, str]]:
        """(id, label, icon) for the sidebar's lower buttons; id is a TOP_LEVEL name."""
        cats = {t(key) for _cat, key in DASH_CATEGORIES}
        icons = {t("custom_wine"): "wine", t("updater"): "update", t("doctor"): "doctor",
                 t("settings"): "gear", t("exit"): "power"}
        items = [(name, name, icons.get(name, "gear")) for name, _d in (self.all_items or []) if name not in cats]
        items.append(("__collapse__", t("nav_expand") if self.is_collapsed() else t("nav_collapse"), "collapse"))
        return items

    def side_items(self) -> List[Tuple[str, str, str]]:
        return [(pid, t(key), icon) for pid, key, icon in LAUNCHER_PAGES] + self.tools()

    def is_collapsed(self) -> bool:
        return self.collapsed if self.collapsed is not None else W < S(1180)

    def carousel(self) -> List[str]:
        apps = [a for a in NEW_APPS if a in APPS][:CAROUSEL_COUNT]
        return apps or sorted(APPS)[:CAROUSEL_COUNT]

    def whats_new(self) -> List[str]:
        return recently_updated()[:WHATS_NEW_ROW]

    def catalog_cats(self) -> List[Tuple[str, str]]:
        return [("", t("lib_all"))] + [(c, t(k)) for c, k in DASH_CATEGORIES if c != WHATS_NEW]

    def catalog_apps(self) -> List[str]:
        cat = self.catalog_cats()[self.cat_filter][0]
        apps = list(CATEGORIES.get(cat, [])) if cat else list(APPS)
        apps = [a for a in dict.fromkeys(apps) if a in APPS]
        sort = CATALOG_SORTS[self.sort]
        if sort == "sort_newest":
            apps.sort(key=lambda a: (ADDED_DATES.get(a, ""), a.lower()), reverse=True)
        elif sort == "sort_updated":
            apps.sort(key=lambda a: (script_date(a), a.lower()), reverse=True)
        else:
            apps.sort(key=str.lower)
        return apps

    def library_apps(self, which: int | None = None) -> List[str]:
        mode = LIBRARY_FILTERS[self.lib_filter if which is None else which]
        if mode == "lib_update_ready":
            return sorted((a for a in APPS if update_ready(a)), key=str.lower)
        if mode == "dash_in_queue":
            return [k for k, _c in INSTALL_QUEUE]
        return sorted((a for a in APPS if installed_cached(a)), key=str.lower)

    def page_apps(self) -> List[str]:
        pid = self.page_id()
        if pid == "catalog":
            return self.catalog_apps()
        if pid == "library":
            return self.library_apps()
        if pid == "downloads":
            return [k for k, _c in INSTALL_QUEUE]
        return []

    def toolbar(self) -> List[str]:
        """The focusable items above a grid page, as ids."""
        pid = self.page_id()
        if pid == "catalog":
            return ["search"] + [f"cat:{i}" for i in range(len(self.catalog_cats()))] + ["sort"]
        if pid == "library":
            items = [f"lib:{i}" for i in range(len(LIBRARY_FILTERS))]
            if self.library_apps(1):
                items.append("update_all")
            return items
        if pid == "downloads":
            return ["start", "clear"] if INSTALL_QUEUE else []
        return []

    def focused(self) -> str | None:
        """The add-on under the cursor on the current page, if any."""
        if self.zone != "content":
            return None
        pid = self.page_id()
        if pid == "home":
            if self.home_zone == "hero":
                apps = self.carousel()
                return apps[self.slide % len(apps)] if apps else None
            apps = self.whats_new()
            return apps[self.row_idx] if 0 <= self.row_idx < len(apps) else None
        if self.bar.get(pid):
            return None
        apps = self.page_apps()
        i = self.grid_idx[pid]
        return apps[i] if 0 <= i < len(apps) else None

    # ---- actions

    def show_toast(self, message: str):
        if message:
            self.toast, self.toast_time = message, pygame.time.get_ticks() / 1000.0

    def set_page(self, i: int, focus: bool = True):
        self.page = i % len(LAUNCHER_PAGES)
        self.side_idx = self.page
        if focus:
            self.zone = "content"
        pid = self.page_id()
        if pid in self.bar and pid != "home":
            self.bar[pid] = pid == "downloads" or not self.page_apps()

    def go_side(self):
        self.zone = "side"
        self.side_idx = self.page

    def next_slide(self, step: int):
        n = len(self.carousel())
        if n:
            self.slide = (self.slide + step) % n
        self.slide_time = pygame.time.get_ticks() / 1000.0

    def activate_side(self):
        ident = self.side_items()[self.side_idx][0]
        pages = [p for p, _k, _i in LAUNCHER_PAGES]
        if ident in pages:
            self.set_page(pages.index(ident))
            return
        if ident == "__collapse__":
            self.collapsed = not self.is_collapsed()
            return
        names = [name for name, _d in self.items]
        if ident in names:
            self.idx = names.index(ident)
            MenuScreen.activate(self)

    def open_search(self):
        self.search_mode = True
        self.search_query = ""

    def start_queue(self):
        if INSTALL_QUEUE:
            jobs = list(INSTALL_QUEUE)
            INSTALL_QUEUE.clear()
            push_screen(RunListScreen(jobs, title=t("installing_from_queue")))

    def press_bar(self):
        pid = self.page_id()
        items = self.toolbar()
        if not items:
            return
        ident = items[max(0, min(self.bar_idx[pid], len(items) - 1))]
        if ident == "search":
            self.open_search()
        elif ident.startswith("cat:"):
            self.cat_filter = int(ident[4:])
            self.grid_idx[pid] = self.grid_scroll[pid] = 0
        elif ident == "sort":
            self.sort = (self.sort + 1) % len(CATALOG_SORTS)
            self.grid_idx[pid] = self.grid_scroll[pid] = 0
        elif ident.startswith("lib:"):
            self.lib_filter = int(ident[4:])
            self.grid_idx[pid] = self.grid_scroll[pid] = 0
        elif ident == "update_all":
            added = 0
            for a in self.library_apps(1):
                if not queued(a):
                    INSTALL_QUEUE.append((a, APPS[a]))
                    added += 1
            self.show_toast(t("lib_queued_updates").format(count=added))
        elif ident == "start":
            self.start_queue()
        elif ident == "clear":
            INSTALL_QUEUE.clear()
            self.show_toast(t("dl_cleared"))

    def press_a(self):
        if self.zone == "side":
            self.activate_side()
            return
        pid = self.page_id()
        if pid != "home" and self.bar.get(pid):
            self.press_bar()
            return
        key = self.focused()
        if not key:
            return
        if pid == "home" and self.home_zone == "hero":
            addon_install(self, key)  # the carousel's labelled Install button
        else:
            self.open_details()

    def focused_list(self) -> List[str]:
        """The list the focused add-on is in: the carousel, What's New or the grid."""
        pid = self.page_id()
        if pid == "home":
            return self.carousel() if self.home_zone == "hero" else self.whats_new()
        return self.page_apps()

    def open_details(self):
        key = self.focused()
        if key:
            addon_details(key, self.focused_list(), self)

    def press_x(self):
        if self.zone == "side":
            self.open_search()
            return
        key = self.focused()
        if key:
            self.show_toast(addon_toggle_queue(key))

    def press_y(self):
        self.open_details()

    def back(self):
        if self.zone == "content":
            pid = self.page_id()
            if pid == "home" and self.home_zone == "row":
                self.home_zone = "hero"
            else:
                self.go_side()

    # ---- movement

    def nav(self, dx: int, dy: int):
        if self.zone == "side":
            items = self.side_items()
            if dy:
                self.side_idx = max(0, min(self.side_idx + dy, len(items) - 1))
                if self.side_idx < len(LAUNCHER_PAGES):  # moving over a page shows it
                    self.set_page(self.side_idx, focus=False)
            elif dx > 0:
                if self.side_idx < len(LAUNCHER_PAGES):
                    self.set_page(self.side_idx)
                else:
                    self.zone = "content"
            return
        pid = self.page_id()
        if pid == "home":
            self.nav_home(dx, dy)
        else:
            self.nav_grid(pid, dx, dy)

    def nav_home(self, dx: int, dy: int):
        if self.home_zone == "hero":
            if dy > 0 and self.whats_new():
                self.home_zone = "row"
            elif dx < 0 and self.slide == 0:
                self.go_side()
            elif dx:
                self.next_slide(dx)
            return
        cols = max(1, getattr(self, "home_cols", 1))
        rows = getattr(self, "home_rows", 1)
        n = len(self.whats_new())
        if dy < 0 and (rows == 1 or self.row_idx < cols):
            self.home_zone = "hero"
        elif dy and rows > 1:
            new = self.row_idx + dy * cols
            if 0 <= new < n:
                self.row_idx = new
            elif dy > 0 and (n - 1) // cols > self.row_idx // cols:
                self.row_idx = n - 1
        elif dx < 0 and (self.row_idx == 0 or (rows > 1 and self.row_idx % cols == 0)):
            self.go_side()
        elif dx:
            self.row_idx = max(0, min(self.row_idx + dx, n - 1))

    def nav_grid(self, pid: str, dx: int, dy: int):
        apps = self.page_apps()
        items = self.toolbar()
        if self.bar[pid]:
            i = self.bar_idx[pid]
            if dy > 0 and apps:
                self.bar[pid] = False
            elif dx < 0 and i == 0:
                self.go_side()
            elif dx and items:
                self.bar_idx[pid] = max(0, min(i + dx, len(items) - 1))
            return
        cols = max(1, self.grid_cols[pid])
        i = self.grid_idx[pid]
        if not apps:
            if dy < 0 and items:
                self.bar[pid] = True
            elif dx < 0:
                self.go_side()
            return
        if dx < 0 and i % cols == 0:
            self.go_side()
            return
        if dx:
            new = i + dx
            if 0 <= new < len(apps) and new // cols == i // cols:
                self.grid_idx[pid] = new
        if dy:
            new = i + dy * cols
            if dy < 0 and new < 0:
                if items:
                    self.bar[pid] = True
                return
            if dy > 0 and new >= len(apps) and (len(apps) - 1) // cols > i // cols:
                new = len(apps) - 1
            if 0 <= new < len(apps):
                self.grid_idx[pid] = new

    # ---- touch

    def touch_side(self, i: int):
        self.zone, self.side_idx = "side", i
        self.activate_side()

    def touch_slide(self, step: int):
        self.zone, self.home_zone = "content", "hero"
        self.next_slide(step)

    def touch_row(self, i: int):
        self.zone, self.home_zone, self.row_idx = "content", "row", i
        self.open_details()

    def touch_bar(self, i: int):
        pid = self.page_id()
        self.zone, self.bar[pid], self.bar_idx[pid] = "content", True, i
        self.press_bar()

    def touch_grid(self, i: int):
        pid = self.page_id()
        self.zone, self.bar[pid], self.grid_idx[pid] = "content", False, i
        self.open_details()

    def touch_queue(self, app: str):
        self.show_toast(addon_toggle_queue(app))

    def queue_button(self, rect, app: str, on: bool):
        """The + (or check, once queued) on a card's art: adds it to the queue
        in one tap, without opening its details."""
        art = pygame.Rect(rect.x, rect.y, rect.w, rect.w)
        if on:
            art = art.inflate(S(8), S(8))
        r = max(S(15), art.w // 11)
        c = (art.right - r - S(10), art.bottom - r - S(10))
        if queued(app):
            draw_check_badge(screen, c, r, ACCENT)
        else:
            pygame.draw.circle(screen, mix(BG, (0, 0, 0), 0.35), c, r)
            pygame.draw.circle(screen, DIALOG_BORDER, c, r, width=max(1, S(2)))
            arm, w = int(r * 0.5), max(2, S(3))
            pygame.draw.line(screen, FG, (c[0] - arm, c[1]), (c[0] + arm, c[1]), w)
            pygame.draw.line(screen, FG, (c[0], c[1] - arm), (c[0], c[1] + arm), w)
        hit = S(10)
        touch_action(self, pygame.Rect(c[0] - r - hit, c[1] - r - hit, 2 * (r + hit), 2 * (r + hit)),
                     lambda a=app: self.touch_queue(a))

    def touch_press(self, button: int):
        self.zone = "content"
        return [TOUCH.press(button)]

    # ---- input

    def handle(self, events):
        if self.search_mode:
            MenuScreen.handle(self, events)  # the on-screen keyboard and search
            return
        analog_v, analog_h = process_analog_navigation(events)
        if analog_v or analog_h:
            self.nav(analog_h, analog_v)
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_LEFT:
                    self.nav(-1, 0)
                if e.key == pygame.K_RIGHT:
                    self.nav(1, 0)
                if e.key == pygame.K_UP:
                    self.nav(0, -1)
                if e.key == pygame.K_DOWN:
                    self.nav(0, 1)
                if e.key in (pygame.K_q, pygame.K_PAGEUP):
                    self.set_page(self.page - 1)
                if e.key in (pygame.K_e, pygame.K_PAGEDOWN, pygame.K_TAB):
                    self.set_page(self.page + 1)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.press_a()
                if e.key == pygame.K_x:
                    self.press_x()
                if e.key in (pygame.K_y, pygame.K_a):  # the keyboard hint for Y is A
                    self.press_y()
                if e.key == pygame.K_SPACE:
                    self.set_page(3)
                if e.key == pygame.K_SLASH:
                    self.open_search()
                    return
                if e.key == pygame.K_ESCAPE:
                    if self.zone == "side":
                        clean_exit(0)
                    self.back()
            if e.type == pygame.JOYHATMOTION:
                x, y = e.value
                if x or y:
                    self.nav(x, -y)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button == BTN_A:
                    self.press_a()
                if e.button == BTN_X:
                    self.press_x()
                if e.button == BTN_Y:
                    self.press_y()
                if e.button == BTN_START:
                    if self.page_id() == "downloads":
                        self.start_queue()
                    else:
                        self.set_page(3)
                if e.button == BTN_LB:
                    self.set_page(self.page - 1)
                if e.button == BTN_RB:
                    self.set_page(self.page + 1)
                if e.button == BTN_B:
                    self.back()

    def update(self):
        addon_start_pending(self)
        now = pygame.time.get_ticks() / 1000.0
        if now - self.slide_time > CAROUSEL_SECONDS:
            self.next_slide(1)

    # ---- drawing

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        footer_h = slim_footer_height()
        side = self.draw_sidebar(H - footer_h)
        area = pygame.Rect(side.right + S(32), S(28), W - side.right - S(32) - S(40), H - footer_h - S(28))
        pid = self.page_id()
        if pid == "home":
            self.draw_home(area)
        elif pid == "catalog":
            self.draw_catalog(area)
        elif pid == "library":
            self.draw_library(area)
        else:
            self.draw_downloads(area)

        now = pygame.time.get_ticks() / 1000.0
        if self.toast and now - self.toast_time < 2.0:
            draw_toast_at(self.toast, (area.right, S(20)))

        status = f"{t('queue')}: {len(INSTALL_QUEUE)}" if INSTALL_QUEUE else ""
        key = self.focused()
        if self.zone == "side":
            hints = f"A={t('hint_open')} | X={t('hint_search')} | LB+RB={t('nav_page')}"
        elif key:
            a_label = t("lib_update") if update_ready(key) else (
                t("dash_reinstall") if installed_cached(key) else t("dash_install"))
            x_label = t("dash_remove_queue") if queued(key) else t("dash_add_queue")
            if self.page_id() == "home" and self.home_zone == "hero":
                hints = f"A={a_label} | X={x_label} | Y={t('dash_details')} | LB+RB={t('nav_page')} | START={t('nav_downloads')}"
            else:
                hints = f"A={t('dash_details')} | X={x_label} | LB+RB={t('nav_page')} | START={t('nav_downloads')}"
        elif self.page_id() != "home" and self.bar.get(self.page_id()) and self.toolbar():
            hints = f"A={t('hint_select')} | B={t('hint_return')} | LB+RB={t('nav_page')}"
        else:
            hints = f"B={t('hint_return')} | LB+RB={t('nav_page')}"
        draw_footer(screen, hints, status, footer_h)

        if self.search_mode:
            self.keyboard.draw(screen, self.search_query)

    def draw_sidebar(self, bottom: int) -> pygame.Rect:
        f = UI_FONTS
        collapsed = self.is_collapsed()
        side = pygame.Rect(0, 0, S(84) if collapsed else S(264), bottom)
        screen.blit(launcher_gradient(side.size, mix(PANEL_DARK, BG_TOP, 0.35), PANEL_DARK, vertical=True), side.topleft)
        pygame.draw.line(screen, LINE, (side.right - 1, 0), (side.right - 1, side.bottom))
        pad = S(14)
        y = S(26)
        # Logo, or a small mark when collapsed
        if collapsed:
            mark = pygame.Rect(0, 0, S(48), S(48))
            mark.midtop = (side.centerx, y)
            screen.blit(launcher_gradient(mark.size, mix(ACCENT, FG, 0.2), mix(ACCENT, BG, 0.45), S(12)), mark.topleft)
            img = f["tile"].render("S", True, ON_ACCENT)
            screen.blit(img, img.get_rect(center=mark.center))
            y = mark.bottom + S(26)
        else:
            drew = False
            if WHEEL_SURF is not None:
                try:
                    trimmed = WHEEL_SURF.subsurface(WHEEL_SURF.get_bounding_rect()).copy()
                    lw = side.w - 2 * S(24)
                    lh = int(trimmed.get_height() * lw / trimmed.get_width())
                    if lh > S(64):
                        lh, lw = S(64), int(trimmed.get_width() * S(64) / trimmed.get_height())
                    logo = pygame.transform.smoothscale(trimmed, (lw, lh))
                    screen.blit(logo, (S(24), y))
                    y += lh
                    drew = True
                except Exception:
                    pass
            if not drew:
                img = f["hero"].render("SBUA", True, FG)
                screen.blit(img, (S(24), y))
                y += img.get_height()
            y += S(30)

        items = self.side_items()
        row_h, pitch = S(48), S(56)
        n_pages = len(LAUNCHER_PAGES)
        tools = items[n_pages:]
        tools_top = bottom - S(18) - len(tools) * pitch + (pitch - row_h)
        for i, (ident, label, icon) in enumerate(items):
            if i < n_pages:
                ry = y + i * pitch
            else:
                ry = tools_top + (i - n_pages) * pitch
                if i == n_pages:
                    pygame.draw.line(screen, LINE, (pad + S(6), ry - S(14)), (side.right - pad - S(6), ry - S(14)))
            rect = pygame.Rect(pad, ry, side.w - 2 * pad, row_h)
            touch_action(self, rect, lambda i=i: self.touch_side(i))
            current = i < n_pages and i == self.page
            cursor = self.zone == "side" and i == self.side_idx
            if current:
                screen.blit(launcher_gradient(rect.size, mix(CARD_HI, ACCENT, 0.42), mix(CARD_HI, ACCENT, 0.18),
                                              S(12)), rect.topleft)
            elif cursor:
                pygame.draw.rect(screen, CARD_HI, rect, border_radius=S(12))
            if cursor:
                pygame.draw.rect(screen, FG, rect, width=max(2, S(2)), border_radius=S(12))
            color = FG if (current or cursor) else ICON_IDLE
            if ident == t("exit") and not current:
                color = (240, 110, 110)
            isz = S(24)
            icx = rect.centerx if collapsed else rect.x + S(16) + isz // 2
            draw_icon(screen, icon, (icx, rect.centery), isz, color)
            if not collapsed:
                lx = rect.x + S(16) + isz + S(16)
                draw_text(screen, fit_text(label, f["tile"] if current else f["body"], rect.right - S(52) - lx),
                          f["tile"] if current else f["body"], color, (lx, rect.centery - (f["tile"] if current else f["body"]).get_height() // 2))
            if ident == "downloads" and INSTALL_QUEUE:
                r = S(12)
                c = (rect.right - S(22), rect.centery) if not collapsed else (rect.right - S(8), rect.y + S(8))
                pygame.draw.circle(screen, ACCENT, c, r)
                img = f["small"].render(str(len(INSTALL_QUEUE)), True, ON_ACCENT)
                screen.blit(img, img.get_rect(center=c))
        return side

    def draw_section_title(self, area, y: int, title: str, sub: str = "") -> int:
        f = UI_FONTS
        draw_text(screen, title, f["hero"], FG, (area.x, y))
        y += f["hero"].get_height()
        if sub:
            draw_text(screen, fit_text(sub, f["body"], area.w), f["body"], MUTED, (area.x, y + S(2)))
            y += f["body"].get_height() + S(2)
        return y

    # Home

    def draw_home(self, area):
        f = UI_FONTS
        slides = self.carousel()
        hero_h = max(S(250), min(S(400) if W >= H else S(560), int(area.h * (0.5 if W >= H else 0.34))))
        hero = pygame.Rect(area.x, area.y, area.w, hero_h)
        radius = S(22)
        if slides:
            app = slides[self.slide % len(slides)]
            tint = monogram_color(app)
            hero_img = app_hero(app, hero.size, radius)
            if hero_img is not None:
                screen.blit(hero_img, hero.topleft)
                screen.blit(hero_fade(hero.size, radius), hero.topleft)
            else:
                # The theme's colors, with just a hint of the add-on's own
                left = mix(mix(BG, BG_TOP, 0.6), tint, 0.06)
                right = mix(mix(CARD_HI, ACCENT, 0.32), tint, 0.12)
                screen.blit(launcher_gradient(hero.size, left, right, radius), hero.topleft)
            if self.zone == "content" and self.home_zone == "hero":
                pygame.draw.rect(screen, FG, hero, width=max(2, S(3)), border_radius=radius)

            # Poster on the right (room permitting)
            pad = S(32)
            # A banner is the slide's picture: the logo card would cover its art
            poster_w = int(hero.h * 0.62) if hero.w > S(760) and hero_img is None else 0
            if poster_w:
                # Below the arrows (centered S(36) down, S(21) radius), with a gap
                top = hero.y + S(36) + S(21) + S(16)
                poster = pygame.Rect(0, 0, poster_w, hero.bottom - S(32) - top)
                poster.topright = (hero.right - S(40), top)
                shadow = pygame.Surface(poster.size, pygame.SRCALPHA)
                pygame.draw.rect(shadow, (0, 0, 0, 120), shadow.get_rect(), border_radius=S(16))
                screen.blit(shadow, poster.move(S(4), S(8)))
                screen.blit(launcher_gradient(poster.size, mix(mix(CARD_HI, ACCENT, 0.22), tint, 0.12),
                                              mix(CARD, BG, 0.4), S(16), vertical=True), poster.topleft)
                side = min(poster.w, poster.h)
                logo = app_logo(app, (int(side * 0.8), int(side * 0.8)))
                if logo is not None:
                    screen.blit(logo, logo.get_rect(center=poster.center))
                else:
                    mono = pygame.Rect(0, 0, int(side * 0.62), int(side * 0.62))
                    mono.center = poster.center
                    draw_monogram(screen, mono, app, f["monogram_big"])

            # Slide dots, top left; arrows top right
            dx = hero.x + pad
            dy = hero.y + S(26)
            for i in range(len(slides)):
                w = S(44) if i == self.slide % len(slides) else S(24)
                seg = pygame.Rect(dx, dy, w, S(5))
                pygame.draw.rect(screen, FG if i == self.slide % len(slides) else mix(FG, BG, 0.6), seg,
                                 border_radius=seg.h // 2)
                dx += w + S(8)
            for n, (icon, step) in enumerate((("chevron_left", -1), ("chevron_right", 1))):
                c = (hero.right - S(40) - (1 - n) * S(52), hero.y + S(36))
                if poster_w:
                    c = (c[0], c[1])
                r = S(21)
                circ = pygame.Surface((2 * r, 2 * r), pygame.SRCALPHA)
                pygame.draw.circle(circ, (*BG, 170), (r, r), r)
                screen.blit(circ, (c[0] - r, c[1] - r))
                draw_icon(screen, icon, c, S(20), FG)
                touch_action(self, pygame.Rect(c[0] - r, c[1] - r, 2 * r, 2 * r), lambda s=step: self.touch_slide(s))

            # Text block, bottom left
            text_right = (hero.right - S(40) - poster_w - S(32)) if poster_w else hero.right - pad
            if hero_img is not None:  # leave the banner's art on the right uncovered
                text_right = min(text_right, hero.x + int(hero.w * 0.58))
            tw = text_right - (hero.x + pad)
            lines = wrap(DESCRIPTIONS.get(app, ""), tw, f["body"])[:2]
            btn_h = S(46)
            block = (f["small"].get_height() + S(8) + f["display"].get_height() + S(4) +
                     f["body"].get_height() + S(10) + len(lines) * (f["body"].get_height() + S(3)) + S(16) + btn_h)
            y = hero.bottom - pad - block
            # Kicker: NEW · Added <date>
            kx = hero.x + pad
            pygame.draw.circle(screen, (255, 92, 120), (kx + S(5), y + f["small"].get_height() // 2), S(5))
            kick = f["button"].render(t("home_new").upper(), True, (255, 120, 140))
            screen.blit(kick, (kx + S(16), y))
            added = added_label(app)
            if added:
                img = f["small"].render(f"·  {added}", True, FG)
                screen.blit(img, (kx + S(16) + kick.get_width() + S(10), y + (kick.get_height() - img.get_height()) // 2))
            y += f["small"].get_height() + S(8)
            draw_text(screen, fit_text(app, f["display"], tw), f["display"], FG, (kx, y))
            y += f["display"].get_height() + S(4)
            cat = app_category_label(app)
            if cat:
                draw_text(screen, cat, f["body"], ACCENT, (kx, y))
            y += f["body"].get_height() + S(10)
            for line in lines:
                draw_text(screen, line, f["body"], TEXT_SOFT, (kx, y))
                y += f["body"].get_height() + S(3)
            y += S(16)
            label = t("lib_update") if update_ready(app) else (
                t("dash_reinstall") if installed_cached(app) else t("dash_install"))
            b1 = pygame.Rect(kx, y, action_button_width(label, h=btn_h) + S(8), btn_h)
            draw_action_button(b1, "A", label, True, centered=True)
            touch_action(self, b1, lambda: self.touch_press(BTN_A))
            label2 = t("dash_details")
            b2 = pygame.Rect(b1.right + S(14), y, action_button_width(label2, h=btn_h) + S(8), btn_h)
            draw_action_button(b2, "Y", label2, False, centered=True)
            touch_action(self, b2, lambda: self.touch_press(BTN_Y))
            if installed_cached(app):
                draw_chip(screen, t("installed"), f["small"], (b2.right + S(14), b2.centery - S(12)), BG, SUCCESS)

        # What's New: recently updated add-ons
        y = hero.bottom + S(26)
        row = self.whats_new()
        y = self.draw_section_title(area, y, t("home_whats_new"))
        sub = t("home_whats_new_desc") if row else t("home_loading")
        draw_text(screen, sub, f["body"], MUTED, (area.x, y + S(2)))
        y += f["body"].get_height() + S(16)
        if not row:
            return
        room = area.bottom - y - S(8)
        gap = S(22)
        cw = max(S(100), min(S(190), room - poster_height(0)))
        cols = max(1, (area.w + gap) // (cw + gap))
        ch = poster_height(cw)
        rows = max(1, min(math.ceil(len(row) / cols), (room + gap) // (ch + gap)))
        self.home_cols, self.home_rows = cols, rows
        per_page = cols * rows
        self.row_idx = max(0, min(self.row_idx, len(row) - 1))
        if self.row_idx < self.row_first:
            self.row_first = self.row_idx - self.row_idx % cols
        if self.row_idx >= self.row_first + per_page:
            self.row_first = (self.row_idx // cols - rows + 1) * cols
        self.row_first = max(0, self.row_first)
        for n, i in enumerate(range(self.row_first, min(len(row), self.row_first + per_page))):
            r, c = divmod(n, cols)
            app = row[i]
            rect = pygame.Rect(area.x + c * (cw + gap), y + r * (ch + gap), cw, ch)
            touch_action(self, rect, lambda i=i: self.touch_row(i))
            on = self.zone == "content" and self.home_zone == "row" and i == self.row_idx
            sub = t("updated_on").format(date=nice_date(script_date(app)))
            draw_poster(rect, app, on, sub, t("lib_update") if update_ready(app) else "")
            self.queue_button(rect, app, on)
        # "1 of N" pager on the right of the title
        pages = math.ceil(len(row) / per_page)
        if pages > 1:
            img = f["small"].render(f"{self.row_first // per_page + 1} {t('of')} {pages}", True, MUTED)
            screen.blit(img, (area.right - img.get_width(), y - f["body"].get_height() - S(16) - f["hero"].get_height() // 2))

    # Catalog, Library, Downloads

    def draw_chip_row(self, pid: str, x: int, y: int, right: int, chips: List[Tuple[str, str, bool]]) -> int:
        """Chips (id, label, active) in a row from x; the toolbar cursor is
        outlined. Returns the row's height."""
        f = UI_FONTS
        h = f["body"].get_height() + S(16)
        items = self.toolbar()
        sel = items[self.bar_idx[pid]] if self.bar.get(pid) and self.zone == "content" and items else None
        # Scroll the row so the cursor stays in view
        widths = [f["body"].size(label)[0] + S(30) + (S(26) if ident == "search" else 0) for ident, label, _a in chips]
        start = 0
        if sel in [c[0] for c in chips]:
            k = [c[0] for c in chips].index(sel)
            while start < k and x + sum(widths[start:k + 1]) + S(10) * (k - start) > right:
                start += 1
        cx = x
        for n in range(start, len(chips)):
            ident, label, active = chips[n]
            w = widths[n]
            if cx + w > right:
                break
            rect = pygame.Rect(cx, y, w, h)
            touch_action(self, rect, lambda i=items.index(ident): self.touch_bar(i))
            if active:
                pygame.draw.rect(screen, ACCENT, rect, border_radius=h // 2)
            else:
                pygame.draw.rect(screen, CARD, rect, border_radius=h // 2)
                pygame.draw.rect(screen, DIALOG_BORDER, rect, width=max(1, S(1)), border_radius=h // 2)
            if ident == sel:
                pygame.draw.rect(screen, FG, rect.inflate(S(8), S(8)), width=max(2, S(2)), border_radius=h // 2 + S(4))
            color = ON_ACCENT if active else FG
            tx = rect.x + S(15)
            if ident == "search":
                draw_icon(screen, "search", (tx + S(9), rect.centery), S(18), color)
                tx += S(26)
            draw_text(screen, label, f["body"], color, (tx, rect.centery - f["body"].get_height() // 2))
            cx += w + S(10)
        return h

    def draw_grid(self, pid: str, area, top: int, apps: List[str], subtitle, badge=None, empty: str = ""):
        f = UI_FONTS
        if not apps:
            for i, line in enumerate(wrap(empty, area.w, f["body"])[:3]):
                draw_text(screen, line, f["body"], MUTED, (area.x, top + i * (f["body"].get_height() + S(4))))
            return
        gap_x, gap_y = S(20), S(20)
        target = S(132)
        cols = max(2, (area.w + gap_x) // (target + gap_x))
        cw = (area.w - (cols - 1) * gap_x) // cols
        ch = poster_height(cw)
        self.grid_cols[pid] = cols
        rows_vis = max(1, (area.bottom - top + gap_y) // (ch + gap_y))
        total_rows = math.ceil(len(apps) / cols)
        i = max(0, min(self.grid_idx[pid], len(apps) - 1))
        self.grid_idx[pid] = i
        sel_row = i // cols
        scroll = self.grid_scroll[pid]
        if sel_row < scroll:
            scroll = sel_row
        if sel_row >= scroll + rows_vis:
            scroll = sel_row - rows_vis + 1
        scroll = max(0, min(scroll, max(0, total_rows - rows_vis)))
        self.grid_scroll[pid] = scroll
        first = scroll * cols
        for n in range(first, min(len(apps), first + rows_vis * cols)):
            r, c = divmod(n - first, cols)
            rect = pygame.Rect(area.x + c * (cw + gap_x), top + r * (ch + gap_y), cw, ch)
            touch_action(self, rect, lambda n=n: self.touch_grid(n))
            app = apps[n]
            on = self.zone == "content" and not self.bar[pid] and n == i
            draw_poster(rect, app, on, subtitle(app), badge(app) if badge else "")
            self.queue_button(rect, app, on)
        if total_rows > rows_vis:
            track = pygame.Rect(area.right + S(14), top, S(4), rows_vis * (ch + gap_y) - gap_y)
            pygame.draw.rect(screen, CARD, track, border_radius=track.w // 2)
            thumb = track.copy()
            thumb.h = max(S(24), track.h * rows_vis // total_rows)
            thumb.y = track.y + (track.h - thumb.h) * scroll // max(1, total_rows - rows_vis)
            pygame.draw.rect(screen, MUTED, thumb, border_radius=track.w // 2)

    def draw_catalog(self, area):
        f = UI_FONTS
        apps = self.catalog_apps()
        y = self.draw_section_title(area, area.y, t("nav_catalog"), t("catalog_desc"))
        y += S(18)
        chips = [("search", t("search"), False)]
        chips += [(f"cat:{i}", label, i == self.cat_filter) for i, (_c, label) in enumerate(self.catalog_cats())]
        sort_label = f"{t('sort_label')}: {t(CATALOG_SORTS[self.sort])}"
        sort_w = f["body"].size(sort_label)[0] + S(30)
        h = self.draw_chip_row("catalog", area.x, y, area.right - sort_w - S(16), chips)
        self.draw_chip_row("catalog", area.right - sort_w, y, area.right + S(1), [("sort", sort_label, False)])
        y += h + S(16)
        count = f["small"].render(t("catalog_count").format(count=len(apps)), True, MUTED)
        screen.blit(count, (area.x, y))
        y += count.get_height() + S(12)

        def sub(a):
            return app_category_label(a) or (t("updated_on").format(date=nice_date(script_date(a))) if script_date(a) else "")
        self.draw_grid("catalog", area, y, apps, sub,
                       lambda a: t("lib_update") if update_ready(a) else "")

    def draw_library(self, area):
        installed = self.library_apps(0)
        y = self.draw_section_title(area, area.y, t("nav_library"),
                                    t("library_desc").format(count=len(installed)))
        y += S(18)
        chips = []
        for i, key in enumerate(LIBRARY_FILTERS):
            chips.append((f"lib:{i}", f"{t(key)}  {len(self.library_apps(i))}", i == self.lib_filter))
        ready = self.library_apps(1)
        if ready:
            chips.append(("update_all", t("lib_update_all").format(count=len(ready)), True))
        h = self.draw_chip_row("library", area.x, y, area.right, chips)
        y += h + S(24)
        mode = LIBRARY_FILTERS[self.lib_filter]
        empty = {"lib_installed": t("lib_empty"), "lib_update_ready": t("lib_no_updates"),
                 "dash_in_queue": t("dl_empty")}[mode]

        def sub(a):
            d = last_install_cached(a)
            return t("lib_installed_on").format(date=nice_date(d)) if d else app_category_label(a)
        self.draw_grid("library", area, y, self.library_apps(), sub,
                       lambda a: t("lib_update") if update_ready(a) else "", empty)

    def draw_downloads(self, area):
        jobs = [k for k, _c in INSTALL_QUEUE]
        y = self.draw_section_title(area, area.y, t("nav_downloads"),
                                    t("dl_desc").format(count=len(jobs)) if jobs else t("dl_empty"))
        y += S(18)
        if jobs:
            chips = [("start", t("dl_start"), True), ("clear", t("dl_clear"), False)]
            h = self.draw_chip_row("downloads", area.x, y, area.right, chips)
            y += h + S(24)
        self.draw_grid("downloads", area, y, jobs,
                       lambda a: app_category_label(a), None, t("dl_empty_hint"))


# ------------------------------
# Add-on details: a page that floats over the launcher. Its banner on top,
# the logo, name and tags, the description and dates, and the buttons:
# A Install (Update, Reinstall), X Add to queue, Y Uninstall, B Close.
# Left/Right and LB/RB flip through the list it was opened from; Up/Down
# scroll the description.
# ------------------------------

_DETAIL_FADE: Dict[tuple, pygame.Surface] = {}


def detail_fade(size: Tuple[int, int]) -> pygame.Surface:
    """The banner fading into the panel over its lower half, and a little
    darker on the left behind nothing, so the logo and title stand out."""
    key = (tuple(size), tuple(DIALOG_FILL))
    img = _DETAIL_FADE.get(key)
    if img is None:
        w, h = size
        img = pygame.Surface((w, h), pygame.SRCALPHA)
        for y in range(h):
            f = max(0.0, (y / max(1, h - 1) - 0.45) / 0.55)
            pygame.draw.line(img, (*DIALOG_FILL, int(255 * min(1.0, f ** 1.3))), (0, y), (w, y))
        _DETAIL_FADE.clear()
        _DETAIL_FADE[key] = img
    return img


def draw_logo_card(rect, app: str):
    """The add-on's logo (or monogram) on a raised gradient card."""
    radius = max(S(12), rect.w // 8)
    shadow = pygame.Surface(rect.size, pygame.SRCALPHA)
    pygame.draw.rect(shadow, (0, 0, 0, 140), shadow.get_rect(), border_radius=radius)
    screen.blit(shadow, rect.move(0, S(8)))
    tint = monogram_color(app)
    screen.blit(launcher_gradient(rect.size, mix(CARD_HI, tint, 0.22), mix(CARD, BG, 0.3), radius, vertical=True),
                rect.topleft)
    pygame.draw.rect(screen, DIALOG_BORDER, rect, width=max(1, S(2)), border_radius=radius)
    logo = app_logo(app, (int(rect.w * 0.74), int(rect.h * 0.74)))
    if logo is not None:
        screen.blit(logo, logo.get_rect(center=rect.center))
    else:
        mono = pygame.Rect(0, 0, int(rect.w * 0.6), int(rect.w * 0.6))
        mono.center = rect.center
        draw_monogram(screen, mono, app, UI_FONTS["monogram"])


class DetailsPopup(BaseScreen):
    def __init__(self, owner, apps: List[str], index: int = 0):
        self.owner = owner                  # the screen it was opened from
        self.apps = [a for a in apps if a in APPS] or list(apps)
        self.index = max(0, min(index, len(self.apps) - 1))
        self.scroll = 0                     # description lines scrolled
        self.max_scroll = 0
        self.toast, self.toast_time = "", 0.0
        self.pending = None                 # ("uninstall", app) once confirmed
        self.panel = pygame.Rect(0, 0, 0, 0)

    @property
    def app(self) -> str:
        return self.apps[self.index] if self.apps else ""

    def buttons(self) -> List[Tuple[str, str, str]]:
        """(id, shortcut button, label) for the current add-on."""
        app = self.app
        install = (t("lib_update") if update_ready(app) else
                   t("dash_reinstall") if installed_cached(app) else t("dash_install"))
        out = [("install", "A", install),
               ("queue", "X", t("dash_remove_queue") if queued(app) else t("dash_add_queue"))]
        if installed_cached(app) and UNINSTALL.get(app):
            out.append(("uninstall", "Y", t("uninstall")))
        out.append(("close", "B", t("det_close")))
        return out

    # ---- actions

    def flip(self, step: int):
        if len(self.apps) > 1:
            self.index = (self.index + step) % len(self.apps)
            self.scroll = 0

    def run(self, ident: str):
        app = self.app
        if ident == "install":
            pop_screen()
            if not installed_cached(app) or update_ready(app):
                push_screen(RunListScreen([(app, APPS[app])], title=app))
            else:
                addon_install(self.owner, app)  # asks before installing again
        elif ident == "queue":
            self.toast, self.toast_time = addon_toggle_queue(app), pygame.time.get_ticks() / 1000.0
        elif ident == "uninstall":
            def yes():
                self.pending = ("uninstall", app)
            push_screen(ConfirmDialog(t("uninstall"), [t("det_uninstall_q").format(app=app)], yes, lambda: None))
        elif ident == "close":
            pop_screen()

    def press(self, shortcut: str):
        for ident, key, _label in self.buttons():
            if key == shortcut:
                self.run(ident)
                return

    def update(self):
        if self.pending:
            (_what, app), self.pending = self.pending, None
            pop_screen()
            if hasattr(self.owner, "needs_rescan"):
                self.owner.needs_rescan = True
            push_screen(RunListScreen([(f"{app}{UNINSTALL_SUFFIX}", UNINSTALL[app])],
                                      title=f"{t('uninstall')}: {app}"))

    def move(self, dx: int, dy: int):
        if dx:
            self.flip(dx)
        if dy:
            self.scroll = max(0, min(self.scroll + dy, self.max_scroll))

    def handle(self, events):
        analog_v, analog_h = process_analog_navigation(events)
        if analog_v or analog_h:
            self.move(analog_h, analog_v)
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_LEFT:
                    self.move(-1, 0)
                elif e.key == pygame.K_RIGHT:
                    self.move(1, 0)
                elif e.key == pygame.K_UP:
                    self.move(0, -1)
                elif e.key == pygame.K_DOWN:
                    self.move(0, 1)
                elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.press("A")
                elif e.key == pygame.K_x:
                    self.press("X")
                elif e.key in (pygame.K_y, pygame.K_a):  # the keyboard hint for Y is A
                    self.press("Y")
                elif e.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                    pop_screen()
                elif e.key in (pygame.K_q, pygame.K_PAGEUP):
                    self.flip(-1)
                elif e.key in (pygame.K_e, pygame.K_PAGEDOWN, pygame.K_TAB):
                    self.flip(1)
                return
            if e.type == pygame.JOYHATMOTION:
                x, y = e.value
                if x or y:
                    self.move(x, -y)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button == BTN_A:
                    self.press("A")
                elif e.button == BTN_X:
                    self.press("X")
                elif e.button == BTN_Y:
                    self.press("Y")
                elif e.button in (BTN_B, BTN_BACK):
                    pop_screen()
                elif e.button == BTN_LB:
                    self.flip(-1)
                elif e.button == BTN_RB:
                    self.flip(1)
                return

    # ---- touch

    def touch_button(self, i: int):
        self.run(self.buttons()[i][0])

    # ---- drawing

    def body_lines(self, app: str, width: int):
        """The description, then the dates: (text, font, color) lines."""
        f = UI_FONTS
        lines = []
        for para in (DESCRIPTIONS.get(app, "") or "").split("\n"):
            lines += [(l, f["body"], TEXT_SOFT) for l in (wrap(para, width, f["body"]) or [""])]
        dates = []
        if ADDED_DATES.get(app):
            dates.append(t("det_added").format(date=nice_date(ADDED_DATES[app])))
        if script_date(app):
            dates.append(t("updated_on").format(date=nice_date(script_date(app))))
        if last_install_cached(app):
            dates.append(t("det_installed_on").format(date=nice_date(last_install_cached(app))))
        if dates:
            lines.append(("", f["small"], MUTED))
            lines += [(l, f["small"], MUTED) for l in wrap("  ·  ".join(dates), width, f["small"])]
        return lines

    def tags(self, app: str):
        out = []
        if app in NEW_APPS:
            out.append((t("home_new"), ON_ACCENT, ACCENT))
        if update_ready(app):
            out.append((t("lib_update_ready"), CHIP_FG, CHIP_BG))
        elif installed_cached(app):
            out.append((t("installed"), (12, 40, 26), SUCCESS))
        if queued(app):
            out.append((t("dash_in_queue"), FG, CARD_HI))
        return out

    def draw(self):
        draw_dialog_backdrop(self)
        f = UI_FONTS
        app = self.app
        portrait = H > W
        footer_h = slim_footer_height()
        # A tap outside the panel closes it (registered first, so the panel's own areas win)
        touch_action(self, pygame.Rect(0, 0, W, H), lambda: [TOUCH.press(BTN_B)])

        # Size: as wide as fits, and as tall as its content (up to the screen)
        pad, btn_h, radius = S(36), S(40), S(20)
        ls = S(120) if portrait else S(150)
        pw = W - S(48) if portrait else min(W - S(120), S(1240))
        max_h = H - footer_h - (S(60) if portrait else S(50))
        # About 3:1 at most, like the carousel, so a 16:9 banner keeps its middle
        bh = int(min(pw * 0.42, max_h * 0.42) if portrait else min(pw / 3.0, max_h * 0.55))
        tags = self.tags(app)
        cat = app_category_label(app)
        title_end = (S(8) + (f["body"].get_height() + S(8) if cat else 0)
                     + (f["small"].get_height() + S(10) if tags else 0))
        head = max(int(ls * 0.38), title_end) + S(22)
        lines = self.body_lines(app, pw - 2 * pad)
        line_h = [fnt.get_height() + S(6) for _l, fnt, _c in lines]
        want = bh + head + sum(line_h) + S(30) + btn_h + pad - S(8)
        ph = max(min(max_h, S(520)), min(max_h, want))
        panel = pygame.Rect(0, 0, pw, ph)
        panel.center = (W // 2, (H - footer_h) // 2)
        self.panel = panel
        touch_action(self, panel, lambda: None)
        draw_dialog_panel(panel)

        # Banner
        banner = pygame.Rect(panel.x, panel.y, pw, bh)
        art = app_hero(app, banner.size, radius)
        if art is not None:
            screen.blit(art, banner.topleft)
        else:
            tint = monogram_color(app)
            left = mix(mix(BG, BG_TOP, 0.6), tint, 0.06)
            right = mix(mix(CARD_HI, ACCENT, 0.32), tint, 0.12)
            screen.blit(launcher_gradient(banner.size, left, right, radius), banner.topleft)
        screen.blit(detail_fade(banner.size), banner.topleft)
        pygame.draw.rect(screen, DIALOG_BORDER, panel, width=max(1, S(2)), border_radius=radius)

        # Previous / next, on the banner's top right, as on the Home carousel
        if len(self.apps) > 1:
            r = S(21)
            for n, (kind, step) in enumerate((("chevron_left", -1), ("chevron_right", 1))):
                c = (banner.right - S(36) - r - (1 - n) * (2 * r + S(14)), banner.y + S(36))
                pygame.draw.circle(screen, mix(BG, (0, 0, 0), 0.3), c, r)
                draw_icon(screen, kind, c, S(20), FG)
                touch_action(self, pygame.Rect(c[0] - r, c[1] - r, 2 * r, 2 * r),
                             lambda s=step: self.flip(s))
            pos = f["small"].render(f"{self.index + 1} / {len(self.apps)}", True, TEXT_SOFT)
            screen.blit(pos, pos.get_rect(midright=(banner.right - S(36) - 4 * r - S(30), banner.y + S(36))))

        # Logo card over the banner's lower edge, then the name, category and tags
        logo = pygame.Rect(panel.x + pad, banner.bottom - int(ls * 0.62), ls, ls)
        draw_logo_card(logo, app)
        tx = logo.right + S(26)
        tw = panel.right - pad - tx
        y = banner.bottom - f["hero"].get_height() + S(6)
        draw_text(screen, fit_text(app, f["hero"], tw), f["hero"], FG, (tx, y))
        y += f["hero"].get_height() + S(2)
        if cat:
            draw_text(screen, fit_text(cat, f["body"], tw), f["body"], ACCENT, (tx, y))
            y += f["body"].get_height() + S(8)
        x = tx
        for label, fg, bg in tags:
            img = f["small"].render(label, True, fg)
            chip = pygame.Rect(x, y, img.get_width() + S(22), img.get_height() + S(10))
            if chip.right > panel.right - pad:
                break
            pygame.draw.rect(screen, bg, chip, border_radius=chip.h // 2)
            screen.blit(img, img.get_rect(center=chip.center))
            x = chip.right + S(10)

        # Buttons along the bottom
        by = panel.bottom - pad + S(8) - btn_h
        bx = panel.x + pad
        buttons = self.buttons()
        for i, (ident, key, label) in enumerate(buttons):
            rect = pygame.Rect(bx, by, action_button_width(label, "body", btn_h), btn_h)
            if ident == "close":
                rect.right = panel.right - pad
            draw_action_button(rect, key, label, ident == "install", font_key="body")
            touch_action(self, rect, lambda i=i: self.touch_button(i))
            bx = rect.right + S(12)

        # Description and dates, scrolling between the title and the buttons
        top = banner.bottom + head
        box = pygame.Rect(panel.x + pad, top, pw - 2 * pad, by - S(22) - top)
        fits, total = 0, 0
        for hgt in reversed(line_h):
            if total + hgt > box.h:
                break
            total += hgt
            fits += 1
        self.max_scroll = max(0, len(lines) - fits)
        self.scroll = min(self.scroll, self.max_scroll)
        prev_clip = screen.get_clip()
        screen.set_clip(box)
        yy = box.y
        for (text, fnt, color), hgt in zip(lines[self.scroll:], line_h[self.scroll:]):
            if yy + hgt > box.bottom + S(6):
                break
            draw_text(screen, text, fnt, color, (box.x, yy))
            yy += hgt
        screen.set_clip(prev_clip)
        if self.max_scroll:
            track = pygame.Rect(box.right + S(14), box.y, S(4), box.h)
            pygame.draw.rect(screen, CARD_HI, track, border_radius=S(2))
            th = max(S(30), int(box.h * fits / max(1, len(lines))))
            ty = box.y + int((box.h - th) * self.scroll / self.max_scroll)
            pygame.draw.rect(screen, FG, pygame.Rect(track.x, ty, track.w, th), border_radius=S(2))

        now = pygame.time.get_ticks() / 1000.0
        if self.toast and now - self.toast_time < 2.0:
            draw_toast_at(self.toast, (panel.right - S(20), panel.y + S(70)))

        hints = " | ".join(f"{key}={label}" for _i, key, label in buttons)
        if len(self.apps) > 1:
            hints += f" | LB+RB={t('det_prev_next')}"
        # A solid bar, so the page's own hints don't show through
        pygame.draw.rect(screen, FOOTER_BG, pygame.Rect(0, H - footer_h, W, footer_h))
        draw_footer(screen, hints, "", footer_h)

class ConfirmDialog(BaseScreen):
    def __init__(self, title: str, message: List[str], on_confirm, on_cancel):
        self.title = title
        self.message = message  # List of lines
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self.selected = 0  # 0 = Yes, 1 = No

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        _analog_v, analog_h = process_analog_navigation(events)
        if analog_h != 0:  # Left or Right
            self.selected = 1 - self.selected

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_LEFT, pygame.K_RIGHT):
                    self.selected = 1 - self.selected
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):  # Confirm (Enter)
                    self.activate()
                if e.key == pygame.K_ESCAPE:  # Cancel (Esc)
                    self.on_cancel()
                    pop_screen()
            if e.type == pygame.JOYHATMOTION:
                x, _y = e.value
                if x != 0:
                    self.selected = 1 - self.selected
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):  # A or Start
                    self.activate()
                if e.button in (BTN_B, BTN_BACK):  # B or Back
                    self.on_cancel()
                    pop_screen()

    def activate(self):
        if self.selected == 0:
            self.on_confirm()
        else:
            self.on_cancel()
        pop_screen()

    def draw(self):
        draw_dialog_backdrop(self)
        f = UI_FONTS
        dialog_w = min(W - S(80), S(760))
        line_h = f["body"].get_height() + S(6)
        button_h = S(50)
        # Wrap the message rather than cut it off; empty lines stay as gaps
        lines = []
        for line in self.message:
            lines.extend(wrap(line, dialog_w - S(60), f["body"]) or [""])
        dialog_h = min(H - S(80), S(28) + f["hero"].get_height() + S(18) + line_h * len(lines)
                       + S(24) + button_h + S(28))
        dialog_x = (W - dialog_w) // 2
        dialog_y = (H - dialog_h) // 2
        draw_dialog_panel(pygame.Rect(dialog_x, dialog_y, dialog_w, dialog_h))
        draw_text(screen, fit_text(self.title, f["hero"], dialog_w - S(60)), f["hero"], FG, (dialog_x + S(30), dialog_y + S(28)))

        # Yes and No buttons
        button_w = S(170)
        button_y = dialog_y + dialog_h - button_h - S(28)

        msg_y = dialog_y + S(28) + f["hero"].get_height() + S(18)
        for line in lines:
            if msg_y + line_h > button_y - S(12):
                break  # only on a screen too small for the whole message
            draw_text(screen, line, f["body"], TEXT_SOFT, (dialog_x + S(30), msg_y))
            msg_y += line_h

        for n, (label, color) in enumerate(((t("yes"), ACCENT), (t("no"), (220, 90, 90)))):
            rect = pygame.Rect(0, button_y, button_w, button_h)
            rect.centerx = dialog_x + dialog_w // 2 + (2 * n - 1) * (button_w // 2 + S(12))
            touch_item(self, n, rect, "selected")
            pygame.draw.rect(screen, color if self.selected == n else CARD_HI, rect, border_radius=button_h // 2)
            img = f["tile"].render(label, True, ON_ACCENT if n == 0 and self.selected == n else FG)
            screen.blit(img, img.get_rect(center=rect.center))


class InfoDialog(BaseScreen):
    border_color = None  # the dialog's border and OK button; None: the theme's accent

    def __init__(self, title: str, message: List[str], on_close=None):
        self.title = title
        self.message = message
        self.on_close = on_close

    def handle(self, events):
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_KP_ENTER):
                    if self.on_close:
                        try:
                            self.on_close()
                        except Exception:
                            pass
                    pop_screen()
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_B, BTN_BACK, BTN_START):  # A/B/Back/Start
                    if self.on_close:
                        try:
                            self.on_close()
                        except Exception:
                            pass
                    pop_screen()

    def draw(self):
        draw_dialog_backdrop(self)

        dialog_w = min(W - S(120), S(900))
        dialog_h = min(H - S(120), S(600))
        dialog_x = (W - dialog_w) // 2
        dialog_y = (H - dialog_h) // 2
        dialog_rect = pygame.Rect(dialog_x, dialog_y, dialog_w, dialog_h)
        draw_dialog_panel(dialog_rect, self.border_color or ACCENT)

        draw_text(screen, fit_text(self.title, UI_FONTS["hero"], dialog_w - S(60)), UI_FONTS["hero"], FG,
                  (dialog_x + S(30), dialog_y + S(28)))

        # Message box area
        msg_rect = pygame.Rect(dialog_x + S(30), dialog_y + S(90), dialog_w - S(60), dialog_h - S(160))
        pygame.draw.rect(screen, PANEL_DARK, msg_rect, border_radius=10)

        # Render multi-line text with wrapping
        y = msg_rect.y + S(10)
        for raw_line in self.message:
            if not raw_line:
                y += S(8)
                continue
            for ln in wrap(raw_line, msg_rect.w - S(20), FONT):
                if y > msg_rect.bottom - S(20):
                    break
                draw_text(screen, ln, FONT, TEXT_MSG, (msg_rect.x + S(10), y))
                y += S(22)

        # OK button
        btn_w, btn_h = S(120), S(45)
        btn_rect = pygame.Rect(dialog_x + (dialog_w - btn_w)//2, dialog_y + dialog_h - S(60), btn_w, btn_h)
        pygame.draw.rect(screen, self.border_color or ACCENT, btn_rect, border_radius=btn_h // 2)
        ok_img = UI_FONTS["tile"].render(t("ok"), True, FG if self.border_color else ON_ACCENT)
        screen.blit(ok_img, ok_img.get_rect(center=btn_rect.center))


class ChangelogDialog(BaseScreen):
    """Display changelog on first run when content exists"""
    def __init__(self):
        pass

    def handle(self, events):
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_KP_ENTER):
                    mark_changelog_shown()
                    pop_screen()
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_B, BTN_BACK, BTN_START):
                    mark_changelog_shown()
                    pop_screen()

    def draw(self):
        draw_dialog_backdrop(self)

        dialog_w = min(W - S(120), S(900))
        dialog_h = min(H - S(120), S(700))
        dialog_x = (W - dialog_w) // 2
        dialog_y = (H - dialog_h) // 2
        dialog_rect = pygame.Rect(dialog_x, dialog_y, dialog_w, dialog_h)
        draw_dialog_panel(dialog_rect)

        # Title
        title_text = "What's New"
        draw_text(screen, title_text, UI_FONTS["hero"], FG, (dialog_x + S(30), dialog_y + S(28)))

        # Changelog content area
        msg_rect = pygame.Rect(dialog_x + S(30), dialog_y + S(90), dialog_w - S(60), dialog_h - S(160))
        pygame.draw.rect(screen, PANEL_DARK, msg_rect, border_radius=10)

        # Render changelog text with wrapping
        y = msg_rect.y + S(15)
        for raw_line in CHANGELOG.split('\n'):
            if not raw_line:
                y += S(8)
                continue
            for ln in wrap(raw_line, msg_rect.w - S(20), FONT):
                if y > msg_rect.bottom - S(20):
                    break
                draw_text(screen, ln, FONT, TEXT_MSG, (msg_rect.x + S(10), y))
                y += S(22)

        # Close button
        btn_w, btn_h = S(120), S(45)
        btn_rect = pygame.Rect(dialog_x + (dialog_w - btn_w)//2, dialog_y + dialog_h - S(60), btn_w, btn_h)
        pygame.draw.rect(screen, ACCENT, btn_rect, border_radius=btn_h // 2)
        ok_img = UI_FONTS["tile"].render(t("ok"), True, ON_ACCENT)
        screen.blit(ok_img, ok_img.get_rect(center=btn_rect.center))


class InteractiveDialog(BaseScreen):
    """Dialog for yes/no questions, menu selections, and checklists from bash scripts"""
    def __init__(self, dialog_type: str, title: str, message: str, items: List[str], resp_file: str):
        """
        dialog_type: 'yesno', 'menu', or 'checklist'
        title: Dialog title
        message: Dialog message/question
        items: For menu/checklist: list of alternating tags, descriptions, and status (on/off). For yesno: empty list.
        resp_file: Path to file where response should be written
        """
        self.dialog_type = dialog_type
        self.title = title
        self.message = message.split("\n")  # Split into lines for rendering
        self.resp_file = resp_file
        self.idx = 0
        self.scroll_offset = 0

        if dialog_type == "menu":
            # Parse items as alternating tag/description pairs
            self.options = []
            for i in range(0, len(items), 2):
                if i + 1 < len(items):
                    tag = items[i]
                    desc = items[i + 1]
                    self.options.append((tag, desc))
            self.checked = []  # Not used for menu
        elif dialog_type == "checklist":
            # Parse items as alternating tag/description/status triples
            self.options = []
            self.checked = []
            for i in range(0, len(items), 3):
                if i + 2 < len(items):
                    tag = items[i]
                    desc = items[i + 1]
                    status = items[i + 2]
                    self.options.append((tag, desc))
                    # Status is "on" or "off"
                    self.checked.append(status.lower() == "on")
        else:  # yesno
            self.options = [("0", "Yes"), ("1", "No")]
            self.checked = []

    def handle(self, events):
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.options)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.options)
                if e.key == pygame.K_SPACE:
                    # Toggle checkbox for checklist mode
                    if self.dialog_type == "checklist" and 0 <= self.idx < len(self.checked):
                        self.checked[self.idx] = not self.checked[self.idx]
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.select()
                if e.key == pygame.K_ESCAPE:
                    self.cancel()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.options)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.options)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button == BTN_X:
                    # Toggle checkbox with X button
                    if self.dialog_type == "checklist" and 0 <= self.idx < len(self.checked):
                        self.checked[self.idx] = not self.checked[self.idx]
                if e.button in (BTN_A, BTN_START):
                    self.select()
                if e.button in (BTN_B, BTN_BACK):
                    self.cancel()

    def select(self):
        """User confirmed selection"""
        if self.dialog_type == "checklist":
            # For checklist, return quoted list of selected tags
            selected = [self.options[i][0] for i in range(len(self.options)) if self.checked[i]]
            response = " ".join(f'"{tag}"' for tag in selected)
            self.write_response(response)
        else:
            # For menu/yesno, return single tag
            tag, _label = self.options[self.idx]
            self.write_response(tag)
        pop_screen()

    def cancel(self):
        """User cancelled - write cancel response"""
        if self.dialog_type == "yesno":
            self.write_response("1")  # No/cancel
        else:  # menu/checklist
            self.write_response("")  # Empty string for cancel
        pop_screen()

    def write_response(self, response: str):
        """Write response to file so bash script can continue"""
        try:
            with open(self.resp_file, "w") as f:
                f.write(response)
        except Exception as e:
            print(f"Error writing response to {self.resp_file}: {e}")

    def draw(self):
        draw_dialog_backdrop(self)

        # Dialog box
        dialog_w = min(W - S(80), S(900))
        dialog_h = min(H - S(100), S(700))
        dialog_x = (W - dialog_w) // 2
        dialog_y = (H - dialog_h) // 2
        dialog_rect = pygame.Rect(dialog_x, dialog_y, dialog_w, dialog_h)
        draw_dialog_panel(dialog_rect)

        # Title
        draw_text(screen, fit_text(self.title, UI_FONTS["hero"], dialog_w - S(60)), UI_FONTS["hero"], FG,
                  (dialog_x + S(30), dialog_y + S(28)))

        # Message box area: grows with the message (e.g. a warning that lists
        # apps), leaving room for up to 3 options below it
        msg_y = dialog_y + S(80)
        text_w = dialog_w - S(80)
        needed_h = S(20)
        for raw_line in self.message:
            needed_h += S(8) if not raw_line else S(22) * len(wrap(raw_line, text_w, FONT))
        max_msg_h = dialog_h - S(80) - S(50) - S(30) - min(len(self.options), 3) * S(50)
        msg_h = max(S(120), min(needed_h, max_msg_h))
        msg_rect = pygame.Rect(dialog_x + S(30), msg_y, dialog_w - S(60), msg_h)
        pygame.draw.rect(screen, PANEL_DARK, msg_rect, border_radius=10)

        # Render message text
        y = msg_rect.y + S(10)
        for raw_line in self.message:
            if not raw_line:
                y += S(8)
                continue
            for ln in wrap(raw_line, msg_rect.w - S(20), FONT):
                if y > msg_rect.bottom - S(20):
                    break
                draw_text(screen, ln, FONT, TEXT_MSG, (msg_rect.x + S(10), y))
                y += S(22)

        # Hints
        if self.dialog_type == "checklist":
            hint = f"X={t('hint_toggle') or 'Toggle'} | A={t('hint_confirm') or 'Confirm'} | B={t('hint_cancel') or 'Cancel'}"
        else:
            hint = f"A={t('hint_select') or 'Select'} | B={t('hint_cancel') or 'Cancel'}"
        draw_hints_line(screen, hint, FONT_SMALL, ACCENT, (dialog_x + S(30), msg_rect.bottom + S(15)))

        # Options list area
        list_y = msg_rect.bottom + S(50)
        list_h = dialog_h - (list_y - dialog_y) - S(30)
        item_h = S(50)

        # Calculate scrolling
        visible_items = get_visible_items(list_h, item_h)

        if self.idx < self.scroll_offset:
            self.scroll_offset = self.idx
        elif self.idx >= self.scroll_offset + visible_items:
            self.scroll_offset = self.idx - visible_items + 1

        max_scroll = max(0, len(self.options) - visible_items)
        self.scroll_offset = max(0, min(self.scroll_offset, max_scroll))

        # Draw options (only visible ones)
        for i in range(self.scroll_offset, min(len(self.options), self.scroll_offset + visible_items)):
            tag, label = self.options[i]
            display_index = i - self.scroll_offset
            opt_y = list_y + display_index * item_h

            opt_rect = pygame.Rect(dialog_x + S(30), opt_y, dialog_w - S(60), item_h - S(5))

            if i == self.idx:
                pygame.draw.rect(screen, SELECT, opt_rect, border_radius=8)
                pygame.draw.rect(screen, ACCENT, opt_rect, width=3, border_radius=8)
            else:
                pygame.draw.rect(screen, PANEL_DARK, opt_rect, border_radius=8)

            # Draw checkbox for checklist mode
            text_x = opt_rect.x + S(15)
            if self.dialog_type == "checklist":
                # Draw checkbox
                checkbox_size = S(20)
                checkbox_x = opt_rect.x + S(15)
                checkbox_y = opt_rect.y + (opt_rect.h - checkbox_size) // 2
                checkbox_rect = pygame.Rect(checkbox_x, checkbox_y, checkbox_size, checkbox_size)

                # A tick badge when checked, an empty circle when not. On the
                # selected row (filled with the accent) the badge gets a light
                # edge so it still shows.
                centre = checkbox_rect.center
                radius = checkbox_size // 2 + S(2)
                if self.checked[i]:
                    if i == self.idx:
                        pygame.draw.circle(screen, FG, centre, radius + S(2))
                    draw_check_badge(screen, centre, radius, SUCCESS)
                else:
                    pygame.draw.circle(screen, FG if i == self.idx else MUTED, centre, radius, max(2, S(2)))

                text_x = checkbox_x + checkbox_size + S(15)

            draw_text(screen, label, FONT, FG, (text_x, opt_rect.y + S(12)))

        # Draw scroll indicators if needed
        if len(self.options) > visible_items:
            # Show up arrow if not at top
            if self.scroll_offset > 0:
                arrow_up_y = list_y - S(15)
                pygame.draw.polygon(screen, ACCENT, [
                    (dialog_x + dialog_w // 2, arrow_up_y - S(10)),
                    (dialog_x + dialog_w // 2 - S(10), arrow_up_y),
                    (dialog_x + dialog_w // 2 + S(10), arrow_up_y)
                ])

            # Show down arrow if not at bottom
            if self.scroll_offset + visible_items < len(self.options):
                arrow_down_y = list_y + list_h + S(5)
                pygame.draw.polygon(screen, ACCENT, [
                    (dialog_x + dialog_w // 2, arrow_down_y + S(10)),
                    (dialog_x + dialog_w // 2 - S(10), arrow_down_y),
                    (dialog_x + dialog_w // 2 + S(10), arrow_down_y)
                ])


class MenuSelectionDialog(BaseScreen):
    def __init__(self, title: str, options: List[Tuple[str, str]], callback):
        """
        options: List of (key, label) tuples
        callback: Function to call with selected key
        """
        self.title = title
        self.options = options
        self.callback = callback
        self.idx = 0
        self.scroll_offset = 0

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v == 1:  # Down
            self.idx = (self.idx + 1) % len(self.options)
        elif analog_v == -1:  # Up
            self.idx = (self.idx - 1) % len(self.options)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.options)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.options)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.select()
                if e.key == pygame.K_ESCAPE:
                    pop_screen()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.options)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.options)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.select()
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen()

    def select(self):
        key, _label = self.options[self.idx]
        self.callback(key)
        pop_screen()

    def draw(self):
        draw_dialog_backdrop(self)

        # Dialog box
        dialog_w = min(W - S(80), S(800))
        dialog_h = min(H - S(100), S(600))
        dialog_x = (W - dialog_w) // 2
        dialog_y = (H - dialog_h) // 2
        dialog_rect = pygame.Rect(dialog_x, dialog_y, dialog_w, dialog_h)
        draw_dialog_panel(dialog_rect)

        # Title
        draw_text(screen, fit_text(self.title, UI_FONTS["hero"], dialog_w - S(60)), UI_FONTS["hero"], FG,
                  (dialog_x + S(30), dialog_y + S(28)))

        # Hints
        hint = f"A={t('hint_select')} | B={t('hint_return')}"
        draw_hints_line(screen, hint, FONT_SMALL, ACCENT, (dialog_x + S(30), dialog_y + S(70)))

        # Options list area
        list_y = dialog_y + S(110)
        list_h = dialog_h - S(150)

        # Calculate scrolling
        item_h = S(50)
        visible_items = get_visible_items(list_h, item_h)

        if self.idx < self.scroll_offset:
            self.scroll_offset = self.idx
        elif self.idx >= self.scroll_offset + visible_items:
            self.scroll_offset = self.idx - visible_items + 1

        max_scroll = max(0, len(self.options) - visible_items)
        self.scroll_offset = max(0, min(self.scroll_offset, max_scroll))

        # Draw options
        for i in range(self.scroll_offset, min(len(self.options), self.scroll_offset + visible_items)):
            _key, label = self.options[i]
            display_index = i - self.scroll_offset
            opt_y = list_y + display_index * item_h

            opt_rect = pygame.Rect(dialog_x + S(30), opt_y, dialog_w - S(60), item_h - S(5))

            if i == self.idx:
                pygame.draw.rect(screen, SELECT, opt_rect, border_radius=8)
                pygame.draw.rect(screen, ACCENT, opt_rect, width=3, border_radius=8)
            else:
                pygame.draw.rect(screen, PANEL_DARK, opt_rect, border_radius=8)

            draw_text(screen, label, FONT, FG, (opt_rect.x + S(15), opt_rect.y + S(12)))


class WineTypeMenu(BaseScreen):
    """Menu for selecting Wine/Proton variant type"""
    def __init__(self):
        self.options = [
            ('vanilla', 'Wine & Proton (Vanilla)'),
            ('tkg', 'Wine-TKG-Staging'),
            ('wine-ge', 'Wine-GE Custom'),
            ('ge-proton', 'Proton-GE Custom'),
        ]
        self.idx = 0
        self.scroll_offset = 0
    
    def handle(self, events):
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.options)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.options)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.select()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.options)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.options)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.select()
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return
    
    def select(self):
        wine_type, _label = self.options[self.idx]
        push_screen(WineSelectionScreen(wine_type))
    
    def draw(self):
        draw_background(screen)
        top = draw_screen_header("Select Wine/Proton Version")
        draw_footer(screen, f"A={t('hint_select')} | B={t('hint_return')}")
        pitch, row_h = S(76), S(66)
        first, rows = list_window(len(self.options), self.idx, top, pitch)
        self.scroll_offset = first
        for i in range(first, min(len(self.options), first + rows)):
            _wine_type, label = self.options[i]
            rect = pygame.Rect(S(48), top + (i - first) * pitch, W - 2 * S(48), row_h)
            touch_item(self, i, rect)
            draw_list_row(rect, i == self.idx, label, icon="wine")


class WineSelectionScreen(BaseScreen):
    """Screen for selecting Wine/Proton versions from GitHub releases"""
    def __init__(self, wine_type: str):
        """
        wine_type: 'vanilla', 'tkg', 'wine-ge', or 'ge-proton'
        """
        self.wine_type = wine_type
        self.title = {
            'vanilla': 'Wine & Proton (Vanilla)',
            'tkg': 'Wine-TKG-Staging',
            'wine-ge': 'Wine-GE Custom',
            'ge-proton': 'Proton-GE Custom'
        }.get(wine_type, wine_type)
        
        self.versions = []
        self.idx = 0
        self.scroll_offset = 0
        self.loading = True
        self.error = None
        self.selected_version = None
        
        # Start background fetch
        threading.Thread(target=self._fetch_versions, daemon=True).start()
    
    def _fetch_versions(self):
        """Fetch available wine versions from GitHub API"""
        try:
            import json
            
            repos = {
                'vanilla': ('Kron4ek/Wine-Builds', None),
                'tkg': ('Kron4ek/Wine-Builds', 'staging-tkg'),
                'wine-ge': ('GloriousEggroll/wine-ge-custom', None),
                'ge-proton': ('GloriousEggroll/proton-ge-custom', None)
            }
            
            owner_repo, filter_str = repos.get(self.wine_type, ('Kron4ek/Wine-Builds', None))
            
            api_url = f"https://api.github.com/repos/{owner_repo}/releases?per_page=100"
            req = urllib.request.Request(api_url, headers={"User-Agent": "BUA"})
            
            with urllib.request.urlopen(req, timeout=10) as response:
                releases = json.loads(response.read().decode('utf-8'))
            
            # Filter and sort versions
            for release in releases:
                tag = release.get('tag_name', '')
                name = release.get('name', tag)
                
                # Apply filter if needed
                if filter_str and not any(filter_str in asset.get('name', '') for asset in release.get('assets', [])):
                    continue
                
                # Check for valid assets
                if any(asset.get('name', '').endswith(('.tar.xz', '.tar.gz')) for asset in release.get('assets', [])):
                    self.versions.append({'tag': tag, 'name': name})
            
            if not self.versions:
                self.error = "No versions found"
            
        except Exception as e:
            self.error = f"Error fetching versions: {str(e)[:100]}"
        finally:
            self.loading = False
    
    def handle(self, events):
        if self.loading or not self.versions:
            for e in events:
                if e.type == pygame.QUIT:
                    pygame.quit(); sys.exit(0)
                if e.type == pygame.KEYDOWN:
                    if e.key == pygame.K_ESCAPE:
                        pop_screen(); return
                if e.type == pygame.JOYBUTTONDOWN:
                    if e.button in (BTN_B, BTN_BACK):
                        pop_screen(); return
            return
        
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.versions)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.versions)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.select_version()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.versions)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.versions)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.select_version()
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return
    
    def select_version(self):
        """Install selected wine version"""
        version = self.versions[self.idx]
        tag = version['tag']

        # Build inline installation script based on wine type
        repos = {
            'vanilla': ('Kron4ek/Wine-Builds', 'amd64.tar.xz', None),
            'tkg': ('Kron4ek/Wine-Builds', 'amd64.tar.xz', 'staging-tkg'),
            'wine-ge': ('GloriousEggroll/wine-ge-custom', 'x86_64.tar.xz', None),
            'ge-proton': ('GloriousEggroll/proton-ge-custom', 'tar.gz', None)
        }

        repo, file_ext, filter_str = repos.get(self.wine_type, ('Kron4ek/Wine-Builds', 'amd64.tar.xz', None))

        # Build filter clause for asset selection
        if filter_str:
            filter_clause = f'| select(.name | contains("{filter_str}"))'
        else:
            filter_clause = ''
        # GE-Proton 11+ ships an x86_64 and an aarch64 tarball (older releases
        # one, without an architecture in its name): never the ARM one here.
        # contains, not test: Batocera's jq has no regex support.
        filter_clause += ' | select((.name | contains("aarch64") or contains("arm64")) | not)'

        # Create inline installation script
        # Build the jq filter with proper escaping
        jq_filter = f'.[] | select(.tag_name == "{tag}") | .assets[] {filter_clause} | select(.name | endswith("{file_ext}")) | .browser_download_url'

        install_script = f'''set -e
INSTALL_DIR="/userdata/system/wine/custom/"
VERSION="{tag}"
REPO="{repo}"
FILE_EXT="{file_ext}"

echo "Fetching release information for $VERSION..."
release_data=$(curl -s "https://api.github.com/repos/$REPO/releases?per_page=100")

echo "Finding download URL..."
url=$(echo "$release_data" | jq -r '{jq_filter}' | head -n1)

if [[ -z "$url" ]]; then
    echo "No compatible download found for $VERSION"
    exit 1
fi

echo "Creating directory..."
mkdir -p "$INSTALL_DIR/wine-$VERSION"
cd "$INSTALL_DIR/wine-$VERSION"

echo "Downloading $VERSION from $url..."
wget -q --tries=10 --no-check-certificate --no-cache --no-cookies --show-progress -O "wine-$VERSION.$FILE_EXT" "$url"

if [ -f "wine-$VERSION.$FILE_EXT" ]; then
    echo "Unpacking Wine $VERSION..."
    tar --strip-components=1 -xf "wine-$VERSION.$FILE_EXT"
    rm "wine-$VERSION.$FILE_EXT"
    echo "Installation of Wine $VERSION complete!"
else
    echo "Failed to download Wine $VERSION"
    exit 1
fi'''

        push_screen(RunListScreen([(f"{self.title} - {tag}", install_script)], title=self.title))
    
    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        if self.loading:
            top = draw_screen_header(self.title)
            draw_spinner(screen, (S(48) + S(14), top + S(14)), S(14), ACCENT)
            draw_text(screen, "Fetching available versions from GitHub...", f["body"], MUTED,
                      (S(48) + S(40), top + S(14) - f["body"].get_height() // 2))
            draw_footer(screen, f"B={t('hint_return')}")
            return
        if self.error:
            top = draw_screen_header(f"{self.title} - Error")
            draw_text(screen, self.error, f["body"], (232, 92, 92), (S(48), top))
            draw_footer(screen, f"B={t('hint_return')}")
            return

        top = draw_screen_header(self.title, f"{len(self.versions)} versions")
        draw_footer(screen, f"A={t('hint_select')} | B={t('hint_return')}")
        pitch, row_h = S(76), S(66)
        first, rows = list_window(len(self.versions), self.idx, top, pitch)
        self.scroll_offset = first
        for i in range(first, min(len(self.versions), first + rows)):
            version = self.versions[i]
            rect = pygame.Rect(S(48), top + (i - first) * pitch, W - 2 * S(48), row_h)
            touch_item(self, i, rect)
            draw_list_row(rect, i == self.idx, version["name"], f"Tag: {version['tag']}", icon="wine")


class ChecklistScreen(BaseScreen):
    def __init__(self, category: str, app_keys: List[str]):
        global SELECTED_APPS
        self.category = category
        self.all_items = app_keys
        self.items = app_keys  # Filtered list
        self.idx = 0
        # Use global SELECTED_APPS, initialize new keys if needed
        for k in self.all_items:
            if k not in SELECTED_APPS:
                SELECTED_APPS[k] = False
        self.queue_message = ""
        self.queue_message_time = 0
        self.search_mode = False
        self.search_query = ""
        self.last_action_time = 0
        self.action_cooldown = 0.2  # 200ms cooldown to prevent double inputs
        self.keyboard = OnScreenKeyboard()
        self.cols = 1        # grid columns from the last draw, for navigation
        self.scroll_row = 0  # first grid row on screen

    def move(self, dx: int, dy: int):
        """Move the selection around the grid; left/right stay on the row."""
        if not self.items:
            return
        n, cols = len(self.items), max(1, self.cols)
        if dx:
            new = self.idx + dx
            if 0 <= new < n and new // cols == self.idx // cols:
                self.idx = new
        if dy:
            new = self.idx + dy * cols
            # Down from a row above a shorter last row lands on its last tile
            if dy > 0 and new >= n and (n - 1) // cols > self.idx // cols:
                new = n - 1
            if 0 <= new < n:
                self.idx = new

    def handle(self, events):
        current_time = pygame.time.get_ticks() / 1000.0
        # Category screens do not support on-screen keyboard search

        # Process analog stick for navigation (arcade cabinet support)
        analog_v, analog_h = process_analog_navigation(events)
        if analog_v or analog_h:
            self.move(analog_h, analog_v)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pop_screen()
                    return
                if e.key == pygame.K_DOWN:
                    self.move(0, 1)
                if e.key == pygame.K_UP:
                    self.move(0, -1)
                if e.key == pygame.K_LEFT:
                    self.move(-1, 0)
                if e.key == pygame.K_RIGHT:
                    self.move(1, 0)
                # Match hints: Enter toggles selection (A)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    if current_time - self.last_action_time > self.action_cooldown:
                        key = self.items[self.idx]
                        # Special handling for Custom Wine - show wine type menu instead
                        if key == "Custom Wine":
                            push_screen(WineTypeMenu())
                        else:
                            SELECTED_APPS[key] = not SELECTED_APPS[key]
                        self.last_action_time = current_time
                # A to select all / deselect all (keyboard)
                if e.key == pygame.K_a:
                    if all(SELECTED_APPS.get(k, False) for k in self.items):
                        for key in self.items:
                            SELECTED_APPS[key] = False
                    else:
                        for key in self.items:
                            SELECTED_APPS[key] = True
                # Space opens the queue/add action (Start)
                if e.key == pygame.K_SPACE:
                    if current_time - self.last_action_time > self.action_cooldown:
                        self.install_selected()
                        self.last_action_time = current_time
                # (Removed keyboard Y shortcut; A handles select all per hints)
            if e.type == pygame.JOYHATMOTION:
                # hat y is +1 for up, the screen's y runs down
                x, y = e.value
                if x or y:
                    self.move(x, -y)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A,):  # A
                    if current_time - self.last_action_time > self.action_cooldown:
                        key = self.items[self.idx]
                        # Special handling for Custom Wine - show wine type menu instead
                        if key == "Custom Wine":
                            push_screen(WineTypeMenu())
                        else:
                            SELECTED_APPS[key] = not SELECTED_APPS[key]
                        self.last_action_time = current_time
                if e.button in (BTN_START,):  # Start
                    if current_time - self.last_action_time > self.action_cooldown:
                        self.install_selected()
                        self.last_action_time = current_time
                if e.button in (BTN_B, BTN_BACK):  # B/Back
                    pop_screen(); return
                if e.button == BTN_Y:  # Y button -> toggle select all
                    if all(SELECTED_APPS.get(k, False) for k in self.items):
                        for key in self.items:
                            SELECTED_APPS[key] = False
                    else:
                        for key in self.items:
                            SELECTED_APPS[key] = True

    def filter_items(self):
        """
        Filter the visible app list (by key or description) within this category.
        Previously this mistakenly filtered TOP_LEVEL tuples, breaking search.
        """
        q = self.search_query.lower().strip()
        if not q:
            self.items = list(self.all_items)
        else:
            def matches(k: str) -> bool:
                if q in k.lower():
                    return True
                return q in DESCRIPTIONS.get(k, "").lower()
            self.items = [k for k in self.all_items if matches(k)]
        self.idx = 0

    def install_selected(self):
        selected_items = [(k, APPS[k]) for k, v in SELECTED_APPS.items() if v]

        if selected_items:
            # Check if any are already installed
            already_installed = [(k, cmd) for k, cmd in selected_items if is_installed(k)]
            not_installed = [(k, cmd) for k, cmd in selected_items if not is_installed(k)]
            
            if already_installed and not not_installed:
                # All selected are already installed - show confirmation
                names = [k for k, _ in already_installed]
                last_date = get_last_install_date(names[0])
                
                if len(already_installed) == 1:
                    msg = [
                        f"{names[0]} {t('previously_installed')}",
                        f"{t('last_installed')} {last_date}",
                        "",
                        t("install_again")
                    ]
                else:
                    msg = [
                        f"{len(already_installed)} {t('selected_installed')}",
                        f"{t('last_prefix')} {last_date})",
                        "",
                        t("install_them_again")
                    ]
                
                def on_confirm():
                    for item in already_installed:
                        if item not in INSTALL_QUEUE:
                            INSTALL_QUEUE.append(item)
                    for k in SELECTED_APPS:
                        SELECTED_APPS[k] = False
                    self.queue_message = f"{t('added')} {len(already_installed)} {t('to_queue')}"
                    self.queue_message_time = pygame.time.get_ticks() / 1000.0
                
                def on_cancel():
                    pass

                push_screen(ConfirmDialog(t("reinstall_confirmation"), msg, on_confirm, on_cancel))
                
            else:
                # Add all to queue (with confirmation if some are installed)
                if already_installed:
                    names = ", ".join([k for k, _ in already_installed[:3]])
                    if len(already_installed) > 3:
                        names += f" {t('and')} {len(already_installed) - 3} {t('more')}"

                    msg = [
                        f"{t('some_installed')} {names}",
                        "",
                        f"{t('items_to_queue')}"
                    ]
                    
                    def on_confirm():
                        for item in selected_items:
                            if item not in INSTALL_QUEUE:
                                INSTALL_QUEUE.append(item)
                        for k in SELECTED_APPS:
                            SELECTED_APPS[k] = False
                        self.queue_message = f"{t('added')} {len(selected_items)} {t('to_queue')}"
                        self.queue_message_time = pygame.time.get_ticks() / 1000.0

                    def on_cancel():
                        pass

                    push_screen(ConfirmDialog(t("add_to_queue"), msg, on_confirm, on_cancel))
                else:
                    # None installed, add directly
                    for item in selected_items:
                        if item not in INSTALL_QUEUE:
                            INSTALL_QUEUE.append(item)
                    for k in SELECTED_APPS:
                        SELECTED_APPS[k] = False
                    self.queue_message = f"{t('added')} {len(selected_items)} {t('to_queue')}"
                    self.queue_message_time = pygame.time.get_ticks() / 1000.0
        else:
            # No items selected - show queue
            push_screen(QueueScreen())

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        margin = S(48)
        top_y = S(28)
        installed_count = sum(1 for k in self.all_items if is_installed(k))

        # Header: category name, counts, and the "added to queue" message
        draw_text(screen, self.category, f["hero"], FG, (margin, top_y))
        sub_y = top_y + f["hero"].get_height() + S(4)
        draw_text(screen, f"{t('installed')}: {installed_count}/{len(self.all_items)}     {t('queue')}: {len(INSTALL_QUEUE)}",
                  f["body"], MUTED, (margin, sub_y))
        current_time = pygame.time.get_ticks() / 1000.0
        if self.queue_message and (current_time - self.queue_message_time) < 2.0:
            img = f["body"].render(self.queue_message, True, ON_ACCENT)
            chip = pygame.Rect(0, 0, img.get_width() + S(28), img.get_height() + S(14))
            chip.topright = (W - margin, top_y + S(6))
            pygame.draw.rect(screen, ACCENT, chip, border_radius=chip.h // 2)
            screen.blit(img, img.get_rect(center=chip.center))

        any_selected = any(SELECTED_APPS.get(k, False) for k in self.items) if self.items else False
        all_selected = all(SELECTED_APPS.get(k, False) for k in self.items) if self.items else False
        y_label = t("hint_remove_all") if all_selected else t("hint_add_all")
        start_label = t("hint_start") if any_selected else t("queue")
        footer_h = draw_footer(
            screen,
            f"A={t('hint_toggle')} | Y={y_label} | Start={start_label} | B={t('hint_return')}",
            f"{t('input')}: {input_style_label()}",
        )

        grid_top = sub_y + f["body"].get_height() + S(26)
        grid_bottom = H - footer_h - S(20)
        if not self.items:
            draw_text(screen, t("no_addons_category"), f["body"], MUTED, (margin, grid_top))
            return

        # Grid of app tiles on the left, details of the selected app on the right
        panel_w = max(S(300), int(W * 0.3))
        panel = pygame.Rect(W - margin - panel_w, grid_top, panel_w, grid_bottom - grid_top)
        grid_w = panel.x - S(32) - margin
        gap = S(16)
        cols = max(1, (grid_w + gap) // (S(150) + gap))
        tile_w = (grid_w - (cols - 1) * gap) // cols
        grid_h = grid_bottom - grid_top
        rows_visible = max(1, (grid_h + gap) // (int(tile_w * 0.8) + gap))
        tile_h = min(int(tile_w * 1.05), (grid_h - (rows_visible - 1) * gap) // rows_visible)
        self.cols = cols
        total_rows = math.ceil(len(self.items) / cols)
        sel_row = self.idx // cols
        if sel_row < self.scroll_row:
            self.scroll_row = sel_row
        if sel_row >= self.scroll_row + rows_visible:
            self.scroll_row = sel_row - rows_visible + 1
        self.scroll_row = max(0, min(self.scroll_row, total_rows - rows_visible))

        first = self.scroll_row * cols
        shown = range(first, min(len(self.items), first + rows_visible * cols))
        for i in [i for i in shown if i != self.idx] + ([self.idx] if self.idx in shown else []):
            r, c = divmod(i - first, cols)
            rect = pygame.Rect(margin + c * (tile_w + gap), grid_top + r * (tile_h + gap), tile_w, tile_h)
            key = self.items[i]
            touch_item(self, i, rect)
            draw_app_tile(screen, rect, key, i == self.idx, SELECTED_APPS.get(key, False), is_installed(key))

        # Scroll bar when not every row fits
        if total_rows > rows_visible:
            track = pygame.Rect(panel.x - S(18), grid_top, S(4), grid_bottom - grid_top)
            pygame.draw.rect(screen, CARD, track, border_radius=track.w // 2)
            thumb = track.copy()
            thumb.h = max(S(24), track.h * rows_visible // total_rows)
            thumb.y = track.y + (track.h - thumb.h) * self.scroll_row // max(1, total_rows - rows_visible)
            pygame.draw.rect(screen, MUTED, thumb, border_radius=track.w // 2)

        draw_app_details(screen, panel, self.items[self.idx])


class GlobalSearchScreen(BaseScreen):
    def __init__(self, query: str, app_keys: List[str]):
        global SELECTED_APPS
        self.query = query
        self.all_items = app_keys  # flat list of matching keys
        self.items = app_keys
        self.idx = 0
        # Use global SELECTED_APPS, initialize new keys if needed
        for k in self.all_items:
            if k not in SELECTED_APPS:
                SELECTED_APPS[k] = False
        self.queue_message = ""
        self.queue_message_time = 0
        self.last_action_time = 0
        self.action_cooldown = 0.2
        # Build grouped flat list with non-selectable headers
        self.key_to_cat = {}
        for cat, keys in CATEGORIES.items():
            for k in keys:
                if k in self.all_items and k not in self.key_to_cat:
                    self.key_to_cat[k] = cat
        # Any keys not in CATEGORIES fall into 'Other'
        for k in self.all_items:
            if k not in self.key_to_cat:
                self.key_to_cat[k] = 'Other'
        self.collapsed = set()  # categories currently collapsed
        self.flat = self._build_flat_grouped(self.all_items)

    def _build_flat_grouped(self, app_keys: List[str]):
        grouped: Dict[str, List[str]] = {}
        for k in app_keys:
            grouped.setdefault(self.key_to_cat.get(k, 'Other'), []).append(k)
        # Sort categories by name and items alphabetically
        flat = []
        for cat in sorted(grouped.keys()):
            keys = sorted(grouped[cat])
            flat.append(("header", cat, len(keys)))
            if cat not in self.collapsed:
                for k in keys:
                    flat.append(("app", k))
        return flat

    def handle(self, events):
        current_time = pygame.time.get_ticks() / 1000.0

        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v == 1:  # Down
            self.idx = (self.idx + 1) % len(self.flat)
        elif analog_v == -1:  # Up
            self.idx = (self.idx - 1) % len(self.flat)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.flat)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.flat)
                if e.key == pygame.K_x:
                    self.toggle_header()
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    if current_time - self.last_action_time > self.action_cooldown and self.flat:
                        item = self.flat[self.idx]
                        if item[0] == "app":
                            key = item[1]
                            SELECTED_APPS[key] = not SELECTED_APPS[key]
                            self.last_action_time = current_time
                # A toggles select all in current view (keyboard)
                if e.key == pygame.K_a:
                    # Build list of visible app keys
                    visible_apps = [it[1] for it in self.flat if it[0] == "app"]
                    if all(SELECTED_APPS.get(k, False) for k in visible_apps):
                        for k in visible_apps:
                            SELECTED_APPS[k] = False
                    else:
                        for k in visible_apps:
                            SELECTED_APPS[k] = True
                if e.key == pygame.K_SPACE:
                    if current_time - self.last_action_time > self.action_cooldown:
                        self.install_selected()
                        self.last_action_time = current_time
                # No 'select all' via keyboard; Y is reserved on gamepad only
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.flat)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.flat)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A,):  # A
                    if current_time - self.last_action_time > self.action_cooldown and self.flat:
                        item = self.flat[self.idx]
                        if item[0] == "app":
                            key = item[1]
                            SELECTED_APPS[key] = not SELECTED_APPS[key]
                            self.last_action_time = current_time
                if e.button == BTN_X:  # X -> collapse/expand category
                    self.toggle_header()
                if e.button in (BTN_START,):  # Start -> install
                    if current_time - self.last_action_time > self.action_cooldown:
                        self.install_selected()
                        self.last_action_time = current_time
                if e.button in (BTN_B, BTN_BACK):  # B/Back
                    pop_screen(); return

    def toggle_header(self):
        if not self.flat:
            return
        item = self.flat[self.idx]
        if item[0] == "header":
            cat = item[1]
            if cat in self.collapsed:
                self.collapsed.remove(cat)
            else:
                self.collapsed.add(cat)
            self.flat = self._build_flat_grouped(self.all_items)
            # Keep selection on the same header if possible
            for i, it in enumerate(self.flat):
                if it[0] == "header" and it[1] == cat:
                    self.idx = i
                    break

    def install_selected(self):
        selected_items = [(k, APPS[k]) for k, v in SELECTED_APPS.items() if v]
        if not selected_items:
            push_screen(QueueScreen()); return
        for item in selected_items:
            if item not in INSTALL_QUEUE:
                INSTALL_QUEUE.append(item)
        for k in SELECTED_APPS:
            SELECTED_APPS[k] = False
        self.queue_message = f"Added {len(selected_items)} item(s) to queue"
        self.queue_message_time = pygame.time.get_ticks() / 1000.0

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        margin = S(48)
        top = draw_screen_header(f"{t('search_results')}: '{self.query}'",
                                 f"{t('found')} {len(self.all_items)} add-ons     {t('queue')}: {len(INSTALL_QUEUE)}")
        current_time = pygame.time.get_ticks() / 1000.0
        if self.queue_message and (current_time - self.queue_message_time) < 2.0:
            draw_toast(self.queue_message)

        if not self.all_items:
            draw_text(screen, t("no_search_match"), f["body"], MUTED, (margin, top))
            draw_footer(screen, f"B={t('hint_return')}")
            return

        any_selected = any(SELECTED_APPS.values())
        start_label = t("hint_start") if any_selected else t("queue")
        draw_footer(screen, f"A={t('hint_toggle')} | Start={start_label} | X={t('hint_collapse_expand')} | B={t('hint_return')}")

        # Category headings and the apps under them
        pitch, row_h = S(70), S(60)
        first, rows = list_window(len(self.flat), self.idx, top, pitch)
        for i in range(first, min(len(self.flat), first + rows)):
            item = self.flat[i]
            y = top + (i - first) * pitch
            selected = i == self.idx
            if item[0] == "header":
                cat, count = item[1], item[2]
                rect = pygame.Rect(margin, y + S(8), W - 2 * margin, row_h - S(8))
                if selected:
                    draw_tile(screen, rect, True, radius=S(12))
                # Chevron: right when collapsed, down when expanded
                cx, cy, a = rect.x + S(24), rect.centery, S(7)
                pts = [(cx - a // 2, cy - a), (cx + a // 2, cy), (cx - a // 2, cy + a)] if cat in self.collapsed \
                    else [(cx - a, cy - a // 2), (cx, cy + a // 2), (cx + a, cy - a // 2)]
                pygame.draw.lines(screen, ACCENT, False, pts, max(2, S(3)))
                label = f["tile"].render(cat, True, FG if selected else MUTED)
                lx = rect.x + S(48)
                screen.blit(label, (lx, rect.centery - label.get_height() // 2))
                # Count badge, then a line to the right edge
                img = f["small"].render(str(count), True, ON_ACCENT if selected else FG)
                chip = pygame.Rect(0, 0, max(img.get_width() + S(16), img.get_height() + S(8)), img.get_height() + S(8))
                chip.midleft = (lx + label.get_width() + S(12), rect.centery)
                pygame.draw.rect(screen, ACCENT if selected else CARD_HI, chip, border_radius=chip.h // 2)
                screen.blit(img, img.get_rect(center=chip.center))
                if chip.right + S(16) < rect.right - S(20):
                    pygame.draw.line(screen, TRACK, (chip.right + S(16), rect.centery),
                                     (rect.right - S(20), rect.centery), max(1, S(1)))
                continue
            key = item[1]
            rect = pygame.Rect(margin, y, W - 2 * margin, row_h)
            touch_item(self, i, rect)
            draw_app_row(rect, key, selected, SELECTED_APPS.get(key, False), is_installed(key))


class NoResultsScreen(BaseScreen):
    def __init__(self, query: str):
        self.query = query

    def handle(self, events):
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.search_again(); return
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.search_again(); return
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return

    def search_again(self):
        """Back to the screen the search came from, with the keyboard open on the same text."""
        pop_screen()
        if SCREENS and isinstance(SCREENS[-1], MenuScreen):
            SCREENS[-1].search_mode = True
            SCREENS[-1].search_query = self.query

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        draw_screen_header(t("search_results"))
        footer_h = S(54)
        mid = (H - footer_h) // 2
        draw_icon(screen, "search", (W // 2, mid - S(70)), S(84), TEXT_FAINT)
        title = fit_text(f"{t('no_addons_found')} '{self.query}'", f["hero"], W - S(96))
        img = f["hero"].render(title, True, FG)
        screen.blit(img, img.get_rect(midtop=(W // 2, mid)))
        tip = f["body"].render(t("search_try_again"), True, MUTED)
        screen.blit(tip, tip.get_rect(midtop=(W // 2, mid + img.get_height() + S(12))))
        draw_footer(screen, f"A={t('hint_search_again')} | B={t('hint_return')}")

class QueueScreen(BaseScreen):
    def __init__(self):
        self.idx = 0

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v == 1 and INSTALL_QUEUE:  # Down
            self.idx = (self.idx + 1) % (len(INSTALL_QUEUE) + 1)
        elif analog_v == -1 and INSTALL_QUEUE:  # Up
            self.idx = (self.idx - 1) % (len(INSTALL_QUEUE) + 1)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    if INSTALL_QUEUE:
                        self.idx = (self.idx + 1) % (len(INSTALL_QUEUE) + 1)
                if e.key in (pygame.K_UP,):
                    if INSTALL_QUEUE:
                        self.idx = (self.idx - 1) % (len(INSTALL_QUEUE) + 1)
                # Reorder with PageUp/PageDown (keyboard)
                if e.key == pygame.K_PAGEUP:
                    self.move_item(-1)
                if e.key == pygame.K_PAGEDOWN:
                    self.move_item(1)
                # Clear via Y key
                if e.key == pygame.K_y:
                    # Clear entire queue
                    INSTALL_QUEUE.clear()
                    self.idx = 0
                # Enter key behavior: if on START row, start install; otherwise remove item
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    if self.idx == len(INSTALL_QUEUE) and INSTALL_QUEUE:
                        # On START row - begin install
                        self.start_install()
                    elif 0 <= self.idx < len(INSTALL_QUEUE):
                        # On queue item - remove it
                        INSTALL_QUEUE.pop(self.idx)
                        if self.idx >= len(INSTALL_QUEUE) and self.idx > 0:
                            self.idx -= 1
                # Space key always starts install if queue has items
                if e.key == pygame.K_SPACE:
                    if INSTALL_QUEUE:
                        self.start_install()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1 and INSTALL_QUEUE:
                    self.idx = (self.idx + 1) % (len(INSTALL_QUEUE) + 1)
                elif y == 1 and INSTALL_QUEUE:
                    self.idx = (self.idx - 1) % (len(INSTALL_QUEUE) + 1)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A,):  # A - remove item or start install
                    if self.idx == len(INSTALL_QUEUE) and INSTALL_QUEUE:
                        self.start_install()
                    elif 0 <= self.idx < len(INSTALL_QUEUE):
                        INSTALL_QUEUE.pop(self.idx)
                        if self.idx >= len(INSTALL_QUEUE) and self.idx > 0:
                            self.idx -= 1
                # LB/RB for moving items within the queue
                if e.button == BTN_LB:  # LB
                    self.move_item(-1)
                if e.button == BTN_RB:  # RB
                    self.move_item(1)
                if e.button == BTN_Y:  # Y -> clear entire queue
                    INSTALL_QUEUE.clear()
                    self.idx = 0
                if e.button in (BTN_START,):  # Start - begin install
                    if INSTALL_QUEUE:
                        self.start_install()
                if e.button in (BTN_B, BTN_BACK):  # B/Back
                    pop_screen(); return

    def start_install(self):
        if INSTALL_QUEUE:
            jobs = list(INSTALL_QUEUE)
            INSTALL_QUEUE.clear()
            push_screen(RunListScreen(jobs, title=t("installing_from_queue")))

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        margin = S(48)
        top = draw_screen_header(t("installation_queue"), f"{len(INSTALL_QUEUE)} {t('queue_items')}")

        if not INSTALL_QUEUE:
            draw_text(screen, t("queue_empty"), f["hero"], FG, (margin, top + S(40)))
            draw_text(screen, t("queue_add_items"), f["body"], MUTED, (margin, top + S(40) + f["hero"].get_height() + S(8)))
            draw_footer(screen, f"B={t('hint_return')} | Back={t('hint_back_settings')}")
            return

        on_start_row = self.idx == len(INSTALL_QUEUE)
        a_label = t("hint_start") if on_start_row else t("hint_remove")
        draw_footer(screen, f"A={a_label} | LB={t('hint_move_up')} | RB={t('hint_move_down')} | "
                            f"Y={t('hint_clear')} | Start={t('hint_begin')} | B={t('hint_return')}")

        # Queue items, then the start row as the last item
        pitch, row_h = S(70), S(60)
        total_rows = len(INSTALL_QUEUE) + 1
        first, rows = list_window(total_rows, self.idx, top, pitch)
        for i in range(first, min(total_rows, first + rows)):
            rect = pygame.Rect(margin, top + (i - first) * pitch, W - 2 * margin, row_h)
            touch_item(self, i, rect)
            if i < len(INSTALL_QUEUE):
                name, _cmd = INSTALL_QUEUE[i]
                draw_app_row(rect, name, i == self.idx, installed=is_installed(name), right_text=f"#{i + 1}")
            else:
                selected = i == self.idx
                if selected:
                    rect = rect.inflate(S(8), S(8))
                draw_tile(screen, rect, selected, radius=S(12), fill=ACCENT if selected else QUEUE_IDLE)
                label = f"{t('start_install')} ({len(INSTALL_QUEUE)} {t('items_lowercase')})"
                img = f["tile"].render(label, True, ON_ACCENT if selected else FG)
                tri = S(14)
                cx = rect.centerx - (img.get_width() + tri + S(14)) // 2
                pygame.draw.polygon(screen, ON_ACCENT if selected else FG,
                                    [(cx, rect.centery - tri // 2 - S(2)), (cx, rect.centery + tri // 2 + S(2)), (cx + tri, rect.centery)])
                screen.blit(img, (cx + tri + S(14), rect.centery - img.get_height() // 2))

    def move_item(self, delta: int):
        # Move the currently selected queue item up/down
        if 0 <= self.idx < len(INSTALL_QUEUE):
            new_idx = max(0, min(self.idx + delta, len(INSTALL_QUEUE) - 1))
            if new_idx != self.idx:
                item = INSTALL_QUEUE.pop(self.idx)
                INSTALL_QUEUE.insert(new_idx, item)
                self.idx = new_idx


UNINSTALL_SUFFIX = " (Uninstall)"  # the Updater's uninstall jobs are named "<App> (Uninstall)"


def job_label(name: str) -> str:
    """A job's app name, without the suffix of an uninstall job."""
    return name[:-len(UNINSTALL_SUFFIX)] if name.endswith(UNINSTALL_SUFFIX) else name


def job_verb(name: str) -> str:
    """'Uninstalling' for an uninstall job, 'Installing' for the rest."""
    return t("uninstalling") if name.endswith(UNINSTALL_SUFFIX) else t("installing")


# ---------------------------------------------------------------- Supa Doc
# Supa Doc checks the add-ons, services, desktops and drives for problems and
# fixes the ones you tick. The checks live in supa_doc.py (in this repo, under
# supa-doc/extra), which is downloaded and run with --json; each line it
# prints that starts with "SUPADOC " is one JSON message for these screens.

SUPADOC_URL = "https://raw.githubusercontent.com/KevoBato/sbua/main/supa-doc/extra/supa_doc.py"
SUPADOC_DIR = "/userdata/system/add-ons/supa-doc"
SUPADOC_PY = SUPADOC_DIR + "/supa_doc.py"
SUPADOC_WARN = (240, 176, 64)
SUPADOC_FETCHED = False     # downloaded once per SBUA run
SUPADOC_SYSTEM: Dict[str, str] = {}   # Batocera version, display, free space, from the last checkup
SUPADOC_AREA_ICONS = {
    "Desktop & F1": "monitor", "Services & startup": "power", "Emulators & ES": "games",
    "Ports & scripts": "code", "Add-ons": "toolbox", "Storage": "trash", "Network & clock": "globe",
}
SUPADOC_SECRET = re.compile(r"pass(word|wd)?|token|secret|api[_-]?key|wifi|retroachievements|psk", re.I)

BUILTIN_STRINGS.update({
    "supadoc_home_sub": "Finds and fixes problems with add-ons, services and desktops",
    "supadoc_checkup": "Run a checkup",
    "supadoc_checkup_desc": "Checks {n} areas. Nothing changes until you choose a fix.",
    "supadoc_logs": "Grab logs",
    "supadoc_logs_desc": "The logs the developers ask for, and one file with all of them",
    "supadoc_undo": "Undo a fix",
    "supadoc_undo_desc": "Puts back what an earlier fix changed",
    "supadoc_checking": "Checking {name}",
    "supadoc_checking_sub": "{i} of {n} checks done  ·  {p} problems so far  ·  nothing is changed until you choose",
    "supadoc_checked": "Checked {n} areas at {time}",
    "supadoc_checking_machine": "Checking this machine…",
    "supadoc_nothing_changed": "Nothing has been changed",
    "supadoc_starting": "Getting Supa Doc ready…",
    "supadoc_found": "{n} problems found",
    "supadoc_found_one": "1 problem found",
    "supadoc_found_sub": "{ok} of {n} checks passed  ·  everything changed is backed up and can be undone",
    "supadoc_safe": "Safe fix",
    "supadoc_review": "Review",
    "supadoc_info": "Info",
    "supadoc_what_fix_does": "WHAT THE FIX DOES",
    "supadoc_nothing_to_fix": "Nothing to fix automatically",
    "supadoc_fix_ticked": "Fix {n} ticked",
    "supadoc_tick_some": "Tick a problem to fix",
    "supadoc_ticked_status": "{n} of {m} fixes ticked",
    "supadoc_fix_confirm": "Fix {n} problems?",
    "supadoc_fix_confirm_backup": "Supa Doc backs up everything it changes, so you can undo it.",
    "supadoc_fix_confirm_es": "EmulationStation restarts when you close SBUA.",
    "supadoc_fixing": "Fixing {title}",
    "supadoc_fixing_sub": "{i} of {n} fixes done  ·  please wait",
    "supadoc_preparing": "Checking again before fixing…",
    "supadoc_fixed": "{n} fixed",
    "supadoc_fixed_some": "{n} fixed, {f} failed",
    "supadoc_fixed_sub": "Backed up to {dir}",
    "supadoc_fixed_es": "EmulationStation restarts when you close SBUA.",
    "supadoc_check_again": "Check again",
    "supadoc_done": "Done",
    "supadoc_healthy": "All healthy",
    "supadoc_healthy_sub": "{ok} of {n} checks passed. Your add-ons, services and desktops look good.",
    "supadoc_errors": "{n} checks could not run; see Supa Doc's log in Grab logs.",
    "supadoc_failed": "Supa Doc could not start",
    "supadoc_failed_body": "It could not be downloaded, and there is no copy on this machine yet. Check the network and try again.",
    "supadoc_logs_sub": "Logs the developers may ask for. X saves them all in one file.",
    "supadoc_save_all": "Save all for the developers",
    "supadoc_saving": "Saving the logs…",
    "supadoc_saved": "Logs saved",
    "supadoc_saved_body": "Saved {size} to {path}",
    "supadoc_saved_share": "On a PC, open {share}",
    "supadoc_saved_note": "Send this file to the developers. Lines that may hold passwords, keys or Wi-Fi details were removed.",
    "supadoc_no_logs": "No logs found",
    "supadoc_view": "View",
    "supadoc_ago_min": "{n} min ago",
    "supadoc_ago_hour": "{n} h ago",
    "supadoc_ago_day": "{n} d ago",
    "supadoc_undo_sub": "Each run of fixes can be put back as it was",
    "supadoc_no_undo": "Nothing to undo yet",
    "supadoc_undo_confirm": "Undo this run of fixes?",
    "supadoc_undone": "Undone",
    "supadoc_fixes": "{n} fixes",
    "hint_tick": "Tick",
    "hint_fix": "Fix ticked",
    "hint_page_up": "Page up",
    "hint_page_down": "Page down",
})


def supadoc_fetch() -> str:
    """Download the newest supa_doc.py (once per SBUA run). Returns an error,
    or "" when there is a copy to run, even an older one when offline."""
    global SUPADOC_FETCHED
    if SUPADOC_FETCHED and os.path.isfile(SUPADOC_PY):
        return ""   # tried already this run: use the copy there is
    SUPADOC_FETCHED = True
    try:
        data = fetch_url_with_retry(SUPADOC_URL, {"User-Agent": "SBUA"}, timeout=10, retries=1)
        compile(data, "supa_doc.py", "exec")   # never replace a good copy with a broken one
        os.makedirs(SUPADOC_DIR, exist_ok=True)
        with open(SUPADOC_PY + ".new", "wb") as f:
            f.write(data)
        os.replace(SUPADOC_PY + ".new", SUPADOC_PY)
    except Exception as e:
        if not os.path.isfile(SUPADOC_PY):
            return str(e) or "download failed"
    return ""


def supadoc_run(args: List[str], sink: list):
    """Run supa_doc.py --json <args> in the background. Its messages are
    appended to sink as dicts; {"t": "exit"} comes last. Add-on reinstalls it
    runs get a dialog that answers yes, so nothing waits for a reply."""
    def worker():
        err = supadoc_fetch()
        if err:
            sink.append({"t": "error", "error": err})
            sink.append({"t": "exit"})
            return
        script = 'dialog(){ return 0; }; export -f dialog; exec python3 "$0" "$@"'
        try:
            p = subprocess.Popen(["bash", "-c", script, SUPADOC_PY, "--json", *args], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True, errors="replace")
            for line in p.stdout:
                if line.startswith("SUPADOC "):
                    try:
                        sink.append(json.loads(line[8:]))
                    except ValueError:
                        pass
            p.wait()
        except Exception as e:
            sink.append({"t": "error", "error": str(e)})
        sink.append({"t": "exit"})
    threading.Thread(target=worker, daemon=True).start()


def supadoc_ring(center, r: int, frac: float, color, width: int):
    """A smooth progress ring, drawn at 4x and scaled down."""
    k = 4
    big = r * k
    surf = pygame.Surface((2 * big + 4, 2 * big + 4), pygame.SRCALPHA)
    c = (big + 2, big + 2)
    pygame.draw.circle(surf, TRACK, c, big)
    pygame.draw.circle(surf, (0, 0, 0, 0), c, big - width * k)
    frac = max(0.0, min(frac, 0.9999))
    if frac > 0:
        n = max(2, int(180 * frac))
        ri = big - width * k
        outer = [(c[0] + big * math.cos(-math.pi / 2 + 2 * math.pi * frac * i / n),
                  c[1] + big * math.sin(-math.pi / 2 + 2 * math.pi * frac * i / n)) for i in range(n + 1)]
        inner = [(c[0] + ri * math.cos(-math.pi / 2 + 2 * math.pi * frac * i / n),
                  c[1] + ri * math.sin(-math.pi / 2 + 2 * math.pi * frac * i / n)) for i in range(n, -1, -1)]
        pygame.draw.polygon(surf, color, outer + inner)
    small = pygame.transform.smoothscale(surf, (2 * r + 1, 2 * r + 1))
    screen.blit(small, small.get_rect(center=center))


def supadoc_header(subtitle: str) -> int:
    """Supa Doc's icon, name and subtitle, and the system's details on the
    right. Returns where the content starts."""
    f = UI_FONTS
    x, y = S(48), S(30)
    box = pygame.Rect(x, y, S(56), S(56))
    pygame.draw.rect(screen, CARD, box, border_radius=S(14))
    draw_icon(screen, "doctor", box.center, S(34), ACCENT)
    draw_text(screen, "Supa Doc", f["hero"], FG, (box.right + S(16), y + S(2)))
    draw_text(screen, fit_text(subtitle, f["small"], W // 2), f["small"], MUTED, (box.right + S(16), y + S(36)))
    chips = [SUPADOC_SYSTEM.get(k, "") for k in ("version", "display", "board", "free")]
    cx = W - S(48)
    for c in reversed([c for c in chips if c]):
        cx -= f["small"].size(c)[0] + S(20)
        draw_chip(screen, c, f["small"], (cx, y + S(16)), TEXT_SOFT, CARD)
        cx -= S(8)
    return box.bottom + S(22)


def supadoc_sev(sev: str):
    """A finding's severity: its label and colour."""
    return {"safe": (t("supadoc_safe"), SUCCESS), "review": (t("supadoc_review"), SUPADOC_WARN)}.get(
        sev, (t("supadoc_info"), MUTED))


def supadoc_texts(x: dict) -> Tuple[str, str]:
    """A finding's description without its fix, and the fix without "Fix:"."""
    fix = (x.get("fix_summary") or "").strip()
    detail = (x.get("detail") or "").replace(fix, "").strip() if fix else (x.get("detail") or "").strip()
    if fix.lower().startswith("fix:"):
        fix = fix[4:].strip()
    return detail, fix[:1].upper() + fix[1:]


def supadoc_ago(mtime: float) -> str:
    mins = max(0, int((time.time() - mtime) // 60))
    if mins < 60:
        return t("supadoc_ago_min").replace("{n}", str(mins))
    if mins < 48 * 60:
        return t("supadoc_ago_hour").replace("{n}", str(mins // 60))
    return t("supadoc_ago_day").replace("{n}", str(mins // 1440))


def supadoc_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def supadoc_nav(events):
    """(dx, dy) from the d-pad, arrow keys and analog stick this frame."""
    dx = dy = 0
    av, ah = process_analog_navigation(events)
    dx, dy = ah, av
    for e in events:
        if e.type == pygame.KEYDOWN:
            dx += {pygame.K_LEFT: -1, pygame.K_RIGHT: 1}.get(e.key, 0)
            dy += {pygame.K_UP: -1, pygame.K_DOWN: 1}.get(e.key, 0)
        elif e.type == pygame.JOYHATMOTION:
            dx += e.value[0]
            dy -= e.value[1]
    return max(-1, min(1, dx)), max(-1, min(1, dy))


def supadoc_buttons(events) -> set:
    """The buttons pressed this frame, by name; keys count as buttons too."""
    out = set()
    keys = {pygame.K_RETURN: "A", pygame.K_KP_ENTER: "A", pygame.K_ESCAPE: "B", pygame.K_BACKSPACE: "B",
            pygame.K_x: "X", pygame.K_y: "Y", pygame.K_SPACE: "START", pygame.K_PAGEUP: "LB",
            pygame.K_PAGEDOWN: "RB"}
    pads = {BTN_A: "A", BTN_B: "B", BTN_X: "X", BTN_Y: "Y", BTN_START: "START", BTN_LB: "LB", BTN_RB: "RB"}
    for e in events:
        if e.type == pygame.QUIT:
            clean_exit(0)
        if e.type == pygame.KEYDOWN and e.key in keys:
            out.add(keys[e.key])
        if e.type == pygame.JOYBUTTONDOWN and e.button in pads:
            out.add(pads[e.button])
    return out


class SupaDocScreen(BaseScreen):
    """Home: a checkup, logs, undo. Then the checkup's progress, the problems
    it found (or All healthy), and the fixes as they run."""

    def __init__(self):
        self.mode = "home"   # home, checking, results, healthy, fixing, fixed, failed
        self.home_idx = 0
        self.msgs: list = []
        self.reset_scan()

    def reset_scan(self):
        self.total = 32
        self.checks: List[dict] = []     # {"name", "status"}: waiting, running, ok, problem, error
        self.findings: List[dict] = []
        self.ticked: Dict[str, bool] = {}
        self.idx = 0
        self.fixes: List[dict] = []      # {"key", "title", "state": waiting/running/ok/failed, "result"}
        self.backup = ""
        self.restart_es = False
        self.when = ""

    # ---------------------------------------------------------------- running
    def start_scan(self):
        self.reset_scan()
        self.mode = "checking"
        self.msgs = []
        supadoc_run([], self.msgs)

    def start_fix(self):
        keys = [f["key"] for f in self.findings if f["has_fix"] and self.ticked.get(f["key"])]
        if not keys:
            return
        self.fixes = [{"key": f["key"], "title": f["title"], "state": "waiting", "result": ""}
                      for f in self.findings if f["key"] in keys]
        self.preparing = True
        self.mode = "fixing"
        self.msgs = []
        supadoc_run(["--fix", *keys], self.msgs)

    def update(self):
        while self.msgs:
            self.on_msg(self.msgs.pop(0))

    def on_msg(self, m: dict):
        kind = m.get("t")
        if kind == "error":
            self.error = m.get("error", "")
            self.mode = "failed"
        elif kind == "start":
            self.total = m.get("total", self.total)
            SUPADOC_SYSTEM.update({k: v for k, v in (m.get("system") or {}).items() if v})
            self.checks = [{"name": "", "status": "waiting"} for _ in range(self.total)]
        elif kind == "checking" and m.get("i", -1) < len(self.checks):
            self.checks[m["i"]] = {"name": m.get("name", ""), "status": "running"}
        elif kind == "check" and m.get("i", -1) < len(self.checks):
            self.checks[m["i"]] = {"name": m.get("name", ""), "status": m.get("status", "ok")}
            for f in m.get("findings", []):
                self.findings.append(f)
                self.ticked[f["key"]] = bool(f.get("has_fix") and f.get("on"))
        elif kind == "done":
            order = list(SUPADOC_AREA_ICONS)
            self.findings.sort(key=lambda f: order.index(f["area"]) if f.get("area") in order else len(order))
            self.when = time.strftime("%H:%M")
            self.idx = 0
            self.mode = "results" if self.findings else "healthy"
        elif kind == "preparing":
            self.preparing = True
        elif kind in ("fixing", "fixed"):
            self.preparing = False
            for fx in self.fixes:
                if fx["key"] == m.get("key"):
                    if kind == "fixing":
                        fx["state"] = "running"
                    else:
                        fx["state"] = "ok" if m.get("ok") else "failed"
                        fx["result"] = m.get("result", "")
        elif kind == "finish":
            self.backup = m.get("backup", "")
            self.restart_es = bool(m.get("restart_es"))
            if self.restart_es:
                try:
                    open("/tmp/bua_killall_es_deferred", "a").close()
                except OSError:
                    pass
            for fx in self.fixes:
                if fx["state"] in ("waiting", "running"):
                    fx["state"], fx["result"] = "ok", "already fixed"
            self.mode = "fixed"
        elif kind == "exit" and self.mode in ("checking", "fixing"):
            self.error = ""
            self.mode = "failed"

    # ---------------------------------------------------------------- input
    def handle(self, events):
        dx, dy = supadoc_nav(events)
        b = supadoc_buttons(events)
        mode = self.mode
        if mode == "home":
            if dx or dy:
                self.home_idx = (self.home_idx + (dx or dy)) % 3
            if "A" in b:
                [self.start_scan, lambda: push_screen(SupaDocLogsScreen()),
                 lambda: push_screen(SupaDocUndoScreen())][self.home_idx]()
            elif "B" in b:
                pop_screen()
        elif mode == "checking":
            if "B" in b:   # checking only reads, so it can stop at any time
                self.msgs = []
                self.mode = "home"
        elif mode == "results":
            if dy and self.findings:
                self.idx = max(0, min(len(self.findings) - 1, self.idx + dy))
            f = self.findings[self.idx] if self.findings else None
            if "A" in b and f and f.get("has_fix"):
                self.ticked[f["key"]] = not self.ticked.get(f["key"])
            if "START" in b or "X" in b:
                self.confirm_fix()
            if "Y" in b:
                push_screen(SupaDocUndoScreen())
            if "B" in b:
                self.mode = "home"
        elif mode == "healthy":
            if "Y" in b:
                push_screen(SupaDocUndoScreen())
            elif "A" in b or "B" in b:
                self.mode = "home"
        elif mode == "fixed":
            if "A" in b:
                self.start_scan()
            elif "B" in b:
                self.mode = "home"
        elif mode == "failed":
            if "A" in b or "B" in b:
                self.mode = "home"
        # fixing: no way out until it finishes, so a fix is never cut off

    def confirm_fix(self):
        chosen = [f for f in self.findings if f.get("has_fix") and self.ticked.get(f["key"])]
        if not chosen:
            return
        lines = ["- " + f["title"] for f in chosen[:8]]
        if len(chosen) > 8:
            lines.append(f"… +{len(chosen) - 8}")
        lines += ["", t("supadoc_fix_confirm_backup")]
        if any(f.get("restart_es") for f in chosen):
            lines.append(t("supadoc_fix_confirm_es"))
        push_screen(ConfirmDialog(t("supadoc_fix_confirm").replace("{n}", str(len(chosen))), lines,
                                  self.start_fix, lambda: None))

    # ---------------------------------------------------------------- drawing
    def draw(self):
        draw_background(screen)
        getattr(self, "draw_" + self.mode)()

    def hero(self, top: int) -> pygame.Rect:
        rect = pygame.Rect(S(48), top, W - S(96), S(132))
        draw_tile(screen, rect, radius=S(18))
        return rect

    def draw_home(self):
        f = UI_FONTS
        top = supadoc_header(t("supadoc_home_sub"))
        items = [("doctor", t("supadoc_checkup"), t("supadoc_checkup_desc").replace("{n}", str(self.total))),
                 ("search", t("supadoc_logs"), t("supadoc_logs_desc")),
                 ("update", t("supadoc_undo"), t("supadoc_undo_desc"))]
        gap = S(24)
        tw = (W - S(96) - 2 * gap) // 3
        th = min(S(340), H - top - S(54) - S(60))
        y = top + max(0, (H - S(54) - top - th) // 2 - S(20))
        for i, (icon, title, desc) in enumerate(items):
            r = pygame.Rect(S(48) + i * (tw + gap), y, tw, th)
            sel = i == self.home_idx
            touch_item(self, i, r, "home_idx")
            draw_tile(screen, r, sel, radius=S(22))
            c = (r.centerx, r.y + S(96))
            pygame.draw.circle(screen, PANEL_DARK, c, S(60))
            draw_icon(screen, icon, c, S(64), ACCENT if sel else ICON_IDLE)
            img = f["hero"].render(fit_text(title, f["hero"], r.w - S(40)), True, FG)
            screen.blit(img, img.get_rect(midtop=(r.centerx, c[1] + S(80))))
            yy = c[1] + S(80) + f["hero"].get_height() + S(10)
            for ln in wrap(desc, r.w - S(56), f["body"])[:3]:
                img = f["body"].render(ln, True, MUTED)
                screen.blit(img, img.get_rect(midtop=(r.centerx, yy)))
                yy += f["body"].get_height() + S(2)
        draw_footer(screen, f"A={t('hint_select')}|B={t('hint_return')}")

    def draw_checking(self):
        f = UI_FONTS
        top = supadoc_header(t("supadoc_checking_machine"))
        hero = self.hero(top)
        done = sum(1 for c in self.checks if c["status"] in ("ok", "problem", "error"))
        n = max(1, len(self.checks) or self.total)
        c = (hero.x + S(70), hero.centery)
        supadoc_ring(c, S(44), done / n, ACCENT, S(8))
        pct = f["tile"].render(f"{int(100 * done / n)}%", True, FG)
        screen.blit(pct, pct.get_rect(center=c))
        running = next((x["name"] for x in self.checks if x["status"] == "running"), "")
        title = t("supadoc_checking").replace("{name}", running) if running else t("supadoc_starting")
        tx = hero.x + S(140)
        draw_text(screen, fit_text(title, f["hero"], hero.right - tx - S(24)), f["hero"], FG, (tx, hero.y + S(28)))
        sub = (t("supadoc_checking_sub").replace("{i}", str(done)).replace("{n}", str(n))
               .replace("{p}", str(len(self.findings))))
        draw_text(screen, fit_text(sub, f["body"], hero.right - tx - S(24)), f["body"], MUTED, (tx, hero.y + S(76)))
        # one tile per check
        gy = hero.bottom + S(24)
        avail = H - S(54) - S(16) - gy
        cols = 3
        pitch = S(52)
        while cols < 6 and ((len(self.checks) + cols - 1) // cols) * pitch > avail:
            cols += 1
        rows = max(1, (len(self.checks) + cols - 1) // cols)
        pitch = min(pitch, avail // rows)
        gap = S(14)
        cw = (W - S(96) - gap * (cols - 1)) // cols
        th = pitch - S(8)
        font = f["body"] if cols <= 3 else f["small"]
        for i, ck in enumerate(self.checks):
            r = pygame.Rect(S(48) + (i % cols) * (cw + gap), gy + (i // cols) * pitch, cw, th)
            st = ck["status"]
            draw_tile(screen, r, st == "running", radius=S(10))
            br = max(S(8), min(S(12), th // 3))
            cc = (r.x + S(14) + br, r.centery)
            if st == "ok":
                draw_check_badge(screen, cc, br, SUCCESS)
            elif st in ("problem", "error"):
                pygame.draw.circle(screen, SUPADOC_WARN if st == "problem" else MUTED, cc, br)
                e = f["small"].render("!", True, (30, 20, 10))
                screen.blit(e, e.get_rect(center=cc))
            elif st == "running":
                draw_spinner(screen, cc, br, ACCENT)
            else:
                pygame.draw.circle(screen, TRACK, cc, br, max(2, S(2)))
            name = ck["name"] or "…"
            draw_text(screen, fit_text(name, font, r.right - cc[0] - br - S(24)), font,
                      MUTED if st == "waiting" else FG, (cc[0] + br + S(12), r.centery - font.get_height() // 2))
        draw_footer(screen, f"B={t('hint_cancel')}", status=t("supadoc_nothing_changed"))

    def counts(self):
        out = {"safe": 0, "review": 0, "info": 0}
        for x in self.findings:
            out[x.get("severity", "info")] = out.get(x.get("severity", "info"), 0) + 1
        return out

    def draw_results(self):
        f = UI_FONTS
        n_checks = len(self.checks) or self.total
        bad_checks = sum(1 for c in self.checks if c["status"] == "problem")
        errors = sum(1 for c in self.checks if c["status"] == "error")
        top = supadoc_header(t("supadoc_checked").replace("{n}", str(n_checks)).replace("{time}", self.when))
        hero = self.hero(top)
        nf = len(self.findings)
        c = (hero.x + S(70), hero.centery)
        supadoc_ring(c, S(44), (n_checks - bad_checks) / max(1, n_checks), ACCENT, S(8))
        num = f["display"].render(str(nf), True, FG)
        screen.blit(num, num.get_rect(center=c))
        tx = hero.x + S(140)
        counts = self.counts()
        pills_w = 3 * S(96) + 2 * S(10) + S(24)
        text_w = hero.right - pills_w - tx - S(16)
        title = t("supadoc_found_one") if nf == 1 else t("supadoc_found").replace("{n}", str(nf))
        draw_text(screen, fit_text(title, f["hero"], text_w), f["hero"], FG, (tx, hero.y + S(28)))
        sub = t("supadoc_found_sub").replace("{ok}", str(n_checks - bad_checks - errors)).replace("{n}", str(n_checks))
        draw_text(screen, fit_text(sub, f["body"], text_w), f["body"], MUTED, (tx, hero.y + S(76)))
        px = hero.right - S(24)
        for sev in ("info", "review", "safe"):
            label, color = supadoc_sev(sev)
            label = label.split()[0]
            px -= S(96)
            r = pygame.Rect(px, hero.y + S(30), S(96), S(72))
            pygame.draw.rect(screen, PANEL_DARK, r, border_radius=S(12))
            v = f["hero"].render(str(counts.get(sev, 0)), True, color)
            screen.blit(v, v.get_rect(midtop=(r.centerx, r.y + S(6))))
            lab = f["small"].render(label, True, MUTED)
            screen.blit(lab, lab.get_rect(midbottom=(r.centerx, r.bottom - S(6))))
            px -= S(10)

        # the problems, grouped by area, on the left
        ly = hero.bottom + S(22)
        bottom = H - S(54) - S(16)
        lw = int((W - S(96)) * 0.58)
        row_h, gap, head_h = S(60), S(8), S(28)
        layout, y, area = [], 0, None   # (kind, index or area, y)
        for i, x in enumerate(self.findings):
            if x.get("area") != area:
                area = x.get("area")
                layout.append(("head", area, y))
                y += head_h
            layout.append(("row", i, y))
            y += row_h + gap
        sel_y = next(yy for kind, i, yy in layout if kind == "row" and i == self.idx)
        view = bottom - ly
        scroll = max(0, min(sel_y - view // 2, y - view)) if y > view else 0
        clip = screen.get_clip()
        screen.set_clip(pygame.Rect(S(40), ly - S(4), lw + S(16), view + S(8)))
        for kind, i, yy in layout:
            yy = ly + yy - scroll
            if yy + row_h < ly - S(4) or yy > bottom:
                continue
            if kind == "head":
                draw_text(screen, (i or "").upper(), f["small"], ACCENT, (S(54), yy + S(2)))
                continue
            x = self.findings[i]
            sel = i == self.idx
            r = pygame.Rect(S(48), yy, lw, row_h)
            touch_item(self, i, r)
            draw_tile(screen, r, sel, radius=S(12))
            icon = SUPADOC_AREA_ICONS.get(x.get("area"), "toolbox")
            draw_icon(screen, icon, (r.x + S(32), r.centery), S(28), ACCENT if sel else ICON_IDLE)
            label, color = supadoc_sev(x.get("severity", "info"))
            chip_w = f["small"].size(label)[0] + S(20)
            right = r.right - S(16) - S(26) - S(14)
            draw_chip(screen, label, f["small"], (right - chip_w, r.centery - f["small"].get_height() // 2 - S(4)),
                      color, PANEL_DARK)
            bc = (r.right - S(16) - S(13), r.centery)
            if x.get("has_fix"):
                if self.ticked.get(x["key"]):
                    draw_check_badge(screen, bc, S(13), SUCCESS if sel else ACCENT)
                else:
                    pygame.draw.circle(screen, FG if sel else MUTED, bc, S(13), max(2, S(2)))
            tx = r.x + S(62)
            tw = right - chip_w - S(12) - tx
            detail = supadoc_texts(x)[0].splitlines()
            sub = detail[0] if detail else ""
            draw_text(screen, fit_text(x["title"], f["tile"], tw), f["tile"], FG, (tx, r.y + S(7)))
            draw_text(screen, fit_text(sub, f["small"], tw), f["small"], MUTED, (tx, r.y + S(34)))
        screen.set_clip(clip)

        # the selected problem in full, on the right
        x = self.findings[self.idx]
        panel = pygame.Rect(S(48) + lw + S(24), ly, W - S(48) - (S(48) + lw + S(24)), bottom - ly)
        pygame.draw.rect(screen, FIELD, panel, border_radius=S(18))
        x0, y = panel.x + S(26), panel.y + S(22)
        pw = panel.w - S(52)
        draw_text(screen, (x.get("area") or "").upper(), f["small"], ACCENT, (x0, y))
        y += S(24)
        for ln in wrap(x["title"], pw, f["hero"])[:2]:
            draw_text(screen, ln, f["hero"], FG, (x0, y))
            y += f["hero"].get_height() + S(2)
        label, color = supadoc_sev(x.get("severity", "info"))
        draw_chip(screen, label, f["small"], (x0, y + S(4)), color, CARD)
        y += f["small"].get_height() + S(22)
        bh = S(48)
        btn_top = panel.bottom - S(20) - bh
        detail_text, fix_text = supadoc_texts(x)
        fix_lines = wrap(fix_text or t("supadoc_nothing_to_fix"), pw - S(36), f["body"])[:4]
        box_h = S(40) + len(fix_lines) * (f["body"].get_height() + S(2)) + S(12)
        box_top = btn_top - S(14) - box_h
        lh = f["body"].get_height() + S(2)
        # the description, in the smaller font if the body font would not fit
        for font in (f["body"], f["small"]):
            dl = [ln for raw in detail_text.splitlines() for ln in (wrap(raw, pw, font) or [""])]
            dlh = font.get_height() + S(2)
            if y + dlh * len(dl) <= box_top - S(8):
                break
        for ln in dl:
            if y + dlh > box_top - S(8):
                break
            draw_text(screen, ln, font, TEXT_SOFT, (x0, y))
            y += dlh
        box = pygame.Rect(x0, box_top, pw, box_h)
        pygame.draw.rect(screen, CARD, box, border_radius=S(12))
        draw_text(screen, t("supadoc_what_fix_does"), f["small"], SUCCESS if x.get("has_fix") else MUTED,
                  (box.x + S(18), box.y + S(12)))
        yy = box.y + S(38)
        for ln in fix_lines:
            draw_text(screen, ln, f["body"], FG, (box.x + S(18), yy))
            yy += lh
        n_ticked = sum(1 for q in self.findings if q.get("has_fix") and self.ticked.get(q["key"]))
        n_fixable = sum(1 for q in self.findings if q.get("has_fix"))
        btn = pygame.Rect(x0, btn_top, pw, bh)
        if n_ticked:
            touch_action(self, btn, lambda: [pygame.event.Event(pygame.JOYBUTTONDOWN, button=BTN_START, joy=0)])
            draw_action_button(btn, "START", t("supadoc_fix_ticked").replace("{n}", str(n_ticked)), True, centered=True)
        elif n_fixable:
            draw_action_button(btn, "A", t("supadoc_tick_some"), False, centered=True)
        status = t("supadoc_ticked_status").replace("{n}", str(n_ticked)).replace("{m}", str(n_fixable)) \
            if n_fixable else ""
        if errors:
            status = t("supadoc_errors").replace("{n}", str(errors))
        hints = f"A={t('hint_tick')}|START={t('hint_fix')}|Y={t('supadoc_undo')}|B={t('hint_return')}" \
            if n_fixable else f"Y={t('supadoc_undo')}|B={t('hint_return')}"
        draw_footer(screen, hints, status=status)

    def draw_healthy(self):
        f = UI_FONTS
        n = len(self.checks) or self.total
        errors = sum(1 for c in self.checks if c["status"] == "error")
        top = supadoc_header(t("supadoc_checked").replace("{n}", str(n)).replace("{time}", self.when))
        card = pygame.Rect(0, 0, min(W - S(96), S(780)), S(440))
        card.center = (W // 2, (top + H - S(54)) // 2)
        draw_tile(screen, card, radius=S(22))
        c = (card.centerx, card.y + S(118))
        pygame.draw.circle(screen, PANEL_DARK, c, S(70))
        supadoc_ring(c, S(70), 1.0, SUCCESS, S(10))
        draw_icon(screen, "doctor", c, S(64), SUCCESS)
        t1 = f["display"].render(t("supadoc_healthy"), True, FG)
        screen.blit(t1, t1.get_rect(midtop=(card.centerx, c[1] + S(88))))
        sub = t("supadoc_healthy_sub").replace("{ok}", str(n - errors)).replace("{n}", str(n))
        yy = c[1] + S(88) + t1.get_height() + S(8)
        for ln in wrap(sub, card.w - S(80), f["body"])[:2] + (
                wrap(t("supadoc_errors").replace("{n}", str(errors)), card.w - S(80), f["small"])[:2] if errors else []):
            img = f["body"].render(ln, True, MUTED)
            screen.blit(img, img.get_rect(midtop=(card.centerx, yy)))
            yy += f["body"].get_height() + S(2)
        bw = S(240)
        b1 = pygame.Rect(card.centerx - bw - S(8), card.bottom - S(76), bw, S(48))
        b2 = pygame.Rect(card.centerx + S(8), card.bottom - S(76), bw, S(48))
        touch_action(self, b1, lambda: [pygame.event.Event(pygame.JOYBUTTONDOWN, button=BTN_A, joy=0)])
        touch_action(self, b2, lambda: [pygame.event.Event(pygame.JOYBUTTONDOWN, button=BTN_Y, joy=0)])
        draw_action_button(b1, "A", t("supadoc_done"), True, centered=True)
        draw_action_button(b2, "Y", t("supadoc_undo"), False, centered=True)
        draw_footer(screen, f"A={t('supadoc_done')}|Y={t('supadoc_undo')}|B={t('hint_return')}")

    def draw_fix_list(self, top: int):
        f = UI_FONTS
        y = top
        for fx in self.fixes:
            if y + S(56) > H - S(70):
                break
            r = pygame.Rect(S(48), y, W - S(96), S(56))
            draw_tile(screen, r, fx["state"] == "running", radius=S(12))
            cc = (r.x + S(32), r.centery)
            if fx["state"] == "ok":
                draw_check_badge(screen, cc, S(13), SUCCESS)
            elif fx["state"] == "failed":
                draw_cross_badge(screen, cc, S(13), (220, 90, 90))
            elif fx["state"] == "running":
                draw_spinner(screen, cc, S(13), ACCENT)
            else:
                pygame.draw.circle(screen, TRACK, cc, S(13), max(2, S(2)))
            tx = r.x + S(62)
            res = fx["result"].splitlines()[0] if fx["result"] else ""
            rw = f["small"].size(res)[0] if res else 0
            rw = min(rw, r.w // 2)
            draw_text(screen, fit_text(fx["title"], f["tile"], r.right - tx - rw - S(40)), f["tile"], FG,
                      (tx, r.centery - f["tile"].get_height() // 2))
            if res:
                color = (220, 90, 90) if fx["state"] == "failed" else MUTED
                img = f["small"].render(fit_text(res, f["small"], rw), True, color)
                screen.blit(img, (r.right - S(20) - img.get_width(), r.centery - img.get_height() // 2))
            y += S(64)

    def draw_fixing(self):
        f = UI_FONTS
        top = supadoc_header(t("supadoc_preparing"))
        hero = self.hero(top)
        done = sum(1 for x in self.fixes if x["state"] in ("ok", "failed"))
        n = max(1, len(self.fixes))
        c = (hero.x + S(70), hero.centery)
        supadoc_ring(c, S(44), done / n, ACCENT, S(8))
        draw_spinner(screen, c, S(20), ACCENT)
        running = next((x["title"] for x in self.fixes if x["state"] == "running"), "")
        title = t("supadoc_fixing").replace("{title}", running) if running else t("supadoc_preparing")
        tx = hero.x + S(140)
        draw_text(screen, fit_text(title, f["hero"], hero.right - tx - S(24)), f["hero"], FG, (tx, hero.y + S(28)))
        sub = t("supadoc_fixing_sub").replace("{i}", str(done)).replace("{n}", str(n))
        draw_text(screen, sub, f["body"], MUTED, (tx, hero.y + S(76)))
        self.draw_fix_list(hero.bottom + S(22))
        draw_footer(screen, "", status=t("supadoc_fix_confirm_backup"))

    def draw_fixed(self):
        f = UI_FONTS
        top = supadoc_header(t("supadoc_done"))
        hero = self.hero(top)
        ok = sum(1 for x in self.fixes if x["state"] == "ok")
        bad = len(self.fixes) - ok
        c = (hero.x + S(70), hero.centery)
        supadoc_ring(c, S(44), 1.0, SUCCESS if not bad else SUPADOC_WARN, S(8))
        if bad:
            draw_cross_badge(screen, c, S(22), (220, 90, 90))
        else:
            draw_check_badge(screen, c, S(22), SUCCESS)
        tx = hero.x + S(140)
        title = (t("supadoc_fixed_some").replace("{n}", str(ok)).replace("{f}", str(bad)) if bad
                 else t("supadoc_fixed").replace("{n}", str(ok)))
        draw_text(screen, title, f["hero"], FG, (tx, hero.y + S(28)))
        if self.backup:
            sub = t("supadoc_fixed_sub").replace("{dir}", self.backup)
            draw_text(screen, fit_text(sub, f["body"], hero.right - tx - S(24)), f["body"], MUTED, (tx, hero.y + S(76)))
        self.draw_fix_list(hero.bottom + S(22))
        draw_footer(screen, f"A={t('supadoc_check_again')}|B={t('hint_return')}",
                    status=t("supadoc_fixed_es") if self.restart_es else "")

    def draw_failed(self):
        f = UI_FONTS
        top = supadoc_header("")
        card = pygame.Rect(0, 0, min(W - S(96), S(780)), S(320))
        card.center = (W // 2, (top + H - S(54)) // 2)
        draw_tile(screen, card, radius=S(22))
        c = (card.centerx, card.y + S(80))
        draw_cross_badge(screen, c, S(36), (220, 90, 90))
        img = f["hero"].render(t("supadoc_failed"), True, FG)
        screen.blit(img, img.get_rect(midtop=(card.centerx, c[1] + S(52))))
        yy = c[1] + S(52) + img.get_height() + S(10)
        body = t("supadoc_failed_body") + (f" ({self.error[:120]})" if getattr(self, "error", "") else "")
        for ln in wrap(body, card.w - S(80), f["body"])[:4]:
            img = f["body"].render(ln, True, MUTED)
            screen.blit(img, img.get_rect(midtop=(card.centerx, yy)))
            yy += f["body"].get_height() + S(2)
        draw_footer(screen, f"A={t('ok')}|B={t('hint_return')}")


def supadoc_read_tail(path: str, max_bytes: int = 96 * 1024) -> List[str]:
    """The end of a log, with lines that may hold passwords or keys hidden."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            text = fh.read().decode("utf-8", "replace")
    except OSError as e:
        return [str(e)]
    lines = text.replace("\r", "").replace("\t", "    ").split("\n")
    if size > max_bytes:
        lines = lines[1:]   # the first line is cut part-way
    return ["••••" if SUPADOC_SECRET.search(ln) else ln for ln in lines]


class SupaDocLogsScreen(BaseScreen):
    """Grab logs: the logs developers ask for, grouped, with the end of the
    selected one; X saves all of them in one file for the developers."""

    def __init__(self):
        self.logs: List[dict] = []
        self.idx = 0
        self.loading = True
        self.saving = False
        self.msgs: list = []
        self.preview: Tuple[str, List[str]] = ("", [])
        supadoc_run(["--logs"], self.msgs)

    def update(self):
        while self.msgs:
            m = self.msgs.pop(0)
            if m.get("t") == "logs":
                self.logs = m.get("logs", [])
                self.loading = False
            elif m.get("t") == "bundle":
                self.saving = False
                if m.get("ok"):
                    push_screen(InfoDialog(t("supadoc_saved"), [
                        t("supadoc_saved_body").replace("{size}", m.get("size", "")).replace("{path}", m.get("path", "")),
                        "", t("supadoc_saved_share").replace("{share}", m.get("share", "")),
                        "", t("supadoc_saved_note")]))
                else:
                    push_screen(InfoDialog(t("supadoc_logs"), [m.get("error", "")]))
            elif m.get("t") == "error":
                self.loading = self.saving = False
                push_screen(InfoDialog(t("supadoc_failed"), [t("supadoc_failed_body"), m.get("error", "")]))
            elif m.get("t") == "exit":
                self.loading = self.saving = False

    def handle(self, events):
        dx, dy = supadoc_nav(events)
        b = supadoc_buttons(events)
        if self.logs and dy:
            self.idx = max(0, min(len(self.logs) - 1, self.idx + dy))
        if "A" in b and self.logs:
            push_screen(SupaDocLogView(self.logs[self.idx]))
        if "X" in b or "START" in b:
            if not self.saving and not self.loading:
                self.saving = True
                supadoc_run(["--bundle"], self.msgs)
        if "B" in b and not self.saving:
            pop_screen()

    def draw(self):
        f = UI_FONTS
        draw_background(screen)
        top = supadoc_header(t("supadoc_logs_sub"))
        bottom = H - S(54) - S(16)
        lw = int((W - S(96)) * 0.46)
        if self.loading:
            draw_spinner(screen, (W // 2, H // 2), S(28), ACCENT)
            draw_footer(screen, f"B={t('hint_return')}")
            return
        if not self.logs:
            img = f["hero"].render(t("supadoc_no_logs"), True, MUTED)
            screen.blit(img, img.get_rect(center=(W // 2, H // 2)))
            draw_footer(screen, f"B={t('hint_return')}")
            return
        # big button first, then the list
        bh = S(52)
        btn = pygame.Rect(S(48), top, lw, bh)
        touch_action(self, btn, lambda: [pygame.event.Event(pygame.JOYBUTTONDOWN, button=BTN_X, joy=0)])
        draw_action_button(btn, "X", t("supadoc_saving") if self.saving else t("supadoc_save_all"), True, centered=True)
        ly = btn.bottom + S(18)
        row_h, gap, head_h = S(56), S(6), S(28)
        layout, y, group = [], 0, None
        for i, lg in enumerate(self.logs):
            if lg["group"] != group:
                group = lg["group"]
                layout.append(("head", group, y))
                y += head_h
            layout.append(("row", i, y))
            y += row_h + gap
        sel_y = next(yy for kind, i, yy in layout if kind == "row" and i == self.idx)
        view = bottom - ly
        scroll = max(0, min(sel_y - view // 2, y - view)) if y > view else 0
        clip = screen.get_clip()
        screen.set_clip(pygame.Rect(S(40), ly - S(4), lw + S(16), view + S(8)))
        for kind, i, yy in layout:
            yy = ly + yy - scroll
            if yy + row_h < ly - S(4) or yy > bottom:
                continue
            if kind == "head":
                draw_text(screen, i.upper(), f["small"], ACCENT, (S(54), yy + S(2)))
                continue
            lg = self.logs[i]
            r = pygame.Rect(S(48), yy, lw, row_h)
            touch_item(self, i, r)
            right = f"{supadoc_size(lg['size'])} · {supadoc_ago(lg['mtime'])}"
            draw_list_row(r, i == self.idx, lg["desc"], lg["path"], right_text=right)
        screen.set_clip(clip)
        # the end of the selected log
        lg = self.logs[self.idx]
        if self.preview[0] != lg["path"]:
            self.preview = (lg["path"], supadoc_read_tail(lg["path"], 24 * 1024))
        panel = pygame.Rect(S(48) + lw + S(24), top, W - S(96) - lw - S(24), bottom - top)
        pygame.draw.rect(screen, FIELD, panel, border_radius=S(18))
        x0 = panel.x + S(22)
        draw_text(screen, fit_text(lg["name"], f["tile"], panel.w - S(44)), f["tile"], FG, (x0, panel.y + S(16)))
        draw_text(screen, fit_text(lg["path"], f["small"], panel.w - S(44)), f["small"], MUTED,
                  (x0, panel.y + S(16) + f["tile"].get_height()))
        font = f["small"]
        lh = font.get_height() + S(1)
        ytop = panel.y + S(24) + f["tile"].get_height() + font.get_height() + S(8)
        rows = max(1, (panel.bottom - S(16) - ytop) // lh)
        lines = [ln for ln in self.preview[1] if ln.strip()][-rows:]
        y = ytop
        for ln in lines:
            draw_text(screen, fit_text(ln, font, panel.w - S(44)), font, TEXT_SOFT, (x0, y))
            y += lh
        draw_footer(screen, f"A={t('supadoc_view')}|X={t('supadoc_save_all')}|B={t('hint_return')}",
                    status=f"{len(self.logs)} logs")


class SupaDocLogView(BaseScreen):
    """One log, full screen, from its end; up/down scroll, LB/RB a page."""

    def __init__(self, entry: dict):
        self.entry = entry
        self.lines = supadoc_read_tail(entry["path"])
        self.wrapped: List[str] = []
        self.width = 0
        self.top = None   # first shown line; None: the end

    def handle(self, events):
        dx, dy = supadoc_nav(events)
        b = supadoc_buttons(events)
        page = getattr(self, "rows", 20)
        step = dy * 3 + ("RB" in b) * page - ("LB" in b) * page + dx * page
        if step and self.wrapped:
            last = max(0, len(self.wrapped) - page)
            cur = last if self.top is None else self.top
            self.top = max(0, min(last, cur + step))
        if "B" in b or "A" in b:
            pop_screen()

    def draw(self):
        f = UI_FONTS
        draw_background(screen)
        top = supadoc_header(self.entry["path"])
        panel = pygame.Rect(S(48), top, W - S(96), H - S(54) - S(16) - top)
        pygame.draw.rect(screen, FIELD, panel, border_radius=S(18))
        font = f["small"]
        width = panel.w - S(44)
        if width != self.width:
            self.width = width
            self.wrapped = []
            for ln in self.lines:
                self.wrapped.extend(wrap(ln, width, font) or [""])
        lh = font.get_height() + S(1)
        self.rows = max(1, (panel.h - S(32)) // lh)
        last = max(0, len(self.wrapped) - self.rows)
        first = last if self.top is None else min(self.top, last)
        y = panel.y + S(16)
        for ln in self.wrapped[first:first + self.rows]:
            draw_text(screen, ln, font, TEXT_SOFT, (panel.x + S(22), y))
            y += lh
        pos = f"{min(len(self.wrapped), first + self.rows)} / {len(self.wrapped)}"
        draw_footer(screen, f"LB={t('hint_page_up')}|RB={t('hint_page_down')}|B={t('hint_return')}", status=pos)


class SupaDocUndoScreen(BaseScreen):
    """Earlier runs of fixes; A puts one back as it was."""

    def __init__(self):
        self.runs: List[dict] = []
        self.idx = 0
        self.loading = True
        self.msgs: list = []
        supadoc_run(["--list-undo"], self.msgs)

    def update(self):
        while self.msgs:
            m = self.msgs.pop(0)
            if m.get("t") == "runs":
                self.runs = m.get("runs", [])
                self.idx = min(self.idx, max(0, len(self.runs) - 1))
            elif m.get("t") == "undone":
                lines = list(m.get("lines", []))
                if m.get("note"):
                    lines += ["", m["note"]]
                push_screen(InfoDialog(t("supadoc_undone") if m.get("ok") else t("supadoc_undo"), lines))
                self.loading = True
                supadoc_run(["--list-undo"], self.msgs)
            elif m.get("t") == "error":
                push_screen(InfoDialog(t("supadoc_failed"), [t("supadoc_failed_body"), m.get("error", "")]))
            elif m.get("t") == "exit":
                self.loading = False

    def handle(self, events):
        dx, dy = supadoc_nav(events)
        b = supadoc_buttons(events)
        if self.runs and dy:
            self.idx = max(0, min(len(self.runs) - 1, self.idx + dy))
        if "A" in b and self.runs and not self.loading:
            run = self.runs[self.idx]
            lines = [run.get("label", run.get("stamp", ""))] + ["- " + str(x) for x in run.get("fixes", [])[:8]]

            def go(stamp=run.get("stamp", "")):
                self.loading = True
                supadoc_run(["--undo", stamp], self.msgs)
            push_screen(ConfirmDialog(t("supadoc_undo_confirm"), lines, go, lambda: None))
        if "B" in b and not self.loading:
            pop_screen()

    def draw(self):
        f = UI_FONTS
        draw_background(screen)
        top = supadoc_header(t("supadoc_undo_sub"))
        if self.loading and not self.runs:
            draw_spinner(screen, (W // 2, H // 2), S(28), ACCENT)
        elif not self.runs:
            img = f["hero"].render(t("supadoc_no_undo"), True, MUTED)
            screen.blit(img, img.get_rect(center=(W // 2, H // 2)))
        else:
            pitch = S(76)
            first, rows = list_window(len(self.runs), self.idx, top, pitch)
            for n, i in enumerate(range(first, first + rows)):
                run = self.runs[i]
                r = pygame.Rect(S(48), top + n * pitch, W - S(96), pitch - S(10))
                touch_item(self, i, r)
                fixes = [str(x) for x in run.get("fixes", [])]
                right = t("supadoc_fixes").replace("{n}", str(len(fixes)))
                draw_list_row(r, i == self.idx, run.get("label", run.get("stamp", "")), ", ".join(fixes),
                              right_text=right, icon="update")
            if self.loading:
                draw_spinner(screen, (W // 2, H - S(54) - S(48)), S(20), ACCENT)
        hints = f"A={t('supadoc_undo')}|B={t('hint_return')}" if self.runs else f"B={t('hint_return')}"
        draw_footer(screen, hints)


def download_with_retries(download: str) -> str:
    """Shell that runs a "curl ... <script>" into $TMPSCRIPT, trying up to 3
    times. On some home networks GitHub drops many IPv6 connections, so the
    last try uses IPv4. $TMPSCRIPT is empty when every try failed."""
    if re.match(r"curl\s", download):
        download = "curl $net " + download[len("curl"):].strip()
    return (f"for net in '' '' -4; do {download} > \"$TMPSCRIPT\" && [ -s \"$TMPSCRIPT\" ] && break; "
            f": > \"$TMPSCRIPT\"; sleep 2; done; ")


class RunListScreen(BaseScreen):
    def __init__(self, jobs: List[Tuple[str, str]], title: str = None):
        self.jobs = jobs
        self.title = title if title is not None else t("running_installers")
        self.runner = Runner()
        self.current = 0
        self.started = False
        self.all_finished = False
        self.spinner_frame = 0
        self.spinner_chars = ["|", "/", "-", "\\"]
        self.job_results = []  # Track success/failure of each job
        self.show_log = False  # Toggle to show error log
        self.pulse_offset = 0  # For animated progress bar pulse
        self.job_best = {}  # job index -> highest percentage it printed (0-1)
        self.bar_shown = 0.0  # overall bar as drawn; glides towards its target

    def start_next(self):
        if self.current >= len(self.jobs):
            self.all_finished = True
            return
        name, cmd = self.jobs[self.current]
        # Create a fresh runner for each job
        self.runner = Runner()

        # Wrap all 'dialog' calls globally to capture end-of-install messages
        dialog_wrap = ""
        if not os.environ.get("BUA_DISABLE_DIALOG_WRAP"):
            dialog_wrap = (
                # Save original stderr to fd9 before any script redirections can change fd2.
                # This ensures __BUA_DIALOG__ markers always reach BUA's pipe even when
                # scripts use fd-swapping patterns like '3>&1 1>&2 2>&3' or '2>&1 >/dev/tty'
                "exec 9>&2; "
                "function dialog(){ "
                "echo '[BUA] Dialog called with:' \"$@\" >&9; "
                "local dtype=\"\" title=\"\" text=\"\" menu_items=\"\"; "
                "local next_title=0 next_text=0 skip_count=0 skip_backtitle=0; "
                "for arg in \"$@\"; do "
                "  case \"$arg\" in "
                "    --title) next_title=1 ;; "
                "    --backtitle|--timeout|--default-button|--yes-label|--no-label|--ok-label|--cancel-label|--extra-label) skip_backtitle=1 ;; "
                "    --msgbox) dtype=\"msgbox\"; next_text=1 ;; "
                "    --infobox) dtype=\"infobox\"; next_text=1 ;; "
                "    --yesno) dtype=\"yesno\"; next_text=1 ;; "
                "    --menu) dtype=\"menu\"; next_text=1 ;; "
                "    --checklist) dtype=\"checklist\"; next_text=1 ;; "
                "    --stdout|--clear|--defaultno|--extra-button) ;; "
                "    *) "
                "      if [ $skip_backtitle -eq 1 ]; then skip_backtitle=0; "
                "      elif [ $next_title -eq 1 ]; then title=\"$arg\"; next_title=0; "
                "      elif [ $next_text -eq 1 ]; then text=\"$arg\"; next_text=0; skip_count=3; "
                "      elif [ $skip_count -gt 0 ]; then skip_count=$((skip_count - 1)); "
                "      elif [ \"$dtype\" = \"menu\" ] || [ \"$dtype\" = \"checklist\" ]; then "
                "        if [ -z \"$menu_items\" ]; then menu_items=\"$arg\"; else menu_items=\"$menu_items|$arg\"; fi; "
                "      fi ;; "
                "  esac; "
                "done; "
                "if [ -n \"$dtype\" ]; then "
                "  echo '[BUA] Detected dtype:' \"$dtype\" 'title:' \"$title\" >&9; "
                "  echo '[BUA] Menu items:' \"$menu_items\" >&9; "
                "  local resp_file=\"/tmp/bua_dialog_$$.resp\"; rm -f \"$resp_file\"; "
                "  if command -v base64 >/dev/null 2>&1; then "
                "    t_b64=$(printf %s \"$title\" | base64 -w0 2>/dev/null || printf %s \"$title\" | base64); "
                "    m_b64=$(printf %s \"$text\" | base64 -w0 2>/dev/null || printf %s \"$text\" | base64); "
                "    i_b64=$(printf %s \"$menu_items\" | base64 -w0 2>/dev/null || printf %s \"$menu_items\" | base64); "
                "    echo '[BUA] Emitting marker with resp file:' \"$resp_file\" >&9; "
                "    echo __BUA_DIALOG__ type=$dtype title_b64=$t_b64 text_b64=$m_b64 items_b64=$i_b64 resp=$resp_file >&9; "
                "  else "
                "    echo __BUA_DIALOG__ type=$dtype title=\"$title\" text=\"$text\" items=\"$menu_items\" resp=$resp_file >&9; "
                "  fi; "
                "  if [ \"$dtype\" = \"infobox\" ]; then "
                "    echo '[BUA] Infobox - continuing immediately' >&9; "
                "    echo 0 > \"$resp_file\"; sleep 0.05; rm -f \"$resp_file\"; return 0; "
                "  fi; "
                "  while [ ! -f \"$resp_file\" ]; do sleep 0.1; done; "
                "  local result=$(cat \"$resp_file\"); rm -f \"$resp_file\"; "
                "  if [ \"$dtype\" = \"yesno\" ]; then "
                "    if [ \"$result\" = \"0\" ]; then return 0; else return 1; fi; "
                "  elif [ \"$dtype\" = \"menu\" ] || [ \"$dtype\" = \"checklist\" ]; then "
                # Echo result to both fd1 and fd2: fd1 handles normal $() capture,
                # fd2 handles the swapped 3>&1 1>&2 2>&3 pattern some scripts use.
                "    if [ -n \"$result\" ]; then echo \"$result\"; echo \"$result\" >&2; return 0; else return 1; fi; "
                "  else "
                "    return 0; "
                "  fi; "
                "fi; "
                "return 0; }; export -f dialog; "
            )

        # Wrap curl to intercept ES refresh calls (curl http://127.0.0.1:1234/reloadgames)
        es_wrap = (
            "function curl(){ "
            "if echo \"$@\" | grep -q '127.0.0.1:1234/reloadgames'; then "
            "echo '[BUA] Deferring ES refresh until batch complete'; return 0; "
            "else command curl \"$@\"; fi; }; "
            "export -f curl; "
        )

        # Wrap batocera-save-overlay to suppress reboot prompts
        overlay_wrap = (
            "function batocera-save-overlay(){ "
            "echo '[BUA] Saving overlay...'; "
            "command batocera-save-overlay \"$@\" 2>&1 | grep -v 'reboot'; "
            "return 0; }; "
            "export -f batocera-save-overlay; "
        )

        # Wrap whiptail, zenity, and other dialog tools to auto-answer prompts
        # This prevents installers from opening interactive windows that require manual exit
        interactive_wrap = (
            "function whiptail(){ "
            "echo '[BUA] Auto-answering whiptail dialog'; "
            "return 0; }; "
            "export -f whiptail; "
            "function zenity(){ "
            "echo '[BUA] Auto-answering zenity dialog'; "
            "return 0; }; "
            "export -f zenity; "
            "function kdialog(){ "
            "echo '[BUA] Auto-answering kdialog'; "
            "return 0; }; "
            "export -f kdialog; "
            "function xdialog(){ "
            "echo '[BUA] Auto-answering xdialog'; "
            "return 0; }; "
            "export -f xdialog; "
        )

        # Wrap dangerous system commands that installers shouldn't call.
        # This shell snippet is injected before running installer scripts.
        system_wrap = r"""\
# Create a temporary shim dir and small killall/pkill wrappers
REAL_KILLALL=$(command -v killall || echo /usr/bin/killall)
REAL_PKILL=$(command -v pkill || echo /usr/bin/pkill)
BUA_TMPBIN=$(mktemp -d /tmp/bua_bin.XXXX)

printf '%s\n' '#!/bin/sh' "REAL=$REAL_KILLALL" \
  'echo "$(date --iso-8601=seconds) [BUA-SHIM] killall $$ $PPID: \"$@\" PATH=\"$PATH\"" >> /tmp/bua_killall.log' \
  'for arg in "$@"; do' \
  '  if [ "$arg" = "emulationstation" ] || [ "$arg" = "pcmanfm" ]; then' \
  '   echo "[BUA] Blocked killall for critical process: \"$arg\""' \
  '    if [ "$arg" = "emulationstation" ]; then touch /tmp/bua_killall_es_deferred; fi' \
  '    exit 0' \
  '  fi' \
  'done' \
  'exec "$REAL" "$@"' > "$BUA_TMPBIN/killall"

printf '%s\n' '#!/bin/sh' "REAL=$REAL_PKILL" \
  'echo "$(date --iso-8601=seconds) [BUA-SHIM] pkill $$ $PPID: \"$@\" PATH=\"$PATH\"" >> /tmp/bua_killall.log' \
  'for arg in "$@"; do' \
  '  if [ "$arg" = "emulationstation" ] || [ "$arg" = "pcmanfm" ]; then' \
  '    echo "[BUA] Blocked pkill for critical process: \"$arg\""' \
  '    if [ "$arg" = "emulationstation" ]; then touch /tmp/bua_killall_es_deferred; fi' \
  '    exit 0' \
  '  fi' \
  'done' \
  'exec "$REAL" "$@"' > "$BUA_TMPBIN/pkill"

chmod +x "$BUA_TMPBIN/killall" "$BUA_TMPBIN/pkill"

# Ensure we remove the temporary shim dir when the injected subshell exits
trap 'rm -rf "$BUA_TMPBIN"' EXIT

# Prepend our shim to PATH so child processes resolve it first
export PATH="$BUA_TMPBIN:$PATH"

# Also provide a harmless desktop function for sourced scripts
desktop() { echo "[BUA] Blocked desktop mode switch during installation"; return 0; }
export -f desktop

# There is no screen to clear in the app's log, and without TERM set "clear"
# fails: installers that end with it would show as failed
clear() { return 0; }
export -f clear
"""

        # Add debug markers to track execution
        debug_start = f"echo '[BUA] Starting installation: {name}'; "
        debug_end = "; echo '[BUA] Installation finished'"
        # Jobs end with the script's exit code, so a refused, cancelled or
        # failed install is shown as failed and not recorded as installed,
        # and a failed uninstall stays in the history
        exit_rc = "; exit $bua_rc"
        # Optional updater package: may add shell setup (never a different command)
        cmd, hook_wrap = run_wrap_install_hooks(name, cmd)

        # "curl ... | sh" installers: downloaded the same way, then run by sh.
        # Piped, a failed download would leave sh nothing to run, a success.
        piped_sh = re.match(r"\s*curl\s[^|]*\|\s*sh(?:\s+-s)?(?:\s+--)?(?P<args>(?:\s[^|;&]*)?)$", cmd)

        # Special handling for curl | bash commands - inject wrappers into the piped script
        if piped_sh or ("curl" in cmd and "|" in cmd and "bash" in cmd):
            # Download script to temp file, prepend wrappers, then execute
            # This ensures the dialog wrapper is available to the downloaded script
            parts = cmd.split("|", 1)
            if len(parts) == 2:
                curl_part = parts[0].strip()
                # Arguments for the script: curl ... | bash -s -- <args>
                script_args = (piped_sh.group("args") if piped_sh else
                               re.sub(r"^\s*bash(\s+-s)?(\s+--)?", "", parts[1])).strip()
                run_script = "sh" if piped_sh else "source"
                wrapper_code = f"{dialog_wrap}{es_wrap}{overlay_wrap}{interactive_wrap}{system_wrap}{hook_wrap}"
                cmd = (
                    f"{debug_start}"
                    f"TMPSCRIPT=$(mktemp); "
                    # A failed download fails the job (an empty script would "succeed")
                    f"{download_with_retries(curl_part)}if [ -s \"$TMPSCRIPT\" ]; then "
                    f"( {wrapper_code} {run_script} \"$TMPSCRIPT\" {script_args}); bua_rc=$?; "
                    f"else echo '[BUA] Could not download the installer.'; bua_rc=1; fi; "
                    f"rm -f \"$TMPSCRIPT\""
                    f"{debug_end}{exit_rc}"
                )
            else:
                cmd = f"{dialog_wrap}{es_wrap}{overlay_wrap}{interactive_wrap}{system_wrap}{hook_wrap}{debug_start}{cmd}; bua_rc=$?{debug_end}{exit_rc}"
        else:
            cmd = f"{dialog_wrap}{es_wrap}{overlay_wrap}{interactive_wrap}{system_wrap}{hook_wrap}{debug_start}{cmd}; bua_rc=$?{debug_end}{exit_rc}"

        self.runner.run(cmd)
        self.started = True

    def cancel(self):
        """B: stop the running job and leave. The hooks still hear that it
        ended, so the Updater puts back what the job dropped from the Ports
        list (favorites, play counts)."""
        running = self.started and not self.all_finished
        self.runner.kill()
        if running:
            try:   # let it stop writing first
                self.runner.proc.wait(timeout=2)
            except Exception:
                pass
            run_hooks("job_finished", self.jobs[self.current][0], False)
        pop_screen()

    def handle(self, events):
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    self.cancel(); return
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):  # Enter to continue
                    if self.all_finished:
                        pop_screen(); return
                if e.key == pygame.K_x:  # X to toggle log view
                    self.show_log = not self.show_log
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_B, BTN_BACK):  # B/Back
                    self.cancel(); return
                if e.button in (BTN_A, BTN_START):  # A/Start to continue
                    if self.all_finished:
                        pop_screen(); return
                if e.button in (BTN_X,):  # X button to toggle log
                    self.show_log = not self.show_log

    def update(self):
        if self.all_finished:
            return

        # Check if a menu selection is requested
        if not self.runner.done and self.runner.menu_request and not self.runner.menu_response:
            menu_data = self.runner.menu_request

            def on_select(key):
                self.runner.menu_response = key
                # Send the response to the script via stdin
                if self.runner.proc and self.runner.proc.stdin:
                    try:
                        self.runner.proc.stdin.write(f"{key}\n")
                        self.runner.proc.stdin.flush()
                    except Exception as e:
                        print(f"Error sending menu response: {e}")

            push_screen(MenuSelectionDialog(
                title=menu_data["title"],
                options=menu_data["options"],
                callback=on_select
            ))
            # Clear the request so we don't show it again
            self.runner.menu_request = None

        # Check if URLs have been detected during installation (e.g., auth links)
        if not self.runner.done and not self.runner.url_shown and self.runner.detected_urls:
            # Show URLs in a dialog while installation is still running
            job_name = self.jobs[self.current][0]
            push_screen(InfoDialog(title=job_name, message=self.runner.detected_urls[-10:]))
            self.runner.url_shown = True

        # Check if msgbox/infobox is requested (use InfoDialog for these)
        if not self.runner.done and self.runner.last_dialog_type in ("msgbox", "infobox") and self.runner.last_dialog_resp_file:
            title = self.runner.last_dialog_title or ""
            text = self.runner.last_dialog_text or ""
            resp_file = self.runner.last_dialog_resp_file

            def on_close_msgbox():
                # Write "0" to response file when user closes msgbox
                try:
                    with open(resp_file, "w") as f:
                        f.write("0")
                except Exception as e:
                    print(f"Error writing msgbox response: {e}")

            push_screen(InfoDialog(title=title, message=text.split("\n"), on_close=on_close_msgbox))

            # Clear the dialog so we don't show it again
            self.runner.last_dialog_type = None
            self.runner.last_dialog_title = None
            self.runner.last_dialog_text = None
            self.runner.last_dialog_resp_file = None

        # Check if an interactive dialog (yesno/menu/checklist) is requested
        elif not self.runner.done and self.runner.last_dialog_type in ("yesno", "menu", "checklist") and self.runner.last_dialog_resp_file:
            dtype = self.runner.last_dialog_type
            title = self.runner.last_dialog_title or ""
            text = self.runner.last_dialog_text or ""
            items = self.runner.last_dialog_items
            resp_file = self.runner.last_dialog_resp_file

            # Show interactive dialog
            push_screen(InteractiveDialog(dtype, title, text, items, resp_file))

            # Clear the dialog so we don't show it again
            self.runner.last_dialog_type = None
            self.runner.last_dialog_title = None
            self.runner.last_dialog_text = None
            self.runner.last_dialog_resp_file = None

        if not self.started:
            self.start_next()
        else:
            if self.runner.done:
                # Record result
                rc = self.runner.returncode
                success = rc == 0
                self.job_results.append(success)

                # Save to history
                job_name = self.jobs[self.current][0]
                # Check if this is an uninstall job
                if "(Uninstall)" in job_name:
                    # Remove from history if uninstall succeeded
                    if success:
                        # Extract app name (remove " (Uninstall)" suffix)
                        app_name = job_name.replace(" (Uninstall)", "")
                        mark_uninstalled(app_name)
                elif job_name != t("doctor"):
                    # Regular install - mark as installed (Supa Doc is a
                    # check-up run from the main screen, not an add-on)
                    mark_installed(job_name, success)
                run_hooks("job_finished", job_name, success)
                # If the installer emitted a dialog message, show it as an in-app message box
                if self.runner.last_dialog_title or self.runner.last_dialog_text:
                    title = self.runner.last_dialog_title or job_name
                    text = self.runner.last_dialog_text or ""
                    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
                    push_screen(InfoDialog(title=title, message=lines))
                # If installation succeeded and output contains URLs, show them
                elif success:
                    # Look for URLs in the last 20 lines of output
                    url_lines = []
                    for line in self.runner.lines[-20:]:
                        # BUA's own log lines don't count: its dialog shim
                        # logs each dialog it shows ("[BUA] Dialog called
                        # with: ..."), and a link in a dialog was already
                        # shown in that dialog.
                        if line.lstrip().startswith("[BUA]"):
                            continue
                        # Detect http/https URLs
                        if "http://" in line or "https://" in line:
                            url_lines.append(line.strip())
                    # If we found URLs, show them in a dialog
                    if url_lines:
                        push_screen(InfoDialog(title=job_name, message=url_lines))
                # Refresh top-level menu stats after every install
                try:
                    for _s in SCREENS:
                        if isinstance(_s, MenuScreen):
                            _s.stats = _s.calculate_stats()
                except Exception:
                    pass
                
                self.current += 1
                self.started = False
                if self.current < len(self.jobs):
                    pass  # Continue to next job
                else:
                    self.all_finished = True

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        margin = S(48)

        # The installer's output
        if self.show_log:
            top = draw_screen_header(t("installation_log"))
            draw_footer(screen, f"X={t('hint_hide_log')} | B={t('hint_return')}")
            log_rect = pygame.Rect(margin, top, W - 2 * margin, H - S(54) - S(16) - top)
            draw_tile(screen, log_rect, radius=S(14), fill=FIELD)
            line_h = f["small"].get_height() + S(4)
            rows = max(1, (log_rect.h - S(24)) // line_h)
            with self.runner.lock:
                recent = self.runner.lines[-rows:]
            # Wrap long lines (errors, paths) instead of cutting them off,
            # and show the newest rows that fit
            view = []
            for ln in recent:
                if f["small"].size(ln)[0] <= log_rect.w - S(32):
                    view.append(ln)
                else:
                    view.extend(wrap(ln, log_rect.w - S(32), f["small"]))
            y = log_rect.y + S(12)
            for ln in view[-rows:]:
                draw_text(screen, ln, f["small"], TEXT_SOFT, (log_rect.x + S(16), y))
                y += line_h
            return

        total_jobs = len(self.jobs)
        completed = len(self.job_results)
        success_count = sum(self.job_results) if self.job_results else 0
        fail_count = completed - success_count
        running = self.started and not self.runner.done and not self.all_finished
        waiting = total_jobs - completed - (1 if running else 0)

        # The running job's own progress: a percentage in its newest line
        # (curl, wget), kept at its highest so the bar never goes back.
        # A download fills 90% of the job's share of the bar; the rest
        # fills when the job ends, since it still has to unpack and set up.
        job_frac, job_line = job_progress(self.runner) if running else (None, "")
        if job_frac is not None:
            self.job_best[self.current] = max(job_frac, self.job_best.get(self.current, 0.0))
        job_best = self.job_best.get(self.current) if running else None
        target = (completed + 0.9 * (job_best or 0.0)) / total_jobs if total_jobs else 0.0
        if self.all_finished:
            self.bar_shown = target
        else:
            self.bar_shown = max(self.bar_shown, self.bar_shown + (target - self.bar_shown) * 0.15)

        # Header: what is happening, the counts, and the overall bar
        top = S(28)
        if self.all_finished:
            if fail_count and not success_count:
                heading = t("failed")
            elif fail_count:
                heading = f"{success_count} {t('succeeded')}, {fail_count} {t('failed')}"
            elif all(name.endswith(UNINSTALL_SUFFIX) for name, _cmd in self.jobs):
                heading = t("completed")
            else:
                heading = t("all_complete")
        elif self.title in (t("installing_from_queue"), t("running_installers")):
            heading = t("run_title_one") if total_jobs == 1 else t("run_title").format(count=total_jobs)
        else:
            heading = self.title
        counts = [(completed, t("run_done")), (1 if running else 0, t("run_running")), (max(0, waiting), t("run_waiting"))]
        cx = W - margin
        parts = []
        for n, (num, word) in enumerate(counts):
            parts.append(f["body"].render(f" {word}" + ("  ·  " if n < len(counts) - 1 else ""), True, MUTED))
            parts.append(f["tile"].render(str(num), True, FG))
        for img in parts:  # right to left: last word first
            cx -= img.get_width()
        counts_x = cx
        draw_text(screen, fit_text(heading, f["hero"], counts_x - margin - S(24)), f["hero"], FG, (margin, top))
        x = counts_x
        base = top + f["hero"].get_height() - S(4)
        for n in range(len(counts)):
            num_img, word_img = parts[2 * n + 1], parts[2 * n]
            screen.blit(num_img, (x, base - num_img.get_height()))
            x += num_img.get_width()
            screen.blit(word_img, (x, base - word_img.get_height()))
            x += word_img.get_width()
        if running:
            draw_spinner(screen, (counts_x - S(28), top + f["hero"].get_height() // 2), S(12), ACCENT)
        bar = pygame.Rect(margin, top + f["hero"].get_height() + S(16), W - 2 * margin, S(8))
        pygame.draw.rect(screen, CARD_HI, bar, border_radius=bar.h // 2)
        if total_jobs and self.bar_shown > 0:
            done = bar.copy()
            done.w = max(bar.h, int(bar.w * self.bar_shown))
            pygame.draw.rect(screen, ACCENT if not fail_count else (240, 184, 80), done, border_radius=bar.h // 2)

        footer = f"X={t('hint_view_log')} | B={t('hint_return')}"
        if self.all_finished:
            footer = f"A={t('hint_return')} | X={t('hint_view_log')}"
        footer_h = draw_footer(screen, footer)

        # Left: one card per job, keeping the current one in view
        body_top = bar.bottom + S(26)
        body_bottom = H - footer_h - S(20)
        list_w = min(S(560), (W - 2 * margin) * 46 // 100)
        card_h, run_h, gap = S(80), S(104), S(12)
        focus = self.current if self.started else 0
        rows = max(1, (body_bottom - body_top - (run_h - card_h) + gap) // (card_h + gap))
        first = max(0, min(focus - rows // 2, total_jobs - rows))
        y = body_top
        for i in range(first, min(total_jobs, first + rows)):
            name, _cmd = self.jobs[i]
            label = job_label(name)
            is_running = running and i == self.current
            h = run_h if is_running else card_h
            rect = pygame.Rect(margin, y, list_w, h)
            draw_tile(screen, rect, is_running, radius=S(18), fill=CARD_HI if is_running else None)
            icon = pygame.Rect(rect.x + S(16), rect.y + (card_h - S(52)) // 2, S(52), S(52))
            draw_app_icon(screen, icon, label, f["monogram_small"])
            tx = icon.right + S(16)
            right = rect.right - S(18)
            # The state on the right
            if i < completed:
                ok = self.job_results[i]
                color = SUCCESS if ok else (232, 92, 92)
                word = f["body"].render(t("completed") if ok else t("failed"), True, color)
                screen.blit(word, (right - word.get_width(), icon.centery - word.get_height() // 2))
                badge_x = right - word.get_width() - S(22)
                (draw_check_badge if ok else draw_cross_badge)(screen, (badge_x, icon.centery), S(12), color)
                right = badge_x - S(22)
                status = app_category_label(label)
            elif is_running:
                pct = f"{int(job_best * 100)}%" if job_best is not None else ""
                if pct:
                    img = f["tile"].render(pct, True, ACCENT)
                    screen.blit(img, (right - img.get_width(), icon.centery - img.get_height() // 2))
                    right -= img.get_width() + S(16)
                else:
                    draw_spinner(screen, (right - S(12), icon.centery), S(12), ACCENT)
                    right -= S(40)
                status = job_line or t("preparing")
            else:
                word = f["body"].render(t("queued"), True, MUTED)
                screen.blit(word, (right - word.get_width(), icon.centery - word.get_height() // 2))
                right -= word.get_width() + S(16)
                status = app_category_label(label)
            ty = icon.centery - (f["tile"].get_height() + (f["small"].get_height() + S(2) if status else 0)) // 2
            draw_text(screen, fit_text(label, f["tile"], right - tx), f["tile"], FG, (tx, ty))
            if status:
                draw_text(screen, fit_text(status, f["small"], right - tx), f["small"], TEXT_SOFT if is_running else MUTED,
                          (tx, ty + f["tile"].get_height() + S(2)))
            if is_running:
                jb = pygame.Rect(rect.x + S(16), rect.bottom - S(22), rect.w - S(32), S(6))
                pygame.draw.rect(screen, TRACK, jb, border_radius=jb.h // 2)
                if job_best:
                    jb.w = max(jb.h, int(jb.w * job_best))
                    pygame.draw.rect(screen, ACCENT, jb, border_radius=jb.h // 2)
            y += h + gap
        if first + rows < total_jobs:
            draw_text(screen, t("and_more_items").format(count=total_jobs - first - rows), f["small"], MUTED,
                      (margin, min(y, body_bottom - f["small"].get_height())))

        # Right: the installer's output, live
        panel = pygame.Rect(margin + list_w + S(28), body_top, W - 2 * margin - list_w - S(28), body_bottom - body_top)
        draw_tile(screen, panel, radius=S(18), fill=FIELD)
        head_h = f["body"].get_height() + S(24)
        shown = self.jobs[min(self.current, total_jobs - 1)][0] if total_jobs else ""
        head = f"{job_label(shown)}  ·  {t('run_output')}" if shown else t("run_output")
        draw_text(screen, fit_text(head, f["body"], panel.w - S(110)), f["body"], FG, (panel.x + S(18), panel.y + S(12)))
        if running:
            live = f["small"].render("LIVE", True, MUTED)
            lx = panel.right - S(18) - live.get_width()
            screen.blit(live, (lx, panel.y + S(12) + (f["body"].get_height() - live.get_height()) // 2))
            pygame.draw.circle(screen, SUCCESS, (lx - S(10), panel.y + S(12) + f["body"].get_height() // 2), S(4))
        pygame.draw.line(screen, LINE, (panel.x, panel.y + head_h), (panel.right - 1, panel.y + head_h), 1)
        line_h = f["small"].get_height() + S(4)
        inner = pygame.Rect(panel.x + S(18), panel.y + head_h + S(12), panel.w - S(36), panel.h - head_h - S(24))
        n_rows = max(1, inner.h // line_h)
        with self.runner.lock:
            recent = list(self.runner.lines[-n_rows:])
        view = []
        for ln in recent:
            view.extend([ln] if f["small"].size(ln)[0] <= inner.w else wrap(ln, inner.w, f["small"]))
        ly = inner.y
        for ln in view[-n_rows:]:
            draw_text(screen, ln, f["small"], TEXT_SOFT, (inner.x, ly))
            ly += line_h

# ------------------------------
# Updater Screen
# ------------------------------

def parse_github_raw_url(cmd: str):
    """Extract (owner, repo, branch, path) from a GitHub raw URL inside a shell cmd.
    Supports both github.com/.../raw/... and raw.githubusercontent.com forms.
    Returns None if cannot parse.
    """
    try:
        # Find first URL-looking token
        parts = cmd.split()
        url = None
        for p in parts:
            if p.startswith("http://") or p.startswith("https://"):
                url = p
                break
        if not url:
            return None
        u = urlparse(url)
        if u.netloc == "github.com":
            # /{owner}/{repo}/raw/{branch}/{path...}
            # or /{owner}/{repo}/raw/refs/heads/{branch}/{path}
            seg = [s for s in u.path.split("/") if s]
            if len(seg) >= 5 and seg[2] == "raw":
                owner, repo = seg[0], seg[1]
                if seg[3] == "refs" and len(seg) >= 7 and seg[4] == "heads":
                    branch = seg[5]
                    path = "/".join(seg[6:])
                else:
                    branch = seg[3]
                    path = "/".join(seg[4:])
                return owner, repo, branch, path
        if u.netloc == "raw.githubusercontent.com":
            # /{owner}/{repo}/{branch}/{path...}
            seg = [s for s in u.path.split("/") if s]
            if len(seg) >= 4:
                owner, repo, branch = seg[0], seg[1], seg[2]
                # refs/heads/<branch>
                if branch == "refs" and len(seg) >= 5 and seg[3] == "heads":
                    branch = seg[4]
                    path = "/".join(seg[5:])
                else:
                    path = "/".join(seg[3:])
                return owner, repo, branch, path
    except Exception:
        return None
    return None


# Cache for SCRIPT_DATES.md content
_SCRIPT_DATES_CACHE: Dict[str, str] | None = None

def get_script_dates() -> Dict[str, str]:
    """Fetch and parse SCRIPT_DATES.md, returning a dict of {path: date_string}"""
    global _SCRIPT_DATES_CACHE

    if _SCRIPT_DATES_CACHE is not None:
        return _SCRIPT_DATES_CACHE

    _SCRIPT_DATES_CACHE = {}
    try:
        script_dates_url = "https://raw.githubusercontent.com/KevoBato/sbua/main/SCRIPT_DATES.md"
        req = urllib.request.Request(script_dates_url, headers={"User-Agent": "BUA-Updater"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            content = resp.read().decode("utf-8", "ignore")
            # Parse markdown table format: | `path/to/file.sh` | YYYY-MM-DD |
            for line in content.splitlines():
                line = line.strip()
                if not line.startswith("|") or line.count("|") < 3:
                    continue
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 3:
                    # parts[0] is empty (before first |)
                    # parts[1] is the path wrapped in backticks
                    # parts[2] is the date
                    file_path = parts[1].strip("`").strip()
                    date_str = parts[2].strip()
                    # Skip header rows and separator rows
                    if file_path and date_str and date_str != "N/A" and not file_path.startswith("-") and file_path != "File":
                        _SCRIPT_DATES_CACHE[file_path] = date_str
    except Exception:
        pass

    return _SCRIPT_DATES_CACHE


_script_dates_thread: threading.Thread | None = None


def script_date(app: str) -> str:
    """The date the app's install script last changed (from SCRIPT_DATES.md),
    or "" when it's unknown. The list is fetched in the background the first
    time, so drawing never waits for it."""
    global _script_dates_thread
    if _SCRIPT_DATES_CACHE is None:
        if _script_dates_thread is None:
            _script_dates_thread = threading.Thread(target=get_script_dates, daemon=True)
            _script_dates_thread.start()
        return ""
    parsed = parse_github_raw_url(APPS.get(app, ""))
    return _SCRIPT_DATES_CACHE.get(parsed[3], "")[:10] if parsed else ""


def github_latest_commit_date(owner: str, repo: str, branch: str, path: str) -> float | None:
    """Return epoch seconds of the latest commit date for a file path on a branch.

    Uses SCRIPT_DATES.md instead of GitHub API for better performance and reliability.
    """
    try:
        dates_dict = get_script_dates()
        date_str = dates_dict.get(path)

        if not date_str:
            return None

        # Parse ISO format: "2025-11-27 20:52:39 +0000"
        # Split to get just the datetime part without timezone
        date_parts = date_str.rsplit(' ', 1)[0]  # Remove timezone offset
        dt = datetime.strptime(date_parts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


# ------------------------------
# Uninstall BUA
# ------------------------------

# Runs "bua uninstall --ignore-warning" with the newest bua command from the
# repo, so it also works on installs made before the command existed: every
# installed app's uninstaller, then app/uninstall.sh for BUA itself.
BUA_UNINSTALL_CMD = (
    "BUA_CLI=$(mktemp); "
    f"curl -fsSL -o \"$BUA_CLI\" {BUA_BASE_URL}/app/bua_cli.py "
    "&& python3 \"$BUA_CLI\" uninstall --ignore-warning; "
    "rm -f \"$BUA_CLI\""
)
# Files app/uninstall.sh removes; if either is left, the uninstall failed.
BUA_UNINSTALL_CHECK = ["/userdata/roms/ports/SBUA.sh"]

KONAMI_CODE = ["UP", "UP", "DOWN", "DOWN", "LEFT", "RIGHT", "LEFT", "RIGHT", "B", "A", "START"]
KONAMI_SECONDS = 10
KONAMI_ARROWS = {"UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→"}
BUA_UNINSTALL_RED = (255, 100, 100)


class BuaUninstallInfoScreen(InfoDialog):
    """Says what uninstalling BUA does. A or Start goes on to the code
    screen, B goes back to Settings."""
    border_color = BUA_UNINSTALL_RED

    def __init__(self):
        super().__init__(t("uninstall_bua"), t("uninstall_bua_info").split("\n"))

    def handle(self, events):
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    push_screen(KonamiCodeScreen()); return
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    push_screen(KonamiCodeScreen()); return
                if e.button == BTN_B:
                    pop_screen(); return

    def draw(self):
        super().draw()
        draw_hints_line(screen, f"A={t('hint_confirm')} | B={t('hint_return')}", FONT_SMALL, ACCENT, (40, 30))


class KonamiCodeScreen(BaseScreen):
    """The last step before uninstalling BUA: the Konami code within
    KONAMI_SECONDS, or it goes back to the info screen. A wrong button
    starts the code over (a wrong Up counts as the first step); the time
    keeps running."""
    def __init__(self):
        self.progress = 0
        self.started_at = pygame.time.get_ticks()
        self.finished = False

    def _presses(self, events) -> List[str]:
        presses = []
        analog_v, analog_h = process_analog_navigation(events)
        if analog_v:
            presses.append("UP" if analog_v == -1 else "DOWN")
        if analog_h:
            presses.append("LEFT" if analog_h == -1 else "RIGHT")
        keys = {
            pygame.K_UP: "UP", pygame.K_DOWN: "DOWN", pygame.K_LEFT: "LEFT", pygame.K_RIGHT: "RIGHT",
            # Keyboard B/A/Start as the app shows them (Esc/Enter/Space), or the letters
            pygame.K_ESCAPE: "B", pygame.K_b: "B",
            pygame.K_RETURN: "A", pygame.K_KP_ENTER: "A", pygame.K_a: "A",
            pygame.K_SPACE: "START",
        }
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                presses.append(keys.get(e.key, "OTHER"))
            if e.type == pygame.JOYHATMOTION:
                x, y = e.value
                if y == 1:
                    presses.append("UP")
                elif y == -1:
                    presses.append("DOWN")
                elif x == -1:
                    presses.append("LEFT")
                elif x == 1:
                    presses.append("RIGHT")
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button == BTN_A:
                    presses.append("A")
                elif e.button == BTN_B:
                    presses.append("B")
                elif e.button == BTN_START:
                    presses.append("START")
                else:
                    presses.append("OTHER")
        return presses

    def handle(self, events):
        for press in self._presses(events):
            if press == KONAMI_CODE[self.progress]:
                self.progress += 1
                if self.progress == len(KONAMI_CODE):
                    self.finished = True
                    pop_screen()  # this screen
                    pop_screen()  # the info screen
                    push_screen(BuaUninstallRunScreen())
                    return
            else:
                self.progress = 1 if press == KONAMI_CODE[0] else 0

    def seconds_left(self) -> int:
        elapsed = pygame.time.get_ticks() - self.started_at
        return max(0, KONAMI_SECONDS - elapsed // 1000)

    def update(self):
        if self.finished:
            return
        if pygame.time.get_ticks() - self.started_at >= KONAMI_SECONDS * 1000:
            self.finished = True
            pop_screen()

    def _step_surface(self, step: str, color) -> pygame.Surface:
        """An arrow, or the B/A/Start button the way the app draws it for
        the current controller (icon, keyboard key or text)."""
        if step in KONAMI_ARROWS:
            return FONT_BIG.render(KONAMI_ARROWS[step], True, color)
        if PAD_STYLE == "keyboard":
            return FONT.render(KEYBOARD_HINT_MAP.get(step, step), True, color)
        mapped = STYLE_ICON_MAP.get(PAD_STYLE, STYLE_ICON_MAP["generic"]).get(step, step)
        icon = BUTTON_ICONS.get(mapped) or BUTTON_ICONS.get(step)
        if icon is not None:
            h = FONT_BIG.get_height()
            w = max(1, int(icon.get_width() * (h / (icon.get_height() or 1))))
            return _scale_and_style_icon(icon, w, h)
        return FONT.render(step.capitalize(), True, color)

    def draw(self):
        draw_background(screen)
        overlay = pygame.Surface((W, H))
        overlay.set_alpha(180)
        overlay.fill(BG)
        screen.blit(overlay, (0, 0))

        dialog_w = min(W - S(120), S(900))
        dialog_h = min(H - S(120), S(380))
        dialog_x = (W - dialog_w) // 2
        dialog_y = (H - dialog_h) // 2
        dialog_rect = pygame.Rect(dialog_x, dialog_y, dialog_w, dialog_h)
        pygame.draw.rect(screen, CARD, dialog_rect, border_radius=15)
        pygame.draw.rect(screen, BUA_UNINSTALL_RED, dialog_rect, width=3, border_radius=15)

        draw_text(screen, t("uninstall_bua"), FONT_BIG, FG, (dialog_x + S(30), dialog_y + S(30)))
        y = dialog_y + S(90)
        for ln in wrap(t("uninstall_bua_code"), dialog_w - S(60), FONT):
            draw_text(screen, ln, FONT, FG, (dialog_x + S(30), y))
            y += S(30)

        # The code, with the steps entered so far highlighted
        steps = [self._step_surface(step, ON_ACCENT if i < self.progress else MUTED)
                 for i, step in enumerate(KONAMI_CODE)]
        gap = S(10)
        row_h = max(s.get_height() for s in steps)
        cells = [max(s.get_width() + S(12), row_h) for s in steps]
        x = dialog_x + (dialog_w - sum(cells) - gap * (len(steps) - 1)) // 2
        y += S(30)
        for i, (surf, cell_w) in enumerate(zip(steps, cells)):
            if i < self.progress:
                box = pygame.Rect(x, y - S(4), cell_w, row_h + S(8))
                pygame.draw.rect(screen, ACCENT, box, border_radius=6)
            screen.blit(surf, (x + (cell_w - surf.get_width()) // 2, y + (row_h - surf.get_height()) // 2))
            x += cell_w + gap

        left = t("uninstall_bua_time_left").format(seconds=self.seconds_left())
        draw_text(screen, left, FONT, MUTED, (dialog_x + S(30), dialog_y + dialog_h - S(50)))


class BuaUninstallRunScreen(RunListScreen):
    """Runs the BUA uninstall, which can't be stopped or left while it runs.
    When BUA is gone, BUA closes after OK. When the uninstall failed, it says
    so; the log is on this screen (X), and B then goes back to Settings."""
    def __init__(self):
        super().__init__([("SBUA (Uninstall)", BUA_UNINSTALL_CMD)], title=t("uninstall_bua"))
        self.reported = False

    def handle(self, events):
        if self.all_finished:
            return super().handle(events)
        # Only the log view works while it runs; B does nothing, and Back
        # doesn't open Settings here (see the main loop).
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if (e.type == pygame.KEYDOWN and e.key == pygame.K_x) or \
               (e.type == pygame.JOYBUTTONDOWN and e.button == BTN_X):
                self.show_log = not self.show_log

    def update(self):
        super().update()
        if self.all_finished and not self.reported:
            self.reported = True
            if any(os.path.exists(p) for p in BUA_UNINSTALL_CHECK):
                push_screen(InfoDialog(t("uninstall_bua"), [t("uninstall_bua_failed")]))
            else:
                push_screen(InfoDialog(t("uninstall_bua"), [t("uninstall_bua_done")],
                                       on_close=lambda: clean_exit(0)))


# Global GitHub cache that persists across UpdaterScreen instances
# This prevents "unknown API error" when re-entering the updater
GITHUB_CACHE: Dict[str, tuple] = {}  # {app: (status, needs_update, detail)}


class UpdaterScreen(BaseScreen):
    def __init__(self):
        global _SCRIPT_DATES_CACHE
        # Invalidate SCRIPT_DATES cache on each updater screen entry to get fresh data
        _SCRIPT_DATES_CACHE = None

        self.items: List[Tuple[str, str, bool, str]] = []  # (app, status_text, needs_update, detail)
        self.idx = 0
        self.selected: Dict[str, bool] = {}
        self.loading = True
        self.error: str | None = None
        self.needs_rescan = False
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self, use_cache=False):
        try:
            # Get apps from JSON history
            json_installed = [k for k in APPS.keys() if is_installed(k)]

            # Scan directory for apps not in JSON (returns dict: app_name -> mtime)
            dir_installed_dict = scan_installed_addons_directory()

            # Combine both lists, removing duplicates
            installed_apps = list(set(json_installed + list(dir_installed_dict.keys())))
            installed_apps.sort()

            results = []
            for app in installed_apps:
                # If using cache and we have cached data for this app, reuse it
                if use_cache and app in GITHUB_CACHE:
                    status, needs, detail = GITHUB_CACHE[app]
                    results.append((app, status, needs, detail))
                    continue

                # Otherwise, fetch from GitHub API
                cmd = APPS.get(app, "")
                parsed = parse_github_raw_url(cmd)
                last_date_str = get_last_install_date(app)
                last_ts = 0.0
                is_from_directory_only = (last_date_str is None or last_date_str == "")

                if last_date_str:
                    try:
                        last_ts = datetime.strptime(last_date_str, "%Y-%m-%d %H:%M:%S").timestamp()
                    except Exception:
                        last_ts = 0.0
                if parsed:
                    owner, repo, branch, path = parsed
                    remote_ts = github_latest_commit_date(owner, repo, branch, path)
                    if remote_ts is None:
                        status = t("unknown_api_error")
                        needs = False
                        detail = f"{owner}/{repo}:{branch}/{path}"
                    else:
                        if remote_ts > last_ts + 1:  # small skew tolerance
                            status = t("update_available")
                            needs = True
                            detail = time.strftime("%Y-%m-%d %H:%M", time.gmtime(remote_ts))
                        else:
                            # Show special status for directory-only apps with their directory timestamp
                            if is_from_directory_only:
                                status = "Installed (no history)"
                                # Use directory modification time if available
                                dir_mtime = dir_installed_dict.get(app)
                                if dir_mtime:
                                    detail = time.strftime("%Y-%m-%d %H:%M", time.localtime(dir_mtime))
                                else:
                                    detail = ""
                            else:
                                status = t("up_to_date")
                                detail = time.strftime("%Y-%m-%d %H:%M", time.gmtime(remote_ts))
                            needs = False
                else:
                    status = t("unknown_source")
                    needs = False
                    detail = ""

                # Cache the result globally
                GITHUB_CACHE[app] = (status, needs, detail)
                results.append((app, status, needs, detail))

            # Sort: updates first, then by name
            results.sort(key=lambda x: (not x[2], x[0].lower()))
            self.items = results
            self.selected = {app: needs for app, _s, needs, _d in self.items if needs}
        except Exception as e:
            self.error = str(e)
        finally:
            self.loading = False

    def rescan(self, use_cache=True):
        """Trigger a rescan of installed apps (uses cache by default to avoid GitHub API calls)"""
        self.loading = True
        self.items = []
        self.idx = 0
        self.selected = {}
        self.error = None
        threading.Thread(target=lambda: self._scan(use_cache=use_cache), daemon=True).start()

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if not self.loading and self.items:
            if analog_v == 1:  # Down
                self.idx = min(self.idx + 1, len(self.items) - 1)
            elif analog_v == -1:  # Up
                self.idx = max(self.idx - 1, 0)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    if not self.loading and self.items:
                        self.idx = min(self.idx + 1, len(self.items)-1)
                if e.key in (pygame.K_UP,):
                    if not self.loading and self.items:
                        self.idx = max(self.idx - 1, 0)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    if not self.loading and self.items:
                        app = self.items[self.idx][0]
                        needs_update = self.items[self.idx][2]
                        if needs_update:
                            # Toggle selection for apps that need updates
                            self.selected[app] = not self.selected.get(app, False)
                if e.key == pygame.K_SPACE:  # Start on keyboard
                    if not self.loading:
                        self.queue_updates()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = min(self.idx + 1, max(0, len(self.items)-1))
                elif y == 1:
                    self.idx = max(self.idx - 1, 0)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_B, BTN_BACK):  # B/Back
                    pop_screen(); return
                if e.button in (BTN_A,):  # A toggle
                    if not self.loading and self.items:
                        app = self.items[self.idx][0]
                        needs_update = self.items[self.idx][2]
                        if needs_update:
                            # Toggle selection for apps that need updates
                            self.selected[app] = not self.selected.get(app, False)
                if e.button in (BTN_START,):  # Start -> queue updates
                    if not self.loading:
                        self.queue_updates()
                if e.button in (BTN_Y,):  # Y -> uninstall current app
                    if not self.loading and self.items:
                        self.uninstall_app()
                if e.button in (BTN_LB, BTN_RB):  # LB+RB -> uninstall, ignoring warnings
                    other = BTN_RB if e.button == BTN_LB else BTN_LB
                    try:
                        held = pygame.joystick.Joystick(e.joy).get_button(other)
                    except Exception:
                        held = False
                    if held and not self.loading and self.items:
                        self.uninstall_app(ignore_warnings=True)

    def uninstall_app(self, ignore_warnings: bool = False):
        """Uninstall the currently selected app. With ignore_warnings the
        uninstaller gets --ignore-warning and removes it without asking."""
        if self.loading or not self.items:
            return
        app = self.items[self.idx][0]
        cmd = APPS.get(app)
        if not cmd:
            return

        # The uninstall command comes from the app list
        uninstall_cmd = UNINSTALL.get(app)
        if not uninstall_cmd:
            push_screen(InfoDialog(t("uninstall"), [t("uninstall_error")]))
            return
        # Only the repo's own uninstallers (curl ... | bash) get the option;
        # ones that don't support it ignore their arguments
        if ignore_warnings and uninstall_cmd.rstrip().endswith("| bash"):
            uninstall_cmd = f"{uninstall_cmd} -s -- --ignore-warning"

        # Run it like an install, so questions the uninstaller asks with
        # dialog are shown in the app. RunListScreen removes the app from
        # history when an "(Uninstall)" job succeeds.
        self.needs_rescan = True
        push_screen(RunListScreen([(f"{app} (Uninstall)", uninstall_cmd)], title=f"{t('uninstall')}: {app}"))

    def queue_updates(self):
        if self.loading:
            return
        # Get all apps that are selected (either auto-selected on load or manually toggled)
        selected_apps = [app for app in self.selected if self.selected.get(app, False)]
        if not selected_apps:
            push_screen(InfoDialog(t("updater"), [t("nothing_selected_update")]))
            return
        for app in selected_apps:
            cmd = APPS.get(app)
            if cmd:
                item = (app, cmd)
                if item not in INSTALL_QUEUE:
                    INSTALL_QUEUE.append(item)
        pop_screen()  # close updater
        push_screen(QueueScreen())

    def update(self):
        """Check if we need to rescan after returning from uninstall"""
        if self.needs_rescan and not self.loading:
            self.needs_rescan = False
            self.rescan()

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        margin = S(48)
        top = draw_screen_header(t("updater_title"))
        current_needs = False
        if not self.loading and self.items:
            try:
                current_needs = bool(self.items[self.idx][2])
            except Exception:
                current_needs = False
        hint_parts = []
        if current_needs:
            hint_parts.append(f"A={t('hint_toggle')}")
        hint_parts.append(f"Y={t('hint_uninstall')}")
        hint_parts.append(f"LB+RB={t('hint_uninstall_ignore')}")
        hint_parts.append(f"Start={t('hint_queue')}")
        hint_parts.append(f"B={t('hint_return')}")
        draw_footer(screen, " | ".join(hint_parts))

        if self.loading:
            draw_spinner(screen, (margin + S(14), top + S(14)), S(14), ACCENT)
            draw_text(screen, t("scanning_updates"), f["body"], MUTED, (margin + S(40), top + S(14) - f["body"].get_height() // 2))
            return
        if self.error:
            draw_text(screen, f"{t('error')}: {self.error}", f["body"], (232, 92, 92), (margin, top))
            return
        if not self.items:
            draw_text(screen, t("no_installed"), f["body"], MUTED, (margin, top))
            return

        pitch, row_h = S(70), S(60)
        first, rows = list_window(len(self.items), self.idx, top, pitch)
        for i in range(first, min(len(self.items), first + rows)):
            app, status, needs, detail = self.items[i]
            rect = pygame.Rect(margin, top + (i - first) * pitch, W - 2 * margin, row_h)
            suffix = f" - {detail}" if detail else ""
            touch_item(self, i, rect)
            draw_app_row(rect, app, i == self.idx, checked=needs and self.selected.get(app, False),
                         subtitle=status + suffix, subtitle_color=ACCENT if needs else MUTED)



class OnScreenKeyboard:
    """Search box and on-screen keyboard, drawn over the dimmed home screen.
    handle() returns a typed character, or BACKSPACE, ENTER or EXIT."""

    ROWS = [
        "1 2 3 4 5 6 7 8 9 0",
        "Q W E R T Y U I O P",
        "A S D F G H J K L",
        "Z X C V B N M",
        "SPACE BACKSPACE ENTER",
    ]
    # Width of the bottom row's keys, in letter keys
    WIDE = {"SPACE": 5, "BACKSPACE": 2, "ENTER": 3}

    def __init__(self):
        self.keys = [key for row in self.ROWS for key in row.split()]
        self.selected = self.keys.index("Q")
        self.rects = []  # key positions from the last draw, for navigation

    def move(self, dx: int, dy: int):
        self.selected = grid_move(self.rects, self.selected, dx, dy)

    def handle(self, events):
        for e in events:
            if e.type == pygame.KEYDOWN:
                # Direct physical keyboard typing support
                if pygame.K_a <= e.key <= pygame.K_z:
                    return chr(e.key - pygame.K_a + ord('A'))
                if pygame.K_0 <= e.key <= pygame.K_9:
                    return chr(e.key - pygame.K_0 + ord('0'))
                if e.key == pygame.K_SPACE:
                    return " "
                if e.key == pygame.K_BACKSPACE:
                    return "BACKSPACE"
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    return "ENTER"
                if e.key == pygame.K_ESCAPE:
                    return "EXIT"
                arrows = {pygame.K_UP: (0, -1), pygame.K_DOWN: (0, 1), pygame.K_LEFT: (-1, 0), pygame.K_RIGHT: (1, 0)}
                if e.key in arrows:
                    self.move(*arrows[e.key])
            if e.type == pygame.JOYHATMOTION:
                x, y = e.value
                if x or y:
                    self.move(x, -y)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button == BTN_A:
                    return self.select_key()
                if e.button == BTN_Y:
                    return "BACKSPACE"
                if e.button == BTN_START:
                    return "ENTER"
                if e.button in (BTN_B, BTN_BACK):
                    return "EXIT"
        return None

    def select_key(self):
        key = self.keys[self.selected]
        return " " if key == "SPACE" else key

    def draw(self, surf, current_text: str = ""):
        f = UI_FONTS
        shade = pygame.Surface((W, H), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 165))
        surf.blit(shade, (0, 0))

        key_w, key_h, gap, pad = S(64), S(54), S(10), S(32)
        cols = max(len(row.split()) for row in self.ROWS)
        keys_w = cols * key_w + (cols - 1) * gap
        field_h = S(64)
        title_h = f["hero"].get_height()
        panel_w = keys_w + 2 * pad
        panel_h = pad + title_h + S(18) + field_h + S(24) + len(self.ROWS) * key_h + (len(self.ROWS) - 1) * gap + pad
        footer_h = S(54)
        panel = pygame.Rect(0, 0, panel_w, panel_h)
        panel.center = (W // 2, max(S(16) + panel_h // 2, (H - footer_h) // 2))
        draw_dialog_panel(panel)

        # Title, and how many add-ons the text matches so far
        x, y = panel.x + pad, panel.y + pad
        isz = S(30)
        draw_icon(surf, "search", (x + isz // 2, y + title_h // 2), isz, ACCENT)
        draw_text(surf, t("search"), f["hero"], FG, (x + isz + S(14), y))
        if current_text.strip():
            count = len(search_apps(current_text))
            img = f["body"].render(f"{t('found')}: {count}", True, FG)
            chip = pygame.Rect(0, 0, img.get_width() + S(28), img.get_height() + S(12))
            chip.midright = (panel.right - pad, y + title_h // 2)
            pygame.draw.rect(surf, SUCCESS if count else CARD_HI, chip, border_radius=chip.h // 2)
            surf.blit(img, img.get_rect(center=chip.center))
        y += title_h + S(18)

        # Search box with a blinking cursor
        field = pygame.Rect(x, y, keys_w, field_h)
        pygame.draw.rect(surf, FIELD, field, border_radius=S(14))
        pygame.draw.rect(surf, ACCENT, field, width=max(2, S(2)), border_radius=S(14))
        fisz = S(26)
        draw_icon(surf, "search", (field.x + S(22) + fisz // 2, field.centery), fisz, MUTED)
        tx = field.x + S(22) + fisz + S(16)
        text_w = field.right - S(22) - tx
        if current_text:
            shown = current_text
            while shown and f["hero"].size(shown)[0] > text_w - S(12):
                shown = shown[1:]  # keep the end of a long text in view
            img = f["hero"].render(shown, True, FG)
        else:
            img = f["hero"].render(fit_text(t("search_placeholder"), f["hero"], text_w), True, TEXT_FAINT)
        surf.blit(img, (tx, field.centery - img.get_height() // 2))
        if pygame.time.get_ticks() // 530 % 2 == 0:
            cx = tx + (img.get_width() + S(3) if current_text else 0)
            ch = f["hero"].get_height()
            pygame.draw.line(surf, ACCENT, (cx, field.centery - ch // 2), (cx, field.centery + ch // 2), max(2, S(2)))
        y += field_h + S(24)

        # Keys, each row centred; the bottom row fills the width
        self.rects = []
        for row in self.ROWS:
            row_keys = row.split()
            widths = [self.WIDE.get(k, 1) * key_w + (self.WIDE.get(k, 1) - 1) * gap for k in row_keys]
            kx = x + (keys_w - sum(widths) - (len(row_keys) - 1) * gap) // 2
            for w in widths:
                self.rects.append(pygame.Rect(kx, y, w, key_h))
                kx += w + gap
            y += key_h + gap
        order = [i for i in range(len(self.keys)) if i != self.selected] + [self.selected]
        for i in order:
            key, rect = self.keys[i], self.rects[i]
            selected = i == self.selected
            if selected:
                rect = rect.inflate(S(6), S(6))
            if key == "ENTER":
                draw_tile(surf, rect, selected, radius=S(10), fill=ACCENT, accent=FG)
            else:
                draw_tile(surf, rect, selected, radius=S(10))
            if key == "BACKSPACE":
                draw_icon(surf, "backspace", rect.center, S(30), ACCENT if selected else FG)
                continue
            if key == "ENTER":
                isz = S(22)
                label = f["tile"].render(t("search"), True, ON_ACCENT)
                lx = rect.centerx - (isz + S(10) + label.get_width()) // 2
                draw_icon(surf, "search", (lx + isz // 2, rect.centery), isz, ON_ACCENT)
                surf.blit(label, (lx + isz + S(10), rect.centery - label.get_height() // 2))
                continue
            text = t("key_space") if key == "SPACE" else key
            label = f["tile"].render(text, True, ACCENT if selected else FG)
            surf.blit(label, label.get_rect(center=rect.center))

        # Cover the home screen's own button bar, then show the keyboard's
        pygame.draw.rect(surf, FOOTER_BG, (0, H - footer_h, W, footer_h))
        draw_footer(surf, f"A={t('hint_type')} | Y={t('hint_delete')} | Start={t('hint_search')} | B={t('hint_cancel')}")


# ------------------------------
# Touchscreen and mouse
# ------------------------------
# Taps and swipes become the input the screens already handle. Screens note
# where they drew things during draw(), and a tap is matched against the last
# frame drawn, which is what is on screen when the finger lands:
# - touch_item(): a list row or menu item; a tap selects it and presses A.
# - touch_action(): anything else; a tap runs a function (the dashboard and
#   library use this so a tap on an add-on selects it rather than installing).
# - button hints in the button bar (HINT_HITS): a tap presses that button.
# A vertical swipe or the mouse wheel moves up and down; screens that set
# touch_swipe_x also take a horizontal swipe as left and right.

HINT_HITS: List[Tuple[pygame.Rect, str]] = []


def _note_hint(surf, key: str, x0: int, x1: int, y: int, font):
    """Remember where a button hint was drawn on screen, so it can be tapped."""
    if surf is screen:
        pad = S(10)
        HINT_HITS.append((pygame.Rect(x0 - pad, y - pad, x1 - x0 + 2 * pad, font.get_height() + 2 * pad), key))


def touch_item(owner, index: int, rect, attr: str = "idx"):
    """Remember where a screen drew an item; a tap sets owner.<attr> = index
    and presses A."""
    owner.__dict__.setdefault("touch_rects", {})[index] = (pygame.Rect(rect), attr)


def touch_action(owner, rect, action):
    """Remember a tappable area; a tap calls action(), which may return a list
    of events to add (such as a button press)."""
    owner.__dict__.setdefault("touch_actions", []).append((pygame.Rect(rect), action))


class TouchInput:
    def __init__(self):
        self.down = None      # where the finger (or mouse button) went down
        self.last = None      # where the last swipe step was counted from
        self.swiped = False

    @staticmethod
    def press(button: int):
        return pygame.event.Event(pygame.JOYBUTTONDOWN, button=button, joy=0, instance_id=0)

    @staticmethod
    def _hat(x: int, y: int):
        return pygame.event.Event(pygame.JOYHATMOTION, value=(x, y), joy=0, instance_id=0, hat=0)

    def translate(self, events, top) -> list:
        """The controller events that this frame's taps, swipes and wheel mean."""
        out = []
        step = S(60)
        sideways = bool(getattr(top, "touch_swipe_x", False))
        for e in events:
            if e.type == pygame.MOUSEMOTION and not getattr(e, "touch", False):
                pygame.mouse.set_visible(True)  # a real mouse: show its pointer
            if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                self.down = self.last = e.pos
                self.swiped = False
            elif e.type == pygame.MOUSEMOTION and self.down is not None:
                dx = e.pos[0] - self.last[0]
                dy = e.pos[1] - self.last[1]
                if sideways and abs(dx) > abs(dy):
                    while abs(dx) >= step:
                        # Finger moving left brings later cards in: focus moves right
                        out.append(self._hat(-1 if dx > 0 else 1, 0))
                        self.last = (self.last[0] + (step if dx > 0 else -step), self.last[1])
                        dx = e.pos[0] - self.last[0]
                        self.swiped = True
                else:
                    while abs(dy) >= step:
                        # Finger moving up scrolls the list on: the selection goes down
                        out.append(self._hat(0, 1 if dy > 0 else -1))
                        self.last = (self.last[0], self.last[1] + (step if dy > 0 else -step))
                        dy = e.pos[1] - self.last[1]
                        self.swiped = True
            elif e.type == pygame.MOUSEBUTTONUP and e.button == 1 and self.down is not None:
                moved = abs(e.pos[0] - self.down[0]) + abs(e.pos[1] - self.down[1])
                if not self.swiped and moved <= S(24):
                    out += self.tap(e.pos, top)
                self.down = None
            elif e.type == pygame.MOUSEWHEEL and e.y:
                out += [self._hat(0, 1 if e.y > 0 else -1)] * min(5, abs(e.y))
        return out

    def tap(self, pos, top) -> list:
        buttons = {"A": BTN_A, "B": BTN_B, "X": BTN_X, "Y": BTN_Y, "START": BTN_START,
                   "BACK": BTN_BACK, "SELECT": BTN_BACK, "LB": BTN_LB, "RB": BTN_RB}
        for rect, key in HINT_HITS:
            if rect.collidepoint(pos) and key in buttons:
                return [self.press(buttons[key])]
        if top is None:
            return []
        # The search keyboard over the home screen: a tap types that key
        if isinstance(top, MenuScreen) and top.search_mode:
            for i, rect in enumerate(top.keyboard.rects):
                if rect.collidepoint(pos):
                    top.keyboard.selected = i
                    return [self.press(BTN_A)]
            return []
        for rect, action in reversed(getattr(top, "touch_actions", [])):
            if rect.collidepoint(pos):
                return action() or []
        items = dict(getattr(top, "touch_rects", {}))
        for i, rect in enumerate(getattr(top, "rects", None) or []):
            if rect is not None:
                items.setdefault(i, (rect, "idx"))
        for i, (rect, attr) in items.items():
            if rect.collidepoint(pos):
                setattr(top, attr, i)
                return [self.press(BTN_A)]
        return []


TOUCH = TouchInput()


# ------------------------------
# Screen stack helpers and queue
# ------------------------------

SCREENS: List[BaseScreen] = []
INSTALL_QUEUE: List[Tuple[str, str]] = []  # Global queue for installs
SELECTED_APPS: Dict[str, bool] = {}  # Global selections that persist across category navigation

def get_settings_items() -> List[Tuple[str, str]]:
    """Settings items with current language translations"""
    return [
        (t("controller_layout"), t("controller_layout_desc")),
        (t("configure_buttons"), t("configure_buttons_desc")),
        (t("language"), t("language_desc")),
        (t("cards_per_page"), t("cards_per_page_desc")),
        (t("theme"), t("theme_desc")),
        (t("uninstall_bua"), t("uninstall_bua_desc")),
    ]


class SettingsScreen(BaseScreen):
    def __init__(self):
        self.items = get_settings_items()
        self.idx = 0

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v == 1:  # Down
            self.idx = (self.idx + 1) % len(self.items)
        elif analog_v == -1:  # Up
            self.idx = (self.idx - 1) % len(self.items)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE,):
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.items)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.items)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.activate()
            if e.type == pygame.JOYHATMOTION:
                x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.items)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.items)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.activate()
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return

    def activate(self):
        name = self.items[self.idx][0]
        if name == t("controller_layout"):
            push_screen(ControllerLayoutScreen())
        elif name == t("configure_buttons"):
            ok = run_manual_button_mapper()
            msg = [t("controller_mapped") if ok else t("mapping_canceled")]
            push_screen(InfoDialog(t("settings_title"), msg))
        elif name == t("language"):
            push_screen(LanguageScreen())
        elif name == t("cards_per_page"):
            push_screen(CardsPerPageScreen())
        elif name == t("theme"):
            push_screen(ThemeScreen())
        elif name == t("uninstall_bua"):
            push_screen(BuaUninstallInfoScreen())

    def draw(self):
        draw_background(screen)
        top = draw_screen_header(t("settings_title"))
        draw_footer(screen, f"A={t('hint_open')} | B={t('hint_return')} | Back={t('hint_close_settings')}")
        icons = {
            t("controller_layout"): "games",
            t("configure_buttons"): "gear",
            t("language"): "globe",
            t("cards_per_page"): "windows",
            t("theme"): "monitor",
            t("uninstall_bua"): "trash",
        }
        pitch, row_h = S(84), S(74)
        first, rows = list_window(len(self.items), self.idx, top, pitch)
        for i in range(first, min(len(self.items), first + rows)):
            name, desc = self.items[i]
            danger = name == t("uninstall_bua")
            rect = pygame.Rect(S(48), top + (i - first) * pitch, W - 2 * S(48), row_h)
            touch_item(self, i, rect)
            draw_list_row(rect, i == self.idx, name, desc, icon=icons.get(name, ""),
                          accent=BUA_UNINSTALL_RED if danger else None)


class ControllerLayoutScreen(BaseScreen):
    def __init__(self):
        self.options = [
            (t("auto_detected"), "auto"),
            ("Xbox", "xbox"),
            ("PlayStation", "playstation"),
            ("Nintendo", "nintendo"),
            ("Generic", "generic"),
        ]
        style = PAD_STYLE_USER_OVERRIDE if PAD_STYLE_USER_OVERRIDE else "auto"
        self.idx = next((i for i, (_n, v) in enumerate(self.options) if v == style), 0)

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v == 1:  # Down
            self.idx = (self.idx + 1) % len(self.options)
        elif analog_v == -1:  # Up
            self.idx = (self.idx - 1) % len(self.options)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE,):
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.options)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.options)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.apply_choice()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.options)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.options)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.apply_choice()
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return

    def apply_choice(self):
        _label, val = self.options[self.idx]
        set_pad_style_choice(val)
        msg = [f"{t('layout_set_to')} {PAD_STYLE}"]
        push_screen(InfoDialog(t("settings"), msg))

    def draw(self):
        draw_background(screen)
        top = draw_screen_header(t("controller_layout_title"),
                                 f"{t('device')}: {input_style_label()}     {t('current')}: {PAD_STYLE}")
        draw_footer(screen, f"A={t('hint_select')} | B={t('hint_return')} | Back={t('hint_back_settings')}")
        pitch, row_h = S(68), S(58)
        first, rows = list_window(len(self.options), self.idx, top, pitch)
        for i in range(first, min(len(self.options), first + rows)):
            label, _val = self.options[i]
            rect = pygame.Rect(S(48), top + (i - first) * pitch, W - 2 * S(48), row_h)
            touch_item(self, i, rect)
            draw_list_row(rect, i == self.idx, label)


class LanguageScreen(BaseScreen):
    def __init__(self):
        self.options = get_available_languages()  # List of (name, code, native_name) tuples
        # Find current language index
        self.idx = next((i for i, (_n, code, _native) in enumerate(self.options) if code == CURRENT_LANGUAGE), 0)
        self.scroll_offset = 0

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v == 1:  # Down
            self.idx = (self.idx + 1) % len(self.options)
            self.adjust_scroll()
        elif analog_v == -1:  # Up
            self.idx = (self.idx - 1) % len(self.options)
            self.adjust_scroll()

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.options)
                    self.adjust_scroll()
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.options)
                    self.adjust_scroll()
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.apply_choice()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.options)
                    self.adjust_scroll()
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.options)
                    self.adjust_scroll()
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.apply_choice()
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return

    def adjust_scroll(self):
        """Adjust scroll offset to keep selected item visible"""
        item_height = 48
        list_h = H - 180
        visible_items = get_visible_items(list_h, item_height)

        if self.idx < self.scroll_offset:
            self.scroll_offset = self.idx
        elif self.idx >= self.scroll_offset + visible_items:
            self.scroll_offset = self.idx - visible_items + 1

        # Clamp scroll offset
        max_scroll = max(0, len(self.options) - visible_items)
        self.scroll_offset = max(0, min(self.scroll_offset, max_scroll))

    def apply_choice(self):
        global CURRENT_LANGUAGE, TRANSLATIONS, TOP_LEVEL
        _name, code, native = self.options[self.idx]

        # Save and load the new language
        save_language(code)

        # Refresh TOP_LEVEL menu with new translations
        TOP_LEVEL = get_top_level()

        # Update all screens in the stack with new translations
        for screen in SCREENS:
            if isinstance(screen, MenuScreen):
                screen.title = t("main_title")
                screen.items = TOP_LEVEL
                # Recalculate stats to update translated strings
                if screen.stats:
                    screen.stats = screen.calculate_stats()
            elif isinstance(screen, SettingsScreen):
                # Refresh settings items with new translations
                screen.items = get_settings_items()

        msg = [f"{t('language')}: {native}"]
        push_screen(InfoDialog(t("settings_title"), msg))

    def draw(self):
        draw_background(screen)
        current_native = next((native for _name, code, native in self.options if code == CURRENT_LANGUAGE), CURRENT_LANGUAGE.upper())
        top = draw_screen_header(t("language"), f"{t('current')}: {current_native}")
        draw_footer(screen, f"A={t('hint_select')} | B={t('hint_return')} | Back={t('hint_back_settings')}")
        pitch, row_h = S(68), S(58)
        first, rows = list_window(len(self.options), self.idx, top, pitch)
        for i in range(first, min(len(self.options), first + rows)):
            _name, code, native = self.options[i]
            rect = pygame.Rect(S(48), top + (i - first) * pitch, W - 2 * S(48), row_h)
            touch_item(self, i, rect)
            draw_list_row(rect, i == self.idx, native, current=code == CURRENT_LANGUAGE)


class CardsPerPageScreen(BaseScreen):
    def __init__(self):
        # Options for number of cards per page
        self.options = [
            ("Auto", "auto"),
            ("3", "3"),
            ("4", "4"),
            ("5", "5"),
            ("6", "6"),
            ("7", "7"),
            ("8", "8"),
            ("9", "9"),
            ("10", "10"),
        ]
        self.idx = 0
        self.scroll_offset = 0
        # Find current setting
        for i, (label, value) in enumerate(self.options):
            if value == CARDS_PER_PAGE:
                self.idx = i
                break

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v == 1:  # Down
            self.idx = (self.idx + 1) % len(self.options)
        elif analog_v == -1:  # Up
            self.idx = (self.idx - 1) % len(self.options)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE,):
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.options)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.options)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.apply_choice()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.options)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.options)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.apply_choice()
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return

    def apply_choice(self):
        label, value = self.options[self.idx]
        save_cards_per_page(value)
        msg = [f"{t('cards_per_page')}: {label}"]
        push_screen(InfoDialog(t("settings_title"), msg))

    def draw(self):
        draw_background(screen)
        current_label = next((label for label, value in self.options if value == CARDS_PER_PAGE), CARDS_PER_PAGE)
        top = draw_screen_header(t("cards_per_page"), f"{t('current')}: {current_label}")
        draw_footer(screen, f"A={t('hint_select')} | B={t('hint_return')} | Back={t('hint_close_settings')}")
        pitch, row_h = S(68), S(58)
        first, rows = list_window(len(self.options), self.idx, top, pitch)
        self.scroll_offset = first
        for i in range(first, min(len(self.options), first + rows)):
            label, value = self.options[i]
            rect = pygame.Rect(S(48), top + (i - first) * pitch, W - 2 * S(48), row_h)
            touch_item(self, i, rect)
            draw_list_row(rect, i == self.idx, label, current=value == CARDS_PER_PAGE)


class ThemeScreen(BaseScreen):
    """Settings > Theme. Moving through the list previews each theme; A keeps
    it, B puts the saved one back."""

    def __init__(self):
        self.options = list(THEMES)
        self.saved = THEME
        self.idx = self.options.index(THEME) if THEME in self.options else 0

    def move(self, step: int):
        self.idx = (self.idx + step) % len(self.options)
        apply_theme(self.options[self.idx])

    def leave(self):
        if THEME != self.saved:
            apply_theme(self.saved)
        pop_screen()

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v in (1, -1):
            self.move(analog_v)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE,):
                    self.leave(); return
                if e.key in (pygame.K_DOWN,):
                    self.move(1)
                if e.key in (pygame.K_UP,):
                    self.move(-1)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.apply_choice()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.move(1)
                elif y == 1:
                    self.move(-1)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.apply_choice()
                if e.button in (BTN_B, BTN_BACK):
                    self.leave(); return

    def apply_choice(self):
        name = self.options[self.idx]
        apply_theme(name)
        save_theme(name)
        self.saved = name
        push_screen(InfoDialog(t("settings_title"), [f"{t('theme')}: {t('theme_' + name)}"]))

    def draw(self):
        draw_background(screen)
        top = draw_screen_header(t("theme"), f"{t('current')}: {t('theme_' + self.saved)}")
        draw_footer(screen, f"A={t('hint_select')} | B={t('hint_return')} | Back={t('hint_back_settings')}")
        pitch, row_h = S(68), S(58)
        first, rows = list_window(len(self.options), self.idx, top, pitch)
        for i in range(first, min(len(self.options), first + rows)):
            name = self.options[i]
            rect = pygame.Rect(S(48), top + (i - first) * pitch, W - 2 * S(48), row_h)
            current = name == self.saved
            draw_list_row(rect, i == self.idx, t("theme_" + name), current=current)
            # A swatch of the theme's accent, left of the tick
            r = S(13)
            cx = rect.right - S(20) - r - (2 * S(12) + S(16) if current else 0)
            pygame.draw.circle(screen, THEMES[name], (cx, rect.centery), r)
            pygame.draw.circle(screen, MUTED, (cx, rect.centery), r, max(1, S(2)))


class ResolutionScreen(BaseScreen):
    def __init__(self):
        # Common resolution options (including CRT resolutions)
        self.options = [
            ("Native (Borderless)", 0, 0),
            ("640x480", 640, 480),
            ("800x600", 800, 600),
            ("1024x768", 1024, 768),
            ("1280x960", 1280, 960),
            ("1280x1024", 1280, 1024),
            ("1600x1200", 1600, 1200),
            ("800x480", 800, 480),
            ("1024x600", 1024, 600),
            ("1280x720", 1280, 720),
            ("1280x800", 1280, 800),
            ("1366x768", 1366, 768),
            ("1600x900", 1600, 900),
            ("1920x1080", 1920, 1080),
            ("2560x1440", 2560, 1440),
            ("3840x2160", 3840, 2160),
        ]
        self.idx = 0
        self.scroll_offset = 0
        # Find current resolution
        current_w, current_h = W, H
        for i, (label, w, h) in enumerate(self.options):
            if label == "Native (Borderless)" and not load_saved_resolution():
                self.idx = i
                break
            elif w == current_w and h == current_h:
                self.idx = i
                break

    def handle(self, events):
        # Process analog stick for navigation (arcade cabinet support)
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v == 1:  # Down
            self.idx = (self.idx + 1) % len(self.options)
        elif analog_v == -1:  # Up
            self.idx = (self.idx - 1) % len(self.options)

        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE,):
                    pop_screen(); return
                if e.key in (pygame.K_DOWN,):
                    self.idx = (self.idx + 1) % len(self.options)
                if e.key in (pygame.K_UP,):
                    self.idx = (self.idx - 1) % len(self.options)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.apply_choice()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self.idx = (self.idx + 1) % len(self.options)
                elif y == 1:
                    self.idx = (self.idx - 1) % len(self.options)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_A, BTN_START):
                    self.apply_choice()
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return

    def apply_choice(self):
        # Display is now fixed at 1280x720 with SCALED|FULLSCREEN to prevent KMS corruption
        # Resolution changes are disabled for safe operation on Batocera KMS/DRM backend
        msg = [
            "Resolution is fixed at 1280x720 for safe operation.",
            "The display uses pygame.SCALED to fit your screen",
            "without changing the video mode or corrupting KMS."
        ]
        push_screen(InfoDialog(t("settings_title"), msg))

    def draw(self):
        draw_background(screen)
        saved_res = load_saved_resolution()
        current_label = f"{saved_res[0]}x{saved_res[1]}" if saved_res else "Native (Borderless)"
        top = draw_screen_header(t("resolution"), f"{t('current')}: {current_label} ({W}x{H})")
        draw_footer(screen, f"A={t('hint_select')} | B={t('hint_return')} | Back={t('hint_close_settings')}")
        pitch, row_h = S(68), S(58)
        first, rows = list_window(len(self.options), self.idx, top, pitch)
        self.scroll_offset = first
        for i in range(first, min(len(self.options), first + rows)):
            label, res_w, res_h = self.options[i]
            if saved_res:
                current = (res_w, res_h) == tuple(saved_res[:2])
            else:
                current = not res_w
            rect = pygame.Rect(S(48), top + (i - first) * pitch, W - 2 * S(48), row_h)
            touch_item(self, i, rect)
            draw_list_row(rect, i == self.idx, label, current=current)


def push_screen(s: BaseScreen):
    SCREENS.append(s)

def pop_screen():
    if SCREENS:
        SCREENS.pop()


def main():
    push_screen(LauncherScreen())

    # Check for controller mapping before showing changelog
    if not _apply_saved_button_map_if_any():
        try:
            _auto = os.environ.get("BUA_AUTOMAP_ON_FIRST_RUN", "1").strip() in ("1","true","yes")
            if pygame.joystick.get_count() > 0 and _auto:
                run_manual_button_mapper()
        except Exception:
            pass

    # Show changelog if there's new content
    if should_show_changelog():
        push_screen(ChangelogDialog())

    while True:
        events = pygame.event.get()
        events += TOUCH.translate(events, SCREENS[-1] if SCREENS else None)
        # Handle window resize for windowed mode
        # React to device add/remove and resizing
        global PAD_STYLE, JOYS, LAST_JOY_COUNT
        curr_count = pygame.joystick.get_count()
        if curr_count != LAST_JOY_COUNT:
            # Rebuild joystick handles
            JOYS = [pygame.joystick.Joystick(i) for i in range(curr_count)]
            for j in JOYS:
                try:
                    j.init()
                except Exception:
                    pass
            LAST_JOY_COUNT = curr_count
            PAD_STYLE = detect_pad_style()
            update_button_mapping()

        open_settings = False
        for ev in events:
            if ev.type == pygame.VIDEORESIZE and os.environ.get("BUA_WINDOWED"):
                handle_resize(ev.w, ev.h)
            # Pygame 2 joy hotplug events
            if ev.type in (getattr(pygame, 'JOYDEVICEADDED', None), getattr(pygame, 'JOYDEVICEREMOVED', None)):
                PAD_STYLE = detect_pad_style()
                update_button_mapping()
                # If a controller was just added and no mapping exists, prompt user to map it
                if ev.type == getattr(pygame, 'JOYDEVICEADDED', None):
                    if pygame.joystick.get_count() > 0 and not _load_saved_button_map():
                        # Check if auto-mapping is enabled (default yes)
                        _auto = os.environ.get("BUA_AUTOMAP_ON_FIRST_RUN", "1").strip() in ("1","true","yes")
                        if _auto:
                            try:
                                ok = run_manual_button_mapper()
                                if ok:
                                    msg = [t("controller_mapped") if hasattr(t, '__call__') else "Controller mapped successfully!"]
                                    push_screen(InfoDialog(t("settings_title") if hasattr(t, '__call__') else "Settings", msg))
                            except Exception:
                                pass
            # Global: Back opens Settings
            if ev.type == pygame.JOYBUTTONDOWN:
                try:
                    if ev.button == BTN_BACK:
                        open_settings = True
                except Exception:
                    pass
            # Keyboard AltGr (Right Alt) acts as Back -> open Settings
            if ev.type == pygame.KEYDOWN:
                try:
                    if ev.key == pygame.K_RALT:
                        open_settings = True
                except Exception:
                    pass
        # If requested, open Settings and consume the Back event for this frame
        if open_settings:
            try:
                top = SCREENS[-1] if SCREENS else None
                # Not over Settings itself, or over a running BUA uninstall
                if not isinstance(top, (SettingsScreen, ControllerLayoutScreen, ThemeScreen, BuaUninstallRunScreen)):
                    push_screen(SettingsScreen())
                # Filter out Back button events so Settings doesn't immediately close
                events = [e for e in events if not (
                    (getattr(e, 'type', None) == pygame.JOYBUTTONDOWN and getattr(e, 'button', None) == BTN_BACK)
                    or (getattr(e, 'type', None) == pygame.KEYDOWN and getattr(e, 'key', None) == pygame.K_RALT)
                )]
            except Exception:
                pass
        if not SCREENS:
            break
        curr = SCREENS[-1]
        curr.handle(events)
        curr.update()
        HINT_HITS.clear()
        for s in SCREENS:
            s.__dict__.pop("touch_rects", None)
            s.__dict__.pop("touch_actions", None)
        curr.draw()
        # Persistent hints overlay across all screens
        draw_persistent_hints(screen)
        pygame.display.flip()
        clock.tick(60)


def play_splash_and_load():
    """Play splash video while loading assets and translations in background."""
    import tempfile

    # Start background loading immediately
    loading_complete = threading.Event()

    def load_in_background():
        """Load the app list, translations and assets in background."""
        # The app list downloads alongside the translations and assets
        app_list_thread = threading.Thread(target=load_app_tables, daemon=True)
        app_list_thread.start()
        try:
            # Load translations
            load_language()
            # Load cards per page preference
            load_saved_cards_per_page()
            # Load the color theme (before the background is built)
            load_saved_theme()
            # Load assets (images, icons)
            init_assets()
        except Exception as e:
            print(f"[BUA] Error loading assets: {e}")
        finally:
            app_list_thread.join()
            loading_complete.set()

    print("[BUA] Loading assets in background...")
    loader_thread = threading.Thread(target=load_in_background, daemon=True)
    loader_thread.start()

    # Download and play splash video while loading
    splash_url = "https://raw.githubusercontent.com/KevoBato/sbua/main/app/extra/splash.mp4"
    splash_file = None

    try:
        # Check if cached splash exists
        if os.path.exists(SPLASH_CACHE_FILE):
            print("[BUA] Using cached splash video")
            splash_file = SPLASH_CACHE_FILE
        else:
            # Download splash with retry logic
            print("[BUA] Downloading splash video...")
            splash_data = fetch_url_with_retry(
                splash_url,
                headers={"User-Agent": "BUA-Splash"},
                timeout=5,
                retries=2
            )

            # Save to cache
            try:
                os.makedirs(os.path.dirname(SPLASH_CACHE_FILE), exist_ok=True)
                with open(SPLASH_CACHE_FILE, 'wb') as f:
                    f.write(splash_data)
                splash_file = SPLASH_CACHE_FILE
                print(f"[BUA] Splash video cached to {SPLASH_CACHE_FILE}")
            except Exception as e:
                # If caching fails, use temp file
                print(f"[BUA] Could not cache splash: {e}, using temp file")
                with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
                    f.write(splash_data)
                    splash_file = f.name

        if splash_file:
            print(f"[BUA] Playing splash video...")

        # Play video in the pygame window using cv2
        try:
            import cv2

            video = cv2.VideoCapture(splash_file)
            fps = video.get(cv2.CAP_PROP_FPS) or 30
            frame_delay = 1.0 / fps

            global screen
            video_running = True
            last_frame_time = 0

            while video_running and not loading_complete.is_set():
                current_time = pygame.time.get_ticks() / 1000.0

                # Only read next frame if enough time has passed
                if current_time - last_frame_time >= frame_delay:
                    ret, frame = video.read()

                    if not ret:
                        # Loop video
                        video.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        continue

                    # Convert BGR to RGB
                    frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

                    # Scale frame to screen size
                    frame = cv2.resize(frame, (screen.get_width(), screen.get_height()))

                    # Transpose for pygame
                    frame = frame.swapaxes(0, 1)

                    # Convert to pygame surface and display
                    frame_surface = pygame.surfarray.make_surface(frame)

                    # Center the frame on screen
                    x = (screen.get_width() - frame_surface.get_width()) // 2
                    y = (screen.get_height() - frame_surface.get_height()) // 2

                    # Display frame centered
                    screen.fill((0, 0, 0))  # Clear screen with black
                    screen.blit(frame_surface, (x, y))
                    pygame.display.flip()

                    last_frame_time = current_time

                # Handle events to prevent freezing
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        video_running = False

                pygame.time.Clock().tick(60)

            video.release()

        except (ImportError, Exception) as e:
            print(f"[BUA] Could not play video with cv2: {e}, showing loading screen instead")
            # Show a simple loading screen if ffplay not available (e.g., on Windows)
            # Use existing screen instead of creating new unsafe fullscreen mode
            splash_screen = screen
            splash_screen.fill((20, 24, 31))

            # Show loading text
            font = pygame.font.Font(None, 72)
            text = font.render("Loading...", True, (235, 242, 247))
            text_rect = text.get_rect(center=(splash_screen.get_width() // 2, splash_screen.get_height() // 2))
            splash_screen.blit(text, text_rect)
            pygame.display.flip()

            loading_complete.wait()

        # Clean up temp file only (not cached file)
        if splash_file and splash_file != SPLASH_CACHE_FILE:
            try:
                os.unlink(splash_file)
            except:
                pass

    except Exception as e:
        print(f"[BUA] Could not download/play splash video: {e}")
        print(f"[BUA] Showing loading screen fallback")
        # Show a simple loading screen as fallback
        try:
            splash_screen = screen
            splash_screen.fill((20, 24, 31))
            font = pygame.font.Font(None, 72)
            text = font.render("Loading...", True, (235, 242, 247))
            text_rect = text.get_rect(center=(splash_screen.get_width() // 2, splash_screen.get_height() // 2))
            splash_screen.blit(text, text_rect)
            pygame.display.flip()
        except:
            pass
        # Just wait for loading without video
        loading_complete.wait()

    # Wait for loading to complete if not already done
    loading_complete.wait()

    # Initialize TOP_LEVEL now that translations are loaded
    global TOP_LEVEL
    TOP_LEVEL = get_top_level()

    # Set window caption now that translations are loaded
    pygame.display.set_caption(t('main_title'))

    print("[BUA] Ready!")

def setup_window_rules():
    """Keep BUA's window rules for Batocera's Wayland desktop (labwc) current.

    labwc leaves add-on windows small and without a title bar unless it has a
    rule for them (Openbox on X11 made every window full screen). The
    bua_window_rules service applies app/window_rules.txt to labwc at every
    boot; this refreshes the list and the service on each launch and applies
    any change straight away. Runs in the background so it never slows the
    menu, and does nothing when Batocera has no labwc (X11/Openbox)."""
    if not os.path.exists("/usr/share/labwc/rc.xml"):
        return
    # BUA keeps the same rules and service current; SBUA leaves them to it
    if os.path.exists("/userdata/roms/ports/bua.sh"):
        return

    def worker():
        base = "https://raw.githubusercontent.com/KevoBato/sbua/main/app/"
        targets = [
            (base + "bua_window_rules", "/userdata/system/services/bua_window_rules", 0o755),
            (base + "window_rules.txt", "/userdata/system/add-ons/bua/window_rules.txt", 0o644),
        ]
        changed = False
        for url, path, mode in targets:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "BUA-Installer"})
                with urllib.request.urlopen(req, timeout=10) as response:
                    data = response.read()
            except Exception as e:
                print(f"[BUA] Could not fetch {os.path.basename(path)}: {e}")
                continue
            try:
                with open(path, "rb") as f:
                    if f.read() == data:
                        continue
            except OSError:
                pass
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
            os.chmod(path, mode)
            changed = True
        service = "/userdata/system/services/bua_window_rules"
        if changed and os.path.exists(service):
            subprocess.run(["batocera-services", "enable", "bua_window_rules"],
                           check=False, timeout=10, capture_output=True)
            subprocess.run(["bash", service, "start"], check=False, timeout=60, capture_output=True)
            print("[BUA] Window rules updated")

    threading.Thread(target=worker, daemon=True).start()

def setup_custom_service_handler():
    """Download custom_service_handler when it is missing or older than v2,
    switch it on and let it link custom.sh to custom_service (see the
    handler's own comments)."""
    SERVICE_FILE = "/userdata/system/services/custom_service_handler"
    SERVICE_URL = "https://raw.githubusercontent.com/KevoBato/sbua/main/app/custom_service_handler"
    VERSION_TAG = "# BUA custom_service_handler v2"

    try:
        # Already the current handler
        if os.path.exists(SERVICE_FILE):
            try:
                with open(SERVICE_FILE, "r", encoding="utf-8", errors="replace") as f:
                    if VERSION_TAG in f.read():
                        return
            except OSError:
                pass

        print("[BUA] Downloading custom_service_handler...")

        # Ensure services directory exists
        os.makedirs("/userdata/system/services", exist_ok=True)

        # Download the service file
        req = urllib.request.Request(SERVICE_URL, headers={"User-Agent": "BUA-Installer"})
        with urllib.request.urlopen(req, timeout=10) as response:
            service_content = response.read()

        # Write service file
        with open(SERVICE_FILE, 'wb') as f:
            f.write(service_content)

        # Make it executable
        os.chmod(SERVICE_FILE, 0o755)

        print("[BUA] custom_service_handler downloaded successfully")

        # Enable it, then link custom.sh to custom_service now. "migrate"
        # runs no boot lines: they already ran at this boot.
        subprocess.run(["batocera-services", "enable", "custom_service_handler"],
                      check=False, timeout=10, capture_output=True)
        subprocess.run(["bash", SERVICE_FILE, "migrate"],
                      check=False, timeout=30, capture_output=True)

        print("[BUA] custom_service_handler enabled; custom.sh linked to custom_service")

    except Exception as e:
        print(f"[BUA] Could not setup custom_service_handler: {e}")

def live_update():
    symlink_manager_path = "/userdata/system/services/symlink_manager"
    update_tag = "# Updated 11/12/25"

    # If script exists and contains the update tag, nothing to do
    if os.path.exists(symlink_manager_path):
        try:
            with open(symlink_manager_path, "r", encoding="utf-8") as f:
                contents = f.read()
            if update_tag in contents:
                return
        except Exception as e:
            print(f"[BUA] Could not read symlink_manager for update check: {e}")

    # Live-update / reinstall BUA silently
    try:
        subprocess.run(
            ["bash", "-lc", "curl -L https://raw.githubusercontent.com/KevoBato/sbua/main/app/install_new.sh | bash"],
            check=False
        )
    except Exception as e:
        print(f"[BUA] Failed to reinstall BUA from https://raw.githubusercontent.com/KevoBato/sbua/main/app/install_new.sh: {e}")

    # Ensure usercustomize.py is present (BUA Python hook for add-on generators)
    usercustomize_path = f"/userdata/system/.local/lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages/usercustomize.py"
    if not os.path.exists(usercustomize_path):
        try:
            os.makedirs(os.path.dirname(usercustomize_path), exist_ok=True)
            subprocess.run(
                ["curl", "-fLs", "-o", usercustomize_path,
                 "https://raw.githubusercontent.com/KevoBato/sbua/main/app/usercustomize.py"],
                check=False
            )
        except Exception as e:
            print(f"[BUA] Failed to install usercustomize.py: {e}")
def check_symlink_manager_and_warn():
    symlink_manager_path = "/userdata/system/services/symlink_manager"

    # If symlink_manager is present, nothing to do
    if os.path.exists(symlink_manager_path):
        return

    # Re-run the BUA installer (non-fatal if it fails)
    try:
        subprocess.run(
            ["bash", "-lc", "curl -L https://raw.githubusercontent.com/KevoBato/sbua/main/app/install_new.sh | bash"],
            check=False
        )
    except Exception as e:
        print(f"[BUA] Failed to reinstall BUA from https://raw.githubusercontent.com/KevoBato/sbua/main/app/install_new.sh: {e}")

    # Simple BUA-style modal message using pygame
    title = "Reinstallation Required"
    body_lines = [
        "You've run the RGS install script since installing BUA!",
        "",
        "BUA has reinstalled, but previous application installs",
        "will need to be installed again.",
        "",
    ]

    # Blocking loop until user acknowledges
    clock = pygame.time.Clock()
    acknowledged = False

    while not acknowledged:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                clean_exit(0)

            if event.type == pygame.KEYDOWN:
                if event.key in (
                    pygame.K_RETURN,
                    pygame.K_KP_ENTER,
                    pygame.K_SPACE,
                    pygame.K_ESCAPE,
                ):
                    acknowledged = True

            if event.type == pygame.JOYBUTTONDOWN:
                if event.button in (BTN_A, BTN_B, BTN_START):
                    acknowledged = True

        # Draw background + centered card
        draw_background(screen)

        cx, cy = W // 2, H // 2
        box_w = min(S(800), W - S(80))
        box_h = S(280)
        rect = pygame.Rect(cx - box_w // 2, cy - box_h // 2, box_w, box_h)

        pygame.draw.rect(screen, CARD, rect, border_radius=16)
        pygame.draw.rect(screen, SELECT, rect, width=3, border_radius=16)

        # Title
        draw_text(
            screen,
            title,
            FONT,
            FG,
            (rect.x + S(20), rect.y + S(20)),
        )

        # Body text
        y = rect.y + S(70)
        for line in body_lines:
            draw_text(
                screen,
                line,
                FONT_SMALL,
                FG if line else MUTED,
                (rect.x + S(20), y),
            )
            y += S(26)

        pygame.display.flip()
        clock.tick(60)

# ------------------------------
# Updater (runs from SBUA's main branch)
# ------------------------------
# The version-aware Updater lives in app/updater/ in this repo and runs
# straight from main, the way this file does. At start BUA downloads the
# files app/updater/files.json lists into a temporary folder, deleted when
# BUA exits, and runs bua_updater_overlay.py from it. Nothing is installed
# or kept on the box: boxes run exactly what was reviewed on main.
UPDATER_BASE_URL = f"{BUA_BASE_URL}/app/updater"
UPDATER_DIR = ""          # this run's temporary folder, once loaded
UPDATER_LOADED = False
UPDATER_LOAD_ERROR = ""   # why the Updater couldn't be loaded, if it couldn't
_UPDATER_PATH = re.compile(r"[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)*")
_UPDATER_MAX_BYTES = 4 * 1024 * 1024


def _check_updater_path(relative: str):
    if not _UPDATER_PATH.fullmatch(relative) or ".." in relative.split("/"):
        raise ValueError(f"unsafe updater path: {relative}")


# Waits before the second and third try of an Updater download. GitHub often
# resets one connection out of many on Wi-Fi, and the Updater makes about 15
# at each start: without retrying, one reset meant no Updater.
UPDATER_RETRY_WAITS = (1, 2)


def updater_read_url(url: str, max_bytes: int, timeout: float = 10) -> bytes:
    """GET url, at most max_bytes, tried up to 3 times. On some home networks
    GitHub drops many IPv6 connections, so the last try uses IPv4 (as
    download_with_retries does). A 4xx answer or a file that is too large is
    not tried again: those don't fix themselves."""
    name = url.rsplit("/", 1)[-1]
    waits = (0,) + UPDATER_RETRY_WAITS
    for attempt, wait in enumerate(waits, 1):
        if wait:
            time.sleep(wait)
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "BUA-Updater", "Cache-Control": "no-cache"})
            open_url = _open_ipv4 if attempt == len(waits) else urllib.request.urlopen
            with open_url(request, timeout=timeout) as response:
                data = response.read(max_bytes + 1)
        except Exception as exc:
            permanent = isinstance(exc, urllib.error.HTTPError) and exc.code < 500
            if permanent or attempt == len(waits):
                raise
            print(f"[BUA] {name}: {exc}; trying again")
            continue
        if len(data) > max_bytes:
            raise ValueError(f"{name} is too large")
        return data
    raise AssertionError("unreachable")


def _updater_fetch(relative: str, timeout: float = 10) -> bytes:
    """One file of app/updater/ from main."""
    _check_updater_path(relative)
    return updater_read_url(f"{UPDATER_BASE_URL}/{relative}", _UPDATER_MAX_BYTES, timeout)


def _updater_write(base: str, relative: str, data: bytes) -> str:
    path = os.path.join(base, *relative.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "wb") as fh:
        fh.write(data)
    os.replace(path + ".part", path)
    return path


def updater_fetch_file(relative: str) -> str:
    """Download one file of app/updater/ into this run's folder, unless it's
    already there, and return its path."""
    _check_updater_path(relative)
    if not UPDATER_DIR:
        raise RuntimeError("the Updater isn't loaded")
    path = os.path.join(UPDATER_DIR, *relative.split("/"))
    if os.path.isfile(path):
        return path
    return _updater_write(UPDATER_DIR, relative, _updater_fetch(relative))


def _remove_updater_dir():
    if UPDATER_DIR:
        shutil.rmtree(UPDATER_DIR, ignore_errors=True)


atexit.register(_remove_updater_dir)

# Standard library functions the updater package must not replace. It runs
# inside BUA, so a replacement would change every download and command BUA
# makes, not just the updater's (a GitHub answer cache once hid a newly
# added logo for hours). Their originals are saved here, before the package
# loads, and put back after it loads and after each of its hooks runs.
PROTECTED_STDLIB = (
    (urllib.request, ("urlopen", "urlretrieve", "build_opener", "install_opener", "OpenerDirector")),
    (subprocess, ("run", "Popen", "call", "check_call", "check_output")),
    (os, ("system", "popen")),
)
_STDLIB_ORIGINALS = {(module, attr): getattr(module, attr)
                     for module, attrs in PROTECTED_STDLIB for attr in attrs
                     if hasattr(module, attr)}


def restore_stdlib(context: str):
    """Put back any protected function the updater package replaced."""
    for (module, attr), original in _STDLIB_ORIGINALS.items():
        if getattr(module, attr, None) is not original:
            setattr(module, attr, original)
            print(f"[BUA] Updater package replaced {module.__name__}.{attr} ({context}); put back")


BUA_HOOKS = {"wrap_install": [], "job_finished": [], "startup": []}


def run_hooks(event: str, *args):
    for hook in BUA_HOOKS.get(event, []):
        try:
            hook(*args)
        except Exception as exc:
            print(f"[BUA] {event} hook failed: {exc}")
        finally:
            restore_stdlib(f"{event} hook")


def run_wrap_install_hooks(name: str, cmd: str):
    """Returns (cmd, extra shell setup) after the wrap_install hooks.

    Hooks may add shell setup (the updater package's bua_register helper and
    registration file), but the install command itself is always the add-on's
    own, from the app list. The updater package would otherwise swap it for
    an old copy of the installer bundled in the package ("source <copy>"),
    so SBUA would run BUA's frozen scripts instead of SBUA's current ones.
    The package still records the installed version afterwards from its
    registration snapshot."""
    extra = ""
    for hook in BUA_HOOKS.get("wrap_install", []):
        try:
            wrapped, setup = hook(name, cmd)
            extra += setup or ""
            if wrapped != cmd:
                print(f"[BUA] Kept {name}'s own installer; a hook wanted: {wrapped[:120]}")
        except Exception as exc:
            print(f"[BUA] wrap_install hook failed: {exc}")
        finally:
            restore_stdlib("wrap_install hook")
    return cmd, extra


# What the installed updater package (updater-v1 to v4) left on boxes.
# Nothing uses it once the Updater runs from main.
OLD_UPDATER_LEFTOVERS = (
    "/userdata/system/add-ons/bua/updater",
    "/userdata/system/add-ons/bua/updater.previous",
    "/userdata/system/add-ons/bua/.updater-cache/github-api",
    "/userdata/system/add-ons/bua/.updater-cache/update-catalog.json",
    # The hashes of the previous Switch pack, which the Updater checked
    "/userdata/system/add-ons/bua/.updater-cache/switch-component-assets.json",
    "/userdata/system/add-ons/bua/.bua-updater-failed",
)


def _remove_old_updater_package():
    # add-ons/bua is BUA's: while BUA is installed, its own cleanup removes
    # these, and SBUA leaves BUA's files alone
    if os.path.exists("/userdata/roms/ports/bua.sh"):
        return
    for path in OLD_UPDATER_LEFTOVERS:
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            elif os.path.lexists(path):
                os.remove(path)
            else:
                continue
            print(f"[BUA] Removed the old updater package's {path}")
        except OSError as exc:
            print(f"[BUA] Could not remove {path}: {exc}")


def load_updater_package() -> bool:
    """Download the Updater from main (app/updater/files.json) and load it.
    If that fails, everything it changed is put back and UPDATER_LOAD_ERROR
    says why; the Updater menu then tries again. Standard library functions
    it replaces (PROTECTED_STDLIB) are put back either way."""
    global UPDATER_DIR, UPDATER_LOADED, UPDATER_LOAD_ERROR
    if UPDATER_LOADED:
        return True
    import tempfile
    saved = dict(globals())
    saved_hooks = {k: list(v) for k, v in BUA_HOOKS.items()}
    work = tempfile.mkdtemp(prefix="bua-updater-")
    try:
        listing = json.loads(_updater_fetch("files.json").decode("utf-8"))
        files = listing.get("files") if isinstance(listing, dict) else None
        if not isinstance(files, list) or "bua_updater_overlay.py" not in files:
            raise ValueError("app/updater/files.json lists no updater")
        # Downloaded side by side: one after another they took 7-10 s,
        # and BUA's start waited for them. The Updater itself is still
        # loaded here, before BUA starts, so its hooks are in place for
        # every install.
        from concurrent.futures import ThreadPoolExecutor
        names = [str(relative) for relative in files]
        with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
            for relative, data in zip(names, pool.map(_updater_fetch, names)):
                _updater_write(work, relative, data)
        with open(os.path.join(work, "bua_updater_overlay.py"), encoding="utf-8") as fh:
            code = compile(fh.read(), f"{UPDATER_BASE_URL}/bua_updater_overlay.py", "exec")
        UPDATER_DIR = work
        exec(code, globals())
    except Exception as exc:
        print(f"[BUA] Updater not loaded: {exc}")
        globals().clear()
        globals().update(saved)
        BUA_HOOKS.clear()
        BUA_HOOKS.update(saved_hooks)
        restore_stdlib("failed load")
        shutil.rmtree(work, ignore_errors=True)
        UPDATER_DIR = ""
        UPDATER_LOAD_ERROR = str(exc) or exc.__class__.__name__
        return False
    UPDATER_LOADED = True
    UPDATER_LOAD_ERROR = ""
    _remove_old_updater_package()
    restore_stdlib("load")
    run_hooks("startup")
    return True


if __name__ == "__main__":
    try:
        # Run live update block before anything else
        live_update_block()
        load_updater_package()

        play_splash_and_load()
        main()
    except KeyboardInterrupt:
        pass
    finally:
        # Check if killall emulationstation was deferred during installation
        # If so, run it now instead of just refreshing
        try:
            import subprocess
            import os

            if os.path.exists("/tmp/bua_killall_es_deferred"):
                print("[BUA] Running deferred killall for EmulationStation...")
                subprocess.run(["killall", "-9", "emulationstation"],
                             check=False, timeout=10, capture_output=True)
                # Clean up the flag file
                try:
                    os.remove("/tmp/bua_killall_es_deferred")
                except:
                    pass
            else:
                # Just refresh EmulationStation gamelist
                print("[BUA] Refreshing EmulationStation gamelists...")
                subprocess.run(["curl", "http://127.0.0.1:1234/reloadgames"],
                             check=False, timeout=10, capture_output=True)
        except Exception as e:
            print(f"[BUA] Could not refresh ES: {e}")


