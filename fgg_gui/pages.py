"""Pencerenin sayfaları. Her değişiklik window.edit ile taslağa yazılır; klavyeye ancak "Uygula" gönderir."""
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GObject, Gtk  # noqa: E402

import fgg_hid as core  # noqa: E402

from . import layout  # noqa: E402
from .backend import dks_cells, dks_spans  # noqa: E402
from .widgets import (ChoiceRow, SliderRow, ToggleRow, action_row, ask, button, color_button, color_hex, group, key_row,  # noqa: E402
                      set_color)

LAYER_NAMES = (("main", "Ana katman"), ("fn", "Fn katmanı"))
MODE_NAMES = (("once", "Bir kez çal"), ("hold", "Basılıyken yinele, bırakınca turu bitir"), ("toggle", "Bir basışla başlat, ikincisiyle durdur"),
              ("hold-cut", "Basılıyken yinele, bırakınca hemen kes"), ("count", "Belirli sayıda çal"))


def toggles(choices, on_change):
    g = Adw.ToggleGroup(halign=Gtk.Align.START, valign=Gtk.Align.CENTER)
    for name, text in choices:
        g.add(Adw.Toggle(name=name, label=text))
    g.set_active_name(choices[0][0])
    g.connect("notify::active-name", lambda *_: on_change())
    return g


class Page(Adw.PreferencesPage):
    title = icon = ""
    uses_keyboard = True

    def __init__(self, window):
        super().__init__()
        self.window = window

    @property
    def state(self):
        return self.window.state

    @property
    def selected(self):
        return self.window.keyboard.selected

    def names(self):
        return [self.state.names[s] for s in self.selected]

    def edit(self, setter, *args, **kwargs):
        return self.window.edit(setter, *args, **kwargs)

    def hint(self, slot):
        return ""

    def fill(self, slot):
        return None

    def level(self, slot):
        return 0

    def refresh(self):
        """Taslak ya da seçim değişti."""

    def leave(self):
        """Başka sayfaya geçiliyor ya da pencere kapanıyor."""


class KeysPage(Page):
    title, icon = "Tuşlar", "input-keyboard-symbolic"

    def __init__(self, window):
        super().__init__(window)
        self.layer = toggles(LAYER_NAMES, lambda: self.window.refresh())
        self.current = action_row("", "", button("Varsayılana döndür", lambda: self.assign(None)))
        self.head = group("", "", self.current)
        self.head.set_header_suffix(self.layer)
        self.add(self.head)

        self.key = key_row("Klavye tuşu", mouse=False)
        self.key.set_value("esc")
        self.modifiers = [(name, Gtk.ToggleButton(label=text, valign=Gtk.Align.CENTER)) for name, text in
                          (("lctrl", "Ctrl"), ("lshift", "Shift"), ("lalt", "Alt"), ("lwin", "Win"))]
        with_modifiers = action_row("Birlikte basılacaklar", "Kısayol için seçin, ör. Ctrl + C")
        box = Gtk.Box(css_classes=["linked"], valign=Gtk.Align.CENTER)
        for _, b in self.modifiers:
            box.append(b)
        with_modifiers.add_suffix(box)
        self.assign_group = group("Tuş ya da kısayol ata", "", self.key, with_modifiers,
                                  action_row("", "", button("Seçili tuşlara ata", self.assign_key, "suggested-action")))
        self.add(self.assign_group)

        self.others = Adw.PreferencesGroup(title="Başka bir iş ata", description="Bir düğmeye basınca seçili tuşlara atanır.")
        for title, actions in layout.ACTION_GROUPS.items():
            wrap = Adw.WrapBox(child_spacing=6, line_spacing=6, margin_top=10, margin_bottom=10, margin_start=12, margin_end=12)
            for name in actions:
                wrap.append(button(layout.label(name), lambda name=name: self.assign(name), "pill-small"))
            row = Adw.ExpanderRow(title=title, expanded=title == "Medya")
            row.add_row(Adw.PreferencesRow(child=wrap, activatable=False))
            self.others.add(row)
        self.add(self.others)

    def layer_name(self):
        return self.layer.get_active_name()

    def assign(self, action):
        if self.selected:
            self.edit(core.set_keys, {name: action for name in self.names()}, layer=self.layer_name())

    def assign_key(self):
        self.assign("+".join([n for n, b in self.modifiers if b.get_active()] + [self.key.get_value()]))

    def hint(self, slot):
        layer = self.layer_name()
        if layer == "fn" and slot in self.state.fn_locks:
            return "kilitli"
        now = self.state.triplet(slot, layer)
        return "" if layer == "main" and now == self.state.default_triplet(slot) else layout.short(now)

    def refresh(self):
        layer, one = self.layer_name(), len(self.selected) == 1
        self.head.set_title(", ".join(map(layout.label, self.names()[:6])) + (" …" if len(self.selected) > 6 else "") if self.selected else "Tuş seçin")
        self.head.set_description("" if self.selected else "Yukarıdaki klavyeden bir ya da birkaç tuş seçin.")
        for g in (self.assign_group, self.others, self.current):
            g.set_sensitive(bool(self.selected))
        if one:
            slot = self.selected[0]
            self.current.set_title("Şimdiki: " + layout.label(core.action_text(self.state.triplet(slot, layer))))
            self.current.set_subtitle("Varsayılan: " + layout.label(core.action_text(self.state.default_triplet(slot, layer))))
        else:
            self.current.set_title(f"{len(self.selected)} tuş seçili")
            self.current.set_subtitle("")


