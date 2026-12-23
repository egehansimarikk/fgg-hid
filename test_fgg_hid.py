"""Yazma yolunun donanımsız testleri: python3 -m unittest"""
import pathlib
import tempfile
import unittest

import fgg_hid as f

FUNCTION = bytes.fromhex("0004030200" "01ff000000") + bytes(range(10, 58)) + bytes([5, 0, 0, 1, 1, 3])
INFO = {"product_id": f.PID, "function_bytes": 64, "keymap_bytes": 384, "travel_bytes": 1536, "travel_slot_bytes": 12,
        "advanced_bytes": 1024, "light_level_max": 4, "light_speed_max": 4, "step_mm": 0.001,
        "actuation_range_mm": (0.1, 3.4), "rt_range_mm": (0.001, 3.0)}
EQUAL, CAPS, A, S, D, BLANK, SHIFT, COMMA, FN = 12, 28, 29, 30, 31, 40, 42, 51, 69
# press 1.6, release 1.2, RT kapalı 1.0/1.0, alt deadzone 0.1, switch 1, üst deadzone 0.1
SLOT = bytes.fromhex("4006 b004 e803 e803 6410 6400")


def keymap():
    m = bytearray(384)
    for slot, triplet in {CAPS: "100039", A: "100004", S: "100016", D: "100007", SHIFT: "100200", FN: "600100",
                          EQUAL: "10002e", COMMA: "100036", BLANK: "100000"}.items():
        m[slot * 3:slot * 3 + 3] = bytes.fromhex(triplet)
    return m


class FakeKeyboard(f.Keyboard):
    """Çerçeveleri hidapi yerine bellekteki alanlara uygular."""
    AREAS = {0x15: 0x14, 0x18: 0x17, 0x31: 0x30, 0x39: 0x38, 0x3B: 0x3A, 0x1A: 0x19}   # yazma -> okuma komutu

    def __init__(self, corrupt=None, fail_on=None):
        self.areas = {0x14: bytearray(FUNCTION), 0x16: keymap(), 0x17: keymap(), 0x30: bytearray(64),
                      0x38: bytearray(SLOT * 128), 0x3A: bytearray(1024), 0x19: bytearray(b"\x01\x02\x03" * 128)}
        self.frames, self.corrupt, self.fail_on = [], corrupt, fail_on     # hatalar yalnız bir kez olur

    def _transact(self, frame, timeout):
        cmd, addr, length = frame[0], f.u16(frame, 1), frame[3]
        assert f.u16(frame, 4) == f.checksum(frame[:4] + frame[7:])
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

    def test_color_sets_rgb_and_single_color_mode(self):
        self.assertEqual(self.changed("color", "#1060A0"), [(5, 1, 0), (6, 0xFF, 0x10), (7, 0, 0x60), (8, 0, 0xA0)])

    def test_rainbow_only_changes_color_mode(self):
        self.set(self.kb, "1060a0", command="color")
        before = self.kb.snapshot()[0x14]
        self.set(self.kb, "rainbow", command="color")
        self.assertEqual(f.changes(before, self.kb.areas[0x14]), [(5, 0, 1)])

    def test_bad_value_is_refused_before_writing(self):
        for command, value in (("brightness", "-1"), ("brightness", "5"), ("speed", "5"), ("effect", "19"), ("effect", "abc"),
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
        for cmd in (0x20, 0xB1, 0xB7, 0x1C, 0x34, 0x37):
            with self.assertRaises(ValueError):
                self.kb.write(cmd, FUNCTION)
        self.assertEqual(self.kb.frames, [])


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
        self.assertEqual({k for k in before if before[k] != after[k]}, {0x38})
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
