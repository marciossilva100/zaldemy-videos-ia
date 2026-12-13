// Reduz o tamanho da fonte de cada elemento com [data-fit] até o texto caber
// na caixa do elemento.
//   data-fit        -> confere largura e altura
//   data-fit="w"    -> confere só a largura (linhas únicas com emoji)
//   data-fit-min    -> menor tamanho aceitável, em px
// Quando termina, define window.__fitDone = true (o render.py espera por isso).
(function () {
  function estoura(el) {
    if (el.scrollWidth > el.clientWidth + 1) return true;
    if (el.dataset.fit !== 'w' && el.scrollHeight > el.clientHeight + 1) return true;
    return false;
  }
  function ajustar() {
    document.querySelectorAll('[data-fit]').forEach(function (el) {
      const minimo = parseFloat(el.dataset.fitMin || '20');
      let tamanho = parseFloat(getComputedStyle(el).fontSize);
      let guarda = 300;
      while (estoura(el) && tamanho > minimo && guarda-- > 0) {
        tamanho -= 1;
        el.style.fontSize = tamanho + 'px';
      }
      if (estoura(el)) el.dataset.fitEstourou = '1';
    });
    window.__fitDone = true;
  }
  const familia = '"Plus Jakarta Sans"';
  const amostra = 'AÁaá“”?¡¿ñçãõ';
  Promise.all(['600', '700', '800'].map(function (p) {
    return document.fonts.load(p + ' 40px ' + familia, amostra);
  }))
    .then(function () { return document.fonts.ready; })
    .catch(function () {})
    .then(function () { requestAnimationFrame(function () { requestAnimationFrame(ajustar); }); });
})();
