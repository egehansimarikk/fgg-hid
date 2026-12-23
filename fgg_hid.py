#!/usr/bin/env python3
"""FGG HUB V2 klavye protokolü - örnek istemci (Linux, hidapi).

Bağımlılık: yalnızca sistemdeki libhidapi-hidraw (Debian/Ubuntu: libhidapi-hidraw0).

    ./fgg_hid.py              cihaz bilgisini oku (getDeviceMessage, 0x12)
    ./fgg_hid.py dump         tuş haritası, travel, gelişmiş tuş ve fonksiyon alanlarını da oku
    ./fgg_hid.py watch        fonksiyon alanını izle, değişen byte'ları yaz (Ctrl+C ile çık)
    ./fgg_hid.py brightness 2 parlaklık, 0-4
    ./fgg_hid.py speed 3      efekt hızı, 0-4 (büyük = hızlı)
    ./fgg_hid.py effect 9     ışık efekti, 0-18 (liste: EFFECTS)
    ./fgg_hid.py direction ccw efekt yönü, cw | ccw
    ./fgg_hid.py color ff6000 tek renk (RRGGBB) ya da çok renkli için: color rainbow
    ./fgg_hid.py keycolor all=000000 w,a,s,d=00ff00   tuş başına renk (efekt 17'de görünür)
    ./fgg_hid.py travel w --press 0.4 --release 0.2 --rt on --rt-press 0.2 --rt-release 0.2   (mm)
    ./fgg_hid.py preset game  hazır travel ayarı, balance | game | limit
    ./fgg_hid.py set winlock on    cihaz ayarları; yalnız "set" hepsini gösterir
    ./fgg_hid.py socd a d     Snap Tap: son basılan kazanır (--priority last|neutral|first|second, --off)
    ./fgg_hid.py map caps esc tuş atama (--layer fn, --reset); yalnız "map" değişenleri listeler
    ./fgg_hid.py mt caps --tap esc --hold lctrl    gelişmiş tuşlar: mt, tgl, end, rs, dks; listesi: advanced
    ./fgg_hid.py macro set 1 lctrl+c 100ms lctrl+v    makro yaz; macro bind caps 1 ile tuşa bağla
    ./fgg_hid.py profile 2    profil, 1-3
    ./fgg_hid.py polling 8k   polling rate, 1k|2k|4k|8k
    ./fgg_hid.py test         tuş derinliğini canlı göster; calibrate: kalibrasyon (geri alınamaz)
    ./fgg_hid.py reset fn     varsayılana dön: keys | fn | travel | settings | macros | all
    ./fgg_hid.py restore      yedekleri listele; restore 1 en yenisini geri yükler
    ./fgg_hid.py -v           giden/gelen paketleri göster
    ./fgg_hid.py --selftest   donanımsız kodlayıcı testi

read() yalnızca READ_COMMANDS, write() yalnızca WRITE_COMMANDS içindekileri kabul eder. Fabrika ayarı (0x20)
ve firmware (0xB1-0xB7) komutları bilerek yoktur.
"""
import argparse
import collections
import contextlib
import ctypes
import ctypes.util
import fcntl
import os
import pathlib
import re
import signal
import sys
import termios
import time
from typing import NamedTuple, Optional

VID = 0x28E9
PID = 0x3256                      # 12886, MAD 60 V2 (kaynaktaki proje adı: MK653)
USAGE_PAGE, USAGE = 0xFF87, 0x20  # komut arayüzü
REPORT_ID = 0x06
EVENT_REPORT_ID = 0x07            # canlı test ve kalibrasyon ölçümleri: 2 byte
REPORT_SIZE = 64                  # report ID + 63 byte
HEADER_SIZE = 7                   # cmd, addrL, addrH, len, sumL, sumH, result
CHUNK = REPORT_SIZE - 1 - HEADER_SIZE  # 56

RESULT_OK, RESULT_FAIL = 0x55, 0x0F

GET_DEVICE_INFO, GET_FUNCTION, GET_DEFAULT_KEYS, GET_KEYS = 0x12, 0x14, 0x16, 0x17
GET_SN, GET_DEFAULT_FUNCTION, GET_PROFILE, GET_FN_KEYS = 0x22, 0x23, 0x30, 0x33
GET_TRAVEL, GET_ADVANCED, GET_FIRMWARE, GET_COLORS = 0x38, 0x3A, 0xB0, 0x19
GET_MACROS, SET_MACROS = 0x1B, 0x1C
GET_DEFAULT_FN_KEYS, GET_FN_LOCKS = 0x32, 0x35
READ_COMMANDS = {GET_DEFAULT_FN_KEYS, GET_FN_LOCKS, GET_DEVICE_INFO, GET_FUNCTION, GET_DEFAULT_KEYS, GET_KEYS, GET_SN, GET_DEFAULT_FUNCTION,
                 GET_PROFILE, GET_FN_KEYS, GET_TRAVEL, GET_ADVANCED, GET_FIRMWARE, GET_COLORS, GET_MACROS}

SET_FUNCTION, SET_KEYS, SET_PROFILE, SET_TRAVEL, SET_ADVANCED, SET_COLORS = 0x15, 0x18, 0x31, 0x39, 0x3B, 0x1A
SET_FN_KEYS = 0x34
TRAVEL_TEST, CALIBRATION = 0x36, 0x37                          # 01 gir, 00 çık; ayar yazmaz
WRITE_COMMANDS = {SET_FUNCTION, SET_KEYS, SET_FN_KEYS, SET_PROFILE, SET_TRAVEL, SET_ADVANCED, SET_COLORS, SET_MACROS}

# Yazılabilen alanlar: ad -> (okuma, yazma, parse_device_info'daki boy). Sıra yazma sırasıdır: tuşlar, gösterdikleri kayıtlardan sonra.
AREAS = {
    "function": (GET_FUNCTION, SET_FUNCTION, "function_bytes"),
    "travel": (GET_TRAVEL, SET_TRAVEL, "travel_bytes"),
    "colors": (GET_COLORS, SET_COLORS, "keymap_bytes"),
    "advanced": (GET_ADVANCED, SET_ADVANCED, "advanced_bytes"),
    "macros": (GET_MACROS, SET_MACROS, "macro_bytes"),
    "keys": (GET_KEYS, SET_KEYS, "keymap_bytes"),
    "fn_keys": (GET_FN_KEYS, SET_FN_KEYS, "keymap_bytes"),
    "profile": (GET_PROFILE, SET_PROFILE, None),               # 1 byte
}

# Fonksiyon alanındaki ışık ofsetleri. Byte 9 (hazır renk numarası) yazılmaz.
EFFECT, BRIGHTNESS, SPEED, DIRECTION, COLOR_MODE, RGB = 1, 2, 3, 4, 5, 6
DIRECTIONS = {"cw": 0, "ccw": 1}   # uygulamadaki simgeler: saat yönü, saat yönünün tersi
EFFECTS = ("dalga", "bulut", "neon", "girdap", "çiçek", "uçuş", "yağmur", "akış", "renk karışımı", "nefes", "sabit",
           "dalgacık", "lazer", "tek nokta", "yayılma", "tarama", "geçiş", "özel", "kapalı")
POLLING_BYTE, POLLING = 45, {"8k": 0, "4k": 1, "2k": 2, "1k": 3}
PERFORMANCE_BYTE, RT_STEP_MM = 63, {0: 0.001, 1: 0.005, 2: 0.01, 3: 0.02}
LAYERS = {"main": ("keys", GET_DEFAULT_KEYS), "fn": ("fn_keys", GET_DEFAULT_FN_KEYS)}
FN_KEY, FN_LOCKS_BYTES = b"\x60\x01\x00", 256
DYNAMIC_LIGHTING_BYTE = 57        # değişince klavye yeniden bağlanır
CUSTOM_EFFECT = 17
DKS, MT, TGL, SOCD, RS, END = 0x80, 0x81, 0x82, 0x83, 0x84, 0x85
SOCD_PRIORITY = {"last": 0, "neutral": 1, "first": 2, "second": 3}
ADVANCED_TIME_MAX_MS = 1000                                    # uygulamadaki kaydırıcının sınırı
DKS_OUTPUTS, DKS_POINTS, DKS_DOWN = 4, 4, 0x8000               # nokta 1, 2 basarken; 3, 4 bırakırken geçilir
MACRO_SLOTS, MACRO_HEADER = 20, 8                              # uygulama da hep 20 yuva yazar
MACRO, MACRO_COUNTED = 0x50, 0x51                              # tuş haritasında [tür, yuva, kip ya da tekrar sayısı]
MACRO_MODES = {"once": 0, "hold": 1, "toggle": 2, "hold-cut": 3}
MACRO_KEY, MACRO_MODIFIER, MACRO_MOUSE, MACRO_DOWN = 1, 2, 3, 0x80             # olayın son byte'ı: tür, bit 7 = basış
LIGHT_COMMANDS = ("brightness", "speed", "effect", "direction", "color", "trigger-color")
TRIGGER_COLOR, TRIGGER_COLORS = 10, 4                          # efekt 16'nın renk seti
SWITCH_TYPES = ("Lime", "White Horse")                         # 青柠磁轴, 白马轴
PRESET_BYTE, PRESETS = 58, {"custom": 0, "balance": 1, "game": 2, "limit": 3}
WASD = ("w", "a", "s", "d")
GAME_KEYS = ("1", "2", "3", "4", "q", "e", "r", "x", "c", "space", "lctrl", "caps", "lshift")
OPTIONS = {                                                    # aç/kapa ayarları: ad -> (byte, açıklama)
    "winlock": (12, "Win tuşunu kilitle"),
    "6kro": (13, "NKRO yerine 6 tuş sınırı"),
    "wasd-swap": (14, "WASD ile ok tuşlarını değiştir"),
    "mac": (26, "Mac düzeni"),
    "light-speed": (59, "ışık hızı modu: ışık işini azaltıp gecikmeyi düşürür"),
    "anti-mistouch": (61, "yanlış basma koruması"),
    "combo-boost": (62, "seri basma iyileştirmesi"),
}
CALIBRATED, TRAVEL_TEST_MAX_MM = 0x24, 4.0                     # "bu tuş tamam" raporu; uygulama daha büyük ölçümü atar
LIGHT_OFF_BYTE, LIGHT_OFF_MAX_MIN = 23, 1000                   # u16 LE, saniye


class ProtocolError(Exception):
    pass


# ---------------------------------------------------------------- çerçeve

def u16(data, i):
    return data[i] | data[i + 1] << 8


def checksum(frame):
    """Kaynakta "CRC16" denir ama CRC değildir: byte toplamının alt 16 biti."""
    return sum(frame) & 0xFFFF


def build_packet(cmd, data=b"", addr=0, length=None):
    """Report ID'siz çerçeve (JS buildPacket). Okurken data boş, length istenen byte sayısıdır."""
    frame = bytearray([cmd, addr & 0xFF, addr >> 8 & 0xFF, len(data) if length is None else length, 0, 0, 0])
    frame += data
    s = checksum(frame)           # toplam alanı ve result bu sırada 0
    frame[4], frame[5] = s & 0xFF, s >> 8
    return bytes(frame)


def to_report(frame):
    if len(frame) > REPORT_SIZE - 1:
        raise ValueError("çerçeve 63 byte'ı aşıyor")
    return bytes([REPORT_ID]) + frame.ljust(REPORT_SIZE - 1, b"\0")


# ---------------------------------------------------------------- hidapi

class _Info(ctypes.Structure):
    pass


_Info._fields_ = [
    ("path", ctypes.c_char_p), ("vendor_id", ctypes.c_ushort), ("product_id", ctypes.c_ushort),
    ("serial_number", ctypes.c_wchar_p), ("release_number", ctypes.c_ushort),
    ("manufacturer_string", ctypes.c_wchar_p), ("product_string", ctypes.c_wchar_p),
    ("usage_page", ctypes.c_ushort), ("usage", ctypes.c_ushort),
    ("interface_number", ctypes.c_int), ("next", ctypes.POINTER(_Info)),
]


