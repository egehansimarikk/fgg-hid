# fgg-hid: tam sürücü ve masaüstü arayüzü planı

Durum: **onaylandı ve uygulandı** (24.12.2026). Kaynak: FGG HUB 1.2.19 paketi ve 24.12.2026'da klavyeden yapılan salt okuma (MAD 60 V2, firmware 1.19).

## 1. Amaç

FGG HUB'ın bu klavye için sunduğu ayarları Linux'ta CLI ve masaüstü arayüzüyle yapmak. Bugünkü güvence korunur: her ayar yazması yedeklenir, geri okunur, fark varsa geri alınır. Kalibrasyon bunun tek istisnasıdır (bkz. 4).

## 2. Eksik analizi

| Alan | Bugün | Eksik | Kaynaktan bilinen |
|---|---|---|---|
| Ana katman `17/18` | SOCD ve makro ataması | serbest tuş atama, varsayılana döndürme | tür tablosu tam: klavye `10`, medya `20`, sistem `30`, fare `40`, işlev `60`/`62`, kombinasyon `70` |
| Fn katmanı `33/34` | yalnız okunur | yazma | varsayılanı `32`, kilitli yerler `35`. Bu klavyede Fn tuşu ve Fn+LWin kilitli |
| Gelişmiş tuş `3A/3B` | SOCD | DKS, MT, TGL, RS, END | altısının da kayıt biçimi kaynakta. Yalnız ana katmanda. Süre 0–1000 ms |
| Canlı test `36` | yok | derinlik okuma | Report 7'den iki parçalı 6 bitlik ölçüm × adım |
| Kalibrasyon `37` | yok | gir/çık, ADC, tuş başına "tamam" | iki parçalı 7 bitlik ADC; `24` = tuş tamam |
| Işık `14/15`, `19/1A` | efekt, parlaklık, hız, yön, renk, tuş rengi | geçiş efektinin renk seti (byte 10), efekt 19 ve 20 | 19 ve 20 uygulamada var, bu firmware'de çalıştığı bilinmiyor |
| Makro `1B/1C` | yazma, silme, atama, kip, sayı | Fn katmanına atama, fare tuşu, tek adım düzenleme, kayıt | biçim tam |
| Cihaz bayrakları `14/15` | polling | aşağıdaki tablo | byte anlamları tam |
| Travel `38/39` | press, release, RT | alt/üst deadzone, switch türü, toplu tuş seçimi, hazır ayarlar | biçim tam; 1.2.19'da üç hazır ayar: denge, oyun, sınır |

Eklenecek bayraklar: Win kilidi (12), 6KRO/NKRO (13), WASD–ok takası (14), kabloluyken ışık kapanma süresi (23–24, dakika), Mac modu (26), "ışık hızı" modu (59), yanlış basma koruması (61), seri basma iyileştirmesi (62), performans modu (63).

### Bu klavyede karşılığı olmayanlar

- 2.4G ve Bluetooth uyku süreleri (15–22): klavye kablolu (cihaz türü 0). Uygulama da kablolu klavyede bunları göstermez.
- Voltaj (`3C`): klavye reddediyor (`0F`).
- Byte 64 ve sonrası (ikili ışık, nefes, logo eşlemesi): fonksiyon alanı 64 byte.
- Logo, yan ışık, üst çubuk, ekran, jiroskop, pil ve fare komutları: donanım yok.

Paketteki model özellik listesi sunucudan geliyor. Bu yüzden resmî uygulamanın bu modelde hangi düğmeleri gösterdiği paketten kesinleşmiyor. Her bayrak cihazda ayrıca denenecek.

## 3. Kapsam kararları

| Özellik | Öneri | Neden |
|---|---|---|
| Firmware güncelleme `B1–B7` | dışarıda | hatada klavye açılmaz hâle gelebilir, geri alma yok |
| Fabrika ayarı `20` | dışarıda, yerine "varsayılanları yaz" | varsayılanlar `16`, `32`, `23` ile okunuyor; aynı işi yedekli ve geri alınabilir yapar. Travel, cihaz bilgisindeki varsayılanlarla yazılır |
| Windows Dynamic Lighting (57) | dışarıda | klavyeyi yeniden bağlar, Linux'ta karşılığı yok |
| Mac katmanları `26/27`, `29/2A` | sona | Mac modu dışında etkisiz; aynı kodla sonradan eklenir |
| Canlı RGB akışı `1D/1E` (müzik, animasyon) | ayrı proje | ayar değil, sürekli çalışan bir servis ister |
| Bulut hesabı, materyal kütüphanesi, oyun ve AI entegrasyonu | dışarıda | protokol değil, sunucu özellikleri |

## 4. Riskler

1. **Kalibrasyon geri alınamaz.** Saklanan değerleri okuyan bir komut bulunamadı, yani yedeklenemez. Yarım kalırsa tuşlar yanlış algılanabilir. Yalnız sen istediğinde, açık onayla başlar. Otomatik testlere girmez.
2. **Test kipi açık kalabilir.** Program çökerse klavye `36`/`37` kipinde kalabilir. Çıkış her yolda gönderilir (`finally`, SIGTERM, pencere kapanışı) ve elle çıkış için bir komut eklenir.
3. **Klavyeyi kullanılamaz atama.** Yanlış remap yazmayı zorlaştırır. Fn tuşu ve kilitli yerler değiştirilemez. GUI'den fareyle geri alınabilir.
4. **CLI ve GUI aynı anda.** İkisi alanları üst üste yazabilir. Dosya kilidi (`flock`) kullanılacak.
5. **Performans modu travel'ı da etkiler.** Uygulama modu değiştirince bütün travel değerlerini yeni adıma yuvarlayıp yazar. İkisi tek işlem olacak.
6. **Davranış, yazmayla kanıtlanmaz.** Geri okuma yalnız verinin saklandığını gösterir. MT, TGL, DKS, RS, makro ve derinlik için tuşa basman gerekir.

