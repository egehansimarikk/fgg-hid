#!/bin/sh
# Installs the fgg-hid command, the desktop window and the udev rule. / fgg-hid komutunu, masaüstü penceresini ve udev kuralını kurar.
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
ID=io.github.egehansimarikk.fgg-hid
GUI=$DESTDIR/usr/local/bin/fgg-hid-gui
LIB=$DESTDIR/usr/local/lib/fgg-hid
ENTRY=$DESTDIR/usr/local/share/applications/$ID.desktop
ICON=$DESTDIR/usr/local/share/icons/hicolor/scalable/apps/$ID.svg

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

refresh_menu() {
    [ -z "$DESTDIR" ] || return 0
    if command -v update-desktop-database >/dev/null; then as_root update-desktop-database -q /usr/local/share/applications || true; fi
    if command -v gtk-update-icon-cache >/dev/null; then as_root gtk-update-icon-cache -qtf /usr/local/share/icons/hicolor || true; fi
}

case "${1:-}" in
    --uninstall)
        as_root rm -f -- "$BIN" "$RULE" "$GUI" "$ENTRY" "$ICON"
        as_root rm -rf -- "$LIB"
        refresh_menu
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

# The window and the command share one copy of the core. / Pencere ile komut aynı çekirdeği kullanır.
as_root rm -rf -- "$LIB"
as_root install -Dm755 "$SRC/fgg_hid.py" "$LIB/fgg_hid.py"
for f in "$SRC"/fgg_gui/*.py; do
    as_root install -Dm644 "$f" "$LIB/fgg_gui/$(basename -- "$f")"
done
as_root install -d "$DESTDIR/usr/local/bin"
as_root rm -f -- "$BIN"
as_root ln -s ../lib/fgg-hid/fgg_hid.py "$BIN"
as_root install -Dm755 "$SRC/desktop/fgg-hid-gui" "$GUI"
as_root install -Dm644 "$SRC/desktop/$ID.desktop" "$ENTRY"
as_root install -Dm644 "$SRC/desktop/$ID.svg" "$ICON"
refresh_menu
as_root install -Dm644 "$SRC/udev/99-fgg-hid.rules" "$RULE"
reload_udev
echo "Installed / Kuruldu: $BIN, $GUI, $LIB, $ENTRY, $ICON, $RULE"

if ! python3 -c 'import ctypes; ctypes.CDLL("libhidapi-hidraw.so.0")' 2>/dev/null; then
    cat >&2 <<'MSG'

hidapi is missing, install it before the first run / hidapi eksik, ilk çalıştırmadan önce kurun:
  Debian, Ubuntu, PikaOS:  sudo apt install libhidapi-hidraw0
  Fedora:                  sudo dnf install hidapi
  Arch:                    sudo pacman -S hidapi
MSG
fi
if ! python3 -c 'import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Adw
assert (Adw.MAJOR_VERSION, Adw.MINOR_VERSION) >= (1, 7)' 2>/dev/null; then
    cat >&2 <<'MSG'

The command works, but the window (fgg-hid-gui) also needs PyGObject, GTK 4 and Libadwaita 1.7+:
Komut çalışır; pencere (fgg-hid-gui) için ayrıca PyGObject, GTK 4 ve Libadwaita 1.7+ gerekir:
  Debian, Ubuntu, PikaOS:  sudo apt install python3-gi python3-gi-cairo gir1.2-adw-1
  Fedora:                  sudo dnf install python3-gobject libadwaita
  Arch:                    sudo pacman -S python-gobject python-cairo libadwaita
MSG
fi
echo "Try / Deneyin: fgg-hid, fgg-hid-gui"
