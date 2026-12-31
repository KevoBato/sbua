#!/usr/bin/env python3
"""Boot to Other OS add-on: find the other OS on this machine and restart into it once.

  bootos.py detect      find the other OS's boot entry and its name; saved to detected.json
  bootos.py labels      the menu text for ES (BOOT TO <NAME>), from detected.json (detects first
                        when there is none)
  bootos.py boot        set the firmware's BootNext to that entry (the next start only), then
                        reboot through batocera-es-swissknife, which stops ES cleanly first
  bootos.py boot --dry-run   say what boot would do; changes nothing
  bootos.py list        the boot entries this script sees, with the name it gives each

The entry: the one named in DIR/target (its number, e.g. 000B, or a pattern for its name or path,
case ignored), if that file exists. Otherwise the first entry, in the firmware's boot order, that
starts a boot loader file on a disk partition and isn't Batocera's. Entries that are only a name,
with no partition (firmware often keeps stale ones), are never picked.

The name: from the boot loader's folder on the EFI partition (EFI/Microsoft: Windows,
EFI/steamos: SteamOS, EFI/fedora: Fedora...). For a Linux, the os-release of its system partition
gives the exact name when one matches (Bazzite installs to EFI/fedora; its os-release says
Bazzite). Then the entry's own name, unless it is a generic one like "UEFI OS". DIR/name, if it
exists, overrides it. Partitions are mounted read-only, for the look only.
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DIR = Path("/userdata/system/add-ons/bootos")
DETECTED = DIR / "detected.json"
LABELS_FILE = Path("/userdata/system/add-ons/esmenulabels/labels.d/bootos.json")
LOG = Path("/userdata/system/logs/bootos.log")

# Folder under EFI/ -> OS name.
VENDORS = {
    "microsoft": "Windows", "steamos": "SteamOS", "fedora": "Fedora", "ubuntu": "Ubuntu",
    "debian": "Debian", "opensuse": "openSUSE", "opensuse-secureboot": "openSUSE",
    "pop": "Pop!_OS", "pop_os": "Pop!_OS", "manjaro": "Manjaro", "arch": "Arch Linux",
    "archlinux": "Arch Linux", "cachyos": "CachyOS", "nobara": "Nobara", "bazzite": "Bazzite",
    "endeavouros": "EndeavourOS", "linuxmint": "Linux Mint", "mint": "Linux Mint",
    "chimeraos": "ChimeraOS", "holoiso": "HoloISO", "garuda": "Garuda Linux", "nixos": "NixOS",
    "gentoo": "Gentoo", "centos": "CentOS", "rocky": "Rocky Linux", "almalinux": "AlmaLinux",
    "kubuntu": "Kubuntu", "zorin": "Zorin OS", "elementary": "elementary OS", "neon": "KDE neon",
    "void": "Void Linux", "solus": "Solus", "kali": "Kali Linux", "mx": "MX Linux",
}
# Folders that say "a Linux" without saying which: os-release decides.
GENERIC_LINUX = {"systemd", "linux", "grub", "refind", "limine", "boot"}
# Folders on an EFI partition that are not an OS (firmware tools, shim leftovers...).
NOT_AN_OS = {"boot", "tools", "dell", "hp", "lenovo", "asus", "msi", "acer", "oem", "memtest86"}
GENERIC_ENTRY = re.compile(r"^(uefi os|uefi|linux boot manager|boot manager|hard drive|.*\bhdd?\b.*|.*ssd.*|.*nvme.*)$", re.I)
OS_RELEASE = ("etc/os-release", "usr/lib/os-release", "@/etc/os-release", "@/usr/lib/os-release",
              "root/etc/os-release", "root/usr/lib/os-release",
              "ostree/deploy/*/deploy/*/usr/lib/os-release",
              "root/ostree/deploy/*/deploy/*/usr/lib/os-release",
              "@/ostree/deploy/*/deploy/*/usr/lib/os-release")


def log(message):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + message
    print(message, flush=True)
    try:
        with open(LOG, "a") as stream:
            stream.write(line + "\n")
    except OSError:
        pass


def run(*args):
    return subprocess.run(args, capture_output=True, text=True).stdout


def entries():
    """The firmware's entries: number, active, name, partition (PARTUUID) and loader path."""
    found, order = [], []
    for line in run("efibootmgr").splitlines():
        if line.startswith("BootOrder:"):
            order = [n.strip().upper() for n in line.split(":", 1)[1].split(",") if n.strip()]
        m = re.match(r"Boot([0-9A-Fa-f]{4})(\*?)\s+([^\t]*)\t?(.*)", line)
        if not m:
            continue
        num, active, name, path = m.group(1).upper(), bool(m.group(2)), m.group(3).strip(), m.group(4)
        part = re.search(r"HD\([0-9]+,GPT,([0-9a-fA-F-]{36}),[^)]*\)", path)
        loader = re.search(r"/(\\[^\t\s]*?\.efi)", path, re.I)
        found.append({"num": num, "active": active, "name": name,
                      "partuuid": part.group(1).lower() if part else None,
                      "loader": loader.group(1).replace("\\", "/") if loader else None})
    rank = {n: i for i, n in enumerate(order)}
    return sorted(found, key=lambda e: rank.get(e["num"], len(rank) + int(e["num"], 16)))


