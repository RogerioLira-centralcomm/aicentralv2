/**
 * CRM v3 — comunicação em massa (fase 1: contas e pessoas de um executivo).
 *
 * Fonte: GET /crm-v3/api/comunicacao/carteira?executivo=<id>.
 * A seleção é por pessoa (Set de ids); conta e "todas" só marcam/desmarcam as pessoas elegíveis.
 * Nada é gravado nesta fase.
 */
(function () {
  'use strict';

  var API = '/crm-v3/api/comunicacao';
  var CHAVE_EXECUTIVO = 'crm_v3_comunicacao_executivo';
  var root = document.getElementById('crm-com');
  if (!root) return;

  var el = {
    executivo: document.getElementById('crm-com-executivo'),
    remetente: document.getElementById('crm-com-remetente'),
    status: document.getElementById('crm-com-status'),
    tabs: root.querySelectorAll('.crm-com-tab'),
    busca: document.getElementById('crm-com-busca'),
    classificacao: document.getElementById('crm-com-classificacao'),
    todas: document.getElementById('crm-com-todas'),
    semEmail: document.getElementById('crm-com-sem-email'),
    contas: document.getElementById('crm-com-contas'),
    contaInfo: document.getElementById('crm-com-conta-info'),
    pessoas: document.getElementById('crm-com-pessoas'),
    resumo: document.getElementById('crm-com-resumo')
  };

  var state = {
    executivo: null,
    contas: [],
    porId: {},
    tipo: 'agencia',
    busca: '',
    classificacao: '',
    semEmail: false,
    contaAtiva: null,
    selecionadas: new Set(),
    pedido: 0
  };

  function esc(valor) {
    return String(valor == null ? '' : valor).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function norm(texto) {
    return String(texto || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  }

  function status(texto, erro) {
    el.status.hidden = !texto;
    el.status.textContent = texto || '';
    el.status.classList.toggle('is-erro', !!erro);
  }

  function elegiveis(conta) {
    return conta.pessoas.filter(function (p) { return p.elegivel; });
  }

  function selecionadasDa(conta) {
    return elegiveis(conta).filter(function (p) { return state.selecionadas.has(p.id); }).length;
  }

  function visiveis() {
    var q = norm(state.busca);
    return state.contas.filter(function (c) {
      if (c.tipo !== state.tipo) return false;
      if (!state.semEmail && !c.elegiveis) return false;
      if (state.classificacao && c.classificacao !== state.classificacao) return false;
      if (q && norm(c.nome).indexOf(q) === -1 && !c.vinculados.some(function (v) { return norm(v).indexOf(q) !== -1; })) return false;
      return true;
    });
  }

  function marcarConta(conta, marcar) {
    elegiveis(conta).forEach(function (p) {
      if (marcar) state.selecionadas.add(p.id); else state.selecionadas.delete(p.id);
    });
  }

  // ------------------------------------------------------------ render

  function renderTabs() {
    var contagem = { agencia: 0, cliente: 0 };
    state.contas.forEach(function (c) { if (c.elegiveis) contagem[c.tipo] += 1; });
    el.tabs.forEach(function (tab) {
      var ativo = tab.dataset.tipo === state.tipo;
      tab.classList.toggle('is-active', ativo);
      tab.setAttribute('aria-selected', ativo ? 'true' : 'false');
      tab.querySelector('[data-count]').textContent = contagem[tab.dataset.tipo];
    });
  }

  function renderContas() {
    var lista = visiveis();
    if (!state.executivo) {
      el.contas.innerHTML = '';
      el.todas.checked = false;
      el.todas.indeterminate = false;
      return;
    }
    if (!lista.length) {
      el.contas.innerHTML = '<li class="crm-com-vazio">Nenhuma conta com esses filtros.</li>';
    } else {
      el.contas.innerHTML = lista.map(function (c) {
        var total = c.elegiveis;
        var sel = selecionadasDa(c);
        var meta = c.tipo === 'agencia'
          ? (c.vinculados.length ? c.vinculados.length + ' cliente' + (c.vinculados.length > 1 ? 's' : '') : 'sem clientes vinculados')
          : (c.vinculados.length ? 'via ' + c.vinculados.slice(0, 2).join(', ') : 'direto');
        return '<li class="crm-com-conta' + (c.id === state.contaAtiva ? ' is-ativa' : '') + (total ? '' : ' is-sem-email') +
          '" data-id="' + c.id + '">' +
          '<input type="checkbox" data-conta="' + c.id + '" aria-label="Selecionar ' + esc(c.nome) + '"' +
          (total ? '' : ' disabled') + (total && sel === total ? ' checked' : '') + '>' +
          '<div><div class="crm-com-conta-nome" title="' + esc(c.nome) + '">' + esc(c.nome) + '</div>' +
          '<div class="crm-com-conta-meta"><span class="crm-com-tag" data-classif="' + esc(c.classificacao) + '">' +
          esc(c.classificacao) + '</span> ' + esc(meta) + '</div></div>' +
          '<span class="crm-com-conta-num" title="Pessoas selecionadas / que podem receber">' +
          (total ? sel + '/' + total : 'sem e-mail') + '</span></li>';
      }).join('');
      lista.forEach(function (c) {
        var box = el.contas.querySelector('input[data-conta="' + c.id + '"]');
        var sel = selecionadasDa(c);
        if (box && sel > 0 && sel < c.elegiveis) box.indeterminate = true;
      });
    }
    var comEmail = lista.filter(function (c) { return c.elegiveis; });
    var marcadas = comEmail.filter(function (c) { return selecionadasDa(c) === c.elegiveis; }).length;
    var parciais = comEmail.some(function (c) { var s = selecionadasDa(c); return s > 0 && s < c.elegiveis; });
    el.todas.checked = comEmail.length > 0 && marcadas === comEmail.length;
    el.todas.indeterminate = !el.todas.checked && (marcadas > 0 || parciais);
    el.todas.disabled = !comEmail.length;
  }

  function renderPessoas() {
    var conta = state.porId[state.contaAtiva];
    if (!conta) {
      el.contaInfo.textContent = state.executivo ? 'Clique numa conta para ver as pessoas.' : '';
      el.pessoas.innerHTML = '';
      return;
    }
    var rotuloVinc = conta.tipo === 'agencia' ? 'Clientes da agência' : 'Agências';
    el.contaInfo.innerHTML = '<strong>' + esc(conta.nome) + '</strong> · ' +
      (conta.tipo === 'agencia' ? 'Agência' : 'Cliente final') + ' · ' + esc(conta.classificacao) +
      '<div class="crm-com-vinculados">' + esc(rotuloVinc) + ': ' +
      (conta.vinculados.length ? esc(conta.vinculados.join(', ')) : 'nenhum vinculado') + '</div>';
    if (!conta.pessoas.length) {
      el.pessoas.innerHTML = '<p class="crm-com-vazio">Nenhuma pessoa cadastrada nesta conta.</p>';
      return;
    }
    var total = conta.elegiveis;
    var sel = selecionadasDa(conta);
    el.pessoas.innerHTML = '<table class="crm-com-tabela"><thead><tr>' +
      '<th><input type="checkbox" data-todas-pessoas aria-label="Selecionar todas as pessoas da conta"' +
      (total ? '' : ' disabled') + (total && sel === total ? ' checked' : '') + '></th>' +
      '<th>Nome</th><th>E-mail</th><th>Cargo</th></tr></thead><tbody>' +
      conta.pessoas.map(function (p) {
        var motivo = p.motivo_rotulo + (p.repetido_em ? ' (já em ' + p.repetido_em + ')' : '');
        return '<tr class="' + (p.elegivel ? '' : 'is-excluida') + '">' +
          '<td><input type="checkbox" data-pessoa="' + p.id + '" aria-label="Selecionar ' + esc(p.nome) + '"' +
          (p.elegivel ? '' : ' disabled') + (p.elegivel && state.selecionadas.has(p.id) ? ' checked' : '') + '></td>' +
          '<td>' + esc(p.nome) + '</td>' +
          '<td class="crm-com-email">' + (p.email ? esc(p.email) : '—') +
          (p.elegivel ? '' : '<span class="crm-com-motivo">' + esc(motivo) + '</span>') + '</td>' +
          '<td>' + (p.cargo ? esc(p.cargo) : '—') + '</td></tr>';
      }).join('') + '</tbody></table>';
    var topo = el.pessoas.querySelector('[data-todas-pessoas]');
    if (topo && sel > 0 && sel < total) topo.indeterminate = true;
  }

  function renderResumo() {
    if (!state.executivo) { el.resumo.innerHTML = ''; return; }
    var r = { agencia: { contas: 0, pessoas: 0 }, cliente: { contas: 0, pessoas: 0 } };
    state.contas.forEach(function (c) {
      var s = selecionadasDa(c);
      if (s) { r[c.tipo].contas += 1; r[c.tipo].pessoas += s; }
    });
    el.resumo.innerHTML = '<strong>Selecionados para envio</strong><dl>' +
      '<dt>Agências</dt><dd>' + r.agencia.pessoas + ' pessoas · ' + r.agencia.contas + ' contas</dd>' +
      '<dt>Clientes finais</dt><dd>' + r.cliente.pessoas + ' pessoas · ' + r.cliente.contas + ' contas</dd>' +
      '<dt class="crm-com-total">Total</dt><dd class="crm-com-total">' + (r.agencia.pessoas + r.cliente.pessoas) +
      ' pessoas</dd></dl>';
  }

  function render() {
    renderTabs();
    renderContas();
    renderPessoas();
    renderResumo();
  }

  // ------------------------------------------------------------ dados

  function carregar(executivoId) {
    var pedido = ++state.pedido;
    state.executivo = null;
    state.contas = [];
    state.porId = {};
    state.contaAtiva = null;
    state.selecionadas = new Set();
    render();
    if (!executivoId) {
      el.remetente.textContent = 'Escolha um executivo para abrir a carteira.';
      status('');
      return;
    }
    status('Carregando carteira…');
    fetch(API + '/carteira?executivo=' + encodeURIComponent(executivoId), {
      headers: { Accept: 'application/json' },
      credentials: 'same-origin'
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (body) {
        if (!res.ok || !body.success) throw new Error(body.error || 'Falha ao carregar (HTTP ' + res.status + ').');
        return body.data;
      });
    }).then(function (data) {
      if (pedido !== state.pedido) return;
      state.executivo = data.executivo;
      state.contas = data.contas || [];
      state.contas.forEach(function (c) {
        state.porId[c.id] = c;
        marcarConta(c, true);
      });
      var primeira = visiveis()[0];
      state.contaAtiva = primeira ? primeira.id : null;
      el.remetente.textContent = 'Remetente: ' + (data.executivo.email || data.executivo.nome) +
        ' · as respostas vão para esse e-mail.';
      status('');
      render();
    }).catch(function (err) {
      if (pedido !== state.pedido) return;
      status(err.message || 'Falha ao carregar a carteira.', true);
    });
  }

  // ------------------------------------------------------------ eventos

  el.executivo.addEventListener('change', function () {
    try { localStorage.setItem(CHAVE_EXECUTIVO, el.executivo.value); } catch (e) { /* modo privado */ }
    carregar(el.executivo.value);
  });

  el.tabs.forEach(function (tab) {
    tab.addEventListener('click', function () {
      state.tipo = tab.dataset.tipo;
      var primeira = visiveis()[0];
      state.contaAtiva = primeira ? primeira.id : null;
      render();
    });
  });

  // Depois de filtrar, a coluna 2 nunca mostra uma conta que saiu da lista.
  function aposFiltro() {
    var lista = visiveis();
    var ativa = lista.some(function (c) { return c.id === state.contaAtiva; });
    if (!ativa) state.contaAtiva = lista.length ? lista[0].id : null;
    render();
  }

  el.busca.addEventListener('input', function () { state.busca = el.busca.value; aposFiltro(); });
  el.classificacao.addEventListener('change', function () { state.classificacao = el.classificacao.value; aposFiltro(); });
  el.semEmail.addEventListener('change', function () { state.semEmail = el.semEmail.checked; aposFiltro(); });

  el.todas.addEventListener('change', function () {
    var marcar = el.todas.checked;
    visiveis().forEach(function (c) { marcarConta(c, marcar); });
    render();
  });

  el.contas.addEventListener('click', function (ev) {
    var item = ev.target.closest('.crm-com-conta');
    if (!item) return;
    var id = Number(item.dataset.id);
    var box = ev.target.closest('input[data-conta]');
    if (box) {
      marcarConta(state.porId[id], box.checked);
    }
    state.contaAtiva = id;
    render();
  });

  el.pessoas.addEventListener('change', function (ev) {
    var conta = state.porId[state.contaAtiva];
    if (!conta) return;
    if (ev.target.matches('[data-todas-pessoas]')) {
      marcarConta(conta, ev.target.checked);
    } else if (ev.target.matches('[data-pessoa]')) {
      var id = Number(ev.target.dataset.pessoa);
      if (ev.target.checked) state.selecionadas.add(id); else state.selecionadas.delete(id);
    } else {
      return;
    }
    render();
  });

  // Executivo inicial: o logado (se for executivo), senão o último escolhido.
  var inicial = root.dataset.executivoInicial;
  if (!inicial) {
    try { inicial = localStorage.getItem(CHAVE_EXECUTIVO) || ''; } catch (e) { inicial = ''; }
  }
  var existe = Array.prototype.some.call(el.executivo.options, function (o) { return o.value && o.value === inicial; });
  if (inicial && existe) {
    el.executivo.value = inicial;
    carregar(inicial);
  }
})();
