"""Yazma yolunun donanımsız testleri: python3 -m unittest"""
import collections
import ctypes
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import fgg_hid as f

FUNCTION = bytes.fromhex("0004030200" "01ff000000") + bytes(range(10, 58)) + bytes([5, 0, 0, 1, 1, 3])
DEFAULT_FUNCTION = bytes([0, 0, 4, 2]) + bytes(53) + bytes([1, 0, 0, 0, 1, 1, 3])      # byte 57: dynamic lighting
INFO = {"product_id": f.PID, "function_bytes": 64, "keymap_bytes": 384, "travel_bytes": 1536, "travel_slot_bytes": 12,
        "advanced_bytes": 1024, "macro_bytes": 2048, "light_level_max": 4, "light_speed_max": 4, "step_mm": 0.001,
        "actuation_range_mm": (0.1, 3.4), "rt_range_mm": (0.001, 3.0), "bottom_deadzone_max_mm": 1.0,
        "default_press_mm": 1.5, "default_release_mm": 1.5, "default_rt_enabled": False, "default_rt_press_mm": 1.0, "default_rt_release_mm": 1.0,
        "default_bottom_deadzone_mm": 0.3, "default_top_deadzone_mm": 0.1, "default_switch_type": 1}
EQUAL, CAPS, A, S, D, BLANK, SHIFT, COMMA, FN = 12, 28, 29, 30, 31, 40, 42, 51, 69
# press 1.6, release 1.2, RT kapalı 1.0/1.0, alt deadzone 0.1, switch 1, üst deadzone 0.1
SLOT = bytes.fromhex("4006 b004 e803 e803 6410 6400")


def keymap():
    m = bytearray(384)
    for slot, triplet in {CAPS: "100039", A: "100004", S: "100016", D: "100007", SHIFT: "100200", FN: "600100",
                          EQUAL: "10002e", COMMA: "100036", BLANK: "100000"}.items():
        m[slot * 3:slot * 3 + 3] = bytes.fromhex(triplet)
    return m


def fn_keymap():
    m = bytearray(384)
    for slot, triplet in {CAPS: "100039", A: "602200", S: "602c00", D: "600400", FN: "600100"}.items():
        m[slot * 3:slot * 3 + 3] = bytes.fromhex(triplet)
    return m


class FakeKeyboard(f.Keyboard):
    """Çerçeveleri hidapi yerine bellekteki alanlara uygular."""
    AREAS = {0x15: 0x14, 0x18: 0x17, 0x31: 0x30, 0x39: 0x38, 0x3B: 0x3A, 0x1A: 0x19, 0x1C: 0x1B, 0x34: 0x33}   # yazma -> okuma komutu

    def __init__(self, corrupt=None, fail_on=None):
        self.areas = {0x14: bytearray(FUNCTION), 0x16: keymap(), 0x17: keymap(), 0x30: bytearray(64),
                      0x38: bytearray(SLOT * 128), 0x3A: bytearray(1024), 0x19: bytearray(b"\x01\x02\x03" * 128),
                      0x1B: bytearray(2048), 0x32: fn_keymap(), 0x33: fn_keymap(),
                      0x23: bytearray(DEFAULT_FUNCTION), 0x35: bytearray([D, 0x60, 0x04, 0x00] + [0xFF] * 252)}
        self.modes, self.events = [], collections.deque()
        self.frames, self.corrupt, self.fail_on = [], corrupt, fail_on     # hatalar yalnız bir kez olur

    def _transact(self, frame, timeout):
        cmd, addr, length = frame[0], f.u16(frame, 1), frame[3]
        assert f.u16(frame, 4) == f.checksum(frame[:4] + frame[7:])
        if cmd in (0x36, 0x37):
            self.modes.append((cmd, frame[7:]))
            return bytes(f.CHUNK)
        area = self.areas[self.AREAS.get(cmd, cmd)]
        if cmd in self.AREAS:
            self.frames.append(frame)
            if cmd == self.fail_on:
                self.fail_on = None
                raise f.ProtocolError("zaman aşımı")
            area[addr:addr + length] = frame[7:7 + length]
            if self.corrupt and cmd == self.corrupt[0] and addr + length >= len(area):
                area[self.corrupt[1]] ^= 0xFF
                self.corrupt = None
        return bytes(area[addr:addr + length]).ljust(f.CHUNK, b"\0")

    def snapshot(self):
        return {k: bytes(v) for k, v in self.areas.items()}


class WriteCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.backups = pathlib.Path(tmp.name) / "yedek"
        self.kb = FakeKeyboard()

    def assertRefused(self, call, *args, **kwargs):
        """ProtocolError verir ve klavyeye hiçbir şey yazmaz."""
        with self.assertRaises(f.ProtocolError) as e:
            call(self.kb, INFO, *args, self.backups, **kwargs)
        self.assertEqual(self.kb.frames, [])
        return str(e.exception)


class SetLight(WriteCase):
    def set(self, kb, value, info=INFO, command="brightness"):
        return f.set_light(kb, info, command, str(value), self.backups)

    def changed(self, command, value):
        kb = FakeKeyboard()
        self.set(kb, value, command=command)
        return f.changes(FUNCTION, kb.areas[0x14])

    def test_brightness_changes_only_byte_2(self):
        self.assertEqual(self.changed("brightness", 1), [(2, 3, 1)])

    def test_effect_changes_only_byte_1(self):
        self.assertEqual(self.changed("effect", 18), [(1, 4, 18)])

    def test_higher_speed_is_a_lower_byte_3(self):
        self.assertEqual(self.changed("speed", 4), [(3, 2, 0)])
        self.assertEqual(self.changed("speed", 0), [(3, 2, 4)])

    def test_direction_changes_only_byte_4(self):
        self.assertEqual(self.changed("direction", "ccw"), [(4, 0, 1)])
        self.set(self.kb, "ccw", command="direction")
        self.set(self.kb, "cw", command="direction")
        self.assertEqual(self.kb.areas[0x14], FUNCTION)

    def test_trigger_color_changes_only_byte_10(self):
        self.assertEqual(self.changed("trigger-color", 3), [(10, 10, 3)])

    def test_color_sets_rgb_and_single_color_mode(self):
        self.assertEqual(self.changed("color", "#1060A0"), [(5, 1, 0), (6, 0xFF, 0x10), (7, 0, 0x60), (8, 0, 0xA0)])

    def test_rainbow_only_changes_color_mode(self):
        self.set(self.kb, "1060a0", command="color")
        before = self.kb.snapshot()[0x14]
        self.set(self.kb, "rainbow", command="color")
        self.assertEqual(f.changes(before, self.kb.areas[0x14]), [(5, 0, 1)])

    def test_bad_value_is_refused_before_writing(self):
        for command, value in (("brightness", "-1"), ("brightness", "5"), ("speed", "5"), ("effect", "19"), ("effect", "abc"),
                               ("direction", "2"), ("direction", "left"), ("direction", ""), ("trigger-color", "4"),
                               ("color", "fff"), ("color", "gg0000"), ("color", "+10000"), ("color", "ff 00 0")):
            with self.subTest(command=command, value=value):
                self.assertRefused(f.set_light, command, value)


