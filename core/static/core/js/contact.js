/* FIXLAB · «Bize ulaşın»: mesaj alanında karakter sayacı + çift gönderime karşı düğme kilidi */
(function () {
  var btn = document.querySelector('.ct-submit');
  if (btn && btn.form) {
    btn.form.addEventListener('submit', function () { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); });
    window.addEventListener('pageshow', function () { btn.disabled = false; btn.removeAttribute('aria-busy'); });
  }

  document.querySelectorAll(".ct-count[data-for]").forEach(function (sayac) {
    var alan = document.getElementById(sayac.getAttribute("data-for"));
    if (!alan) return;
    var sinir = parseInt(alan.getAttribute("maxlength"), 10) || 0;
    function guncelle() {
      var n = alan.value.length;
      sayac.textContent = sinir ? n + " / " + sinir : String(n);
      sayac.classList.toggle("is-near", sinir && n > sinir * 0.9);
    }
    alan.addEventListener("input", guncelle);
    guncelle();
  });
})();