def device(partuuid):
    path = "/dev/disk/by-partuuid/" + partuuid
    return os.path.realpath(path) if os.path.exists(path) else None


def mount_targets():
    """Partition -> where it is mounted already (Batocera mounts other disks under /media)."""
    targets = {}
    for line in run("findmnt", "-rno", "SOURCE,TARGET").splitlines():
        source, _, target = line.partition(" ")
        # A bind mount of a folder shows as /dev/sdb2[/folder]: not the partition's root.
        if source.startswith("/dev/") and "[" not in source:
            targets.setdefault(os.path.realpath(source), target.encode().decode("unicode_escape"))
    return targets


def batocera_disk_partitions():
    """Batocera's own boot and data partitions."""
    own = set()
    for target in ("/boot", "/userdata"):
        source = run("findmnt", "-no", "SOURCE", target).strip().split("[")[0]
        if source:
            own.add(os.path.realpath(source))
    return own


class ReadOnly:
    """A partition's files, for the look: where it is mounted already, or mounted read-only in a
    temporary folder for the time of the look."""

    def __init__(self, dev, fstype=None):
        self.dev, self.fstype, self.path, self.own = dev, fstype, None, False

    def __enter__(self):
        existing = mount_targets().get(os.path.realpath(self.dev))
        if existing:
            self.path = Path(existing)
            return self.path
        folder = tempfile.mkdtemp(prefix="bootos.")
        # ext4 with noload: a journal left over by the other OS is not replayed.
        options = "ro,noload" if self.fstype in ("ext3", "ext4") else "ro"
        if subprocess.run(["mount", "-o", options, self.dev, folder], capture_output=True).returncode == 0:
            self.path, self.own = Path(folder), True
        else:
            os.rmdir(folder)
        return self.path

    def __exit__(self, *_):
        if self.own:
            subprocess.run(["umount", str(self.path)], capture_output=True)
            os.rmdir(self.path)


def find_ci(root, relative):
    """A path on a FAT partition, whatever the case of its letters."""
    current = root
    for part in [p for p in relative.split("/") if p]:
        try:
            match = next((c for c in current.iterdir() if c.name.lower() == part.lower()), None)
        except OSError:
            return None
        if match is None:
            return None
        current = match
    return current


def efi_folders(root):
    efi = find_ci(root, "EFI")
    try:
        return [c.name for c in efi.iterdir() if c.is_dir()] if efi else []
    except OSError:
        return []


