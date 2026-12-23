"""Ana pencere: kenar çubuğu, klavye görseli, sayfalar ve bekleyen değişiklikler çubuğu."""
import signal

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .backend import Backend  # noqa: E402
from .keyboard import KeyboardView  # noqa: E402
from .pages import PAGES  # noqa: E402
from .widgets import ask, button, descendants  # noqa: E402

APP_ID = "io.github.egehansimarikk.fgg-hid"
CSS = """
.pill-small { border-radius: 999px; padding: 4px 12px; }
.keyboard-plate { padding: 14px; border-radius: 16px; background: alpha(currentColor, 0.04); }
"""


class Window(Adw.ApplicationWindow):
    def __init__(self, app, backend):
        super().__init__(application=app, title="fgg-hid", default_width=1120, default_height=820, width_request=380, height_request=420)
        self.backend, self.state, self.busy, self.measuring, self.on_key = backend, None, False, False, None
        self.closing = False

        self.keyboard = KeyboardView()
        self.keyboard.connect("selection-changing", lambda *_: self.page.leave() if not self.measuring and self.on_key is None else None)
        self.keyboard.connect("selection-changed", lambda *_: self.refresh())
        self.plate = Gtk.Box(css_classes=["keyboard-plate"], margin_start=18, margin_end=18, margin_top=6, margin_bottom=12)
        self.plate.append(self.keyboard)
        self.pages = [page(self) for page in PAGES]
        self.stack = Gtk.Stack(vexpand=True, hhomogeneous=False, vhomogeneous=False)
        self.nav = Gtk.ListBox(css_classes=["navigation-sidebar"])
        for page in self.pages:
            self.stack.add_named(page, page.title)
            box = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=4)
            box.append(Gtk.Image(icon_name=page.icon))
            box.append(Gtk.Label(label=page.title, xalign=0))
            self.nav.append(box)
        self.nav.connect("row-selected", self._navigate)

        self.profile = Gtk.DropDown.new_from_strings(["Profil 1", "Profil 2", "Profil 3"])
        self.profile.set_tooltip_text("Klavyenin profili; değişince hemen geçerli olur")
        self.profile_quiet = False
        self.profile.connect("notify::selected", self._profile_picked)
        self.reload_button = button("Yenile", self.reload, icon="view-refresh-symbolic", tooltip="Klavyeden yeniden oku")
        header = Adw.HeaderBar()
        header.pack_start(self.profile)
        header.pack_end(self.reload_button)

        self.pending = Gtk.Label(xalign=0, hexpand=True, ellipsize=3)
        self.discard_button = button("Vazgeç", self.discard)
        self.apply_button = button("Uygula", self.apply, "suggested-action")
        bar = Gtk.Box(spacing=8, margin_top=8, margin_bottom=8, margin_start=18, margin_end=18)
        for widget in (self.pending, self.discard_button, self.apply_button):
            bar.append(widget)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        column.append(self.plate)
        column.append(self.stack)
        self.body = Adw.ToolbarView(content=column)
        self.body.add_top_bar(header)
        self.body.add_bottom_bar(bar)
        self.body.set_reveal_bottom_bars(False)

        side = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=self.nav, hscrollbar_policy=Gtk.PolicyType.NEVER))
        side.add_top_bar(Adw.HeaderBar())
        self.split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage(child=side, title="fgg-hid"), content=Adw.NavigationPage(child=self.body, title="Ayarlar"),
                                             min_sidebar_width=170, max_sidebar_width=210)
        self.nav.connect("row-activated", lambda *_: self.split.set_show_content(True))

        self.retry = button("Yeniden dene", self.reload, "pill", "suggested-action")
        self.retry.set_halign(Gtk.Align.CENTER)
        self.problem = Adw.StatusPage(icon_name="input-keyboard-symbolic", title="Klavye okunuyor…", child=self.retry)
        problem_view = Adw.ToolbarView(content=self.problem)
        problem_view.add_top_bar(Adw.HeaderBar())
        self.root = Gtk.Stack()
        self.root.add_named(problem_view, "problem")
        self.root.add_named(self.split, "main")
        self.toasts = Adw.ToastOverlay(child=self.root)
        self.set_content(self.toasts)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 780sp"))
        narrow.add_setter(self.split, "collapsed", True)
        narrow.add_setter(self.keyboard, "content-height", 150)
        for scale in descendants(self.stack, Gtk.Scale):
            narrow.add_setter(scale, "width-request", 60)
        self.add_breakpoint(narrow)

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, _v, code, _s: self._key(code, True))
        keys.connect("key-released", lambda _c, _v, code, _s: self._key(code, False))
        self.add_controller(keys)
        self.connect("notify::is-active", lambda *_: self._activated())
        self.connect("close-request", self._close)
        self.nav.select_row(self.nav.get_row_at_index(0))
        self.reload()

    # ------------------------------------------------------------ durum

    @property
    def page(self):
        return self.pages[self.nav.get_selected_row().get_index()]

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=5))

    def refresh(self):
        if self.state is None:
            return
        self.page.refresh()
        self.show_keyboard()
        changes = self.state.draft.changes()
        self.body.set_reveal_bottom_bars(bool(changes))
        names = PAGES[-1].AREA_NAMES
        self.pending.set_label("Klavyeye yazılmayı bekliyor: " + ", ".join(names[name] for name, _, _ in changes))
        self._enable()

    def show_keyboard(self):
        page = self.page
        self.plate.set_visible(page.uses_keyboard)
        self.keyboard.display(self.state.slots, page.hint, page.fill, page.level)

    def _enable(self):
        free = not self.busy and not self.measuring
        for widget in (self.nav, self.profile, self.reload_button, self.apply_button, self.discard_button):
            widget.set_sensitive(free)
        self.stack.set_sensitive(not self.busy)

    def _navigate(self, _list, row):
        if row is None:
            return
        for page in self.pages:
            if page is not self.pages[row.get_index()] and self.state:
                page.leave()
        self.stack.set_visible_child(self.page)
        self.split.get_content().set_title(self.page.title)
        self.refresh()

    # ------------------------------------------------------------ taslak

    def edit(self, setter, *args, **kwargs):
        return self._edited(self.state.edit(setter, *args, **kwargs))

    def edit_each(self, calls):
        """[(set_*, args, kwargs), ...]: hepsi olur ya da hiçbiri."""
        before = dict(self.state.draft.data)
        for setter, args, kwargs in calls:
            if error := self.state.edit(setter, *args, **kwargs):
                self.state.draft.data = before
                return self._edited(error)
        return self._edited(None)

    def edit_travel(self, slots, change):
        return self._edited(self.state.edit_travel(slots, change))

    def _edited(self, error):
        if error:
            self.toast(error)
        self.refresh()
        return error is None

    def discard(self):
        self.state.draft.revert()
        self.refresh()

    # ------------------------------------------------------------ klavye işleri

    def run(self, start, success=None, reload=False):
        """start(done) bir backend işidir; bitene kadar düğmeler kapalı kalır."""
        def done(_result, error):
            self.busy = False
            if error:
                self.toast(error)
            elif success:
                self.toast(success)
            if reload:
                self.reload()
            else:
                self.refresh()

        self.busy = True
        self._enable()
        start(done)

    def apply(self):
        self.page.leave()
        self.run(lambda done: self.backend.apply(self.state, done), "Klavyeye yazıldı ve doğrulandı")

    def reload(self):
        if self.busy or self.measuring:
            return
        if self.state and self.state.draft.changes():
            ask(self, "Değişiklikler silinsin mi?", "Klavyeye yazılmamış değişiklikler var. Yenileyince kaybolurlar.", "Sil ve yenile",
                lambda: (self.state.draft.revert(), self.reload()), destructive=True)
            return
        self.busy = True
        self.retry.set_sensitive(False)
        self._enable()
        self.backend.load(self._loaded)

    def _loaded(self, state, error):
        self.busy = False
        self.retry.set_sensitive(True)
        if error:
            self.state = None
            self.problem.set_title("Klavyeye ulaşılamadı")
            self.problem.set_description(GLib.markup_escape_text(error + "\n\nKablonun takılı olduğundan ve ./install.sh ile udev kuralının kurulduğundan emin olun."))
            self.root.set_visible_child_name("problem")
            return
        self.state = state
        self.profile_quiet = True
        self.profile.set_selected(state.profile - 1)
        self.profile_quiet = False
        self.root.set_visible_child_name("main")
        self.refresh()

    def _profile_picked(self, *_):
        number = self.profile.get_selected() + 1
        if self.profile_quiet or self.state is None or number == self.state.profile:
            return

        def switch():
            self.state.draft.revert()
            self.run(lambda done: self.backend.set_profile(self.state, number, done), f"Profil {number} seçildi", reload=True)

        if not self.state.draft.changes():
            return switch()
        self.profile_quiet = True
        self.profile.set_selected(self.state.profile - 1)
        self.profile_quiet = False
        ask(self, "Değişiklikler silinsin mi?", "Bekleyen değişiklikler bu profil içindi; profil değişince kaybolurlar.", "Sil ve değiştir", switch, destructive=True)

    def _activated(self):
        """Pencereye dönünce Fn kısayollarıyla ya da CLI ile yapılan değişiklikleri al."""
        if self.is_active() and self.state and not self.state.draft.changes() and self.on_key is None and not self.get_visible_dialog():
            self.reload()

    # ------------------------------------------------------------ tuş yakalama

    def set_measuring(self, on):
        self.measuring = on
        self.capture_keys((lambda code, down: None) if on else None)
        self._enable()

    def capture_keys(self, callback):
        """callback(evdev kodu, basıldı mı) verildiği sürece hiçbir tuş pencerede başka iş yapmaz."""
        self.on_key = callback
        surface = self.get_surface()
        if isinstance(surface, Gdk.Toplevel):
            surface.inhibit_system_shortcuts(None) if callback else surface.restore_system_shortcuts()

    def _key(self, code, down):
        if self.on_key is None:
            return False
        self.on_key(code - 8, down)                               # GDK kodu = evdev kodu + 8
        return True

    # ------------------------------------------------------------ kapanış

    def _close(self, *_):
        if self.state and self.state.draft.changes() and not self.closing:
            def leave():
                self.closing = True
                self.close()
            ask(self, "Yazılmamış değişiklikler var", "Pencereyi kapatırsanız bekleyen değişiklikler kaybolur.", "Yine de kapat", leave, destructive=True)
            return True
        return False


class Application(Adw.Application):
    def __init__(self, backend=None):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.backend = backend

    def do_startup(self):
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        try:
            gi.require_version("GLibUnix", "2.0")
            from gi.repository import GLibUnix
            add = GLibUnix.signal_add
        except (ImportError, ValueError):                         # eski PyGObject
            add = GLib.unix_signal_add
        for number in (signal.SIGTERM, signal.SIGINT):            # ölçüm kipinden çıkılmadan ölmesin
            add(GLib.PRIORITY_HIGH, number, lambda: self.quit() or GLib.SOURCE_REMOVE)

    def do_activate(self):
        if self.backend is None:
            self.backend = Backend(GLib.idle_add)
        window = self.get_active_window() or Window(self, self.backend)
        window.present()

    def do_shutdown(self):
        if self.backend:
            self.backend.close()
        Adw.Application.do_shutdown(self)
