#!/bin/bash
# Builds fluxer-portal.tar.gz, the screen-sharing portal Fluxer needs on
# Batocera 44 (Wayland). Not run on devices: a maintainer runs it on any
# Linux machine with Docker, then uploads the result to the BUA repo's
# "AppImages" release, where fluxer.sh downloads it from.
#
# On Wayland an app can only capture the screen through xdg-desktop-portal,
# and Batocera 44 ships no portal (only labwc's portals.conf). This takes
# Debian 13 (trixie)'s xdg-desktop-portal and xdg-desktop-portal-wlr, plus
# libinih.so.1 (Batocera has only libinih.so.0). Every other library they
# load is already on Batocera 44. fluxer-portal runs them on a private
# D-Bus for Fluxer alone. Each package's copyright file is kept under
# usr/share/doc (lib/ for libinih).
#
#   bash build-portal.sh [output directory]

set -euo pipefail

OUT="$(cd "${1:-.}" && pwd)"

docker run --rm -v "${OUT}:/out" debian:trixie bash -euc '
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
cd /tmp
apt-get download -qq xdg-desktop-portal xdg-desktop-portal-wlr libinih1

B=/tmp/portal
mkdir -p "$B/lib"
for deb in xdg-desktop-portal_*.deb xdg-desktop-portal-wlr_*.deb; do
    dpkg-deb -x "$deb" "$B"
done
dpkg-deb -x libinih1_*.deb /tmp/inih
cp -L /tmp/inih/usr/lib/x86_64-linux-gnu/libinih.so.1 "$B/lib/"
cp /tmp/inih/usr/share/doc/libinih1/copyright "$B/lib/libinih.copyright"
rm -rf "$B/usr/share/man" "$B/usr/lib/systemd"

for deb in *.deb; do
    dpkg-deb -W --showformat="\${Package} \${Version}\n" "$deb"
done > "$B/packages.txt"

cat > "$B/README.txt" <<EOF
Screen-sharing portal for Fluxer on Batocera 44 (SBUA add-on fluxer).
Copied unchanged from Debian 13 (trixie) packages, listed in packages.txt
with their versions; the source is in Debian'"'"'s archive under the same
names and versions. Licenses are in usr/share/doc and lib/.
Made by fluxer/extra/build-portal.sh in the SBUA repo on $(date -u +%Y-%m-%d).
EOF

tar -C /tmp -czf /out/fluxer-portal.tar.gz portal
chown "$(stat -c %u:%g /out)" /out/fluxer-portal.tar.gz
'

ls -l "${OUT}/fluxer-portal.tar.gz"
