# fgg-hid

Configure the **MAD 60 V2** magnetic-switch keyboard from the Linux command line, without the FGG HUB V2 web app.

[English](#english) · [Türkçe](#türkçe) · [Full protocol notes (Turkish)](PROTOCOL.md)

Unofficial project, not affiliated with or endorsed by the keyboard's manufacturer. Use at your own risk.

## English

### What it does

- Actuation point, release point and Rapid Trigger, per key
- SOCD / Snap Tap key pairs
- Macros: record key sequences from the command line and assign them to keys
- Lighting: effect, brightness, speed, direction, colour, and a custom colour per key
- Lists the automatic backups and restores any of them
- Polling rate and onboard profile
- Reads device info, key maps and every setting above

It is a single Python file with no pip packages. The program's own messages are in Turkish.

| Keyboard | USB ID | Status |
|---|---|---|
| MAD 60 V2, firmware 1.19 | `28e9:3256` | reading and writing tested |
| Others that use FGG HUB V2 | various | untested; `--pid` allows reading only, writing is refused |

### Install

You need Python 3.9+ and hidapi:

| Distribution | Command |
|---|---|
| Debian, Ubuntu | `sudo apt install libhidapi-hidraw0` |
| Fedora | `sudo dnf install hidapi` |
| Arch | `sudo pacman -S hidapi` |

Then, from a copy of this repository:

```sh
./install.sh
```

Run it as your normal user; it asks for `sudo` itself. It installs two files:

- `/usr/local/bin/fgg-hid`
- `/etc/udev/rules.d/99-fgg-hid.rules`

To remove both, run `./install.sh --uninstall`. You can also run `./fgg_hid.py` directly without installing, once the udev rule is in place.

### udev permissions

By default only root can open the keyboard's configuration interface. The rule gives access to the user logged in at the machine, not to every account.

The same device nodes also carry key presses, so any program you run can read what you type on this keyboard while the rule is active. The official web app needs the same access on Linux.

If you still get a permission error, unplug the keyboard and plug it back in. The rule relies on systemd-logind (or elogind); over SSH, use `sudo fgg-hid`.

### Commands

```sh
fgg-hid                      # device info
fgg-hid dump                 # every readable setting, key by key
fgg-hid watch                # print setting bytes as they change (Ctrl+C to stop)

# Actuation and Rapid Trigger, in mm. Only the options you give are changed.
fgg-hid travel w --press 0.4 --release 0.2
fgg-hid travel w --rt on --rt-press 0.2 --rt-release 0.2
fgg-hid travel w --rt off

# SOCD
fgg-hid socd a d                       # Snap Tap: the last key pressed wins
fgg-hid socd a d --priority neutral    # both held: neither is sent
fgg-hid socd a d --priority first      # A always wins (second: D always wins)
fgg-hid socd a d --off                 # remove the pair

# Polling rate and profile
fgg-hid polling 8k                     # 1k, 2k, 4k, 8k
fgg-hid profile 2                      # 1-3; each profile has its own settings

# Lighting
fgg-hid brightness 3                   # 0-4
fgg-hid speed 2                        # 0-4, higher is faster
fgg-hid effect 10                      # 0-18, see below
fgg-hid direction ccw                  # cw or ccw
fgg-hid color ff6000                   # one colour, RRGGBB
fgg-hid color rainbow                  # multicolour

# Colour per key, visible with effect 17. Applied left to right; other keys keep their colour.
fgg-hid keycolor caps=ff6000
fgg-hid keycolor all=000000 w,a,s,d=00ff00 fn=0000ff
fgg-hid effect 17

# Macros, M1-M20
fgg-hid macro                                      # list macros and the keys they are on
fgg-hid macro set 1 lctrl+c 100ms lctrl+v          # write M1
fgg-hid macro set 2 lshift:down a b lshift:up --delay 10
fgg-hid macro bind caps 1                          # play once per press
fgg-hid macro bind caps 1 --count 3                # play 3 times (1-255)
fgg-hid macro bind caps 1 --mode hold              # see below
fgg-hid macro unbind caps                          # give the key its default back
fgg-hid macro clear 1

# Undo
fgg-hid restore                        # list backups, newest first
fgg-hid restore 1                      # restore the newest one

fgg-hid -v info                        # show raw packets
fgg-hid travel --help                  # options of one command
```

**Key names:** `a`–`z`, `0`–`9`, `esc` `tab` `caps` `enter` `backspace` `space` `menu`, `lshift` `lctrl` `lalt` `lwin` and their `r…` versions, and symbols such as `-` `[` `;`. Names follow the US (ANSI) layout. `keycolor` also accepts `fn` and `all`. Quote symbols the shell treats specially, for example `';'`.

**Effects:** 0 wave, 1 cloud, 2 neon, 3 vortex, 4 flower, 5 flight, 6 rain, 7 flow, 8 colour mix, 9 breathing, 10 static, 11 ripple, 12 laser, 13 single point, 14 spread, 15 scan, 16 transition, 17 custom, 18 off.

**Direction:** `cw` and `ccw` follow the clockwise and counter-clockwise icons in FGG HUB. In the app's own preview it only affects effects 0–3 and 14.

**Macro steps:** `a` taps a key, `lctrl+c` taps a combination, `a:down` and `a:up` press and release separately. `100ms` sets the wait after the step before it; other waits are 20 ms unless you give `--delay`. A macro that leaves a key pressed is refused.

**Macro modes:** `once` plays one time, `hold` repeats while held and finishes the round on release, `hold-cut` repeats while held and stops at once, `toggle` starts on one press and stops on the next. Only the main layer can be assigned. FGG HUB reads just the first 256 bytes of the macro area, so saving macros there may damage longer ones written here.

Macro and direction writes were checked by reading them back from the keyboard. How macros play when the key is pressed, and how each direction looks, comes from the app's source and has not been checked by hand.

**Travel limits:** press and release 0.1–3.4 mm, Rapid Trigger up to 3.0 mm. The Rapid Trigger step depends on the keyboard's performance mode and is 0.02 mm in mode 3.

### How writes are protected

Every write goes through the same steps:

1. Read the current setting and save it under `~/.local/state/fgg-hid/`.
2. Change only the bytes involved and write the area back.
3. Read it again and compare every byte. On any error or difference, write the old data back and report it.

Out-of-range values are refused before anything is sent. The factory-reset (`0x20`) and firmware (`0xB1`–`0xB7`) commands are deliberately not implemented.

### Restoring a backup

`fgg-hid restore` lists the backups and shows how much each one differs from the current settings. `fgg-hid restore 1` writes the newest one back, using the same protected steps.

- **It can be undone.** The state before the restore is backed up too, so running `restore 1` again reverses it.
- **Numbers shift** after every write. In scripts, use the ID shown in brackets instead.
- **A backup covers one whole area.** Restoring an old `travel` backup returns every key's travel to that moment, not just the key you changed then. `function` covers lighting, polling rate and the other general settings.
- **Backups belong to a profile.** A backup taken on another profile is refused until you switch to it. Files from the first version do not record their profile and are listed with `?`.

### Protocol in brief

- HID usage page `0xFF87`, usage `0x20`, report ID `0x06` in both directions, 64 bytes per report. There is no handshake.
- Longer data is sent in 56-byte chunks; the address is a byte offset.

| Byte | 0 | 1 | 2–3 | 4 | 5–6 | 7 | 8–63 |
|---|---|---|---|---|---|---|---|
| Field | `06` | command | address (LE) | length | checksum (LE) | result | data |

- The checksum is the low 16 bits of the sum of command, address, length and data bytes. It is not a CRC.
- Result is `55` for success and `0F` for failure. Replies echo the request's checksum.

| Read / write | Area |
|---|---|
| `12` / – | device info |
| `14` / `15` | lighting, polling rate and other general settings, 64 bytes |
| `17` / `18` | main key map, 3 bytes per key |
| `19` / `1A` | custom colours, R G B per key |
| `1B` / `1C` | macros, 2048 bytes |
| `30` / `31` | active profile |
| `38` / `39` | travel: actuation, Rapid Trigger, dead zones, 12 bytes per key |
| `3A` / `3B` | advanced key records (SOCD, DKS, MT, TGL, RS, END) |

[PROTOCOL.md](PROTOCOL.md) has all known commands and byte layouts, marked by how well each is verified.

### Development

```sh
python3 -m unittest          # write path, against a simulated keyboard
./fgg_hid.py --selftest      # packet encoding
```

## Türkçe

**MAD 60 V2** manyetik switch'li klavyeyi, FGG HUB V2 web uygulaması olmadan Linux komut satırından ayarlar.

Resmî olmayan bir projedir, klavyenin üreticisiyle bağlantısı yoktur. Sorumluluk kullanıcıya aittir.

### Neler yapar

- Tuş başına tetikleme mesafesi, bırakma mesafesi ve Rapid Trigger
- SOCD / Snap Tap tuş çiftleri
- Makro: komut satırından tuş dizisi yazma ve tuşlara atama
- Işık: efekt, parlaklık, hız, yön, renk ve tuş başına özel renk
- Otomatik yedekleri listeleme ve istediğinizi geri yükleme
- Polling rate ve klavye profili
- Cihaz bilgisini, tuş haritalarını ve yukarıdaki bütün ayarları okuma

Tek bir Python dosyasıdır, pip paketi istemez.

| Klavye | USB kimliği | Durum |
|---|---|---|
| MAD 60 V2, firmware 1.19 | `28e9:3256` | okuma ve yazma denendi |
| FGG HUB V2 kullanan diğerleri | çeşitli | denenmedi; `--pid` ile yalnızca okunur, yazma reddedilir |

### Kurulum

Python 3.9+ ve hidapi gerekir:

| Dağıtım | Komut |
|---|---|
| Debian, Ubuntu | `sudo apt install libhidapi-hidraw0` |
| Fedora | `sudo dnf install hidapi` |
| Arch | `sudo pacman -S hidapi` |

Sonra bu deponun bir kopyasında:

```sh
./install.sh
```

Normal kullanıcınızla çalıştırın, `sudo` parolasını kendisi ister. İki dosya kurar:

- `/usr/local/bin/fgg-hid`
- `/etc/udev/rules.d/99-fgg-hid.rules`

İkisini de kaldırmak için `./install.sh --uninstall` çalıştırın. udev kuralı kuruluysa `./fgg_hid.py` dosyasını doğrudan da çalıştırabilirsiniz.

### udev izinleri

Klavyenin ayar arayüzünü normalde yalnızca root açabilir. Kural, erişimi bütün hesaplara değil, bilgisayarın başında oturum açmış kullanıcıya verir.

Aynı aygıt düğümlerinden tuş basışları da geçer. Yani kural etkinken çalıştırdığınız her program bu klavyede yazdıklarınızı okuyabilir. Resmî web uygulaması da Linux'ta aynı erişimi ister.

Yine de izin hatası alırsanız klavyeyi çıkarıp takın. Kural systemd-logind (ya da elogind) ister; SSH üzerinden `sudo fgg-hid` kullanın.

### Komutlar

```sh
fgg-hid                      # cihaz bilgisi
fgg-hid dump                 # okunabilen bütün ayarlar, tuş tuş
fgg-hid watch                # değişen ayar byte'larını yaz (Ctrl+C ile çık)

# Tetikleme ve Rapid Trigger, mm. Yalnızca verdiğiniz değerler değişir.
fgg-hid travel w --press 0.4 --release 0.2
fgg-hid travel w --rt on --rt-press 0.2 --rt-release 0.2
fgg-hid travel w --rt off

# SOCD
fgg-hid socd a d                       # Snap Tap: son basılan tuş kazanır
fgg-hid socd a d --priority neutral    # ikisi de basılıysa hiçbiri gitmez
fgg-hid socd a d --priority first      # hep A kazanır (second: hep D)
fgg-hid socd a d --off                 # çifti kaldır

# Polling rate ve profil
fgg-hid polling 8k                     # 1k, 2k, 4k, 8k
fgg-hid profile 2                      # 1-3; her profilin ayarları ayrıdır

# Işık
fgg-hid brightness 3                   # 0-4
fgg-hid speed 2                        # 0-4, büyük değer daha hızlı
fgg-hid effect 10                      # 0-18, aşağıya bakın
fgg-hid direction ccw                  # cw ya da ccw
fgg-hid color ff6000                   # tek renk, RRGGBB
fgg-hid color rainbow                  # çok renkli

# Tuş başına renk, efekt 17'de görünür. Soldan sağa uygulanır, diğer tuşların rengi kalır.
fgg-hid keycolor caps=ff6000
fgg-hid keycolor all=000000 w,a,s,d=00ff00 fn=0000ff
fgg-hid effect 17

# Makrolar, M1-M20
fgg-hid macro                                      # makroları ve bağlı tuşları listele
fgg-hid macro set 1 lctrl+c 100ms lctrl+v          # M1'i yaz
fgg-hid macro set 2 lshift:down a b lshift:up --delay 10
fgg-hid macro bind caps 1                          # her basışta bir kez çal
fgg-hid macro bind caps 1 --count 3                # 3 kez çal (1-255)
fgg-hid macro bind caps 1 --mode hold              # aşağıya bakın
fgg-hid macro unbind caps                          # tuşu varsayılanına döndür
fgg-hid macro clear 1

# Geri alma
fgg-hid restore                        # yedekleri listele, en yenisi başta
fgg-hid restore 1                      # en yenisini geri yükle

fgg-hid -v info                        # ham paketleri göster
fgg-hid travel --help                  # tek bir komutun seçenekleri
```

**Tuş adları:** `a`–`z`, `0`–`9`, `esc` `tab` `caps` `enter` `backspace` `space` `menu`, `lshift` `lctrl` `lalt` `lwin` ve bunların `r…` hâlleri, `-` `[` `;` gibi semboller. Adlar ABD (ANSI) düzenine göredir. `keycolor` ayrıca `fn` ve `all` kabul eder. Kabuğun özel saydığı sembolleri tırnak içinde yazın, ör. `';'`.

**Efektler:** 0 dalga, 1 bulut, 2 neon, 3 girdap, 4 çiçek, 5 uçuş, 6 yağmur, 7 akış, 8 renk karışımı, 9 nefes, 10 sabit, 11 dalgacık, 12 lazer, 13 tek nokta, 14 yayılma, 15 tarama, 16 geçiş, 17 özel, 18 kapalı.

**Yön:** `cw` ve `ccw`, FGG HUB'daki saat yönü ve tersi simgelerine karşılık gelir. Uygulamanın kendi önizlemesinde yalnızca 0–3 ve 14 numaralı efektleri etkiler.

**Makro adımları:** `a` tuşa basıp bırakır, `lctrl+c` birlikte basar, `a:down` ve `a:up` basışı ve bırakışı ayırır. `100ms`, kendinden önceki adımdan sonraki beklemedir; diğer beklemeler `--delay` verilmezse 20 ms'dir. Sonunda basılı tuş bırakan makro reddedilir.

**Makro kipleri:** `once` bir kez çalar, `hold` basılıyken döner ve bırakınca turu bitirir, `hold-cut` basılıyken döner ve bırakınca hemen durur, `toggle` bir basışta başlar, ikincide durur. Yalnızca ana katmandaki tuşlara atanır. FGG HUB makro alanının yalnızca ilk 256 byte'ını okur; burada yazılmış daha uzun makrolar, orada makro kaydedilince bozulabilir.

Makro ve yön yazmaları klavyeden geri okunarak doğrulandı. Tuşa basınca makronun nasıl çaldığı ve yönlerin görünüşü uygulamanın kaynağına dayanır, elle denenmedi.

**Travel sınırları:** press ve release 0,1–3,4 mm, Rapid Trigger en çok 3,0 mm. Rapid Trigger adımı klavyenin performans moduna bağlıdır, mod 3'te 0,02 mm'dir. Komutta ondalık ayırıcı noktadır.

### Yazmalar nasıl korunuyor

Her yazma aynı adımlardan geçer:

1. Geçerli ayar okunur ve `~/.local/state/fgg-hid/` altına yedeklenir.
2. Yalnızca ilgili byte'lar değiştirilip alan geri yazılır.
3. Alan yeniden okunur ve bütün byte'lar karşılaştırılır. Hata ya da fark varsa eski veri geri yazılır ve bildirilir.

Sınır dışı değerler hiçbir şey gönderilmeden reddedilir. Fabrika ayarı (`0x20`) ve firmware (`0xB1`–`0xB7`) komutları bilerek eklenmedi.

### Yedekten geri yükleme

`fgg-hid restore` yedekleri ve her birinin şimdiki ayarlardan ne kadar farklı olduğunu listeler. `fgg-hid restore 1` en yenisini aynı korumalı adımlarla geri yazar.

- **Geri alınabilir.** Geri yüklemeden önceki hâl de yedeklenir; yeniden `restore 1` çalıştırmak işlemi tersine çevirir.
- **Numaralar her yazmada kayar.** Scriptlerde numara yerine parantez içindeki kimliği kullanın.
- **Bir yedek, alanın tamamını kapsar.** Eski bir `travel` yedeği yalnızca o gün değiştirdiğiniz tuşu değil, bütün tuşların travel ayarını o ana döndürür. `function` ışığı, polling rate'i ve diğer genel ayarları kapsar.
- **Yedekler profile aittir.** Başka profilde alınmış yedek, o profile geçmeden yüklenmez. İlk sürümün dosyalarında profil bilgisi yoktur, listede `?` görünür.

### Protokol özeti

- HID usage page `0xFF87`, usage `0x20`, iki yönde de report ID `0x06`, rapor başına 64 byte. El sıkışma yok.
- Uzun veri 56 byte'lık parçalarla gider; adres, byte ofsetidir.

| Byte | 0 | 1 | 2–3 | 4 | 5–6 | 7 | 8–63 |
|---|---|---|---|---|---|---|---|
| Alan | `06` | komut | adres (LE) | uzunluk | checksum (LE) | sonuç | veri |

- Checksum; komut, adres, uzunluk ve veri byte'ları toplamının alt 16 bitidir. CRC değildir.
- Sonuç başarılıysa `55`, başarısızsa `0F`. Yanıt, isteğin checksum'ını yineler.

| Okuma / yazma | Alan |
|---|---|
| `12` / – | cihaz bilgisi |
| `14` / `15` | ışık, polling rate ve diğer genel ayarlar, 64 byte |
| `17` / `18` | ana tuş haritası, tuş başına 3 byte |
| `19` / `1A` | özel renkler, tuş başına R G B |
| `1B` / `1C` | makrolar, 2048 byte |
| `30` / `31` | etkin profil |
| `38` / `39` | travel: tetikleme, Rapid Trigger, deadzone, tuş başına 12 byte |
| `3A` / `3B` | gelişmiş tuş kayıtları (SOCD, DKS, MT, TGL, RS, END) |

Bilinen bütün komutlar ve byte düzenleri, ne kadar doğrulandıklarıyla birlikte [PROTOCOL.md](PROTOCOL.md) dosyasında.

### Geliştirme

```sh
python3 -m unittest          # yazma yolu, sahte klavyeyle
./fgg_hid.py --selftest      # paket kodlama
```

## License / Lisans

[GPL-3.0-only](LICENSE)
