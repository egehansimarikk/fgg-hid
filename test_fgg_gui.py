"""Arayüz testleri: python3 -m unittest

Pencere testleri yalnız FGG_GUI_TEST=1 iken çalışır; ./gui_tests.sh onları görünmez bir ekranda başlatır.
"""
import os
import pathlib
import tempfile
import threading
import time
import unittest
import warnings
import unittest.mock

import fgg_hid as f
from fgg_gui import backend, layout
from test_fgg_hid import A, CAPS, D, INFO, FakeKeyboard


class GuiKeyboard(FakeKeyboard):
    """Bütün fiziksel tuşları olan sahte klavye; Backend'in beklediği gibi with ile açılır ve cihaz bilgisi verir."""
    name, path = "MAD 60 V2", b"/dev/sahte"
    SLOTS = dict(enumerate("esc 1 2 3 4 5 6 7 8 9 0 - = backspace tab q w e r t y u i o p [ ] \\ caps a s d f g h j k l ; '".split())) | {
        41: "enter", 42: "lshift", **dict(enumerate("z x c v b n m , . /".split(), 44)), 54: "rshift",
        56: "lctrl", 57: "lwin", 58: "lalt", 62: "space", 66: "ralt", 67: "menu", 68: "rctrl"}

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        for area in (0x16, 0x17):
            for slot, name in self.SLOTS.items():
                self.areas[area][slot * 3:slot * 3 + 3] = f.parse_action(name)
        # INFO ile aynı değerler: 0,001 mm adım, 128 slot
        words = {2: f.PID, 17: 3400, 19: 3400, 21: 100, 23: 3000, 25: 1, 27: 1000, 29: 1500, 31: 1500, 37: 1000, 39: 1000, 41: 300, 45: 100}
        d = bytearray(64)
        for i, n in words.items():
            d[i:i + 2] = n.to_bytes(2, "little")
        d[4:9] = bytes((128, 8, 61, 128, 16))
        d[10:14], d[16], d[43], d[44], d[47] = bytes((0x19, 1, 4, 4)), 0x81, 1, 12, 64
        self.areas[0x12] = d

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class Layout(unittest.TestCase):
    def test_every_physical_key_has_one_place(self):
        kb = GuiKeyboard()
        names = set(f.slot_names(kb, INFO).values())
        self.assertEqual(len(layout.KEYS), 61)
        self.assertEqual({k.name for k in layout.KEYS}, names)

    def test_keys_fill_a_60_percent_plate_without_overlap(self):
        for row in range(5):
            keys = [k for k in layout.KEYS if k.y == row]
            self.assertEqual(keys[0].x, 0)
            for left, right in zip(keys, keys[1:]):
                self.assertEqual(left.x + left.width, right.x)
            self.assertEqual(keys[-1].x + keys[-1].width, layout.WIDTH)

    def test_recorded_scan_codes_have_macro_names(self):
        for code, name in ((30, "a"), (28, "enter"), (125, "lwin"), (40, "'"), (111, "delete"), (86, "iso")):
            self.assertEqual(layout.EVDEV_NAMES[code], name)
        self.assertLessEqual(set(layout.EVDEV_NAMES.values()), set(f.KEYS))
        self.assertEqual(len(set(layout.EVDEV_NAMES.values())), len(layout.EVDEV_NAMES))


    def test_key_hints_are_short(self):
        for code, text in (("700106", "Ctrl+C"), ("500002", "M1"), ("830000", "SOCD"), ("20e900", "Ses aç"), ("100029", "Esc"), ("100100", "Ctrl")):
            self.assertEqual(layout.short(bytes.fromhex(code)), text)


class Cells(unittest.TestCase):
    def test_dks_cells_and_spans_are_the_same_thing(self):
        for spans, points, links in (([(1, 4)], [1, 1, 1, 1], [1, 1, 1]), ([(2, 3)], [0, 1, 1, 0], [0, 1, 0]),
                                     ([(1, 1), (3, 3)], [1, 0, 1, 0], [0, 0, 0]), ([(1, 2), (4, 4)], [1, 1, 0, 1], [1, 0, 0]), ([], [0] * 4, [0] * 3)):
            self.assertEqual(backend.dks_spans(points, links), spans)
            self.assertEqual(backend.dks_cells(spans), (points, links))