def _load_hidapi():
    for name in ("libhidapi-hidraw.so.0", ctypes.util.find_library("hidapi-hidraw")):
        try:
            lib = ctypes.CDLL(name) if name else None
        except OSError:
            lib = None
        if lib:
            break
    else:
        sys.exit("libhidapi-hidraw bulunamadı (Debian/Ubuntu: apt install libhidapi-hidraw0)")
    lib.hid_enumerate.restype = ctypes.POINTER(_Info)
    lib.hid_enumerate.argtypes = [ctypes.c_ushort, ctypes.c_ushort]
    lib.hid_free_enumeration.argtypes = [ctypes.POINTER(_Info)]
    lib.hid_open_path.restype = ctypes.c_void_p
    lib.hid_open_path.argtypes = [ctypes.c_char_p]
    lib.hid_close.argtypes = [ctypes.c_void_p]
    lib.hid_write.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
    lib.hid_read_timeout.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
    lib.hid_error.restype = ctypes.c_wchar_p
    lib.hid_error.argtypes = [ctypes.c_void_p]
    return lib


@contextlib.contextmanager
def device_lock(timeout=5.0):
    """Oku-değiştir-yaz işlemi sürerken başka bir fgg-hid sürecinin (CLI ya da arayüz) araya girmesini önler."""
    folder = os.environ.get("XDG_RUNTIME_DIR")
    path = pathlib.Path(folder) if folder else backup_dir()
    path.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with open(path / "fgg-hid.lock", "w") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise ProtocolError("klavyeyi başka bir fgg-hid penceresi ya da komutu kullanıyor") from None
                time.sleep(0.05)
        yield


class Keyboard:
    def __init__(self, vid=VID, pid=PID, verbose=False):
        self.lib, self.verbose, self.dev = _load_hidapi(), verbose, None
        self.events = collections.deque(maxlen=4096)              # okunmayı bekleyen ölçümler
        self.path, self.name = self._find(vid, pid)
        self.dev = self.lib.hid_open_path(self.path)
        if not self.dev:
            raise ProtocolError(f"{self.path.decode()} açılamadı: {self.lib.hid_error(None)} (udev kuralı gerekli olabilir)")

    def _find(self, vid, pid):
        head = self.lib.hid_enumerate(vid, pid)
        try:
            node = head
            while node:
                d = node.contents
                if (d.usage_page, d.usage) == (USAGE_PAGE, USAGE):
                    return bytes(d.path), d.product_string
                node = d.next
        finally:
            self.lib.hid_free_enumeration(head)
        raise ProtocolError(f"{vid:04x}:{pid:04x} için {USAGE_PAGE:04x}/{USAGE:02x} arayüzü bulunamadı")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        # Kaynak uygulama da kapanışta endConnect (0x11) göndermez, sadece HID tutamacını kapatır.
        if self.dev:
            self.lib.hid_close(self.dev)
            self.dev = None

    def _receive(self, timeout):
        """Sıradaki raporu verir, süre dolarsa None. Ölçümler self.events'e ayrılır."""
        buf = ctypes.create_string_buffer(REPORT_SIZE)
        n = self.lib.hid_read_timeout(self.dev, buf, REPORT_SIZE, max(0, int(timeout * 1000)))
        if n < 0:
            raise ProtocolError(f"okuma hatası: {self.lib.hid_error(self.dev)}")
        if n >= 3 and buf.raw[0] == EVENT_REPORT_ID:
            self.events.append((buf.raw[1], buf.raw[2]))
        return buf.raw[:n] if n else None

    def read_event(self, timeout):
        """Sıradaki ölçüm (b0, b1); süre dolarsa None."""
        deadline = time.monotonic() + timeout
        while not self.events and (left := deadline - time.monotonic()) > 0:
            self._receive(left)
        return self.events.popleft() if self.events else None

    def _transact(self, frame, timeout):
        while self._receive(0):                                   # başka bir sürecin komutuna gelmiş eski yanıtlar
            pass
        report = to_report(frame)
        if self.verbose:
            print("->", report.hex(" "), file=sys.stderr)
        if self.lib.hid_write(self.dev, report, len(report)) < 0:
            raise ProtocolError(f"yazma hatası: {self.lib.hid_error(self.dev)}")
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            r = self._receive(left) or b""
            # Aynı hidraw düğümünden NKRO/medya/fare raporları (2-5) da gelir; onları atla.
            if len(r) > HEADER_SIZE and r[0] == REPORT_ID and r[1:4] == frame[:3]:
                if self.verbose:
                    print("<-", r.hex(" "), file=sys.stderr)
                if r[7] != RESULT_OK:
                    raise ProtocolError(f"komut 0x{frame[0]:02x} reddedildi, result=0x{r[7]:02x}")
                return r[8:]
        raise ProtocolError(f"komut 0x{frame[0]:02x} zaman aşımına uğradı")

    def read(self, cmd, total, timeout=5.0):
        """total byte'ı 56'lık parçalarla okur; addr = byte ofseti."""
        if cmd not in READ_COMMANDS:
            raise ValueError(f"0x{cmd:02x} salt okunur komut listesinde değil")
        out = bytearray()
        while len(out) < total:
            n = min(CHUNK, total - len(out))
            out += self._transact(build_packet(cmd, addr=len(out), length=n), timeout)[:n]
        return bytes(out)

    @contextlib.contextmanager
    def measuring(self, cmd):
        """Canlı test ya da kalibrasyon kipi; hata, Ctrl+C ve SIGTERM dahil her yoldan çıkışta kapatılır."""
        if cmd not in (TRAVEL_TEST, CALIBRATION):
            raise ValueError(f"0x{cmd:02x} bir ölçüm kipi değil")
        self.events.clear()
        try:
            self._transact(build_packet(cmd, b"\1"), 5.0)
            yield
        finally:
            self._transact(build_packet(cmd, b"\0"), 5.0)

    def write(self, cmd, data, timeout=5.0):
        """Alanı bütün olarak, uygulamanın yaptığı gibi 56'lık parçalarla yazar."""
        if cmd not in WRITE_COMMANDS:
            raise ValueError(f"0x{cmd:02x} izin verilen yazma komutlarında değil")
        for addr in range(0, len(data), CHUNK):
            self._transact(build_packet(cmd, data[addr:addr + CHUNK], addr), timeout)


# ---------------------------------------------------------------- çözümleyiciler

def parse_device_info(d):
    step = (d[16] & 0x7F) * (0.001 if d[16] & 0x80 else 0.01)
    slot = 10 if d[44] in (0, 10) else d[44]
    mm = lambda i: round(u16(d, i) * step, 4)
    return {
        "product_id": u16(d, 2),
        "firmware": f"{d[11]:x}.{d[10]:02x}",
        "device_type": d[9],
        "key_count": d[6],
        "keymap_bytes": d[4] * 3,
        "macro_bytes": d[5] * 256,
        "travel_bytes": d[7] * slot,
        "travel_slot_bytes": slot,
        "advanced_bytes": d[8] * 64,
        "function_bytes": 64 if d[47] in (0, 64) else d[47],
        "light_level_max": d[12] or 4,
        "light_speed_max": d[13] or 4,
        "step_mm": round(step, 4),
        "max_travel_mm": mm(17),
        "actuation_range_mm": (mm(21), mm(19)),
        "rt_range_mm": (mm(25), mm(23)),
        "bottom_deadzone_max_mm": mm(27),
        "default_press_mm": mm(29),
        "default_release_mm": mm(31),
        "default_rt_enabled": bool(d[33]),
        "default_rt_press_mm": mm(37),
        "default_rt_release_mm": mm(39),
        "default_bottom_deadzone_mm": mm(41),
        "default_top_deadzone_mm": mm(45),
        "default_switch_type": d[43],
    }


def parse_travel_slot(s, step):
    rt, dead = u16(s, 4), u16(s, 8)
    out = {"press": u16(s, 0) * step, "release": u16(s, 2) * step, "rt": bool(rt & 0x4000),
           "rt_press": (rt & 0x1FFF) * step, "rt_release": (u16(s, 6) & 0x1FFF) * step,
           "bottom_dead": (dead & 0x0FFF) * step, "switch": dead >> 12}
    if len(s) > 10:
        out["top_dead"] = u16(s, 10) * step
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in out.items()}


class Meter:
    """Report 7 ölçümlerini birleştirir: aynı tuşun art arda iki raporu, değerin alt ve üst yarısıdır."""

    def __init__(self):
        self.pending = None                                       # (slot, alt yarı)

    def _join(self, slot, part, bits):
        if self.pending is None or self.pending[0] != slot:
            self.pending = slot, part
            return None
        low, self.pending = self.pending[1], None
        return part << bits | low


class TravelMeter(Meter):
    def __init__(self, step_mm):
        super().__init__()
        self.step = step_mm

    def feed(self, slot, byte):
        """("travel", slot, mm) ya da None."""
        if not byte & 0x40:
            return None
        raw = self._join(slot, byte & 0x3F, 6)
        mm = None if raw is None else round(raw * self.step, 4)
        return None if mm is None or mm > TRAVEL_TEST_MAX_MM else ("travel", slot, mm)


class CalibrationMeter(Meter):
    def feed(self, slot, byte):
        """("adc", slot, değer), ("done", slot, None) ya da None."""
        if byte == CALIBRATED:
            return "done", slot, None
        if not byte & 0xC0:
            return None
        bits = 7 if byte & 0x80 else 6
        adc = self._join(slot, byte & (1 << bits) - 1, bits)
        return None if adc is None else ("adc", slot, adc)


