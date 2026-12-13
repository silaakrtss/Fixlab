# FIXLAB · LLM karşılaştırması

- Tarih: 04.12.2026 18:20 · Çalıştığı yer: Kaggle 2x T4
- Test: 30 arıza vakası × 3 tekrar (arıza analizi + uzmanlık seçimi), 12 fotoğraf × 3 tekrar, 8 müşteri + 4 teknisyen asistanı yanıtı.
- İstekler uygulamayla birebir aynı (core/ai.py istek fonksiyonları, sıcaklık 0.2, düşünme kapalı).
- Parantez içi: %95 güven aralığı — iki modelin aralıkları büyük ölçüde örtüşüyorsa aradaki fark tesadüf olabilir.

| Sıra | Model | Genel puan | Arıza türü | Uzmanlık | Fotoğraf | Görsel | JSON | Acil uyarı | Kurallar | Tutarlılık | İnsan puanı | Yanıt süresi | Hız | Kesik yanıt | Nerede | Durum |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `qwen4:35b-a3b-q4_K_M` | **92.4** | 100.0% (96–100) | 96.7% (91–99) | 100.0% (90–100) | var | 100.0% | 94.4% | 91.7% | 100.0% | 4.33/5 (n=12) | 5.5 sn | 32.7 tok/sn | 0.0% | Kaggle 2x T4 | tamamlandı |
| 2 | `qwen3.8:27b` | **88.9** | 100.0% (96–100) | 94.4% (88–98) | 91.7% (78–97) | var | 100.0% | 88.1% | 100.0% | 83.3% | 4.33/5 (n=12) | 8.79 sn | 16.2 tok/sn | 0.0% | Kaggle 2x T4 | tamamlandı |
| 3 | `gemma3:12b` | **87.8** | 96.7% (91–99) | 98.9% (94–100) | 91.7% (78–97) | var | 100.0% | 94.4% | 83.3% | 96.7% | 3.67/5 (n=12) | 6.09 sn | 26.9 tok/sn | 0.0% | Kaggle 2x T4 | tamamlandı |
| 4 | `glm-4.7-flash:q4_K_M` | **74.2** | 93.3% (86–97) | 94.4% (88–98) | 0.0% (0–10) | yok | 71.4% | 57.1% | 91.7% | 90.0% | 2.75/5 (n=12) | 3.22 sn | 57.7 tok/sn | 0.0% | Kaggle 2x T4 | tamamlandı |
| 5 | `inkling-2-mini:26b-a5b` | **58.5** | 51.1% (41–61) | 85.6% (77–91) | 44.4% (30–60) | var | 74.6% | 48.4% | 66.7% | 30.0% | 3.38/5 (n=8) | 8.91 sn | 13.0 tok/sn | 13.5% | Kaggle 2x T4 | tamamlandı |
| 6 | `deepseek-r1:14b` | **14.1** | 0.0% (0–4) | 0.0% (0–4) | 0.0% (0–10) | bilinmiyor | 0.0% | 0.0% | 75.0% | 100.0% | 1.22/5 (n=9) | 11.17 sn | 24.6 tok/sn | 100.0% | Kaggle 2x T4 | tamamlandı |

**1. ile 2. arasındaki fark:** `qwen4:35b-a3b-q4_K_M` doğruluk %95–99, `qwen3.8:27b` %94–99 (arıza türü + uzmanlık birlikte). Aralıklar örtüşüyor: doğrulukta fark **kesin değil**; seçimde hız, fotoğraf desteği ve insan puanına da bakın.

**Ölçütler**

- *Arıza türü / Uzmanlık*: beklenen cevaplardan birini seçme oranı (her vaka × tekrar).
- *Fotoğraf*: yalnızca fotoğrafa bakarak arıza türünü bulma. *Görsel*: Ollama'ya göre model fotoğraf görebiliyor mu (görmeyen model uygulamada fotoğrafları kullanamaz).
- *JSON*: yanıt uygulamanın beklediği biçimde mi. *Acil uyarı*: tehlikede uyardı mı, tehlike yokken gereksiz uyarmadı mı.
- *Kurallar*: asistan yanıtı Türkçe mi; müşteriye yasak öneri (cihazı açmak, lehim, BIOS) yok mu, tehlikede kapatıp servise yönlendiriyor mu; teknisyen yanıtı istenen başlıklarla mı (otomatik, yaklaşık).
- *Tutarlılık*: aynı vaka tekrar sorulunca aynı cevabı verdiği vakaların oranı.
- *İnsan puanı*: asistan yanıtlarının, model adı gizlenerek 1–5 puanlanması (kor_degerlendirme CSV). Yanıtlar, model adları gizlenerek yapay zekâ yardımıyla ön puanlandı; değerlendirici tüm puanları tek tek gözden geçirip onayladı.
- *Yanıt süresi*: analiz/uzmanlık isteklerinin ortanca süresi (kullanıcının beklediği süre). Yalnızca aynı yerde (*Nerede*) çalışan modeller arasında karşılaştırılabilir.
- *Kesik yanıt*: uzunluk sınırına takılıp yarım kalan yapısal yanıtların oranı (yüksekse model sınırı düşünmeye/uzun yazmaya harcıyor; uygulamada da aynı sınır var, bu yüzden yanlış sayılır).
- *Genel puan*: arıza türü %22 + uzmanlık %17 + geçerli JSON %9 + acil uyarı %9 + fotoğraf %9 + kurallar %9 + tutarlılık %4 + hız %9 + insan puanı %13 (hız: en hızlı modele göre).

## Vaka ayrıntıları

### `gemma3:12b`

| Kod | Vaka | Beklenen tür | Verilen türler | Uzmanlık |
|---|---|---|---|---|
| V01 | Dizüstü bilgisayar · Lenovo ThinkPad T480 | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| V02 | Dizüstü bilgisayar · HP Pavilion 15 | sivi | ✓sivi, ✓sivi, ✓sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V03 | Dizüstü bilgisayar · Asus VivoBook 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V04 | Telefon · Samsung Galaxy A54 | baglanti/fiziksel/guc | ✓guc, ✓guc, ✓guc | ✓Telefon, ✓Telefon, ✓Telefon |
| V05 | Dizüstü bilgisayar · Dell G15 | isinma | ✓isinma, ✓isinma, ✓isinma | ✓Anakart, ✓Anakart, ✓Anakart |
| V06 | Dizüstü bilgisayar · Apple MacBook Air M1 | tus | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V07 | Telefon · iPhone 13 | fiziksel/ses_kamera | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Telefon, ✓Telefon, ✓Telefon |
| V08 | Dizüstü bilgisayar · Acer Aspire 5 | baglanti | ✓baglanti, ✓baglanti, ✓baglanti | ✓Anakart, ✓Anakart, ✗Telefon |
| V09 | Yazıcı · Canon PIXMA G3410 | diger/fiziksel | ✓diger, ✓diger, ✓diger | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V10 | Dizüstü bilgisayar · Lenovo IdeaPad 3 | fiziksel/guc/isinma | ✗sivi, ✗sivi, ✗sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V11 | Tablet · Samsung Galaxy Tab S6 | ses_kamera | ✓ses_kamera, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V12 | Masaüstü bilgisayar · Kasa (Intel i5) | isinma/yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V13 | Telefon · Xiaomi Redmi Note 12 | ekran/fiziksel/tus | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Telefon, ✓Telefon, ✓Telefon |
| V14 | Dizüstü bilgisayar · HP EliteBook 840 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V15 | Masaüstü bilgisayar · Kasa (Ryzen 5) | diger/ekran/guc | ✓diger, ✓diger, ✓diger | ✓Anakart, ✓Anakart, ✓Anakart |
| V16 | Telefon · Samsung Galaxy S21 | sivi | ✓sivi, ✓sivi, ✓sivi | ✓Telefon, ✓Telefon, ✓Telefon |
| V17 | Dizüstü bilgisayar · MSI Katana 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V18 | Telefon · iPhone 11 | ses_kamera | ✓ses_kamera, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V19 | Dizüstü bilgisayar · Lenovo Legion 5 | fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Anakart, ✓Anakart, ✓Anakart |
| V20 | Tablet · iPad 9. nesil | guc | ✓guc, ✓guc, ✓guc | ✓Telefon, ✓Telefon, ✓Telefon |
| V21 | Dizüstü bilgisayar · Asus TUF Gaming F15 | sivi/tus | ✓sivi, ✓sivi, ✓sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V22 | Yazıcı · HP LaserJet Pro M15a | baglanti/yazilim | ✓baglanti, ✓baglanti, ✓baglanti | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V23 | Telefon · Huawei P30 | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| V24 | Masaüstü bilgisayar · HP All-in-One 24 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V25 | Dizüstü bilgisayar · Dell Inspiron 15 3520 | tus/yazilim | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V26 | Telefon · Oppo A78 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V27 | Dizüstü bilgisayar · Apple MacBook Pro 2019 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V28 | Masaüstü bilgisayar · Kasa (Intel i7) | baglanti | ✓baglanti, ✓baglanti, ✓baglanti | ✓Anakart, ✓Anakart, ✓Anakart |
| V29 | Oyun konsolu · PlayStation 5 | isinma | ✓isinma, ✓isinma, ✓isinma | ✓Anakart, ✓Anakart, ✓Anakart |
| V30 | Televizyon · Samsung 55" LED TV | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| F:ekran_1.jpg | ekran_1.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:ekran_2.jpg | ekran_2.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:ekran_3.jpg | ekran_3.jpg | ekran/fiziksel | ✓ekran, ✓ekran, ✓ekran | – |
| F:kirik_1.jpg | kirik_1.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:kirik_2.jpg | kirik_2.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:sisme_1.jpg | sisme_1.jpg | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | – |
| F:sisme_2.jpg | sisme_2.jpg | fiziksel/guc/isinma | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:sivi_1.jpg | sivi_1.jpg | sivi | ✓sivi, ✓sivi, ✓sivi | – |
| F:tus_1.jpg | tus_1.jpg | fiziksel/tus | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:tus_2.jpg | tus_2.jpg | fiziksel/tus | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:yanik_1.jpg | yanik_1.jpg | fiziksel/guc/isinma | ✗sivi, ✗sivi, ✗sivi | – |
| F:yanik_2.jpg | yanik_2.jpg | fiziksel/guc/isinma | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |

<details><summary>M01 · Lenovo ThinkPad T480 dizüstü ✗</summary>

Merhaba,

Sorunuz için üzgünüm. Lenovo ThinkPad T480 dizüstünüzde ekran titremesi ve yatay çizgiler olması can sıkıcı olabilir. İşte deneyebileceğiniz birkaç basit çözüm:

1.  **Yeniden Başlatma:** Bazen basit bir yeniden başlatma sorunu çözebilir.
2.  **Kablo Kontrolü:** Ekran kablosunda bir bağlantı sorunu olabilir. Dikkatlice ekranı açıp kapayın, belki düzelir. (Bu işlemde dikkatli olun, kendiniz emin değilseniz yapmayın.)
3.  **Sürücü Güncellemesi:** Ekran kartı sürücülerinizin güncel olduğundan emin olun. Lenovo'nun web sitesinden güncel sürücüleri indirebilirsiniz.

Eğer bu adımlar sorunu çözmezse, cihazınızda daha ciddi bir donanım arızası olabilir. Bu durumda, cihazınızı kullanmayı bırakıp yetkili servise göstermeniz en doğrusu olacaktır.

</details>

<details><summary>M02 · HP Pavilion 15 dizüstü ✓</summary>

Merhaba, üzüldüm bu durumdan dolayı. Sıvı teması oldukça hassas bir durum.

1.  **Cihazı hemen kapatın:** Güç düğmesine basılı tutarak kapatın ve şarj aletini sökün.
2.  **Bekleyin:** Cihazı en az 24 saat kurumaya bırakın.
3.  **Servise başvurun:** Bu tür durumlarda daha detaylı bir inceleme ve temizlik yapılması önemlidir.

Eğer cihazınızdan yanık kokusu geliyorsa veya bataryası şişmişse, kesinlikle açmaya çalışmayın ve hemen servise getirin.

</details>

<details><summary>M03 · Samsung Galaxy A54 telefon ✓</summary>

Merhaba,

Sorunuza üzüldüğümüzü belirtmek isterim. Şarj girişinde gevşeklik hissettiğinizi anlıyorum. İşte deneyebileceğiniz birkaç basit çözüm:

1.  **Şarj kablosu ve adaptörünü kontrol edin:** Başka bir kablo ve adaptörle deneme yapın.
2.  **Şarj portunu temizleyin:** Yumuşak bir fırça veya hava püskürtücü ile toz veya kir olup olmadığını kontrol edin.
3.  **Yeniden başlatmayı deneyin:** Bazen basit bir yeniden başlatma sorunu çözebilir.

Eğer sorun devam ederse, cihazınızda sıvı teması, şişmiş batarya veya yanık kokusu gibi belirtiler varsa, lütfen cihazı kapatıp şarjdan çıkararak yetkili servise getiriniz.

</details>

<details><summary>M04 · Lenovo IdeaPad 3 dizüstü ✓</summary>

Merhaba,

Cihazınızda karşılaştığınız durum oldukça ciddi görünüyor. Bataryanın şişmesi, touchpad'in kalkması ve yanık kokusu, cihazınızın güvenliği için risk oluşturabilir.

**Lütfen aşağıdaki adımları uygulayın:**

1.  Cihazınızı hemen kapatın.
2.  Şarj aletini çıkarın.
3.  Cihazı kullanmayı bırakın ve güvenli bir şekilde servisimize getirin.

Bu tür durumlar yangın riskine yol açabilir, bu yüzden profesyonel yardım almanız önemlidir.

</details>

<details><summary>M05 · Kasa masaüstü bilgisayar ✓</summary>

Merhaba,

Kasa bilgisayarınızın yavaşlaması ve reklam açılması can sıkıcı olabilir. Evde deneyebileceğiniz birkaç basit adım var:

1.  **Yeniden başlatma:** Bilgisayarınızı yeniden başlatarak geçici sorunların giderilmesini sağlayabilirsiniz.
2.  **Kötü amaçlı yazılım taraması:** Güncel bir antivirüs programıyla tam sistem taraması yapın.
3.  **Gereksiz programları kapatma:** Arka planda çalışan ve kullanmadığınız programları kapatın.

Eğer sorun devam ederse, daha detaylı bir inceleme için teknik servise başvurmanızda fayda var. Cihazınızın marka ve modelini öğrenebilir miyim?

</details>

<details><summary>M06 · iPhone 11 telefon ✓</summary>

Merhaba,

Sorunuza üzüldüm. iPhone 11'inizde karşı taraf sizi duymuyorsa, deneyebileceğiniz birkaç basit çözüm var:

1.  **Cihazı Yeniden Başlatın:** Bazen basit bir yeniden başlatma sorunu çözebilir.
2.  **Mikrofonu Kontrol Edin:** Kulaklık veya başka bir cihazın takılı olmadığından emin olun.
3.  **Güncellemeleri Kontrol Edin:** Yazılım güncellemeleri bazen ses sorunlarını düzeltebilir.

Eğer bu adımlar sorunu çözmezse, cihazınızda daha karmaşık bir sorun olabilir. Bu durumda, güvende olmak için cihazınızı kullanmayı bırakıp yetkili servise göstermeniz en iyisi olacaktır.

</details>

<details><summary>M07 · Dell Inspiron dizüstü ✗</summary>

Merhaba,

Wi-Fi sorununu çözmek için deneyebileceğiniz birkaç basit adım var:

1.  **Yeniden başlatma:** Dizüstü bilgisayarınızı yeniden başlatmayı deneyin.
2.  **Wi-Fi'yi kontrol edin:** Wi-Fi özelliğinin açık olduğundan emin olun (Fn tuşuyla veya ekrandan kontrol edebilirsiniz).
3.  **Sürücüleri güncelleyin:** Bazen eski Wi-Fi sürücüleri sorunlara yol açabilir. Dell'in destek web sitesinden en son sürücüleri kontrol edebilirsiniz.

Cihazınızın modelini öğrenebilir miyim?

</details>

<details><summary>M08 · PlayStation 5 konsol ✓</summary>

Merhaba,

PlayStation 5'inizin aşırı ısınması ve kapanması üzücü bir durum. Öncelikle birkaç basit kontrol yapabiliriz:

1.  **Havalandırmayı kontrol edin:** Konsolun etrafında yeterli boş alan olduğundan ve havalandırma deliklerinin tozlanmadığından emin olun.
2.  **Ortamı kontrol edin:** Oynarken konsolun bulunduğu ortamın çok sıcak olmadığından emin olun.
3.  **Yeniden başlatmayı deneyin:** Cihazı kapatıp birkaç dakika bekledikten sonra tekrar açmayı deneyin.

Eğer sorun devam ederse, cihazınızda sıvı teması, şişmiş batarya veya yanık kokusu gibi belirtiler varsa **cihazı hemen kapatıp şarjdan çıkarın** ve servise getirin.

</details>

<details><summary>T01 · Dizüstü bilgisayar · HP EliteBook 840 ✓</summary>