class TravelPage(Page):
    title, icon = "Tetikleme", "input-touchpad-symbolic"

    def __init__(self, window):
        super().__init__(window)
        change = lambda name: lambda value: self.window.edit_travel(self.selected, {name: value})
        self.rows = {
            "press": SliderRow("Basış noktası", 0.1, 3.4, 0.05, change("press"), "Tuş bu derinlikte algılanır", 3, "mm"),
            "release": SliderRow("Bırakış noktası", 0.1, 3.4, 0.05, change("release"), "Basış noktasını aşamaz", 3, "mm"),
            "rt": ToggleRow("Rapid Trigger", change("rt"), "Tuş yukarı kalkar kalkmaz bırakılır, yeniden inince basılır"),
            "rt_press": SliderRow("RT basış hassasiyeti", 0.02, 3.0, 0.02, change("rt_press"), "", 3, "mm"),
            "rt_release": SliderRow("RT bırakış hassasiyeti", 0.02, 3.0, 0.02, change("rt_release"), "", 3, "mm"),
        }
        self.extra = {
            "top_dead": SliderRow("Üst ölü bölge", 0, 1.0, 0.01, change("top_dead"), "En üstteki bu kadar hareket yok sayılır", 3, "mm"),
            "bottom_dead": SliderRow("Alt ölü bölge", 0, 1.0, 0.01, change("bottom_dead"), "Dipteki bu kadar hareket yok sayılır", 3, "mm"),
            "switch": ChoiceRow("Switch türü", list(enumerate(core.SWITCH_TYPES)), change("switch"), "Takılı switch ile aynı olmalı"),
        }
        self.main_group = group("", "", *self.rows.values())
        self.main_group.set_header_suffix(button("Hepsini seç", lambda: self.window.keyboard.select(self.state.names)))
        self.extra_group = group("Ölü bölge ve switch", "", *self.extra.values())
        self.presets = {name: Gtk.Button(label=text, valign=Gtk.Align.CENTER) for name, text in (("balance", "Dengeli"), ("game", "Oyun"), ("limit", "Sınır"))}
        box = Gtk.Box(css_classes=["linked"], valign=Gtk.Align.CENTER)
        for name, b in self.presets.items():
            b.connect("clicked", lambda _, name=name: self.edit(core.set_travel_preset, name))
            box.append(b)
        self.preset_row = action_row("Hazır ayar", "", box)
        self.step = ChoiceRow("RT adımı", [(str(mm), f"{mm} mm".replace(".", ",")) for mm in reversed(core.RT_STEP_MM.values())], self.set_step,
                              "Değişince bütün değerler yeni adıma yuvarlanır. 0,01 mm'nin altı yanlış basmaya yol açabilir.")
        for g in (self.main_group, self.extra_group, group("Bütün klavye", "", self.preset_row, self.step)):
            self.add(g)

    def set_step(self, value):
        self.edit(core.set_performance, value)

    def hint(self, slot):
        t = self.state.travel(slot)
        return f"{t['press']:g}".replace(".", ",") + (" RT" if t["rt"] else "")

    def refresh(self):
        count = len(self.selected)
        self.main_group.set_title(", ".join(map(layout.label, self.names()[:6])) + (" …" if count > 6 else "") if count else "Tuş seçin")
        self.main_group.set_description("Değerler ilk seçilen tuşunkilerdir; değiştirdiğiniz değer hepsine uygulanır." if count > 1 else
                                        "" if count else "Yukarıdaki klavyeden bir ya da birkaç tuş seçin.")
        for row in (*self.rows.values(), *self.extra.values()):
            row.set_sensitive(count > 0)
        grid = self.state.rt_step()
        for name in ("rt_press", "rt_release"):
            self.rows[name].set_step(grid, 3 if grid < 0.01 else 2, grid)
        if count:
            values = self.state.travel(self.selected[0])
            for name, row in (self.rows | self.extra).items():
                row.set_value(values.get(name, 0))
            for name in ("rt_press", "rt_release"):
                self.rows[name].set_sensitive(values["rt"])
        self.step.set_value(str(grid))
        number = self.state.area("function")[core.PRESET_BYTE]
        now = next((n for n, v in core.PRESETS.items() if v == number), None)
        self.preset_row.set_subtitle({"custom": "Şu an: özel", None: f"Şu an: klavyenin kendi ayarı ({number})"}.get(now) or
                                     "Şu an: " + self.presets[now].get_label())

    def leave(self):
        for row in (*self.rows.values(), *self.extra.values()):
            if isinstance(row, SliderRow):
                row.flush()


