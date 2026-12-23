#!/bin/sh
# Runs the GUI tests on an invisible Wayland display. / Arayüz testlerini görünmez bir Wayland ekranında çalıştırır.
# ./gui_tests.sh [python arguments]
set -eu
if [ -z "${FGG_GUI_TEST:-}" ]; then
    command -v kwin_wayland >/dev/null || { echo "kwin_wayland gerekli / required" >&2; exit 1; }
    cd -- "$(dirname -- "$0")"
    [ "$#" -gt 0 ] || set -- -m unittest
    dir=$(mktemp -d)
    # Own session bus: on the user's bus the tests would meet a running fgg-hid window (same application id).
    status=0
    env -u DISPLAY -u WAYLAND_DISPLAY XDG_RUNTIME_DIR="$dir" FGG_GUI_TEST=1 dbus-run-session -- ./gui_tests.sh "$@" || status=$?
    # Services the bus started (portal, wallet) outlive it; they are the ones with our directory in their environment.
    for p in /proc/[0-9]*; do
        if tr '\0' '\n' <"$p/environ" 2>/dev/null | grep -qxF "XDG_RUNTIME_DIR=$dir"; then kill "${p#/proc/}" 2>/dev/null || true; fi
    done 2>/dev/null
    rm -rf -- "$dir"
    exit "$status"
fi
kwin_wayland --virtual --width 1280 --height 900 --no-lockscreen --socket fgg-test >"$XDG_RUNTIME_DIR/kwin.log" 2>&1 &
kwin=$!
trap 'kill "$kwin" 2>/dev/null; wait "$kwin" 2>/dev/null || true' EXIT
i=0
while [ ! -S "$XDG_RUNTIME_DIR/fgg-test" ]; do
    i=$((i + 1))
    [ "$i" -lt 100 ] || { cat "$XDG_RUNTIME_DIR/kwin.log" >&2; exit 1; }
    sleep 0.1
done
WAYLAND_DISPLAY=fgg-test GDK_BACKEND=wayland GDK_DEBUG=no-portals GTK_A11Y=none timeout 60 python3 "$@"
