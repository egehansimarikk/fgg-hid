# FGG HUB V2 klavye HID protokolü

Kaynak: FGG HUB V2'nin ana JS paketi (173 008 satır); makro ve ışık yönü için FGG HUB 1.2.19 masaüstü paketi. Denenen cihaz: MAD 60 V2, `28E9:3256`, firmware 1.19.

Güven işaretleri:

- **[D]** gerçek cihazda doğrulandı
- **[K]** kaynak kodda açıkça yazıyor, cihazda denenmedi
- **[Ç]** çıkarım, kullanmadan önce doğrulayın

**Yazma** komutlarından şunlar cihazda denendi [D]: `0x15` (ışık, byte 1–8; polling, byte 45), `0x18` ve `0x3B` (SOCD çifti), `0x1A` (CapsLock'un özel rengi), `0x1C` (makrolar), `0x18` ile CapsLock'a makro atama, `0x31` (profil), `0x39` (travel, RT, ölü bölge, switch türü), `0x34` (Fn katmanı), `0x3B` (RS, MT, TGL, END, DKS), `0x15` (byte 10, 12–14, 23–24, 26, 58, 59, 61–63), `0x36` (gir/çık). Burada [D], klavyenin değeri sakladığı ve geri verdiği anlamına gelir; tuşa basınca olan davranış gözlenmedi. Diğer bütün yazma yapıları [K] düzeyindedir.

## 1. HID bağlantısı

| Alan | Komut arayüzü | Senkron arayüzü |
|---|---|---|
| Vendor ID | `0x28E9` (10473) [D] | aynı |
| Product ID | `0x3256` (12886), kaynaktaki proje adı MK653 [D] | aynı |
| Usage Page / Usage | `0xFF87` / `0x20` [D] | `0xFF88` / `0x21` [D] |
| Report ID | `0x06`, hem gönderim (Output) hem yanıt (Input) [D] | `0x07`, yalnızca Input [D] |
| Rapor boyu (ID hariç) | 63 byte [D] | 2 byte [D] |

- Feature report kullanılmaz.
- Linux'ta iki koleksiyon da aynı hidraw düğümündedir (USB arayüzü 1). Aynı düğümden Report 2 (NKRO), 3 (medya), 4 (sistem) ve 5 (fare) da gelir. Yanıt beklerken Report ID'ye göre süzün.
- Bootloader modunda Usage `0x30` olur (Usage Page yine `0xFF87`).
- Aynı protokolü kullanan 63 PID tanımlı, hepsi 63 byte'lık raporla. 2.4G alıcılar için 31 byte'lık bir boy da tanımlı (`DANGO_DATA_LENGTH`); o durumda veri parçası 56 yerine 24 byte'tır.

### El sıkışma ve kapanış

**El sıkışma yok.** `beginConnect` (`0x10`) ve `endConnect` (`0x11`) komut tablosunda tanımlı ama kodun hiçbir yerinde çağrılmıyor. Cihaz da `0x10` gönderilmeden yanıt veriyor [D].

Uygulamanın açılış sırası, hepsi okuma:

1. HID aygıtını aç, Report 6'yı dinle
2. `0x12` cihaz bilgisi (diğer alanların boyları buradan gelir)
3. `0x16` varsayılan tuş haritası
4. `0x14` ve `0x23` fonksiyon alanı (geçerli ve varsayılan)
5. `0x21`, `0x19`, `0x46` ışık verileri
6. `0x17`, `0x26`, `0x33`, `0x29` tuş katmanları
7. `0x38` travel alanı, `0x3A` gelişmiş tuşlar, `0x30` profil

Kapanışta komut gönderilmez, yalnızca HID tutamacı kapatılır. Canlı RGB açıksa önce `0x1E` ile kapatılır.

> 2.4G alıcı sorgusunda Report ID `0` ile giden 32 byte'lık bir `0x10` paketi var (`probeRealProductId`). Bu ayrı bir alıcı protokolüdür, `beginConnect` ile ilgisi yok.

## 2. Paket çerçevesi

Toplam 64 byte: Report ID + 63. [D]

| Ofset | Alan | Açıklama |
|---|---|---|
| 0 | Report ID | `0x06` |
| 1 | Command ID | |
| 2–3 | Address | verinin byte ofseti, little-endian |
| 4 | Length | bu paketteki veri boyu, en çok 56. Okurken **istenen** byte sayısı |
| 5–6 | Checksum | little-endian, aşağıya bakın |
| 7 | Result | gönderirken `0x00` |
| 8–63 | Data | en çok 56 byte, kalanı sıfır |

**Checksum:** Kod yorumlarında "CRC16" yazıyor ama CRC değil, **byte toplamının alt 16 biti**. Command ID'den son veri byte'ına kadar toplanır. Report ID toplama girmez; Checksum ve Result alanları toplanırken 0'dır.

```
sum = (cmd + addrL + addrH + len + Σdata) & 0xFFFF
0x12 okuma, 56 byte: 12+00+00+38 = 0x004A  →  06 12 00 00 38 4A 00 00 …
```

**Yanıt:**

- Aynı düzendedir. Command ID ve Address istekle aynı olmalıdır; eşleştirme bu üç byte ile yapılır.
- Result: `0x55` başarılı [D], `0x0F` başarısız [K].
- Yanıttaki Checksum alanı istektekinin **yankısıdır**, yanıt verisinin toplamı değildir [D]. Uygulama da onu denetlemez. Yanıtı bu alanla doğrulamaya çalışmayın.

**Uzun aktarımlar:** Veri 56 byte'lık parçalara bölünür, Address her parçada 56 artar, her parça ayrı onaylanır. Zaman aşımı 5 sn; yazmada paket başına 2 yeniden deneme, okumada yok. Canlı RGB'de zaman aşımı 200 ms ve yeniden deneme yok.

**Alan yazma kuralı:** Uygulama fonksiyon, tuş, travel ve gelişmiş tuş alanlarını hep **bütün olarak** yazar: önce oku, değiştir, tamamını geri yaz, tekrar oku.

## 3. Komut tablosu

"Boy", uygulamanın o komutta aktardığı toplam veridir. Köşeli parantezdeki değer bu klavyedekidir.

### Uygulamanın kullandıkları

| Komut | Ad | Yön | Boy ve içerik |
|---|---|---|---|
| `0x12` | getDeviceMessage | okuma | 64, bkz. 3.1 [D] |
| `0x14` / `0x15` | getdData / setData | okuma / yazma | fonksiyon alanı [64], bkz. 3.5 [okuma ve yazma D] |
| `0x16` | getKeyboard | okuma | varsayılan tuş haritası [384] [D] |
| `0x17` / `0x18` | getkeyMessage / setkeyMessage | okuma / yazma | ana katman [384] [okuma ve yazma D] |
| `0x19` / `0x1A` | get/setCustomLightMessage | okuma / yazma | özel RGB [384], bkz. 3.6 [okuma ve yazma D] |
| `0x1B` / `0x1C` | gethongMessage / sethongMessage | okuma / yazma | makrolar [2048], bkz. 3.8 [okuma ve yazma D] |
| `0x1D` | syncLightSetting | yazma | canlı RGB karesi |
| `0x1E` | closetbLightSetting | okuma | 64, canlı RGB modundan çıkar |
| `0x20` | restKeyBoard | yazma | `01` = **fabrika ayarlarına dön** |
| `0x21` | getLightRect | okuma | LED indeks tablosu, u16 LE [384] |
| `0x22` | getSNCode | okuma | 64, ilk 6 byte seri no [D] |
| `0x23` | getDefaultFunctionAreaInfo | okuma | varsayılan fonksiyon alanı [64] [D] |
| `0x25` | getMacDefaultMessage | okuma | Mac varsayılan katmanı [384] |
| `0x26` / `0x27` | get/setMacMessage | okuma / yazma | Mac katmanı [384] |
| `0x28` | getMacDefaultFnMessage | okuma | Mac Fn varsayılanı [384] |
| `0x29` / `0x2A` | get/setMacFnMessage | okuma / yazma | Mac Fn katmanı [384] |
| `0x2D` / `0x2E` | getLogoSideLightRect / syncLogoSideLightSetting | okuma / yazma | logo ve yan ışık (128 / RGB) |
| `0x30` / `0x31` | getProFile / setProFile | okuma / yazma | byte 0 = profil 0–2 [okuma ve yazma D] |
| `0x32` | getFnDefaultMessage | okuma | Fn varsayılanı [384] [D] |
| `0x33` / `0x34` | get/setFnMessage | okuma / yazma | Fn katmanı [384] [okuma ve yazma D] |
| `0x35` | setFnLockList | **okuma** | 256; `[slot, b0, b1, b2]` × 64, `FF FF FF FF` boş. Adı "set" ama okunur [D] |
| `0x36` | …ButtonSimulationTest | yazma | `01` gir, `00` çık; travel testi [D: kipe girip çıkma] |
| `0x37` | …ButtonCalibrationMode | yazma | `01` gir, `00` çık; kalibrasyon |
| `0x38` / `0x39` | …Read/WriteButtonTravelArea | okuma / yazma | travel alanı [1536], bkz. 3.3 [okuma ve yazma D] |
| `0x3A` / `0x3B` | …Read/WriteAdvancedKeyStorageArea | okuma / yazma | gelişmiş tuşlar [1024], bkz. 3.4 [okuma ve yazma D] |
| `0x3C` | getKeyboardVoltage | okuma | 56, byte 0 = voltaj değeri; bu klavye reddeder [D] |
| `0x46` / `0x47` | get/setTopBarCustomLight | okuma / yazma | üst ışık çubuğu, LED × 3 |
| `0x80` | syncLedColorCalibration | yazma | LED renk kalibrasyonu |
| `0xB0` | getFirmwareVersion | okuma | byte 1 = ana, byte 0 = alt sürüm, BCD [D] |
| `0xB1`–`0xB7` | toBootLoader … endUpgrade | — | **firmware güncelleme** |

> `0x20` ve `0xB1`–`0xB7` komutlarını deneme amacıyla göndermeyin: ilki ayarları siler, diğerleri klavyeyi bootloader'a alır veya firmware yazar.

### Tabloda var, bu dosyada kullanılmıyor

`0x10` beginConnect, `0x11` endConnect, `0x13` setDeviceMessage, `0x1F` pil, `0x40`–`0x42` ekran verisi, `0x86` sıfır noktası voltajı. Mekanik klavye DFU'su için `0x00`–`0x04`, `0x10`, `0x20` ve `0x55` ayrı anlamlarla yeniden kullanılıyor.

Fareler aynı çerçeveyi **farklı komut numaralarıyla** kullanır: ör. `0x15`/`0x16` ayar oku/yaz, `0x18`/`0x19` tuş, `0x1D` sıfırlama, `0x1F`/`0x20` profil, `0x25`/`0x26` travel. Fareye klavye komutu göndermeyin.

### 3.1 Cihaz bilgisi (`0x12`)

Ofsetler veri alanına göredir. Çok byte'lı alanlar u16 LE. mm değeri = ham × adım. [D]

| Ofset | Alan | Bu cihazda |
|---|---|---|
| 0–1 | işaret | `AA BB` |
| 2–3 | Product ID | `0x3256` |
| 4 | tuş haritası boyu ÷ 3 | 128 → 384 byte |
| 5 | makro alanı ÷ 256 | 8 → 2048 byte |
| 6 | fiziksel tuş sayısı | 61 |
| 7 | travel slot sayısı | 128 |
| 8 | gelişmiş tuş alanı ÷ 64 | 16 → 1024 byte |
| 9 | cihaz türü (4–7 çoklu ışık) | 0 |
| 10–11 | firmware alt, ana (BCD) | 1.19 |
| 12, 13 | en yüksek ışık parlaklığı, hızı (0 → 4) | 4, 4 |
| 16 | adım: bit 7 = 1 ise 0,001 mm, 0 ise 0,01 mm; alt 7 bit çarpan | `0x81` → 0,001 mm |
| 17–18 | en yüksek travel | 3,4 mm |
| 19–20, 21–22 | press/release en çok, en az | 3,4 / 0,1 mm |
| 23–24, 25–26 | Rapid Trigger en çok, en az | 3,0 / 0,001 mm |
| 27–28 | alt deadzone en çok | 1,0 mm |
| 29–30, 31–32 | varsayılan press, release | 1,5 / 1,5 mm |
| 33 | varsayılan RT açık mı | 0 |
| 37–38, 39–40 | varsayılan RT press, release | 1,0 / 1,0 mm |
| 41–42 | varsayılan alt deadzone | 0,3 mm |
| 43 | varsayılan switch türü | 1 |
| 44 | travel slot boyu (0 veya 10 → 10) | 12 |
| 45–46 | varsayılan üst deadzone | 0,1 mm |
| 47 | fonksiyon alanı boyu (0 → 64) | 64 |
| 48 | özel ışık veri boyu | 0 |
| 49–50, 51–52 | dörtlü ışık dizisi, üst çubuk LED sayısı | 0, 0 |

### 3.2 Tuş atamaları

Ana, Fn, Mac ve Mac Fn katmanlarının hepsi aynı biçimdedir: 128 slot × 3 byte `[tür, b1, b2]`. **Slot numarası**, varsayılan haritadaki (`0x16`) sıradır; travel alanı ve RGB dizisi de aynı numarayı kullanır. [D]

| Tür | Anlam | b1, b2 |
|---|---|---|
| `0x10` | klavye | modifier bit maskesi, HID usage |
| `0x11` | actuation (yalnızca adı var) | — |
| `0x20` | medya | consumer usage, u16 LE |
| `0x30` | sistem | `01` güç, `02` uyku, `04` uyandır |
| `0x40` | fare tuşu | `01` sol, `02` sağ, `04` orta, `08` geri, `10` ileri |
| `0x41`–`0x43` | fare hareketi, tekerlek, seri tıklama | bu dosyada kodlayıcısı yok |
| `0x44` / `0x46` | DPI | `01` artır, `02` azalt, `03` döngü |
| `0x50` / `0x51` | makro (kipli / sayılı) | makro yuvası (0–19), kip ya da tekrar sayısı; bkz. 3.8 |
| `0x60`, `0x62` | firmware işlevi, basılı tutmalı kablosuz işlev | `60 01 00` = **Fn tuşu** |
| `0x70` | kombinasyon | modifier, HID usage (`70 01 06` = Ctrl+C) |
| `0x80`–`0x85` | gelişmiş tuş | kayıt ofseti u16 LE, bkz. 3.4 |

- Modifier bitleri standarttır: `01` LCtrl, `02` LShift, `04` LAlt, `08` LWin, `10` RCtrl, `20` RShift, `40` RAlt, `80` RWin.
- Örnekler: A = `10 00 04`, LShift = `10 02 00`, ses aç = `20 E9 00`.
- `20 xx 20` (usage `0x2000`–`0x20FF`) masaüstü uygulamasının özel tuşlarıdır; klavye bunu Report 3'ten bildirir.
- Kaynaktaki yorumlarda `VOL_DEC`/`VOL_ADD` açıklamaları ters; değerler HID standardına uygun (`EA` azalt, `E9` artır).
- Fn tuşunun slotu (`60 01 00`) ve `0x35` listesindeki Fn slotları uygulamada kilitlidir; `fgg_hid.py` de bunları değiştirmez. Bu klavyede listede slot 57 (Fn+LWin) var [D].

#### Fn işlev kodları (`0x60`, basılı tutmalı hâli `0x62`)

Kod b1–b2'de u16 LE durur; anlamlar kaynaktaki `fnMap` tablosundan [K]. Bu klavyenin Fn katmanındakiler [D]:

| Kod | Tuş | İşlev |
|---|---|---|
| `04` | LWin | Win kilidi |
| `07` | \\ (basılı tut) | WASD ile okları değiştir |
| `21` / `22` | Q / A | parlaklık artır / azalt |
| `24` / `25` | X / Z | hız artır / azalt |
| `2A` / `74` | D / E | sonraki / önceki renk |
| `2B` | Tab | ışığı kapat |
| `2C` / `73` | S / W | sonraki / önceki efekt |
| `6D` / `6E` / `6F` | F / G / H (basılı tut) | profil 1 / 2 / 3 |
| `76` | N (basılı tut) | NKRO değiştir |
| `77` | R | başlatıcı (启动台) |

Tablodaki diğer bazı kodlar: `05` sıfırlama, `26`–`28` ışık yönü, `3A`–`3F` logo ışığı, `40`–`45` yan ışık, `60`–`67` kablosuz bağlantı, `69`–`6B` Win/Mac.

### 3.3 Manyetik switch: travel alanı (`0x38` / `0x39`)

Slot başına 10 veya 12 byte; bu klavyede 12. Slot ofseti = `slot × slot_boyu`. Bütün değerler u16 LE ve ham adım birimindedir (burada 1 = 0,001 mm). [okuma D]

| Ofset | Alan | Bitler |
|---|---|---|
| 0–1 | press (actuation point) | değer |
| 2–3 | release | değer |
| 4–5 | RT press | bit 14 = **RT açık**; bit 0–12 değer; bit 15 korunur |
| 6–7 | RT release | bit 0–12 değer |
| 8–9 | alt deadzone | bit 12–15 = switch türü; bit 0–11 değer |
| 10–11 | üst deadzone (yalnızca 12 byte'lık slotta) | değer |

Örnek (klavyedeki W tuşu): press 0,4 mm, release 0,2 mm, RT açık 0,2/0,2 mm, alt deadzone 0,05 mm, switch 1:

```
90 01  C8 00  C8 40  C8 00  32 10  (üst deadzone)
```

Uygulamanın koyduğu kurallar:

- press + alt deadzone ve release + alt deadzone, en yüksek press değerini aşamaz; aşarsa press/release kısılır.
- press ve release 0,001 mm adımlıdır. **RT değerlerinin adımı ve en küçük değeri performans moduna bağlıdır** (fonksiyon alanı byte 63): bu cihazda mod 3'te 0,02 mm.
- Uygulama tek tuş ayarına geçmeden önce travel ön ayarını (fonksiyon alanı byte 58) 0, yani "özel" yapar. `fgg_hid.py` de aynısını yapar.
- RT press ve release ayrı ayarlanmıyorsa aynı değer ikisine de yazılır.
- Performans modu değişince travel değerleri yeni adıma yuvarlanıp yeniden yazılır.
- Switch türleri: `0` 青柠磁轴 (Lime), `1` 白马轴 (White Horse). Switch türünü değiştirirken yalnızca üst 4 biti değiştirin.

### 3.4 Gelişmiş tuşlar (`0x3A` / `0x3B`)

İki adımda yazılır, uygulamadaki sıra şudur:

1. Bütün kayıtlar uç uca eklenir, alan sıfırla doldurulur ve `0x3B` ile yazılır.
2. Ana katmanda ilgili slota `[tür, ofsetL, ofsetH]` konur ve `0x18` ile yazılır. Ofset, kaydın alan içindeki başlangıcıdır.

Bir kayıt silinince sonrakiler kayar, bu yüzden **bütün** gelişmiş slotların ofseti yeniden hesaplanmalıdır. Silinen slot varsayılan üçlüsüne döner.

Kayıtlardaki `kt, kc` çifti: `01` + HID usage, `02` + modifier maskesi, `03` + fare tuşu maskesi. Süreler ms, u16 LE.

| Tür | Kayıt | Not |
|---|---|---|
| DKS | `80 len cntL cntH {kayıt × n} p1L p1H p2L p2H` | aşağıda |
| MT | `81 06 tL tH kt_basılı kc_basılı kt_dokun kc_dokun` | basılı tutma eşiği, varsayılan 100 ms |
| TGL | `82 04 tL tH kt kc` | varsayılan 100 ms |
| SOCD | `83 (öncelik<<4 \| 6) slotA ktA kcA slotB ktB kcB` | iki slot da aynı kaydı gösterir |
| RS | `84 06 slotA ktA kcA slotB ktB kcB` | derine basılan tuş kazanır; iki slot da aynı kaydı gösterir |
| END | `85 06 tL tH kt_basış kc_basış kt_bırakış kc_bırakış` | bırakınca ikinci tuş, varsayılan 50 ms |

**SOCD önceliği** (üst nibble): `0` son basılan kazanır, `1` ikisi de iptal, `2` hep A, `3` hep B. Kayıt boyunu okurken `len & 0x0F` kullanın.

**Snap Tap** diye ayrı bir komut yok. Karşılığı SOCD `0`'dır (son basılan kazanır). RS ise derinliğe göre seçer.

SOCD örneği, A (slot 29) ve D (slot 31), son basılan kazanır: `83 06 1D 01 04 1F 01 07`

**DKS:** Dört nokta vardır: 0 ve 1 basarken, 2 ve 3 bırakırken. En çok dört tuş (satır) atanır.

- `cntL` = satır2<<4 | satır1, `cntH` = satır4<<4 | satır3: her satırdaki kayıt sayısı.
- Her kayıt 6 byte: `kt kc başL başH bitL bitH`.
- `baş` ve `bit` ham travel değeridir. Bit 15 = 1 ise nokta basış yönünde (0, 1), 0 ise bırakış yönündedir (2, 3).
- Tek dokunuşta `bit = baş`. Basılı tutmada `bit`, tuşun bırakılacağı noktadır.
- `p1`, `p2`: 0 ve 1. noktaların ham değeri, bit 15 olmadan.
- `len` = toplam boy − 2.

Örnek, W 1,0 mm'de basılıp dönüşte 0,5 mm'de bırakılsın, ikinci nokta 3,0 mm:

```
80 0C 01 00  01 1A E8 83 F4 01  E8 03 B8 0B
```

### 3.5 Fonksiyon alanı (`0x14` / `0x15`)

Ofsetler veri alanına göredir. Boyu cihaz bilgisinin 47. byte'ından gelir. [okuma D, anlamlar K]

| Ofset | Alan | Değer |
|---|---|---|
| 1 | ışık efekti [D] | 0–18, 3.6'daki liste |
| 2 | parlaklık [D] | 0–4, büyük değer daha parlak |
| 3 | hız [D] | 0–4, **ters**: Fn+X (hız artır) değeri azaltır, Fn+Z artırır |
| 4 | yön [D: yazma, K: anlam] | 0 = saat yönü simgesi, 1 = tersi |
| 5 | renk kipi [D] | 1 = çok renkli, 0 = tek renk |
| 6–8 | R, G, B [D] | |
| 9 | hazır renk numarası [D] | 0 = kırmızı, 1 = turuncu (`FF 60 00`) … |
| 10 | geçiş efektinin renk seti [D: yazma, K: anlam] | 0 pembe→kırmızı, 1 sarı→yeşil, 2 camgöbeği→mavi, 3 yeşil→turuncu→gri |
| 12 | Win kilidi | 0/1 |
| 13 | 6KRO | 0 = NKRO, 1 = 6KRO |
| 14 | WASD ile okları değiştir | 0/1 |
| 15–16, 17–18 | 2.4G ışık kapanma, uyku | saniye, u16 LE |
| 19–20, 21–22 | Bluetooth ışık kapanma, uyku | saniye, u16 LE |
| 23–24 | kabloluyken ışık kapanma | saniye, u16 LE |
| 26 | Mac modu | 0/1 |
| **45** | **polling rate** | `0` = 8K, `1` = 4K, `2` = 2K, `3` = 1K |
| 57 | Windows Dynamic Lighting | 0/1, **yazınca cihaz yeniden bağlanır** |
| 58 | travel ön ayarı | 0 özel, 1 denge, 2 oyun, 3 sınır, 4 FPS dengeli, 5 FPS rekabetçi, 6 ritim, 7 MOBA |
| 59 | "ışık hızı" modu | 0/1 |
| 61 | yanlış basma koruması | 0/1 |
| 62 | seri basma iyileştirmesi | 0/1 |
| 63 | performans modu | bu cihazda `3` = 0,02 mm, `2` = 0,01, `1` = 0,005, `0` = 0,001 |
| 76 | logo/yan ışık müzik eşlemesi | alanı 64 byte'tan uzun cihazlarda |

Işık alanının (1–9) yorumu, yön dışında Fn tuşlarıyla ayar değiştirilip klavyeden okunan verilere dayanır:

```
fabrika   00 00 04 02 00 01 FF 00 00 00
önce      00 04 03 02 00 01 FF 00 00 00
sonra     00 05 02 01 00 00 FF 00 00 00
sonra     00 04 02 01 00 00 FF 60 00 01
```

`fgg_hid.py watch` ile tek tek basılan tuşlar:

```
Fn+A  byte 2: 03 → 02      Fn+Q  byte 2: 02 → 03
Fn+X  byte 3: 02 → 01      Fn+Z  byte 3: 01 → 02
```

Byte 4 (yön) için bu klavyenin Fn katmanında tuş yok. Anlamı 1.2.19 kaynağından: `handleLightTrendChange` byte 4'e 0 ya da 1 yazar. 0 → 1 → 0 cihaza yazılıp geri okundu, başka byte değişmedi [D]. Uygulamanın önizlemesinde yön yalnızca 0–3 (dalga, bulut, neon, girdap) ve 14 (yayılma) efektlerini etkiler; klavyedeki görünüşü gözle karşılaştırılmadı.

**Yazma örneği** [D], parlaklık 3 → 1 (alanın tamamı iki parçada gider, yanıt gönderilen veriyi result `55` ile yineler):

```
-> 06 15 00 00 38 74 07 00 00 04 01 02 00 00 ff 60 …   (56 byte, ofset 0)
<- 06 15 00 00 38 74 07 55 00 04 01 02 00 00 ff 60 …
-> 06 15 38 00 08 5e 01 00 ff 00 05 00 00 01 01 03     (8 byte, ofset 56)
<- 06 15 38 00 08 5e 01 55 ff 00 05 00 00 01 01 03
```

Aynı yolla denenen ve geri okunarak doğrulanan değerler: efekt 0, 4, 10, 17, 18; hız byte'ı 0, 2, 4; parlaklık 0, 1, 3, 4; RGB `10 60 A0` ve `FF 60 00`; renk kipi 0 ve 1. Serbest RGB yazarken byte 9 (hazır renk numarası) olduğu gibi bırakıldı, cihaz da değiştirmedi. Cihazın bu değerleri sakladığı doğrulandı; efektlerin görünüşü gözle karşılaştırılmadı.

Başka hiçbir byte değişmedi. Ayarın kablo çıkarılınca korunup korunmadığı denenmedi.

**Polling rate** için ayrı komut yok: `0x14` ile oku, byte 45'i değiştir, `0x15` ile geri yaz.

**Profil değiştirme:** `0x31`, veri `[0|1|2]`. Sonrasında uygulama bütün alanları yeniden okur.

### 3.6 Aydınlatma

Efekt numaraları: 0 dalga, 1 bulut, 2 neon, 3 girdap, 4 çiçek, 5 uçuş, 6 yağmur, 7 akış, 8 renk karışımı, 9 nefes, 10 sabit, 11 dalgacık, 12 lazer, 13 tek nokta, 14 yayılma, 15 tarama, 16 geçiş, 17 özel, 18 kapalı.

- **Özel RGB** (`0x19`/`0x1A`): `R G B` × slot, 384 byte; efekt 17'nin renkleridir. Sıranın slot numarası olduğu, klavyede kayıtlı düzenden doğrulandı [D]: yeşil değerler W, A, S, D slotlarındaydı (16, 29, 30, 31).
- **Canlı kare** (`0x1D`): Aynı düzen, kalıcı değil. Boy = (en büyük LED indeksi + 1) × 3; bu klavyede 210 byte, yani 4 paket. Müzik ve matris animasyonları bunu bilgisayarda hesaplayıp gönderir. Matris animasyonu için cihaza özgü bir format yoktur.
- Bitince `0x1E` gönderilir (64 byte okuma olarak).
- Bu modelde LED indeksi = slot numarası. Bazı modellerde `0x21` tablosu kullanılır.

### 3.7 Cihazdan gelen bildirimler (Report 7) [K]

HID tanımlayıcısında Report 7, 2 byte'lık giriş raporudur [D]. Aşağıdaki anlamlar kaynaktan, ölçüm raporları cihazda henüz görülmedi.

Biçim `07 b0 b1`. `b1 = 0x10` ise senkron bildirimidir, `b0` türü verir:

| b0 | Anlam | Yeniden okunacak |
|---|---|---|
| 1 | fonksiyon alanı değişti | `0x14` |
| 2 | sıfırlama bitti | hepsi |
| 3 | özel ışık değişti | `0x21`, `0x19` |
| 4 | travel değişti | `0x38` |
| 5 | profil değişti | hepsi |
| 6 | voltaj değişti | `0x3C` |

Travel testinde (`0x36`) `b0` tuş indeksidir. Bir ölçüm iki raporla gelir, ikisinde de `b1` bit 6 = 1: ilki alt 6 bit, ikincisi üst 6 bit. Travel = `(üst<<6 | alt) × adım`. Kalibrasyonda (`0x37`) `b1` bit 7 = 1 ise parçalar 7'şer bittir; `b1 = 0x24` o tuşun kalibrasyonu tamam demektir.

### 3.8 Makrolar (`0x1B` / `0x1C`)

Kaynak: 1.2.19 paketinde `index-n38yoPP9.js`, `formatHongRect` ve `applyHongMacroMapping`. Alanın boyu cihaz bilgisinin 5. byte'ı × 256'dır (burada 2048) ve hep bütün olarak yazılır. Çok byte'lı alanlar u16 LE. Hiç makro yazılmamış klavyede alan tamamen sıfırdır [D].

| Ofset | Alan |
|---|---|
| 0–1 | işaret `AA 55` |
| 2–3 | alanın boyu |
| 4–5 | yuva sayısı; uygulama hep 20 yazar (M1–M20) |
| 6–7 | 0 |
| 8 + 2n | n. yuvanın alan içindeki başlangıç ofseti, boşsa 0 |

Dolu her yuva: `olay sayısı (u16), 00 00`, sonra 4 byte'lık olaylar `msL msH kod tür`.

- `ms`: **bu olaydan sonraki** bekleme, 1–65535.
- `tür`: bit 7 = 1 basış, 0 bırakış. Alt bitler: `1` = HID usage, `2` = modifier maskesi, `3` = fare tuşu maskesi.

Örnek, M1 = Ctrl+C, 20 ms aralıkla:

```
AA 55 00 08 14 00 00 00  30 00 (sonra 38 sıfır)
04 00 00 00  14 00 01 82  14 00 06 81  14 00 06 01  14 00 01 02
```

**Tuşa atama:** Ana katmanda slota `[tür, yuva, değer]` konur ve `0x18` ile yazılır. Yuva numarası 0'dan başlar; makro uzunluğu değişince tuşları yeniden yazmak gerekmez.

| Üçlü | Anlam |
|---|---|
| `50 yuva 00` | bir kez çal |
| `50 yuva 01` | basılıyken döner, bırakınca turu bitirir |
| `50 yuva 02` | bir basış başlatır, ikincisi durdurur |
| `50 yuva 03` | basılıyken döner, bırakınca hemen durur |
| `51 yuva n` | n kez çal, 1–255 |

- Alanın yazılması, beş atama biçimi (CapsLock) ve silme cihazda geri okunarak doğrulandı [D]. Kiplerin tuşa basınca davranışı uygulamadaki açıklamalardan alındı [K].
- Uygulama gelişmiş tuşa ve boş makroya atama yapmaz; makro silinince o anki katmanda ona bağlı tuşları varsayılana döndürür.
- Uygulama `0x1B` ile yalnızca ilk 256 byte'ı okur [K]. Bundan uzun makrolar varken uygulamada makro kaydetmek onları bozabilir.
- Makroların profile göre ayrı tutulup tutulmadığı denenmedi.

## 4. Örnek kod

[`fgg_hid.py`](fgg_hid.py), sistemdeki `libhidapi-hidraw` dışında bağımlılık istemez. Bütün yazmalar tek yoldan (`commit`) geçer: değişecek alanlar `~/.local/state/fgg-hid/` altına yedeklenir, yazılır, geri okunup byte byte karşılaştırılır; fark ya da hata çıkarsa hepsi geri alınır. SOCD iki alana (`0x3B`, `0x18`) yazdığı için ikisi tek işlem sayılır.

Script uygulamadan daha katıdır: release > press, press + alt deadzone > 3,4 mm, RT adımına uymayan değerler, başka işleve atanmış tuşa SOCD kurmak ve MAD 60 V2 dışındaki modellere yazmak reddedilir.

```sh
./fgg_hid.py              # cihaz bilgisi
./fgg_hid.py dump         # bütün okunabilir alanlar
./fgg_hid.py watch        # fonksiyon alanındaki değişiklikleri izle
./fgg_hid.py brightness 2 # parlaklık, 0-4
./fgg_hid.py speed 3      # efekt hızı, 0-4 (büyük = hızlı; cihaza 4 - değer yazılır)
./fgg_hid.py effect 9     # efekt, 0-18 (3.6'daki liste)
./fgg_hid.py direction ccw # efekt yönü, cw | ccw
./fgg_hid.py color ff6000 # tek renk; çok renkli için: color rainbow
./fgg_hid.py keycolor all=000000 w,a,s,d=00ff00   # tuş başına renk, efekt 17'de görünür
./fgg_hid.py travel w --press 0.4 --release 0.2 --rt on --rt-press 0.2 --rt-release 0.2   # mm
./fgg_hid.py socd a d     # Snap Tap; --priority last|neutral|first|second, kaldırmak için --off
./fgg_hid.py macro set 1 lctrl+c 100ms lctrl+v   # M1'i yaz; listelemek için: macro
./fgg_hid.py macro bind caps 1   # --mode once|hold|toggle|hold-cut ya da --count N; ayırmak için: macro unbind caps
./fgg_hid.py profile 2    # 1-3 (cihazda 0-2)
./fgg_hid.py polling 8k   # 1k|2k|4k|8k
./fgg_hid.py restore      # yedekleri listele; restore 1 en yenisini geri yükler
./fgg_hid.py -v           # ham paketler
./fgg_hid.py --selftest   # donanımsız test
python3 -m unittest       # yazma yolunun donanımsız testleri
```

Kurulum ve udev kuralı için [README.md](README.md) dosyasına bakın.

## 5. Eksik parçalar

Taşıma katmanı (`sendReport`, `buildPacket`, `executeHidCommand`) bu dosyada tam. Eksikler ayrı yüklenen parçalarda; hepsi web sürümünde bu dosyayla aynı klasördedir.

| Dosya | İçinde aranacak | Neyi tamamlar |
|---|---|---|
| `index-DcFd58On.js` (LightEffectPage) | `useFunctionalAreaPatch`, `setFunctionalAreaInfo`, `setCustomLightData` | logo ve yan ışık byte'ları |
| `index-sAU8QEbw.js` (TouchBarPage) | `setFunctionalAreaInfo` | dokunmatik çubuk (bu klavyede yok) |
| `KeyGyroscopeModeCard-Bjir6W8p.js` | `useFunctionalAreaPatch` | jiroskop (yalnızca PID `0x3213`) |
