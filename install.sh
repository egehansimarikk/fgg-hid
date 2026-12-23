#!/bin/sh
# Installs the fgg-hid command and its udev rule. / fgg-hid komutunu ve udev kuralını kurar.
#
#   ./install.sh               install / kur
#   ./install.sh --uninstall   remove / kaldır
#
# DESTDIR=/some/dir installs into a staging tree without sudo or udev (for packagers).
set -eu

SRC=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
DESTDIR=${DESTDIR:-}
BIN=$DESTDIR/usr/local/bin/fgg-hid
RULE=$DESTDIR/etc/udev/rules.d/99-fgg-hid.rules

if [ -n "$DESTDIR" ] || [ "$(id -u)" -eq 0 ]; then
    as_root() { "$@"; }
else
    command -v sudo >/dev/null || { echo "sudo not found, run this as root / sudo yok, root olarak çalıştırın" >&2; exit 1; }
    as_root() { sudo "$@"; }
fi

reload_udev() {
    [ -z "$DESTDIR" ] || return 0
    as_root udevadm control --reload-rules
    as_root udevadm trigger --subsystem-match=hidraw
}

case "${1:-}" in
    --uninstall)
        as_root rm -f -- "$BIN" "$RULE"
        reload_udev
        echo "Removed. Backups in ~/.local/state/fgg-hid were kept."
        echo "Kaldırıldı. ~/.local/state/fgg-hid altındaki yedekler duruyor."
        exit 0 ;;
    "") ;;
    *)
        echo "usage: $0 [--uninstall]" >&2
        exit 2 ;;
esac

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    echo "Python 3.9+ is required / Python 3.9+ gerekli" >&2
    exit 1
fi

as_root install -Dm755 "$SRC/fgg_hid.py" "$BIN"
as_root install -Dm644 "$SRC/udev/99-fgg-hid.rules" "$RULE"
reload_udev
echo "Installed / Kuruldu: $BIN, $RULE"

if ! python3 -c 'import ctypes; ctypes.CDLL("libhidapi-hidraw.so.0")' 2>/dev/null; then
    cat >&2 <<'MSG'

hidapi is missing, install it before the first run / hidapi eksik, ilk çalıştırmadan önce kurun:
  Debian, Ubuntu, PikaOS:  sudo apt install libhidapi-hidraw0
  Fedora:                  sudo dnf install hidapi
  Arch:                    sudo pacman -S hidapi
MSG
fi
echo "Try / Deneyin: fgg-hid"