class Commit(WriteCase):
    """Bütün yazma komutlarının ortak yolu: yedekle, yaz, geri oku, gerekirse geri al."""

    def brightness(self, kb, value=1, info=INFO):
        f.set_light(kb, info, "brightness", str(value), self.backups)

    def test_writes_whole_area_in_chunks(self):
        self.brightness(self.kb)
        self.assertEqual([(x[0], f.u16(x, 1), x[3], len(x)) for x in self.kb.frames], [(0x15, 0, 56, 63), (0x15, 56, 8, 15)])

    def test_same_value_sends_no_write(self):
        self.brightness(self.kb, 3)
        self.assertEqual(self.kb.frames, [])
        self.assertFalse(self.backups.exists())

    def test_untested_model_is_refused_before_writing(self):
        with self.assertRaises(f.ProtocolError):
            self.brightness(self.kb, info=INFO | {"product_id": 1})
        self.assertEqual(self.kb.frames, [])

    def test_backup_holds_previous_area(self):
        self.brightness(self.kb)
        [backup] = self.backups.iterdir()
        self.assertEqual(bytes.fromhex(backup.read_text()), FUNCTION)

    def test_writes_in_the_same_second_keep_separate_backups(self):
        for level in (1, 2, 4):
            self.brightness(self.kb, level)
        self.assertEqual(len(list(self.backups.iterdir())), 3)

    def test_unexpected_change_is_rolled_back_and_reported(self):
        kb = FakeKeyboard(corrupt=(0x15, 45))
        with self.assertRaisesRegex(f.ProtocolError, "byte 45.*eski hâline döndürüldü"):
            self.brightness(kb)
        self.assertEqual(kb.areas[0x14], FUNCTION)

    def test_write_refuses_commands_outside_the_list(self):
        for cmd in (0x20, 0xB1, 0xB7, 0x1B, 0x36, 0x37):
            with self.assertRaises(ValueError):
                self.kb.write(cmd, FUNCTION)
        self.assertEqual(self.kb.frames, [])

    def test_result_tells_what_was_written(self):
        done = f.set_light(self.kb, INFO, "brightness", "1", self.backups)
        self.assertEqual((done.label, done.written, [p.parent for p in done.backups]), ("brightness 1", True, [self.backups]))
        again = f.set_light(self.kb, INFO, "brightness", "1", self.backups)
        self.assertEqual((again.written, again.backups), (False, []))


class FakeHid:
    """hidapi yerine: yazılan her rapora sıradaki yanıt kuyruğa girer."""

    def __init__(self, queue=(), replies=()):
        self.queue, self.replies = collections.deque(queue), collections.deque(replies)

    def hid_write(self, dev, report, size):
        if self.replies:
            self.queue.extend(self.replies.popleft())
        return size

    def hid_read_timeout(self, dev, buf, size, timeout):
        if not self.queue:
            return 0
        report = self.queue.popleft()
        ctypes.memmove(buf, report, len(report))
        return len(report)

    def hid_error(self, dev):
        return "hata"


class Transport(unittest.TestCase):
    def keyboard(self, **kwargs):
        kb = f.Keyboard.__new__(f.Keyboard)
        kb.lib, kb.dev, kb.verbose, kb.events = FakeHid(**kwargs), 1, False, collections.deque()
        return kb

    def reply(self, data):
        return bytes([6, 0x30, 0, 0, len(data), 0, 0, 0x55]) + data.ljust(56, b"\0")

    def test_stale_reply_of_another_program_is_ignored(self):
        kb = self.keyboard(queue=[self.reply(b"\x01")], replies=[[self.reply(b"\x02")]])
        self.assertEqual(kb.read(f.GET_PROFILE, 1), b"\x02")

    def test_events_are_kept_while_waiting_for_a_reply(self):
        kb = self.keyboard(queue=[b"\x07\x1c\x41", b"\x02\0\0"], replies=[[b"\x07\x1c\x42", self.reply(b"\x00")], []])
        kb.read(f.GET_PROFILE, 1)
        self.assertEqual([kb.read_event(0.01) for _ in range(3)], [(0x1C, 0x41), (0x1C, 0x42), None])

    def test_lock_keeps_two_processes_apart(self):
        code = "import fgg_hid as f\ntry:\n  with f.device_lock(0.1): print('girdi')\nexcept f.ProtocolError: print('bekledi')"
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ | {"XDG_RUNTIME_DIR": tmp}
            run = lambda: subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout.strip()
            with unittest.mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp}), f.device_lock():
                self.assertEqual(run(), "bekledi")
            self.assertEqual(run(), "girdi")


class KeyNames(unittest.TestCase):
    def test_names_resolve_to_slots(self):
        for name, slot in (("caps", CAPS), ("CapsLock", CAPS), ("a", A), ("lshift", SHIFT)):
            self.assertEqual(f.find_slot(keymap(), name), slot)

    def test_missing_unknown_and_fn_keys_are_refused(self):
        for name in ("f12", "yok", "fn", ""):     # F12 bu klavyede yalnız Fn katmanında
            with self.subTest(name), self.assertRaises(f.ProtocolError):
                f.find_slot(keymap(), name)


