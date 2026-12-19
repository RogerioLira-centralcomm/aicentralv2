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
  var HEIGHT = {source: 112, page: 214, section: 108, other: 108, signal: 250};
  var COLORS = {google: '#1a73e8', meta: '#0866ff', organic: '#34a853', direct: '#667085', referral: '#7a5af8', social: '#e1306c',
    campaign: '#f79009', whatsapp: '#25d366', email: '#2e90fa', sms: '#2e90fa', tiktok: '#101828', linkedin: '#0a66c2',
    youtube: '#ff0000', chatgpt: '#10a37f', gemini: '#1a73e8', claude: '#d97757', perplexity: '#20808d'};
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

  function card(item, total) {
    var box = el('div', 'card ' + item.type);
    var returning = el('small', 'ret', fmt(item.returning) + ' recorrentes · ' + pct(item.returning, item.sessions));
    if (item.type === 'source') {
      box.style.setProperty('--origin', COLORS[item.platform] || '#98a2b3');
      var head = el('strong', null, item.title + ' · ' + pct(item.sessions, total));
      box.appendChild(head);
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
      (item.by_origin || []).slice(0, 5).forEach(function (row) {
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
    box.appendChild(el('strong', null, item.title));
    if (item.type === 'page') box.appendChild(el('code', null, item.path));
    if (item.type === 'section') box.appendChild(el('code', null, fmt(item.page_count) + ' páginas'));
    var line = num(item.sessions, 'visitas');
    if (item.exits) { line.appendChild(document.createTextNode(' · ')); line.appendChild(el('span', 'exit', pct(item.exits, item.sessions) + ' saíram')); }
    box.appendChild(line);
    box.appendChild(returning);
    return box;
  }

  function draw(base) {
    if (frame) cancelAnimationFrame(frame);
    stage.textContent = '';
    var pos = {}, tallest = 0;
    base.columns.forEach(function (column, index) {
      var y = TOP, x = PAD + index * (CARD_W + COLUMN_GAP);
      var label = el('span', 'col', column.label);
      label.style.left = x + 'px';
      stage.appendChild(label);
      base.nodes.filter(function (node) { return node.column === column.key; }).forEach(function (node) {
        var h = node.type === 'page' && node.has_screen === false ? HEIGHT.section : HEIGHT[node.type];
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
      lines.appendChild(path);
      var count = Math.max(1, Math.min(MAX_DOTS, Math.round(MAX_DOTS * Math.sqrt(edge.sessions / busiest))));
      var back = Math.round(count * edge.returning / edge.sessions), length = path.getTotalLength();
      for (var i = 0; i < count; i++) {
        var dot = document.createElementNS(SVG, 'circle');
        dot.setAttribute('r', '4.5');
        if (i < back) dot.setAttribute('class', 'ret');
        layer.appendChild(dot);
        dots.push({dot: dot, path: path, length: length, phase: (i + Math.random() * 0.6) / count, duration: Math.max(1.8, length / SPEED)});
      }
    });
    base.nodes.forEach(function (node) {
      var box = card(node, base.totals.sessions), p = pos[node.id];
      box.style.left = p.x + 'px'; box.style.top = p.y + 'px'; box.style.width = p.w + 'px'; box.style.height = p.h + 'px';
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