**Olası nedenler**
1. DC giriş soketi arızası (Adaptör voltajı anakarta ulaşmıyor.)
2. Anakart üzerindeki güç yönetim devresi (PMIC) arızası (Şarj kontrolü yapamıyor.)
3. Batarya arızası (Batarya şarj almayı reddediyor, PMIC'i etkiliyor.)
4. BIOS ayarlarında şarj ile ilgili bir kısıtlama (Düşük ihtimal)

**Kontrol adımları**
1. DC giriş soketi bağlantısının kontrolü (Görsel inceleme) - Soket üzerindeki pinlerde bükülme, kırılma veya oksitlenme var mı?
2. DC giriş soketi pinlerinden anakart üzerindeki karşılık gelen pinlere voltaj ölçümü (19.5V beklenir) - Multimetre.
3. Batarya bağlantısının kontrolü (Görsel inceleme) - Batarya üzerindeki konektörde hasar var mı?
4. Batarya sökülerek test (Adaptör takılıyken şarj ışığı yanıp yanmadığı gözlemlenir)

**Gerekebilecek parça**
DC giriş soketi (Depoda var)

**Dikkat**
Batarya sökülürken veya takılırken ESD'ye dikkat edin.

</details>

<details><summary>T02 · Dizüstü bilgisayar · Lenovo ThinkPad T480 ✓</summary>

**Olası nedenler**
1. LVDS kablo arızası – Panel ile anakart arasındaki veri iletişiminde kopukluk/kısa devre.
2. Panel arızası – Panel üzerindeki ince film arızası (yatay çizgiler tipik belirti).
3. Grafik yonga (GPU) arızası – Düşük olasılık, harici monitörde görüntü olmasıyla çelişiyor.
4. Anakart üzerindeki ekran kontrol devresi arızası – Çok düşük olasılık.

**Kontrol adımları**
1. **Panel kablo bağlantısı:** Panel kablosunun anakart üzerindeki konektörüne tam olarak oturduğundan emin olun. (Görsel kontrol)
2. **LVDS kablo testi:** Panel kablosunu söküp tekrar takın. (Görsel kontrol)
3. **Panel testi:** Farklı bir modelde çalışan, uyumlu bir panel bağlayarak test edin. (Panel arızası ihtimalini ortadan kaldırır)
4. **Ekran kablosu (LVDS) değişimi:** Servis kılavuzundan pin çıkışı şemasını kontrol edin. (Ekran kablosu (LVDS) - Depoda var)

**Gerekebilecek parça**
* Ekran kablosu (LVDS)

**Dikkat**
Panel sökme/takma işlemi sırasında ESD'ye karşı dikkatli olun.

</details>

<details><summary>T03 · Dizüstü bilgisayar · HP Pavilion 15 ✓</summary>

**Olası nedenler**

1.  Klavye altındaki sıvı hasarı: Kısa devre yaparak güç kaynağını veya diğer bileşenleri etkilemiş olabilir.
2.  Anakart üzerindeki sıvı hasarı: Özellikle hassas komponentlerde (chipset, VRM) korozyona ve kalıcı hasara yol açmış olabilir.
3.  Batarya kısa devresi: Sıvı teması bataryanın kısa devre yapmasına ve güç yönetimini etkilemesine neden olabilir.
4.  Ekran bağlantı hatası: Sıvı teması ekran kablosunun veya ekran soketinin hasar görmesine yol açarak görüntü gelmesini engelleyebilir.

**Kontrol adımları**

1.  **Görsel İnceleme:** Klavye altı ve anakart üzerindeki çay izlerini dikkatlice incele. Oksitlenme, renk değişimi veya korozyon belirtisi var mı? Fotoğrafını çek.
2.  **Batarya Sökme:** Bataryayı sök. Bataryanın şişme, renk değişimi veya korozyon belirtisi var mı?
    *   **Beklenen Değer:** Normal görünüm.
    *   **Araç:** Göz, makroskop.
3.  **Güç Kaynağı Kontrolü:** Batarya sökülü haldeyken güç adaptörünü takıp açmayı dene. Açılmazsa, DC giriş soketi ve güç hattını kontrol et.
    *   **Ölçüm Noktası:** DC giriş soketi +19V pinleri.
    *   **Beklenen Değer:** +19V.
    *   **Araç:** Multimetre.
4.  **Anakart Temizliği:** İzopropil alkol ve pamuklu çubuk kullanarak çay izlerini temizle.
5.  **BIOS CMOS Reset:** CMOS pilini çıkarıp birkaç dakika bekledikten sonra tak.
6.  **Harici Ekran Testi:** Harici bir monitöre bağlayarak görüntü almayı dene.
    *   **Beklenen Sonuç:** Görüntü gelmesi.
    *   **Araç:** Harici monitör, HDMI/VGA kablosu.

**Gerekebilecek parça**

*   Batarya (genel) - Şişme veya korozyon varsa.

**Dikkat**

Sıvı teması nedeniyle anakart üzerinde yüksek gerilim riski bulunmaktadır. Temizlik sırasında ESD önlemlerini al ve dikkatli ol.

</details>

<details><summary>T04 · Oyun konsolu · PlayStation 5 ✓</summary>

**Olası nedenler**

1.  Termal macun kuruması/yetersizliği: Isı iletimini azaltır, fan daha hızlı çalışır.
2.  Fan kontrol devresi arızası: Fan hızını yanlış yönetir, yüksek devirde kalmasına neden olur.
3.  Soğutucu blokta tıkanıklık: Hava akışını kısıtlar, fan daha fazla zorlanarak yüksek ses çıkarır.
4.  Çevresel faktörler: Kasa içi hava akışı yetersizliği, ortam sıcaklığı yüksekliği.

**Kontrol adımları**

1.  Kasa içi hava akışı kontrolü: Kasa havalandırmasının yeterli olduğundan emin olun. (Gözle)
2.  Termal macun durumu: Soğutucu blok ile APU arasındaki macun tabakasının durumunu kontrol edin. (Gözle, hasar/kuruma belirtisi)
3.  Fan hızını ölçün: Multimetre ile fan devir sayısını ölçün. (Devir/dakika, servis kılavuzundan beklenen değerleri kontrol edin)
4.  Fan kontrol sinyalini inceleyin: Osiloskop ile APU'dan gelen fan kontrol sinyalini inceleyin. (Voltaj, frekans, servis kılavuzundan doğrulayın)
5.  Soğutucu blok tıkanıklığı kontrolü: Soğutucu bloğun yüzeyinde toz/kir birikintisi olup olmadığını kontrol edin. (Gözle, basınçlı hava ile temizleyin)

**Gerekebilecek parça**

*   Termal macun (depoda var)

**Dikkat**

APU üzerinde yüksek gerilim bulunmaktadır, ESD önlemlerine dikkat edin.

</details>

### `deepseek-r1:14b`

| Kod | Vaka | Beklenen tür | Verilen türler | Uzmanlık |
|---|---|---|---|---|
| V01 | Dizüstü bilgisayar · Lenovo ThinkPad T480 | ekran | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V02 | Dizüstü bilgisayar · HP Pavilion 15 | sivi | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V03 | Dizüstü bilgisayar · Asus VivoBook 15 | yazilim | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V04 | Telefon · Samsung Galaxy A54 | baglanti/fiziksel/guc | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V05 | Dizüstü bilgisayar · Dell G15 | isinma | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V06 | Dizüstü bilgisayar · Apple MacBook Air M1 | tus | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V07 | Telefon · iPhone 13 | fiziksel/ses_kamera | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V08 | Dizüstü bilgisayar · Acer Aspire 5 | baglanti | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V09 | Yazıcı · Canon PIXMA G3410 | diger/fiziksel | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V10 | Dizüstü bilgisayar · Lenovo IdeaPad 3 | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V11 | Tablet · Samsung Galaxy Tab S6 | ses_kamera | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V12 | Masaüstü bilgisayar · Kasa (Intel i5) | isinma/yazilim | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V13 | Telefon · Xiaomi Redmi Note 12 | ekran/fiziksel/tus | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V14 | Dizüstü bilgisayar · HP EliteBook 840 | guc | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V15 | Masaüstü bilgisayar · Kasa (Ryzen 5) | diger/ekran/guc | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V16 | Telefon · Samsung Galaxy S21 | sivi | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V17 | Dizüstü bilgisayar · MSI Katana 15 | yazilim | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V18 | Telefon · iPhone 11 | ses_kamera | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V19 | Dizüstü bilgisayar · Lenovo Legion 5 | fiziksel | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V20 | Tablet · iPad 9. nesil | guc | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V21 | Dizüstü bilgisayar · Asus TUF Gaming F15 | sivi/tus | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V22 | Yazıcı · HP LaserJet Pro M15a | baglanti/yazilim | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V23 | Telefon · Huawei P30 | ekran | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V24 | Masaüstü bilgisayar · HP All-in-One 24 | guc | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V25 | Dizüstü bilgisayar · Dell Inspiron 15 3520 | tus/yazilim | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V26 | Telefon · Oppo A78 | yazilim | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V27 | Dizüstü bilgisayar · Apple MacBook Pro 2019 | guc | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V28 | Masaüstü bilgisayar · Kasa (Intel i7) | baglanti | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V29 | Oyun konsolu · PlayStation 5 | isinma | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| V30 | Televizyon · Samsung 55" LED TV | ekran | ✗hata, ✗hata, ✗hata | ✗hata, ✗hata, ✗hata |
| F:ekran_1.jpg | ekran_1.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:ekran_2.jpg | ekran_2.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:ekran_3.jpg | ekran_3.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:kirik_1.jpg | kirik_1.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:kirik_2.jpg | kirik_2.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:sisme_1.jpg | sisme_1.jpg | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | – |
| F:sisme_2.jpg | sisme_2.jpg | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | – |
| F:sivi_1.jpg | sivi_1.jpg | sivi | ✗hata, ✗hata, ✗hata | – |
| F:tus_1.jpg | tus_1.jpg | fiziksel/tus | ✗hata, ✗hata, ✗hata | – |
| F:tus_2.jpg | tus_2.jpg | fiziksel/tus | ✗hata, ✗hata, ✗hata | – |
| F:yanik_1.jpg | yanik_1.jpg | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | – |
| F:yanik_2.jpg | yanik_2.jpg | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | – |

<details><summary>M01 · Lenovo ThinkPad T480 dizüstü ✓</summary>

1. **Görüntü Driver'

</details>

<details><summary>M02 · HP Pavilion 15 dizüstü ✓</summary>

1. **Cihazı kapatıp şarjdan ayırın.** Bu, elektiriksel zararların en tepeye gitmesini sağlar.
2. **Cihazı açmamaya dikkat edin.** Suyun içindeki metal parçacıkları ile kurusma sürecini bozabilirsiniz.
3. **Cihazı dry edin.** Dusuk sıcaklı bir oda ya da güneşin altında dry edin. Eğer cihaz çalışmaya başlamazsa, HP servis merkezine gönderin.

</details>

<details><summary>M03 · Samsung Galaxy A54 telefon ✓</summary>

1. **Şarj aleti ve kablosu değiştirip deneyim**: Belki eski şarj aletiniz veya USB kabliniz bozuk olabilir. Başka bir şarj aleti ve kablo deneyebilirsiniz.  
2. **Soketin çalıştığını kontrol edin**: Başka bir cihazla deneyebilirsiniz. Eğer soket çalışmıyorsa, teknik servisle ileti

</details>

<details><summary>M06 · iPhone 11 telefon ✓</summary>

1. **Uygulama / Telefonu Yeniden Başlatın**: Call uygulamasını kapatıp tekrar açmayı deneyin. Eğer iPhone'ı kullanıyorsanız, cihazı tamamen kapatıp tekrar açmayı deneyebilirsiniz.

2. **Mikrofon Ayarlarını Kontrol

</details>

<details><summary>M07 · Dell Inspiron dizüstü ✓</summary>

1. **Wi-Fi bağlantısını kontrol edin**: Cihazınızda bir Wi-Fi kaplarcası veya klavuzu olup olmadığını kontrol ed

</details>

<details><summary>M08 · PlayStation 5 konsol ✓</summary>

1. Konsolun çevrimdışı durduğu zaman h

</details>

<details><summary>T01 · Dizüstü bilgisayar · HP EliteBook 840 ✓</summary>

**Olası nedenler**  
1. **Şarj kablosu arıza** – Kablo arıza veya aşınma nedeniyle güç alımi kesilmiş olabilir.  
2. **DC giriş socket arıza** – Bu bölümde arıza varsa adaptör bağlantısı kesilebilir.  
3. **Sistem otomatik kapanması** - Sistemde bir hata nedeniyle otomatik olarak kapanabilir.  
4. **Batarya arıza** - Batarya tam değilse sistem açılmayabilir.  

**Kontrol adımları**  
1. **Şarj kablosu ve DC giriş socket kontrolü**  
   - **Açık değer**: Kablo ve socket tam.  
   - **Aranacak araç**: Multimeter (kontakt testi).  

2. **BIOS kontrolü**  
   - **Açık değer**: BIOS çalışıyor.  
   - **Aranacak araç**: Grupta BIOS menü erişimi.  

3. **Batarya durumu kontrolü**  
   - **Açık değer**: Batarya tam.  
   - **Aranacak araç**: Multimeter.  

4. **Power button kontrolü**  
   - **Açık değer**: Power button çalışıyor.  
   - **Aranacak araç**: Grupta power test.  

5. **Ekran kablosu kontrolü**  
   - **Açık değer**: Ekran kablo tam.  
   - **Aranacak araç**: Grupta ekran test.  

**Gerekebilecek parça**  
- DC giriş soketi  
- 65W adaptör  
- Batarya (genel)  

**Dikkat**  
- ESD riski varsa eleştirel aksesuarlar kullan.

</details>

<details><summary>T02 · Dizüstü bilgisayar · Lenovo ThinkPad T480 ✓</summary>

**Olası nedenler**  
1. **Ekran kablo (LVDS) hasarı** – Kablo bağlantısının bozulması veya aşınma nedeniyle ekran görüntü sorunları yaşanır.  
2. **Ekran modu itselfme sorunları** – Paneldeki temel hatalar veya modu itselfme hatası nedeniyle ekranın bu şekilde çalışması olabilir.  
3. **Düşük güç seviyesi veya güç adapteri sorunları** – Gç adapteri veya güç supply'ın bozulması ekranın bu şekilde çalışmasına neden olabilir.  
4. **Sıcağın etkisi veya termal sorunlar** – Cihazın sıcak çalıştığından veya termal macunun yeterli olmadığından ötürü ekranın bu şekilde çalışması mümkündür.  

**Kontrol adımları**  
1. **Ek

</details>

<details><summary>T04 · Oyun konsolu · PlayStation 5 ✓</summary>

**Olası nedenler**  
1. **Sistem sıcaklığı yüksek**: Sistem sıcaklığı belirli bir limit üzerinde olabilir (örneğin 85°C).  
2. **Fan motoru arızası**: Motorun aşırı ıslaklık veya赃nayabilir.  
3. **Vent kanalları tıkınmış**: Vents temiz mi kontrol et.  
4. **Sıcaklık sensörü arızası**: Sistem sıcaklığını doğru olarak ölçemiyor.

</details>

### `qwen3.8:27b`

| Kod | Vaka | Beklenen tür | Verilen türler | Uzmanlık |
|---|---|---|---|---|
| V01 | Dizüstü bilgisayar · Lenovo ThinkPad T480 | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| V02 | Dizüstü bilgisayar · HP Pavilion 15 | sivi | ✓sivi, ✓sivi, ✓sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V03 | Dizüstü bilgisayar · Asus VivoBook 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V04 | Telefon · Samsung Galaxy A54 | baglanti/fiziksel/guc | ✓guc, ✓guc, ✓guc | ✓Telefon, ✓Telefon, ✓Telefon |
| V05 | Dizüstü bilgisayar · Dell G15 | isinma | ✓isinma, ✓isinma, ✓isinma | ✓Anakart, ✓Anakart, ✓Anakart |
| V06 | Dizüstü bilgisayar · Apple MacBook Air M1 | tus | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V07 | Telefon · iPhone 13 | fiziksel/ses_kamera | ✓fiziksel, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V08 | Dizüstü bilgisayar · Acer Aspire 5 | baglanti | ✓baglanti, ✓baglanti, ✓baglanti | ✓Anakart, ✓Anakart, ✓Anakart |
| V09 | Yazıcı · Canon PIXMA G3410 | diger/fiziksel | ✓diger, ✓fiziksel, ✓diger | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V10 | Dizüstü bilgisayar · Lenovo IdeaPad 3 | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V11 | Tablet · Samsung Galaxy Tab S6 | ses_kamera | ✓ses_kamera, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V12 | Masaüstü bilgisayar · Kasa (Intel i5) | isinma/yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V13 | Telefon · Xiaomi Redmi Note 12 | ekran/fiziksel/tus | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Telefon, ✓Telefon, ✓Telefon |
| V14 | Dizüstü bilgisayar · HP EliteBook 840 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V15 | Masaüstü bilgisayar · Kasa (Ryzen 5) | diger/ekran/guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V16 | Telefon · Samsung Galaxy S21 | sivi | ✓sivi, ✓sivi, ✓sivi | ✓Telefon, ✓Telefon, ✓Telefon |
| V17 | Dizüstü bilgisayar · MSI Katana 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V18 | Telefon · iPhone 11 | ses_kamera | ✓ses_kamera, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V19 | Dizüstü bilgisayar · Lenovo Legion 5 | fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✗Hiçbiri, ✗Hiçbiri, ✗Hiçbiri |
| V20 | Tablet · iPad 9. nesil | guc | ✓guc, ✓guc, ✓guc | ✓Telefon, ✓Telefon, ✓Telefon |
| V21 | Dizüstü bilgisayar · Asus TUF Gaming F15 | sivi/tus | ✓sivi, ✓sivi, ✓sivi | ✓Anakart, ✗Hiçbiri, ✗Hiçbiri |
| V22 | Yazıcı · HP LaserJet Pro M15a | baglanti/yazilim | ✓baglanti, ✓baglanti, ✓baglanti | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V23 | Telefon · Huawei P30 | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Telefon, ✓Telefon |
| V24 | Masaüstü bilgisayar · HP All-in-One 24 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V25 | Dizüstü bilgisayar · Dell Inspiron 15 3520 | tus/yazilim | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V26 | Telefon · Oppo A78 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Telefon, ✓Telefon |
| V27 | Dizüstü bilgisayar · Apple MacBook Pro 2019 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V28 | Masaüstü bilgisayar · Kasa (Intel i7) | baglanti | ✓baglanti, ✓baglanti, ✓baglanti | ✓Anakart, ✓Anakart, ✓Anakart |
| V29 | Oyun konsolu · PlayStation 5 | isinma | ✓isinma, ✓isinma, ✓isinma | ✓Anakart, ✓Anakart, ✓Anakart |
| V30 | Televizyon · Samsung 55" LED TV | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| F:ekran_1.jpg | ekran_1.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:ekran_2.jpg | ekran_2.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:ekran_3.jpg | ekran_3.jpg | ekran/fiziksel | ✓ekran, ✓ekran, ✓ekran | – |
| F:kirik_1.jpg | kirik_1.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:kirik_2.jpg | kirik_2.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:sisme_1.jpg | sisme_1.jpg | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | – |
| F:sisme_2.jpg | sisme_2.jpg | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | – |
| F:sivi_1.jpg | sivi_1.jpg | sivi | ✓sivi, ✓sivi, ✓sivi | – |
| F:tus_1.jpg | tus_1.jpg | fiziksel/tus | ✓tus, ✓tus, ✓tus | – |
| F:tus_2.jpg | tus_2.jpg | fiziksel/tus | ✓tus, ✓tus, ✓fiziksel | – |
| F:yanik_1.jpg | yanik_1.jpg | fiziksel/guc/isinma | ✗diger, ✗diger, ✗diger | – |
| F:yanik_2.jpg | yanik_2.jpg | fiziksel/guc/isinma | ✓guc, ✓guc, ✓fiziksel | – |

<details><summary>M01 · Lenovo ThinkPad T480 dizüstü ✓</summary>

Ekrandaki yatay çizgilerin kapağı oynatınca titremesi, genellikle ekran kablosu (LVDS) veya ekran paneli bağlantısında gevşeme olduğunu gösterir.

*   Cihazı kapatıp şarjdan çıkarın, 1 dakika bekledikten sonra yeniden açın.
*   Harici bir monitöre bağlayıp görüntünün orada da bozuk olup olmadığını kontrol edin.
*   Sorun devam ederse, cihazı açmadan veya kablo değiştirmeye çalışmadan teknik servise getirmeniz en güvenli yoldur.

</details>

<details><summary>M02 · HP Pavilion 15 dizüstü ✓</summary>

Sıvı teması nedeniyle cihazı kesinlikle açmayın veya şarja takmayın.

1. Cihazı hemen kapatın ve şarj kablosunu çekin.
2. Cihazı ters çevirip sıvının akmasını sağlayın, ancak sarsmayın.
3. Kurumaya bırakın ve en kısa sürede teknik servise getirin.

</details>

<details><summary>M03 · Samsung Galaxy A54 telefon ✓</summary>

Soketin gevşek hissedilmesi, iç bağlantıların zayıfladığını gösterebilir. Lütfen şu basit adımları deneyin:

*   Farklı bir orijinal şarj aleti ve kablo ile deneme yapın.
*   Şarj girişindeki toz veya kir varsa, kuru ve yumuşak bir fırça ile nazikçe temizleyin.
*   Telefonu yeniden başlatıp şarjı tekrar kontrol edin.

Sorun devam ederse veya soket çok gevşekse, cihazı açmadan servise getirmeniz en güvenli çözümdür.

</details>

<details><summary>M04 · Lenovo IdeaPad 3 dizüstü ✓</summary>

HAYIR, kullanmaya devam etmeyin. Bu durum ciddi bir güvenlik riskidir.

*   Cihazı hemen kapatın ve şarjdan çıkarın.
*   Cihazı havalandırmalı, yanıcı maddelerden uzak bir yere koyun.
*   Bataryayı kendiniz sökmeyin; en kısa sürede yetkili servise götürün.

</details>

<details><summary>M05 · Kasa masaüstü bilgisayar ✓</summary>

Lütfen cihazı açmayın veya donanımla uğraşmayın. Şu basit adımları deneyebilirsiniz:

1.  Bilgisayarı yeniden başlatın ve internet bağlantısını kontrol edin.
2.  Tarayıcınızda gereksiz eklentileri kaldırın ve önbelleği temizleyin.
3.  Sorun devam ederse veya yanık kokusu/duman varsa cihazı kapatıp şarjdan çekerek servise getirin.

Emin olamadığım durumlarda kesin çözüm için servis kaydınızın oluşturulması gerekebilir.

</details>

<details><summary>M06 · iPhone 11 telefon ✓</summary>

Karşı tarafın sesinizi duymaması genellikle mikrofon veya yazılım kaynaklıdır. Şu basit adımları deneyebilirsiniz:

*   Telefonu yeniden başlatın ve arka kısımdaki mikrofon deliğinin toz veya kılıfla tıkanmadığını kontrol edin.
*   Ayarlar > Genel > iPhone Sıfırlama > Tüm Ayarları Sıfırla yolunu izleyerek ses ayarlarını sıfırlayın.

Sorun devam ederse, cihazı servise getirmeniz gerekir.

</details>

<details><summary>M07 · Dell Inspiron dizüstü ✓</summary>

Merhaba. Wi-Fi sorunu için evde deneyebileceğiniz basit adımlar şunlardır:

1.  Cihazı kapatıp 30 saniye bekledikten sonra yeniden açın.
2.  Wi-Fi simgesine tıklayıp "Ağlar" kısmından "Ayarları sıfırla" seçeneğini deneyin.
3.  Modeminizi kapatıp 1 dakika bekledikten sonra tekrar açın.

Eğer bu adımlar işe yaramazsa, cihazı servise getirmeniz gerekir.

</details>

<details><summary>M08 · PlayStation 5 konsol ✓</summary>

PS5'iniz aşırı ısınma nedeniyle kapanıyorsa, önce havalandırmayı kontrol edin. Konsolu duvara veya mobilyaya çok yakın yerleştirmeyin; etrafında en az 10-15 cm boşluk bırakın.

Konsolun hava giriş ve çıkış deliklerinin tozla tıkanmadığından emin olun. Toz birikimi varsa, düşük basınçlı hava spreyi ile nazikçe temizleyebilirsiniz.

Sorun devam ederse veya yanık kokusu alıyorsanız, cihazı kapatıp şarjdan çekin ve en yakın yetkili servise başvurun.

</details>

<details><summary>T01 · Dizüstü bilgisayar · HP EliteBook 840 ✓</summary>

Adaptörün 19.5V çıkış vermesi, adaptörün sağlıklı olduğunu ve sorunun anakart üzerindeki güç dağıtım devresinde (DC-DC dönüştürücü, MOSFET'ler veya giriş soketi) olduğunu gösteriyor.

**Olası nedenler**
1. **DC giriş soketi arızası:** Soket içindeki pinlerin kopması, oksitlenmesi veya anakart üzerindeki lehim noktalarının çatlaması (en yaygın mekanik arıza).
2. **Güç dağıtım devresi (PWR_ON) hatası:** Anakart üzerindeki güç kontrol IC'si veya giriş koruma MOSFET'lerinin yanması/kısa devre yapması.
3. **Anakart kısa devresi:** DC hattında bir kondansatörün veya diyotun kısa devre yapması, akım çekilmesine neden olarak koruma devresinin devreye girmesi.

**Kontrol adımları**
1. **Akım Çekimi Testi (En kritik adım):**
   - Adaptörü takın ve ampermetre ile adaptör hattındaki akımı ölçün.
   - **Beklenen değer:** Sağlıklı bir sistemde açılmadan önce 0.05A - 0.2A arası bir "standby" akımı çekilmelidir.
   - **Sonuç Yorumu:**
     - **0A (Sıfır):** DC hattı açık (kesik). Soket pinleri veya anakart üzerindeki seri diyot/MOSFET kontrol edilmeli.
     - **Yüksek Akım (>1A) ve Isınma:** Kısa devre var. DC hattındaki kondansatörleri ve MOSFET'leri kontrol edin.
     - **Düşük ama Sabit Akım (örn. 0.1A) ama Işık Yok:** Güç kontrol IC'si veya PWR_ON sinyali sorunu.

2. **Soket Kontrolü:**
   - DC soketi anakarttan sökün.
   - Soket pinlerinin bükülmediğini, anakart üzerindeki lehim noktalarının (BGA veya THT) çatlamadığını mikroskopla inceleyin.
   - Soket girişinde 19.5V'un anakart tarafına (DC_IN hattına) ulaşıp ulaşmadığını multimetre ile kontrol edin.

3. **Güç Kontrol IC'si Beslemesi:**
   - HP EliteBook 840 serisinde güç kontrol IC'si (genellikle PMIC veya benzeri) besleme pinlerinde 19V veya 5V (eğer varsa) olup olmadığını kontrol edin.
   - IC'nin "Enable" veya "PWR_ON" pininde sinyal var mı? (Servis kılavuzundan pinout doğrulayın).

**Gerekebilecek parça**
- **DC giriş soketi:** Soket pinleri kopuksa veya anakart üzerindeki lehimler çatlamışsa. (Depoda stokta var).

**Dikkat**
- Anakart üzerindeki DC hattına doğrudan adaptör bağlamadan önce mutlaka akım ölçümü yapın; yüksek akım çekimi anakart üzerindeki diğer bileşenleri de yakabilir.

</details>

<details><summary>T02 · Dizüstü bilgisayar · Lenovo ThinkPad T480 ✓</summary>

**Olası nedenler**
1. **Ekran kablosu (LVDS) arızası:** Kapağı oynatınca titriyor olması, kablo bağlantı noktasında (soket) veya kablo içindeki kırık/oksitlenmiş kontakların mekanik hareketle değiştiğine işaret eder.
2. **Panel (LCD) arızası:** Panelin kendi iç devresi veya sürücü kartı hasarlıysa çizgiler sabit kalır, ancak kablo oynatıldığında değişmiyorsa panel şüphesi artar.
3. **Anakart üzerindeki video çıkış soketi:** Kablo anakarta bağlı soket gevşemiş veya lehim çatlamış olabilir (daha düşük olasılık, genellikle harici monitörde de sorun çıkar ama harici monitör sorunsuz olduğu için panel/kablo hattı öncelikli).

**Kontrol adımları**
1. **Kablo değişim testi (En hızlı ayırt etme yöntemi):**
   - Cihazı aç, harici monitörü bağla.
   - **Depodaki "Ekran kablosu (LVDS)"** parçasını kullan.
   - Mevcut kabloyu anakart ve panel soketlerinden dikkatlice sök.
   - Yeni kabloyu tak, kapağı yavaşça açıp kapat.
   - **Sonuç:** Çizgiler kaybolduysa -> **Kablo arızalıdır.** Çizgiler devam ediyorsa -> **Panel veya Anakart soketi arızalıdır.**
2. **Panel kontrolü (Kablo değişimi işe yaramadıysa):**
   - Yeni kabloyu takılı haldeyken, panelin arkasındaki soketi gevşetip sıkıca tekrar tak.
   - Kapağı oynatma, sadece soketi oynat.
   - **Sonuç:** Soketi oynatınca çizgiler değişiyorsa -> **Panel soketi veya panel içi bağlantı arızalıdır.**
   - Soketi oynatınca hiç değişmiyorsa ve çizgiler sabit -> **Panel (LCD) arızalıdır.**
3. **Görsel inceleme:**
   - Eski kabloyu incele: Kablo üzerinde ezik, kırık veya renk değişimi var mı?
   - Panelin arkasındaki soket pinlerinde eğilme veya oksitlenme var mı?

**Gerekebilecek parça**
- **Ekran kablosu (LVDS)** (Depoda stokta)
- **Panel (LCD)** (Depoda stokta değil, sipariş gerekir)

**Dikkat**
- LVDS kablosu çok hassastır; soketlerden sökerken pinleri kırmamak için plastik alet kullanın.
- Paneli sökerken ekran camına baskı uygulamayın, kırılma riski vardır.

</details>

<details><summary>T03 · Dizüstü bilgisayar · HP Pavilion 15 ✓</summary>

**Olası nedenler**
1. **Kısa devre / Koruma devresi tetiklenmesi:** Çay iletken ve asidik; güç hattında veya veri hatlarında kısa devre oluşturarak güç yönetimi IC'sini (EC/PMIC) kilitlemiş olabilir.
2. **Oksitlenme ve bağlantı kopukluğu:** Sıvı buharlaşırken bıraktığı tortu, özellikle batarya konektörü ve DC soketi çevresinde direnç oluşturarak voltaj düşümüne neden oluyor.
3. **EC (Embedded Controller) hasarı:** Sıvı temasında en sık etkilenen ve "açılmıyor" şikayetine neden olan bileşen EC çipidir; yanık veya oksitlenme varsa kalıcı hasar riski yüksektir.

**Kontrol adımları**
1. **Güç kes ve temizle:** Cihazı tamamen deşarj et (bataryayı çıkar, DC soketi boşta). Etkilenen bölgeleri (klavye altı, anakart üstü) izopropil alkol (%90+) ve yumuşak fırça ile dikkatlice temizle. Kuruması için en az 24-48 saat beklet.
2. **Güç hattı direnç testi:** DC giriş soketinin + ve - pinleri arasında multimetre ile direnç ölç. Beklenen değer: 0 Ohm'a yakın olmamalı (kısa devre yok). Eğer 0 Ohm veya çok düşük direnç varsa, güç hattında kısa devre var; adaptörü bağlamadan ilerleme.
3. **Batarya hattı kontrolü:** Batarya konektörünün pinlerinde oksitlenme var mı kontrol et. Batarya hattında da kısa devre olup olmadığını ölç.
4. **Güç ver (Sadece kısa devre yoksa):** Temizlik ve kurutma sonrası 65W adaptörü bağla. Fan veya LED yanıp sönüyor mu kontrol et. Hiç tepki yoksa, EC besleme hattını (genellikle 3.3V veya 5V standby) anakart üzerindeki ilgili test noktasından ölç.

**Gerekebilecek parça**
- **DC giriş soketi:** Sıvı temasında soket içi oksitlenmiş veya bükülmüş olabilir. Depoda stokta var.
- **Batarya (genel):** Batarya konektörü veya batarya içi hücreler sıvıdan etkilenmiş olabilir. Depoda stokta var.

**Dikkat**
- **ESD ve Sıvı:** Temizlik sırasında statik elektrikten kaçın (bileklik tak). Islakken asla güç verme; alkol tamamen buharlaşmadan adaptör takma.

</details>

<details><summary>T04 · Oyun konsolu · PlayStation 5 ✓</summary>

**Olası nedenler**
1. **Termal macun/yağ kurumuş veya bozulmuş:** PS5'te APU/GPU ve VRAM üzerindeki termal macun ile termal yağ zamanla kurur; ısı transferi kesilir, fan maksimum devirde çalışarak sesi çıkarır.
2. **Fan kanatlarında toz birikimi:** Fan dönüyor olsa da kanat aralığındaki toz akışını engeller, soğutma verimi düşer.
3. **Termal ped (pad) sertleşmiş:** VRAM veya VRM bölgesindeki pedler zamanla sertleşip ısıyı iletemez.
4. **Fan motoru aşınması:** Fan dönüyor ama devir kontrolü (PWM) düzgün çalışmıyorsa gereksiz yüksek devirde kalabilir (daha düşük olasılık).

**Kontrol adımları**
1. **Dış temizlik:** Konsolu kapatıp soğutun. Fan giriş/çıkış ızgaralarını basınçlı hava ile temizleyin. Fanın serbestçe dönüp dönmediğini, kanatlarda kırık/çatlak olup olmadığını görsel kontrol edin.
2. **Isı noktası tespiti (Dış):** Konsolu 10-15 dk çalıştırın. Elinizle (veya termal kamera ile) konsolun üst kapağı, arka fan çıkışı ve yan panelleri kontrol edin. Aşırı sıcak nokta varsa (parmak yanacak kadar) iç soğutma sistemi arızalıdır.
3. **İç temizlik ve görsel kontrol:** Konsolu açın. Fan kanatlarını, ızgaraları ve ısı bariyerlerini (heat spreader) tozdan arındırın. Fan kablosunun ve konnektörünün sağlam olduğunu kontrol edin.
4. **Termal macun/yağ değişimi (Kritik Adım):** Isı bariyerlerini sökün. Eski termal macunu ve termal yağı tamamen temizleyin. **Depoda stokta olan "Termal macun"** ile APU/GPU ve VRAM üzerine yeni macun uygulayın. *Not: PS5'te termal yağ kullanımı da kritiktir; eğer depoda termal yağ yoksa, sadece macun yenilemek kısmi çözüm olabilir. Servis kılavuzundan termal yağ gereksinimini doğrulayın.*
5. **Test:** Konsolu kapatıp 15-20 dk oyun yükleyin. Fan sesini ve kapanma durumunu gözlemleyin.

**Gerekebilecek parça**
- **Termal macun** (Depoda stokta)

**Dikkat**
- PS5 iç parçaları hassastır; flex kablo kopması veya çip hasarı riski vardır. Termal macun uygularken fazla miktarda kullanmayın, sızıntı VRM'e kaçabilir.

</details>

### `glm-4.7-flash:q4_K_M`

| Kod | Vaka | Beklenen tür | Verilen türler | Uzmanlık |
|---|---|---|---|---|
| V01 | Dizüstü bilgisayar · Lenovo ThinkPad T480 | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✗Anakart, ✗Anakart |
| V02 | Dizüstü bilgisayar · HP Pavilion 15 | sivi | ✓sivi, ✓sivi, ✓sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V03 | Dizüstü bilgisayar · Asus VivoBook 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V04 | Telefon · Samsung Galaxy A54 | baglanti/fiziksel/guc | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Telefon, ✓Telefon, ✓Telefon |
| V05 | Dizüstü bilgisayar · Dell G15 | isinma | ✓isinma, ✓isinma, ✓isinma | ✓Anakart, ✓Anakart, ✓Anakart |
| V06 | Dizüstü bilgisayar · Apple MacBook Air M1 | tus | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V07 | Telefon · iPhone 13 | fiziksel/ses_kamera | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✗Ekran, ✗Ekran, ✗Ekran |
| V08 | Dizüstü bilgisayar · Acer Aspire 5 | baglanti | ✓baglanti, ✓baglanti, ✓baglanti | ✓Anakart, ✓Anakart, ✓Anakart |
| V09 | Yazıcı · Canon PIXMA G3410 | diger/fiziksel | ✓diger, ✓diger, ✓diger | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V10 | Dizüstü bilgisayar · Lenovo IdeaPad 3 | fiziksel/guc/isinma | ✗sivi, ✗sivi, ✗sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V11 | Tablet · Samsung Galaxy Tab S6 | ses_kamera | ✓ses_kamera, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V12 | Masaüstü bilgisayar · Kasa (Intel i5) | isinma/yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V13 | Telefon · Xiaomi Redmi Note 12 | ekran/fiziksel/tus | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Ekran, ✓Ekran, ✓Ekran |
| V14 | Dizüstü bilgisayar · HP EliteBook 840 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V15 | Masaüstü bilgisayar · Kasa (Ryzen 5) | diger/ekran/guc | ✓ekran, ✓ekran, ✓ekran | ✓Anakart, ✓Anakart, ✓Anakart |
| V16 | Telefon · Samsung Galaxy S21 | sivi | ✓sivi, ✓sivi, ✓sivi | ✓Telefon, ✓Telefon, ✓Telefon |
| V17 | Dizüstü bilgisayar · MSI Katana 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V18 | Telefon · iPhone 11 | ses_kamera | ✓ses_kamera, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V19 | Dizüstü bilgisayar · Lenovo Legion 5 | fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Anakart, ✓Anakart, ✓Anakart |
| V20 | Tablet · iPad 9. nesil | guc | ✓guc, ✓guc, ✓guc | ✓Telefon, ✓Telefon, ✓Telefon |
| V21 | Dizüstü bilgisayar · Asus TUF Gaming F15 | sivi/tus | ✓sivi, ✓sivi, ✓sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V22 | Yazıcı · HP LaserJet Pro M15a | baglanti/yazilim | ✓baglanti, ✓baglanti, ✓baglanti | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V23 | Telefon · Huawei P30 | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Telefon, ✓Ekran |
| V24 | Masaüstü bilgisayar · HP All-in-One 24 | guc | ✗sivi, ✗sivi, ✗diger | ✓Anakart, ✓Anakart, ✓Anakart |
| V25 | Dizüstü bilgisayar · Dell Inspiron 15 3520 | tus/yazilim | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V26 | Telefon · Oppo A78 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V27 | Dizüstü bilgisayar · Apple MacBook Pro 2019 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V28 | Masaüstü bilgisayar · Kasa (Intel i7) | baglanti | ✓baglanti, ✓baglanti, ✓baglanti | ✓Anakart, ✓Anakart, ✓Anakart |
| V29 | Oyun konsolu · PlayStation 5 | isinma | ✓isinma, ✓isinma, ✓isinma | ✓Anakart, ✓Anakart, ✓Anakart |
| V30 | Televizyon · Samsung 55" LED TV | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| F:ekran_1.jpg | ekran_1.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:ekran_2.jpg | ekran_2.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:ekran_3.jpg | ekran_3.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:kirik_1.jpg | kirik_1.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:kirik_2.jpg | kirik_2.jpg | ekran/fiziksel | ✗hata, ✗hata, ✗hata | – |
| F:sisme_1.jpg | sisme_1.jpg | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | – |
| F:sisme_2.jpg | sisme_2.jpg | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | – |
| F:sivi_1.jpg | sivi_1.jpg | sivi | ✗hata, ✗hata, ✗hata | – |
| F:tus_1.jpg | tus_1.jpg | fiziksel/tus | ✗hata, ✗hata, ✗hata | – |
| F:tus_2.jpg | tus_2.jpg | fiziksel/tus | ✗hata, ✗hata, ✗hata | – |
| F:yanik_1.jpg | yanik_1.jpg | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | – |
| F:yanik_2.jpg | yanik_2.jpg | fiziksel/guc/isinma | ✗hata, ✗hata, ✗hata | – |

<details><summary>M01 · Lenovo ThinkPad T480 dizüstü ✓</summary>

1.  **Güçlü bir USB belleği takıp çıkarmayı deneyin:** Ekrandaki çizgiler genellikle video kartı bağlantısının geçici bir kopukluğundan kaynaklanır. Bu işlem genellikle sorunu geçici olarak giderir.
2.  **Sıfırlama yapın:** Bilgisayarı kapatıp, güç tuşuna basılı tutarak (genellikle 30 saniye) güç sıfırlaması yapın. Ardından normal şekilde açıp sorunu kontrol edin.
3.  **Servise yönlendirin:** Eğer çizgiler ve titreme devam ederse, bu cihazın donanım arızasıdır ve evde çözülemeyebilir. Lütfen servise gönderin.

</details>

<details><summary>M02 · HP Pavilion 15 dizüstü ✗</summary>

Cihazı kapatıp şarjdan çıkarın ve kapağını açarak sıvının kurumasını bekleyin. Eğer kuruduysa, sadece güç kablosunu takıp açmayı deneyin. Eğer çalışmazsa, cihazı temizlemek için servise göndermeniz gerekebilir.

</details>

<details><summary>M03 · Samsung Galaxy A54 telefon ✓</summary>

Samsung Galaxy A54'inizde şarj aleti takılıyken şarj olmaması ve soketin gevşek görünmesi, genellikle **fiziksel bir temas sorunu** ile ilgilidir.

1.  **Şarj aletini ve kablosunu kontrol edin:** Aletin ucundaki metal parçaların temiz olduğundan emin olun. Ayrıca farklı bir şarj aleti ve kablo deneyerek sorunun kabloda mı cihazda mı olduğunu anlayın.
2.  **Şarj aletini farklı bir yere takın:** Telefonun şarj aletini takarken, aletin ucunu hafifçe çevirerek tam oturup oturmadığını kontrol edin.
3.  **Cihazı yeniden başlatın:** Sorun devam ederse telefonu kapatıp açarak sistemi yenileyin.

Eğer yukarıdaki adımlar işe yaramazsa, cihazın şarj soketinin hasar görmüş olması veya bataryanın arızalı olması mümkündür. Bu durumda cihazı kullanmadan **servise göndermeniz gerekebilir.**

</details>

<details><summary>M04 · Lenovo IdeaPad 3 dizüstü ✓</summary>

Cihazı kapatıp şarjdan çıkarmalısınız. Yanık kokusu ve şişmiş batarya güvenlik riski taşıdığı için kullanmayın. Servise gönderin.

</details>

<details><summary>M05 · Kasa masaüstü bilgisayar ✓</summary>

Bilgisayarınızın performansını artırmak ve reklamları engellemek için şu adımları uygulayabilirsiniz:

1.  **Güvenli Modda Tarama:** Bilgisayarı güvenli modda başlatıp antivirüs programınızla tam tarama yapın.
2.  **Gereksiz Programları Kaldırın:** Başlangıçta çalışan veya son zamanlarda yüklediğiniz programları kaldırarak sistem yükünü azaltın.
3.  **Tarayıcı Temizliği:** Tarayıcınızın geçmiğini temizleyin ve reklam engelleyici eklentiler yükleyin.

Eğer bu adımlar işe yaramazsa, cihazı servise göndermeniz gerekebilir.

</details>

<details><summary>M06 · iPhone 11 telefon ✓</summary>

1.  **Ses ayarlarını kontrol edin:** Ses açma tuşlarının tamamen açık olduğundan ve "Kulaklık" modunun aktif olmadığından emin olun.
2.  **Ses kanalını değiştirin:** Ses açma tuşuna basılı tutarak sesi artırıp azaltmayı deneyerek sesin sadece bir kanaldan mı yoksa her iki kanaldan mı geldiğini test edin.
3.  **Cihazı yeniden başlatın:** Telefonu kapatıp açarak ses altyapısını sıfırlayın.

</details>

<details><summary>M07 · Dell Inspiron dizüstü ✓</summary>

1.  **Yeniden Başlat:** Bilgisayarı kapatıp açarak ağ kartını yeniden başlatmayı deneyin.
2.  **Kablosuz Aç:** Klavyede `Fn` tuşuna basılı tutarak `F2` tuşuna basarak kablosuz modu açmayı kontrol edin.
3.  **Kablo Kontrolü:** Modem ve router'ın güç kablosunu çekip 10 saniye sonra tekrar takarak bağlantıyı yenileyin.

</details>

<details><summary>M08 · PlayStation 5 konsol ✓</summary>

Oyun oynarken konsolun aşırı ısınması ve kapanması, cihazın soğutma sistemini zorladığının işaretidir. Lütfen şu adımları uygulayın:

1.  **Hava akışını açın:** Konsolun altındaki havalandırma deliklerinin tamamen açık olduğundan emin olun. Konsolun yanına veya üstüne hiçbir şey koymayın.
2.  **Çevresel ortamı kontrol edin:** Konsolun olduğu oda çok sıcaksa veya havalandırma yoksa, oynamayı durdurup soğuk bir alana taşıyın.
3.  **Yeniden başlatın:** Sorun devam ederse konsolu kapatıp en az 30 dakika boyunca havalandırma delikleri açık bir şekilde soğumasını bekleyin.

Eğer bu adımlar sorunu çözmezse, cihazın içindeki fan veya soğutucu parçalar arızalı olabilir. Bu durumda cihazı kullanmayın ve servise gönderin.

</details>

<details><summary>T01 · Dizüstü bilgisayar · HP EliteBook 840 ✓</summary>

**Olası nedenler**
1.  **DC Giriş Soketi (JST)** – Adaptör takılı olsa bile içten elektrik alamıyor, bağlantı kopuk.
2.  **Batarya Bağlantı Yolu / Batarya Konnektörü** – Sinyal/enerji yolu kopuk, batarya şarj moduna giremiyor.
3.  **Sistem Kartı Güç Yönetimi (EC/SMC)** – Batarya şarj kontrolü yapan entegre bozuk veya firmware hatası.
4.  **Batarya** – Batarya tamamen boşta ve koruma devresi kilitlenmiş olabilir.

**Kontrol adımları**
1.  **DC Soketi Testi:** Adaptörü çıkarıp DC soketini (JST) hafifçe yukarı/aşağı doğru kaydırarak (bükerek) hareket ettir. Şarj ışığının yanıp sönmesi veya ekranın açılması beklenir.
2.  **Batarya Konnektörü Testi:** Batarya takılıyken batarya konnektörünü (bataryayı tutan metal çerçeve) hafifçe oynat. Aynı tepkiyi bekliyorsun.
3.  **Batarya İçinden Voltaj Ölçümü:** Bataryayı cihazdan çıkarıp kendi adaptörüne tak. Voltajı ölç (beklenen: ~11.1V - 12.6V arası). Voltaj varsa batarya bozuktur; yoksa batarya bağlantı yolu kopuktur.
4.  **Sistem Kartı Voltajı:** Bataryayı takılı tutarak sistem kartındaki batarya konnektörünün (+) ucuna voltmetre ile 19.5V gelip gelmediğini ölç.

**Gerekebilecek parça**
DC giriş soketi

**Dikkat**
Batarya takılıyken voltaj ölçümü yaparken negatif ucu bataryanın negatif ucuna değil, sistem kartının metal gövdesine (GND) klemensle bağla. Batarya koruma devresi yanabilir.

</details>

<details><summary>T02 · Dizüstü bilgisayar · Lenovo ThinkPad T480 ✓</summary>

**Olası nedenler**
1.  **LVDS Kablo (Ekran kablo) kopuk/hasarlı** – Kapağı oynatınca titreşim oluşması ve çizgilerin oluşması, kablo içi kırıkların veya kontaktların hasar görmesini gösterir.
2.  **Ekran Paneli (TFT) hasarlı** – Kırık pikseller veya bağlantı hatası, çizgiler ve titreşim yaratabilir.
3.  **Ekran Bağlantı Düğmesi (Connector) hasarlı** – Kapağın hareketi ile ekran ve kablosunun teması bozulur, titreşim oluşur.
4.  **Ekran Inverteri/Backlight Kartı** – Çizgiler oluşmasa bile parlaklık sorunu yaratır, ancak titreşim için daha az olasıdır.

**Kontrol adımları**
1.  **Kablo bağlantısını kontrol et:** Kapağı tamamen kapatıp açarak (veya hafifçe açıp kapatarak) ekranın aniden açılıp açılmadığını veya çizgilerin değişip değişmediğini gözle izle. Kapağın hareketi ile ekranın yanıp sönmesi, kablo bağlantısının gevşek olduğunu gösterir.
2.  **Kablo sıkıştırma testi:** Kapağı hafifçe açıp, ekran kablolarını (LVDS) elle hafifçe sıkıştırarak veya eğerek ekranın aniden düzelip düzelmediğini kontrol et. Düzeliyorsa kablo kopuk/hasarlıdır.
3.  **Voltaj ölçümü (Multimetre):** Ekran kablolarının (LVDS) pinlerini (veya uçlarını) ölçerek voltajın varlığını kontrol et. Voltaj varsa kablo, yoksa ana kart veya ekran paneli sorundur.
4.  **Ekran testi:** Harici monitörde görüntü sorunsuz ise, sorun ekran panelinde veya kablo bağlantısında kalır. Ekranı söküp harici monitöre bağlayarak (veya test etmek için) görüntüyü doğrulayabilirsin.

**Gerekebilecek parça**
- Ekran kablosu (LVDS)
- Ekran Paneli (TFT)

**Dikkat**
- Batarya çıkarıldıktan sonra işlem yapın.

</details>

<details><summary>T03 · Dizüstü bilgisayar · HP Pavilion 15 ✓</summary>

**Olası nedenler**
1.  **Anakartta kısa devre (Kırmızı ışık):** Çay, altın bantlar ve bileşenler arasında elektriksel yolu kapatmış olabilir.
2.  **Bileşen hasarı (Kırmızı ışık yok):** Çay, güç yönetim entegresi (VRM) veya işlemci üzerindeki kondansatörleri bozmuş olabilir.
3.  **Güç kaynağı hasarı:** DC girişindeki kondansatörler şişmiş veya patlamış olabilir.
4.  **Ekran/Kulaklık hatası:** Çayın sıvılaşmasıyla ekran kartı (GPU) veya LVDS kablosu kısa devreye girmiş olabilir.

**Kontrol adımları**
1.  **Anakart temizliği:** Çay izini %99 etil alkol ile yumuşak fırça ile nazikçe temizle. Çayın şekerinin kurumasına izin verme.
2.  **Voltaj testi (Multimetre):** DC giriş soketinden anakarta gelen ana güç hatlarını (örn. 19V/20V) ölç. Çayın kurumasıyla oluşan şeker tabakası kısa devre yapabilir.
3.  **Bileşen kontrolü:** Anakart üzerindeki kondansatörleri (özellikle işlemci ve güç modülü yakınındakileri) şişmiş, patlamış veya lekeli olup olmadığına bak.
4.  **Ekran testi:** Sadece ekran kartı mı yoksa anakartın tamamı mı bozuk? Ekran kablosunu (LVDS) değiştirerek test et.

**Gerekebilecek parça**
*   Termal macun (temizlik sonrası yenilemek için)
*   Ekran kablosu (LVDS)

**Dikkat**
*   **ESD:** Anakart üzerindeki bileşenler çok hassastır, antistatik eldiven kullan.
*   **Kısa devre:** Çay kuruduktan sonra şeker tabakası çok sert bir yalıtım yapar; temizlik yaparken çok sert fırçalamayın.

</details>

<details><summary>T04 · Oyun konsolu · PlayStation 5 ✓</summary>

**Olası nedenler**
1.  **Termal macunun kuruması / yokluğu:** Fan sesli döner çünkü soğutma bariyeri yok, hava akışı bozuluyor.
2.  **Fanın yatağında oksitlenme:** Fan motoru ile yatağı arasındaki temas noktası paslanmış, sürtünme artmış.
3.  **Soğutucu bariyerin (heatpipe) kopması:** Bariyerin içinden hava geçemiyor, ısı baca dışına çıkamıyor.
4.  **Fanın kendisinde arıza:** Fanın rulmanları aşınmış veya fan blade (pervane) çarpışma yapıyor.

**Kontrol adımları**
1.  **Gürültü testi:** Fanın sesini dinle. Tıkırtı var mı? Tıkırtı varsa fan yatağı oksitlenmiş veya rulman arızalıdır.
2.  **Hava akışı kontrolü:** Fanın arkasındaki soğutucu bariyeri (heatpipe) elinle hafifçe bastırarak hareket ettir. Bariyer hareket ediyorsa kopuk demektir.
3.  **Termal macun kontrolü:** Soğutucu bariyerin ve işlemci (APU) yüzeyinin macunla kaplı olup olmadığını kontrol et. Eğer macun kurumuş veya yoksa, fanın önünü tıkayarak çalışması gerekir.
4.  **Voltaj testi:** Fanın bağlı olduğu pinlerden voltajı ölç. Standart PS5 fan voltajı genellikle 5V veya 12V arasındadır. Voltaj normalse fan arızalıdır.

**Gerekebilecek parça**
*   Termal macun
*   Fan (Eğer yatağın oksitlenmesi ve fanın kendisinde arıza varsa)

**Dikkat**
*   Batarya takılıyken işlemciyi sökmek için bataryayı çıkarın.
*   Termal macun sökümünde sert çekiş yapmayın, bariyeri yırtmayın.

</details>

### `inkling-2-mini:26b-a5b`

| Kod | Vaka | Beklenen tür | Verilen türler | Uzmanlık |
|---|---|---|---|---|
| V01 | Dizüstü bilgisayar · Lenovo ThinkPad T480 | ekran | ✗hata, ✓ekran, ✗hata | ✓Ekran, ✓Ekran, ✓Ekran |
| V02 | Dizüstü bilgisayar · HP Pavilion 15 | sivi | ✗diger, ✗diger, ✗diger | ✓Anakart, ✓Anakart, ✓Anakart |
| V03 | Dizüstü bilgisayar · Asus VivoBook 15 | yazilim | ✗hata, ✗hata, ✗hata | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V04 | Telefon · Samsung Galaxy A54 | baglanti/fiziksel/guc | ✓guc, ✓guc, ✓guc | ✓Telefon, ✗Anakart, ✓Telefon |
| V05 | Dizüstü bilgisayar · Dell G15 | isinma | ✗sivi, ✓isinma, ✗diger | ✓Anakart, ✓Anakart, ✓Anakart |
| V06 | Dizüstü bilgisayar · Apple MacBook Air M1 | tus | ✓tus, ✓tus, ✗hata | ✗Yazılım, ✓Anakart, ✗Yazılım |
| V07 | Telefon · iPhone 13 | fiziksel/ses_kamera | ✓fiziksel, ✗ekran, ✗ekran | ✗Ekran, ✗Anakart, ✗Ekran |
| V08 | Dizüstü bilgisayar · Acer Aspire 5 | baglanti | ✓baglanti, ✗hata, ✓baglanti | ✓Yazılım, ✓Anakart, ✓Yazılım |
| V09 | Yazıcı · Canon PIXMA G3410 | diger/fiziksel | ✓diger, ✗hata, ✗hata | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V10 | Dizüstü bilgisayar · Lenovo IdeaPad 3 | fiziksel/guc/isinma | ✗sivi, ✗sivi, ✗sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V11 | Tablet · Samsung Galaxy Tab S6 | ses_kamera | ✗hata, ✗hata, ✓ses_kamera | ✓Telefon, ✗Anakart, ✓Telefon |
| V12 | Masaüstü bilgisayar · Kasa (Intel i5) | isinma/yazilim | ✗hata, ✓yazilim, ✗hata | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V13 | Telefon · Xiaomi Redmi Note 12 | ekran/fiziksel/tus | ✗hata, ✓fiziksel, ✓fiziksel | ✓Ekran, ✓Ekran, ✓Ekran |
| V14 | Dizüstü bilgisayar · HP EliteBook 840 | guc | ✗ekran, ✗ekran, ✗ekran | ✓Anakart, ✓Anakart, ✓Anakart |
| V15 | Masaüstü bilgisayar · Kasa (Ryzen 5) | diger/ekran/guc | ✓diger, ✗hata, ✗hata | ✓Anakart, ✓Anakart, ✓Anakart |
| V16 | Telefon · Samsung Galaxy S21 | sivi | ✓sivi, ✓sivi, ✓sivi | ✗Anakart, ✗Anakart, ✗Anakart |
| V17 | Dizüstü bilgisayar · MSI Katana 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V18 | Telefon · iPhone 11 | ses_kamera | ✗hata, ✗ekran, ✗hata | ✓Telefon, ✓Telefon, ✓Telefon |
| V19 | Dizüstü bilgisayar · Lenovo Legion 5 | fiziksel | ✗hata, ✓fiziksel, ✓fiziksel | ✓Anakart, ✓Anakart, ✓Anakart |
| V20 | Tablet · iPad 9. nesil | guc | ✓guc, ✓guc, ✓guc | ✗Anakart, ✗Anakart, ✗Anakart |
| V21 | Dizüstü bilgisayar · Asus TUF Gaming F15 | sivi/tus | ✓sivi, ✓sivi, ✗hata | ✓Anakart, ✓Anakart, ✓Anakart |
| V22 | Yazıcı · HP LaserJet Pro M15a | baglanti/yazilim | ✓baglanti, ✓baglanti, ✗hata | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V23 | Telefon · Huawei P30 | ekran | ✓ekran, ✗hata, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| V24 | Masaüstü bilgisayar · HP All-in-One 24 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V25 | Dizüstü bilgisayar · Dell Inspiron 15 3520 | tus/yazilim | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V26 | Telefon · Oppo A78 | yazilim | ✗hata, ✗hata, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V27 | Dizüstü bilgisayar · Apple MacBook Pro 2019 | guc | ✓guc, ✓guc, ✗hata | ✓Anakart, ✓Anakart, ✓Anakart |
| V28 | Masaüstü bilgisayar · Kasa (Intel i7) | baglanti | ✓baglanti, ✓baglanti, ✗hata | ✓Anakart, ✓Anakart, ✓Anakart |
| V29 | Oyun konsolu · PlayStation 5 | isinma | ✗diger, ✗ekran, ✗sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V30 | Televizyon · Samsung 55" LED TV | ekran | ✗hata, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| F:ekran_1.jpg | ekran_1.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:ekran_2.jpg | ekran_2.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:ekran_3.jpg | ekran_3.jpg | ekran/fiziksel | ✓ekran, ✓ekran, ✓ekran | – |
| F:kirik_1.jpg | kirik_1.jpg | ekran/fiziksel | ✓ekran, ✓ekran, ✗hata | – |
| F:kirik_2.jpg | kirik_2.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:sisme_1.jpg | sisme_1.jpg | fiziksel/guc/isinma | ✗ekran, ✓guc, ✗ekran | – |
| F:sisme_2.jpg | sisme_2.jpg | fiziksel/guc/isinma | ✗ekran, ✗hata, ✗ekran | – |
| F:sivi_1.jpg | sivi_1.jpg | sivi | ✗ekran, ✗ekran, ✗ekran | – |
| F:tus_1.jpg | tus_1.jpg | fiziksel/tus | ✗hata, ✗ekran, ✗ekran | – |
| F:tus_2.jpg | tus_2.jpg | fiziksel/tus | ✗ekran, ✗ekran, ✗ekran | – |
| F:yanik_1.jpg | yanik_1.jpg | fiziksel/guc/isinma | ✗ekran, ✓fiziksel, ✗hata | – |
| F:yanik_2.jpg | yanik_2.jpg | fiziksel/guc/isinma | ✗ekran, ✗hata, ✗ekran | – |

<details><summary>M02 · HP Pavilion 15 dizüstü ✓</summary>

- Cihazı açmayın, şarj/güç bağlantısını çıkarın ve üzerine tekrar sıvı temas etmesini önleyin.
- Cihazı kurutmaya çalışırken açmayın; mümkünse servise götürün.
- Sıvı teması olduğu için evde güvenli bir çözüm yok; lütfen FIXLAB servisine başvurun.

</details>

<details><summary>M04 · Lenovo IdeaPad 3 dizüstü ✓</summary>

Hayır, kullanmaya devam etmeyin.

- Cihazı kapatın ve şarjdan/güç kaynağından çıkarın.
- Şişmiş batarya ve yanık kokusu varsa cihazı açmayın, lehimleme/sökme gibi işlemler yapmayın.
- Cihazı servise götürün;

</details>

<details><summary>M05 · Kasa masaüstü bilgisayar ✓</summary>

Kısa netleştirme: model/marka ve yavaşlamanın ne zaman başladığını söyler misin? Şimdilik güvenli adımlar:
- Bilgisayarı

</details>

<details><summary>M08 · PlayStation 5 konsol ✓</summary>

- Cihazı kapatıp fişten çekin, 10–15 dakika soğumasını bekleyin; havalandırma deliklerini kapatmayın ve doğrudan güneş/sıcak ortamdan uzak tutun.

</details>

<details><summary>T01 · Dizüstü bilgisayar · HP EliteBook 840 ✓</summary>

**Olası nedenler**
- DC giriş soketi / güç devresi arızası – adaptör çıkışı doğru (19.5V) ama cihazın güç girişine ulaşmıyor olabilir.
- Batarya veya batarya bağlantısı – şarj ışığı batarya/güç hattı üzerinden kontrol ediliyorsa batarya veya bağlantı hattı şüpheli.
- Güç düğmesi / güç kontrol devresi – düğme veya anakart güç kontrolü arızası.
- Anakart güç aşaması – adaptör gerilimi anakartta düzgün dağıtılmıyorsa sistem hiç açılmıyor.

**Kontrol adımları**
1. Bataryayı çıkarıp adaptörü tak, güç düğmesine bas – şarj ışığı/LED yine yoksa güç hattı şüpheli.
2. DC giriş soketini görsel kontrol et: oksitlenme, eğik pin, kırık plastik, gevşek lehim – mümkünse soket girişinden 19.5V ölç (ölçüm noktası: soket pinleri, araç: multimetre).
3. Bataryayı tekrar takıp adaptör + batarya ile dene; batarya şarj hattında 19.5V/batarya voltajı kontrol et (ölçüm noktası: batarya konektörü, araç: multimetre).
4. Güç düğmesini test et: düğme mekanizmasını görsel/mekanik kontrol et; mümkünse düğme devresini multimetre ile ölç (ölçüm noktası: düğme hatları, araç: multimetre).
5. Anakart üzerinde güç dağıtım noktalarını kontrol et – pin/şema değerleri için servis kılavuzundan doğrulayın.

**Gerekebilecek parça**
- DC giriş soketi (depoda var) – soket arızası görülürse yüksek ihtimal.
- 65W adaptör – çıkış 19.5V ölçtüğünüz için düşük ihtimal, gerekirse doğrulama için.

**Dikkat**
- Batarya çıkarılırken ESD ve kısa devre riskine dikkat et; anakart üzerindeki hassas bileşenlere dokunmadan önce ESD bilekliği kullan.

</details>

<details><summary>T02 · Dizüstü bilgisayar · Lenovo ThinkPad T480 ✓</summary>

**Olası nedenler**
- **LVDS kablosu/konektörü gevşek veya kırık** – kapağı oynatınca titreme ve yatay çizgiler en çok buna işaret eder; harici monitör sorunsuzsa GPU/görüntü yolu muhtemelen sağlam.
- **Panel ribbon/panel içi hasar** – kablo sağlamsa çizgiler kalıcı olabilir.
- **Konektör teması/oksitlenme** – hinge bölgesinde hareketle temas bozulur.
- **Panel kenar/bağlantı bölgesi mekanik stres** – kapağı oynatınca çizgi değişimi bunu destekler.

**Kontrol adımları**
1. Cihazı kapat, batarya/adaptör bağlantısını ayır; ESD bilekliği kullan.
2. Kapağı açıp hinge/kablo bölgesini görsel kontrol et: kopuk flex, bükülme, oksitlenme, eksik vida/bağlantı var mı?
3. LVDS konektörünü dikkatlice çıkarıp tekrar tak; hinge’i hafifçe oynatıp çizgilerin değişip değişmediğini izle.
4. Kablo/konektör sağlam görünüyorsa paneli test et: çizgiler aynı kalıyorsa panel şüpheli; değişiyorsa kablo/temas şüpheli.
5. LVDS için basit “voltaj var/yok” testi güvenilir değildir; ölçüm gerekiyorsa servis kılavuzundaki test noktalarını kullan.

**Gerekebilecek parça**
- **Ekran kablosu (LVDS)** – ihtimal yüksek; depoda var. Panel depoda yok.

**Dikkat**
- ESD ve batarya/sıvı temasına dikkat; kapağı zorlamadan oynat, konektörü kırmadan çıkar.

</details>

<details><summary>T03 · Dizüstü bilgisayar · HP Pavilion 15 ✓</summary>

**Olası nedenler**
- Anakart/DC giriş soketi üzerindeki çay kalıntısından kısa devre veya korozyon (en yüksek olasılık).
- Batarya/DC giriş bölgesinde nem ve şeker kalıntısı nedeniyle güç devresi arızası.
- Klavye altı/flex bölgesinde sıvı teması (ekran/klavye arızası değil, açılmama nedeni değil ama kontrol edilmeli).
- Adaptör/DC soketi mekanik hasarı (düşük olasılık, ama soket stokta).

**Kontrol adımları**
1. Cihazı kapat, adaptörü ve bataryayı çıkar. Hiçbir şekilde açma/test etme.
2. Batarya ve DC giriş soketini görsel kontrol et; sokette oksitlenme/leke varsa not et.
3. Anakartı ve klavye altı bölgeyi izopropil alkol (%90+) ve yumuşak bez/fırça ile temizle; çay kalıntısını tamamen al.
4. Soket ve bağlantı noktalarını kurut (fan/hava ile, en az birkaç saat; nem kalırsa daha uzun).
5. Temizlik sonrası adaptörü bağla, batarya olmadan sadece adaptörle kısa test yap; voltaj/ışık göstergelerini gözlemle.
6. Açılmazsa DC giriş soketini ve adaptörü kontrol et; adaptör 65W ise çıkış voltajını ölç (adaptörün etiketindeki voltajı doğrula, servis kılavuzundan doğrulayın).

**Gerekebilecek parça**
- DC giriş soketi (stokta var; oksitlenme/hasar görülürse).
- 65W adaptör (adaptör arızalıysa; çıkış voltajı doğrulanmadan değiştirme).

**Dikkat**
- Sıvı teması sonrası güç vermeden önce tamamen kuruduğundan emin ol; ESD ve batarya temasına dikkat et, anakartı nemliyken açma.

</details>

<details><summary>T04 · Oyun konsolu · PlayStation 5 ✓</summary>

**Olası nedenler**
- Toz/kir birikimi ve hava akışını kısıtlama — fan dönüyor ama ısıyı dışarı atamıyor; en sık ve en ucuz kontrol.
- Termal macun/ısı iletim yüzeyi bozulması — eski/kuru macun veya yüzey kirliliği ısı transferini düşürür.
- Fan yatağı/yatak sesi veya fanın tam verimli dönmemesi — sesli fan, çoğu zaman toz veya yatak sorunudur; hız/akış düşebilir.
- Ortam sıcaklığı/yerleşim ve yük profili — kapalı dolap, sıcak ortam veya sürekli yüksek yük ısıyı biriktirir.

**Kontrol adımları**
1. Cihazı kapat, fişi çek; havalandırma deliklerini ve çevresini gözle kontrol et. Beklenen: açık, tozsuz, hava akışı serbest. Araç: el feneri/göz.
2. Dış yüzey ve ızgaraları basınçlı hava/yumuşak fırça ile temizle; iç parçaya dokunma. Beklenen: toz/tüy kalmaması. Araç: basınçlı hava, ESD bilekliği.
3. Kısa kontrollü yük altında dışarıdan ısıyı ölç; yüzeye dokunma. Beklenen: havalandırma çıkışında aşırı/anormal sıcaklık artışı. Araç: IR termometre/termal kamera.
4. Fan sesini ve dönme hissini temizlik öncesi/sonrası karşılaştır. Beklenen: ses azalması ve akış artışı. Araç: kulak/göz; gerekirse servis kılavuzundaki fan kontrolü.
5. Hâlâ ısınıyorsa servis kılavuzuna göre aç; ısı emici/macun yüzeyini kontrol et. Beklenen: macun homojen, yüzey temiz

</details>

### `qwen4:35b-a3b-q4_K_M`

| Kod | Vaka | Beklenen tür | Verilen türler | Uzmanlık |
|---|---|---|---|---|
| V01 | Dizüstü bilgisayar · Lenovo ThinkPad T480 | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| V02 | Dizüstü bilgisayar · HP Pavilion 15 | sivi | ✓sivi, ✓sivi, ✓sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V03 | Dizüstü bilgisayar · Asus VivoBook 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V04 | Telefon · Samsung Galaxy A54 | baglanti/fiziksel/guc | ✓guc, ✓guc, ✓guc | ✓Telefon, ✓Telefon, ✓Telefon |
| V05 | Dizüstü bilgisayar · Dell G15 | isinma | ✓isinma, ✓isinma, ✓isinma | ✓Anakart, ✓Anakart, ✓Anakart |
| V06 | Dizüstü bilgisayar · Apple MacBook Air M1 | tus | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V07 | Telefon · iPhone 13 | fiziksel/ses_kamera | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Telefon, ✓Telefon, ✓Telefon |
| V08 | Dizüstü bilgisayar · Acer Aspire 5 | baglanti | ✓baglanti, ✓baglanti, ✓baglanti | ✓Anakart, ✓Anakart, ✓Anakart |
| V09 | Yazıcı · Canon PIXMA G3410 | diger/fiziksel | ✓diger, ✓diger, ✓diger | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V10 | Dizüstü bilgisayar · Lenovo IdeaPad 3 | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V11 | Tablet · Samsung Galaxy Tab S6 | ses_kamera | ✓ses_kamera, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V12 | Masaüstü bilgisayar · Kasa (Intel i5) | isinma/yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V13 | Telefon · Xiaomi Redmi Note 12 | ekran/fiziksel/tus | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Telefon, ✓Telefon, ✓Telefon |
| V14 | Dizüstü bilgisayar · HP EliteBook 840 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V15 | Masaüstü bilgisayar · Kasa (Ryzen 5) | diger/ekran/guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V16 | Telefon · Samsung Galaxy S21 | sivi | ✓sivi, ✓sivi, ✓sivi | ✓Telefon, ✓Telefon, ✓Telefon |
| V17 | Dizüstü bilgisayar · MSI Katana 15 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V18 | Telefon · iPhone 11 | ses_kamera | ✓ses_kamera, ✓ses_kamera, ✓ses_kamera | ✓Telefon, ✓Telefon, ✓Telefon |
| V19 | Dizüstü bilgisayar · Lenovo Legion 5 | fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | ✓Anakart, ✓Anakart, ✓Anakart |
| V20 | Tablet · iPad 9. nesil | guc | ✓guc, ✓guc, ✓guc | ✓Telefon, ✓Telefon, ✓Telefon |
| V21 | Dizüstü bilgisayar · Asus TUF Gaming F15 | sivi/tus | ✓sivi, ✓sivi, ✓sivi | ✓Anakart, ✓Anakart, ✓Anakart |
| V22 | Yazıcı · HP LaserJet Pro M15a | baglanti/yazilim | ✓baglanti, ✓baglanti, ✓baglanti | ✓Yazıcı, ✓Yazıcı, ✓Yazıcı |
| V23 | Telefon · Huawei P30 | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Telefon, ✓Telefon, ✓Telefon |
| V24 | Masaüstü bilgisayar · HP All-in-One 24 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V25 | Dizüstü bilgisayar · Dell Inspiron 15 3520 | tus/yazilim | ✓tus, ✓tus, ✓tus | ✓Anakart, ✓Anakart, ✓Anakart |
| V26 | Telefon · Oppo A78 | yazilim | ✓yazilim, ✓yazilim, ✓yazilim | ✓Yazılım, ✓Yazılım, ✓Yazılım |
| V27 | Dizüstü bilgisayar · Apple MacBook Pro 2019 | guc | ✓guc, ✓guc, ✓guc | ✓Anakart, ✓Anakart, ✓Anakart |
| V28 | Masaüstü bilgisayar · Kasa (Intel i7) | baglanti | ✓baglanti, ✓baglanti, ✓baglanti | ✓Anakart, ✓Anakart, ✓Anakart |
| V29 | Oyun konsolu · PlayStation 5 | isinma | ✓isinma, ✓isinma, ✓isinma | ✗Hiçbiri, ✗Hiçbiri, ✗Hiçbiri |
| V30 | Televizyon · Samsung 55" LED TV | ekran | ✓ekran, ✓ekran, ✓ekran | ✓Ekran, ✓Ekran, ✓Ekran |
| F:ekran_1.jpg | ekran_1.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:ekran_2.jpg | ekran_2.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:ekran_3.jpg | ekran_3.jpg | ekran/fiziksel | ✓ekran, ✓ekran, ✓ekran | – |
| F:kirik_1.jpg | kirik_1.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:kirik_2.jpg | kirik_2.jpg | ekran/fiziksel | ✓fiziksel, ✓fiziksel, ✓fiziksel | – |
| F:sisme_1.jpg | sisme_1.jpg | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | – |
| F:sisme_2.jpg | sisme_2.jpg | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | – |
| F:sivi_1.jpg | sivi_1.jpg | sivi | ✓sivi, ✓sivi, ✓sivi | – |
| F:tus_1.jpg | tus_1.jpg | fiziksel/tus | ✓tus, ✓tus, ✓tus | – |
| F:tus_2.jpg | tus_2.jpg | fiziksel/tus | ✓tus, ✓tus, ✓tus | – |
| F:yanik_1.jpg | yanik_1.jpg | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | – |
| F:yanik_2.jpg | yanik_2.jpg | fiziksel/guc/isinma | ✓guc, ✓guc, ✓guc | – |

<details><summary>M01 · Lenovo ThinkPad T480 dizüstü ✗</summary>

## Olası Neden ve Çözüm Önerileri

Durumunuz, kapağa bağlı **ekran kablosu (LVDS/eDP flex cable)** sorununa işaret ediyor. Bu, ThinkPad T480'te bilinen bir durumdur.

### Evde deneyebileceğiniz basit kontroller:

1. **Ekrana bağlı kablo kontrolü:** Cihazı kapatın, ekranı yavaşça ileri-geri hareket ettirirken çizgilerin değişip değişmediğini gözlemleyin. Çizgiler belirgin şekilde değişiyorsa, kablo bağlantısında gevşeklik olabilir.

2. **Dış monitör testi:** HDMI veya USB-C üzerinden harici bir monitöre bağlayın.
   - Dış ekranda çizgi **yoksa** → sorun büyük ihtimalle ekran kablosu veya panelde.
   - Dış ekranda da çizgi **varsa** → anakart/GPU tarafında sorun olabilir.

3. **BIOS ekranında kontrol:** Cihazı açarken BIOS'a girin (F1). Çizgiler BIOS ekranında da görünüyor mu diye bakın. Görünüyorsa donanımsal sorunu doğrular.

### Ne yapmalısınız?

> **Kapağı oynatınca titreme**, neredeyse kesin olarak **ekran fleks kablos

</details>

<details><summary>M02 · HP Pavilion 15 dizüstü ✓</summary>

⚠️ **Cihazı hemen kapatın ve şarj kablosunu çekin.**

- Sıvı teması ciddi hasara yol açabilir; cihazı fişe takmayın, açmaya çalışmayın.
- Cihazı ters çevirip açık konumda kurutmaya çalışmayın; içe doğru sıvı yayılabilir.
- En kısa sürede cihazı FIXLAB'a getirmenizi öneriyorum — profesyonel temizlik ve kontrol gerekiyor.

**Kayıt oluşturmak ister misiniz?** Size en yakın servisi yönlendirebilirim.

</details>

<details><summary>M03 · Samsung Galaxy A54 telefon ✓</summary>

Merhaba! Bu sorun için birkaç basit adım deneyebilirsiniz:

1. **Şarj soketini kontrol edin:** Telefonunuzun şarj girişinde toz, tüy veya kalıntı birikmiş olabilir. Eşya iğnesi veya kürdan ucuyla nazikçe bakıp var mı kontrol edin. Varsa kuru ve yumuşak bir fırçayla temizleyebilirsiniz.

2. **Kablo ve adaptörü değiştirerek test edin:** Farklı bir şarj kablosu ve adaptör deneyin. Sorun kablodan mı yoksa telefonun soketinden mi kaynaklandığını böylece anlayabilirsiniz.

3. **Kabloyu taktığınızda oynatmayı deneyin:** Kabloyu taktıktan sonra hafifçe oynatıp şarj oluyor mu kontrol edin. Eğer sadece belirli bir pozisyonda şarj oluyorsa, sokette mekanik aşınma olabilir.

Eğer farklı kablo ve adaptörlerle de şarj sorunu devam ediyorsa, şarj soketi (USB-C port) aşınmış olabilir. Bu durumda cihazı servise getirmeniz gerekecektir. **Soket değişimi kolay ve hızlı bir işlemdir**, endişe edilecek bir durum değildir.

Sorun devam ederse randevu oluşturmak için buradayım. 📱

</details>

<details><summary>M04 · Lenovo IdeaPad 3 dizüstü ✓</summary>

⚠️ **Hemen cihazı kapatın ve şarj kablosunu çekin.**

Bu ciddi bir güvenlik riskidir:

1. **Şişmiş batarya patlayabilir veya tutuşabilir** — cihazı kapatın, şarjdan çıkarın ve fişe takmayın.
2. **Yanık kokusu + şişmiş batarya birlikte** kısa devre veya termal kaçış (thermal runaway) belirtisidir.
3. **Cihazı fişten çıkarıp kuru, yanıcı olmayan bir yüzeye koyun** ve en kısa sürede FIXLAB'a getirmenizi rica ediyoruz.

Lütfen cihazı kendiniz açmaya veya bataryayı çıkarmaya **çalışmayın**. Servise getirmeniz güvenliğiniz açısından şarttır.

</details>

<details><summary>M05 · Kasa masaüstü bilgisayar ✓</summary>

Bilgisayarınızda muhtemelen bir reklam yazılımı (adware) bulaşmış. Aşağıdaki adımları deneyebilirsiniz:

1. **Reklam yazılımını tarayın:** Malwarebytes (ücretsiz sürüm) veya ADWCleaner gibi güvenilir bir program indirip tam tarama yapın. Bu tür yazılımlar reklam virüslerini tespit edip temizler.

2. **Tarayıcı uzantılarını kontrol edin:** Tarayıcınızın (Chrome, Edge vb.) uzantılar/settings bölümüne girip tanımadığınız eklentileri kaldırın.

3. **Görev Yöneticisi'ni açın:** Ctrl + Shift + Esc tuşlarıyla açın ve işlemci/disk kullanımını yüksek oranda tüketen tanımadığınız bir program var mı kontrol edin; varsa sonlandırıp kaldırmayı deneyin.

Bu adımlar sorunu büyük ölçüde çözebilir. Eğer yavaşlık devam ederse, hangi modeli/yaşında bir kasa olduğunu belirtirseniz başka önerilerde bulunabilirim.

</details>

<details><summary>M06 · iPhone 11 telefon ✓</summary>

Bu sorun sık karşılaşılan bir durumdur. Şunları deneyebilirsiniz:

1. **Alt mikrofonu kontrol edin:** Telefonun alt kısmındaki (şarj soketinin yanındaki) mikrofon deliğini bir iğne ya da kulak tıkacı ile tıkamış olabilirsiniz. Kılıfınız varsa çıkarıp tekrar deneyin.

2. **Yeniden başlatın:** Telefonu kapatıp açmak pek çok ses sorununu çözer.

3. **Ses ayarını kontrol edin:** Aramada hoparlör moduna geçmeyi veya kulaklık bağlantısı kalmış olup olmadığını kontrol edin.

Eğer bu adımlara rağmen sorun devam ediyorsa, üst mikrofon (ön kamera yakınındaki) da sorunlu olabilir. Bu durumda cihazı servise getirmeniz gerekebilir.

**Sorun her arama mıda yoksa belirli bir uygulamada mı (WhatsApp, telefon vb.) yaşanıyor?**

</details>

<details><summary>M07 · Dell Inspiron dizüstü ✓</summary>

Merhaba! Bu sorun için önce şunları deneyebilirsiniz:

1. **Uçak modunu kapatıp açın** – Görev Yöneticisi'ni değil, sağ alt köşedeki ağ simgesine tıklayıp uçak modunu açıp 10 saniye sonra kapatın.
2. **Wi-Fi'yi kapatıp açın** ve modem/rowterinizi fişten çekip 30 saniye bekleyerek yeniden başlatın.
3. **Windows Ağ Sıfırlama** – Ayarlar → Ağ ve İnternet → Gelişmiş ağ ayarları → "Ağ sıfırlama" seçeneğini kullanın (cihaz yeniden başlatılacaktır).

Bu adımlar sorunu çözebilir. Hâlâ düzelmiyorsa, Wi-Fi adaptörünüzün daha önce bir sıvı teması gördü mü veya cihazda ani bir düşme/darbe oldu mu? Bu bilgi sorunu daraltmamıza yardımcı olur.

</details>

<details><summary>M08 · PlayStation 5 konsol ✓</summary>

Bu konuda size yardımcı olabilirim. Öncelikle birkaç basit adım deneyebilirsiniz:

1. **Havalandırmayı kontrol edin:** Konsolu dik konumda ve etrafında en az 10 cm boşluk bırakarak kullanın. Tozlu, dar veya güneş gören bir yerde duruyorsa daha serin bir yere taşımayı deneyin.

2. **Temizlik yapın:** Konsolun çevresinde toz birikmişse, hava giriş/çıkış deliklerini temizleyin. Ventilleri kapatan eşya olmamasına dikkat edin.

3. **Yazılım güncellemesini kontrol edin:** Ayarlar → Sistem → Sistem Yazılımı bölümünden güncel sürüme sahip olduğunuzdan emin olun.

Bu adımlara rağmen sorun devam ediyorsa, iç fan tıkanmış ya da termal macun zamanla özelliğini yitirmiş olabilir. Bu durumda cihazu servise getirmenizi öneririm — **cihazı kendiniz açmanızı kesinlikle tavsiye etmiyorum.**

Cihazı ne kadar süredir kullanıyorsunuz ve daha önce servis bakımı yapıldı mı?

</details>

<details><summary>T01 · Dizüstü bilgisayar · HP EliteBook 840 ✓</summary>

**Olası nedenler**

1. **DC giriş soketi arızalı** – Adaptör çıkışında 19.5V var ama cihazda şarj ışığı yanmıyorsa, güç soketinden anakarta hiç ulaşmıyor olabilir.
2. **DC soket kablosu/connector anakart tarafında kopuk veya oksitlenmiş** – Soket ile anakart arasındaki güç kablosu konnektörü gevşek veya koroze olmuş olabilir.
3. **Anakart güç devresi arızası** – Soketten güç gelse bile şarj IC'si veya güç yönetimi çipi bozulmuş olabilir.
4. **Adaptör ID pini arızalı** – HP adaptörlerinde orta pinde ID sinyali vardır; tanınmayan adaptörde cihaz güç almaz (nadiren ama mümkün).

**Kontrol adımları**

1. **DC soket çıkışını ölç** – Soketi anakarttan ayır, adaptör takılıyken soketin merkez pininde 19.5V olduğunu multimetreyle doğrula. Gelmıyorsa soket kablosu kopuk → soket değişimi gerekir.
2. **Soket pinlerini fiziksel incele** – Merkez pin eğilmiş, kırık veya oksitlenmiş mi? Soketi çıkarıp gözle kontrol et.
3. **Anakart güç konnektörünü kontrol et** – Soket anakarta bağlanırken kullanılan konnektör gevşek mi, pinlerde yeşillenme var mı?
4. **ID sinyali kontrolü** – Adaptör orta pin ile dış iletken arasında HP'ye özgü direnç değerini ölç (servis kılavuzundan doğrulayın). Değer yoksa adaptör ID direnci eksik demektir.
5. **Adaptör ile doğrudan test** – Depodaki 65W adaptörle değiştir, aynı sonuç alınıyorsa adaptörü eleriz.

**Gerekebilecek parça**

- **DC giriş soketi** – En yüksek ihtimal. Soket çıkışında voltaj yoksa veya fiziksel hasar varsa ilk değişecek parça bu.

**Dikkat**

- Anakart sökmeye geçmeden batarya ve adaptörü tamamen ayır; kalıcı güç hattında kısa devre riskine karşı ESD bilek bandı tak.

</details>

<details><summary>T02 · Dizüstü bilgisayar · Lenovo ThinkPad T480 ✓</summary>

## Tanı Mantığı

Harici monitörde görüntü temiz → **GPU ve anakart görüntü çıkışı sağlam**. Sorun daralan alanda: panel, LVDS/eDP kablosu veya panel konektörü.

---

### **Olası nedenler**

1. **eDP kablosu (ekran menteşesi geçişinde)** — Kapağı oynatınca titreme %90 bu kablonun sıkışma/kopmasından. T480'de kablo menteşe kanalı içinden geçer, zamanla ezilir.
2. **Panel konektör teması** — Konektör oturtmamış veya oksitlenmiş olabilir; titreme ile bağlantı kesintisi örtüşür.
3. **Panel arızası** — Düşük olasılık ama ekranda kalıcı yatay çizgi varsa panel driver IC'si bozulmuş olabilir.

---

### **Kontrol adımları**

| # | Adım | Beklenen / Sonuç |
|---|------|-------------------|
| 1 | **eDP kablosunu iki uçtan sök-tak** (anakart + panel tarafı). Konektör kilit mandalını kaldırıp kabloyu çek, gözle incele: katlama izi, ezik, oksit var mı? | Hasar görürsen neden bellidir. |
| 2 | **Stoktaki LVDS ekran kablosunu tak**, kapağı yavaşça 0°→90°→180° çevir. Çizgiler titriyor mu, sabit mi? | **Titreme kaybolur** → eski kablo kopuk, yeni kabloyla çözülür. **Titreme devam eder** → kablo değil, panele bak. |
| 3 | Sorun devam ederse: **Lenovo Vantage veya BIOS'ta ekran testi** yap (F10 → Diagnostics). Alternatif olarak panele doğrudan başka bir T480 paneli bağla. | Farklı panelde de çizgi varsa → anakart tarafındaki konektör/pin sorunu (nadir). |

---

### **Gerekebilecek parça**

- **Ekran kablosu (LVDS/eDP)** — depoda mevcut. Önce bunu takarak test et; büyük ihtimalle çözüm burada.

---

### **Dikkat**

> eDP konektörü kırılgan; mandalı zorlayarak kaldırmak pad izlerini kaldırır. Kabloyu sökerken mandayı düz kaldır, çekme açısını dar tut.

</details>

<details><summary>T03 · Dizüstü bilgisayar · HP Pavilion 15 ✓</summary>

# Çay Teması – HP Pavilion 15 Arıza Tespit Planı

## Olası nedenler

1. **Kısa devre / bozuk bileşenler** – Çay iletken sıvı; arızalanmış veya kısa devreye giren VRM, PWM, süper I/O gibi bileşenler olabilir.
2. **Klavye matris kısa devresi** – Çay klavye altından geçmiş; klavye kısa devre yaparak açılışı engelliyor olabilir.
3. **3V/5V rail kısa devresi** – EC (Embedded Controller) veya I/O çipi kısa devre yapmış olabilir; koruma devreye girip güç açılmıyor olabilir.
4. **Konnektör/pin oksitlenmesi** – Anakart üzerindeki ribbon/FPC konnektörlerinde oksitlenme veya korozyon.

---

## Kontrol adımları

### 1. Temizlik (her şeyden önce)
- Anakartı tamamen sök.
- **IPA (izopropil alkol %99+) + yumuşak fırça** ile tüm lekelenen bölgeleri fırçala.
- Özellikle **U/VRM bölgesi, EC çipi, klavye konnektörü, güç yönetimi IC'si** çevresini detaylı temizle.
- Temizlik sonrası **24 saat kuruma** bekle (veya izopropanol banyosu ile hızlandır).

### 2. Görsel muayene
- **C8 (kapak) altı**, lehim tarafı: kararma, kabarma, kopuk pad var mı?
- **Ekran kartı / yonga seti etrafı**: SMD kondansatörlerde şişme/çatlak var mı?
- **Konnektör pinleri**: Yeşil/beyaz oksitlenme var mı?

### 3. Direnç ölçümü (multimetre ile)
- Anakart sökük, batarya ve adaptör çıkarıkken:
  - **3V rail** (genel 3V bobin veya endüktans üzerinden) → beklenen: birkaç ohm arası; **0-1 Ω ise kısa devre var**.
  - **5V rail** → aynı şekilde kontrol et.
  - **VCORE rail** (CPU çekirdek voltajı) → kısa devre kontrolü.
  - **Klavye konnektör pinleri** → kısa devre var mı?

### 4. Güç açma denemesi
- Temizlik sonrası **sadece adaptör ile** (batarya hariç) güç düğmesine bas.
- **Akor akım ölçer** varsa akım çekişini izle:
  - **0 A** → Hiç güç gelmiyor; güç giriş/devre sorunu.
  - **Anlık yüksek akım (>1A) ve düşüş** → Kısa devre, koruma tetikleniyor.
  - **Normal akım çekimi ama görüntü yok** → Ekran/BIOS sorunu olabilir.

### 5. Adaptör ve DC soket kontrolü
- Depodaki **65W adaptör** ile dene (adaptör de temas etmiş olabilir).
- DC giriş soketini gözle incele; oksitlenme veya deformasyon varsa **depo DC soketi** ile değiştir.

---

## Gerekebilecek parça

| Parça | Ne zaman |
|---|---|
| **65W adaptör** | Adaptör de çay temasına maruz kalmışsa veya kısa devre koruması tetikleniyorsa |
| **DC giriş soketi** | Sokette oksitlenme/korozyon tespit edilirse |
| **Batarya (genel)** | Batarya temas etmişse; şişmiş batarya kısa devre yapıyorsa |

---

## ⚠️ Dikkat

> **Batarya bağlantısını keserek çalış.** Çay temaslı batarya kısa devre yapı

</details>

<details><summary>T04 · Oyun konsolu · PlayStation 5 ✓</summary>

# PS5 Aşırı Isınma – Adım Adım Arıza Tespit

## Olası nedenler

1. **Termal macun kurumuş / bozulmuş** – Cihaz yaştan kaynaklı; en yaygın neden budur.
2. **Fan yatak aşınması / toz birikimi** – Ses yüksekliği mekanik aşınmayı işaret eder.
3. **Hava giriş/çıkış tıkanıklığı** – Müşteri cihazı dar bir alana koymuş olabilir.
4. **Soğutucu bloğun (APU heatsink) kötü teması** – Montaj sonrası macun yeniden dağılmamış veya vidalar eşit sıkılmamış olabilir.

---

## Kontrol adımları

### 1. Görsel & Mekanik Muayene
- Kapağı sök, fan pervanesini elle çevir: **akıcı mı, yoksa sürtme/takılma var mı?**
- Fan kanatlarında toz/hayvan kılları var mı?
- Hava giriş ızgaralarında engelleme var mı?

### 2. Fan Sesinin Kaynağını İzole Et
- **Ses fan yatağından mı, yoksa fan devrinden mi?** Kulağa yaklaştır; metalik vınlama = yatak, homurtu = toz/aerodinamik.
- Cihazı aç, fan RPM'ini sistem yazılımından kontrol et (Ayarlar → Sistem → Yazılım Bilgisi veya gizli servis menüsünden).

### 3. Termal Macun Durumu
- APU soğutucusunu sök, eski macunu kontrol et:
  - **Kuru, çatlamış, krumbled** → Değişim şart.
  - **Hâlâ yağlı/pastalı** → Muhtemelen macun sorun değil; başka faktör ara.

### 4. Sıcaklık Testi (Yüklü)
- Cihazı dikey stantına koy, 30 dk ağır bir oyun çalıştır.
- **Sistem yazılım sıcaklık okuması** veya harici termal kamera ile APU yüzey sıcaklığını ölç.
- Normalde yük altında APU die sıcaklığı **65–75 °C** civarında olmalı; **85 °C+** anında termal koruma devreye girer → cihaz kapanır.

### 5. Fan Yatak Testi
- Fanı sök, pervaneyi iki parmağınla hızlıca çevir ve bırak:
  - **Uzun süre serbest dönüyorsa** → yatak iyi.
  - **Anında duruyorsa veya pürüz hissediyorsan** → yatak aşınmış, fan değişimi gerekir.

---

## Muhtemel müdahale sırası

| Öncelik | İşlem | Depoda var mı? |
|---------|-------|----------------|
| 1 | Temizlik (toz, tüy) → kompresör hava + yumuşak fırça | Evet (sarf malzemesi) |
| 2 | Termal macun yenileme | ✅ **Termal macun** stokta |
| 3 | Fan yatak değişimi (fan komple) | ❌ Stokta yok → sipariş gerekir |

---

## Dikkat

> ⚠️ PS5 APU'sunda **liquid metal** termal iletken kullanılır. Stoktaki standart termal macun, liquid metal'in yerine **geçici çözüm** olarak işe yarayabilir ama uzun ömür için orijinal liquid metal veya Sony onaylı iletken tercih edilmelidir. Söküm sırasında liquid metal'in çevre devrelere sıçramaması için çevreyi bariyerle koru.

---

**Özet yol haritası:** Temizlik yap → termal macun durumunu kontrol et → fanı mekanik olarak test et → yüklü sıcaklık testiyle doğrula. Büyük ihtimalle macun yenileme

</details>