def vendor_of(entry, root):
    """The OS folder under EFI/ for the entry's loader: its own folder, or for the fallback loader
    (EFI/BOOT/BOOTX64.EFI) the one OS folder on that partition."""
    parts = [p for p in entry["loader"].split("/") if p]
    folder = parts[1].lower() if len(parts) > 2 and parts[0].lower() == "efi" else "boot"
    if folder != "boot":
        return folder
    others = [f.lower() for f in efi_folders(root) if f.lower() not in NOT_AN_OS and f.lower() != "batocera"]
    known = [f for f in others if f in VENDORS]
    if len(known) == 1:
        return known[0]
    return others[0] if len(others) == 1 else "boot"


def os_releases():
    """ID, ID_LIKE and NAME of every Linux system on the disks, other than Batocera."""
    found = []
    skip = batocera_disk_partitions()
    out = run("lsblk", "-rnpo", "NAME,FSTYPE,TYPE")
    for line in out.splitlines():
        fields = line.split(" ")
        if len(fields) < 3 or fields[2] != "part" or fields[1] not in ("ext4", "ext3", "btrfs", "xfs", "f2fs"):
            continue
        dev = os.path.realpath(fields[0])
        if dev in skip or fields[0].startswith("/dev/loop"):
            continue
        with ReadOnly(dev, fields[1]) as root:
            if not root:
                continue
            for pattern in OS_RELEASE:
                for path in sorted(glob.glob(str(root / pattern))):
                    info = read_os_release(path)
                    if info.get("NAME") and info.get("ID") != "batocera":
                        found.append(info)
                        break
                else:
                    continue
                break
    return found


def read_os_release(path):
    info = {}
    try:
        for line in Path(path).read_text(errors="replace").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                info[key.strip()] = value.strip().strip('"\'')
    except OSError:
        pass
    return info


def clean_name(name):
    # "Fedora Linux" -> "Fedora"; "Ubuntu 24.04 LTS" keeps only the name part os-release gives.
    return re.sub(r"\s+(Linux|GNU/Linux)$", "", name).strip() or name


def name_of(entry, vendor, releases):
    if vendor == "microsoft":
        return "Windows"
    if vendor == "steamos":
        return "SteamOS"
    # A Linux: the os-release that is this vendor or like it (Bazzite: ID=bazzite, ID_LIKE=fedora).
    if vendor not in ("microsoft",):
        matches = [r for r in releases
                   if vendor in [r.get("ID", "").lower()] + r.get("ID_LIKE", "").lower().split()]
        # A folder that names no OS: the one Linux on the disks, if there is just one (A/B copies
        # of the same system count once).
        if not matches and vendor in GENERIC_LINUX and len({clean_name(r["NAME"]) for r in releases}) == 1:
            matches = releases
        names = {clean_name(r["NAME"]) for r in matches}
        if len(names) == 1:
            return names.pop()
    if vendor in VENDORS:
        return VENDORS[vendor]
    if entry["name"] and not GENERIC_ENTRY.match(entry["name"]) and "batocera" not in entry["name"].lower():
        return re.sub(r"\s*boot manager$", "", entry["name"], flags=re.I).strip() or entry["name"]
    return "Other OS"


def candidates():
    """Entries that start a loader file on a partition that isn't Batocera's, in boot order,
    each with the OS folder it belongs to."""
    own = batocera_disk_partitions()
    result = []
    for entry in entries():
        if not entry["partuuid"] or not entry["loader"] or "batocera" in entry["name"].lower():
            continue
        dev = device(entry["partuuid"])
        if not dev or dev in own:
            continue
        with ReadOnly(dev, "vfat") as root:
            if not root or not find_ci(root, entry["loader"]):
                continue
            if "/batocera/" in entry["loader"].lower():
                continue
            entry["vendor"] = vendor_of(entry, root)
        if entry["vendor"] == "batocera":
            continue
        result.append(entry)
    return result


def pick(found):
    target = ""
    try:
        target = (DIR / "target").read_text().strip()
    except OSError:
        pass
    if not target:
        return found[0] if found else None
    m = re.fullmatch(r"(?:Boot)?([0-9A-Fa-f]{4})", target)
    for entry in (found if not m else entries()):
        if m and entry["num"] == m.group(1).upper():
            return entry
        if not m and re.search(target, "%s %s" % (entry["name"], entry["loader"]), re.I):
            return entry
    return None


