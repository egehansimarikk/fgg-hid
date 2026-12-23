"""Tıklanabilir klavye görseli."""
import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Adw, Gdk, GObject, Gtk, Pango, PangoCairo  # noqa: E402

from . import layout  # noqa: E402

GAP, RADIUS = 0.06, 0.14          # tuş genişliğine göre


class KeyboardView(Gtk.DrawingArea):
    """Tıkla: tek tuş. Ctrl/Shift+tıkla: ekle, çıkar. Boş yerden sürükle: dikdörtgenle seç. Klavyeyle: oklar, Boşluk, Ctrl+A.

    Sayfalar görünümü şu fonksiyonlarla belirler: hint(slot) alttaki yazı, fill(slot) (r, g, b) ya da None, level(slot) 0-1 doluluk.
    """
    __gsignals__ = {"selection-changing": (GObject.SignalFlags.RUN_FIRST, None, ()),      # eski seçim hâlâ geçerliyken
                    "selection-changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__(focusable=True, hexpand=True, content_width=300, content_height=250, accessible_role=Gtk.AccessibleRole.GROUP)
        self.slots, self.selected, self.cursor, self.band = {}, [], layout.KEYS[0].name, None
        self.hint, self.fill, self.level = lambda slot: "", lambda slot: None, lambda slot: 0
        self.set_draw_func(self._draw)
        click = Gtk.GestureClick()
        click.connect("pressed", self._pressed)
        self.add_controller(click)
        drag = Gtk.GestureDrag()
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key_pressed)
        self.add_controller(keys)
        for signal in ("notify::has-focus", "notify::sensitive"):
            self.connect(signal, lambda *_: self.queue_draw())
        Adw.StyleManager.get_default().connect("notify", lambda *_: self.queue_draw())
        self._describe()

    # ------------------------------------------------------------ seçim

    def display(self, slots, hint, fill=None, level=None):
        """slots: ad -> slot. Artık olmayan seçimler düşer."""
        self.slots, self.hint = slots, hint
        self.fill, self.level = fill or (lambda slot: None), level or (lambda slot: 0)
        self.queue_draw()
        self._describe()

    def select(self, slots):
        slots = list(dict.fromkeys(slots))
        if slots != self.selected:
            self.emit("selection-changing")
            self.selected = slots
            self.queue_draw()
            self._describe()
            self.emit("selection-changed")

    def toggle(self, slot):
        self.select([s for s in self.selected if s != slot] if slot in self.selected else self.selected + [slot])

    def _describe(self):
        names = [layout.label(k.name) for k in layout.KEYS if self.slots.get(k.name) in self.selected]
        text = "Klavye. " + ("Seçili: " + ", ".join(names) if names else "Seçili tuş yok") + f". İmleç: {layout.label(self.cursor)}"
        self.update_property([Gtk.AccessibleProperty.LABEL], [text])

    # ------------------------------------------------------------ girdi

    def _geometry(self):
        width, height = self.get_width(), self.get_height()
        unit = min(width / layout.WIDTH, height / layout.HEIGHT)
        return unit, (width - unit * layout.WIDTH) / 2, (height - unit * layout.HEIGHT) / 2

    def _rect(self, key):
        unit, left, top = self._geometry()
        gap = unit * GAP
        return left + key.x * unit + gap / 2, top + key.y * unit + gap / 2, key.width * unit - gap, unit - gap

    def key_at(self, x, y):
        for key in layout.KEYS:
            kx, ky, w, h = self._rect(key)
            if kx <= x <= kx + w and ky <= y <= ky + h:
                return key
        return None

    def _pressed(self, gesture, _count, x, y):
        self.grab_focus()
        key = self.key_at(x, y)
        if key is None or key.name not in self.slots:
            return
        self.cursor = key.name
        if gesture.get_current_event_state() & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
            self.toggle(self.slots[key.name])
        else:
            self.select([self.slots[key.name]])
        self.queue_draw()

    def _drag_update(self, gesture, dx, dy):
        _, x, y = gesture.get_start_point()
        if self.band is None and math.hypot(dx, dy) < 8:
            return
        self.band = (min(x, x + dx), min(y, y + dy), abs(dx), abs(dy))
        bx, by, bw, bh = self.band
        inside = []
        for key in layout.KEYS:
            kx, ky, w, h = self._rect(key)
            if key.name in self.slots and kx < bx + bw and kx + w > bx and ky < by + bh and ky + h > by:
                inside.append(self.slots[key.name])
        self.select(inside)
        self.queue_draw()

    def _drag_end(self, *_):
        self.band = None
        self.queue_draw()

    def _key_pressed(self, _controller, keyval, _code, state):
        if keyval in (Gdk.KEY_a, Gdk.KEY_A) and state & Gdk.ModifierType.CONTROL_MASK:
            self.select(self.slots.values())
            return True
        if keyval == Gdk.KEY_Escape and self.selected:
            self.select([])
            return True
        if keyval in (Gdk.KEY_space, Gdk.KEY_Return):
            if self.cursor in self.slots:
                self.toggle(self.slots[self.cursor])
            return True
        dx, dy = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}.get(keyval, (0, 0))
        if not dx and not dy:
            return False
        now = next(k for k in layout.KEYS if k.name == self.cursor)
        middle = now.x + now.width / 2
        if dx:
            row = [k for k in layout.KEYS if k.y == now.y]
            target = row[max(0, min(len(row) - 1, row.index(now) + dx))]
        else:
            row = [k for k in layout.KEYS if k.y == now.y + dy] or [now]
            target = min(row, key=lambda k: abs(k.x + k.width / 2 - middle))
        self.cursor = target.name
        self._describe()
        self.queue_draw()
        return True

    # ------------------------------------------------------------ çizim

    def _draw(self, _area, cr, _width, _height):
        unit, _, _ = self._geometry()
        ink = self.get_color()
        accent = Adw.StyleManager.get_default().get_accent_color_rgba()
        dark = Adw.StyleManager.get_default().get_dark()
        fade = 1 if self.is_sensitive() else 0.45

        def shape(x, y, w, h):
            r = unit * RADIUS
            cr.new_sub_path()
            for cx, cy, a in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
                cr.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
            cr.close_path()

        def text(string, x, y, w, size, color, alpha):
            pango = self.create_pango_layout(string)
            font = self.get_pango_context().get_font_description().copy()
            font.set_absolute_size(size * Pango.SCALE)
            pango.set_font_description(font)
            pango.set_width(int(max(w, 1) * Pango.SCALE))
            pango.set_ellipsize(Pango.EllipsizeMode.END)
            cr.set_source_rgba(*color, alpha * fade)
            cr.move_to(x, y)
            PangoCairo.show_layout(cr, pango)

        for key in layout.KEYS:
            slot = self.slots.get(key.name)
            x, y, w, h = self._rect(key)
            color, foreground = None if slot is None else self.fill(slot), (ink.red, ink.green, ink.blue)
            shape(x, y, w, h)
            if color:
                cr.set_source_rgba(*color, fade)
                cr.fill()
                bright = 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
                foreground = (0, 0, 0) if bright > 0.55 else (1, 1, 1)
            else:
                cr.set_source_rgba(ink.red, ink.green, ink.blue, (0.10 if dark else 0.07) * fade)
                cr.fill()
            level = 0 if slot is None else max(0, min(1, self.level(slot)))
            if level:                                             # basış derinliği: tuş üstten alta dolar
                cr.save()
                shape(x, y, w, h)
                cr.clip()
                cr.rectangle(x, y, w, h * level)
                cr.set_source_rgba(accent.red, accent.green, accent.blue, 0.55)
                cr.fill()
                cr.restore()
            if slot in self.selected:
                shape(x + 1, y + 1, w - 2, h - 2)
                cr.set_source_rgba(accent.red, accent.green, accent.blue, 0.22 if not color else 0)
                cr.fill_preserve()
                if color:                                         # renkli tuşta vurgu rengi seçilmez, yazı rengiyle kalın çerçeve
                    cr.set_source_rgba(ink.red, ink.green, ink.blue, fade)
                else:
                    cr.set_source_rgba(accent.red, accent.green, accent.blue, fade)
                cr.set_line_width(max(2, unit * (0.08 if color else 0.05)))
                cr.stroke()
            if key.name == self.cursor and self.has_focus():
                shape(x + 4, y + 4, w - 8, h - 8)
                cr.set_source_rgba(*foreground, 0.8)
                cr.set_line_width(1)
                cr.set_dash([3, 2])
                cr.stroke()
                cr.set_dash([])
            pad = unit * 0.12
            text(layout.legend(key.name), x + pad, y + pad * 0.7, w - 2 * pad, unit * 0.25, foreground, 1)
            if slot is not None and (hint := self.hint(slot)):
                size = unit * 0.19
                text(hint, x + pad, y + h - pad * 0.8 - size * 1.35, w - 1.4 * pad, size, foreground, 0.85)
        if self.band:
            cr.rectangle(*self.band)
            cr.set_source_rgba(accent.red, accent.green, accent.blue, 0.15)
            cr.fill_preserve()
            cr.set_source_rgba(accent.red, accent.green, accent.blue, 0.9)
            cr.set_line_width(1)
            cr.stroke()