class SetTravel(WriteCase):
    def slot(self, slot=CAPS):
        return f.parse_travel_slot(self.kb.areas[0x38][slot * 12:slot * 12 + 12], 0.001)

    def test_encoding_matches_documented_w_key(self):
        # PROTOCOL.md 3.3: 0,4/0,2 mm, RT açık 0,2/0,2
        new = f.travel_patch(SLOT, INFO, 0.02, press=0.4, release=0.2, rt=True, rt_press=0.2, rt_release=0.2)
        self.assertEqual(new[:8].hex(" "), "90 01 c8 00 c8 40 c8 00")
        self.assertEqual(new[8:], SLOT[8:])       # deadzone'lar ve switch türü

    def test_only_the_chosen_slot_changes(self):
        before = self.kb.snapshot()
        f.set_travel(self.kb, INFO, "caps", self.backups, press=1.5, release=1.0)
        after = self.kb.snapshot()
        self.assertEqual({k for k in before if before[k] != after[k]}, {0x38, 0x14})
        self.assertEqual(f.changes(before[0x14], after[0x14]), [(58, 5, 0)])       # hazır ayar artık "özel"
        self.assertEqual({i // 12 for i, _, _ in f.changes(before[0x38], after[0x38])}, {CAPS})
        self.assertEqual((self.slot()["press"], self.slot()["release"], self.slot()["rt"]), (1.5, 1.0, False))

    def test_rt_toggle_keeps_sensitivity(self):
        for rt in (True, False):
            f.set_travel(self.kb, INFO, "caps", self.backups, rt=rt)
            self.assertEqual((self.slot()["rt"], self.slot()["rt_press"], self.slot()["rt_release"]), (rt, 1.0, 1.0))
        self.assertEqual(self.kb.areas[0x38], SLOT * 128)

    def test_sensitivity_keeps_rt_flag_and_unknown_bits(self):
        slot = bytearray(SLOT)
        slot[5] |= 0xE0                           # bit 15, 14 (RT), 13
        new = f.travel_patch(slot, INFO, 0.02, rt_press=0.02)
        self.assertEqual(f.u16(new, 4), 0xE000 | 20)

    def test_bad_values_are_refused_before_writing(self):
        nan = float("nan")
        for v in ({}, {"press": 0.05}, {"press": 3.5}, {"press": nan}, {"press": 1.5005}, {"press": 3.4},   # 3,4 + 0,1 deadzone
                  {"press": 1.0},                 # release 1,2'nin altında
                  {"release": 1.7}, {"rt_press": 0.0}, {"rt_press": 3.1}, {"rt_release": 0.03}):            # RT adımı 0,02
            with self.subTest(v):
                self.assertRefused(f.set_travel, "caps", **v)

    def test_several_keys_at_once(self):
        f.set_travel(self.kb, INFO, "a,s", self.backups, press=1.5)
        self.assertEqual([self.slot(k)["press"] for k in (A, S, CAPS)], [1.5, 1.5, 1.6])
        f.set_travel(self.kb, INFO, "all", self.backups, press=1.3)
        self.assertEqual([self.slot(k)["press"] for k in (A, FN, BLANK)], [1.3, 1.3, 1.6])

    def test_dead_zones_and_switch_type(self):
        f.set_travel(self.kb, INFO, "caps", self.backups, bottom_dead=0.25, top_dead=0.0, switch=0)
        t = self.slot()
        self.assertEqual((t["bottom_dead"], t["top_dead"], t["switch"], t["press"]), (0.25, 0.0, 0, 1.6))
        f.set_travel(self.kb, INFO, "caps", self.backups, switch=1)
        self.assertEqual((self.slot()["bottom_dead"], self.slot()["switch"]), (0.25, 1))
        self.kb.frames.clear()
        for v in ({"bottom_dead": 1.1}, {"bottom_dead": -0.1}, {"top_dead": 1.1}, {"switch": 2}, {"press": 3.3, "bottom_dead": 0.2}):
            with self.subTest(v):
                self.assertRefused(f.set_travel, "caps", **v)

    def test_presets_match_the_app(self):
        f.set_travel_preset(self.kb, INFO, "game", self.backups)
        get = lambda slot: [self.slot(slot)[k] for k in ("press", "rt", "rt_press", "rt_release", "bottom_dead", "switch")]
        self.assertEqual((get(A), get(CAPS), get(EQUAL)), ([1.0, True, 0.02, 0.02, 0.1, 1], [1.0, True, 0.1, 0.1, 0.1, 1], [1.5, True, 0.1, 0.1, 0.1, 1]))
        self.assertEqual(self.kb.areas[0x14][58], 2)
        self.kb.areas[0x14][63] = 0                               # 0,001 mm adım
        f.set_travel_preset(self.kb, INFO, "limit", self.backups)
        self.assertEqual((get(A), get(CAPS)), ([0.5, True, 0.005, 0.005, 0.05, 1], [1.0, True, 0.01, 0.01, 0.05, 1]))
        f.set_travel_preset(self.kb, INFO, "balance", self.backups)
        self.assertEqual((get(A), get(CAPS), self.kb.areas[0x14][58]), ([1.0, True, 0.1, 0.1, 0.1, 1],) * 2 + (1,))
        self.kb.frames.clear()
        self.assertRefused(f.set_travel_preset, "yok")

    def test_performance_mode_rounds_every_travel_value(self):
        self.kb.areas[0x14][63] = 0
        f.set_travel(self.kb, INFO, "caps", self.backups, press=1.507, release=1.0, rt=True, rt_press=0.013, rt_release=0.003, bottom_dead=0.0)
        f.set_performance(self.kb, INFO, "0.02", self.backups)
        self.assertEqual(self.slot(), {"press": 1.5, "release": 1.0, "rt": True, "rt_press": 0.02, "rt_release": 0.02, "bottom_dead": 0.0,
                                       "switch": 1, "top_dead": 0.1})
        self.assertEqual(self.kb.areas[0x14][63], 3)
        f.set_performance(self.kb, INFO, "0.005", self.backups)
        self.assertEqual(self.kb.areas[0x14][63], 1)
        self.kb.frames.clear()
        self.assertRefused(f.set_performance, "0.03")

    def test_rt_step_follows_performance_mode(self):
        self.kb.areas[0x14][63] = 1               # 0,005 mm
        f.set_travel(self.kb, INFO, "caps", self.backups, rt_press=0.015)
        self.assertEqual(self.slot()["rt_press"], 0.015)


class SetSocd(WriteCase):
    def triplet(self, slot):
        return self.kb.areas[0x17][slot * 3:slot * 3 + 3].hex()

    def test_record_matches_documented_example(self):
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        self.assertEqual(self.kb.areas[0x3A].rstrip(b"\0").hex(), "83061d01041f0107")
        self.assertEqual((self.triplet(A), self.triplet(D)), ("830000", "830000"))
        self.assertEqual([x[0] for x in self.kb.frames], [0x3B] * 19 + [0x18] * 7)   # önce kayıt, sonra tuşlar

    def test_priorities_and_modifier_key(self):
        for name, nibble in (("last", 0), ("neutral", 1), ("first", 2), ("second", 3)):
            f.set_socd(self.kb, INFO, "a", "lshift", self.backups, priority=name)
            self.assertEqual(self.kb.areas[0x3A][:8].hex(), f"83{nibble}61d01042a0202")

    def test_off_restores_everything(self):
        before = self.kb.snapshot()
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        f.set_socd(self.kb, INFO, "d", "a", self.backups, off=True)
        self.assertEqual(self.kb.snapshot(), before)

    def test_other_advanced_keys_survive_and_are_repacked(self):
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        tgl = bytes.fromhex("820464000116")
        self.kb.areas[0x3A][8:14] = tgl
        self.kb.areas[0x17][S * 3:S * 3 + 3] = bytes([0x82, 8, 0])
        f.set_socd(self.kb, INFO, "a", "d", self.backups, off=True)
        self.assertEqual(self.kb.areas[0x3A], tgl.ljust(1024, b"\0"))
        self.assertEqual((self.triplet(A), self.triplet(S), self.triplet(D)), ("100004", "820000", "100007"))

    def test_conflicts_are_refused_before_writing(self):
        self.assertRefused(f.set_socd, "a", "a")
        self.assertRefused(f.set_socd, "a", "d", off=True)                    # zaten kapalı
        self.kb.areas[0x17][S * 3:S * 3 + 3] = bytes.fromhex("100005")        # S başka tuşa atanmış
        self.assertRefused(f.set_socd, "a", "s")
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        self.kb.frames.clear()
        self.assertRefused(f.set_socd, "a", "caps")                           # A zaten D ile eşli

    def test_corrupt_record_area_is_refused(self):
        self.kb.areas[0x17][S * 3:S * 3 + 3] = bytes([0x82, 0xFF, 0x03])      # alanın son byte'ını gösteriyor
        self.assertRefused(f.set_socd, "a", "d")

    def test_failure_in_second_area_rolls_back_both(self):
        for fault in ({"fail_on": 0x18}, {"corrupt": (0x18, S * 3)}):
            kb = FakeKeyboard(**fault)
            before = kb.snapshot()
            with self.subTest(fault), self.assertRaisesRegex(f.ProtocolError, "eski hâline döndürüldü"):
                f.set_socd(kb, INFO, "a", "d", self.backups)
            self.assertEqual(kb.snapshot(), before)


class Advanced(WriteCase):
    """Beklenen kayıtlar uygulamanın handleSave*Data fonksiyonlarının Node'daki çıktısıdır."""
    DKS = [("a", [(1, 4)]), ("lshift", [(2, 3)]), ("mouse-left", [(1, 1), (3, 3)])]

    def triplet(self, slot):
        return self.kb.areas[0x17][slot * 3:slot * 3 + 3].hex()

    def record(self, write, *args, **kwargs):
        write(self.kb, INFO, *args, self.backups, **kwargs)
        return self.kb.areas[0x3A].rstrip(b"\0").hex()

    def test_records_match_the_app(self):
        for want, write, args in (("8106c80002010129", f.set_mt, ("caps", "esc", "lctrl", 200)), ("82042c010104", f.set_tgl, ("caps", "a", 300)),
                                  ("8506320001290202", f.set_end, ("caps", "esc", "lshift", 50)), ("84061d01041f0107", f.set_rs, ("a", "d")),
                                  ("801e11020104e883e8030202b88bb80b0301e883e8830301b80bb80be803b80b", f.set_dks, ("caps", (1.0, 3.0), self.DKS))):
            self.kb = FakeKeyboard()
            self.assertEqual(self.record(write, *args), want)
            kind = int(want[:2], 16)
            self.assertEqual({s for s in range(128) if self.kb.areas[0x17][s * 3] == kind}, {A, D} if kind == 0x84 else {CAPS})

    def test_parsed_record_describes_what_was_written(self):
        parse = lambda: f.parse_advanced(bytes(self.kb.areas[0x3A]).rstrip(b"\0"), 0.001)
        self.record(f.set_mt, "caps", "esc", "lctrl", 200)
        self.assertEqual(parse(), {"kind": "MT", "tap": "esc", "hold": "lctrl", "time": 200})
        self.record(f.set_dks, "caps", (1.0, 3.0), self.DKS)
        self.assertEqual(parse(), {"kind": "DKS", "points": (1.0, 3.0), "outputs": self.DKS})
        self.record(f.set_tgl, "caps", "a", 300)
        self.assertEqual(parse(), {"kind": "TGL", "key": "a", "time": 300})
        self.record(f.set_end, "caps", "esc", "lshift", 50)
        self.assertEqual(parse(), {"kind": "END", "press": "esc", "release": "lshift", "time": 50})
        self.assertEqual(f.parse_advanced(bytes.fromhex("83261d01041f0107"), 0.001),
                         {"kind": "SOCD", "priority": "first", "slots": (A, D), "keys": ("a", "d")})

    def test_new_setting_replaces_the_old_one_on_the_same_keys(self):
        self.record(f.set_mt, "caps", "esc", "lctrl", 200)
        self.assertEqual(self.record(f.set_tgl, "caps", "a", 300), "82042c010104")
        self.kb = FakeKeyboard()
        self.record(f.set_socd, "a", "d")
        self.assertEqual(self.record(f.set_rs, "a", "d"), "84061d01041f0107")

    def test_clear_restores_everything_and_keeps_the_others(self):
        before = self.kb.snapshot()
        self.record(f.set_rs, "a", "d")
        only_rs = self.kb.snapshot()
        self.record(f.set_dks, "caps", (1.0, 3.0), self.DKS)
        self.record(f.set_mt, "s", "s", "lshift", 200)
        for key in ("caps", "s"):
            f.clear_advanced(self.kb, INFO, key, self.backups)
        self.assertEqual(self.kb.snapshot(), only_rs)
        f.clear_advanced(self.kb, INFO, "d", self.backups)       # çiftin herhangi bir tuşu yeter
        self.assertEqual(self.kb.snapshot(), before)

    def test_bad_settings_are_refused_before_writing(self):
        for args in (("caps", "esc", "vol+", 200), ("caps", "esc", "lctrl", 1001), ("caps", "esc", "lctrl", -1), ("fn", "esc", "lctrl", 200)):
            self.assertRefused(f.set_mt, *args)
        for points, outputs in (((3.0, 1.0), self.DKS), ((1.0, 1.0), self.DKS), ((0.05, 3.0), self.DKS), ((1.0, 3.5), self.DKS), ((1.0, 3.0), []),
                                ((1.0, 3.0), [("a", [])]), ((1.0, 3.0), self.DKS * 2), ((1.0, 3.0), [("a", [(0, 1)])]), ((1.0, 3.0), [("a", [(3, 5)])]),
                                ((1.0, 3.0), [("a", [(3, 2)])]), ((1.0, 3.0), [("a", [(1, 3), (2, 4)])]), ((1.0005, 3.0), self.DKS)):
            with self.subTest(points=points, outputs=outputs):
                self.assertRefused(f.set_dks, "caps", points, outputs)
        self.assertRefused(f.clear_advanced, "caps")
        self.record(f.set_socd, "a", "d")
        self.kb.frames.clear()
        self.assertRefused(f.set_mt, "a", "a", "lctrl", 200)      # çiftin tek tuşu sessizce sökülmez
        self.assertRefused(f.set_rs, "a", "caps")
        self.assertRefused(lambda kb, info, backups: f.set_rs(kb, info, "a", "d", backups, off=True))   # RS değil SOCD

    def test_dks_text(self):
        self.assertEqual(f.parse_dks_output("w=1-4"), ("w", [(1, 4)]))
        self.assertEqual(f.parse_dks_output("==1,3-4"), ("=", [(1, 1), (3, 4)]))
        for bad in ("w", "w=", "=1", "w=x", "w=1-", "w=1-2-3"):
            with self.subTest(bad), self.assertRaises(f.ProtocolError):
                f.parse_dks_output(bad)


class KeyMap(WriteCase):
    def map(self, changes, layer="main"):
        return f.set_keys(self.kb, INFO, changes, self.backups, layer=layer)

    def triplet(self, slot, area=0x17):
        return self.kb.areas[area][slot * 3:slot * 3 + 3].hex()

    def test_actions_match_the_app_codes(self):
        for text, want in (("esc", "100029"), ("lctrl", "100100"), ("rwin", "108000"), ("left", "100050"), ("prtsc", "100046"), ("num0", "100062"),
                           ("vol+", "20e900"), ("play", "20cd00"), ("calc", "209201"), ("sleep", "300200"), ("mouse-forward", "401000"),
                           ("lctrl+c", "700106"), ("LCtrl+LShift+esc", "700329"), ("lctrl+=", "70012e"), ("winlock", "600400"), ("profile2", "626e00")):
            self.assertEqual(f.parse_action(text).hex(), want, text)

    def test_unknown_or_ambiguous_actions_are_refused(self):
        for text in ("", "yok", "a+b", "lctrl+", "+a", "lctrl+lshift", "vol+x", "lctrl+vol+", "fn", "reset"):
            with self.subTest(text), self.assertRaises(f.ProtocolError):
                f.parse_action(text)

    def test_text_of_every_action_can_be_typed_back(self):
        for triplet in list(f.ACTIONS.values()) + [bytes.fromhex("700329")]:
            self.assertEqual(f.parse_action(f.action_text(triplet)), triplet)
        self.assertEqual(f.action_text(bytes.fromhex("20 01 20")), "20 01 20")          # tanınmayan kod ham gösterilir

    def test_only_the_named_keys_of_that_layer_change(self):
        for layer, area in (("main", 0x17), ("fn", 0x33)):
            before = self.kb.snapshot()
            self.map({"caps": "esc", "a": "vol+"}, layer)
            after = self.kb.snapshot()
            self.assertEqual({k for k in before if before[k] != after[k]}, {area})
            self.assertEqual({i // 3 for i, _, _ in f.changes(before[area], after[area])}, {CAPS, A})
            self.assertEqual((self.triplet(CAPS, area), self.triplet(A, area)), ("100029", "20e900"))

    def test_reset_returns_the_default_of_that_layer(self):
        before = self.kb.snapshot()
        for layer in ("main", "fn"):
            self.map({"a": "esc"}, layer)
            self.map({"a": None}, layer)
        self.assertEqual(self.kb.snapshot(), before)

    def test_fn_key_and_locked_fn_slots_are_refused(self):
        self.assertRefused(f.set_keys, {"fn": "a"})
        self.assertRefused(lambda kb, info, backups: f.set_keys(kb, info, {"caps": "a", "fn": "a"}, backups, layer="fn"))
        self.assertRefused(lambda kb, info, backups: f.set_keys(kb, info, {"d": "a"}, backups, layer="fn"))
        self.map({"d": "a"})                                      # kilit yalnız Fn katmanında

    def test_advanced_keys_are_not_overwritten_but_macros_are(self):
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        self.kb.frames.clear()
        for action in ("esc", None):
            self.assertRefused(f.set_keys, {"a": action})
        f.set_macro(self.kb, INFO, 1, ["b"], self.backups)
        f.bind_macro(self.kb, INFO, "caps", 1, self.backups)
        self.map({"caps": "esc"})
        self.assertEqual(self.triplet(CAPS), "100029")

    def test_macro_on_the_fn_layer(self):
        f.set_macro(self.kb, INFO, 1, ["b"], self.backups)
        before = self.kb.snapshot()
        f.bind_macro(self.kb, INFO, "a", 1, self.backups, mode="hold", layer="fn")
        self.assertEqual((self.triplet(A, 0x33), self.triplet(A)), ("500001", "100004"))
        f.unbind_macro(self.kb, INFO, "a", self.backups, layer="fn")
        self.assertEqual(self.kb.snapshot(), before)
        self.kb.frames.clear()
        self.assertRefused(lambda kb, info, backups: f.bind_macro(kb, info, "d", 1, backups, layer="fn"))

    def test_fn_layer_can_be_restored(self):
        before = self.kb.snapshot()
        self.map({"a": "esc"}, "fn")
        f.restore(self.kb, INFO, "1", self.backups)
        self.assertEqual(self.kb.snapshot(), before)


class Measuring(unittest.TestCase):
    def feed(self, meter, *events):
        return [m for e in events if (m := meter.feed(*e))]

    def test_travel_comes_in_two_halves(self):
        # 1,234 mm = 0b10011_010010
        self.assertEqual(self.feed(f.TravelMeter(0.001), (CAPS, 0x40 | 0b010010), (CAPS, 0x40 | 0b10011)), [("travel", CAPS, 1.234)])

    def test_sync_marks_other_bits_and_impossible_values_are_dropped(self):
        meter = f.TravelMeter(0.001)
        self.assertEqual(self.feed(meter, (CAPS, 0x40), (0, 0x10), (CAPS, 0x24), (CAPS, 0x40 | 1)), [("travel", CAPS, 0.064)])
        self.assertEqual(self.feed(meter, (CAPS, 0x7F), (CAPS, 0x7F)), [])           # 4,095 mm

    def test_half_of_another_key_starts_over(self):
        self.assertEqual(self.feed(f.TravelMeter(0.001), (CAPS, 0x41), (A, 0x42), (A, 0x40)), [("travel", A, 0.002)])

    def test_calibration_reports_adc_and_finished_keys(self):
        self.assertEqual(self.feed(f.CalibrationMeter(), (A, 0x80 | 5), (A, 0x80 | 2), (S, 0x41), (S, 0x42), (A, 0x24)),
                         [("adc", A, 2 << 7 | 5), ("adc", S, 2 << 6 | 1), ("done", A, None)])

    def test_mode_is_always_left(self):
        kb = FakeKeyboard()
        kb.events.append((1, 0x41))                              # önceki ölçümden kalan
        with self.assertRaises(KeyboardInterrupt), kb.measuring(f.TRAVEL_TEST):
            self.assertEqual((kb.modes, len(kb.events)), ([(0x36, b"\1")], 0))
            raise KeyboardInterrupt
        self.assertEqual(kb.modes[-1], (0x36, b"\0"))
        with self.assertRaises(ValueError), kb.measuring(0x20):
            pass


class Draft(WriteCase):
    """Arayüzün bekleyen değişiklikleri: aynı set_* fonksiyonları bellekteki kopyaya uygulanır."""

    def setUp(self):
        super().setUp()
        self.draft = f.Draft(self.kb, INFO)

    def test_edits_do_not_reach_the_keyboard_until_applied(self):
        before = self.kb.snapshot()
        f.set_socd(self.draft, INFO, "a", "d", None)
        f.set_light(self.draft, INFO, "brightness", "1", None)
        self.assertEqual((self.kb.frames, self.kb.snapshot(), self.backups.exists()), ([], before, False))
        self.assertEqual({name for name, _, _ in self.draft.changes()}, {"advanced", "keys", "function"})
        result = self.draft.apply(self.kb, INFO, self.backups)
        self.assertEqual((result.written, self.draft.changes(), len(f.list_backups(self.backups))), (True, [], 1))
        self.assertEqual(self.kb.areas[0x17][A * 3], f.SOCD)
        f.restore(self.kb, INFO, "1", self.backups)
        self.assertEqual(self.kb.snapshot(), before)

    def test_edits_see_each_other_and_undoing_leaves_nothing(self):
        f.set_macro(self.draft, INFO, 1, ["a"], None)
        f.bind_macro(self.draft, INFO, "caps", 1, None)
        f.unbind_macro(self.draft, INFO, "caps", None)
        f.clear_macro(self.draft, INFO, 1, None)
        self.assertEqual([n for n, _, _ in self.draft.changes()], ["macros"])      # boş alan ile boş tablo farklı byte'lardır
        self.draft.revert()
        self.assertEqual(self.draft.changes(), [])

    def test_a_shortcut_pressed_meanwhile_is_kept(self):
        f.set_option(self.draft, INFO, "winlock", "on", None)
        self.kb.areas[0x14][f.BRIGHTNESS] = 0                    # Fn+A ile parlaklık değişti
        self.draft.apply(self.kb, INFO, self.backups)
        self.assertEqual((self.kb.areas[0x14][12], self.kb.areas[0x14][f.BRIGHTNESS]), (1, 0))

    def test_other_changes_on_the_keyboard_are_not_overwritten(self):
        f.set_keys(self.draft, INFO, {"caps": "esc"}, None)
        self.kb.areas[0x17][S * 3 + 2] = 5
        with self.assertRaisesRegex(f.ProtocolError, "yenileyin"):
            self.draft.apply(self.kb, INFO, self.backups)
        self.kb.areas[0x17][S * 3 + 2] = 0x16
        self.kb.areas[0x30][0] = 2                               # profil değişti
        with self.assertRaisesRegex(f.ProtocolError, "yenileyin"):
            self.draft.apply(self.kb, INFO, self.backups)
        self.assertEqual(self.kb.frames, [])
        self.assertTrue(self.draft.changes())

    def test_failed_apply_keeps_the_edits(self):
        self.kb.fail_on = 0x18
        f.set_keys(self.draft, INFO, {"caps": "esc"}, None)
        with self.assertRaises(f.ProtocolError):
            self.draft.apply(self.kb, INFO, self.backups)
        self.assertEqual(self.draft.apply(self.kb, INFO, self.backups).written, True)


class Reset(WriteCase):
    def reset(self, *names):
        before = self.kb.snapshot()
        f.reset_settings(self.kb, INFO, names, self.backups)
        after = self.kb.snapshot()
        return {k for k in before if before[k] != after[k]}

    def customize(self):
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        f.set_macro(self.kb, INFO, 1, ["b"], self.backups)
        f.bind_macro(self.kb, INFO, "caps", 1, self.backups)
        f.bind_macro(self.kb, INFO, "caps", 1, self.backups, layer="fn")
        f.set_keys(self.kb, INFO, {"s": "esc"}, self.backups)
        f.set_travel(self.kb, INFO, "caps", self.backups, press=1.5)
        self.kb.frames.clear()

    def test_each_part_touches_only_its_areas(self):
        for name, areas in (("keys", {0x17, 0x3A}), ("fn", {0x33}), ("travel", {0x38}), ("settings", {0x14})):
            self.kb = FakeKeyboard()
            self.customize()
            self.assertEqual(self.reset(name), areas, name)

    def test_all_returns_to_the_factory_values(self):
        self.customize()
        self.reset("all")
        a = self.kb.areas
        self.assertEqual((a[0x17], a[0x33], a[0x3A], a[0x1B]), (keymap(), fn_keymap(), bytes(1024), bytes(2048)))
        self.assertEqual(f.parse_travel_slot(a[0x38][:12], 0.001), {"press": 1.5, "release": 1.5, "rt": False, "rt_press": 1.0, "rt_release": 1.0,
                                                                    "bottom_dead": 0.3, "switch": 1, "top_dead": 0.1})
        self.assertEqual(f.changes(DEFAULT_FUNCTION, a[0x14]), [(57, 1, FUNCTION[57])])     # klavyeyi yeniden bağlayan ayar kalır

    def test_one_restore_undoes_a_full_reset(self):
        self.customize()
        before = self.kb.snapshot()
        self.reset("all")
        f.restore(self.kb, INFO, "1", self.backups)
        self.assertEqual(self.kb.snapshot(), before)

    def test_bound_macros_are_not_erased_alone(self):
        self.customize()
        self.assertRefused(f.reset_settings, ["macros"])
        self.assertRefused(f.reset_settings, ["macros", "keys"])      # Fn katmanında hâlâ bağlı
        self.assertRefused(f.reset_settings, ["yok"])
        self.assertRefused(f.reset_settings, [])


class Options(WriteCase):
    def changed(self, name, value):
        kb = FakeKeyboard()
        kb.areas[0x14][:] = bytes(64)
        f.set_option(kb, INFO, name, value, self.backups)
        return f.changes(bytes(64), kb.areas[0x14])

    def test_each_option_changes_only_its_byte(self):
        for name, byte in (("winlock", 12), ("6kro", 13), ("wasd-swap", 14), ("mac", 26), ("light-speed", 59), ("anti-mistouch", 61), ("combo-boost", 62)):
            self.assertEqual(self.changed(name, "on"), [(byte, 0, 1)])
            self.assertEqual(self.changed(name, "off"), [])

    def test_light_off_time_is_minutes(self):
        self.assertEqual(self.changed("light-off", "30"), [(23, 0, 0x08), (24, 0, 0x07)])      # 1800 sn
        self.assertEqual(f.option_value(bytes(23) + b"\x08\x07" + bytes(39), "light-off"), "30")

    def test_bad_options_are_refused_before_writing(self):
        for name, value in (("yok", "on"), ("winlock", "1"), ("winlock", ""), ("light-off", "0"), ("light-off", "1001"), ("light-off", "x")):
            self.assertRefused(f.set_option, name, value)


class ProfileAndPolling(WriteCase):
    def test_profile_is_one_based_and_one_byte(self):
        f.set_profile(self.kb, INFO, "3", self.backups)
        self.assertEqual([(x[0], x[3], x[7:]) for x in self.kb.frames], [(0x31, 1, b"\x02")])

    def test_polling_changes_only_byte_45(self):
        for rate, code in (("8k", 0), ("4k", 1), ("2k", 2), ("1k", 3)):
            f.set_polling(self.kb, INFO, rate, self.backups)
            self.assertEqual([(i, new) for i, _, new in f.changes(FUNCTION, self.kb.areas[0x14])], [(45, code)])

    def test_bad_values_are_refused_before_writing(self):
        for value in ("0", "4", "x"):
            self.assertRefused(f.set_profile, value)
        for value in ("500", "3k", ""):
            self.assertRefused(f.set_polling, value)


class KeyColor(WriteCase):
    def colors(self, *assignments):
        """Değişen slotlar ve yeni renkleri."""
        before = self.kb.snapshot()
        f.set_key_colors(self.kb, INFO, assignments, self.backups)
        after = self.kb.snapshot()
        self.assertLessEqual({k for k in before if before[k] != after[k]}, {0x19})
        return {i // 3: after[0x19][i:i + 3].hex() for i in range(0, 384, 3) if before[0x19][i:i + 3] != after[0x19][i:i + 3]}

    def test_only_the_named_keys_change(self):
        self.assertEqual(self.colors("caps=ff6000", "a,D=#00FF00"), {CAPS: "ff6000", A: "00ff00", D: "00ff00"})

    def test_all_covers_real_keys_only_and_later_assignments_win(self):
        self.assertEqual(self.colors("all=000000", "caps=ffffff"),
                         {s: "000000" for s in (EQUAL, A, S, D, SHIFT, COMMA, FN)} | {CAPS: "ffffff"})

    def test_fn_equals_and_comma_keys(self):
        self.assertEqual(self.colors("fn=111111", "==222222", ",=333333"), {FN: "111111", EQUAL: "222222", COMMA: "333333"})

    def test_bad_assignments_are_refused_before_writing(self):
        for bad in ("caps", "caps=", "caps=fff", "caps=rainbow", "=ff0000", "yok=ff0000", "f12=ff0000", "a,,d=ff0000"):
            with self.subTest(bad):
                self.assertRefused(f.set_key_colors, ["a=ff0000", bad])


# Uygulamanın formatHongRect fonksiyonunun Node'da ürettiği alan: M1 = Ctrl+C, M3 = A (300 ms basılı) ve sol fare tuşu
APP_MACROS = bytes.fromhex("aa550008 14000000 30000000 44000000" + "00000000" * 8 +
                           "04000000 14000182 14000681 14000601 14000102"
                           "04000000 2c010481 01000401 05000183 05000103").ljust(2048, b"\0")


class Macro(WriteCase):
    def macro(self, number, *words, **kwargs):
        f.set_macro(self.kb, INFO, number, words, self.backups, **kwargs)

    def bind(self, key, number, **kwargs):
        f.bind_macro(self.kb, INFO, key, number, self.backups, **kwargs)

    def events(self, *words, delay=20):
        return f.parse_macro_words(words, delay)

    def triplet(self, slot):
        return self.kb.areas[0x17][slot * 3:slot * 3 + 3].hex()

    def test_app_encoding_round_trips(self):
        macros = f.parse_macros(APP_MACROS)
        self.assertEqual([i + 1 for i, m in enumerate(macros) if m], [1, 3])
        self.assertEqual(len(macros), 20)
        self.assertEqual(f.format_macros(macros, 2048), APP_MACROS)

    def test_combo_is_encoded_like_the_app(self):
        self.macro(1, "lctrl+c")
        area = self.kb.areas[0x1B]
        self.assertEqual((area[:48], area[48:68]), (APP_MACROS[:10] + bytes(38), APP_MACROS[48:68]))
        self.assertEqual([(x[0], f.u16(x, 1)) for x in self.kb.frames], [(0x1C, i * 56) for i in range(37)])

    def test_mouse_buttons_are_encoded_like_the_app(self):
        self.assertEqual(self.events("a:down", "300ms", "a:up", "1ms", "mouse-left:down", "5ms", "mouse-left:up", "5ms")[2:],
                         f.parse_macros(APP_MACROS)[2][2:])
        self.assertEqual(f.macro_words([(5, 2, 0x83), (5, 2, 3)]), ["mouse-right:down", "5ms", "mouse-right:up", "5ms"])

    def test_delay_applies_after_the_previous_event(self):
        self.assertEqual(self.events("a:down", "300ms", "a:up", "b", delay=5),
                         [(300, 4, 0x81), (5, 4, 1), (5, 5, 0x81), (5, 5, 1)])

    def test_bad_macros_are_refused_before_writing(self):
        for words in ([], ["yok"], ["50ms"], ["50ms", "a"], ["a:down"], ["a:up"], ["a:down", "a", "a:up"], ["a", "0ms"],
                      ["a", "65536ms"], ["a+a"], ["a+"], ["a:sideways"], ["fn"], ["a"] * 260):
            with self.subTest(words[:3]):
                self.assertRefused(f.set_macro, 1, words)
        for number in (0, 21, -1):
            self.assertRefused(f.set_macro, number, ["a"])
        for delay in (0, 65536):
            self.assertRefused(f.set_macro, 1, ["a"], delay=delay)

    def test_other_macros_survive_a_change(self):
        self.kb.areas[0x1B][:] = APP_MACROS
        self.macro(2, "b")
        before, after = f.parse_macros(APP_MACROS), f.parse_macros(self.kb.areas[0x1B])
        self.assertEqual(after[1], self.events("b"))
        self.assertEqual((after[0], after[2:]), (before[0], before[2:]))

    def test_unknown_area_format_is_not_touched(self):
        for damage in (b"\x01", b"\xaa\x55\x00\x08\x14\0\0\0\xff\xff", b"\xaa\x55\x00\x08\xff\xff"):
            self.kb.areas[0x1B][:] = damage.ljust(2048, b"\0")
            self.assertRefused(f.set_macro, 1, ["a"])

    def test_bind_modes_and_counts(self):
        self.macro(3, "a")
        before = self.kb.snapshot()
        for kwargs, want in (({}, "500200"), ({"mode": "hold"}, "500201"), ({"mode": "toggle"}, "500202"),
                             ({"mode": "hold-cut"}, "500203"), ({"count": 5}, "510205"), ({"count": 255}, "5102ff")):
            self.bind("caps", 3, **kwargs)
            self.assertEqual(self.triplet(CAPS), want)
        after = self.kb.snapshot()
        self.assertEqual({k for k in before if before[k] != after[k]}, {0x17})
        self.assertEqual({i // 3 for i, _, _ in f.changes(before[0x17], after[0x17])}, {CAPS})

    def test_unbind_restores_the_default_key(self):
        self.macro(1, "a")
        before = self.kb.snapshot()
        self.bind("caps", 1)
        f.unbind_macro(self.kb, INFO, "caps", self.backups)
        self.assertEqual(self.kb.snapshot(), before)

    def test_bad_bindings_are_refused_before_writing(self):
        self.assertRefused(f.bind_macro, "caps", 1)                       # makro boş
        self.assertRefused(f.unbind_macro, "caps")                        # makro bağlı değil
        self.macro(1, "a")
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        self.kb.areas[0x17][S * 3:S * 3 + 3] = bytes.fromhex("100005")    # S başka tuşa atanmış
        self.kb.frames.clear()
        for key in ("a", "s", "fn", "yok"):
            self.assertRefused(f.bind_macro, key, 1)
        for kwargs in ({"count": 0}, {"count": 256}):
            self.assertRefused(f.bind_macro, "caps", 1, **kwargs)
        for number in (0, 2, 21):
            self.assertRefused(f.bind_macro, "caps", number)

    def test_clear_empties_only_that_macro(self):
        self.kb.areas[0x1B][:] = APP_MACROS
        f.clear_macro(self.kb, INFO, 1, self.backups)
        after = f.parse_macros(self.kb.areas[0x1B])
        self.assertEqual((after[0], after[2]), ([], f.parse_macros(APP_MACROS)[2]))

    def test_clear_refuses_a_macro_that_is_still_bound(self):
        self.macro(1, "a")
        self.bind("caps", 1)
        self.kb.frames.clear()
        self.assertIn("caps", self.assertRefused(f.clear_macro, 1))
        f.unbind_macro(self.kb, INFO, "caps", self.backups)
        self.kb.areas[0x33][D * 3:D * 3 + 3] = bytes.fromhex("510001")
        self.kb.frames.clear()
        self.assertIn("Fn+d", self.assertRefused(f.clear_macro, 1))

    def test_corrupted_write_is_rolled_back(self):
        kb = FakeKeyboard(corrupt=(0x1C, 60))
        with self.assertRaisesRegex(f.ProtocolError, "eski hâline döndürüldü"):
            f.set_macro(kb, INFO, 1, ["a"], self.backups)
        self.assertEqual(kb.areas[0x1B], bytes(2048))

    def test_restore_undoes_binding_and_macro_in_order(self):
        before = self.kb.snapshot()
        self.macro(1, "a")
        macro_backup = f.list_backups(self.backups)[0].id
        self.bind("caps", 1)
        key_backup = f.list_backups(self.backups)[0].id
        self.kb.frames.clear()
        self.assertRefused(f.restore, macro_backup)                       # caps hâlâ M1'e bağlı
        f.restore(self.kb, INFO, key_backup, self.backups)
        f.restore(self.kb, INFO, macro_backup, self.backups)
        self.assertEqual(self.kb.snapshot(), before)

    def test_words_shown_for_a_macro_can_be_typed_back(self):
        for words in (["lctrl+c"], ["a:down", "300ms", "a:up", "b"], ["rshift", "=", "f12"]):
            events = self.events(*words)
            self.assertEqual(self.events(*f.macro_words(events)), events)


class Restore(WriteCase):
    def restore(self, which="1"):
        f.restore(self.kb, INFO, which, self.backups)

    def travel(self, press):
        f.set_travel(self.kb, INFO, "caps", self.backups, press=press)

    def backup(self, name, data):
        self.backups.mkdir(exist_ok=True)
        (self.backups / name).write_text(data if isinstance(data, str) else data.hex(" ") + "\n")

    def test_every_kind_of_write_can_be_undone(self):
        for write in (lambda: self.travel(1.5), lambda: f.set_socd(self.kb, INFO, "a", "d", self.backups),
                      lambda: f.set_key_colors(self.kb, INFO, ["caps=ff0000"], self.backups),
                      lambda: f.set_polling(self.kb, INFO, "8k", self.backups), lambda: f.set_profile(self.kb, INFO, "2", self.backups)):
            before = self.kb.snapshot()
            write()
            self.assertNotEqual(self.kb.snapshot(), before)
            self.restore()
            self.assertEqual(self.kb.snapshot(), before)

    def test_restoring_twice_redoes_the_change(self):
        self.travel(1.5)
        changed = self.kb.snapshot()
        self.restore()
        self.restore()
        self.assertEqual(self.kb.snapshot(), changed)

    def test_newest_is_first_and_id_selects_the_same_backup(self):
        for press in (1.5, 1.4, 1.3):
            self.travel(press)
        listed = f.list_backups(self.backups)
        self.assertEqual([b.id for b in listed], sorted((b.id for b in listed), reverse=True))
        self.restore(listed[2].id)
        self.assertEqual(self.kb.areas[0x38], SLOT * 128)

    def test_socd_files_are_one_backup_written_records_first(self):
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        [backup] = f.list_backups(self.backups)
        self.assertEqual(set(backup.files), {"advanced", "keys"})
        self.kb.frames.clear()
        self.restore()
        self.assertEqual([x[0] for x in self.kb.frames], [0x3B] * 19 + [0x18] * 7)

    def test_old_file_names_and_foreign_files(self):
        self.backup("function-20261223-231909.hex", bytes([0, 9]) + FUNCTION[2:])
        self.backup("function-20261223-232040-438851874.hex", FUNCTION)
        for name in ("notlar.txt", "function-.hex", "firmware-20261223-232040.hex", "function-20261223-232040.hex.bak"):
            self.backup(name, "00")
        self.assertEqual([(b.id, b.profile) for b in f.list_backups(self.backups)],
                         [("20261223-232040-438851874", None), ("20261223-231909", None)])
        self.restore("2")
        self.assertEqual(self.kb.areas[0x14][1], 9)

    def test_unknown_selection_is_refused(self):
        self.assertRefused(f.restore, "1")                # hiç yedek yok
        self.travel(1.5)
        self.kb.frames.clear()
        for which in ("0", "2", "-1", "x", "../x"):
            self.assertRefused(f.restore, which)

    def test_damaged_files_are_refused_before_writing(self):
        for data in (FUNCTION[:-1], FUNCTION + b"\0", "zz" * 64, ""):
            self.backup("function-p1-20261223-232040-438851874.hex", data)
            self.assertRefused(f.restore, "1")

    def test_backup_of_another_profile_is_refused(self):
        self.travel(1.5)
        self.kb.areas[0x30][0] = 1
        self.kb.frames.clear()
        self.assertIn("profile 1", self.assertRefused(f.restore, "1"))

    def test_dynamic_lighting_change_is_refused(self):     # byte 57 klavyeyi yeniden bağlar
        self.backup("function-20261223-232040.hex", FUNCTION[:57] + b"\1" + FUNCTION[58:])
        self.assertRefused(f.restore, "1")

    def test_records_that_no_longer_match_the_keys_are_refused(self):
        self.backup("advanced-20261223-232040.hex", bytes(1024))
        f.set_socd(self.kb, INFO, "a", "d", self.backups)
        self.kb.frames.clear()
        self.assertRefused(f.restore, "20261223-232040")   # tuşlar kayda bağlı, kayıt silinirdi


if __name__ == "__main__":
    unittest.main()