class DksGrid(Gtk.Grid):
    """Dört tuş × dört nokta. Noktaya basmak dokunuş, aradaki bağa basmak basılı tutma ekler."""

    def __init__(self):
        super().__init__(column_spacing=2, row_spacing=6, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12, halign=Gtk.Align.CENTER)
        for i, text in enumerate(("↓ 1. nokta", "↓ 2. nokta", "↑ 2. nokta", "↑ 1. nokta")):
            self.attach(Gtk.Label(label=text, css_classes=["caption", "dim-label"]), 1 + i * 2, 0, 1, 1)
        names = [None] + [n for n in core.KEYS if n != "capslock"] + list(core.MOUSE_BUTTONS)
        self.names, self.rows = names, []
        for y in range(core.DKS_OUTPUTS):
            pick = Gtk.DropDown(model=Gtk.StringList.new(["—"] + [layout.label(n) for n in names[1:]]), width_request=150, margin_end=12,
                                expression=Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"), enable_search=True,
                                search_match_mode=Gtk.StringFilterMatchMode.SUBSTRING)
            pick.update_property([Gtk.AccessibleProperty.LABEL], [f"{y + 1}. tuş"])
            self.attach(pick, 0, y + 1, 1, 1)
            points = [Gtk.ToggleButton(label="●", css_classes=["circular"], tooltip_text=f"{i + 1}. noktada bas") for i in range(core.DKS_POINTS)]
            links = [Gtk.ToggleButton(label="━━", css_classes=["flat"], tooltip_text=f"{i + 1}. noktadan {i + 2}. noktaya kadar basılı tut")
                     for i in range(core.DKS_POINTS - 1)]
            for i, b in enumerate(points):
                self.attach(b, 1 + i * 2, y + 1, 1, 1)
            for i, b in enumerate(links):
                self.attach(b, 2 + i * 2, y + 1, 1, 1)
                b.connect("toggled", self._linked, points, i)
            self.rows.append((pick, points, links))

    def _linked(self, link, points, i):
        if link.get_active():
            points[i].set_active(True)
            points[i + 1].set_active(True)

    def set_outputs(self, outputs):
        for y, (pick, points, links) in enumerate(self.rows):
            name, spans = outputs[y] if y < len(outputs) else (None, [])
            pick.set_selected(self.names.index(name) if name in self.names else 0)
            on, tied = dks_cells(spans)
            for buttons, values in ((links, tied), (points, on)):
                for b, value in zip(buttons, values):
                    b.set_active(bool(value))

    def get_outputs(self):
        return [(self.names[pick.get_selected()], dks_spans([b.get_active() for b in points], [b.get_active() for b in links]))
                for pick, points, links in self.rows if pick.get_selected()]