def detect(quiet=False):
    found = candidates()
    entry = pick(found)
    if entry is None:
        DETECTED.unlink(missing_ok=True)
        log("No other OS found among the boot entries")
        return None
    needs_release = entry.get("vendor", "boot") not in ("microsoft", "steamos")
    releases = os_releases() if needs_release else []
    name = name_of(entry, entry.get("vendor", "boot"), releases)
    try:
        name = (DIR / "name").read_text().strip() or name
    except OSError:
        pass
    result = {"name": name, "num": entry["num"], "entry_name": entry["name"],
              "partuuid": entry["partuuid"], "loader": entry["loader"]}
    DETECTED.write_text(json.dumps(result, indent=1) + "\n")
    if not quiet:
        log("Other OS: %s (boot entry %s, %s, %s)" % (name, entry["num"], entry["name"], entry["loader"]))
    return result


def saved():
    try:
        return json.loads(DETECTED.read_text())
    except (OSError, ValueError):
        return None


def labels():
    info = saved() or detect()
    LABELS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if info is None:
        # Nothing to boot: ES's Suspend entry stays as it is.
        LABELS_FILE.unlink(missing_ok=True)
        return
    name = info["name"].upper()
    LABELS_FILE.write_text(json.dumps({"labels": {
        "SUSPEND SYSTEM": "BOOT TO " + name,
        "REALLY SUSPEND ?": "REALLY BOOT TO %s?" % name,
    }}, indent=1) + "\n")


def notify(message):
    subprocess.run(["curl", "-s", "--max-time", "3", "-o", "/dev/null", "-d", message,
                    "http://localhost:1234/notify"], capture_output=True)


def boot(dry_run=False):
    info = saved() or detect()
    if info is None:
        notify("Boot to Other OS: no other OS found")
        return 1
    # The entry's number can change (an OS update may write its entry again): find it by its
    # partition and loader, detecting again if it is gone.
    current = [e for e in entries() if e["partuuid"] == info["partuuid"]
               and (e["loader"] or "").lower() == info["loader"].lower()]
    if not current:
        info = detect()
        current = [e for e in entries() if info and e["num"] == info["num"]]
    if not current:
        log("The boot entry of %s is gone" % (info["name"] if info else "the other OS"))
        notify("Boot to Other OS: its boot entry is gone")
        return 1
    num = current[0]["num"]
    if dry_run:
        log("Dry run: would set BootNext to %s (%s) and reboot into %s" % (num, current[0]["name"], info["name"]))
        return 0
    if subprocess.run(["efibootmgr", "-q", "-n", num]).returncode != 0:
        log("Could not set BootNext to %s" % num)
        notify("Boot to %s: the firmware refused the boot entry" % info["name"])
        return 1
    log("BootNext set to %s (%s); rebooting into %s" % (num, current[0]["name"], info["name"]))
    subprocess.run(["batocera-es-swissknife", "--reboot"])
    return 0


def list_entries():
    found = candidates()
    releases = os_releases() if any(e["vendor"] not in ("microsoft", "steamos") for e in found) else []
    for entry in entries():
        match = next((c for c in found if c["num"] == entry["num"]), None)
        what = name_of(match, match["vendor"], releases) if match else "-"
        print("%s%s  %-24s %-14s %s" % (entry["num"], "*" if entry["active"] else " ", entry["name"][:24],
                                        what, entry["loader"] or "(no partition)"))


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if not os.path.isdir("/sys/firmware/efi") and action in ("detect", "labels", "boot", "list"):
        log("Not started in UEFI mode: no boot entries to pick")
        sys.exit(1)
    if action == "detect":
        sys.exit(0 if detect() else 1)
    elif action == "labels":
        labels()
    elif action == "boot":
        sys.exit(boot("--dry-run" in sys.argv))
    elif action == "list":
        list_entries()
    else:
        sys.exit(__doc__)
