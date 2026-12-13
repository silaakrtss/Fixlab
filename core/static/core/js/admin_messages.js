/* FIXLAB · Admin › Mesajlar › cevap formu: hazır cevap seçilince metin kutusunu doldurur; otomatik alan düğmeleri
   (ad, tarih, bağlantılar…) değeri imlecin olduğu yere ekler. Metinler sunucuda gönderenin dilinde hazırlanır. */
(function () {
  var select = document.getElementById('am-template'), text = document.getElementById('am-text'),
      data = document.getElementById('am-templates');
  if (!select || !text || !data) return;
  var sablonlar = {};
  JSON.parse(data.textContent).forEach(function (s) { sablonlar[s.anahtar] = s.metin; });
  var son = text.value;  // admin metne dokunmadıysa şablon değişince sormadan değiştir

  select.addEventListener('change', function () {
    var yeni = sablonlar[select.value];
    if (yeni === undefined) return;
    if (text.value.trim() && text.value !== son && !window.confirm(select.dataset.confirm || text.dataset.confirm)) {
      return;
    }
    text.value = yeni; son = yeni; text.focus();
  });

  // Çift tıklamada ikinci e-posta gitmesin: gönderirken düğme kilitlenir (sunucu da aynı metni tekrar göndermez)
  var form = document.getElementById('am-reply-form');
  if (form) {
    form.addEventListener('submit', function () {
      var btn = form.querySelector('button[type="submit"]');
      if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); }
    });
    window.addEventListener('pageshow', function () {   // geri tuşuyla dönülürse düğme yeniden açılsın
      var btn = form.querySelector('button[type="submit"]');
      if (btn) { btn.disabled = false; btn.removeAttribute('aria-busy'); }
    });
  }

  document.querySelectorAll('.am-chip').forEach(function (chip) {
    chip.addEventListener('click', function () {
      var v = chip.dataset.value || '', bas = text.selectionStart, bit = text.selectionEnd;
      if (typeof bas !== 'number') { text.value += v; return; }
      text.value = text.value.slice(0, bas) + v + text.value.slice(bit);
      text.focus(); text.selectionStart = text.selectionEnd = bas + v.length;
    });
  });
})();
