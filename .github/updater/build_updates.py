#!/usr/bin/env python3
"""Write app/updates.json: what the Updater compares installs against.

For every add-on in app/apps_x86.json it records:

  script         a fingerprint of the add-on's SBUA installer and the repo
                 files it uses: the whole add-on folder when no other
                 add-on installs from it, else the installer alone, plus
                 any repo file it links to (uninstallers left out)
  script_since   when this run first saw that fingerprint
  keeps_settings False when running the installer again may delete the
                 add-on's settings (reinstall_safety.py)
  sources        for each upstream source in app/updater/sources.json,
                 an "id" that changes whenever the source has something
                 new, a "label" to show (a tag) and "since", when this
                 file first had that id
  flatpaks       Flatpak app ids, which boxes check themselves
  folder         the add-on's own folder in the repo, which is also its
                 folder in /userdata/system/add-ons: boxes count the add-on
                 as installed when that folder has files

A box records "script" and every source "id" when an add-on installs, and
offers an update when any of them differs on a later scan, unless the add-on
was installed after "since" (then the install already had it: it ran in the
minutes before this file caught up, or before the box recorded anything).
"since" only moves when an id does, so a run that finds nothing new
changes nothing.

When a lookup fails, the source's entry from the last run is kept, so one
network hiccup doesn't make every box see a change. A GitHub release that
is missing or has no files (BUA replaces releases by deleting them and
uploading again under the same tag) is treated the same way.

Usage: build_updates.py [--check] [--offline]
  --check    only check app/updater/sources.json against the app list
  --offline  no lookups: sources keep last run's entries (tests)
Lookups use GITHUB_TOKEN (or GH_TOKEN) when it is set.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("BUA_REPO") or os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import reinstall_safety  # noqa: E402

APP_LIST = "app/apps_x86.json"
SOURCES = "app/updater/sources.json"
OUTPUT = os.environ.get("BUA_UPDATES_OUT") or "app/updates.json"
SCHEMA = 2
URL_HASH_LIMIT = 8 * 1024 * 1024
# Installers are fetched with curl, and some sites (npsget, iso2zar) send
# curl the script but anything else a web page that changes on every visit.
USER_AGENT = "curl/8.5.0"

# A file of this repo, as installers and the app list link to it
REPO_FILE = re.compile(
    r"KevoBato/sbua/(?:raw/)?(?:refs/heads/)?main/([A-Za-z0-9_.+/-]+?\.[A-Za-z0-9]+)(?=[\s\"'|;)>]|$)")
SOURCE = re.compile(
    r"^(?:none"
    r"|github [\w.-]+/[\w.-]+(?:@[^\s/]+(?:/\S+)?)?"
    r"|branch [\w.-]+/[\w.-]+@\S+"
    r"|forgejo [\w.-]+/[\w.-]+/[\w.-]+(?:@[^\s/]+)?"
    r"|flatpak [\w.-]+"
    r"|url https?://\S+)$")


def read(path: str) -> str:
    with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as fh:
        return fh.read()


def load_json(path: str):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------- checks

def check_sources(apps: list, sources: dict) -> list:
    """Problems with sources.json: add-ons missing, unknown, or a source
    line that isn't one of the known types."""
    names = {a["name"] for a in apps}
    problems = [f"{n}: no entry in {SOURCES}" for n in sorted(names - set(sources))]
    problems += [f"{n}: in {SOURCES} but not in {APP_LIST}" for n in sorted(set(sources) - names)]
    for name, lines in sources.items():
        if not isinstance(lines, list) or not lines:
            problems.append(f"{name}: needs a list of sources (or [\"none\"])")
            continue
        for line in lines:
            if not isinstance(line, str) or not SOURCE.match(line):
                problems.append(f"{name}: unknown source {line!r}")
    return problems


# ---------------------------------------------------------------- scripts

def installer_paths(entry: dict) -> list:
    return [p for p in REPO_FILE.findall(entry.get("install", "")) if p.endswith(".sh")]


def _skip(path: str) -> bool:
    return (path.endswith("_uninstall.sh") or "/__pycache__/" in path
            or (path.startswith("app/") and path.endswith(".json"))
            or not os.path.isfile(os.path.join(ROOT, path)))


def tracked_files(folder: str) -> list:
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--", folder],
                         capture_output=True, text=True, check=True).stdout
    return [p for p in out.split("\0") if p]


