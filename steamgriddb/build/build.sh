#!/bin/bash
# Runs inside the container. /src = ES source, /sysroot = the box libraries, /out = build dir.
set -e
cmake -S /src -B /out -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS="-D_LARGEFILE_SOURCE -D_LARGEFILE64_SOURCE -D_FILE_OFFSET_BITS=64 -O2 -g0 -DX86_64 -include /extra/sdl_extra.h -include /src/es-app/src/SbuaKeys.h" \
  -DCMAKE_EXE_LINKER_FLAGS="-L/sysroot/usr/lib -L/sysroot/lib -Wl,-rpath-link,/sysroot/usr/lib:/sysroot/lib -Wl,--allow-shlib-undefined" \
  -DBATOCERA=ON -DGL=ON -DDISABLE_KODI=OFF -DENABLE_PULSE=ON -DENABLE_TTS=ON -DENABLE_FILEMANAGER=ON
# Link against the box own libraries: the link commands name distro library files; use the box copies.
python3 - <<"PY"
import glob, os, re
box = {}
for p in glob.glob("/sysroot/**/lib*.so*", recursive=True):
    stem = re.sub(r"\.so.*$", "", os.path.basename(p))
    if stem in ("libc", "libm", "libstdc++", "libgcc_s", "libatomic", "libpthread", "libdl", "librt"):
        continue
    box.setdefault(stem, os.path.realpath(p)); box.setdefault(re.sub(r"-[0-9]+\.[0-9]+$", "", stem), os.path.realpath(p))
for link in glob.glob("/out/**/link.txt", recursive=True):
    text = open(link).read()
    def sub(m):
        stem = re.sub(r"\.so.*$", "", os.path.basename(m.group(0)))
        return box.get(stem, m.group(0))
    new = re.sub(r"/usr/lib/x86_64-linux-gnu/lib[^\s]*\.so[0-9.]*", sub, text)
    if new != text:
        open(link, "w").write(new)
        print("box libraries in", link)
PY
cmake --build /out -j$(nproc)
strip --strip-debug /src/emulationstation
chown -R $HOST_UID /out /src
