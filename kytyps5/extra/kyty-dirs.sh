#!/bin/bash
# Kyty keeps its saves, trophies and games' download data in folders beside
# itself (_SaveData, _Trophies, _DownloadData: relative to the folder it runs
# from, the add-on's). As Batocera's emulators keep theirs, they go in
# /userdata/saves/ps5/kyty: each folder is a link there, and what Kyty saved
# beside itself so far is moved there first (a file already there wins).
# kyty.sh and kyty-launcher.sh run this before Kyty starts.

install_dir="/userdata/system/add-ons/kytyps5"
saves_dir="/userdata/saves/ps5/kyty"

for name in _SaveData _Trophies _DownloadData; do
    own="$install_dir/$name"
    mkdir -p "$saves_dir/$name" || continue
    if [ -d "$own" ] && [ ! -L "$own" ]; then
        cp -an "$own"/. "$saves_dir/$name"/ && rm -rf "$own"
    fi
    # Still a folder if its files couldn't be copied: left as it is
    [ -e "$own" ] || ln -sfn "$saves_dir/$name" "$own"
done