class AdvancedPage(Page):
    title, icon = "Gelişmiş", "applications-engineering-symbolic"
    KINDS = (("SOCD", "SOCD"), ("RS", "RS"), ("MT", "MT"), ("TGL", "TGL"), ("END", "END"), ("DKS", "DKS"))
    ABOUT = {
        "SOCD": "Snap Tap. İki tuş birlikte basılınca hangisinin geçerli olacağını seçer. Klavyeden iki tuş seçin (Ctrl+tık).",
        "RS": "Rappy Snappy. İki tuştan daha derine basılan geçerli olur. Klavyeden iki tuş seçin (Ctrl+tık).",
        "MT": "Mod-Tap. Kısa basış bir tuş, basılı tutmak başka bir tuş gönderir.",
        "TGL": "Toggle. Kısa basış tuşu basılı bırakır, yeniden basınca kalkar; uzun basış normal çalışır.",
        "END": "Basınca bir tuş, bırakınca başka bir tuş gönderir.",
        "DKS": "Dynamic Keystroke. Basış derinliğine göre en çok dört tuş. Noktalar basarken (↓) ve bırakırken (↑) geçilir.",
    }

    def __init__(self, window):
        super().__init__(window)
        self.kind, self.loaded = toggles(self.KINDS, self.show_kind), None
        self.kind.set_halign(Gtk.Align.CENTER)
        self.add(group("", "", self.kind))
        self.head = group("", "")
        self.priority = ChoiceRow("Öncelik", (("last", "Son basılan"), ("neutral", "İkisi de iptal"), ("first", "Hep ilk seçilen"), ("second", "Hep ikinci seçilen")))
        self.first, self.second = key_row("Dokununca"), key_row("Basılı tutunca")
        self.time = SliderRow("Süre", 0, core.ADVANCED_TIME_MAX_MS, 10, lambda _: None, "", 0, "ms")
        self.low = SliderRow("1. nokta (sığ)", 0.1, 3.4, 0.05, lambda _: None, "", 2, "mm")
        self.high = SliderRow("2. nokta (derin)", 0.1, 3.4, 0.05, lambda _: None, "", 2, "mm")
        self.dks = DksGrid()
        self.grid_row = Adw.PreferencesRow(activatable=False, child=Gtk.ScrolledWindow(child=self.dks, vscrollbar_policy=Gtk.PolicyType.NEVER))
        self.set_button = button("Ayarla", self.save, "suggested-action")
        self.clear_button = button("Kaldır", self.clear, "destructive-action")
        self.buttons = action_row("", "", self.clear_button, self.set_button)
        for row in (self.priority, self.first, self.second, self.time, self.low, self.high, self.grid_row, self.buttons):
            self.head.add(row)
        self.add(self.head)
        self.list, self.list_rows = Adw.PreferencesGroup(title="Tanımlı gelişmiş tuşlar"), []
        self.add(self.list)

    def hint(self, slot):
        return core.ADVANCED.get(self.state.triplet(slot)[0], "")

    def show_kind(self):
        kind = self.kind.get_active_name()
        self.head.set_description(self.ABOUT[kind])
        self.priority.set_visible(kind == "SOCD")
        self.first.set_visible(kind in ("MT", "TGL", "END"))
        self.second.set_visible(kind in ("MT", "END"))
        self.time.set_visible(kind in ("MT", "TGL", "END"))
        for row in (self.low, self.high, self.grid_row):
            row.set_visible(kind == "DKS")
        self.first.set_title({"END": "Basınca", "TGL": "Tuş"}.get(kind, "Dokununca"))
        self.second.set_title("Bırakınca" if kind == "END" else "Basılı tutunca")
        need = 2 if kind in ("SOCD", "RS") else 1
        self.set_button.set_sensitive(len(self.selected) == need)
        self.buttons.set_subtitle("" if len(self.selected) == need else "Önce klavyeden " + ("iki tuş seçin" if need == 2 else "tek tuş seçin"))

    def refresh(self):
        groups = self.state.advanced()
        found = next((g for g in groups if self.selected and self.selected[0] in g[0]), None)
        self.head.set_title(" + ".join(map(layout.label, self.names()[:4])) or "Tuş seçin")
        self.clear_button.set_visible(found is not None)
        now = (tuple(self.selected), found and found[1])
        if now != self.loaded:                                    # kullanıcının yarım formu yalnız seçim ya da kayıt değişince yenilenir
            self.loaded = now
            self.fill_form(found[1] if found else None)
        self.show_kind()
        for row in self.list_rows:
            self.list.remove(row)
        self.list_rows = []
        for slots, record in groups:
            row = action_row(" + ".join(layout.label(self.state.names.get(s, str(s))) for s in slots), core.advanced_text(record, self.state.info["step_mm"]),
                             button("Seç", lambda slots=slots: self.window.keyboard.select(slots)),
                             button("Kaldır", lambda slots=slots: self.edit(core.clear_advanced, self.state.names[slots[0]]), "flat",
                                    icon="user-trash-symbolic", tooltip="Kaldır"))
            self.list_rows.append(row)
            self.list.add(row)
        self.list.set_description("" if groups else "Yok.")

    def fill_form(self, record):
        own = self.state.names[self.selected[0]] if self.selected else "esc"
        a = {}
        if record:
            try:
                a = core.parse_advanced(record, self.state.info["step_mm"])
            except core.ProtocolError:
                pass
        if a:
            self.kind.set_active_name(a["kind"])
        self.priority.set_value(a.get("priority", "last"))
        self.first.set_value(a.get("tap") or a.get("press") or a.get("key") or own)
        self.second.set_value(a.get("hold") or a.get("release") or "lctrl")
        self.time.set_value(a.get("time", 200))
        low, high = a.get("points", (1.0, 3.0))
        self.low.set_value(low)
        self.high.set_value(high)
        self.dks.set_outputs(a.get("outputs", [(own, [(1, 4)])]))

    def save(self):
        kind, names, ms = self.kind.get_active_name(), self.names(), round(self.time.get_value())
        first, second = self.first.get_value(), self.second.get_value()
        if kind == "SOCD":
            self.edit(core.set_socd, *names, priority=self.priority.get_value())
        elif kind == "RS":
            self.edit(core.set_rs, *names)
        elif kind == "MT":
            self.edit(core.set_mt, names[0], first, second, ms)
        elif kind == "TGL":
            self.edit(core.set_tgl, names[0], first, ms)
        elif kind == "END":
            self.edit(core.set_end, names[0], first, second, ms)
        else:
            self.edit(core.set_dks, names[0], (round(self.low.get_value(), 3), round(self.high.get_value(), 3)), self.dks.get_outputs())

    def clear(self):
        self.edit(core.clear_advanced, self.names()[0])


