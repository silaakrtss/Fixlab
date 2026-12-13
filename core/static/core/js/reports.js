/* FIXLAB · Raporlar: grafik ipucu (üzerine gelince ve klavye odağında aynı bilgi).
   Metinler data-tip-* özniteliklerinden textContent ile yazılır (HTML olarak yorumlanmaz). */
(function () {
  var tip = document.getElementById('rp-tip');
  if (!tip) return;
  var vEl = tip.querySelector('.rp-tip-value'), tEl = tip.querySelector('.rp-tip-title'), sEl = tip.querySelector('.rp-tip-sub');
  var marks = document.querySelectorAll('.rp-col');

  function show(el) {
    vEl.textContent = el.getAttribute('data-tip-value') || '';
    tEl.textContent = el.getAttribute('data-tip-title') || '';
    sEl.textContent = el.getAttribute('data-tip-sub') || '';
    tip.hidden = false;
    var r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    var bar = el.querySelector('.rp-bar') || el;
    var b = bar.getBoundingClientRect();
    var left = r.left + r.width / 2 - w / 2;
    left = Math.max(8, Math.min(left, document.documentElement.clientWidth - w - 8));
    var top = (b.height > 0 ? b.top : r.top) - h - 8;
    if (top < 8) top = r.bottom + 8;
    tip.style.left = left + 'px';   // position:fixed — ekran koordinatı
    tip.style.top = top + 'px';
  }
  function hide() { tip.hidden = true; }

  marks.forEach(function (el) {
    el.addEventListener('pointerenter', function () { show(el); });
    el.addEventListener('pointerleave', hide);
    el.addEventListener('focus', function () { show(el); });
    el.addEventListener('blur', hide);
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') hide(); });
  window.addEventListener('scroll', hide, { passive: true });

  // Excel menüsü: dışarı tıklanınca / Esc ile kapanır
  var exp = document.querySelector('.rp-export');
  if (exp) {
    document.addEventListener('click', function (e) { if (!exp.contains(e.target)) exp.open = false; });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') exp.open = false; });
  }
})();
