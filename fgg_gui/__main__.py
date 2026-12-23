import sys

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
except (ImportError, ValueError):
    sys.exit("GTK 4, Libadwaita 1.7+ ve PyGObject gerekli (Debian/Ubuntu: apt install python3-gi gir1.2-adw-1)")

from .window import Application

if __name__ == "__main__":
    sys.exit(Application().run(sys.argv))