class FitTravel(unittest.TestCase):
    NOW = {"press": 1.6, "release": 1.2, "rt": False, "rt_press": 1.0, "rt_release": 1.0, "bottom_dead": 0.1, "switch": 1, "top_dead": 0.1}

    def fit(self, **change):
        return backend.fit_travel(self.NOW, change, INFO, 0.02)

    def test_dependent_values_follow_the_moved_one(self):
        self.assertEqual(self.fit(press=1.0), {"press": 1.0, "release": 1.0})
        self.assertEqual(self.fit(press=2.0), {"press": 2.0})
        self.assertEqual(self.fit(release=2.0), {"release": 1.6})
        self.assertEqual(self.fit(press=3.4), {"press": 3.3})
        self.assertEqual(self.fit(rt_press=0.013), {"rt_press": 0.02})
        self.assertEqual(self.fit(rt=True), {"rt": True})

    def test_every_result_is_accepted_by_the_core(self):
        slot = f.default_travel_slot(INFO)
        now = f.parse_travel_slot(slot, 0.001)
        for name, top in (("press", 3.4), ("release", 3.4), ("rt_press", 3.0), ("rt_release", 3.0), ("bottom_dead", 1.0), ("top_dead", 1.0)):
            for i in range(35):
                f.travel_patch(slot, INFO, 0.02, **backend.fit_travel(now, {name: top * i / 34}, INFO, 0.02))