class LightPage(Page):
    title, icon = "Işık", "display-brightness-symbolic"

    def __init__(self, window):
        super().__init__(window)
        light = lambda command: lambda value: self.edit(core.set_light, command, str(value if isinstance(value, str) else round(value)))
        self.effect = ChoiceRow("Efekt", [(i, name.capitalize()) for i, name in enumerate(core.EFFECTS)], light("effect"))
        self.brightness = SliderRow("Parlaklık", 0, 4, 1, light("brightness"))
        self.speed = SliderRow("Hız", 0, 4, 1, light("speed"))
        self.direction = ChoiceRow("Yön", (("cw", "Saat yönü"), ("ccw", "Saat yönünün tersi")), light("direction"))
        self.rainbow = ToggleRow("Çok renkli", lambda on: self.edit(core.set_light, "color", "rainbow" if on else color_hex(self.color)))
        self.color = color_button(light("color"), "Efekt rengi")
        self.color_row = action_row("Renk", "", self.color)
        self.trigger = ChoiceRow("Geçiş efektinin renk seti", [(i, str(i + 1)) for i in range(core.TRIGGER_COLORS)], light("trigger-color"))
        self.add(group("Efekt", "Bir efekt bu ayarların hepsini kullanmayabilir.", self.effect, self.brightness, self.speed, self.direction,
                       self.rainbow, self.color_row, self.trigger))
        self.paint = color_button(None, "Tuş rengi")
        set_color(self.paint, (0xFF, 0x60, 0x00))
        self.paint_row = action_row("Seçili tuşlar", "", self.paint, button("Boya", lambda: self.paint_keys(color_hex(self.paint)), "suggested-action"),
                                    button("Söndür", lambda: self.paint_keys("000000")))
        self.custom_row = action_row("Tuş renkleri şu an görünmüyor", "Yalnız “Özel” efekti seçiliyken yanarlar",
                                     button("Özel efektine geç", lambda: self.edit(core.set_light, "effect", str(core.CUSTOM_EFFECT))))
        keys = group("Tuş başına renk", "Klavyede kayıtlı renkler gösterilir, efektin canlı görüntüsü değil.", self.paint_row, self.custom_row)
        keys.set_header_suffix(button("Hepsini seç", lambda: self.window.keyboard.select(self.state.names)))
        self.add(keys)

    def paint_keys(self, color):
        if self.selected:
            self.edit(core.set_key_colors, [f"{name}={color}" for name in self.names()])

    def fill(self, slot):
        return tuple(v / 255 for v in self.state.area("colors")[slot * 3:slot * 3 + 3])

    def refresh(self):
        f, info = self.state.area("function"), self.state.info
        self.effect.set_value(f[core.EFFECT])
        self.brightness.adjustment.set_upper(info["light_level_max"])
        self.speed.adjustment.set_upper(info["light_speed_max"])
        self.brightness.set_value(f[core.BRIGHTNESS])
        self.speed.set_value(info["light_speed_max"] - f[core.SPEED])
        self.direction.set_value(next((n for n, v in core.DIRECTIONS.items() if v == f[core.DIRECTION]), None))
        self.rainbow.set_value(bool(f[core.COLOR_MODE]))
        set_color(self.color, f[core.RGB:core.RGB + 3])
        self.color_row.set_sensitive(not f[core.COLOR_MODE])
        self.trigger.set_value(f[core.TRIGGER_COLOR])
        self.paint_row.set_sensitive(bool(self.selected))
        self.paint_row.set_subtitle(f"{len(self.selected)} tuş" if self.selected else "Önce klavyeden tuş seçin")
        self.custom_row.set_visible(f[core.EFFECT] != core.CUSTOM_EFFECT)

    def leave(self):
        self.brightness.flush()
        self.speed.flush()


