/*
 * Public flow link: the monitored flow drawn as on the canvas, with dots running along each connection in
 * proportion to the sessions measured there. Only aggregates arrive from the server; everything is written
 * with textContent and DOM nodes, never as HTML.
 */
(function () {
  'use strict';
  var token = document.body.dataset.token;
  var base = '/connect/public/flow/' + encodeURIComponent(token);
  var SVG = 'http://www.w3.org/2000/svg';
  var REFRESH_MS = 5 * 60 * 1000;
  var SPEED = 95;            // flow units per second
  var MAX_DOTS = 14;         // on the busiest connection
  var SOURCE_W = 210, SOURCE_H = 54, CARD_W = 220, GAP_SOURCE = 10, GAP = 34, COLUMN_SPAN = 140, PAD = 60;
  var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var board = document.getElementById('board'), stage = document.getElementById('stage');
  var statusBox = document.getElementById('status');
  var dots = [], frame = null, started = 0;

  var LABEL = {page: 'Página', form: 'Formulário', conversion: 'Conversão', whatsapp: 'WhatsApp', event: 'Evento', error: 'Erro'};

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  function fmt(value) { return value == null ? '–' : Number(value).toLocaleString('pt-BR'); }
  function height(node) {
    if (node.type === 'source') return SOURCE_H;
    if (node.image) return 137 + 124;
    return node.type === 'page' ? 124 : 100;
  }
  function width(node) { return node.type === 'source' ? SOURCE_W : CARD_W; }

  // Same idea as the canvas: origins in one tight column, and cards of a column never cover each other.
  function layout(nodes) {
    var pos = {};
    nodes.forEach(function (n) { pos[n.id] = {x: n.x, y: n.y}; });
    var sources = nodes.filter(function (n) { return n.type === 'source'; }).sort(function (a, b) { return a.y - b.y; });
    if (sources.length) {
      var x = Math.min.apply(null, sources.map(function (n) { return n.x; }));
      var mean = sources.reduce(function (sum, n) { return sum + n.y; }, 0) / sources.length;
      var total = sources.reduce(function (sum, n) { return sum + height(n); }, 0) + GAP_SOURCE * (sources.length - 1);
      var y = mean - total / 2;
      sources.forEach(function (n) { pos[n.id] = {x: x, y: y}; y += height(n) + GAP_SOURCE; });
    }
    var others = nodes.filter(function (n) { return n.type !== 'source'; }).sort(function (a, b) { return a.x - b.x; });
    var columns = [];
    others.forEach(function (n) {
      var column = columns.find(function (c) { return Math.abs(c.x - n.x) <= COLUMN_SPAN; });
      if (column) column.items.push(n); else columns.push({x: n.x, items: [n]});
    });
    columns.forEach(function (column) {
      var bottom = -Infinity;
      column.items.sort(function (a, b) { return a.y - b.y; }).forEach(function (n) {
        var y = Math.max(n.y, bottom + GAP);
        pos[n.id] = {x: n.x, y: y};
        bottom = y + height(n);
      });
    });
    return pos;
  }

  function card(node, at) {
    var box = el('div', 'card is-' + node.type + (node.planned ? ' is-planned' : ''));
    box.style.left = at.x + 'px'; box.style.top = at.y + 'px';
    box.style.width = width(node) + 'px'; box.style.height = height(node) + 'px';
    if (node.type === 'source') {
      box.appendChild(el('strong', null, node.title || 'Origem'));
      var count = el('div', 'num'); count.appendChild(el('b', null, fmt(node.sessions))); count.appendChild(el('div', null, 'sessões'));
      box.appendChild(count);
      return box;
    }
    if (node.image) {
      var shot = el('div', 'shot');
      shot.style.backgroundImage = 'url("' + base + '/screen/' + encodeURIComponent(node.id) + '")';
      box.appendChild(shot);
    }
    var body = el('div', 'body');
    body.appendChild(el('span', 'kind', LABEL[node.type] || node.type));
    body.appendChild(el('strong', null, node.title || node.path || 'Etapa'));
    if (node.path) body.appendChild(el('code', null, node.path));
    if (node.planned) { body.appendChild(el('span', 'badge', 'Planejado')); }
    else {
      var line = el('div', 'num'); line.appendChild(el('b', null, fmt(node.sessions))); line.appendChild(document.createTextNode('sessões'));
      if (node.seconds) line.appendChild(document.createTextNode(' · ' + node.seconds + 's na página'));
      body.appendChild(line);
      if (node.exits && node.sessions) body.appendChild(el('span', 'exit', fmt(node.exits) + ' saíram aqui · ' + Math.round(100 * node.exits / node.sessions) + '%'));
    }
    box.appendChild(body);
    return box;
  }

  function draw(data) {
    stage.textContent = '';
    dots = [];
    var nodes = data.nodes || [];
    if (!nodes.length) { statusBox.textContent = 'Este fluxo ainda não tem etapas medidas.'; statusBox.hidden = false; return; }
    var pos = layout(nodes);
    var byId = {};
    nodes.forEach(function (n) { byId[n.id] = n; });
    var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    nodes.forEach(function (n) {
      var p = pos[n.id];
      minX = Math.min(minX, p.x); minY = Math.min(minY, p.y);
      maxX = Math.max(maxX, p.x + width(n)); maxY = Math.max(maxY, p.y + height(n));
    });
    var offX = PAD - minX, offY = PAD - minY, W = maxX - minX + PAD * 2, H = maxY - minY + PAD * 2;
    stage.style.width = W + 'px'; stage.style.height = H + 'px';
    var svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('width', W); svg.setAttribute('height', H);
    var lines = document.createElementNS(SVG, 'g'), moving = document.createElementNS(SVG, 'g');
    svg.appendChild(lines); svg.appendChild(moving);
    stage.appendChild(svg);
    var busiest = Math.max.apply(null, [1].concat((data.edges || []).map(function (e) { return e.sessions || 0; })));
    (data.edges || []).forEach(function (edge) {
      var a = byId[edge.from], b = byId[edge.to];
      if (!a || !b) return;
      var x1 = pos[a.id].x + width(a) + offX, y1 = pos[a.id].y + height(a) / 2 + offY;
      var x2 = pos[b.id].x + offX, y2 = pos[b.id].y + height(b) / 2 + offY;
      var bend = Math.max(40, Math.abs(x2 - x1) / 2);
      var path = document.createElementNS(SVG, 'path');
      path.setAttribute('d', 'M' + x1 + ',' + y1 + ' C' + (x1 + bend) + ',' + y1 + ' ' + (x2 - bend) + ',' + y2 + ' ' + x2 + ',' + y2);
      path.setAttribute('fill', 'none');
      var sessions = edge.sessions || 0;
      if (sessions > 0) {
        path.setAttribute('stroke', '#2554eb');
        path.setAttribute('stroke-opacity', '.55');
        path.setAttribute('stroke-width', (1.4 + 7 * Math.sqrt(sessions / busiest)).toFixed(2));
      } else {
        path.setAttribute('stroke', '#98a2b3');
        path.setAttribute('stroke-width', '1.4');
        path.setAttribute('stroke-dasharray', '5 5');
      }
      lines.appendChild(path);
      if (sessions <= 0) return;
      var length = path.getTotalLength();
      var count = Math.max(1, Math.min(MAX_DOTS, Math.round(MAX_DOTS * Math.sqrt(sessions / busiest))));
      for (var i = 0; i < count; i++) {
        var dot = document.createElementNS(SVG, 'circle');
        dot.setAttribute('fill', '#2554eb');
        dot.setAttribute('stroke', '#fff');
        moving.appendChild(dot);
        dots.push({node: dot, path: path, length: length, phase: (i + Math.random() * 0.6) / count, duration: Math.max(1.6, length / SPEED)});
      }
    });
    nodes.forEach(function (n) {
      stage.appendChild(card(n, {x: pos[n.id].x + offX, y: pos[n.id].y + offY}));
    });
    fit(W, H);
    statusBox.hidden = true;
    animate();
  }

  function fit(W, H) {
    var scale = Math.min(board.clientWidth / W, board.clientHeight / H, 1.2);
    var left = (board.clientWidth - W * scale) / 2, top = (board.clientHeight - H * scale) / 2;
    stage.style.transform = 'translate(' + left + 'px,' + top + 'px) scale(' + scale + ')';
    stage.dataset.size = W + ',' + H;
    // Dots keep the same size on screen whatever the zoom: about 4 px, with a white ring.
    var r = Math.min(10, 4 / scale), ring = Math.min(4, 1.5 / scale);
    dots.forEach(function (d) { d.node.setAttribute('r', r.toFixed(2)); d.node.setAttribute('stroke-width', ring.toFixed(2)); });
  }

  function animate() {
    if (frame) cancelAnimationFrame(frame);
    started = started || performance.now();
    function step(now) {
      var t = (now - started) / 1000;
      for (var i = 0; i < dots.length; i++) {
        var d = dots[i];
        var f = reduced ? d.phase : (d.phase + t / d.duration) % 1;
        var p = d.path.getPointAtLength(f * d.length);
        d.node.setAttribute('cx', p.x); d.node.setAttribute('cy', p.y);
        d.node.setAttribute('opacity', Math.min(1, f / 0.05, (1 - f) / 0.05).toFixed(2));
      }
      if (!reduced) frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step);
  }

  function kpis(data) {
    var box = document.getElementById('kpis');
    box.textContent = '';
    var t = data.totals || {};
    function add(value, label) { var k = el('span', 'kpi'); k.appendChild(el('b', null, value)); k.appendChild(document.createTextNode(label)); box.appendChild(k); }
    add(fmt(t.arrived), 'chegaram');
    if (t.pages_per_session != null) add(Number(t.pages_per_session).toLocaleString('pt-BR', {maximumFractionDigits: 1}), 'páginas por visita');
    if (t.converted) add(fmt(t.converted), 'converteram' + (t.rate != null ? ' · ' + t.rate + '%' : ''));
    add(String(data.period_days || 30), 'dias');
  }

  function load() {
    fetch(base + '/data', {credentials: 'omit', cache: 'no-store'}).then(function (response) {
      if (response.status === 404) throw new Error('gone');
      if (!response.ok) throw new Error('fail');
      return response.json();
    }).then(function (data) {
      document.getElementById('title').textContent = data.flow && data.flow.name ? data.flow.name : 'Fluxo monitorado';
      document.title = (data.flow && data.flow.name ? data.flow.name + ' · ' : '') + 'Fluxo monitorado · Super Tag';
      document.getElementById('host').textContent = data.flow ? data.flow.host : '';
      document.getElementById('updated').textContent = 'Atualizado às ' + new Date(data.generated_at || Date.now()).toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'});
      kpis(data);
      draw(data);
      setTimeout(load, REFRESH_MS);
    }).catch(function (error) {
      statusBox.hidden = false;
      if (error.message === 'gone') { statusBox.textContent = 'Este link foi desativado ou expirou.'; stage.textContent = ''; return; }
      statusBox.textContent = 'Não foi possível ler o fluxo agora. Tentando de novo…';
      setTimeout(load, 30000);
    });
  }

  window.addEventListener('resize', function () {
    var size = (stage.dataset.size || '').split(',');
    if (size.length === 2) fit(Number(size[0]), Number(size[1]));
  });
  load();
})();