class BackendThread(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.backups = pathlib.Path(tmp.name) / "yedek"
        self.kb = GuiKeyboard()
        self.backend = backend.Backend(opener=lambda: self.kb, backups=self.backups, post=lambda call, *args: call(*args))
        self.addCleanup(self.backend.close)

    def wait(self, start):
        """start(done) çağrısının (sonuç, hata) yanıtını bekler."""
        got, ready = [], threading.Event()
        start(lambda *result: (got.append(result), ready.set()))
        self.assertTrue(ready.wait(5), "yanıt gelmedi")
        return got[0]

    def load(self):
        state, error = self.wait(self.backend.load)
        self.assertIsNone(error)
        return state

    def test_load_edit_apply(self):
        state = self.load()
        self.assertEqual((state.info["firmware"], state.profile, state.names[CAPS]), ("1.19", 1, "caps"))
        self.assertIsNone(state.edit(f.set_keys, {"caps": "esc"}))
        self.assertEqual(self.kb.frames, [])
        result, error = self.wait(lambda done: self.backend.apply(state, done))
        self.assertEqual((error, result.written, self.kb.areas[0x17][CAPS * 3 + 2]), (None, True, 0x29))

    def test_refused_edit_returns_the_reason_and_changes_nothing(self):
        state = self.load()
        self.assertIn("Fn", state.edit(f.set_keys, {"fn": "a"}))
        self.assertEqual(state.draft.changes(), [])

    def test_travel_edit_covers_every_selected_key(self):
        state = self.load()
        self.assertIsNone(state.edit_travel([A, D], {"press": 1.0}))
        self.assertEqual([state.travel(s)["press"] for s in (A, D, CAPS)], [1.0, 1.0, 1.6])
        self.assertEqual(state.travel(A)["release"], 1.0)

    def test_errors_reach_the_window(self):
        self.backend.opener = lambda: (_ for _ in ()).throw(f.ProtocolError("klavye yok"))
        self.assertEqual(self.wait(self.backend.load), (None, "klavye yok"))

    def test_measuring_ends_on_request_and_leaves_the_mode(self):
        samples, started = [], threading.Event()
        self.kb.lib = None
        self.kb.read_event = lambda timeout: (started.set(), (CAPS, 0x41))[1]
        ended = threading.Event()
        stop = self.backend.measure(f.TRAVEL_TEST, f.TravelMeter(0.001), samples.extend, lambda error: ended.set())
        self.assertTrue(started.wait(5))
        stop()
        self.assertTrue(ended.wait(5))
        self.assertEqual(self.kb.modes[-1], (0x36, b"\0"))
        self.assertIn(("travel", CAPS, 0.065), samples)


@unittest.skipUnless(os.environ.get("FGG_GUI_TEST"), "görünmez ekran ister: ./gui_tests.sh")
class WindowTest(unittest.TestCase):
    """Gerçek pencere, sahte klavye. Düğmelere ve satırlara kullanıcı gibi dokunur."""

    @classmethod
    def setUpClass(cls):
        from gi.repository import GLib
        from fgg_gui import window
        cls.loop, cls.window_module = GLib.MainContext.default(), window
        cls.glib = GLib
        cls.app = window.Application()
        cls.app.register(None)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        warnings.filterwarnings("ignore", category=DeprecationWarning, module="gi.events")     # PyGObject'in kendi uyarısı, her turda
        self.kb = GuiKeyboard()
        self.backend = backend.Backend(self.glib.idle_add, opener=lambda: self.kb, backups=pathlib.Path(tmp.name) / "yedek")
        self.window = self.window_module.Window(self.app, self.backend)
        self.window.present()
        self.addCleanup(self.finish)
        self.until(lambda: self.window.state and not self.window.busy)

    def finish(self):
        self.window.closing = True
        self.window.close()
        self.backend.close()
        self.settle()

    def turn(self):
        if not self.loop.iteration(False):
            time.sleep(0.001)

    def settle(self, seconds=0.05):
        end = time.monotonic() + seconds
        while time.monotonic() < end or self.loop.pending():
            self.turn()

    def until(self, done, seconds=5):
        end = time.monotonic() + seconds
        while not done():
            self.assertLess(time.monotonic(), end, "beklenen olmadı")
            self.turn()

    def open(self, title):
        i = next(i for i, p in enumerate(self.window.pages) if p.title == title)
        self.window.nav.select_row(self.window.nav.get_row_at_index(i))
        self.settle()
        return self.window.pages[i]

    def select(self, *names):
        self.window.keyboard.select([self.window.state.slots[n] for n in names])

    def apply(self):
        self.window.apply()
        self.until(lambda: not self.window.busy)
        self.assertEqual(self.window.state.draft.changes(), [])

    def toast_free(self, call):
        """call sırasında hata bildirimi çıkmamalı."""
        said = []
        self.window.toast = said.append
        call()
        self.assertEqual(said, [])

    def test_every_page_opens_with_and_without_a_selection(self):
        for names in ((), ("caps",), ("a", "d"), ("fn",), tuple(self.window.state.slots)):
            for page in self.window.pages:
                self.open(page.title)
                self.select(*names)
                self.settle(0.01)
                self.assertIs(self.window.page, page)

    def test_every_page_fits_a_narrow_tile(self):
        from gi.repository import Gtk
        self.window.set_default_size(420, 700)
        self.settle(0.3)
        self.window.split.set_show_content(True)
        for page in self.window.pages:
            self.open(page.title)
            self.select("w")
            for kind in getattr(page, "KINDS", [None]):
                if kind:
                    page.kind.set_active_name(kind[0])
                self.settle(0.05)
                with self.subTest(page.title, kind=kind):
                    self.assertLessEqual(self.window.body.measure(Gtk.Orientation.HORIZONTAL, -1)[0], 420)

    def test_map_a_key_and_apply(self):
        page = self.open("Tuşlar")
        self.select("caps")
        page.modifiers[0][1].set_active(True)
        page.key.set_value("c")
        self.toast_free(page.assign_key)
        self.assertTrue(self.window.body.get_reveal_bottom_bars())
        self.assertEqual(self.kb.frames, [])
        self.apply()
        self.assertEqual(self.kb.areas[0x17][CAPS * 3:CAPS * 3 + 3].hex(), "700106")
        page.layer.set_active_name("fn")
        page.assign("vol+")
        self.apply()
        self.assertEqual(self.kb.areas[0x33][CAPS * 3:CAPS * 3 + 3].hex(), "20e900")

    def test_travel_slider_and_switch(self):
        page = self.open("Tetikleme")
        self.select("a", "d")
        page.rows["press"].adjustment.set_value(1.0)
        page.leave()
        page.rows["rt"].set_active(True)
        self.apply()
        for slot in (A, D):
            t = f.parse_travel_slot(self.kb.areas[0x38][slot * 12:slot * 12 + 12], 0.001)
            self.assertEqual((t["press"], t["release"], t["rt"]), (1.0, 1.0, True))

    def test_slider_moved_just_before_selecting_another_key_stays_with_the_first(self):
        page = self.open("Tetikleme")
        self.select("a")
        page.rows["press"].adjustment.set_value(1.0)
        self.select("d")
        self.settle(0.3)
        self.assertEqual([self.window.state.travel(s)["press"] for s in (A, D)], [1.0, 1.6])

    def test_advanced_kinds(self):
        page = self.open("Gelişmiş")
        self.select("caps")
        for kind, first in (("MT", 0x81), ("TGL", 0x82), ("END", 0x85), ("DKS", 0x80)):
            page.kind.set_active_name(kind)
            self.toast_free(page.save)
            self.assertEqual(self.window.state.triplet(CAPS)[0], first)
        self.assertEqual(page.dks.get_outputs(), [("caps", [(1, 4)])])
        page.clear()
        self.select("a", "d")
        page.kind.set_active_name("SOCD")
        self.toast_free(page.save)
        self.apply()
        self.assertEqual(self.kb.areas[0x3A][:8].hex(), "83061d01041f0107")

    def test_record_edit_and_bind_a_macro(self):
        page = self.open("Makrolar")
        self.select("caps")
        page.toggle_recording()
        for code, down in ((29, True), (46, True), (46, True), (46, False), (29, False)):      # Ctrl+C, biri otomatik yineleme
            self.assertTrue(self.window._key(code + 8, down))
        page.toggle_recording()
        self.assertEqual(page.words[::2], ["lctrl:down", "c:down", "c:up", "lctrl:up"])
        self.assertFalse(self.window._key(46 + 8, True))
        page.set_delay(0, 75)
        self.toast_free(page.save)
        self.toast_free(page.bind)
        self.apply()
        events = f.parse_macros(self.kb.areas[0x1B])[0]
        self.assertEqual((events[0], len(events)), ((75, 1, 0x82), 4))
        self.assertEqual(self.kb.areas[0x17][CAPS * 3], 0x50)

    def test_light_and_key_colors(self):
        page = self.open("Işık")
        page.brightness.adjustment.set_value(1)
        page.leave()
        page.rainbow.set_active(False)
        self.select("caps")
        page.paint_keys("112233")
        self.apply()
        self.assertEqual((self.kb.areas[0x14][2], self.kb.areas[0x14][5], self.kb.areas[0x19][CAPS * 3:CAPS * 3 + 3].hex()), (1, 0, "112233"))

    def test_live_test_shows_depth_and_leaves_the_mode(self):
        page = self.open("Canlı test")
        self.kb.read_event = lambda timeout: time.sleep(0.002) or (CAPS, 0x60)
        page.toggle()
        self.until(lambda: CAPS in page.deepest)
        self.assertGreater(page.level(CAPS), 0)
        self.assertFalse(self.window.nav.get_sensitive())
        page.toggle()
        self.until(lambda: not self.window.measuring)
        self.assertEqual(self.kb.modes[-1], (0x36, b"\0"))

    def test_calibration_needs_consent_and_ends_by_itself(self):
        page = self.open("Cihaz")
        dialog = page.toggle_calibration()
        self.assertFalse(dialog.get_response_enabled("yes"))
        dialog.force_close()
        self.assertEqual(self.kb.modes, [])
        done = iter(self.window.state.names)
        self.kb.read_event = lambda timeout: (slot, 0x24) if (slot := next(done, None)) is not None else time.sleep(0.002)
        page.start_calibration()
        self.until(lambda: not self.window.measuring)
        self.assertEqual((len(page.done), self.kb.modes), (61, [(0x37, b"\1"), (0x37, b"\0")]))

    def test_option_reset_and_restore(self):
        page = self.open("Cihaz")
        before = self.kb.snapshot()
        page.options["mac"].set_active(not page.options["mac"].get_active())
        self.apply()
        self.toast_free(lambda: self.window.edit(f.reset_settings, ["all"]))
        self.window.discard()
        page = self.open("Yedekler")
        self.assertEqual(len(page.rows), 1)
        backup = f.list_backups(self.backend.backups)[0]
        self.window.run(lambda done: self.backend.restore(self.window.state, backup.id, done), reload=True)
        self.until(lambda: not self.window.busy)
        self.assertEqual(self.kb.snapshot(), before)

    def test_refused_edit_is_explained(self):
        said = []
        self.window.toast = said.append
        self.open("Tuşlar")
        self.select("fn")
        self.window.page.assign("esc")
        self.assertIn("Fn", said[0])

    def test_lost_keyboard_is_reported(self):
        self.backend.opener = lambda: (_ for _ in ()).throw(f.ProtocolError("klavye yok"))
        self.window.reload()
        self.until(lambda: not self.window.busy)
        self.assertEqual(self.window.root.get_visible_child_name(), "problem")


if __name__ == "__main__":
    unittest.main()