class MacrosPage(Page):
    title, icon = "Makrolar", "media-record-symbolic"

    def __init__(self, window):
        super().__init__(window)
        self.words, self.rows, self.recording, self.last = [], [], False, 0.0
        self.number = ChoiceRow("Makro", [(i, f"M{i}") for i in range(1, core.MACRO_SLOTS + 1)], lambda _: self.load())
        self.number.set_value(1)
        self.record_button = button("Kaydı başlat", self.toggle_recording)
        self.steps = group("Adımlar", "")
        self.steps.set_header_suffix(self.record_button)
        self.key = key_row("Adım ekle", subtitle="Basma ve bırakma birlikte eklenir")
        self.key.set_value("a")
        self.key.add_suffix(button("Ekle", self.add_step))
        self.save_row = action_row("", "", button("Makroyu sil", self.erase, "destructive-action"), button("Makroyu yaz", self.save, "suggested-action"))
        self.mode = ChoiceRow("Çalma biçimi", MODE_NAMES, lambda _: self.refresh())
        self.mode.set_value("once")
        self.count = SliderRow("Kaç kez", 1, 255, 1, lambda _: None)
        self.count.set_value(2)
        self.layer = ChoiceRow("Katman", LAYER_NAMES, lambda _: self.window.refresh())
        self.layer.set_value("main")
        self.bind_row = action_row("", "", button("Ayır", self.unbind), button("Seçili tuşlara ata", self.bind, "suggested-action"))
        for g in (group("", "", self.number), self.steps, group("", "", self.key, self.save_row),
                  group("Tuşa ata", "", self.mode, self.count, self.layer, self.bind_row)):
            self.add(g)
        self.loaded = None

    def hint(self, slot):
        t = self.state.triplet(slot, self.layer.get_value())
        return f"M{t[1] + 1}" if t[0] in (core.MACRO, core.MACRO_COUNTED) else ""

    def stored(self):
        return core.macro_words(self.state.macros()[self.number.get_value() - 1])

    def load(self):
        """Seçili makroyu düzenleyiciye alır; yazılmamış adımlar gider."""
        self.words = self.loaded = self.stored()
        self.show_steps()

    def refresh(self):
        try:
            stored = self.stored()
        except core.ProtocolError as e:
            self.steps.set_description(str(e))
            return
        if stored != self.loaded:
            self.load()
        self.count.set_visible(self.mode.get_value() == "count")
        self.bind_row.set_subtitle(", ".join(map(layout.label, self.names()[:6])) if self.selected else "Önce klavyeden tuş seçin")
        self.bind_row.set_sensitive(bool(self.selected))

    def show_steps(self):
        for row in self.rows:
            self.steps.remove(row)
        self.rows = []
        for i in range(0, len(self.words), 2):
            name, _, way = self.words[i].rpartition(":")
            row = action_row(f"{layout.label(name)}  {'↓ bas' if way == 'down' else '↑ bırak'}")
            delay = Gtk.SpinButton.new_with_range(1, 65535, 1)
            delay.set_value(int(self.words[i + 1][:-2]))
            delay.set_valign(Gtk.Align.CENTER)
            delay.set_tooltip_text("Sonraki adımdan önce beklenecek süre")
            delay.update_property([Gtk.AccessibleProperty.LABEL], ["Sonraki adımdan önce bekleme, ms"])
            delay.connect("value-changed", lambda b, i=i: self.set_delay(i, b.get_value_as_int()))
            row.add_suffix(delay)
            row.add_suffix(Gtk.Label(label="ms", css_classes=["dim-label"]))
            for icon, text, call in (("go-up-symbolic", "Yukarı taşı", lambda i=i: self.move(i, i - 2)), ("go-down-symbolic", "Aşağı taşı", lambda i=i: self.move(i, i + 2)),
                                     ("user-trash-symbolic", "Adımı sil", lambda i=i: self.remove_step(i))):
                row.add_suffix(button(text, call, "flat", icon=icon, tooltip=text))
            drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag.connect("prepare", lambda _s, _x, _y, i=i: Gdk.ContentProvider.new_for_value(i))
            row.add_controller(drag)
            drop = Gtk.DropTarget.new(GObject.TYPE_INT, Gdk.DragAction.MOVE)
            drop.connect("drop", lambda _t, source, _x, _y, i=i: self.move(source, i) or True)
            row.add_controller(drop)
            self.rows.append(row)
            self.steps.add(row)
        self.show_status()

    def show_status(self):
        self.steps.set_description("Kaydediliyor: tuşlara basın, bitince düğmeye fareyle tıklayın. Pencere yöneticisinin yakaladığı kısayollar kaydedilemez."
                                   if self.recording else "Boş. Kaydedin ya da aşağıdan adım ekleyin." if not self.words else "")
        self.save_row.set_title("Yazılmamış adımlar var" if self.words != self.loaded else "")

    def set_delay(self, i, ms):
        self.words = self.words[:i + 1] + [f"{ms}ms"] + self.words[i + 2:]
        self.show_status()

    def move(self, source, target):
        if 0 <= target < len(self.words) and source != target:
            step, rest = self.words[source:source + 2], self.words[:source] + self.words[source + 2:]
            self.words = rest[:target] + step + rest[target:]
            self.show_steps()

    def remove_step(self, i):
        self.words = self.words[:i] + self.words[i + 2:]
        self.show_steps()

    def add_step(self):
        name = self.key.get_value()
        self.words = self.words + [f"{name}:down", "20ms", f"{name}:up", "20ms"]
        self.show_steps()

    # kayıt
    def toggle_recording(self):
        self.recording = not self.recording
        self.window.capture_keys(self.on_key if self.recording else None)
        self.record_button.set_label("Kaydı bitir" if self.recording else "Kaydı başlat")
        if self.recording:
            self.words, self.held = [], []
        else:
            for name in reversed(self.held):                      # basılı kalan tuş kalmasın
                self.words += [f"{name}:up", "20ms"]
        self.show_steps()

    def on_key(self, code, down):
        name, now = layout.EVDEV_NAMES.get(code), time.monotonic()
        if name is None or down == (name in self.held):           # tanınmayan tuş, otomatik yineleme ya da kayıttan önce basılmış tuş
            return
        self.held.append(name) if down else self.held.remove(name)
        if self.words:
            self.words[-1] = f"{max(1, min(65535, round((now - self.last) * 1000)))}ms"
        self.last = now
        self.words += [f"{name}:{'down' if down else 'up'}", "20ms"]
        self.show_steps()

    def save(self):
        if not self.words:
            return self.erase()
        if self.edit(core.set_macro, self.number.get_value(), self.words):
            self.load()

    def erase(self):
        if self.edit(core.clear_macro, self.number.get_value()):
            self.load()

    def bind(self):
        mode, layer = self.mode.get_value(), self.layer.get_value()
        how = {"count": round(self.count.get_value())} if mode == "count" else {"mode": mode}
        self.window.edit_each([(core.bind_macro, (name, self.number.get_value()), how | {"layer": layer}) for name in self.names()])

    def unbind(self):
        self.window.edit_each([(core.unbind_macro, (name,), {"layer": self.layer.get_value()}) for name in self.names()])

    def leave(self):
        if self.recording:
            self.toggle_recording()