# Ad -> (modifier maskesi, HID usage)
KEYS = {c: (0, 0x04 + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
KEYS |= {c: (0, 0x1E + i) for i, c in enumerate("1234567890")}
KEYS |= {n: (0, 0x28 + i) for i, n in enumerate(("enter", "esc", "backspace", "tab", "space", "-", "=", "[", "]", "\\"))}
KEYS |= {n: (0, 0x33 + i) for i, n in enumerate((";", "'", "`", ",", ".", "/", "caps"))}
KEYS |= {f"f{i + 1}": (0, 0x3A + i) for i in range(12)}
KEYS |= {n: (1 << i, 0) for i, n in enumerate(("lctrl", "lshift", "lalt", "lwin", "rctrl", "rshift", "ralt", "rwin"))}
KEYS |= {n: (0, 0x46 + i) for i, n in enumerate(("prtsc", "scrolllock", "pause", "insert", "home", "pgup", "delete", "end", "pgdn",
                                                 "right", "left", "down", "up", "numlock", "numslash", "numstar", "numminus",
                                                 "numplus", "numenter"))}
KEYS |= {f"num{(i + 1) % 10}": (0, 0x59 + i) for i in range(10)}
KEYS |= {"numdot": (0, 0x63), "iso": (0, 0x64), "menu": (0, 0x65), "capslock": KEYS["caps"]}

# Tuşa atanabilen, klavye tuşu olmayan işler. Firmware işlevlerinden (60/62) yalnız bu klavyenin fabrika Fn katmanındakiler var.
ACTIONS = {name: bytes.fromhex(code) for name, code in {
    "none": "100000",
    "vol+": "20e900", "vol-": "20ea00", "mute": "20e200", "play": "20cd00", "stop": "20b700", "prev": "20b600", "next": "20b500",
    "media": "208301", "screen+": "206f00", "screen-": "207000", "www": "202302", "refresh": "202702", "www-stop": "202602",
    "back": "202402", "forward": "202502", "favorites": "202a02", "search": "202102", "computer": "209401", "calc": "209201", "mail": "208a01",
    "power": "300100", "sleep": "300200", "wake": "300400",
    "mouse-left": "400100", "mouse-right": "400200", "mouse-middle": "400400", "mouse-back": "400800", "mouse-forward": "401000",
    "winlock": "600400", "wasd-swap": "620700", "nkro": "627600", "light+": "602100", "light-": "602200", "light-off": "602b00",
    "speed+": "602400", "speed-": "602500", "effect-next": "602c00", "effect-prev": "607300", "color-next": "602a00", "color-prev": "607400",
    "profile1": "626d00", "profile2": "626e00", "profile3": "626f00", "launcher": "607700"}.items()}

MOUSE_BUTTONS = {name: triplet[1] for name, triplet in ACTIONS.items() if triplet[0] == 0x40}


def parse_action(text):
    """"esc", "lctrl+c", "vol+" gibi bir işi tuş haritasındaki üçlüye çevirir."""
    name = text.lower()
    if name in ACTIONS:
        return ACTIONS[name]
    if name in KEYS:
        return bytes((0x10, *KEYS[name]))
    *modifiers, last = name.split("+")
    if modifiers and all(KEYS.get(m, (0, 0))[0] for m in modifiers) and KEYS.get(last, (0, 0))[1]:
        mask = 0
        for m in modifiers:
            mask |= KEYS[m][0]
        return bytes((0x70, mask, KEYS[last][1]))
    raise ProtocolError(f"{text!r}: tuş, modifier+tuş (ör. lctrl+c) ya da şunlardan biri olmalı: " + " ".join(ACTIONS))


def action_text(triplet):
    """parse_action'ın tersi; makro ve gelişmiş tuşlar için açıklama, tanınmayan kodlar için ham byte'lar."""
    triplet = bytes(triplet)
    if name := next((n for n, t in ACTIONS.items() if t == triplet), None):
        return name
    if triplet[0] == 0x10 and (name := key_name(*triplet[1:])):
        return name
    if triplet[0] == 0x70 and triplet[1] and (name := key_name(0, triplet[2])):
        return "+".join([n for n, (mask, _) in KEYS.items() if mask & triplet[1]] + [name])
    if triplet == FN_KEY:
        return "fn"
    if triplet[0] in (MACRO, MACRO_COUNTED):
        return binding_text(triplet)
    return ADVANCED.get(triplet[0]) or triplet.hex(" ")


def find_slot(default_keys, name):
    """Tuşun slot numarası: varsayılan ana katmandaki (0x16) sırası."""
    if name.lower() not in KEYS:
        raise ProtocolError(f"bilinmeyen tuş: {name!r}. Adlar: " + " ".join(KEYS))
    want = bytes((0x10, *KEYS[name.lower()]))
    for slot in range(len(default_keys) // 3):
        if default_keys[slot * 3:slot * 3 + 3] == want:
            return slot
    raise ProtocolError(f"{name} bu klavyenin ana katmanında yok")


ADVANCED = {DKS: "DKS", MT: "MT", TGL: "TGL", SOCD: "SOCD", RS: "RS", END: "END"}


def advanced_record(area, triplet):
    """Tuş haritasındaki [tip, ofsL, ofsH] üçlüsünün gösterdiği kayıt."""
    start = u16(triplet, 1)
    length = area[start + 1] & (0x0F if triplet[0] == SOCD else 0xFF)  # SOCD: üst nibble = öncelik
    return area[start:start + 2 + length]


def advanced_groups(keys, area):
    """Kayıt ofseti -> (tür, kayıt, onu gösteren slotlar). Tuşlar ile kayıtlar uyuşmuyorsa hata verir."""
    groups = {}
    for slot in range(len(keys) // 3):
        t = keys[slot * 3:slot * 3 + 3]
        if t[0] in ADVANCED:
            start = u16(t, 1)
            record = advanced_record(area, t) if start + 1 < len(area) else b""
            if len(record) < 3 or record[0] != t[0] or start + len(record) > len(area):
                raise ProtocolError(f"slot {slot} geçersiz bir gelişmiş tuş kaydını gösteriyor, dokunulmadı")
            groups.setdefault(start, (t[0], record, []))[2].append(slot)
    for kind, record, slots in groups.values():
        if kind in (SOCD, RS) and set(slots) != {record[2], record[5]}:
            raise ProtocolError(f"slot {slots} ile gösterdikleri çift kaydı uyuşmuyor, dokunulmadı")
    return groups


def output_code(name):
    """Gelişmiş tuş kayıtlarındaki (tür, kod): 1 + HID usage, 2 + modifier maskesi, 3 + fare tuşu."""
    triplet = parse_action(name)
    if triplet[0] == 0x10 and any(triplet[1:]):
        return (1, triplet[2]) if triplet[2] else (2, triplet[1])
    if triplet[0] == 0x40:
        return 3, triplet[1]
    raise ProtocolError(f"{name!r}: gelişmiş tuşlar yalnız klavye ve fare tuşu gönderebilir")


def output_name(kind, code):
    triplet = {1: (0x10, 0, code), 2: (0x10, code, 0), 3: (0x40, code, 0)}.get(kind)
    return action_text(triplet) if triplet else f"<{kind}/{code:02x}>"


def parse_advanced(record, step):
    """Bir gelişmiş tuş kaydının anlamı; set_* fonksiyonlarının aldığı değerlerle aynı adlar."""
    kind, pair = record[0], lambda i: output_name(record[i], record[i + 1])
    try:
        if kind in (SOCD, RS):
            out = {"slots": (record[2], record[5]), "keys": (pair(3), pair(6))}
            if kind == SOCD:
                out["priority"] = next((n for n, v in SOCD_PRIORITY.items() if v == record[1] >> 4), "?")
        elif kind == MT:
            out = {"time": u16(record, 2), "hold": pair(4), "tap": pair(6)}
        elif kind == END:
            out = {"time": u16(record, 2), "press": pair(4), "release": pair(6)}
        elif kind == TGL:
            out = {"time": u16(record, 2), "key": pair(4)}
        else:
            tail = len(record) - 4
            low, high = u16(record, tail), u16(record, tail + 2)
            index = {low | DKS_DOWN: 1, high | DKS_DOWN: 2, high: 3, low: 4}
            outputs, p = [], 4
            for count in (record[2] & 15, record[2] >> 4, record[3] & 15, record[3] >> 4):
                if count:
                    outputs.append((pair(p), [(index[u16(record, q + 2)], index[u16(record, q + 4)]) for q in range(p, p + count * 6, 6)]))
                    p += count * 6
            out = {"points": (round(low * step, 4), round(high * step, 4)), "outputs": outputs}
    except (IndexError, KeyError):
        raise ProtocolError(f"{ADVANCED[kind]} kaydı tanınmayan bir biçimde: {record.hex(' ')}") from None
    return {"kind": ADVANCED[kind]} | out


def advanced_text(record, step):
    """Kaydın okunabilir özeti."""
    try:
        a = parse_advanced(record, step)
    except ProtocolError:
        return record.hex(" ")
    if a["kind"] == "DKS":
        spans = lambda s: ",".join(str(i) if i == j else f"{i}-{j}" for i, j in s)
        return "DKS {}/{} mm ".format(*a["points"]) + " ".join(f"{key}={spans(s)}" for key, s in a["outputs"])
    return a["kind"] + " " + {"MT": "dokun: {tap}, tut: {hold}, {time} ms", "TGL": "{key}, {time} ms", "END": "bas: {press}, bırak: {release}, {time} ms",
                              "SOCD": "{keys[0]}+{keys[1]} ({priority})", "RS": "{keys[0]}+{keys[1]}"}[a["kind"]].format(**{"time": 0, "keys": ()} | a)


def parse_dks_output(text):
    """"w=1-4", "space=1,3": tuş ve basılı kaldığı nokta aralıkları; tek sayı o noktada bir dokunuştur."""
    key, sep, spans = text.rpartition("=")
    if not key or not re.fullmatch(r"\d(-\d)?(,\d(-\d)?)*", spans):
        raise ProtocolError(f"{text!r}: tuş=1-4 ya da tuş=1,3 biçiminde olmalı")
    return key, [(int(span[0]), int(span[-1])) for span in spans.split(",")]


def parse_macros(area):
    """Makro alanı -> yuva başına [(sonraki olaya kadar ms, kod, tür | basış biti), ...]. Hiç yazılmamış alan sıfırdır."""
    if not any(area):
        return [[] for _ in range(MACRO_SLOTS)]
    bad = ProtocolError("makro alanı tanınmayan bir biçimde, dokunulmadı")
    count = u16(area, 4)
    if area[:2] != b"\xaa\x55" or MACRO_HEADER + count * 2 > len(area):
        raise bad
    macros = []
    for i in range(count):
        start = u16(area, MACRO_HEADER + i * 2)
        if start and start + 4 > len(area):
            raise bad
        end = start + 4 + u16(area, start) * 4 if start else 0
        if end > len(area):
            raise bad
        macros.append([(u16(area, p), area[p + 2], area[p + 3]) for p in range(start + 4, end, 4)] if start else [])
    return macros + [[] for _ in range(MACRO_SLOTS - count)]


def format_macros(macros, size):
    """parse_macros'un tersi: başlık, yuva adresleri, sonra her dolu makro için [olay sayısı, 0, olaylar]."""
    le = lambda n: n.to_bytes(2, "little")
    table, body = b"", b""
    for events in macros:
        table += le(MACRO_HEADER + len(macros) * 2 + len(body) if events else 0)
        if events:
            body += le(len(events)) + bytes(2) + b"".join(le(ms) + bytes((code, kind)) for ms, code, kind in events)
        if MACRO_HEADER + len(macros) * 2 + len(body) > size:
            raise ProtocolError("makro alanı dolu")
    return (b"\xaa\x55" + le(size) + le(len(macros)) + bytes(2) + table + body).ljust(size, b"\0")


def parse_macro_words(words, delay):
    """"a", "lctrl+c", "a:down", "a:up" ve "50ms" sözcüklerini olaylara çevirir. Süre, önceki olaydan sonraki beklemedir."""
    def valid(ms):
        if not 1 <= ms <= 0xFFFF:
            raise ProtocolError("makro süresi 1-65535 ms arasında olmalı")
        return ms

    valid(delay)
    events, held = [], []
    for word in words:
        if m := re.fullmatch(r"([0-9]+)ms", word):
            if not events:
                raise ProtocolError(f"{word}: süre bir tuştan sonra gelmeli")
            events[-1] = (valid(int(m[1])), *events[-1][1:])
            continue
        names, _, action = word.lower().partition(":")
        names = names.split("+")
        if action not in ("", "down", "up") or ":" in word and not action:
            raise ProtocolError(f"{word!r}: tuş, tuş+tuş, tuş:down, tuş:up ya da 50ms biçiminde olmalı")
        for name in names:
            if name not in KEYS and name not in MOUSE_BUTTONS:
                raise ProtocolError(f"bilinmeyen tuş: {name!r}. Adlar: " + " ".join([*KEYS, *MOUSE_BUTTONS]))
        steps = [(n, True) for n in names if action != "up"] + [(n, False) for n in reversed(names) if action != "down"]
        for name, down in steps:
            modifier, usage = KEYS.get(name, (0, 0))
            key = (MOUSE_BUTTONS[name], MACRO_MOUSE) if name in MOUSE_BUTTONS else (usage, MACRO_KEY) if usage else (modifier, MACRO_MODIFIER)
            if down == (key in held):
                raise ProtocolError(f"{word!r}: {name} zaten " + ("basılı" if down else "basılı değil"))
            held.append(key) if down else held.remove(key)
            events.append((delay, key[0], key[1] | (MACRO_DOWN if down else 0)))
    if not events:
        raise ProtocolError("makro için en az bir tuş verin")
    if held:
        raise ProtocolError("makro bitince basılı kalan tuş var, :up ekleyin")
    return events


def key_name(modifier, usage):
    return next((name for name, value in KEYS.items() if value == (modifier, usage)), None)


def macro_words(events):
    """parse_macro_words'ün okuyabileceği yazım; tanınmayan olaylar ham gösterilir."""
    words = []
    for ms, code, kind in events:
        name = {MACRO_KEY: key_name(0, code), MACRO_MODIFIER: key_name(code, 0),
                MACRO_MOUSE: next((n for n, button in MOUSE_BUTTONS.items() if button == code), None)}.get(kind & ~MACRO_DOWN)
        words += [f"{name or f'<{kind & ~MACRO_DOWN}/{code:02x}>'}:{'down' if kind & MACRO_DOWN else 'up'}", f"{ms}ms"]
    return words


def macro_bindings(keys):
    """Tuş haritasında makroya bağlı yerler: slot -> yuva (0'dan)."""
    return {i // 3: keys[i + 1] for i in range(0, len(keys), 3) if keys[i] in (MACRO, MACRO_COUNTED)}


def binding_text(triplet):
    how = f"{triplet[2]} kez" if triplet[0] == MACRO_COUNTED else next((n for n, v in MACRO_MODES.items() if v == triplet[2]), triplet[2])
    return f"M{triplet[1] + 1} ({how})"


def travel_patch(slot, info, rt_step, press=None, release=None, rt=None, rt_press=None, rt_release=None,
                 bottom_dead=None, top_dead=None, switch=None):
    """Bir travel slotunun yeni hâli. Verilmeyen alanlar aynen kalır."""
    if all(v is None for v in (press, release, rt, rt_press, rt_release, bottom_dead, top_dead, switch)):
        raise ProtocolError("değiştirilecek bir travel değeri verin")
    out, step = bytearray(slot), info["step_mm"]

    def put(offset, mask, mm, limits, grid, name):
        if mm is None:
            return
        if not limits[0] <= mm <= limits[1]:                    # nan de burada elenir
            raise ProtocolError(f"{name} {limits[0]}-{limits[1]} mm arasında olmalı")
        if abs(mm / grid - round(mm / grid)) > 1e-6:
            raise ProtocolError(f"{name} {grid} mm'nin katı olmalı")
        out[offset:offset + 2] = (u16(out, offset) & ~mask | round(mm / step)).to_bytes(2, "little")

    rt_limits = (max(info["rt_range_mm"][0], rt_step), info["rt_range_mm"][1])
    put(0, 0xFFFF, press, info["actuation_range_mm"], step, "press")
    put(2, 0xFFFF, release, info["actuation_range_mm"], step, "release")
    put(4, 0x1FFF, rt_press, rt_limits, rt_step, "rt-press")
    put(6, 0x1FFF, rt_release, rt_limits, rt_step, "rt-release")
    dead_limits = (0, info["bottom_deadzone_max_mm"])
    put(8, 0x0FFF, bottom_dead, dead_limits, step, "alt deadzone")
    if top_dead is not None and len(out) < 12:
        raise ProtocolError("bu klavyede üst deadzone ayarı yok")
    put(10, 0xFFFF, top_dead, dead_limits, step, "üst deadzone")
    if switch is not None:
        if switch not in range(len(SWITCH_TYPES)):
            raise ProtocolError("switch türü " + ", ".join(f"{i} ({n})" for i, n in enumerate(SWITCH_TYPES)) + " olmalı")
        out[9] = out[9] & 0x0F | switch << 4
    if rt is not None:
        out[5] = out[5] & ~0x40 | (0x40 if rt else 0)
    if press is not None or release is not None or bottom_dead is not None:
        t = parse_travel_slot(out, step)
        if t["release"] > t["press"]:
            raise ProtocolError(f"release ({t['release']} mm) press'ten ({t['press']} mm) büyük olamaz, ikisini birlikte verin")
        if round(t["press"] + t["bottom_dead"], 4) > info["actuation_range_mm"][1]:
            raise ProtocolError(f"press + alt deadzone ({t['bottom_dead']} mm) {info['actuation_range_mm'][1]} mm'yi aşamaz")
    return bytes(out)


# ---------------------------------------------------------------- CLI

def show(title, items):
    print(f"\n[{title}]")
    for k, v in items:
        print(f"  {k:<28} {v}")


def dump(kb, info):
    prof = kb.read(GET_PROFILE, 64)[0]
    func = kb.read(GET_FUNCTION, info["function_bytes"])
    show("durum", [
        ("profil (1-3)", prof + 1),
        ("polling (byte 45)", {0: "8K", 1: "4K", 2: "2K", 3: "1K"}.get(func[45], func[45])),
        ("Win kilidi (12)", func[12]), ("6KRO (13)", func[13]), ("WASD/ok takası (14)", func[14]),
        ("Mac modu (26)", func[26]), ("travel ön ayarı (58)", func[58]), ("performans modu (63)", func[63]),
        ("fonksiyon alanı (ham)", func.hex(" ")),
    ])
    default, keys, fn = (kb.read(c, info["keymap_bytes"]) for c in (GET_DEFAULT_KEYS, GET_KEYS, GET_FN_KEYS))
    travel = kb.read(GET_TRAVEL, info["travel_bytes"])
    adv = kb.read(GET_ADVANCED, info["advanced_bytes"])
    colors = kb.read(GET_COLORS, info["keymap_bytes"])
    size = info["travel_slot_bytes"]
    print("\n[tuşlar]  slot  varsayılan  aktif     Fn        özel renk  travel")
    for slot in range(info["keymap_bytes"] // 3):
        d, k, f = (m[slot * 3:slot * 3 + 3] for m in (default, keys, fn))
        if not any(d):
            continue
        s = travel[slot * size:(slot + 1) * size]
        line = f"          {slot:4}  {d.hex(' ')}    {k.hex(' ')}  {f.hex(' ')}  {colors[slot * 3:slot * 3 + 3].hex()}     "
        if len(s) == size:
            t = parse_travel_slot(s, info["step_mm"])
            line += f"{t['press']:.3f}/{t['release']:.3f} RT={'açık' if t['rt'] else 'kapalı'} {t['rt_press']:.3f}/{t['rt_release']:.3f} ölü={t['bottom_dead']:.3f} sw={t['switch']}"
        if k[0] in ADVANCED:
            line += f"  {advanced_text(advanced_record(adv, k), info['step_mm'])}"
        if k[0] in (MACRO, MACRO_COUNTED):
            line += "  makro: " + binding_text(k)
        print(line)
    show_macros(kb, info)


def changes(old, new):
    return [(i, a, b) for i, (a, b) in enumerate(zip(old, new)) if a != b]


def watch(kb, info):
    size = info["function_bytes"]
    old = kb.read(GET_FUNCTION, size)
    print(f"\nbaşlangıç: {old.hex(' ')}\nizleniyor, tuşlara basabilirsiniz (Ctrl+C ile çık)", flush=True)
    start = time.monotonic()
    while True:
        time.sleep(0.1)
        new = kb.read(GET_FUNCTION, size)
        if diff := changes(old, new):
            print(f"{time.monotonic() - start:6.1f} sn  " + ", ".join(f"byte {i}: {a:02x} → {b:02x}" for i, a, b in diff), flush=True)
            old = new


def backup_dir():
    return pathlib.Path(os.environ.get("XDG_STATE_HOME") or pathlib.Path.home() / ".local/state") / "fgg-hid"


def parse_color(text, alternative=""):
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", text):
        raise ProtocolError(f"{text!r}: renk RRGGBB (ör. ff6000){alternative} olmalı")
    return bytes.fromhex(text.removeprefix("#"))


def light_patch(info, command, value):
    """Işık komutunu {ofset: byte} değişikliğine çevirir."""
    if command == "color":
        if value == "rainbow":
            return {COLOR_MODE: 1}
        return {COLOR_MODE: 0} | dict(enumerate(parse_color(value, " ya da rainbow"), RGB))
    if command == "direction":
        if value not in DIRECTIONS:
            raise ProtocolError("direction " + "|".join(DIRECTIONS) + " olmalı")
        return {DIRECTION: DIRECTIONS[value]}
    if command == "trigger-color":
        if value not in map(str, range(TRIGGER_COLORS)):
            raise ProtocolError(f"trigger-color 0-{TRIGGER_COLORS - 1} arasında olmalı")
        return {TRIGGER_COLOR: int(value)}
    top = {"brightness": info["light_level_max"], "speed": info["light_speed_max"], "effect": len(EFFECTS) - 1}[command]
    if not re.fullmatch(r"[0-9]{1,3}", value) or int(value) > top:
        raise ProtocolError(f"{command} 0-{top} arasında bir sayı olmalı")
    n = int(value)
    # Cihazda hız terstir: küçük byte daha hızlı.
    return {"brightness": {BRIGHTNESS: n}, "speed": {SPEED: top - n}, "effect": {EFFECT: n}}[command]


def read_area(kb, info, name):
    get_cmd, _, size = AREAS[name]
    return kb.read(get_cmd, info[size]) if size else kb.read(get_cmd, 64)[:1]


class Result(NamedTuple):
    label: str
    written: bool                 # False: zaten istenen hâldeydi
    backups: list


def print_result(result):
    if result.written:
        print(f"\n{result.label}: yazıldı, geri okunarak doğrulandı\nyedek: " + ", ".join(map(str, result.backups)))
    else:
        print(f"\n{result.label}: zaten ayarlı, yazılmadı")


def commit(kb, info, label, steps, backups):
    """Bütün ayar yazmaları buradan geçer: yedekle, sırayla yaz, geri oku; bir sorun çıkarsa hepsini geri al.

    steps: (AREAS'taki ad, eski, yeni). backups None ise yedek yazılmaz (yalnız Draft için).
    """
    if info["product_id"] != PID:
        raise ProtocolError("yazma yalnızca MAD 60 V2 için açık, bu model denenmedi")
    steps = [s for s in steps if s[1] != s[2]]
    if not steps:
        return Result(label, False, [])
    saved = []
    if backups is not None:
        backups.mkdir(parents=True, exist_ok=True)
        stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**9:09}"
        profile = kb.read(GET_PROFILE, 64)[0] + 1
        for name, old, _ in steps:
            saved.append(backups / f"{name}-p{profile}-{stamp}.hex")
            saved[-1].write_text(old.hex(" ") + "\n")
    files = ", ".join(map(str, saved))
    try:
        for name, _, new in steps:
            kb.write(AREAS[name][1], new)
        for name, _, new in steps:
            if diff := changes(new, read_area(kb, info, name)):
                raise ProtocolError(f"geri okunan {name} alanı farklı: " + ", ".join(f"byte {i}: {a:02x} yerine {b:02x}" for i, a, b in diff[:8]))
    except ProtocolError as e:
        restored = True
        for name, old, _ in reversed(steps):
            try:
                kb.write(AREAS[name][1], old)
                restored &= read_area(kb, info, name) == old
            except ProtocolError:
                restored = False
        state = "eski hâline döndürüldü" if restored else "ESKİ HÂLİNE DÖNDÜRÜLEMEDİ"
        raise ProtocolError(f"{e}; {state}, yedek: {files}") from e
    return Result(label, True, saved)


class Draft:
    """Ayarların bellekteki kopyası. set_* fonksiyonları klavye yerine buna uygulanabilir (backups=None);
    biriken değişiklikler apply ile tek işlemde yazılır."""

    def __init__(self, kb, info):
        areas = {get: info[size] if size else 64 for get, _, size in AREAS.values()}
        fixed = {GET_DEFAULT_KEYS: info["keymap_bytes"], GET_DEFAULT_FN_KEYS: info["keymap_bytes"],
                 GET_DEFAULT_FUNCTION: info["function_bytes"], GET_FN_LOCKS: FN_LOCKS_BYTES}
        self.data = {cmd: kb.read(cmd, size) for cmd, size in (areas | fixed).items()}
        self.original = dict(self.data)

    def read(self, cmd, total):
        return self.data[cmd][:total]

    def write(self, cmd, data):
        self.data[next(get for get, put, _ in AREAS.values() if put == cmd)] = bytes(data)

    def revert(self):
        self.data = dict(self.original)

    def changes(self):
        """[(alan, klavyedeki, taslaktaki), ...]"""
        return [(name, self.original[get], self.data[get]) for name, (get, _, _) in AREAS.items() if self.original[get] != self.data[get]]

    def apply(self, kb, info, backups, label="arayüzdeki değişiklikler"):
        """Taslağı klavyeye yazar. Fonksiyon alanında yalnız değiştirilen byte'lar yazılır (Fn kısayolları da onu değiştirir);
        öbür alanlar taslak alındığından beri değişmişse reddeder."""
        stale = ProtocolError("klavyedeki ayarlar bu sırada değişti, yenileyin")
        if kb.read(GET_PROFILE, 1) != self.original[GET_PROFILE][:1]:
            raise stale
        steps = []
        for name, old, new in self.changes():
            now = read_area(kb, info, name)
            if name == "function":
                old, new = now, patched(now, {i: b for i, _, b in changes(old, new)})
            elif now != old:
                raise stale
            steps.append((name, old, new))
        result = commit(kb, info, label, steps, backups)
        for name, _, new in steps:
            self.data[AREAS[name][0]] = new
        self.original = dict(self.data)
        return result


def patch_function(kb, info, label, patch, backups):
    """Fonksiyon alanında yalnız patch'teki {ofset: byte} değerlerini değiştirir."""
    old = read_area(kb, info, "function")
    return commit(kb, info, label, [("function", old, patched(old, patch))], backups)


def set_light(kb, info, command, value, backups):
    patch = light_patch(info, command, value)
    label = f"{command} {value}" + (f" ({EFFECTS[patch[EFFECT]]})" if EFFECT in patch else "")
    return patch_function(kb, info, label, patch, backups)


def set_polling(kb, info, rate, backups):
    if rate not in POLLING:
        raise ProtocolError("polling " + "|".join(reversed(POLLING)) + " olmalı")
    return patch_function(kb, info, f"polling {rate}", {POLLING_BYTE: POLLING[rate]}, backups)


def set_profile(kb, info, number, backups):
    """Kullanıcıya 1-3, cihazda 0-2. Profil değişince bütün ayar alanları da o profilinkiler olur."""
    if number not in ("1", "2", "3"):
        raise ProtocolError("profil 1-3 arasında olmalı")
    return commit(kb, info, f"profil {number}", [("profile", read_area(kb, info, "profile"), bytes([int(number) - 1]))], backups)


def option_value(function, name):
    """Bir cihaz ayarının şimdiki değeri: on | off ya da dakika."""
    if name == "light-off":
        return str(-(-u16(function, LIGHT_OFF_BYTE) // 60))
    return "on" if function[OPTIONS[name][0]] else "off"


def set_option(kb, info, name, value, backups):
    if name == "light-off":
        if not re.fullmatch(r"[0-9]{1,4}", value) or not 1 <= int(value) <= LIGHT_OFF_MAX_MIN:
            raise ProtocolError(f"light-off 1-{LIGHT_OFF_MAX_MIN} dakika olmalı")
        seconds = int(value) * 60
        patch = {LIGHT_OFF_BYTE: seconds & 0xFF, LIGHT_OFF_BYTE + 1: seconds >> 8}
    elif name not in OPTIONS or value not in ("on", "off"):
        raise ProtocolError("ayar on|off olmalı: " + ", ".join(OPTIONS) + "; ya da light-off <dakika>")
    else:
        patch = {OPTIONS[name][0]: int(value == "on")}
    return patch_function(kb, info, f"{name} {value}", patch, backups)


def show_options(kb, info):
    function = read_area(kb, info, "function")
    show("ayarlar", [(f"{name} {option_value(function, name)}", text) for name, (_, text) in OPTIONS.items()] + [
        (f"light-off {option_value(function, 'light-off')}", "bu kadar dakika basılmazsa ışığı kapat"),
        (f"performance {RT_STEP_MM.get(function[PERFORMANCE_BYTE], '?')}", "RT adımı (mm)")])


def parse_slots(default, names):
    """"caps", "w,a,s,d", "fn" ya da "all" -> slotlar."""
    slots = []
    for name in [names] if names in KEYS else names.split(","):      # "," da bir tuş adıdır
        if name.lower() == "all":
            slots += key_slots(default)
        elif name.lower() == "fn":
            slots += [i for i in key_slots(default) if default[i * 3:i * 3 + 3] == FN_KEY]
        else:
            slots.append(find_slot(default, name))
    return slots


def rt_step(function):
    if function[PERFORMANCE_BYTE] not in RT_STEP_MM:
        raise ProtocolError(f"bilinmeyen performans modu: {function[PERFORMANCE_BYTE]}")
    return RT_STEP_MM[function[PERFORMANCE_BYTE]]


def patched(data, patch):
    out = bytearray(data)
    for i, byte in patch.items():
        out[i] = byte
    return bytes(out)


def set_travel(kb, info, keys, backups, **values):
    """Bir ya da birkaç tuşun (parse_slots) travel ayarı. Uygulama gibi hazır ayarı da "özel" yapar."""
    slots = parse_slots(kb.read(GET_DEFAULT_KEYS, info["keymap_bytes"]), keys)
    function, old, size = read_area(kb, info, "function"), read_area(kb, info, "travel"), info["travel_slot_bytes"]
    new = bytearray(old)
    for slot in slots:
        cut = slice(slot * size, (slot + 1) * size)
        new[cut] = travel_patch(old[cut], info, rt_step(function), **values)
    label = f"{keys} travel " + " ".join(f"{k}={v}" for k, v in parse_travel_slot(new[slots[0] * size:][:size], info["step_mm"]).items()
                                         if len(slots) == 1 or values.get(k) is not None)
    steps = [("travel", old, bytes(new))]
    if new != old:
        steps.insert(0, ("function", function, patched(function, {PRESET_BYTE: PRESETS["custom"]})))
    return commit(kb, info, label, steps, backups)


def default_travel_slot(info):
    """Cihaz bilgisindeki fabrika değerleriyle bir slot (uygulamadaki buildDefaultKeyTravelTemplate)."""
    raw = lambda name: round(info[f"default_{name}_mm"] / info["step_mm"])
    words = [raw("press"), raw("release"), raw("rt_press") | (0x4000 if info["default_rt_enabled"] else 0), raw("rt_release"),
             info["default_switch_type"] << 12 | raw("bottom_deadzone"), raw("top_deadzone")]
    return b"".join(n.to_bytes(2, "little") for n in words)[:info["travel_slot_bytes"]]


def travel_preset(info, default_keys, travel, name, grid):
    """Uygulamadaki getPresetConfig/applyPreset. İki fark: RT, performans modunun adımına yuvarlanır; release press'i aşmaz."""
    names = lambda keys: {find_slot(default_keys, key) for key in keys if (0x10, *KEYS[key]) in present}
    present = {tuple(default_keys[i:i + 3]) for i in range(0, len(default_keys), 3)}
    wasd, game = names(WASD), names(GAME_KEYS)
    # press, RT, alt deadzone (mm)
    pick = {"balance": lambda slot: (1.0, 0.1, 0.1),
            "limit": lambda slot: (0.5, 0.005, 0.05) if slot in wasd else (1.0, 0.01, 0.05),
            "game": lambda slot: (1.0, 0.01, 0.1) if slot in wasd else (1.0 if slot in game else 1.5, 0.1, 0.1)}[name]
    size, out = info["travel_slot_bytes"], b""
    for slot in range(len(travel) // size):
        press, rt, dead = pick(slot)
        rt = max(grid, round(round(rt / grid) * grid, 4))
        out += travel_patch(default_travel_slot(info), info, grid, press=press, release=min(press, info["default_release_mm"]), rt=True, rt_press=rt,
                            rt_release=rt, bottom_dead=dead, switch=travel[slot * size + 9] >> 4)
    return out


def set_travel_preset(kb, info, name, backups):
    """Bütün tuşların travel ayarını hazır bir ayarla değiştirir; switch türleri kalır."""
    if name not in PRESETS or name == "custom":
        raise ProtocolError("hazır ayar " + "|".join(n for n in PRESETS if n != "custom") + " olmalı")
    function, old = read_area(kb, info, "function"), read_area(kb, info, "travel")
    new = travel_preset(info, kb.read(GET_DEFAULT_KEYS, info["keymap_bytes"]), old, name, rt_step(function))
    return commit(kb, info, f"travel hazır ayarı {name}", [("function", function, patched(function, {PRESET_BYTE: PRESETS[name]})), ("travel", old, new)], backups)


def set_performance(kb, info, step, backups):
    """RT adımını (mm) değiştirir ve uygulama gibi bütün travel değerlerini yeni adıma yuvarlar."""
    mode = next((m for m, mm in RT_STEP_MM.items() if str(mm) == str(step)), None)
    if mode is None:
        raise ProtocolError("performance " + "|".join(str(mm) for mm in reversed(RT_STEP_MM.values())) + " mm olmalı")
    function, old = read_area(kb, info, "function"), read_area(kb, info, "travel")
    grid, top, new = round(RT_STEP_MM[mode] / info["step_mm"]), round(info["actuation_range_mm"][1] / info["step_mm"]), bytearray(old)
    for start in range(0, len(old), info["travel_slot_bytes"]):
        for offset, mask in ((0, 0xFFFF), (2, 0xFFFF), (4, 0x3FFF), (6, 0x3FFF), (8, 0x0FFF)):
            word = u16(old, start + offset)
            value = word & mask
            if value or offset != 8:                              # alt deadzone 0 kalabilir
                value = min(top, max(grid, (2 * value + grid - 1) // (2 * grid) * grid))      # en yakın kat, tam ortadaysa küçüğü
            new[start + offset:start + offset + 2] = (word & ~mask | value).to_bytes(2, "little")
    return commit(kb, info, f"performans modu {step} mm", [("function", function, patched(function, {PERFORMANCE_BYTE: mode})), ("travel", old, bytes(new))], backups)


def set_advanced(kb, info, label, keys, kind, make_record, backups, off=False):
    """Tuşlara gelişmiş tuş kaydı bağlar, off ile kaldırır; kalan kayıtların ofsetlerini yeniden hesaplar.

    make_record, tuşların [slot, tür, kod] üçlülerini alıp kaydı döndürür. kind None ise off her türü kaldırır.
    """
    default, now = (kb.read(c, info["keymap_bytes"]) for c in (GET_DEFAULT_KEYS, GET_KEYS))
    area = kb.read(GET_ADVANCED, info["advanced_bytes"])
    slots = [find_slot(default, key) for key in keys]
    if len(set(slots)) != len(slots):
        raise ProtocolError("iki farklı tuş gerekir")
    triplet = lambda m, slot: bytes(m[slot * 3:slot * 3 + 3])
    groups = advanced_groups(now, area)
    if off and kind is None:                                     # çiftin tek tuşu verilse de çift birlikte kalkar
        slots = next((g[2] for g in groups.values() if slots[0] in g[2]), slots)
    same = next((start for start, g in groups.items() if set(g[2]) == set(slots) and (not off or kind in (None, g[0]))), None)
    if same is not None:
        del groups[same]
    elif off:
        raise ProtocolError(f"{' ve '.join(keys)} üzerinde {ADVANCED.get(kind, 'gelişmiş tuş')} yok")
    else:
        for name, slot in zip(keys, slots):
            if triplet(now, slot) != triplet(default, slot):
                raise ProtocolError(f"{name} zaten başka bir işleve atanmış ({action_text(triplet(now, slot))}), önce onu kaldırın")
    if not off:
        record = make_record([(slot, *((1, default[slot * 3 + 2]) if default[slot * 3 + 2] else (2, default[slot * 3 + 1]))) for slot in slots])
        groups[len(area)] = (kind, bytes(record), slots)         # en sona

    new_keys, new_area = bytearray(now), bytearray()
    for slot in slots:
        new_keys[slot * 3:slot * 3 + 3] = triplet(default, slot)
    for _, (group_kind, record, group_slots) in sorted(groups.items()):
        for slot in group_slots:
            new_keys[slot * 3:slot * 3 + 3] = bytes((group_kind, len(new_area) & 0xFF, len(new_area) >> 8))
        new_area += record
    if len(new_area) > len(area):
        raise ProtocolError("gelişmiş tuş alanı dolu")
    return commit(kb, info, label, [
        ("advanced", area, bytes(new_area.ljust(len(area), b"\0"))),
        ("keys", now, bytes(new_keys)),
    ], backups)


def set_socd(kb, info, key_a, key_b, backups, priority="last", off=False):
    """İki tuş birlikte basılınca hangisinin geçerli olacağı (Snap Tap)."""
    return set_advanced(kb, info, f"SOCD {key_a}+{key_b} " + ("kapalı" if off else priority), (key_a, key_b), SOCD,
                        lambda sides: (SOCD, SOCD_PRIORITY[priority] << 4 | 6, *sides[0], *sides[1]), backups, off)


def set_rs(kb, info, key_a, key_b, backups, off=False):
    """Rappy Snappy: iki tuştan daha derine basılan geçerlidir."""
    return set_advanced(kb, info, f"RS {key_a}+{key_b}" + (" kapalı" if off else ""), (key_a, key_b), RS,
                        lambda sides: (RS, 6, *sides[0], *sides[1]), backups, off)


def advanced_time(ms):
    if not 0 <= ms <= ADVANCED_TIME_MAX_MS:
        raise ProtocolError(f"süre 0-{ADVANCED_TIME_MAX_MS} ms arasında olmalı")
    return ms & 0xFF, ms >> 8


def set_mt(kb, info, key, tap, hold, time, backups):
    """Mod-Tap: kısa basış tap, time ms'den uzun basış hold gönderir."""
    record = (MT, 6, *advanced_time(time), *output_code(hold), *output_code(tap))
    return set_advanced(kb, info, f"{key} MT dokun: {tap}, tut: {hold}, {time} ms", (key,), MT, lambda _: record, backups)


def set_tgl(kb, info, key, output, time, backups):
    """Toggle: kısa basış tuşu basılı bırakır, yeniden basınca kalkar."""
    record = (TGL, 4, *advanced_time(time), *output_code(output))
    return set_advanced(kb, info, f"{key} TGL {output}, {time} ms", (key,), TGL, lambda _: record, backups)


def set_end(kb, info, key, press, release, time, backups):
    """Basınca bir tuş, bırakınca başka bir tuş gönderir."""
    record = (END, 6, *advanced_time(time), *output_code(press), *output_code(release))
    return set_advanced(kb, info, f"{key} END bas: {press}, bırak: {release}, {time} ms", (key,), END, lambda _: record, backups)


def dks_record(info, points, outputs):
    """points: (sığ, derin) mm. outputs: [(tuş, [(başlangıç, bitiş noktası), ...]), ...]; noktalar 1-4, eşitse dokunuş."""
    low, high = points
    least, most = info["actuation_range_mm"]
    if not least <= low < high <= most:
        raise ProtocolError(f"DKS noktaları {least}-{most} mm arasında ve ilki küçük olmalı")
    raw = [round(p / info["step_mm"]) for p in points]
    if any(abs(p / info["step_mm"] - n) > 1e-6 for p, n in zip(points, raw)):
        raise ProtocolError(f"DKS noktaları {info['step_mm']} mm'nin katı olmalı")
    if not 1 <= len(outputs) <= DKS_OUTPUTS:
        raise ProtocolError(f"DKS için 1-{DKS_OUTPUTS} tuş verin")
    at = (raw[0] | DKS_DOWN, raw[1] | DKS_DOWN, raw[1], raw[0])
    counts, body = [0] * DKS_OUTPUTS, b""
    for row, (key, spans) in enumerate(outputs):
        flat = [p for i, j in spans for p in ((i,) if i == j else (i, j))]
        if not flat or flat != sorted(set(flat)) or flat[0] < 1 or flat[-1] > DKS_POINTS:
            raise ProtocolError(f"{key}: DKS aralıkları 1-{DKS_POINTS} içinde, artan ve çakışmayan olmalı")
        counts[row] = len(spans)
        for i, j in spans:
            body += bytes(output_code(key)) + at[i - 1].to_bytes(2, "little") + at[j - 1].to_bytes(2, "little")
    body = bytes((counts[1] << 4 | counts[0], counts[3] << 4 | counts[2])) + body + b"".join(n.to_bytes(2, "little") for n in raw)
    return bytes((DKS, len(body))) + body


def set_dks(kb, info, key, points, outputs, backups):
    """Dynamic Keystroke: basış derinliğine göre en çok 4 ayrı tuş."""
    record = dks_record(info, points, outputs)
    return set_advanced(kb, info, f"{key} " + advanced_text(record, info["step_mm"]), (key,), DKS, lambda _: record, backups)


def clear_advanced(kb, info, key, backups):
    """Tuştaki gelişmiş ayarı kaldırır; SOCD ve RS'te çiftin öbür tuşu da varsayılana döner."""
    return set_advanced(kb, info, f"{key} gelişmiş ayarı kaldırıldı", (key,), None, None, backups, off=True)


def show_advanced(kb, info):
    default, keys = (kb.read(c, info["keymap_bytes"]) for c in (GET_DEFAULT_KEYS, GET_KEYS))
    groups = advanced_groups(keys, kb.read(GET_ADVANCED, info["advanced_bytes"]))
    name = lambda slot: key_name(*default[slot * 3 + 1:slot * 3 + 3]) or f"slot {slot}"
    show("gelişmiş tuşlar", [(", ".join(map(name, slots)), advanced_text(record, info["step_mm"])) for _, record, slots in groups.values()] or [("yok", "")])


def macro_slot(number):
    if not 1 <= number <= MACRO_SLOTS:
        raise ProtocolError(f"makro 1-{MACRO_SLOTS} arasında olmalı")
    return number - 1


def replace_macro(kb, info, number, events, label, backups):
    slot, old = macro_slot(number), read_area(kb, info, "macros")
    macros = parse_macros(old)
    if macros[slot] == events:
        return Result(label, False, [])
    macros[slot] = events
    return commit(kb, info, label, [("macros", old, format_macros(macros, len(old)))], backups)


def set_macro(kb, info, number, words, backups, delay=20):
    return replace_macro(kb, info, number, parse_macro_words(words, delay), f"M{number} = {' '.join(words)}", backups)


def bound_keys(kb, info):
    """(ad, üçlü) listesi: ana ve Fn katmanında makroya bağlı tuşlar."""
    default = kb.read(GET_DEFAULT_KEYS, info["keymap_bytes"])
    found = []
    for prefix, cmd in (("", GET_KEYS), ("Fn+", GET_FN_KEYS)):
        keys = kb.read(cmd, info["keymap_bytes"])
        for slot in macro_bindings(keys):
            found.append((prefix + (key_name(*default[slot * 3 + 1:slot * 3 + 3]) or f"slot {slot}"), keys[slot * 3:slot * 3 + 3]))
    return found


def clear_macro(kb, info, number, backups):
    slot = macro_slot(number)
    if users := [name for name, t in bound_keys(kb, info) if t[1] == slot]:
        raise ProtocolError(f"M{number} şu tuşlara bağlı, önce onları ayırın: " + ", ".join(users))
    return replace_macro(kb, info, number, [], f"M{number} silindi", backups)


def editable_key(kb, info, key, layer):
    """(varsayılan katman, şimdiki katman, tuşun byte ofseti); Fn tuşunu ve klavyenin kilitlediği Fn yerlerini reddeder."""
    area, default_cmd = LAYERS[layer]
    main = kb.read(GET_DEFAULT_KEYS, info["keymap_bytes"])
    if key.lower() == "fn":
        raise ProtocolError("Fn tuşunun görevi değiştirilemez")
    slot = find_slot(main, key)
    default = main if layer == "main" else kb.read(default_cmd, info["keymap_bytes"])
    if layer == "fn" and slot in fn_locks(kb):
        raise ProtocolError(f"Fn+{key} klavyede kilitli, değiştirilemez")
    return default, read_area(kb, info, area), slot * 3


def fn_locks(kb):
    """Fn katmanında klavyenin kilitlediği slotlar."""
    locks = kb.read(GET_FN_LOCKS, FN_LOCKS_BYTES)
    return {locks[i] for i in range(0, len(locks), 4) if locks[i:i + 4] != b"\xff" * 4}


def set_keys(kb, info, assignments, backups, layer="main"):
    """Tuşlara iş atar: {tuş: parse_action metni ya da varsayılan için None}. Diğer tuşlar aynen kalır."""
    area, new, labels = LAYERS[layer][0], None, []
    for key, action in assignments.items():
        default, old, start = editable_key(kb, info, key, layer)
        new = bytearray(old) if new is None else new
        if old[start] in ADVANCED:
            raise ProtocolError(f"{key} üzerinde {ADVANCED[old[start]]} var, önce onu kaldırın")
        new[start:start + 3] = default[start:start + 3] if action is None else parse_action(action)
        labels.append(("Fn+" if layer == "fn" else "") + f"{key} -> " + action_text(new[start:start + 3]))
    if new is None:
        raise ProtocolError("atanacak bir tuş verin")
    return commit(kb, info, ", ".join(labels), [(area, old, bytes(new))], backups)


def show_keymap(kb, info):
    """Varsayılandan farklı atamalar."""
    main, found = kb.read(GET_DEFAULT_KEYS, info["keymap_bytes"]), []
    for layer, (area, default_cmd) in LAYERS.items():
        default, now = kb.read(default_cmd, info["keymap_bytes"]), read_area(kb, info, area)
        for slot in key_slots(main):
            cut = slice(slot * 3, slot * 3 + 3)
            if now[cut] != default[cut]:
                name = key_name(*main[cut][1:]) or f"slot {slot}"
                found.append((("Fn+" if layer == "fn" else "") + name, f"{action_text(now[cut])}  (varsayılan: {action_text(default[cut])})"))
    show("değiştirilmiş tuşlar", found or [("yok", "")])


def bind_macro(kb, info, key, number, backups, mode="once", count=None, layer="main"):
    """Tuşa makro atar; sayı verilirse o kadar kez çalar, yoksa kipe göre durur."""
    default, old, start = editable_key(kb, info, key, layer)
    slot = macro_slot(number)
    if old[start] not in (MACRO, MACRO_COUNTED) and old[start:start + 3] != default[start:start + 3]:
        raise ProtocolError(f"{key} zaten başka bir işleve atanmış, önce onu kaldırın")
    if count is not None and not 1 <= count <= 255:
        raise ProtocolError("tekrar sayısı 1-255 arasında olmalı")
    if not parse_macros(read_area(kb, info, "macros"))[slot]:
        raise ProtocolError(f"M{number} boş, önce: macro set {number} …")
    triplet = bytes((MACRO, slot, MACRO_MODES[mode]) if count is None else (MACRO_COUNTED, slot, count))
    return commit(kb, info, f"{key} -> {binding_text(triplet)}", [(LAYERS[layer][0], old, old[:start] + triplet + old[start + 3:])], backups)


def unbind_macro(kb, info, key, backups, layer="main"):
    default, old, start = editable_key(kb, info, key, layer)
    if old[start] not in (MACRO, MACRO_COUNTED):
        raise ProtocolError(f"{key} bir makroya bağlı değil")
    return commit(kb, info, f"{key} varsayılana döndü", [(LAYERS[layer][0], old, old[:start] + default[start:start + 3] + old[start + 3:])], backups)


def show_macros(kb, info):
    macros, bound = parse_macros(read_area(kb, info, "macros")), bound_keys(kb, info)
    show("makrolar", [(f"M{i}", " ".join(macro_words(m))) for i, m in enumerate(macros, 1) if m] or [("yok", "")])
    if bound:
        show("makroya bağlı tuşlar", [(name, binding_text(t)) for name, t in bound])


def empty_bindings(keys, macros):
    """Boş bir makroyu gösteren slotlar."""
    bindings = macro_bindings(keys)
    filled = parse_macros(macros) if bindings else []
    return {slot for slot, m in bindings.items() if m >= len(filled) or not filled[m]}


def key_slots(default_keys):
    """Gerçek tuşların slotları; 10 00 00 ve 00 00 00 boş yerlerdir."""
    return [i for i in range(len(default_keys) // 3) if any(default_keys[i * 3 + 1:i * 3 + 3])]


def set_key_colors(kb, info, assignments, backups):
    """Özel ışık renkleri (0x19/0x1A): slot başına R G B. Atamalar "tuş[,tuş…]=RRGGBB" ya da "all=RRGGBB", soldan sağa."""
    default, old = kb.read(GET_DEFAULT_KEYS, info["keymap_bytes"]), read_area(kb, info, "colors")
    new = bytearray(old)
    for item in assignments:
        names, sep, color = item.rpartition("=")
        if not sep or not names:
            raise ProtocolError(f"{item!r}: tuş=RRGGBB biçiminde olmalı, ör. caps=ff6000")
        rgb = parse_color(color)
        for slot in parse_slots(default, names):
            new[slot * 3:slot * 3 + 3] = rgb
    return commit(kb, info, "keycolor " + " ".join(assignments), [("colors", old, bytes(new))], backups)


RESETS = {"keys": "ana katman ve gelişmiş tuşlar", "fn": "Fn katmanı", "travel": "tetikleme, RT, deadzone, switch türü",
          "settings": "ışık, polling ve cihaz ayarları", "macros": "bütün makrolar", "all": "hepsi"}


def reset_settings(kb, info, names, backups):
    """Seçilen bölümleri klavyenin bildirdiği fabrika değerleriyle yazar. Fabrika ayarı komutundan (0x20) farkı: yedekli ve geri alınabilir.

    Özel tuş renklerinin (0x19) fabrika değerini veren bir komut yok, onlara dokunulmaz.
    """
    if not names or not set(names) <= RESETS.keys():
        raise ProtocolError("sıfırlanacak bölüm " + ", ".join(RESETS) + " olmalı")
    parts = set(RESETS) if "all" in names else set(names)
    now = {name: read_area(kb, info, name) for name in ("function", "travel", "advanced", "macros", "keys", "fn_keys")}
    after = dict(now)
    default_function = kb.read(GET_DEFAULT_FUNCTION, info["function_bytes"])
    if "settings" in parts:
        after["function"] = patched(default_function, {i: now["function"][i] for i in (DYNAMIC_LIGHTING_BYTE, PRESET_BYTE)})
    if "travel" in parts:
        after["function"] = patched(after["function"], {PRESET_BYTE: default_function[PRESET_BYTE]})
        after["travel"] = default_travel_slot(info) * (len(now["travel"]) // info["travel_slot_bytes"])
    if "keys" in parts:
        after |= {"advanced": bytes(len(now["advanced"])), "keys": kb.read(GET_DEFAULT_KEYS, info["keymap_bytes"])}
    if "fn" in parts:
        after["fn_keys"] = kb.read(GET_DEFAULT_FN_KEYS, info["keymap_bytes"])
    if "macros" in parts:
        if macro_bindings(after["keys"]) or macro_bindings(after["fn_keys"]):
            raise ProtocolError("bazı tuşlar makrolara bağlı; keys ve fn bölümlerini de sıfırlayın ya da tuşları ayırın")
        after["macros"] = bytes(len(now["macros"]))
    return commit(kb, info, "varsayılana dönüş: " + ", ".join(names), [(name, now[name], after[name]) for name in AREAS if name in now], backups)


@contextlib.contextmanager
def quiet_terminal():
    """Ölçerken basılan tuşlar ekrana yazılmasın ve çıkınca kabuğa komut olarak gitmesin."""
    if not sys.stdin.isatty():
        yield
        return
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    quiet = termios.tcgetattr(fd)
    quiet[3] &= ~(termios.ECHO | termios.ICANON)
    termios.tcsetattr(fd, termios.TCSADRAIN, quiet)
    try:
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, saved)           # bekleyen tuşları da siler


def slot_names(kb, info):
    default = kb.read(GET_DEFAULT_KEYS, info["keymap_bytes"])
    return {i: "fn" if default[i * 3:i * 3 + 3] == FN_KEY else key_name(*default[i * 3 + 1:i * 3 + 3]) or f"slot {i}" for i in key_slots(default)}


def live_test(kb, info, seconds=None):
    """Basılan tuşların derinliğini yazar."""
    names, meter, deepest = slot_names(kb, info), TravelMeter(info["step_mm"]), {}
    end = None if seconds is None else time.monotonic() + seconds
    print("\ntuşlara basın, derinlik canlı yazılır (Ctrl+C ile çık)", flush=True)
    with quiet_terminal(), kb.measuring(TRAVEL_TEST):
        while end is None or time.monotonic() < end:
            if (event := kb.read_event(0.2)) and (m := meter.feed(*event)):
                _, slot, mm = m
                deepest[slot] = max(mm, deepest.get(slot, 0))
                bar = "█" * round(mm / info["max_travel_mm"] * 40)
                print(f"\r  {names.get(slot, slot):<10} {mm:5.3f} mm  en derin {deepest[slot]:5.3f}  {bar:<40}", end="", flush=True)
    print()


def calibrate(kb, info):
    print("""
KALİBRASYON klavyenin sakladığı ölçüm değerlerini değiştirir. Eski değerleri okuyan bir komut
bilinmiyor: YEDEKLENEMEZ ve GERİ ALINAMAZ. Yarım kalırsa bazı tuşlar yanlış algılanabilir.

Her tuşu sırayla sonuna kadar basın, dipte bekletin (hafifçe oynatabilirsiniz), "tamam" yazınca bırakın.
Her tuş için 2-3 kez yineleyin; aşırı kuvvet uygulamayın.""")
    if not sys.stdin.isatty() or input("\nBaşlamak için KALIBRE yazın: ").strip() != "KALIBRE":
        raise ProtocolError("kalibrasyon başlatılmadı")
    names, meter = slot_names(kb, info), CalibrationMeter()
    missing = dict(names)
    with quiet_terminal(), kb.measuring(CALIBRATION):
        while missing:
            if (event := kb.read_event(0.2)) and (m := meter.feed(*event)) and m[0] == "done" and missing.pop(m[1], None):
                print(f"  {names[m[1]]} tamam, kalan {len(missing)}" + (": " + " ".join(missing.values()) if len(missing) <= 10 else ""), flush=True)
        print("bütün tuşlar tamam, kaydediliyor")


class Backup(NamedTuple):
    id: str                       # zaman damgası; aynı işlemin dosyaları aynı damgayı taşır
    profile: Optional[int]        # 1-3, eski adlı dosyalarda bilinmiyor
    files: dict                   # alan adı -> dosya


def list_backups(backups):
    """En yeniden eskiye."""
    found = {}
    for path in backups.glob("*.hex"):
        m = re.fullmatch(r"(\w+)-(?:p([1-3])-)?(\d{8}-\d{6}(?:-\d{9})?)\.hex", path.name)
        if m and m[1] in AREAS:
            found.setdefault(m[3], Backup(m[3], int(m[2]) if m[2] else None, {})).files[m[1]] = path
    return [found[k] for k in sorted(found, reverse=True)]


def load_backup(kb, info, backup):
    """Yedeği commit adımlarına çevirir: (ad, şimdiki, yedekteki)."""
    steps = []
    for name in AREAS:
        if name in backup.files:
            old = read_area(kb, info, name)
            try:
                data = bytes.fromhex(backup.files[name].read_text())
            except ValueError:
                data = b""
            if len(data) != len(old):
                raise ProtocolError(f"{backup.files[name].name} bozuk: {len(old)} byte olmalı")
            steps.append((name, old, data))
    return steps


def show_backups(kb, info, backups):
    listed = list_backups(backups)
    print(f"\n[yedekler]  {backups}" + ("" if listed else "\n  yok"))
    for i, b in enumerate(listed, 1):
        try:
            count = sum(len(changes(old, new)) for _, old, new in load_backup(kb, info, b))
            state = f"şimdikinden {count} byte farklı" if count else "şimdikiyle aynı"
        except ProtocolError as e:
            state = str(e)
        d = b.id
        when = f"{d[:4]}-{d[4:6]}-{d[6:8]} {d[9:11]}:{d[11:13]}:{d[13:15]}"
        print(f"  {i:3}  {when}  profil {b.profile or '?'}  {'+'.join(sorted(b.files)):<14} {state}  ({b.id})")
    if listed:
        print("\ngeri yüklemek için: restore <no ya da parantezdeki kimlik>")


def restore(kb, info, which, backups):
    """Bir işlemin yedeğini geri yazar. Yazmadan önce şimdiki hâl de yedeklenir, yani restore da geri alınabilir."""
    listed = list_backups(backups)
    if which.isdecimal() and 1 <= int(which) <= len(listed):
        backup = listed[int(which) - 1]
    else:
        backup = next((b for b in listed if b.id == which), None)
    if backup is None:
        raise ProtocolError(f"{which!r} diye bir yedek yok, listelemek için: restore")
    profile = kb.read(GET_PROFILE, 64)[0] + 1
    if backup.profile not in (None, profile) and "profile" not in backup.files:
        raise ProtocolError(f"bu yedek profil {backup.profile} için alınmış, şu an profil {profile} seçili; önce: profile {backup.profile}")
    steps = load_backup(kb, info, backup)
    after = {name: new for name, _, new in steps}
    if "function" in after and after["function"][DYNAMIC_LIGHTING_BYTE] != kb.read(GET_FUNCTION, info["function_bytes"])[DYNAMIC_LIGHTING_BYTE]:
        raise ProtocolError("yedek Windows Dynamic Lighting ayarını değiştiriyor; bu klavyeyi yeniden bağlar, desteklenmiyor")
    if "keys" in after or "advanced" in after:
        keys, area = (after.get(n) or read_area(kb, info, n) for n in ("keys", "advanced"))
        advanced_groups(keys, area)
    if {"keys", "fn_keys", "macros"} & after.keys():
        now = {n: read_area(kb, info, n) for n in ("keys", "fn_keys", "macros")}
        broken = lambda areas: empty_bindings(areas["keys"] + areas["fn_keys"], areas["macros"])
        if broken(now | after) - broken(now):
            raise ProtocolError("bu yedek bir tuşu boş bir makroya bağlı bırakır; önce tuşu ayırın (macro unbind) ya da makroyu yükleyin")
    return commit(kb, info, f"yedek {backup.id} ({'+'.join(sorted(backup.files))})", steps, backups)


def selftest():
    # Elle hesap: 0x12 + 0x38 = 0x4a
    assert build_packet(0x12, length=56).hex() == "12000038" "4a00" "00"
    # 16 bit taşma ve little-endian adres
    p = build_packet(0x39, b"\xff" * 56, addr=0x0138)
    assert p[:4].hex() == "39380138" and u16(p, 4) == 0x39 + 0x38 + 0x01 + 0x38 + 56 * 0xFF
    assert len(to_report(p)) == 64
    s = bytes.fromhex("78006e000a400a002c1005 00".replace(" ", ""))
    assert parse_travel_slot(s, 0.01) == {"press": 1.2, "release": 1.1, "rt": True, "rt_press": 0.1,
                                          "rt_release": 0.1, "bottom_dead": 0.44, "switch": 1, "top_dead": 0.05}
    assert advanced_record(bytes.fromhex("0000" "8316010104030107" "ff"), bytes([0x83, 2, 0])).hex() == "8316010104030107"
    assert changes(b"\0\4\2", b"\0\4\3") == [(2, 2, 3)]
    print("selftest tamam")


def parse_args():
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)   # komuttan önce de sonra da geçerli
    common.add_argument("--pid", type=lambda s: int(s, 0), help="farklı model için ürün kimliği (ör. 0x3256), yalnızca okuma")
    common.add_argument("-v", "--verbose", action="store_true")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], parents=[common])
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="command", metavar="komut")
    add = lambda name, text: sub.add_parser(name, help=text, description=text, parents=[common])
    add("info", "cihaz bilgisi (varsayılan)")
    add("dump", "bütün okunabilir alanlar")
    add("watch", "fonksiyon alanındaki değişiklikleri izle")
    for name, text in zip(LIGHT_COMMANDS, ("parlaklık 0-4", "efekt hızı 0-4", "ışık efekti 0-18", "efekt yönü cw|ccw", "RRGGBB ya da rainbow", "efekt 16'nın renk seti 0-3")):
        add(name, text).add_argument("value")
    add("profile", "profil 1-3").add_argument("value")
    add("polling", "polling rate").add_argument("value", choices=list(reversed(POLLING)))
    add("keycolor", "tuş başına renk, efekt 17'de görünür").add_argument("assignments", nargs="+", metavar="TUŞ=RRGGBB",
        help="ör. caps=ff6000 w,a,s,d=00ff00 all=000000; soldan sağa uygulanır")
    add("restore", "yedekleri listele ya da birini geri yükle").add_argument("which", nargs="?", metavar="NO",
        help="listedeki numara ya da kimlik; verilmezse yedekler listelenir")
    p = add("travel", "tuşların tetikleme mesafesi, Rapid Trigger ve deadzone ayarı (mm)")
    p.add_argument("key", help="caps | w,a,s,d | fn | all")
    p.add_argument("--switch", type=int, choices=range(len(SWITCH_TYPES)), help=", ".join(f"{i}: {n}" for i, n in enumerate(SWITCH_TYPES)))
    for name in ("press", "release", "rt-press", "rt-release", "bottom-dead", "top-dead"):
        p.add_argument(f"--{name}", type=float, metavar="MM")
    p.add_argument("--rt", choices=("on", "off"))
    add("preset", "bütün tuşlara hazır travel ayarı").add_argument("value", choices=[n for n in PRESETS if n != "custom"])
    add("performance", "RT adımı (mm); travel değerleri de bu adıma yuvarlanır").add_argument("value", choices=[str(v) for v in reversed(RT_STEP_MM.values())])
    p = add("set", "cihaz ayarları; ad verilmezse hepsini göster")
    p.add_argument("name", nargs="?", choices=[*OPTIONS, "light-off"])
    p.add_argument("value", nargs="?", metavar="on|off|DAKİKA")
    p = add("map", "tuşa başka bir iş ata; tuş verilmezse değiştirilmiş tuşları göster")
    p.add_argument("key", nargs="?")
    p.add_argument("action", nargs="?", metavar="İŞ", help="esc | lctrl+c | " + " | ".join(ACTIONS))
    p.add_argument("--layer", choices=LAYERS, default="main", help="fn: Fn basılıyken geçerli katman")
    p.add_argument("--reset", action="store_true", help="tuşu varsayılanına döndür")
    p = add("socd", "iki tuş için SOCD (Snap Tap)")
    p.add_argument("key_a")
    p.add_argument("key_b")
    p.add_argument("--priority", choices=SOCD_PRIORITY, default="last", help="last: son basılan (Snap Tap), neutral: ikisi de iptal, first/second: hep o tuş")
    p.add_argument("--off", action="store_true", help="çifti kaldır")
    p = add("rs", "iki tuştan daha derine basılan geçerli olsun (Rappy Snappy)")
    p.add_argument("key_a")
    p.add_argument("key_b")
    p.add_argument("--off", action="store_true", help="çifti kaldır")
    timed = lambda p, ms: p.add_argument("--time", type=int, default=ms, metavar="MS", help=f"0-{ADVANCED_TIME_MAX_MS}, varsayılan {ms}")
    p = add("mt", "Mod-Tap: kısa basış ve basılı tutma ayrı tuş gönderir")
    p.add_argument("key")
    p.add_argument("--tap", required=True, metavar="TUŞ")
    p.add_argument("--hold", required=True, metavar="TUŞ")
    timed(p, 100)
    p = add("tgl", "Toggle: bir basış tuşu basılı bırakır, ikincisi kaldırır")
    p.add_argument("key")
    p.add_argument("output", metavar="TUŞ")
    timed(p, 100)
    p = add("end", "basınca bir tuş, bırakınca başka bir tuş gönder")
    p.add_argument("key")
    p.add_argument("--press", required=True, metavar="TUŞ")
    p.add_argument("--release", required=True, metavar="TUŞ")
    timed(p, 50)
    p = add("dks", "Dynamic Keystroke: derinliğe göre en çok 4 tuş, ör. dks w --points 1 3 --key w=1-4 --key lshift=2-3")
    p.add_argument("key")
    p.add_argument("--points", nargs=2, type=float, required=True, metavar="MM", help="sığ ve derin nokta; 1, 2 basarken, 3, 4 bırakırken geçilir")
    p.add_argument("--key", dest="outputs", action="append", required=True, metavar="TUŞ=ARALIK", help="1-4: 1'de basar 4'te bırakır; 1,3: iki dokunuş")
    p = add("advanced", "gelişmiş tuşları listele ya da birini kaldır")
    p.add_argument("clear", nargs="?", metavar="TUŞ", help="bu tuştaki gelişmiş ayarı kaldır")
    add("test", "tuş derinliğini canlı göster; hiçbir ayar yazmaz").add_argument("--seconds", type=float, help="bu kadar saniye sonra çık")
    add("test-off", "klavye test ya da kalibrasyon kipinde kaldıysa çıkar")
    add("calibrate", "manyetik switch kalibrasyonu; onay ister, geri alınamaz")
    add("reset", "varsayılana dön (yedeklenir, restore ile geri alınır)").add_argument("parts", nargs="+", metavar="BÖLÜM", choices=RESETS,
        help="; ".join(f"{k}: {v}" for k, v in RESETS.items()))
    p = add("macro", "makroları listele, yaz, sil; bir tuşa bağla")
    macro = p.add_subparsers(dest="action", metavar="işlem")
    sub_add = lambda name, text: macro.add_parser(name, help=text, description=text, parents=[common])
    sub_add("list", "makroları ve bağlı tuşları göster (varsayılan)")
    m = sub_add("set", "makroyu yaz, ör. macro set 1 lctrl+c 100ms lctrl+v")
    m.add_argument("number", type=int, metavar="NO", help=f"1-{MACRO_SLOTS}")
    m.add_argument("words", nargs="+", metavar="ADIM", help="a | lctrl+c | a:down | a:up | 50ms (önceki olaydan sonra bekle)")
    m.add_argument("--delay", type=int, default=20, metavar="MS", help="süre verilmeyen olaylardan sonraki bekleme, varsayılan 20")
    sub_add("clear", "makroyu sil").add_argument("number", type=int, metavar="NO")
    m = sub_add("bind", "tuşa makro ata")
    m.add_argument("key")
    m.add_argument("number", type=int, metavar="NO")
    m.add_argument("--layer", choices=LAYERS, default="main")
    how = m.add_mutually_exclusive_group()
    how.add_argument("--mode", choices=MACRO_MODES, default="once", help="once: bir kez; hold: basılıyken döner, bırakınca turu bitirir; "
                     "toggle: bir basış başlatır, ikincisi durdurur; hold-cut: basılıyken döner, bırakınca hemen durur")
    how.add_argument("--count", type=int, metavar="N", help="her basışta N kez çal, 1-255")
    m = sub_add("unbind", "tuşu varsayılanına döndür")
    m.add_argument("key")
    m.add_argument("--layer", choices=LAYERS, default="main")
    return ap.parse_args()


def run(kb, info, a):
    """Komutu çalıştırır; ayar yazan komutlar Result döndürür."""
    backups = backup_dir()
    if a.command in LIGHT_COMMANDS:
        return set_light(kb, info, a.command, a.value, backups)
    elif a.command == "profile":
        return set_profile(kb, info, a.value, backups)
    elif a.command == "polling":
        return set_polling(kb, info, a.value, backups)
    elif a.command == "keycolor":
        return set_key_colors(kb, info, a.assignments, backups)
    elif a.command == "restore":
        return restore(kb, info, a.which, backups) if a.which else show_backups(kb, info, backups)
    elif a.command == "travel":
        return set_travel(kb, info, a.key, backups, press=a.press, release=a.release, rt=None if a.rt is None else a.rt == "on",
                          rt_press=a.rt_press, rt_release=a.rt_release, bottom_dead=a.bottom_dead, top_dead=a.top_dead, switch=a.switch)
    elif a.command == "preset":
        return set_travel_preset(kb, info, a.value, backups)
    elif a.command == "performance":
        return set_performance(kb, info, a.value, backups)
    elif a.command == "set":
        return set_option(kb, info, a.name, a.value or "", backups) if a.name else show_options(kb, info)
    elif a.command == "test":
        live_test(kb, info, a.seconds)
    elif a.command == "test-off":
        for mode in (TRAVEL_TEST, CALIBRATION):
            kb._transact(build_packet(mode, b"\0"), 5.0)
        print("\ntest ve kalibrasyon kipleri kapatıldı")
    elif a.command == "calibrate":
        calibrate(kb, info)
    elif a.command == "reset":
        return reset_settings(kb, info, a.parts, backups)
    elif a.command == "map":
        if a.key is None:
            return show_keymap(kb, info)
        if a.reset == (a.action is not None):
            raise ProtocolError("bir iş ya da --reset verin, ör. map caps esc")
        return set_keys(kb, info, {a.key: a.action}, backups, a.layer)
    elif a.command == "macro":
        if a.action == "set":
            return set_macro(kb, info, a.number, a.words, backups, a.delay)
        elif a.action == "clear":
            return clear_macro(kb, info, a.number, backups)
        elif a.action == "bind":
            return bind_macro(kb, info, a.key, a.number, backups, a.mode, a.count, a.layer)
        elif a.action == "unbind":
            return unbind_macro(kb, info, a.key, backups, a.layer)
        else:
            show_macros(kb, info)
    elif a.command == "socd":
        return set_socd(kb, info, a.key_a, a.key_b, backups, a.priority, a.off)
    elif a.command == "rs":
        return set_rs(kb, info, a.key_a, a.key_b, backups, a.off)
    elif a.command == "mt":
        return set_mt(kb, info, a.key, a.tap, a.hold, a.time, backups)
    elif a.command == "tgl":
        return set_tgl(kb, info, a.key, a.output, a.time, backups)
    elif a.command == "end":
        return set_end(kb, info, a.key, a.press, a.release, a.time, backups)
    elif a.command == "dks":
        return set_dks(kb, info, a.key, a.points, [parse_dks_output(o) for o in a.outputs], backups)
    elif a.command == "advanced":
        return clear_advanced(kb, info, a.clear, backups) if a.clear else show_advanced(kb, info)
    else:
        show("cihaz bilgisi", info.items())
        if a.command == "dump":
            dump(kb, info)
        elif a.command == "watch":
            watch(kb, info)


def main():
    a = parse_args()
    if a.selftest:
        return selftest()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))       # ölçüm kipinden çıkış kodu çalışsın
    try:
        with Keyboard(pid=getattr(a, "pid", PID), verbose=getattr(a, "verbose", False)) as kb:
            # watch yalnız okur ve uzun sürer; kilidi tutarsa öbür programları bekletir
            with contextlib.nullcontext() if a.command == "watch" else device_lock():
                info = parse_device_info(kb.read(GET_DEVICE_INFO, 64))
                print(f"{kb.name}  ({kb.path.decode()})")
                if result := run(kb, info, a):
                    print_result(result)
                if a.command == "keycolor" and read_area(kb, info, "function")[EFFECT] != CUSTOM_EFFECT:
                    print(f"renkler efekt {CUSTOM_EFFECT} seçiliyken görünür: effect {CUSTOM_EFFECT}")
    except KeyboardInterrupt:
        print()
    except ProtocolError as e:
        sys.exit(f"hata: {e}")


if __name__ == "__main__":
    main()