def script_files(installer: str, own_folder: bool) -> list:
    """The repo files an installer uses: its folder when the add-on has it
    to itself, the installer, and repo files it links to (followed into
    the scripts they are)."""
    files, todo = set(), [installer]
    if own_folder:
        # Files in git only: a local __pycache__ or editor file is no change
        folder = installer.split("/", 1)[0]
        for rel in tracked_files(folder):
            if not _skip(rel):
                files.add(rel)
                if rel.endswith(".sh"):
                    todo.append(rel)
    seen = set()
    while todo:
        path = todo.pop()
        if path in seen or _skip(path):
            continue
        seen.add(path)
        files.add(path)
        if path.endswith((".sh", ".py")):
            todo += REPO_FILE.findall(read(path))
    return sorted(files)


def fingerprint(files: list) -> str:
    digest = hashlib.sha256()
    for path in files:
        with open(os.path.join(ROOT, path), "rb") as fh:
            data = fh.read().replace(b"\r\n", b"\n")
        digest.update(path.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()[:16]


def last_change(files: list) -> str:
    """When main last changed these files (for a first run only: after that
    "since" is when a run first saw a fingerprint). First-parent, so a
    merged pull request counts from its merge, not its older commits."""
    try:
        out = subprocess.run(["git", "-C", ROOT, "log", "-1", "--first-parent", "--format=%cI", "--", *files],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        return utc(out)
    except Exception:
        return ""


def utc(stamp: str) -> str:
    """An ISO time as YYYY-MM-DDTHH:MM:SSZ, "" when it isn't one."""
    from datetime import datetime, timezone
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def keeps_settings(installer: str) -> bool:
    try:
        result = reinstall_safety.analyze(read(installer))
    except Exception:
        return False
    return result.get("verdict") == "keeps_settings"


# ---------------------------------------------------------------- lookups

def http(url: str, method: str = "GET", headers: dict | None = None, limit: int | None = None):
    """(status, headers, body) of a request; body None for HEAD."""
    req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = None if method == "HEAD" else resp.read(limit + 1 if limit else -1)
        return resp.status, resp.headers, body


def github(path: str):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return json.loads(http("https://api.github.com/" + path, headers=headers)[2])


def short_hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def lookup_github(spec: str) -> dict | None:
    """spec: OWNER/REPO, OWNER/REPO@newest, OWNER/REPO@TAG or
    OWNER/REPO@TAG/FILE-GLOB. None when there is no release (or no file)."""
    repo, _, rest = spec.partition("@")
    tag, _, pattern = rest.partition("/")
    base = f"repos/{repo}"
    try:
        if tag and tag != "newest":
            release = github(f"{base}/releases/tags/{urllib.parse.quote(tag)}")
        elif tag == "newest":
            releases = github(f"{base}/releases?per_page=1")
            release = releases[0] if releases else None
        else:
            try:
                release = github(f"{base}/releases/latest")
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise
                releases = github(f"{base}/releases?per_page=1")  # only pre-releases
                release = releases[0] if releases else None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    if not release:
        return None
    assets = [a for a in release.get("assets") or []
              if not pattern or fnmatch.fnmatch(a.get("name", ""), pattern)]
    if pattern and not assets:
        return None  # emptied mid-replacement, or the file is gone
    files = sorted((a.get("name"), a.get("id"), a.get("size"), a.get("updated_at")) for a in assets)
    date = max((a.get("updated_at") or "" for a in assets), default="") or release.get("published_at") or ""
    # One file of a release that holds many (BUA's AppImages): its date
    label = date[:10] if pattern else release.get("tag_name") or ""
    return {"id": short_hash([release.get("id"), release.get("tag_name"), files]), "label": label, "date": date}


def lookup_branch(spec: str) -> dict | None:
    repo, _, branch = spec.partition("@")
    commit = github(f"repos/{repo}/commits/{urllib.parse.quote(branch)}")
    sha = commit.get("sha") or ""
    if not sha:
        return None
    date = ((commit.get("commit") or {}).get("committer") or {}).get("date") or ""
    return {"id": sha[:16], "label": sha[:7], "date": date}


def lookup_forgejo(spec: str) -> dict | None:
    """spec: HOST/OWNER/REPO, or HOST/OWNER/REPO@TAG for that tag's release."""
    host, _, repo = spec.partition("/")
    repo, _, tag = repo.partition("@")
    which = f"tags/{urllib.parse.quote(tag)}" if tag else "latest"
    release = json.loads(http(f"https://{host}/api/v1/repos/{repo}/releases/{which}",
                              headers={"Accept": "application/json"})[2])
    if not release.get("tag_name"):
        return None
    files = sorted((a.get("name"), a.get("id"), a.get("size")) for a in release.get("assets") or [])
    return {"id": short_hash([release.get("id"), release.get("tag_name"), files]),
            "label": release.get("tag_name"), "date": release.get("published_at") or ""}


def lookup_url(url: str) -> dict | None:
    """Small files by their content; big ones by their headers."""
    import email.utils
    try:
        _status, headers, _ = http(url, "HEAD")
    except urllib.error.HTTPError as exc:
        if exc.code not in (403, 405):
            raise
        headers = {}
    length = headers.get("Content-Length")
    modified = headers.get("Last-Modified") or ""
    date = ""
    if modified:
        try:
            date = email.utils.parsedate_to_datetime(modified).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            pass
    if not length or int(length) <= URL_HASH_LIMIT:
        body = http(url, limit=URL_HASH_LIMIT)[2]
        if len(body) <= URL_HASH_LIMIT:
            return {"id": hashlib.sha256(body).hexdigest()[:16], "label": "", "date": date}
    marker = headers.get("ETag") or modified or length
    if not marker:
        return None
    return {"id": short_hash([marker, length]), "label": "", "date": date}


LOOKUPS = {"github": lookup_github, "branch": lookup_branch, "forgejo": lookup_forgejo, "url": lookup_url}


# ---------------------------------------------------------------- main

def main() -> int:
    args = sys.argv[1:]
    apps = load_json(APP_LIST)["apps"]
    sources = load_json(SOURCES)["apps"]
    problems = check_sources(apps, sources)
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        print(f"Fix {SOURCES}: every add-on needs its sources, or [\"none\"].", file=sys.stderr)
        return 1
    if "--check" in args:
        print(f"{SOURCES} covers all {len(apps)} add-ons")
        return 0
    offline = "--offline" in args

    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    previous, previous_apps = {}, {}
    out_path = os.path.join(ROOT, OUTPUT)
    if os.path.isfile(out_path):
        with open(out_path, encoding="utf-8") as fh:
            previous_apps = json.load(fh).get("apps") or {}
        for entry in previous_apps.values():
            previous.update(entry.get("sources") or {})

    # Which folders hold more than one add-on's installer
    folder_count = {}
    for entry in apps:
        for path in installer_paths(entry):
            folder = path.split("/", 1)[0]
            folder_count[folder] = folder_count.get(folder, 0) + 1

    found, failed = {}, []
    wanted = sorted({s for lines in sources.values() for s in lines
                     if s.split(" ", 1)[0] in LOOKUPS})
    for spec in wanted:
        if offline:
            if spec in previous:
                found[spec] = previous[spec]
            continue
        kind, value = spec.split(" ", 1)
        try:
            info = LOOKUPS[kind](value)
        except Exception as exc:
            info, error = None, exc
            failed.append(spec)
        else:
            error = None
        if info is not None:
            # "since": kept while the id stays; else now (or, the first time
            # a source is seen, its own date)
            old = previous.get(spec)
            if old and old.get("id") == info["id"]:
                since = old.get("since") or now
            else:
                since = now if old else (utc(info.get("date", "")) or now)
            info = {"id": info["id"], "label": info["label"], "since": since}
        if info is None:
            why = f"lookup failed ({error})" if error else "nothing found (mid-replacement?)"
            if spec in previous:
                print(f"::warning::{spec}: {why}; keeping last run's entry")
                found[spec] = previous[spec]
            else:
                print(f"::warning::{spec}: {why}")
            continue
        found[spec] = info

    if wanted and not offline and len(failed) == len(wanted):
        print("Every lookup failed; leaving the file as it is", file=sys.stderr)
        return 1

    result = {}
    for entry in apps:
        name = entry["name"]
        lines = sources[name]
        record = {"keeps_settings": True}
        installers = installer_paths(entry)
        if installers:
            own = [p.split("/", 1)[0] for p in installers if folder_count[p.split("/", 1)[0]] == 1]
            if own:
                record["folder"] = own[0]
            files = sorted({f for path in installers
                            for f in script_files(path, folder_count[path.split("/", 1)[0]] == 1)})
            if files:
                record["script"] = fingerprint(files)
                old = previous_apps.get(name) or {}
                if old.get("script") == record["script"]:
                    record["script_since"] = old.get("script_since") or now
                else:
                    record["script_since"] = now if old.get("script") else (last_change(files) or now)
                record["keeps_settings"] = all(keeps_settings(p) for p in installers if not _skip(p))
        record["sources"] = {s: found[s] for s in lines if s in found}
        flatpaks = [s.split(" ", 1)[1] for s in lines if s.startswith("flatpak ")]
        if flatpaks:
            record["flatpaks"] = flatpaks
        result[name] = record

    data = {"schema": SCHEMA, "apps": result}
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"Wrote {OUTPUT}: {len(result)} add-ons, {len(found)}/{len(wanted)} sources, {len(failed)} lookups failed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
