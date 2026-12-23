"""MAD 60 V2'nin tuş yerleşimi ve tuş adları. GTK'ya bağlı değildir."""
from typing import NamedTuple

import fgg_hid as core


class Key(NamedTuple):
    name: str                     # çekirdekteki ad (core.KEYS) ya da "fn"
    x: float                      # birim: 1u tuş genişliği
    y: int
    width: float


WIDTH, HEIGHT = 15, 5
_ROWS = (
    "esc 1 2 3 4 5 6 7 8 9 0 - = backspace:2",
    "tab:1.5 q w e r t y u i o p [ ] \\:1.5",
    "caps:1.75 a s d f g h j k l ; ' enter:2.25",
    "lshift:2.25 z x c v b n m , . / rshift:2.75",
    "lctrl:1.25 lwin:1.25 lalt:1.25 space:6.25 ralt:1.25 menu:1.25 rctrl:1.25 fn:1.25",
)


def _keys():
    for y, row in enumerate(_ROWS):
        x = 0.0
        for item in row.split():
            name, _, width = item.partition(":")
            yield Key(name, x, y, float(width or 1))
            x += float(width or 1)


KEYS = tuple(_keys())

LEGENDS = {
    "esc": "Esc", "backspace": "⌫", "tab": "Tab ⇥", "caps": "Caps", "enter": "Enter ⏎", "lshift": "⇧ Shift", "rshift": "⇧ Shift", "lctrl": "Ctrl",
    "rctrl": "Ctrl", "lwin": "Win", "rwin": "Win", "lalt": "Alt", "ralt": "Alt", "space": "", "menu": "Menü", "fn": "Fn",
}
# Listelerde ve tuşların üstünde görünen adlar; yazılmayanlar olduğu gibi gösterilir.
LABELS = {
    "esc": "Esc", "backspace": "Backspace", "tab": "Tab", "caps": "Caps Lock", "enter": "Enter", "space": "Boşluk", "menu": "Menü",
    "lshift": "Sol Shift", "rshift": "Sağ Shift", "lctrl": "Sol Ctrl", "rctrl": "Sağ Ctrl", "lwin": "Sol Win", "rwin": "Sağ Win",
    "lalt": "Sol Alt", "ralt": "Sağ Alt", "fn": "Fn", "prtsc": "Print Screen", "scrolllock": "Scroll Lock", "pause": "Pause",
    "insert": "Insert", "delete": "Delete", "home": "Home", "end": "End", "pgup": "Page Up", "pgdn": "Page Down",
    "left": "← Sol", "right": "→ Sağ", "up": "↑ Yukarı", "down": "↓ Aşağı", "numlock": "Num Lock", "numslash": "Num /", "numstar": "Num *",
    "numminus": "Num -", "numplus": "Num +", "numenter": "Num Enter", "numdot": "Num .", "iso": "ISO tuşu (< >)",
    "none": "İşlevsiz", "vol+": "Ses aç", "vol-": "Ses kıs", "mute": "Sessiz", "play": "Oynat / duraklat", "stop": "Durdur",
    "prev": "Önceki parça", "next": "Sonraki parça", "media": "Medya oynatıcı", "screen+": "Ekran parlaklığı +", "screen-": "Ekran parlaklığı −",
    "www": "Tarayıcı", "refresh": "Sayfayı yenile", "www-stop": "Sayfayı durdur", "back": "Geri", "forward": "İleri",
    "favorites": "Yer imleri", "search": "Ara", "computer": "Bilgisayar", "calc": "Hesap makinesi", "mail": "E-posta",
    "power": "Güç", "sleep": "Uyku", "wake": "Uyandır", "mouse-left": "Sol tık", "mouse-right": "Sağ tık", "mouse-middle": "Orta tık",
    "mouse-back": "Fare geri", "mouse-forward": "Fare ileri", "winlock": "Win kilidi", "wasd-swap": "WASD ↔ oklar (basılı tut)",
    "nkro": "NKRO değiştir (basılı tut)", "light+": "Işık +", "light-": "Işık −", "light-off": "Işığı kapat", "speed+": "Efekt hızı +",
    "speed-": "Efekt hızı −", "effect-next": "Sonraki efekt", "effect-prev": "Önceki efekt", "color-next": "Sonraki renk",
    "color-prev": "Önceki renk", "profile1": "Profil 1 (basılı tut)", "profile2": "Profil 2 (basılı tut)", "profile3": "Profil 3 (basılı tut)",
    "launcher": "Başlatıcı",
}
ACTION_GROUPS = {
    "Medya": ("play", "prev", "next", "stop", "mute", "vol-", "vol+", "media", "screen-", "screen+"),
    "Fare": tuple(core.MOUSE_BUTTONS),
    "Sistem": ("www", "back", "forward", "refresh", "www-stop", "favorites", "search", "computer", "calc", "mail", "sleep", "wake", "power", "none"),
    "Klavye işlevi": ("winlock", "wasd-swap", "nkro", "light+", "light-", "light-off", "speed+", "speed-", "effect-next", "effect-prev", "color-next",
                      "color-prev", "profile1", "profile2", "profile3", "launcher"),
}


def label(name):
    """Bir tuşun ya da işin görünen adı; "lctrl+c" gibi birleşimleri de çevirir."""
    if name in LABELS:
        return LABELS[name]
    if "+" in name:
        return " + ".join(label(part) for part in name.split("+"))
    return name.upper() if len(name) == 1 or name in core.KEYS else name


def legend(name):
    return LEGENDS.get(name, name.upper())


def short(triplet):
    """Tuşun üstüne sığan kısa atama adı."""
    if triplet[0] in (core.MACRO, core.MACRO_COUNTED):
        return f"M{triplet[1] + 1}"
    text = core.action_text(triplet)
    if triplet[0] == 0x70:
        return "+".join(LEGENDS.get(part, label(part)).removeprefix("⇧ ") for part in text.split("+"))
    return LEGENDS.get(text) or label(text)


def number(value, digits):
    return f"{value:.{digits}f}".replace(".", ",")


# Linux evdev kodu -> çekirdekteki ad. Kayıt fiziksel tuşa göredir: klavye düzeni Türkçe olsa da doğru tuş yazılır.
EVDEV_NAMES = dict(enumerate("esc 1 2 3 4 5 6 7 8 9 0 - = backspace tab q w e r t y u i o p [ ] enter lctrl a s d f g h j k l ; ' ` lshift \\ "
                             "z x c v b n m , . / rshift numstar lalt space caps f1 f2 f3 f4 f5 f6 f7 f8 f9 f10 numlock scrolllock "
                             "num7 num8 num9 numminus num4 num5 num6 numplus num1 num2 num3 num0 numdot".split(), 1)) | {
    86: "iso", 87: "f11", 88: "f12", 96: "numenter", 97: "rctrl", 98: "numslash", 99: "prtsc", 100: "ralt", 102: "home", 103: "up", 104: "pgup",
    105: "left", 106: "right", 107: "end", 108: "down", 109: "pgdn", 110: "insert", 111: "delete", 119: "pause", 125: "lwin", 126: "rwin", 127: "menu"}