## 5. Yaklaşım

| Seçenek | Artı | Eksi |
|---|---|---|
| **GTK4 + Libadwaita (öneri)** | sistemde kurulu (4.24 / 1.10), Wayland'de yerel, ek paket yok | KDE'de GNOME görünümlü |
| PySide6 / Qt6 | KDE'ye daha yakın görünüm | kurulu değil, büyük bağımlılık |

- `fgg_hid.py` tek dosyalık çekirdek ve CLI olarak kalır; GUI olmadan da kurulur.
- GUI ayrı `fgg_gui/` paketidir ve yalnız çekirdeğin fonksiyonlarını çağırır. Protokol bilgisi GUI'ye girmez.
- Klavyeyle tek bir iş parçacığı konuşur; arayüz donmaz, Report 7 ölçümleri kaybolmaz.
- Klavye görseli kodla çizilir. Depo açık olduğu için FGG HUB'ın resimleri kullanılmaz.

## 6. Aşama 1: çekirdek

Her adım: önce başarısız test, sonra kod, sonra klavyede CapsLock üzerinde deneme ve bütün alanların başlangıçla karşılaştırılması. Kodlayıcılar mümkün oldukça uygulamanın kendi fonksiyonunun Node çıktısıyla sınanır. Her adım ayrı commit.

1. **Temel.** `commit` sonucu yazdırmak yerine döndürsün (GUI için), dosya kilidi, Report 7 okuma, `fn_keys` alanı, tam tuş tablosu.
2. **Tuş atama.** `map caps esc`, `map caps vol+`, `map caps lctrl+c`, `map h left --layer fn`, `map caps --reset`. Kilitli yerler ve gelişmiş tuşlar reddedilir.
3. **Gelişmiş tuşlar.** SOCD kodu altı türe genelleştirilir: `mt`, `tgl`, `rs`, `end`, `dks`. Ofsetler tek yerde yeniden hesaplanır.
   - DKS örneği: `dks w --points 1.0 3.0 --key w=1-4 --key lshift=2-3` (1 ve 2 basış, 3 ve 4 bırakış noktası).
4. **Cihaz ayarları.** `set winlock on`, `set nkro on`, `set light-off 30`, `set performance 0.01`; deadzone, switch türü, çoklu tuş ve hazır ayarlar.
5. **Işık ve makro tamamlama.** Tetikleme rengi, efekt 19/20 denemesi, makroda fare tuşları ve Fn katmanı.
6. **Canlı test ve kalibrasyon.** `test` derinliği canlı yazar. `calibrate` onay ister, tuş tuş ilerler.
7. **Varsayılanlar ve belge.** Alan alan varsayılana dönme, README ve PROTOCOL.

**Aşama 1 bitti sayılır:** bütün testler geçer, klavye başlangıçla aynıdır, tuşa basılarak denenmeyen her şey belgede işaretlidir.

## 7. Aşama 2: GUI

```
┌ fgg-hid ───────── Profil [1|2|3] ──── MAD 60 V2 · 1.19 ┐
│ Tuşlar      ┌──────────────────────────────────────┐   │
│ Tetikleme   │  61 tuşluk klavye: tıkla, sürükle,   │   │
│ Gelişmiş    │  Ctrl ile çoklu seç. Tuşun üstünde   │   │
│ Işık        │  sayfaya göre atama, mm ya da renk   │   │
│ Makrolar    └──────────────────────────────────────┘   │
│ Canlı test  Seçili tuş: W                              │
│ Cihaz       Basış ──●──── 0,40 mm   RT [açık] 0,20 mm  │
│ Yedekler                                               │
│             2 değişiklik bekliyor   [Vazgeç] [Uygula]  │
└────────────────────────────────────────────────────────┘
```

- Değişiklikler bekletilir, **Uygula** ile yazılır. Böylece sürgü her kıpırdadığında bütün alan yazılmaz.
- Işık sayfası efektleri ve tuş renklerini gösterir. Ekrandaki renkler kayıtlı renklerdir, efekt benzetimi değildir.
- DKS için dört noktalı görsel düzenleyici. Makro için kayıt, sürükleyerek sıralama ve süre düzenleme.
- Makro kaydı fiziksel tuş koduyla yapılır; Türkçe düzende de doğru tuş yazılır. Pencere yöneticisinin yakaladığı kısayollar (ör. Super) kaydedilemeyebilir; bunlar elle eklenir.

Sıra: (8) pencere, bağlantı ve klavye görseli; (9) tetikleme ve ışık; (10) tuş atama, Fn ve gelişmiş tuşlar; (11) makro ve canlı test; (12) cihaz, yedekler, kalibrasyon; (13) `install.sh`, `.desktop` dosyası, simge ve README ekran görüntüleri.

**Aşama 2 bitti sayılır:** her sayfa sahte klavyeyle test edilir, gerçek klavyede denenir. Pencere KDE Wayland'de (bu bilgisayarın oturumu) doğrulanır. Hyprland'de denenmeden "çalışıyor" yazılmaz.

## 8. Senden gerekenler

- Bu planın ve 3. bölümdeki kapsamın onayı.
- 3. ve 6. adımların sonunda birkaç dakika tuşa basarak deneme.
- Kalibrasyonu gerçekten çalıştırmak istersen ayrı onay.
