// Public Ao vivo: reads the aggregate every 10 s and draws it. Text only through textContent: nothing from the
// server is parsed as HTML.
(function () {
  'use strict';
  var token = document.body.getAttribute('data-token');
  var base = '/connect/public/live/' + encodeURIComponent(token) + '/';
  var COLORS = {google: '#1570ef', meta: '#6938ef', tiktok: '#101828', linkedin: '#0a66c2', youtube: '#d92d20',
    organic: '#0e9384', direct: '#667085', social: '#dd2590', referral: '#e04f16', email: '#ca8504', whatsapp: '#15803d',
    sms: '#ca8504', campaign: '#9e77ed'};
  var color = function (origin) { return COLORS[origin] || '#7f56d9'; };
  var number = function (value) { return Number(value || 0).toLocaleString('pt-BR'); };
  var el = function (tag, attrs, text) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    if (text != null) node.textContent = text;
    return node;
  };
  var ago = function (iso) {
    var seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
    return seconds < 60 ? 'há ' + seconds + ' s' : 'há ' + Math.floor(seconds / 60) + ' min';
  };
  var seen = {};

  function render(data) {
    document.getElementById('k-active').textContent = number(data.totals.active);
    document.getElementById('k-people').textContent = number(data.totals.people);
    document.getElementById('k-signal').textContent = number(data.totals.with_signal);
    document.getElementById('k-returning').textContent = number(data.totals.returning);
    document.getElementById('k-robots').textContent = number(data.totals.robots);
    document.getElementById('updated').textContent = 'Atualizado às ' +
      new Date(data.generated_at).toLocaleTimeString('pt-BR') + ' · atualiza a cada 10 s';
    document.getElementById('expires').textContent = 'Link válido até ' + new Date(data.expires_at).toLocaleDateString('pt-BR');

    var pages = document.getElementById('pages');
    pages.replaceChildren();
    if (!data.pages.length) pages.appendChild(el('p', {class: 'empty'}, 'Ninguém online neste momento.'));
    data.pages.forEach(function (page) {
      var card = el('article', {class: 'page'});
      var shot = el('div', {class: 'shot'}, page.image_url ? '' : page.name);
      if (page.image_url) shot.style.backgroundImage = 'url("' + base + page.image_url.replace(/"/g, '') + '")';
      card.appendChild(shot);
      var body = el('div');
      body.appendChild(el('strong', {title: page.name}, page.name));
      body.appendChild(el('span', {class: 'count'}, page.people + (page.people === 1 ? ' pessoa' : ' pessoas')));
      var dots = el('span', {class: 'dots'});
      Object.keys(page.origins).forEach(function (origin) {
        for (var i = 0; i < Math.min(page.origins[origin], 30); i += 1) {
          var dot = el('i', {class: 'dot'});
          dot.style.background = color(origin);
          dots.appendChild(dot);
        }
      });
      body.appendChild(dots);
      card.appendChild(body);
      pages.appendChild(card);
    });

    var feed = document.getElementById('feed');
    var fresh = {};
    feed.replaceChildren();
    if (!data.feed.length) feed.appendChild(el('li', {class: 'empty'}, 'Nenhum sinal de conversão nos últimos 30 minutos.'));
    data.feed.forEach(function (item) {
      var key = item.at + item.kind + item.page;
      fresh[key] = true;
      var row = el('li');
      if (seen[key]) row.style.animation = 'none';
      var dot = el('i', {class: 'dot', title: item.origin_label});
      dot.style.background = color(item.origin);
      row.appendChild(dot);
      var text = el('span');
      text.appendChild(el('b', null, item.label));
      text.appendChild(document.createTextNode(' · ' + item.page + ' · ' + item.origin_label));
      row.appendChild(text);
      row.appendChild(el('small', null, ago(item.at)));
      feed.appendChild(row);
    });
    seen = fresh;

    var origins = document.getElementById('origins');
    origins.replaceChildren();
    var top = Math.max.apply(null, data.origins.map(function (row) { return row.people; }).concat([1]));
    data.origins.forEach(function (row) {
      var bar = el('div', {class: 'bar'});
      var head = el('header');
      head.appendChild(el('span', null, row.label));
      head.appendChild(el('b', null, number(row.people) + (row.active ? ' · ' + number(row.active) + ' online' : '')));
      bar.appendChild(head);
      var fill = el('i');
      fill.style.width = Math.max(4, Math.round(row.people / top * 100)) + '%';
      fill.style.background = color(row.origin);
      bar.appendChild(fill);
      origins.appendChild(bar);
    });
    if (!data.origins.length) origins.appendChild(el('p', {class: 'empty'}, 'Sem visitas nos últimos 30 minutos.'));
  }

  function load() {
    fetch(base + 'data', {credentials: 'omit', cache: 'no-store'})
      .then(function (response) {
        if (response.status === 404) throw new Error('gone');
        if (!response.ok) throw new Error('fail');
        return response.json();
      })
      .then(render)
      .catch(function (error) {
        document.getElementById('updated').textContent = error.message === 'gone'
          ? 'Este link foi desativado ou expirou.' : 'Sem conexão agora; tentando de novo…';
        if (error.message === 'gone') clearInterval(timer);
      });
  }
  var timer = setInterval(load, 10000);
  load();
}());
