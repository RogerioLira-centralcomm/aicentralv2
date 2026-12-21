/* Motor das apresentações interativas Centralcomm.
 * Rolagem vertical. Trechos [data-horizontal] ficam presos e o conteúdo anda para a esquerda enquanto a página desce
 * (desktop, tablet e celular); numa linha do tempo os marcos acendem ao passar. Teclado: ↓ ↑ espaço PageDown/Up
 * andam de parada em parada (cada cartão de um trecho lateral é uma parada), ← → também, Home/End, 1–9 vão à tela.
 * Revela títulos palavra por palavra, conta números, monta a matriz de pontos e informa os marcos de leitura
 * (data-marco) à Super Tag com CaduSuperTag.progress(). Regras: .claude/skills/apresentacao-interativa/SKILL.md
 */
(function () {
  'use strict';
  var doc = document.documentElement;
  var reduz = window.matchMedia('(prefers-reduced-motion: reduce)');
  var telas = Array.prototype.slice.call(document.querySelectorAll('.tela'));
  var horizontais = Array.prototype.slice.call(document.querySelectorAll('[data-horizontal]'));
  var topo = document.querySelector('.topo');
  var barra = document.querySelector('.progresso');
  var indice = document.querySelector('.indice');

  // Teclas seguidas durante a rolagem suave continuam do último destino, não do meio do caminho.
  var ultimoDestino = null, ultimoTempo = 0;
  function ir(top) {
    top = Math.max(0, Math.min(top, doc.scrollHeight - window.innerHeight));
    ultimoDestino = top; ultimoTempo = Date.now();
    window.scrollTo({top: top, behavior: reduz.matches ? 'auto' : 'smooth'});
  }
  function posicaoAtual() {
    return ultimoDestino !== null && Date.now() - ultimoTempo < 900 ? ultimoDestino : window.scrollY;
  }
  function topoDe(el) { return window.scrollY + el.getBoundingClientRect().top; }

  // ---------- títulos palavra por palavra ----------
  function partir(no, contador) {
    Array.prototype.slice.call(no.childNodes).forEach(function (filho) {
      if (filho.nodeType === 3) {
        var frag = document.createDocumentFragment();
        filho.textContent.split(/(\s+)/).forEach(function (pedaco) {
          if (!pedaco) return;
          if (/^\s+$/.test(pedaco)) { frag.appendChild(document.createTextNode(pedaco)); return; }
          var span = document.createElement('span');
          span.className = 'pal';
          span.style.setProperty('--i', contador.n++);
          span.textContent = pedaco;
          frag.appendChild(span);
        });
        no.replaceChild(frag, filho);
      } else if (filho.nodeType === 1 && filho.tagName !== 'BR' && filho.tagName !== 'svg') {
        partir(filho, contador);
      }
    });
  }
  document.querySelectorAll('[data-palavras]').forEach(function (el) {
    var rotulo = el.textContent.replace(/\s+/g, ' ').trim();
    partir(el, {n: 0});
    el.setAttribute('data-partido', '');
    el.setAttribute('aria-label', rotulo);
    el.querySelectorAll('.pal').forEach(function (p) { p.setAttribute('aria-hidden', 'true'); });
  });

  // ---------- matriz de pontos (100 pontos, N acesos) ----------
  document.querySelectorAll('[data-pontos]').forEach(function (el) {
    var acesos = parseInt(el.getAttribute('data-pontos'), 10) || 0;
    var html = '';
    for (var i = 0; i < 100; i++) html += '<i style="--i:' + i + '"' + (i < acesos ? ' class="on"' : '') + '></i>';
    el.innerHTML = html;
  });

  // ---------- números que contam ----------
  function formatar(valor, decimais) {
    return valor.toLocaleString('pt-BR', {minimumFractionDigits: decimais, maximumFractionDigits: decimais});
  }
  function contar(el) {
    if (el.dataset.contou) return;
    el.dataset.contou = '1';
    var alvo = parseFloat(el.dataset.conta);
    var decimais = parseInt(el.dataset.decimais || '0', 10);
    if (!isFinite(alvo) || reduz.matches) return;
    var inicio = null, duracao = 1100;
    function passo(t) {
      if (inicio === null) inicio = t;
      var k = Math.min(1, (t - inicio) / duracao);
      el.textContent = formatar(alvo * (1 - Math.pow(1 - k, 3)), decimais);
      if (k < 1) requestAnimationFrame(passo);
    }
    requestAnimationFrame(passo);
  }

  // ---------- marcos de leitura (Super Tag) ----------
  var maiorMarco = 0, tentativas = 0, relogio = null;
  function informar() {
    var tag = window.CaduSuperTag;
    if (tag && typeof tag.progress === 'function' && maiorMarco > 0) tag.progress(maiorMarco);
  }
  function marcar(valor) {
    valor = parseInt(valor, 10);
    if (!(valor > maiorMarco)) return;
    maiorMarco = valor;
    informar();
    // A tag carrega em paralelo: tenta de novo por alguns segundos (ela mesma não repete marcos já enviados).
    if (!relogio) {
      relogio = setInterval(function () {
        informar();
        if (++tentativas > 15) { clearInterval(relogio); relogio = null; tentativas = 0; }
      }, 2000);
    }
  }

  // ---------- revelar ao aparecer ----------
  var aoAparecer = new IntersectionObserver(function (entradas) {
    entradas.forEach(function (entrada) {
      if (!entrada.isIntersecting) return;
      var el = entrada.target;
      el.classList.add('visivel');
      el.querySelectorAll('[data-conta]').forEach(contar);
      aoAparecer.unobserve(el);
    });
  }, {threshold: 0.25});
  document.querySelectorAll('.tela:not([data-horizontal]), .cartao, [data-horizontal] .cabeca, [data-horizontal] .rodape-fixo').forEach(function (el) {
    aoAparecer.observe(el);
  });

  var aoLer = new IntersectionObserver(function (entradas) {
    entradas.forEach(function (entrada) {
      if (entrada.isIntersecting) { marcar(entrada.target.getAttribute('data-marco')); aoLer.unobserve(entrada.target); }
    });
  }, {threshold: 0.5});
  document.querySelectorAll('[data-marco]').forEach(function (el) { aoLer.observe(el); });

  // ---------- trechos horizontais: a rolagem vertical move o trilho para a esquerda ----------
  function medirHorizontais() {
    horizontais.forEach(function (sec) {
      var trilho = sec.querySelector('.trilho');
      var fixo = sec.querySelector('.fixo');
      trilho.style.transform = '';
      var distancia = Math.max(0, trilho.scrollWidth - fixo.clientWidth);
      sec._distancia = distancia;
      sec.style.height = (window.innerHeight + distancia) + 'px';
    });
  }
  function posicaoHorizontal(sec) {
    if (!sec._distancia) return 0;
    return Math.max(0, Math.min(1, -sec.getBoundingClientRect().top / sec._distancia));
  }
  function atualizarHorizontais() {
    horizontais.forEach(function (sec) {
      var trilho = sec.querySelector('.trilho');
      var itens = trilho.children;
      var p = posicaoHorizontal(sec);
      trilho.style.transform = 'translate3d(' + (-p * (sec._distancia || 0)).toFixed(1) + 'px,0,0)';
      var atual = Math.min(itens.length, Math.round(p * (itens.length - 1)) + 1);
      var contador = sec.querySelector('.contador');
      if (contador) contador.textContent = atual + ' de ' + itens.length;
      var ant = sec.querySelector('[data-seta="-1"]'), prox = sec.querySelector('[data-seta="1"]');
      if (ant) ant.disabled = p <= 0.001;
      if (prox) prox.disabled = p >= 0.999;
      // Linha do tempo: um marco acende quando passa de 75% da largura da tela.
      if (sec.matches('.linha-tempo')) {
        var limite = window.innerWidth * 0.75;
        Array.prototype.forEach.call(itens, function (marco) {
          var r = marco.getBoundingClientRect();
          var preso = sec.getBoundingClientRect().top <= 1;
          marco.classList.toggle('aceso', preso && r.left < limite || p >= 0.999);
        });
      }
    });
  }
  function paradasDe(sec) {
    var n = sec.querySelector('.trilho').children.length;
    var base = topoDe(sec), lista = [];
    for (var i = 0; i < n; i++) lista.push(base + (n > 1 ? i / (n - 1) : 0) * (sec._distancia || 0));
    return lista;
  }
  horizontais.forEach(function (sec) {
    sec.querySelectorAll('[data-seta]').forEach(function (botao) {
      botao.addEventListener('click', function () {
        var direcao = parseInt(botao.getAttribute('data-seta'), 10);
        var paradas = paradasDe(sec), y = posicaoAtual();
        var alvo = direcao > 0 ? paradas.find(function (t) { return t > y + 4; }) : paradas.slice().reverse().find(function (t) { return t < y - 4; });
        if (alvo !== undefined) ir(alvo);
      });
    });
  });

  // ---------- teclado ----------
  function paradas() {
    var lista = [];
    telas.forEach(function (sec) {
      if (sec.hasAttribute('data-horizontal')) lista = lista.concat(paradasDe(sec));
      else lista.push(topoDe(sec));
    });
    lista.push(doc.scrollHeight - window.innerHeight);
    return lista.sort(function (a, b) { return a - b; });
  }
  document.addEventListener('keydown', function (ev) {
    if (ev.defaultPrevented || ev.altKey || ev.metaKey || ev.ctrlKey) return;
    var alvoEl = ev.target;
    if (alvoEl && (alvoEl.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(alvoEl.tagName))) return;
    var y = posicaoAtual(), lista, destino;
    var frente = ev.key === 'ArrowDown' || ev.key === 'ArrowRight' || ev.key === 'PageDown' || (ev.key === ' ' && !ev.shiftKey);
    var tras = ev.key === 'ArrowUp' || ev.key === 'ArrowLeft' || ev.key === 'PageUp' || (ev.key === ' ' && ev.shiftKey);
    if (frente || tras) {
      if (ev.key === ' ' && alvoEl && /^(A|BUTTON|SUMMARY)$/.test(alvoEl.tagName)) return;
      lista = paradas();
      destino = frente ? lista.find(function (t) { return t > y + 4; }) : lista.slice().reverse().find(function (t) { return t < y - 4; });
      if (destino === undefined) destino = frente ? lista[lista.length - 1] : 0;
    } else if (ev.key === 'Home') {
      destino = 0;
    } else if (ev.key === 'End') {
      destino = doc.scrollHeight - window.innerHeight;
    } else if (/^[1-9]$/.test(ev.key) && telas[parseInt(ev.key, 10) - 1]) {
      destino = topoDe(telas[parseInt(ev.key, 10) - 1]);
    } else {
      return;
    }
    ev.preventDefault();
    ir(destino);
  });

  // ---------- topo, progresso, índice ----------
  var atualIndice = -1;
  // Controles do topo: tela anterior e próxima, com o número e o nome da tela atual.
  var navNum = document.querySelector('.navega-num'), navNome = document.querySelector('.navega-nome');
  var navAnt = document.querySelector('.navega-ant'), navProx = document.querySelector('.navega-prox');
  if (navNum) {
    document.querySelector('.navega-total').textContent = '/ ' + String(telas.length).padStart(2, '0');
    navAnt.addEventListener('click', function () { var i = Math.max(0, atualIndice - 1); ir(topoDe(telas[i])); });
    navProx.addEventListener('click', function () { var i = Math.min(telas.length - 1, atualIndice + 1); ir(topoDe(telas[i])); });
  }
  function atualizarTopo() {
    var max = Math.max(1, doc.scrollHeight - window.innerHeight);
    if (barra) barra.style.setProperty('--p', Math.min(1, window.scrollY / max).toFixed(4));
    if (topo) topo.classList.toggle('rolou', window.scrollY > 24);
    var meio = window.innerHeight * 0.4, achada = 0;
    telas.forEach(function (sec, i) { if (sec.getBoundingClientRect().top <= meio) achada = i; });
    if (achada !== atualIndice) {
      atualIndice = achada;
      document.body.setAttribute('data-faixa', telas[achada].classList.contains('clara') ? 'clara' : 'escura');
      if (indice) indice.querySelectorAll('a').forEach(function (a, i) { a.setAttribute('aria-current', i === achada ? 'true' : 'false'); });
      if (navNum) {
        navNum.textContent = String(achada + 1).padStart(2, '0');
        navNome.textContent = telas[achada].getAttribute('data-nome') || '';
        navAnt.disabled = achada === 0;
        navProx.disabled = achada === telas.length - 1;
      }
    }
  }
  if (indice) {
    indice.innerHTML = '';
    telas.forEach(function (sec, i) {
      if (!sec.id) sec.id = 'tela-' + (i + 1);
      var li = document.createElement('li');
      var a = document.createElement('a');
      a.href = '#' + sec.id;
      var nome = document.createElement('span');
      nome.textContent = (i + 1) + ' · ' + (sec.getAttribute('data-nome') || ('Tela ' + (i + 1)));
      a.appendChild(nome);
      a.setAttribute('aria-label', nome.textContent);
      a.addEventListener('click', function (ev) { ev.preventDefault(); ir(topoDe(sec)); });
      li.appendChild(a);
      indice.appendChild(li);
    });
  }
  document.querySelectorAll('a[href^="#"]').forEach(function (a) {
    if (a.closest('.indice')) return;
    a.addEventListener('click', function (ev) {
      var alvo = document.getElementById(a.getAttribute('href').slice(1));
      if (!alvo) return;
      ev.preventDefault();
      ir(topoDe(alvo));
    });
  });

  // ---------- vídeo ----------
  document.querySelectorAll('video[data-fundo]').forEach(function (video) {
    if (reduz.matches) { video.removeAttribute('autoplay'); video.pause(); return; }
    var tocar = function () { var p = video.play(); if (p && p.catch) p.catch(function () {}); };
    new IntersectionObserver(function (entradas) {
      entradas.forEach(function (e) { if (e.isIntersecting) tocar(); else video.pause(); });
    }, {threshold: 0.1}).observe(video);
  });

  // ---------- conversão ----------
  document.querySelectorAll('[data-conversao]').forEach(function (el) {
    el.addEventListener('click', function () {
      var tag = window.CaduSuperTag;
      if (tag && typeof tag.event === 'function') tag.event(el.getAttribute('data-conversao'), {conversion: true});
    });
  });

  // ---------- laço de quadros ----------
  var pedido = false;
  function quadro() { pedido = false; atualizarHorizontais(); atualizarTopo(); }
  function pedir() { if (!pedido) { pedido = true; requestAnimationFrame(quadro); } }
  var largura = window.innerWidth;
  function medir() { medirHorizontais(); pedir(); }
  window.addEventListener('scroll', pedir, {passive: true});
  // No celular a barra de endereço muda a altura ao rolar: só remede quando a largura muda ou no fim do redimensionar.
  var espera = null;
  window.addEventListener('resize', function () {
    clearTimeout(espera);
    espera = setTimeout(function () { if (window.innerWidth !== largura || !('ontouchstart' in window)) { largura = window.innerWidth; medir(); } }, 150);
  });
  window.addEventListener('orientationchange', function () { setTimeout(medir, 300); });
  window.addEventListener('load', medir);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(medir);
  medir();
  // Só no fim: se algo acima falhar, o aviso do <head> tira .anima em 4 s e o conteúdo aparece parado.
  window.__motor = true;
})();
