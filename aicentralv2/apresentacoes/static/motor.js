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
  // Em rede lenta o aviso do <head> tira .anima antes de o motor chegar; aqui ela volta.
  if (!reduz.matches) {
    doc.classList.add('anima');
    // Roda logo depois deste script: se ele falhou no meio, o conteúdo aparece parado.
    setTimeout(function () { if (!window.__motor) doc.classList.remove('anima'); }, 0);
  }
  var toque = window.matchMedia('(max-width: 1024px), (pointer: coarse)');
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
  // Cada bloco se revela quando ele mesmo entra na vista (não a tela inteira): no celular as telas são mais altas que o aparelho.
  document.querySelectorAll('ul[data-revela], ol[data-revela]').forEach(function (lista) {
    var inicio = parseFloat(lista.style.getPropertyValue('--atraso')) || 0.15;
    lista.removeAttribute('data-revela');
    Array.prototype.forEach.call(lista.children, function (li, i) {
      li.setAttribute('data-revela', '');
      li.style.setProperty('--atraso', (inicio + i * 0.09).toFixed(2) + 's');
    });
  });
  function revelar(el) {
    if (el.classList.contains('visivel')) return;
    el.classList.add('visivel');
    if (el.matches('[data-conta]')) contar(el);
    el.querySelectorAll('[data-conta]').forEach(contar);
    aoAparecer.unobserve(el);
  }
  var aoAparecer = new IntersectionObserver(function (entradas) {
    entradas.forEach(function (entrada) { if (entrada.isIntersecting) revelar(entrada.target); });
  }, {threshold: 0.2, rootMargin: '0px 0px -7% 0px'});
  var blocos = Array.prototype.filter.call(
    document.querySelectorAll('[data-palavras], [data-revela], .pontos, .midia, .logos li, .setores li, .fluxo, .venn, .orbita, .painel'),
    function (el) { return !el.closest('.cartao, .cabeca'); }
  ).concat(Array.prototype.slice.call(document.querySelectorAll('.cartao, [data-horizontal] .cabeca, [data-horizontal] .rodape-fixo')));
  blocos.forEach(function (el) { aoAparecer.observe(el); });

  // Marco: metade da tela, ou metade do aparelho quando a tela é mais alta que ele (celular deitado).
  var aoLer = new IntersectionObserver(function (entradas) {
    entradas.forEach(function (entrada) {
      var alvo = Math.min(entrada.boundingClientRect.height, window.innerHeight) * 0.5;
      if (entrada.isIntersecting && entrada.intersectionRect.height >= alvo) { marcar(entrada.target.getAttribute('data-marco')); aoLer.unobserve(entrada.target); }
    });
  }, {threshold: [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]});
  document.querySelectorAll('[data-marco]').forEach(function (el) { aoLer.observe(el); });

  // ---------- trechos horizontais: a rolagem vertical move o trilho para a esquerda ----------
  function medirHorizontais() {
    horizontais.forEach(function (sec) {
      var trilho = sec.querySelector('.trilho');
      var fixo = sec.querySelector('.fixo');
      trilho.style.transform = '';
      // Pela posição de layout: scrollWidth ignora a margem da direita e muda com o scale do cartão fora de foco.
      var ultimo = trilho.lastElementChild;
      var largura = ultimo.classList.contains('cartao')
        ? ultimo.offsetLeft + ultimo.offsetWidth + parseFloat(getComputedStyle(trilho).paddingRight)
        : trilho.scrollWidth;
      var distancia = Math.max(0, largura - fixo.clientWidth);
      sec._distancia = distancia;
      sec.style.height = (Math.max(window.innerHeight, fixo.offsetHeight) + distancia) + 'px';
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
      if (toque.matches && !reduz.matches) {
        Array.prototype.forEach.call(itens, function (item, i) {
          var desvio = Math.max(-1, Math.min(1, i - p * (itens.length - 1)));
          item.style.setProperty('--desvio', desvio.toFixed(3));
          item.style.setProperty('--foco', (1 - Math.abs(desvio)).toFixed(3));
        });
      }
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

  // ---------- toque: arrastar o trilho para os lados move a página, e ao soltar ele para no cartão ----------
  // O CSS dá touch-action: pan-y ao trecho: o navegador fica com o gesto vertical e entrega o lateral para cá.
  horizontais.forEach(function (sec) {
    var fixo = sec.querySelector('.fixo'), setas = sec.querySelector('.setas');
    if (setas) {
      var dica = document.createElement('span');
      dica.className = 'dica-arraste';
      dica.setAttribute('aria-hidden', 'true');
      dica.innerHTML = '<svg class="ico"><use href="#i-toque"/></svg>Arraste';
      setas.insertBefore(dica, setas.firstChild);
    }
    var x0 = 0, y0 = 0, rolagem0 = 0, lateral = null, arrastado = 0;
    fixo.addEventListener('touchstart', function (ev) {
      if (ev.touches.length !== 1) { lateral = false; return; }
      x0 = ev.touches[0].clientX; y0 = ev.touches[0].clientY; lateral = null; arrastado = 0;
    }, {passive: true});
    fixo.addEventListener('touchmove', function (ev) {
      if (lateral === false || ev.touches.length !== 1) return;
      var dx = ev.touches[0].clientX - x0, dy = ev.touches[0].clientY - y0;
      if (lateral === null) {
        if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
        lateral = Math.abs(dx) > Math.abs(dy);
        if (!lateral) return;
        x0 = ev.touches[0].clientX; dx = 0;
        rolagem0 = window.scrollY;
        doc.classList.add('arrastou');
      }
      arrastado = dx;
      var base = topoDe(sec);
      window.scrollTo({top: Math.max(base, Math.min(base + (sec._distancia || 0), rolagem0 - dx)), behavior: 'instant'});
    }, {passive: true});
    function soltar() {
      if (lateral !== true) return;
      lateral = null;
      var lista = paradasDe(sec), y = window.scrollY, alvo;
      if (arrastado < -30) alvo = lista.find(function (t) { return t > y - 4; });
      else if (arrastado > 30) alvo = lista.slice().reverse().find(function (t) { return t < y + 4; });
      if (alvo === undefined) alvo = lista.reduce(function (a, b) { return Math.abs(b - y) < Math.abs(a - y) ? b : a; });
      ir(alvo);
    }
    fixo.addEventListener('touchend', soltar, {passive: true});
    fixo.addEventListener('touchcancel', soltar, {passive: true});
    // Tocar num cartão que está de lado o traz para o foco.
    Array.prototype.forEach.call(sec.querySelector('.trilho').children, function (item, i) {
      item.addEventListener('click', function (ev) {
        if (!toque.matches || ev.target.closest('a, button')) return;
        ir(paradasDe(sec)[i]);
      });
    });
  });

  // ---------- movimento preso à rolagem (celular e tablet) ----------
  var sobem = Array.prototype.slice.call(document.querySelectorAll('.midia, .orbita, .painel, .venn, .fluxo, .matriz, .logos, .video-caixa'));
  sobem.forEach(function (el) { el.setAttribute('data-sobe', ''); });
  var abertura = document.querySelector('.abertura .conteudo');
  var fundos = Array.prototype.slice.call(document.querySelectorAll('.com-fundo'));
  // Posição no layout, sem o deslocamento que o próprio movimento aplica.
  function topoLayout(el) { var t = 0; while (el) { t += el.offsetTop; el = el.offsetParent; } return t; }
  function limitar(v) { return Math.max(0, Math.min(1, v)); }
  function atualizarMovimento() {
    if (!toque.matches || reduz.matches) return;
    var alto = window.innerHeight, fim = window.scrollY >= doc.scrollHeight - alto - 4;
    // Lê tudo antes de escrever, para não recalcular o layout a cada bloco.
    var medidas = sobem.map(function (el) { return topoLayout(el) - window.scrollY; });
    var faixas = fundos.map(function (el) { return el.getBoundingClientRect(); });
    sobem.forEach(function (el, i) {
      if (medidas[i] < -2 * alto || medidas[i] > 2 * alto) return;
      el.style.setProperty('--entra', fim ? 1 : limitar((alto - medidas[i]) / (alto * 0.45)).toFixed(3));
    });
    if (abertura && window.scrollY < 2 * alto) {
      var secao = abertura.closest('.tela');
      var sobra = Math.max(0, secao.offsetHeight - alto);
      abertura.style.setProperty('--sai', limitar((window.scrollY - sobra) / (alto * 0.8)).toFixed(3));
    }
    fundos.forEach(function (el, i) {
      if (faixas[i].top < alto && faixas[i].bottom > 0) el.style.setProperty('--passa', limitar((alto - faixas[i].top) / (alto + faixas[i].height)).toFixed(3));
    });
  }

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
    if (alvoEl && (alvoEl.isContentEditable || /^(INPUT|TEXTAREA|SELECT|VIDEO)$/.test(alvoEl.tagName))) return;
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

  // ---------- abas (indicadores por canal ou formato): toque, setas do teclado e arrasto no painel ----------
  document.querySelectorAll('[data-abas]').forEach(function (grupo) {
    var abas = Array.prototype.slice.call(grupo.querySelectorAll('[role="tab"]'));
    var lista = grupo.querySelector('[role="tablist"]'), area = grupo.querySelector('.ind-paineis'), atual = 0;
    grupo.classList.add('com-abas');
    function abrir(i, focar) {
      atual = (i + abas.length) % abas.length;
      abas.forEach(function (aba, k) {
        var ligada = k === atual;
        aba.setAttribute('aria-selected', ligada ? 'true' : 'false');
        aba.tabIndex = ligada ? 0 : -1;
        document.getElementById(aba.getAttribute('aria-controls')).classList.toggle('ativo', ligada);
      });
      var aba = abas[atual];
      if (focar) aba.focus({preventScroll: true});
      lista.scrollTo({left: aba.offsetLeft - lista.offsetLeft - (lista.clientWidth - aba.offsetWidth) / 2, behavior: reduz.matches ? 'auto' : 'smooth'});
    }
    abas.forEach(function (aba, i) { aba.addEventListener('click', function () { abrir(i); }); });
    // Com o foco numa aba, ← → trocam de painel em vez de trocar de tela.
    lista.addEventListener('keydown', function (ev) {
      if (ev.key !== 'ArrowRight' && ev.key !== 'ArrowLeft') return;
      ev.preventDefault();
      abrir(atual + (ev.key === 'ArrowRight' ? 1 : -1), true);
    });
    var x0 = null, y0 = 0;
    area.addEventListener('touchstart', function (ev) {
      x0 = ev.touches.length === 1 ? ev.touches[0].clientX : null; y0 = ev.touches[0].clientY;
    }, {passive: true});
    area.addEventListener('touchend', function (ev) {
      if (x0 === null) return;
      var dx = ev.changedTouches[0].clientX - x0, dy = ev.changedTouches[0].clientY - y0;
      x0 = null;
      if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.5) abrir(atual + (dx < 0 ? 1 : -1));
    }, {passive: true});
  });

  // ---------- topo, progresso, índice ----------
  var atualIndice = -1;
  function atualizarTopo() {
    var max = Math.max(1, doc.scrollHeight - window.innerHeight);
    if (barra) barra.style.setProperty('--p', Math.min(1, window.scrollY / max).toFixed(4));
    // No fim da página não há mais rolagem: revela o que ficou abaixo da linha.
    if (window.scrollY >= max - 4) blocos.forEach(function (el) { var r = el.getBoundingClientRect(); if (r.top < window.innerHeight && r.bottom > 0) revelar(el); });
    if (topo) topo.classList.toggle('rolou', window.scrollY > 24);
    var meio = window.innerHeight * 0.4, achada = 0;
    telas.forEach(function (sec, i) { if (sec.getBoundingClientRect().top <= meio) achada = i; });
    if (achada !== atualIndice) {
      atualIndice = achada;
      document.body.setAttribute('data-faixa', telas[achada].classList.contains('clara') ? 'clara' : 'escura');
      if (indice) indice.querySelectorAll('a').forEach(function (a, i) { a.setAttribute('aria-current', i === achada ? 'true' : 'false'); });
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

  // Vídeo de apresentação: toca com som no toque e pausa ao sair da vista. A Super Tag já mede início, 25/50/75% e fim.
  document.querySelectorAll('video[data-apresentacao]').forEach(function (video) {
    var tocar = video.parentElement.querySelector('.video-tocar');
    if (tocar) tocar.addEventListener('click', function () { video.focus({preventScroll: true}); var p = video.play(); if (p && p.catch) p.catch(function () {}); });
    video.addEventListener('play', function () { if (tocar) tocar.hidden = true; });
    video.addEventListener('ended', function () { if (tocar) tocar.hidden = false; });
    new IntersectionObserver(function (entradas) {
      entradas.forEach(function (e) { if (!e.isIntersecting && !document.fullscreenElement && !video.webkitDisplayingFullscreen) video.pause(); });
    }, {threshold: 0}).observe(video);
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
  function quadro() { pedido = false; atualizarHorizontais(); atualizarMovimento(); atualizarTopo(); }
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
