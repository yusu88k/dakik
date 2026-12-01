# Dakik

İstanbul otobüsleri için sade bir web uygulaması: yakındaki duraklar ve yönleri, durağa gelen otobüsler, canlı geliş süreleri, tarifeler ve "Nereye gidiyorsun?" ile aktarmasız yol önerisi. İlk hedef web; sonra Android.

<p align="center">
  <img src="docs/duraklar.jpg" width="260" alt="Yakındaki duraklar ve canlı varış süresi">
  <img src="docs/duraklar-koyu.jpg" width="260" alt="Siyah tema">
  <img src="docs/hatlar-koyu.jpg" width="260" alt="Hatlar ve canlı izlenen hatlar">
</p>

## Çalıştırma

Python 3.12 yeterli, ek paket gerekmiyor.

```
dakik.bat                      # uygulamayı açar (http://127.0.0.1:8765)
start.bat                      # toplayıcıyı elle başlatır (normalde Windows açılışında kendiliğinden başlar)
python -m collector.report     # toplanan verinin durumu
python -m network.build        # İstanbul ağını (durak, hat, güzergah) yeniden kurar
python -m predict.evaluate     # tahmin modelinin geçmiş veriyle sınanması
python -m unittest discover -s tests -t .
```

## Parçalar

- `collector/`: İETT canlı konumlarını toplar. 65 saniyede bir tek filo isteği tüm araçları getirir; kalan istek bütçesiyle hatlar taranır ve her aracın hangi hatta olduğu öğrenilir (önce `lines.txt` içindeki inceleme hatları, sonra uygulamada açılan hatlar, sonra tüm şehir sırayla).
- `network/`: İETT açık verisinden İstanbul geneli ağ (`data/network.sqlite`): 15 bin durak, 782 hat, 2.876 güzergah varyantı, gerçek yol çizgileri. GTFS'teki bozuk koordinatlar yerine resmi durak servisi kullanılır.
- `predict/`: Konumlardan durak geçiş zamanlarını çıkarır, durak arası süreleri öğrenir. Öğrenilmemiş hatlarda tarifedeki ortalama hızı kullanır ve aralığı geniş tutar.
- `app/` + `web/`: Uygulama. İETT konum servisine hiç istek atmaz; sadece toplayıcının veritabanını okur (tarife ve duyurular günlük önbellekten gelir).

## Tasarım kararları

- **Canlı ile tarife asla karışmaz.** Canlı süreler siyah tabela üzerinde amber rakamla, tarife saatleri çerçeveli yazıyla gösterilir; tarifede geri sayım yoktur. Aynı sefer hem canlı hem tarife olarak iki kez görünmez.
- **Sahte kesinlik yok.** 5 dakikaya kadar tek sayı, 5–15 dakika arası sayı ve aralık, 15–30 dakika arası sadece aralık, daha uzun süreler yaklaşık saat olarak gösterilir. "Durakta" denmez. Konumu eskiyen otobüs soluklaşır, 5 dakikadan eskisi listeden çıkar.
- **İptal edilen seferler** İETT duyurularından okunur ve tarifede üstü çizili gösterilir.
- **Erişilebilirlik:** Onest yazı tipi, beyaz ve siyah tema, 48 px dokunma alanları, Türkçe ekran okuyucu etiketleri, sesli okuma, gizli hareket yok.
- **Gizlilik:** Hesap yok. Favoriler tarayıcıda durur; "Paylaş" bağlantısıyla başka telefona taşınabilir.
- Harita: MapLibre + OpenFreeMap vektör karoları, kendi beyaz/siyah stilimiz (`tools/make_style.py`).

## Otomatik başlatma

Toplayıcı Windows'ta oturum açılınca pencere açmadan ve düşük öncelikle başlar (Başlangıç klasöründeki `IETT Tahmin Toplayici.lnk`; kapatmak için kısayolu sil). Bilgisayar kapalıyken veri toplanmaz.

## İstek limiti

Canlı konum servisi saatte 100 isteği aşınca `Rate limit exceeded` döndürür. Toplayıcı saatte en fazla 90 istek atar (yaklaşık 55 filo + 32 hat) ve limite takılırsa 30 dakika bekler. Limiti dolanmak için hiçbir yol kullanılmaz.

## Lisanslar

Kaynak: İBB Açık Veri Portalı. İETT web servisleri ve dolmuş/minibüs verisi, [İBB Açık Veri Lisansı](https://data.ibb.gov.tr/license); veriler işlenmiştir (konumlar yola oturtulur, varış süreleri Dakik'in tahminidir). Adres arama: Photon, © OpenStreetMap katkıcıları (ODbL). Harita: © OpenStreetMap katkıcıları, OpenFreeMap. Yazı tipi: Onest (SIL Open Font License, `web/fonts/OFL-onest.txt`). MapLibre GL JS: BSD-3 (`web/vendor/maplibre/LICENSE.txt`). Dakik resmi bir İETT ürünü değildir.

## Not

`data/` (toplanan veri) ve `tools/bin/cloudflared` repoda yoktur. `yayinla.bat` için [cloudflared](https://github.com/cloudflare/cloudflared) indirip `tools/bin/cloudflared/` altına koyun. Kod: © Yusuf Ziya Ayabakan, tüm hakları saklıdır. Yapay zeka destekli geliştirildi.
