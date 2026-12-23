"""Sayfaların ortak satırları."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

import fgg_hid as core  # noqa: E402

from . import layout  # noqa: E402


def group(title, description="", *rows):
    g = Adw.PreferencesGroup(title=title, description=description)
    for row in rows:
        g.add(row)
    return g


def button(text, on_click, *classes, tooltip=None, icon=None):
    b = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=list(classes))
    b.set_icon_name(icon) if icon else b.set_label(text)
    if icon or tooltip:
        b.set_tooltip_text(tooltip or text)
        b.update_property([Gtk.AccessibleProperty.LABEL], [tooltip or text])
    b.connect("clicked", lambda *_: on_click())
    return b


def action_row(title, subtitle="", *suffixes):
    row = Adw.ActionRow(title=title, subtitle=subtitle, use_markup=False)
    for widget in suffixes:
        row.add_suffix(widget)
    return row


class Quiet:
    """Satırın değeri programla değiştirilirken geri çağrı yapılmaz."""
    quiet = False

    def silently(self, call):
        self.quiet = True
        try:
            call()
        finally:
            self.quiet = False


def descendants(widget, kind):
    child = widget.get_first_child()
    while child:
        if isinstance(child, kind):
            yield child
        yield from descendants(child, kind)
        child = child.get_next_sibling()


class SliderRow(Adw.ActionRow, Quiet):
    """Sürgü ve sayı kutusu. on_change(değer), sürgü durduktan kısa bir süre sonra bir kez çağrılır."""

    def __init__(self, title, low, high, step, on_change, subtitle="", digits=0, unit=""):
        super().__init__(title=title, subtitle=subtitle)
        self.on_change, self.timer = on_change, 0
        self.adjustment = Gtk.Adjustment(lower=low, upper=high, step_increment=step, page_increment=step * 10)
        scale = Gtk.Scale(adjustment=self.adjustment, width_request=230, valign=Gtk.Align.CENTER, digits=digits)
        self.spin = Gtk.SpinButton(adjustment=self.adjustment, digits=digits, valign=Gtk.Align.CENTER, width_chars=6)
        for widget in (scale, self.spin):
            widget.update_property([Gtk.AccessibleProperty.LABEL], [title])
        self.add_suffix(scale)
        self.add_suffix(self.spin)
        if unit:
            self.add_suffix(Gtk.Label(label=unit, css_classes=["dim-label"]))
        self.adjustment.connect("value-changed", self._changed)

    def _changed(self, _):
        if self.quiet:
            return
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(180, self._send)

    def _send(self):
        self.timer = 0
        self.on_change(self.adjustment.get_value())
        return GLib.SOURCE_REMOVE

    def flush(self):
        """Bekleyen değişikliği hemen gönderir (ör. seçim ya da sayfa değişmeden önce)."""
        if self.timer:
            GLib.source_remove(self.timer)
            self._send()

    def set_value(self, value):
        if not self.timer:                                        # kullanıcı sürgüyü tutarken elinden alma
            self.silently(lambda: self.adjustment.set_value(value))

    def get_value(self):
        return self.adjustment.get_value()

    def set_step(self, step, digits, low):
        self.silently(lambda: (self.adjustment.set_step_increment(step), self.adjustment.set_lower(low), self.spin.set_digits(digits)))


class ChoiceRow(Adw.ComboRow, Quiet):
    """choices: [(değer, görünen ad), ...]"""

    def __init__(self, title, choices, on_change=None, subtitle="", search=False):
        super().__init__(title=title, subtitle=subtitle, use_markup=False)
        self.values = [value for value, _ in choices]
        if search:
            self.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
            self.set_enable_search(True)
            self.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
        self.silently(lambda: self.set_model(Gtk.StringList.new([text for _, text in choices])))
        self.connect("notify::selected", lambda *_: None if self.quiet or on_change is None else on_change(self.get_value()))

    def set_value(self, value):
        self.silently(lambda: self.set_selected(self.values.index(value) if value in self.values else Gtk.INVALID_LIST_POSITION))

    def get_value(self):
        i = self.get_selected()
        return self.values[i] if i < len(self.values) else None


def key_row(title, on_change=None, mouse=True, subtitle=""):
    """Klavye tuşu (ve fare tuşu) seçme satırı; içinde arama yapılır."""
    names = [n for n in core.KEYS if n != "capslock"] + (list(core.MOUSE_BUTTONS) if mouse else [])
    return ChoiceRow(title, [(n, layout.label(n)) for n in names], on_change, subtitle, search=True)


class ToggleRow(Adw.ActionRow, Quiet):
    """Adw.SwitchRow'dan alt sınıf türetilemiyor."""

    def __init__(self, title, on_change, subtitle=""):
        super().__init__(title=title, subtitle=subtitle)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.add_suffix(self.switch)
        self.set_activatable_widget(self.switch)
        self.switch.connect("notify::active", lambda *_: None if self.quiet else on_change(self.get_active()))

    def get_active(self):
        return self.switch.get_active()

    def set_active(self, value):
        self.switch.set_active(value)

    def set_value(self, value):
        self.silently(lambda: self.set_active(value))


def color_button(on_change, title):
    """on_change(RRGGBB)"""
    b = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(title=title, with_alpha=False), valign=Gtk.Align.CENTER, tooltip_text=title)
    b.quiet = False
    b.connect("notify::rgba", lambda *_: None if b.quiet or on_change is None else on_change(color_hex(b)))
    return b


def color_hex(b):
    c = b.get_rgba()
    return "".join(f"{round(v * 255):02x}" for v in (c.red, c.green, c.blue))


def set_color(b, rgb):
    c = Gdk.RGBA()
    c.red, c.green, c.blue, c.alpha = (*(v / 255 for v in rgb), 1)
    b.quiet = True
    b.set_rgba(c)
    b.quiet = False


def ask(parent, heading, body, answer, on_yes, destructive=False):
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response("no", "Vazgeç")
    dialog.add_response("yes", answer)
    dialog.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE if destructive else Adw.ResponseAppearance.SUGGESTED)
    dialog.set_close_response("no")
    dialog.set_default_response("no" if destructive else "yes")
    dialog.connect("response", lambda _, response: on_yes() if response == "yes" else None)
    dialog.present(parent)
    return dialog
