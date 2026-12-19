# SBUA Updater

The Updater screen of SBUA. It offers an update when an installed add-on's
SBUA script (or a file it uses) changed, or when what it downloads has a
new release.

## How it works

- **`sources.json`**: where each add-on in `app/apps_x86.json` downloads
  its program from. One list per add-on:

  | Source | Follows |
  |---|---|
  | `github OWNER/REPO` | the latest release |
  | `github OWNER/REPO@newest` | the newest release, pre-releases included |
  | `github OWNER/REPO@TAG` | that tag's release (rolling tags like `nightly`) |
  | `github OWNER/REPO@TAG/FILE` | one file (a glob) of that release |
  | `branch OWNER/REPO@BRANCH` | the branch's latest commit |
  | `forgejo HOST/OWNER/REPO` | the latest release on Codeberg or another Forgejo/Gitea host |
  | `flatpak APP.ID` | Flathub; checked on the box with `flatpak remote-ls --updates` |
  | `url URL` | a file: its content when small, else its ETag or Last-Modified |
  | `none` | nothing upstream: only script changes count |

  A new add-on needs an entry here; pull request checks fail without one.

- **`app/updates.json`**: written by `.github/updater/build_updates.py`
  (workflow `updater.yml`, on every push to main and hourly). For each
  add-on: a fingerprint of its script and the repo files it uses (its whole
  folder when it has one to itself), an id for each source, when each
  appeared ("since"), and whether running its installer again may reset
  its settings.

- **On the box**: when an install or update succeeds, the add-on's
  fingerprint and source ids are saved in
  `/userdata/system/add-ons/sbua_updater.json` (BUA's `bua_packages.json`
  stays BUA's). Opening the Updater
  downloads `updates.json` and compares: anything different is offered as
  an update, unless the add-on was installed after it appeared (the
  install already had it). Add-ons installed before this Updater have
  nothing saved; the same rule decides for them, and what they have is
  saved from then on.

- **Updating** runs the add-on's installer again, or `flatpak update` when
  only its Flatpak changed. Reinstalls that may reset settings aren't ticked
  by default and ask first.

## Files

- `bua_updater_overlay.py`: the Updater screen, the check, the install hook.
  SBUA downloads it (and what `files.json` lists) from main each start and
  runs it in its own namespace.
- `sources.json`: see above.
- `translation/`: the Updater's strings in all 8 languages.

## Tests

```
python .github/updater/build_updates.py --check
sudo .github/updater/tests/run_tests.sh   # Linux, not on a Batocera box
```