class TestPage(Page):
    title, icon = "Canlı test", "utilities-system-monitor-symbolic"

    def __init__(self, window):
        super().__init__(window)
        self.stop, self.depth, self.deepest = None, {}, {}
        self.button = button("Testi başlat", self.toggle, "suggested-action", "pill")
        self.row = action_row("Tuş derinliği", "Hiçbir ayar yazılmaz. Test sırasında basılan tuşlar bu pencerede başka bir iş yapmaz.", self.button)
        self.last = action_row("Son tuş", "—")
        self.add(group("Canlı derinlik testi", "", self.row, self.last))

    def hint(self, slot):
        return layout.number(self.deepest[slot], 2) if slot in self.deepest else ""

    def level(self, slot):
        return self.depth.get(slot, 0) / self.state.info["max_travel_mm"]

    def toggle(self):
        if self.stop:
            self.stop()
            return
        self.depth, self.deepest = {}, {}
        self.stop = self.window.backend.measure(core.TRAVEL_TEST, core.TravelMeter(self.state.info["step_mm"]), self.on_samples, self.on_end)
        self.window.set_measuring(True)
        self.button.set_label("Testi bitir")
        self.window.show_keyboard()

    def on_samples(self, samples):
        for _, slot, mm in samples:
            self.depth[slot] = mm
            self.deepest[slot] = max(mm, self.deepest.get(slot, 0))
        self.last.set_title("Son tuş: " + layout.label(self.state.names.get(slot, f"slot {slot}")))
        self.last.set_subtitle(f"{layout.number(mm, 3)} mm, en derin {layout.number(self.deepest[slot], 3)} mm")
        self.window.keyboard.queue_draw()

    def on_end(self, error):
        self.stop, self.depth = None, {}
        self.window.set_measuring(False)
        self.button.set_label("Testi başlat")
        self.window.keyboard.queue_draw()
        if error:
            self.window.toast(error)

    def leave(self):
        if self.stop:
            self.stop()


class DevicePage(Page):
    title, icon = "Cihaz", "emblem-system-symbolic"

    def __init__(self, window):
        super().__init__(window)
        titles = {"winlock": "Win kilidi", "6kro": "6 tuş sınırı (6KRO)", "wasd-swap": "WASD ↔ ok tuşları", "mac": "Mac düzeni", "light-speed": "Işık hızı modu",
                  "anti-mistouch": "Yanlış basma koruması", "combo-boost": "Seri basma iyileştirmesi"}
        self.options = {name: ToggleRow(titles[name], lambda on, name=name: self.edit(core.set_option, name, "on" if on else "off"),
                                        "" if text.lower() == titles[name].lower() else text[0].upper() + text[1:]) for name, (_, text) in core.OPTIONS.items()}
        self.light_off = SliderRow("Işığı kapat", 1, 120, 1, lambda v: self.edit(core.set_option, "light-off", str(round(v))), "Bu kadar süre basılmazsa", 0, "dk")
        self.polling = ChoiceRow("Polling rate", [(r, r.upper().replace("K", " kHz")) for r in reversed(core.POLLING)], lambda v: self.edit(core.set_polling, v))
        self.add(group("Ayarlar", "", self.polling, self.light_off, *self.options.values()))

        reset = group("Varsayılana dön", "Fabrika değerleri taslağa yazılır; “Uygula” demeden klavye değişmez. Özel tuş renkleri kalır.")
        for part, text in core.RESETS.items():
            reset.add(action_row(text[0].upper() + text[1:], "", button("Varsayılana dön", lambda part=part: self.edit(core.reset_settings, [part]))))
        self.add(reset)

        self.stop, self.done, self.adc = None, set(), {}
        self.calibrate_button = button("Kalibre et…", self.toggle_calibration)
        self.calibrate_row = action_row("Manyetik switch kalibrasyonu", "Switch değiştirdiyseniz ya da derinlik yanlış ölçülüyorsa. Geri alınamaz.", self.calibrate_button)
        self.progress = Gtk.ProgressBar(show_text=True, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12, visible=False)
        self.add(group("Kalibrasyon", "", self.calibrate_row, Adw.PreferencesRow(child=self.progress, activatable=False)))
        self.about = {name: action_row(text, "") for name, text in (("name", "Model"), ("firmware", "Firmware"), ("travel", "En fazla hareket"), ("path", "Aygıt"))}
        self.add(group("Bilgi", "", *self.about.values()))

    def refresh(self):
        function, info = self.state.area("function"), self.state.info
        for name, row in self.options.items():
            row.set_value(core.option_value(function, name) == "on")
        minutes = int(core.option_value(function, "light-off"))
        self.light_off.adjustment.set_upper(max(120, minutes))    # sürgü kısa kalsın ama kayıtlı değeri kırpmasın
        self.light_off.set_value(minutes)
        self.polling.set_value(next((r for r, v in core.POLLING.items() if v == function[core.POLLING_BYTE]), None))
        for name, text in (("name", self.state.name), ("firmware", info["firmware"]), ("travel", f"{info['max_travel_mm']} mm".replace(".", ",")), ("path", self.state.path)):
            self.about[name].set_subtitle(text)

    def fill(self, slot):
        return (0.18, 0.63, 0.35) if self.stop and slot in self.done else None

    def toggle_calibration(self):
        if self.stop:
            return ask(self.window, "Kalibrasyon yarıda kesilsin mi?", f"{len(self.state.names) - len(self.done)} tuş kaldı. Tamamlanmayan tuşlar yanlış algılanabilir.",
                       "Yarıda kes", lambda: self.stop and self.stop(), destructive=True)
        dialog = ask(self.window, "Kalibrasyon geri alınamaz",
                     "Klavyenin sakladığı ölçüm değerleri değişir. Eski değerler okunamadığı için yedeklenemez; yarım kalırsa bazı tuşlar yanlış algılanabilir.\n\n"
                     "Her tuşu sonuna kadar basın, dipte bekletin, yeşile dönünce bırakın. Her tuş için 2-3 kez yineleyin.",
                     "Kalibrasyonu başlat", self.start_calibration, destructive=True)
        sure = Gtk.CheckButton(label="Geri alınamayacağını anladım")
        dialog.set_extra_child(sure)
        dialog.set_response_enabled("yes", False)
        sure.connect("toggled", lambda b: dialog.set_response_enabled("yes", b.get_active()))
        return dialog

    def start_calibration(self):
        self.done, self.adc = set(), {}
        self.stop = self.window.backend.measure(core.CALIBRATION, core.CalibrationMeter(), self.on_samples, self.on_end)
        self.window.set_measuring(True)
        self.calibrate_button.set_label("Yarıda kes")
        self.progress.set_visible(True)
        self.show_progress()
        self.window.show_keyboard()

    def show_progress(self):
        self.progress.set_fraction(len(self.done) / len(self.state.names))
        self.progress.set_text(f"{len(self.done)} / {len(self.state.names)} tuş tamam")

    def on_samples(self, samples):
        self.done |= {slot for kind, slot, _ in samples if kind == "done" and slot in self.state.names}
        self.show_progress()
        self.window.keyboard.queue_draw()
        if len(self.done) == len(self.state.names) and self.stop:
            self.stop()

    def on_end(self, error):
        complete = len(self.done) == len(self.state.names)
        self.stop = None
        self.window.set_measuring(False)
        self.calibrate_button.set_label("Kalibre et…")
        self.progress.set_visible(False)
        self.window.toast(error or ("Kalibrasyon tamamlandı" if complete else f"Kalibrasyon yarıda kaldı: {len(self.done)} tuş tamam"))
        self.window.show_keyboard()

    def leave(self):
        self.light_off.flush()
        if self.stop:
            self.stop()


