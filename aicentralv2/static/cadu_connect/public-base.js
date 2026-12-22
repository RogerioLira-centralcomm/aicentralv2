/*
 * Public base flow: the site's base flow drawn as in Super Tag (origins, 1st/2nd/3rd page, conversions), with dots
 * running along each connection in proportion to its visits. Only aggregates arrive; everything is written with
 * textContent and DOM nodes, never as HTML.
 */
(function () {
  'use strict';
  var token = document.body.dataset.token;
  var root = '/connect/public/base/' + encodeURIComponent(token);
  var SVG = 'http://www.w3.org/2000/svg';
  var REFRESH_MS = 10 * 60 * 1000, SPEED = 110, MAX_DOTS = 14;
  var COLUMN_GAP = 120, CARD_W = 230, GAP = 16, PAD = 40, TOP = 34;
  var HEIGHT = {source: 118, page: 228, section: 108, other: 108, signal: 250}, SIGNAL_ORIGINS = 5, SIGNAL_ROW = 21;
  var COLORS = {google: '#1a73e8', meta: '#0866ff', organic: '#34a853', direct: '#667085', referral: '#7a5af8', social: '#e1306c',
    campaign: '#f79009', whatsapp: '#25d366', email: '#2e90fa', sms: '#2e90fa', tiktok: '#101828', linkedin: '#0a66c2',
    youtube: '#ff0000', chatgpt: '#10a37f', gemini: '#1a73e8', claude: '#d97757', perplexity: '#20808d'};
  var LOGOS = {google: 'canais/google-ads.png', organic: 'cadu/technology-logos/google.svg', youtube: 'creative-viewers/youtube.svg',
    linkedin: 'creative-viewers/linkedin.svg', tiktok: 'canais/tiktok.png', whatsapp: 'canais/whatsapp.svg', chatgpt: 'canais/chatgpt.svg',
    gemini: 'canais/gemini.svg', claude: 'canais/claude.svg'};
  // Line drawings for the origins without a brand; the globe stands for any other.
  var MAIL = 'M3 6h18v12H3zM3 7l9 6 9-6';
  var DRAWINGS = {meta: 'M2 15c2-7 5-9 8-5l4 6c3 4 6 2 7-4 1-5-3-7-6-3l-5 7c-3 4-7 4-8-1', direct: 'M5 4l14 6-6 3-3 6z',
    referral: 'M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1',
    social: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2 20c0-4 3-6 7-6s7 2 7 6M16 4a3.5 3.5 0 0 1 0 7M18 14c3 1 4 3 4 6',
    email: MAIL, sms: MAIL, unknown: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.500 9.500a2.500 2.500 0 1 1 3.500 2.300c-.7.300-1 .8-1 1.700M12 17v.1',
    other: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18'};
  var SPEEDS = {good: 'Rápida', improve: 'Pode melhorar', poor: 'Lenta'};
  var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var board = document.getElementById('board'), stage = document.getElementById('stage'), statusBox = document.getElementById('status');
  var frame = null;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  function fmt(value) { return value == null ? '–' : Number(value).toLocaleString('pt-BR'); }
  function pct(part, total) { return total ? Math.round(100 * part / total) + '%' : '0%'; }
  function rate(value) { return String(value == null ? 0 : value).replace('.', ',') + '%'; }
  function num(value, label) {
    var span = el('span', 'num');
    span.appendChild(el('b', null, fmt(value)));
    span.appendChild(document.createTextNode(' ' + label));
    return span;
  }

  function originIcon(platform) {
    var box = el('span', 'origin');
    box.setAttribute('aria-hidden', 'true');
    if (LOGOS[platform]) {
      var img = new Image();
      img.alt = '';
      img.src = '/static/images/' + LOGOS[platform];
      box.appendChild(img);
      return box;
    }
    var svg = document.createElementNS(SVG, 'svg'), path = document.createElementNS(SVG, 'path');
    svg.setAttribute('viewBox', '0 0 24 24');
    path.setAttribute('d', DRAWINGS[platform] || DRAWINGS.other);
    svg.style.color = COLORS[platform] || '#667085';
    svg.appendChild(path);
    box.appendChild(svg);
    return box;
  }
  // The mark of the slowest device, as in the Super Tag: only a slow page carries a word.
  function speedMark(speed) {
    var worst = null;
    ['mobile', 'desktop'].forEach(function (device) {
      var data = speed[device];
      if (data && data.score != null && (!worst || data.score < worst.score)) worst = {score: data.score, grade: data.grade, device: device};
    });
    var label = worst ? SPEEDS[worst.grade] : 'Sem nota';
    var mark = el('span', 'speed ' + (worst ? worst.grade : 'none'), worst && worst.grade === 'poor' ? label : null);
    mark.title = 'Velocidade: ' + label + (worst ? ' · nota ' + String(worst.score).replace('.', ',') + ' de 10 no ' + (worst.device === 'mobile' ? 'celular' : 'computador')
      : ' · poucas medições no período');
    mark.setAttribute('role', 'img');
    mark.setAttribute('aria-label', mark.title);
    return mark;
  }
  function signalRows(item) { return Math.min(SIGNAL_ORIGINS, (item.by_origin || []).length); }

  // Pointing at a card leaves only its own connections, their dots and the cards at the other end.
  function focusCard(id) {
    var linked = {};
    linked[id] = true;
    stage.classList.toggle('focusing', Boolean(id));
    stage.querySelectorAll('[data-from]').forEach(function (item) {
      var on = Boolean(id) && (item.dataset.from === id || item.dataset.to === id);
      item.classList.toggle('on', on);
      if (on) { linked[item.dataset.from] = true; linked[item.dataset.to] = true; }
    });
    stage.querySelectorAll('[data-card]').forEach(function (item) { item.classList.toggle('on', Boolean(linked[item.dataset.card])); });
  }

  function card(item, total) {
    var box = el('div', 'card ' + item.type);
    var returning = el('small', 'ret', fmt(item.returning) + ' recorrentes · ' + pct(item.returning, item.sessions));
    if (item.type === 'source') {
      box.style.setProperty('--origin', COLORS[item.platform] || '#98a2b3');
      var source = el('span', 'head');
      source.appendChild(originIcon(item.platform));
      source.appendChild(el('strong', null, item.title));
      source.appendChild(el('small', null, pct(item.sessions, total)));
      box.appendChild(source);
      box.appendChild(num(item.sessions, 'visitas'));
      var chips = el('span', 'chips');
      chips.appendChild(el('em', item.converted ? 'good' : '', fmt(item.converted) + ' converteram · ' + rate(item.rate)));
      chips.appendChild(el('em', 'r', fmt(item.returning) + ' recorrentes'));
      box.appendChild(chips);
      return box;
    }
    if (item.type === 'signal') {
      box.appendChild(el('small', 'kind', 'Conversão'));
      box.appendChild(el('strong', null, item.title));
      box.appendChild(num(item.sessions, 'visitas · ' + pct(item.sessions, total) + ' do total'));
      var list = el('ol');
      (item.by_origin || []).slice(0, SIGNAL_ORIGINS).forEach(function (row) {
        var li = el('li');
        li.title = row.label + ': ' + fmt(row.sessions) + ' visitas · ' + rate(row.rate) + ' de quem veio de ' + row.label;
        li.appendChild(el('span', null, row.label));
        var bar = el('i'), fill = el('b');
        fill.style.width = Math.max(4, row.share) + '%';
        fill.style.background = COLORS[row.platform] || '#12b76a';
        bar.appendChild(fill);
        li.appendChild(bar);
        li.appendChild(el('span', null, fmt(row.sessions) + ' · ' + rate(row.rate)));
        list.appendChild(li);
      });
      box.appendChild(list);
      box.appendChild(returning);
      return box;
    }
    if (item.type === 'page' && item.has_screen !== false) {
      var shot = el('div', 'shot', item.title);
      var img = new Image();
      img.onload = function () { shot.textContent = ''; shot.style.backgroundImage = 'url("' + img.src + '")'; };
      img.src = root + '/screen?path=' + encodeURIComponent(item.path);
      box.appendChild(shot);
    }
    var head = el('span', 'head'), name = el('strong', null, item.title);
    name.title = item.title;
    head.appendChild(name);
    if (item.type === 'page' && item.speed) head.appendChild(speedMark(item.speed));
    if (item.top_origin) {
      var icon = originIcon(item.top_origin.platform);
      icon.title = 'Origem principal: ' + item.top_origin.label + ', ' + rate(item.top_origin.share) + ' das visitas desta etapa';
      icon.removeAttribute('aria-hidden');
      icon.setAttribute('role', 'img');
      icon.setAttribute('aria-label', icon.title);
      head.appendChild(icon);
    }
    box.appendChild(head);
    if (item.type === 'page') box.appendChild(el('code', null, item.path));
    if (item.type === 'section') box.appendChild(el('code', null, fmt(item.page_count) + ' páginas'));
    var line = num(item.sessions, 'visitas');
    if (item.lost) {
      var left = el('span', 'exit', pct(item.lost, item.sessions) + ' saíram');
      left.title = fmt(item.lost) + ' visitas terminaram aqui sem converter';
      line.appendChild(document.createTextNode(' · '));
      line.appendChild(left);
    }
    box.appendChild(line);
    box.appendChild(returning);
    return box;
  }

  function draw(base) {
    if (frame) cancelAnimationFrame(frame);
    stage.textContent = '';
    stage.classList.remove('focusing');
    var pos = {}, tallest = 0;
    base.columns.forEach(function (column, index) {
      var y = TOP, x = PAD + index * (CARD_W + COLUMN_GAP);
      var label = el('span', 'col', column.label);
      label.style.left = x + 'px';
      stage.appendChild(label);
      base.nodes.filter(function (node) { return node.column === column.key; }).forEach(function (node) {
        var h = node.type === 'signal' ? HEIGHT.signal - SIGNAL_ROW * (SIGNAL_ORIGINS - signalRows(node)) : node.type === 'page' && node.has_screen === false ? HEIGHT.section : HEIGHT[node.type];
        pos[node.id] = {x: x, y: y, w: CARD_W, h: h};
        y += h + GAP;
      });
      tallest = Math.max(tallest, y);
    });
    var width = PAD * 2 + base.columns.length * CARD_W + (base.columns.length - 1) * COLUMN_GAP, height = tallest + PAD;
    stage.style.width = width + 'px';
    stage.style.height = height + 'px';
    var svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('width', width);
    svg.setAttribute('height', height);
    var lines = document.createElementNS(SVG, 'g'), layer = document.createElementNS(SVG, 'g');
    svg.appendChild(lines);
    svg.appendChild(layer);
    stage.appendChild(svg);
    var busiest = Math.max.apply(null, [1].concat(base.edges.map(function (edge) { return edge.sessions; })));
    var dots = [];
    base.edges.forEach(function (edge) {
      var a = pos[edge.from], b = pos[edge.to];
      if (!a || !b) return;
      var x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x, y2 = b.y + b.h / 2, bend = Math.max(40, (x2 - x1) / 2);
      var path = document.createElementNS(SVG, 'path');
      path.setAttribute('d', 'M' + x1 + ',' + y1 + ' C' + (x1 + bend) + ',' + y1 + ' ' + (x2 - bend) + ',' + y2 + ' ' + x2 + ',' + y2);
      path.setAttribute('stroke-width', (1.2 + 8 * Math.sqrt(edge.sessions / busiest)).toFixed(2));
      if (edge.to.indexOf('signal:') === 0) path.setAttribute('class', 'sig');
      path.dataset.from = edge.from; path.dataset.to = edge.to;
      lines.appendChild(path);
      var count = Math.max(1, Math.min(MAX_DOTS, Math.round(MAX_DOTS * Math.sqrt(edge.sessions / busiest))));
      var back = Math.round(count * edge.returning / edge.sessions), length = path.getTotalLength();
      for (var i = 0; i < count; i++) {
        var dot = document.createElementNS(SVG, 'circle');
        dot.setAttribute('r', '4.5');
        if (i < back) dot.setAttribute('class', 'ret');
        dot.dataset.from = edge.from; dot.dataset.to = edge.to;
        layer.appendChild(dot);
        dots.push({dot: dot, path: path, length: length, phase: (i + Math.random() * 0.6) / count, duration: Math.max(1.8, length / SPEED)});
      }
    });
    base.nodes.forEach(function (node) {
      var box = card(node, base.totals.sessions), p = pos[node.id];
      box.style.left = p.x + 'px'; box.style.top = p.y + 'px'; box.style.width = p.w + 'px'; box.style.height = p.h + 'px';
      box.dataset.card = node.id;
      box.addEventListener('mouseenter', function () { focusCard(node.id); });
      box.addEventListener('mouseleave', function () { focusCard(null); });
      stage.appendChild(box);
    });
    var scale = Math.max(0.55, Math.min(1, board.clientWidth / width));
    stage.style.transform = 'scale(' + scale + ')';
    board.style.height = Math.ceil(height * scale + 2) + 'px';
    var start = performance.now();
    function step(now) {
      var t = (now - start) / 1000;
      dots.forEach(function (item) {
        var f = reduced ? item.phase : (item.phase + t / item.duration) % 1;
        var point = item.path.getPointAtLength(f * item.length);
        item.dot.setAttribute('cx', point.x);
        item.dot.setAttribute('cy', point.y);
        item.dot.setAttribute('opacity', Math.min(1, f / 0.05, (1 - f) / 0.05).toFixed(2));
      });
      if (!reduced) frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step);
  }

  function kpis(base) {
    var box = document.getElementById('kpis'), t = base.totals;
    box.textContent = '';
    function pill(value, label) { var span = el('span', 'kpi'); span.appendChild(el('b', null, value)); span.appendChild(document.createTextNode(' ' + label)); box.appendChild(span); }
    pill(fmt(t.sessions), 'visitas');
    pill(fmt(t.returning), 'recorrentes · ' + pct(t.returning, t.sessions));
    pill(fmt(t.converted), 'converteram · ' + (t.rate == null ? '–' : rate(t.rate)));
    if (base.origins && base.origins[0] && base.origins[0].converted > 0) pill(base.origins[0].label, 'é a origem que mais converte · ' + rate(base.origins[0].rate));
    var legend = el('span', 'legend');
    legend.appendChild(el('i')); legend.appendChild(document.createTextNode(' primeira visita '));
    legend.appendChild(el('i', 'ret')); legend.appendChild(document.createTextNode(' recorrente '));
    legend.appendChild(el('u')); legend.appendChild(document.createTextNode(' navegação '));
    legend.appendChild(el('u', 'sig')); legend.appendChild(document.createTextNode(' chega a uma conversão'));
    [['good', ' página rápida '], ['improve', ' pode melhorar '], ['poor', ''], ['none', ' sem nota']].forEach(function (item) {
      legend.appendChild(el('b', 'speed ' + item[0], item[0] === 'poor' ? 'Lenta' : null));
      legend.appendChild(document.createTextNode(item[1]));
    });
    box.appendChild(legend);
  }

  var last = null;
  function load() {
    fetch(root + '/data', {credentials: 'omit'}).then(function (response) {
      if (!response.ok) throw new Error(response.status === 404 ? 'Este link expirou ou foi desligado.' : 'Não foi possível ler o fluxo agora.');
      return response.json();
    }).then(function (base) {
      last = base;
      if (!base.totals || !base.totals.sessions) { statusBox.textContent = 'A Super Tag ainda não recebeu visitas neste período.'; return; }
      statusBox.hidden = true;
      kpis(base);
      draw(base);
      document.getElementById('updated').textContent = 'Atualizado ' + new Date(base.generated_at).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'});
    }).catch(function (failure) { statusBox.hidden = false; statusBox.textContent = failure.message; });
  }
  var resizeTimer = null;
  window.addEventListener('resize', function () { clearTimeout(resizeTimer); resizeTimer = setTimeout(function () { if (last && last.totals.sessions) draw(last); }, 150); });
  load();
  setInterval(load, REFRESH_MS);
})();
