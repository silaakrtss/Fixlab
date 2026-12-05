/* FIXLAB · Açık / koyu tema düğmesi (admin ve teknisyen panelleri).
   Seçim tarayıcıda "fx-theme" anahtarıyla saklanır; müşteri paneliyle ortaktır. */
(function () {
  'use strict';
  var html = document.documentElement;
  var buttons = [].slice.call(document.querySelectorAll('[data-theme-toggle]'));
  if (!buttons.length) return;
  var FX_T = window.FX_T || function (k) { return k; };  // metinler dil dosyasından ({% dil_js %})

  function isDark() { return html.getAttribute('data-theme') === 'dark'; }

  function paint() {
    var dark = isDark();
    buttons.forEach(function (btn) {
      btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
      btn.setAttribute('aria-label', FX_T(dark ? 'tema_aciga_gec' : 'tema_koyuya_gec'));
      var label = btn.querySelector('.tt-label');
      if (label) label.textContent = FX_T(dark ? 'tema_acik' : 'tema_koyu');
    });
  }

  buttons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var dark = isDark();
      if (dark) html.removeAttribute('data-theme'); else html.setAttribute('data-theme', 'dark');
      try { localStorage.setItem('fx-theme', dark ? 'light' : 'dark'); } catch (e) {}
      paint();
    });
  });
  paint();
})();