class BackupsPage(Page):
    title, icon = "Yedekler", "document-open-recent-symbolic"
    uses_keyboard = False
    SHOWN = 40
    AREA_NAMES = {"function": "ışık ve cihaz", "travel": "tetikleme", "colors": "tuş renkleri", "advanced": "gelişmiş tuşlar", "macros": "makrolar",
                  "keys": "tuşlar", "fn_keys": "Fn katmanı", "profile": "profil"}

    def __init__(self, window):
        super().__init__(window)
        self.list, self.rows, self.shown = group("Yedekler", ""), [], None
        self.add(self.list)

    def refresh(self):
        listed = core.list_backups(self.window.backend.backups)
        now = ([b.id for b in listed], dict(self.state.draft.original))
        if now == self.shown:
            return
        self.shown = now
        for row in self.rows:
            self.list.remove(row)
        self.rows = []
        self.list.set_description(f"Her yazmadan önce alınır: {self.window.backend.backups}" + (f". Son {self.SHOWN} tanesi gösteriliyor." if len(listed) > self.SHOWN else ""))
        for b in listed[:self.SHOWN]:
            restore = button("Geri yükle", lambda b=b: self.restore(b))
            try:
                count = sum(len(core.changes(old, new)) for _, old, new in core.load_backup(self.state.draft, self.state.info, b))
                text = f"şimdikinden {count} byte farklı" if count else "şimdikiyle aynı"
                restore.set_sensitive(count > 0 and b.profile in (None, self.state.profile) or count > 0 and "profile" in b.files)
            except core.ProtocolError as e:
                text = str(e)
                restore.set_sensitive(False)
            d = b.id
            row = action_row(f"{d[6:8]}.{d[4:6]}.{d[:4]} {d[9:11]}:{d[11:13]}:{d[13:15]}",
                             f"Profil {b.profile or '?'} · " + ", ".join(self.AREA_NAMES[n] for n in core.AREAS if n in b.files) + f" · {text}", restore)
            self.rows.append(row)
            self.list.add(row)

    def restore(self, backup):
        if self.state.draft.changes():
            return self.window.toast("Önce bekleyen değişiklikleri uygulayın ya da vazgeçin")
        ask(self.window, "Yedek geri yüklensin mi?", "Hemen klavyeye yazılır. Şimdiki hâl de yedeklenir, yani bu da geri alınabilir.", "Geri yükle",
            lambda: self.window.run(lambda done: self.window.backend.restore(self.state, backup.id, done), "Yedek geri yüklendi", reload=True))


PAGES = (KeysPage, TravelPage, AdvancedPage, LightPage, MacrosPage, TestPage, DevicePage, BackupsPage)
