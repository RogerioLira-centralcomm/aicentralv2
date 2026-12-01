/**
 * CRM v3 — comunicação em massa: contas e pessoas de um executivo, roteiro e mensagem por conta.
 *
 * Fonte: GET /crm-v3/api/comunicacao/carteira?executivo=<id>.
 * A seleção é por pessoa (Set de ids); conta e "todas" só marcam/desmarcam as pessoas elegíveis.
 *
 * Fase 2: roteiro (ficha da oferta + CTA), mensagem por conta escrita pela IA (POST /ia, uma conta por
 * chamada, 3 em paralelo) e rascunho salvo por executivo (/rascunho). Sem a migração, tudo funciona
 * menos salvar (a API responde migracao_pendente).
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
    resumo: document.getElementById('crm-com-resumo'),
    ofertaSel: document.getElementById('crm-com-oferta-sel'),
    ofertaNome: document.getElementById('crm-com-oferta-nome'),
    ofertaLink: document.getElementById('crm-com-oferta-link'),
    ofertaResumo: document.getElementById('crm-com-oferta-resumo'),
    ofertaProvas: document.getElementById('crm-com-oferta-provas'),
    cta: document.getElementById('crm-com-cta'),
    salvarOferta: document.getElementById('crm-com-salvar-oferta'),
    gerar: document.getElementById('crm-com-gerar'),
    progresso: document.getElementById('crm-com-progresso'),
    migracao: document.getElementById('crm-com-migracao'),
    mensagem: document.getElementById('crm-com-mensagem'),
    estado: document.getElementById('crm-com-estado'),
    roteiro: document.getElementById('crm-com-roteiro'),
    roteiroToggle: document.getElementById('crm-com-roteiro-toggle'),
    roteiroResumo: document.getElementById('crm-com-roteiro-resumo'),
    msgConta: document.getElementById('crm-com-msg-conta'),
    painelTabs: root.querySelectorAll('[data-painel-tab]'),
    painelPontos: root.querySelectorAll('[data-painel-ponto]')
  };

  var MAX_PALAVRAS = 150;
  var PARAGRAFOS = 4;
  var PARALELO = 3;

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
    pedido: 0,
    mensagens: {},
    rascunhoId: null,
    migracaoPendente: false,
    ofertas: [],
    gerandoTudo: false,
    timers: {},
    estado: '',
    modoMsg: 'editar',
    roteiroAberto: true
  };

  var ROTULO_ESTADO = { pronta: 'Prontas', revisar: 'Revisar', erro: 'Erro', sem: 'Sem mensagem', gerando: 'Escrevendo' };

  function esc(valor) {
    return String(valor == null ? '' : valor).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function norm(texto) {
    return String(texto || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  }

  // fetch rejeita com TypeError ("Failed to fetch") quando o servidor não responde.
  function textoErro(err, padrao) {
    if (err instanceof TypeError) return 'Sem conexão com o servidor. Verifique a rede e recarregue a página.';
    return (err && err.message) || padrao || 'Algo deu errado.';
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

  // Estado da mensagem de uma conta selecionada: pronta | revisar | erro | sem | gerando ('' = fora do envio).
  function estadoConta(c) {
    if (!selecionadasDa(c)) return '';
    var m = state.mensagens[c.id];
    if (m && m.gerando) return 'gerando';
    if (m && m.status_ia === 'erro') return 'erro';
    if (!m || !m.corpo) return 'sem';
    return m.status_ia === 'revisar' ? 'revisar' : 'pronta';
  }

  function passaFiltros(c, ignorarTipo) {
    var q = norm(state.busca);
    if (!ignorarTipo && c.tipo !== state.tipo) return false;
    if (!state.semEmail && !c.elegiveis) return false;
    if (state.classificacao && c.classificacao !== state.classificacao) return false;
    if (state.estado && estadoConta(c) !== state.estado) return false;
    if (q && norm(c.nome).indexOf(q) === -1 && !c.vinculados.some(function (v) { return norm(v).indexOf(q) !== -1; })) return false;
    return true;
  }

  function visiveis() {
    return state.contas.filter(function (c) { return passaFiltros(c, false); });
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
          '" data-id="' + c.id + '" tabindex="0"' + (c.id === state.contaAtiva ? ' aria-current="true"' : '') + '>' +
          '<input type="checkbox" data-conta="' + c.id + '" aria-label="Selecionar ' + esc(c.nome) + '"' +
          (total ? '' : ' disabled') + (total && sel === total ? ' checked' : '') + '>' +
          '<div style="min-width:0"><div class="crm-com-conta-nome" title="' + esc(c.nome) + '"><span>' + esc(c.nome) + '</span>' +
          '<span class="crm-com-ponto ' + pontoClasse(c.id) + '" data-ponto="' + c.id + '" title="' + esc(ROTULO_ESTADO[estadoConta(c)] || '') + '"></span></div>' +
          '<div class="crm-com-conta-meta" title="' + esc(meta) + '"><span class="crm-com-tag" data-classif="' + esc(c.classificacao) + '">' +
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
      el.msgConta.textContent = '';
      el.pessoas.innerHTML = '';
      return;
    }
    var rotuloVinc = conta.tipo === 'agencia' ? 'Clientes da agência' : 'Agências';
    el.contaInfo.innerHTML = '<strong>' + esc(conta.nome) + '</strong> · ' +
      (conta.tipo === 'agencia' ? 'Agência' : 'Cliente final') + ' · ' + esc(conta.classificacao) +
      '<div class="crm-com-vinculados" title="' + esc(conta.vinculados.join(', ')) + '">' + esc(rotuloVinc) + ': ' +
      (conta.vinculados.length ? esc(conta.vinculados.join(', ')) : 'nenhum vinculado') + '</div>';
    if (!conta.pessoas.length) {
      el.pessoas.innerHTML = '<p class="crm-com-vazio">Nenhuma pessoa cadastrada nesta conta.</p>';
      return;
    }
    var total = conta.elegiveis;
    var sel = selecionadasDa(conta);
    el.pessoas.innerHTML = '<table class="crm-com-tabela"><colgroup><col class="c-check"><col><col class="c-email"></colgroup><thead><tr>' +
      '<th><input type="checkbox" data-todas-pessoas aria-label="Selecionar todas as pessoas da conta"' +
      (total ? '' : ' disabled') + (total && sel === total ? ' checked' : '') + '></th>' +
      '<th>Pessoa</th><th>E-mail</th></tr></thead><tbody>' +
      conta.pessoas.map(function (p) {
        var motivo = p.motivo_rotulo + (p.repetido_em ? ' (já em ' + p.repetido_em + ')' : '');
        return '<tr class="' + (p.elegivel ? '' : 'is-excluida') + '">' +
          '<td><input type="checkbox" data-pessoa="' + p.id + '" aria-label="Selecionar ' + esc(p.nome) + '"' +
          (p.elegivel ? '' : ' disabled') + (p.elegivel && state.selecionadas.has(p.id) ? ' checked' : '') + '></td>' +
          '<td title="' + esc(p.nome + (p.cargo ? ' — ' + p.cargo : '')) + '"><span class="crm-com-pessoa-nome">' + esc(p.nome) + '</span>' +
          '<span class="crm-com-pessoa-cargo">' + (p.cargo ? esc(p.cargo) : 'sem cargo') + '</span></td>' +
          '<td class="crm-com-email" title="' + esc(p.email) + '"><span class="crm-com-email-txt">' + (p.email ? esc(p.email) : '—') + '</span>' +
          (p.elegivel ? '' : '<span class="crm-com-motivo" title="' + esc(motivo) + '">' + esc(motivo) + '</span>') + '</td></tr>';
      }).join('') + '</tbody></table>';
    var topo = el.pessoas.querySelector('[data-todas-pessoas]');
    if (topo && sel > 0 && sel < total) topo.indeterminate = true;
  }

  function renderResumo() {
    if (!state.executivo) { el.resumo.innerHTML = ''; return; }
    var r = { agencia: { contas: 0, pessoas: 0 }, cliente: { contas: 0, pessoas: 0 } };
    var n = { pronta: 0, revisar: 0, erro: 0, sem: 0, gerando: 0 };
    state.contas.forEach(function (c) {
      var s = selecionadasDa(c);
      if (s) { r[c.tipo].contas += 1; r[c.tipo].pessoas += s; }
      var e = estadoConta(c);
      if (e) n[e] += 1;
    });
    var classe = { pronta: 'is-ok', revisar: 'is-revisar', erro: 'is-erro', sem: 'is-vazio', gerando: 'is-gerando' };
    var itens = ['pronta', 'revisar', 'erro', 'sem'].concat(n.gerando ? ['gerando'] : []).map(function (k) {
      var filtravel = k !== 'gerando';
      return '<li><button type="button"' + (filtravel ? ' data-filtro-estado="' + k + '"' : ' disabled') +
        ' aria-pressed="' + (state.estado === k ? 'true' : 'false') + '"><i class="crm-com-ponto ' + classe[k] + '"></i>' +
        esc(ROTULO_ESTADO[k]) + '<b>' + n[k] + '</b></button></li>';
    }).join('');
    el.resumo.innerHTML =
      '<div><h3>Mensagens por conta</h3><ul class="crm-com-prontidao">' + itens + '</ul></div>' +
      '<div><h3>Selecionados para envio</h3><dl>' +
      '<dt>Agências</dt><dd>' + r.agencia.pessoas + ' pessoas<small>' + r.agencia.contas + ' contas</small></dd>' +
      '<dt>Clientes finais</dt><dd>' + r.cliente.pessoas + ' pessoas<small>' + r.cliente.contas + ' contas</small></dd>' +
      '<dt class="crm-com-total">Total</dt><dd class="crm-com-total">' + (r.agencia.pessoas + r.cliente.pessoas) +
      ' pessoas</dd></dl></div>' +
      '<p class="crm-com-nota">O envio e os resultados (abertura, clique, resposta) entram aqui na próxima fase.</p>';
  }

  function renderPainel() {
    root.dataset.painel = state.painel || 'pessoas';
    el.painelTabs.forEach(function (b) { b.setAttribute('aria-selected', b.dataset.painelTab === root.dataset.painel ? 'true' : 'false'); });
    var classe = state.contaAtiva != null ? pontoClasse(state.contaAtiva) : '';
    el.painelPontos.forEach(function (p) { p.className = 'crm-com-ponto ' + classe; });
  }

  function atualizarRoteiro() {
    var o = ofertaAtual();
    var cta = el.cta.value.trim();
    el.roteiroResumo.textContent = ofertaPronta()
      ? o.nome + (cta ? ' · CTA: ' + cta : '')
      : 'Incompleto: falta o nome da oferta e o que ela é (ou os dados).';
    el.roteiro.classList.toggle('is-recolhido', !state.roteiroAberto);
    el.roteiroToggle.textContent = state.roteiroAberto ? 'Recolher' : 'Editar roteiro';
    el.roteiroToggle.setAttribute('aria-expanded', state.roteiroAberto ? 'true' : 'false');
  }

  function render() {
    renderTabs();
    renderContas();
    renderPessoas();
    renderMensagem();
    renderResumo();
    renderPainel();
    atualizarBotaoGerar();
    atualizarRoteiro();
  }

  // ------------------------------------------------------------ dados

  function carregar(executivoId) {
    var pedido = ++state.pedido;
    state.executivo = null;
    state.contas = [];
    state.porId = {};
    state.contaAtiva = null;
    state.selecionadas = new Set();
    // Saves pendentes são do executivo anterior: não podem cair no rascunho do próximo.
    Object.keys(state.timers).forEach(function (k) { clearTimeout(state.timers[k]); });
    state.timers = {};
    state.mensagens = {};
    state.rascunhoId = null;
    state.gerandoTudo = false;
    el.progresso.textContent = '';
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
      return carregarRascunho(pedido);
    }).catch(function (err) {
      if (pedido !== state.pedido) return;
      status(textoErro(err, 'Falha ao carregar a carteira.'), true);
    });
  }

  // ------------------------------------------------------------ fase 2: roteiro, IA e rascunho

  function api(caminho, opts) {
    opts = opts || {};
    return fetch(API + caminho, {
      method: opts.method || 'GET',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      credentials: 'same-origin',
      body: opts.body ? JSON.stringify(opts.body) : undefined
    }).catch(function (err) {
      throw new Error(textoErro(err));
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (body) {
        if (body.migracao_pendente) marcarMigracaoPendente();
        if (!res.ok || !body.success) {
          var erro = new Error(body.error || 'Falha (HTTP ' + res.status + ').');
          erro.migracaoPendente = !!body.migracao_pendente;
          throw erro;
        }
        return body;
      });
    });
  }

  function marcarMigracaoPendente() {
    state.migracaoPendente = true;
    el.migracao.hidden = false;
    el.salvarOferta.disabled = true;
  }

  function pontoClasse(id) {
    var c = state.porId[id];
    var e = c ? estadoConta(c) : '';
    return { pronta: 'is-ok', revisar: 'is-revisar', erro: 'is-erro', sem: 'is-vazio', gerando: 'is-gerando' }[e] || '';
  }

  function ofertaAtual() {
    return {
      nome: el.ofertaNome.value.trim(),
      resumo: el.ofertaResumo.value.trim(),
      provas: el.ofertaProvas.value.trim(),
      link: el.ofertaLink.value.trim()
    };
  }

  function ofertaPronta() {
    var o = ofertaAtual();
    return !!(o.nome && (o.resumo || o.provas));
  }

  function contasParaGerar() {
    return state.contas.filter(function (c) {
      var m = state.mensagens[c.id];
      return selecionadasDa(c) > 0 && (!m || m.status_ia === 'erro' || m.status_ia === 'pendente') && !(m && m.gerando);
    });
  }

  function atualizarBotaoGerar() {
    var n = state.executivo ? contasParaGerar().length : 0;
    el.gerar.disabled = state.gerandoTudo || !n || !ofertaPronta();
    el.gerar.textContent = state.gerandoTudo ? 'Gerando…' : (n ? 'Gerar mensagens (' + n + ' contas)' : 'Gerar mensagens');
  }

  // Mesma regra do servidor: a linha '{primeiro_nome},' é saudação e não conta como parágrafo nem palavra.
  function contagem(corpo) {
    var blocos = String(corpo || '').split(/\n\s*\n/).map(function (p) { return p.trim(); }).filter(Boolean);
    if (blocos.length && blocos[0].indexOf('{primeiro_nome}') !== -1 &&
        (blocos[0].match(/[\p{L}\p{N}_{}]+/gu) || []).length <= 3) {
      blocos = blocos.slice(1);
    }
    var palavras = (blocos.join('\n').match(/[\p{L}\p{N}_{}@./%-]+/gu) || []).length;
    return { palavras: palavras, paragrafos: blocos.length };
  }

  function checarLocal(assunto, corpo) {
    var avisos = [];
    var c = contagem(corpo);
    if (!String(assunto || '').trim()) avisos.push('Falta o assunto.');
    if (c.palavras > MAX_PALAVRAS) avisos.push('Tem ' + c.palavras + ' palavras; o máximo é ' + MAX_PALAVRAS + '.');
    if (c.paragrafos !== PARAGRAFOS) avisos.push('Tem ' + c.paragrafos + ' parágrafos; precisam ser ' + PARAGRAFOS + '.');
    var vars = (String(assunto) + '\n' + String(corpo)).match(/\{[^{}\s]{1,40}\}/g) || [];
    var outras = vars.filter(function (v) { return v !== '{primeiro_nome}'; });
    if (outras.length) avisos.push('Variável desconhecida: ' + outras.join(', ') + '. Só vale {primeiro_nome}.');
    return avisos;
  }

  function primeiroNome(conta) {
    var p = elegiveis(conta).filter(function (x) { return state.selecionadas.has(x.id); })[0] || elegiveis(conta)[0];
    return p ? p.nome.split(/\s+/)[0] : 'Nome';
  }

  function renderContadores(m) {
    var c = contagem(m.corpo);
    var box = el.mensagem.querySelector('[data-contadores]');
    if (!box) return;
    box.innerHTML = '<span class="' + (c.palavras > MAX_PALAVRAS ? 'is-fora' : '') + '">' + c.palavras + '/' + MAX_PALAVRAS +
      ' palavras</span><span class="' + (c.paragrafos !== PARAGRAFOS ? 'is-fora' : '') + '">' + c.paragrafos + '/' +
      PARAGRAFOS + ' parágrafos</span>';
  }

  function renderPrevia(conta, m) {
    var box = el.mensagem.querySelector('[data-previa]');
    if (!box) return;
    var nome = primeiroNome(conta);
    box.innerHTML = '<div class="crm-com-previa-assunto">' + esc(m.assunto || '(sem assunto)') + '</div>' +
      esc(String(m.corpo || '').split('{primeiro_nome}').join(nome));
  }

  // Ordem de revisão: contas selecionadas que passam nos filtros (das duas abas), agências primeiro.
  function ordemRevisao() {
    return state.contas.filter(function (c) { return selecionadasDa(c) && passaFiltros(c, true); })
      .sort(function (a, b) { return (a.tipo === b.tipo ? 0 : (a.tipo === 'agencia' ? -1 : 1)); });
  }

  function proximaPendente() {
    var ordem = ordemRevisao();
    var i = ordem.findIndex(function (c) { return c.id === state.contaAtiva; });
    for (var k = 1; k <= ordem.length; k += 1) {
      var c = ordem[(i + k + ordem.length) % ordem.length];
      if (['sem', 'revisar', 'erro'].indexOf(estadoConta(c)) !== -1 && c.id !== state.contaAtiva) return c;
    }
    return null;
  }

  function abrirConta(id) {
    var c = state.porId[id];
    if (!c) return;
    state.tipo = c.tipo;
    state.contaAtiva = id;
    render();
    var item = el.contas.querySelector('[data-id="' + id + '"]');
    if (item) item.scrollIntoView({ block: 'nearest' });
  }

  function renderMensagem() {
    var conta = state.porId[state.contaAtiva];
    if (!state.executivo || !conta) {
      el.msgConta.textContent = '';
      el.mensagem.innerHTML = '<p class="crm-com-vazio">' +
        (state.executivo ? 'Clique numa conta.' : 'Escolha um executivo.') + '</p>';
      return;
    }
    el.msgConta.textContent = '— ' + conta.nome;
    // No modo abas o título da coluna some: o nome da conta vai no topo da mensagem.
    var nomeCompacto = '<strong class="crm-com-so-compacto" title="' + esc(conta.nome) + '">' + esc(conta.nome) + '</strong>';
    var m = state.mensagens[conta.id];
    var bloqueado = (m && m.gerando) || !ofertaPronta();
    var dis = bloqueado ? ' disabled' : '';
    var titulo = !ofertaPronta() ? ' title="Preencha o roteiro primeiro"' : '';
    var proxima = proximaPendente();
    var ordem = ordemRevisao();
    var pos = ordem.findIndex(function (c) { return c.id === conta.id; });
    var nav = '<div class="crm-com-msg-nav">' + (pos >= 0 ? (pos + 1) + ' de ' + ordem.length : '') +
      '<button type="button" class="crm-com-btn crm-com-btn-sm" data-ir="' + (proxima ? proxima.id : '') + '"' +
      (proxima ? '' : ' disabled') + '>Próxima pendente →</button></div>';

    if (!selecionadasDa(conta)) {
      el.mensagem.innerHTML = nomeCompacto + '<div class="crm-com-msg-topo">' + nav + '</div>' +
        '<p class="crm-com-vazio">Nenhuma pessoa selecionada nesta conta: ela não entra no envio.</p>';
      return;
    }
    if (m && m.gerando && !m.corpo) {
      el.mensagem.innerHTML = nomeCompacto + '<div class="crm-com-msg-topo"><span class="crm-com-tag">Escrevendo…</span>' + nav + '</div>' +
        '<p class="crm-com-vazio">A IA está escrevendo a mensagem de ' + esc(conta.nome) + '.</p>';
      return;
    }
    if (!m || !m.corpo) {
      var motivo = m && (m.erro || (m.status_ia === 'erro' && ((m.avisos || [])[0] || 'o motivo não ficou registrado.')));
      el.mensagem.innerHTML = nomeCompacto + '<div class="crm-com-msg-topo">' +
        (motivo ? '<span class="crm-com-tag" data-status="erro">Erro</span>' : '') + nav + '</div>' +
        (motivo ? '<p class="crm-com-erro">A IA não conseguiu escrever: ' + esc(motivo) + '</p>'
                : '<p class="crm-com-vazio">Sem mensagem ainda para ' + esc(conta.nome) + '.</p>') +
        '<div class="crm-com-msg-acoes"><button type="button" class="crm-com-btn crm-com-btn-primario crm-com-btn-sm" data-acao="escrever"' +
        dis + titulo + '>' + (motivo ? 'Tentar de novo' : 'Escrever esta conta') + '</button></div>';
      return;
    }
    var rotulo = { ok: 'Pronta', revisar: 'Revisar', erro: 'Erro', pendente: 'Pendente' }[m.status_ia] || '';
    var editar = state.modoMsg !== 'previa';
    el.mensagem.innerHTML = nomeCompacto +
      '<div class="crm-com-msg-topo"><span class="crm-com-tag" data-status="' + esc(m.status_ia) + '">' + esc(rotulo) + '</span>' +
      (m.editado_manual ? '<span class="crm-com-sub">editada à mão</span>' : '') +
      (m.gerando ? '<span class="crm-com-sub">IA trabalhando…</span>' : '') + nav + '</div>' +
      '<ul class="crm-com-avisos" data-avisos>' + (m.avisos || []).map(function (a) { return '<li>' + esc(a) + '</li>'; }).join('') + '</ul>' +
      '<div class="crm-com-msg-topo"><div class="crm-com-segmento" role="group" aria-label="Modo">' +
      '<button type="button" data-modo="editar" aria-pressed="' + editar + '">Editar</button>' +
      '<button type="button" data-modo="previa" aria-pressed="' + !editar + '">Prévia para ' + esc(primeiroNome(conta)) + '</button></div>' +
      '<div class="crm-com-contadores" data-contadores style="margin-left:auto"></div></div>' +
      (editar
        ? '<label class="crm-com-field"><span>Assunto</span>' +
          '<input class="crm-com-input" data-campo="assunto" maxlength="300" value="' + esc(m.assunto) + '"' + (m.gerando ? ' disabled' : '') + '></label>' +
          '<label class="crm-com-field" style="flex:1"><span>Corpo</span>' +
          '<textarea class="crm-com-input" data-campo="corpo" rows="14"' + (m.gerando ? ' disabled' : '') + '>' + esc(m.corpo) + '</textarea></label>' +
          '<div class="crm-com-dica">Linha {primeiro_nome}, e depois 4 parágrafos, até 150 palavras. A saudação não conta.</div>'
        : '<div class="crm-com-previa" data-previa></div>') +
      '<div class="crm-com-msg-acoes">' +
      '<button type="button" class="crm-com-btn crm-com-btn-sm" data-acao="escrever"' + dis + titulo + '>Escrever de novo</button>' +
      '<button type="button" class="crm-com-btn crm-com-btn-sm" data-acao="melhorar"' + dis + titulo + '>Melhorar</button>' +
      '<button type="button" class="crm-com-btn crm-com-btn-sm" data-acao="corrigir"' + dis + titulo + '>Corrigir</button></div>';
    renderContadores(m);
    renderPrevia(conta, m);
  }

  function atualizarPonto(id) {
    var ponto = el.contas.querySelector('[data-ponto="' + id + '"]');
    if (ponto) ponto.className = 'crm-com-ponto ' + pontoClasse(id);
    renderResumo();
    renderPainel();
    atualizarBotaoGerar();
  }

  function salvarConta(id) {
    var conta = state.porId[id];
    var m = state.mensagens[id];
    if (!state.rascunhoId || state.migracaoPendente || !conta || !m || m.gerando) return Promise.resolve();
    var executivoId = state.executivo && state.executivo.id;
    return api('/rascunho/' + state.rascunhoId + '/contas/' + id, {
      method: 'PUT',
      body: {
        segmento: conta.tipo,
        assunto: m.assunto || '',
        corpo: m.corpo || '',
        status_ia: m.status_ia || 'pendente',
        avisos: m.avisos || [],
        editado_manual: !!m.editado_manual,
        selecionados: elegiveis(conta).filter(function (p) { return state.selecionadas.has(p.id); }).map(function (p) { return p.id; })
      }
    }).catch(function (err) {
      if (!err.migracaoPendente && state.executivo && state.executivo.id === executivoId) {
        status('Não foi possível salvar o rascunho de ' + conta.nome + ': ' + err.message, true);
      }
    });
  }

  function agendarSalvar(id) {
    if (!state.mensagens[id]) return;
    clearTimeout(state.timers[id]);
    state.timers[id] = setTimeout(function () { salvarConta(id); }, 800);
  }

  function mostrarStatus(id) {
    atualizarPonto(id);
    if (state.contaAtiva !== id) return;
    var m = state.mensagens[id];
    var lista = el.mensagem.querySelector('[data-avisos]');
    if (lista) lista.innerHTML = (m.avisos || []).map(function (a) { return '<li>' + esc(a) + '</li>'; }).join('');
    var tag = el.mensagem.querySelector('[data-status]');
    if (tag) { tag.dataset.status = m.status_ia; tag.textContent = m.status_ia === 'ok' ? 'Pronta' : 'Revisar'; }
  }

  // Texto editado à mão passa pelas mesmas regras do servidor (números da ficha, apresentação, saudação extra).
  // Sem ficha preenchida, ficam só as checagens locais. Depois salva no rascunho.
  function agendarValidar(id) {
    clearTimeout(state.timers['v' + id]);
    state.timers['v' + id] = setTimeout(function () {
      var m = state.mensagens[id];
      if (!m) return;
      var enviado = { assunto: m.assunto, corpo: m.corpo };
      var pedido = state.pedido;
      var validacao = ofertaPronta() ? api('/validar', {
        method: 'POST',
        body: { executivo: state.executivo.id, id_cliente: id, oferta: ofertaAtual(), cta: el.cta.value.trim(),
                assunto: enviado.assunto, corpo: enviado.corpo }
      }).then(function (body) {
        var atual = state.mensagens[id];
        if (pedido !== state.pedido || !atual || atual.assunto !== enviado.assunto || atual.corpo !== enviado.corpo) return;
        atual.status_ia = body.data.status_ia;
        atual.avisos = body.data.avisos;
        mostrarStatus(id);
      }).catch(function () { /* fica a checagem local */ }) : Promise.resolve();
      validacao.then(function () { if (pedido === state.pedido) salvarConta(id); });
    }, 800);
  }

  function garantirRascunho() {
    if (state.migracaoPendente) return Promise.resolve(null);
    return api('/rascunho', {
      method: 'POST',
      body: {
        id: state.rascunhoId,
        executivo: state.executivo.id,
        id_oferta: el.ofertaSel.value || null,
        oferta: ofertaAtual(),
        cta: el.cta.value.trim()
      }
    }).then(function (body) {
      state.rascunhoId = body.data.id;
      return state.rascunhoId;
    }).catch(function (err) {
      if (err.migracaoPendente) return null;
      throw err;
    });
  }

  function gerarConta(id, acao) {
    var conta = state.porId[id];
    var anterior = state.mensagens[id] || {};
    var executivoId = state.executivo.id;
    var pedido = state.pedido;
    state.mensagens[id] = Object.assign({}, anterior, { gerando: true, erro: '' });
    atualizarPonto(id);
    if (state.contaAtiva === id) renderMensagem();
    return api('/ia', {
      method: 'POST',
      body: {
        executivo: executivoId,
        id_cliente: id,
        oferta: ofertaAtual(),
        cta: el.cta.value.trim(),
        acao: acao || 'escrever',
        assunto: anterior.assunto || '',
        corpo: anterior.corpo || ''
      }
    }).then(function (body) {
      if (pedido !== state.pedido) return;
      var d = body.data;
      state.mensagens[id] = {
        assunto: d.assunto, corpo: d.corpo, status_ia: d.status_ia, avisos: d.avisos || [],
        editado_manual: false, gerando: false
      };
    }).catch(function (err) {
      if (pedido !== state.pedido) return;
      var motivo = textoErro(err, 'A IA falhou.');
      state.mensagens[id] = Object.assign({}, anterior, {
        gerando: false,
        status_ia: anterior.corpo ? anterior.status_ia : 'erro',
        avisos: anterior.corpo ? (anterior.avisos || []) : [motivo],
        erro: motivo
      });
      if (anterior.corpo) status(conta.nome + ': ' + motivo, true);
    }).then(function () {
      if (pedido !== state.pedido) return;
      atualizarPonto(id);
      if (state.contaAtiva === id) renderMensagem();
      atualizarBotaoGerar();
      return salvarConta(id);
    });
  }

  function gerarTodas() {
    var fila = contasParaGerar().map(function (c) { return c.id; });
    if (!fila.length || !ofertaPronta()) return;
    var pedido = state.pedido;
    var total = fila.length;
    var feitas = 0;
    state.gerandoTudo = true;
    state.roteiroAberto = false;
    atualizarRoteiro();
    atualizarBotaoGerar();
    status('');
    el.progresso.textContent = 'Escrevendo 0 de ' + total + '…';
    garantirRascunho().then(function () {
      function proxima() {
        if (pedido !== state.pedido || !fila.length) return Promise.resolve();
        var id = fila.shift();
        var m = state.mensagens[id];
        // Mexida durante o lote (escrita à mão ou pela conta): não sobrescreve.
        if (m && (m.gerando || (m.corpo && m.status_ia !== 'erro'))) { feitas += 1; return proxima(); }
        return gerarConta(id, 'escrever').then(function () {
          feitas += 1;
          if (pedido === state.pedido) el.progresso.textContent = 'Escrevendo ' + feitas + ' de ' + total + '…';
          return proxima();
        });
      }
      var trabalhadores = [];
      for (var i = 0; i < Math.min(PARALELO, fila.length); i += 1) trabalhadores.push(proxima());
      return Promise.all(trabalhadores);
    }).then(function () {
      if (pedido !== state.pedido) return;
      var revisar = state.contas.filter(function (c) { var m = state.mensagens[c.id]; return m && m.status_ia === 'revisar'; }).length;
      var erros = state.contas.filter(function (c) { var m = state.mensagens[c.id]; return m && m.status_ia === 'erro'; }).length;
      el.progresso.textContent = feitas + ' mensagens escritas' + (revisar ? ' · ' + revisar + ' para revisar' : '') +
        (erros ? ' · ' + erros + ' com erro' : '') + '.';
    }).catch(function (err) {
      if (pedido === state.pedido) status(textoErro(err, 'Falha ao gerar.'), true);
    }).then(function () {
      state.gerandoTudo = false;
      atualizarBotaoGerar();
    });
  }

  function aplicarOferta(o) {
    el.ofertaNome.value = (o && o.nome) || '';
    el.ofertaResumo.value = (o && o.resumo) || '';
    el.ofertaProvas.value = (o && o.provas) || '';
    el.ofertaLink.value = (o && o.link) || '';
  }

  function renderOfertas(selecionada) {
    el.ofertaSel.innerHTML = '<option value="">Nova oferta…</option>' + state.ofertas.map(function (o) {
      return '<option value="' + o.id + '">' + esc(o.nome) + '</option>';
    }).join('');
    if (selecionada) el.ofertaSel.value = String(selecionada);
  }

  function carregarOfertas() {
    return api('/ofertas').then(function (body) {
      state.ofertas = body.data || [];
      renderOfertas(el.ofertaSel.value);
    }).catch(function () { /* sem fichas, o roteiro continua editável */ });
  }

  function carregarRascunho(pedido) {
    return api('/rascunho?executivo=' + encodeURIComponent(state.executivo.id)).then(function (body) {
      if (pedido !== state.pedido || !body.data) return;
      var r = body.data;
      state.rascunhoId = r.id;
      aplicarOferta(r.oferta || {});
      el.cta.value = r.cta || '';
      if (r.id_oferta && state.ofertas.some(function (o) { return o.id === r.id_oferta; })) el.ofertaSel.value = String(r.id_oferta);
      (r.contas || []).forEach(function (rc) {
        var conta = state.porId[rc.id_cliente];
        if (!conta) return;
        var salvos = new Set(rc.selecionados || []);
        elegiveis(conta).forEach(function (p) {
          if (salvos.has(p.id)) state.selecionadas.add(p.id); else state.selecionadas.delete(p.id);
        });
        state.mensagens[rc.id_cliente] = {
          assunto: rc.assunto, corpo: rc.corpo, status_ia: rc.status_ia, avisos: rc.avisos || [],
          editado_manual: rc.editado_manual, gerando: false
        };
      });
      el.progresso.textContent = (r.contas || []).length ? 'Rascunho de ' + r.atualizado_em.replace('T', ' ') + ' carregado.' : '';
      if (ofertaPronta()) state.roteiroAberto = false;
      render();
    }).catch(function () { /* sem rascunho salvo */ });
  }

  el.mensagem.addEventListener('input', function (ev) {
    var campo = ev.target.dataset && ev.target.dataset.campo;
    var id = state.contaAtiva;
    var m = state.mensagens[id];
    if (!campo || !m) return;
    m[campo] = ev.target.value;
    m.editado_manual = true;
    m.avisos = checarLocal(m.assunto, m.corpo);
    m.status_ia = m.avisos.length ? 'revisar' : 'ok';
    var lista = el.mensagem.querySelector('[data-avisos]');
    if (lista) lista.innerHTML = m.avisos.map(function (a) { return '<li>' + esc(a) + '</li>'; }).join('');
    var tag = el.mensagem.querySelector('[data-status]');
    if (tag) { tag.dataset.status = m.status_ia; tag.textContent = m.status_ia === 'ok' ? 'Pronta' : 'Revisar'; }
    renderContadores(m);
    atualizarPonto(id);
    agendarValidar(id);
  });

  el.mensagem.addEventListener('click', function (ev) {
    var modo = ev.target.closest('[data-modo]');
    if (modo) { state.modoMsg = modo.dataset.modo; renderMensagem(); return; }
    var ir = ev.target.closest('[data-ir]');
    if (ir) { if (ir.dataset.ir) abrirConta(Number(ir.dataset.ir)); return; }
    var botao = ev.target.closest('[data-acao]');
    if (!botao || botao.disabled || state.contaAtiva == null) return;
    var id = state.contaAtiva;
    var acao = botao.dataset.acao;
    status('');
    (state.rascunhoId || state.migracaoPendente ? Promise.resolve() : garantirRascunho())
      .catch(function (err) { status(err.message, true); })
      .then(function () { return gerarConta(id, acao); });
  });

  el.gerar.addEventListener('click', gerarTodas);

  [el.ofertaNome, el.ofertaResumo, el.ofertaProvas, el.ofertaLink, el.cta].forEach(function (campo) {
    campo.addEventListener('input', function () {
      atualizarBotaoGerar();
      atualizarRoteiro();
      // Roteiro já tem rascunho: guarda a versão nova sem esperar a próxima geração.
      clearTimeout(state.timers.roteiro);
      if (state.rascunhoId && ofertaPronta()) {
        state.timers.roteiro = setTimeout(function () { garantirRascunho().catch(function () {}); }, 1000);
      }
      if (state.contaAtiva != null) {
        el.mensagem.querySelectorAll('[data-acao]').forEach(function (b) {
          var m = state.mensagens[state.contaAtiva];
          b.disabled = (m && m.gerando) || !ofertaPronta();
        });
      }
    });
  });

  el.ofertaSel.addEventListener('change', function () {
    var o = state.ofertas.filter(function (x) { return String(x.id) === el.ofertaSel.value; })[0];
    if (!o) return; // "Nova oferta…" só desvincula a ficha; o que está digitado fica.
    aplicarOferta(o);
    render();
  });

  el.salvarOferta.addEventListener('click', function () {
    if (!ofertaPronta()) { status('Preencha o nome e o que é a oferta (ou os dados) antes de salvar.', true); return; }
    el.salvarOferta.disabled = true;
    api('/ofertas', { method: 'POST', body: ofertaAtual() }).then(function (body) {
      var salva = body.data;
      state.ofertas = state.ofertas.filter(function (o) { return o.id !== salva.id; }).concat([salva])
        .sort(function (a, b) { return norm(a.nome).localeCompare(norm(b.nome)); });
      renderOfertas(salva.id);
      status('Ficha "' + salva.nome + '" salva.');
    }).catch(function (err) {
      status(err.message, true);
    }).then(function () {
      el.salvarOferta.disabled = state.migracaoPendente;
    });
  });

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
  el.estado.addEventListener('change', function () { state.estado = el.estado.value; aposFiltro(); });

  el.resumo.addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-filtro-estado]');
    if (!b) return;
    state.estado = state.estado === b.dataset.filtroEstado ? '' : b.dataset.filtroEstado;
    el.estado.value = state.estado;
    // Se a aba atual não tem conta nesse estado, vai para a outra.
    if (!visiveis().length) state.tipo = state.tipo === 'agencia' ? 'cliente' : 'agencia';
    aposFiltro();
  });

  el.roteiroToggle.addEventListener('click', function () {
    state.roteiroAberto = !state.roteiroAberto;
    atualizarRoteiro();
    if (state.roteiroAberto) el.ofertaNome.focus();
  });

  el.painelTabs.forEach(function (b) {
    b.addEventListener('click', function () { state.painel = b.dataset.painelTab; renderPainel(); });
  });

  el.contas.addEventListener('keydown', function (ev) {
    if ((ev.key !== 'Enter' && ev.key !== ' ') || ev.target.matches('input')) return;
    var item = ev.target.closest('.crm-com-conta');
    if (!item) return;
    ev.preventDefault();
    state.contaAtiva = Number(item.dataset.id);
    render();
    var novo = el.contas.querySelector('[data-id="' + item.dataset.id + '"]');
    if (novo) novo.focus();
  });
  el.classificacao.addEventListener('change', function () { state.classificacao = el.classificacao.value; aposFiltro(); });
  el.semEmail.addEventListener('change', function () { state.semEmail = el.semEmail.checked; aposFiltro(); });

  el.todas.addEventListener('change', function () {
    var marcar = el.todas.checked;
    visiveis().forEach(function (c) { marcarConta(c, marcar); agendarSalvar(c.id); });
    render();
  });

  el.contas.addEventListener('click', function (ev) {
    var item = ev.target.closest('.crm-com-conta');
    if (!item) return;
    var id = Number(item.dataset.id);
    var box = ev.target.closest('input[data-conta]');
    if (box) {
      marcarConta(state.porId[id], box.checked);
      agendarSalvar(id);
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
    agendarSalvar(conta.id);
    render();
  });

  // Executivo inicial: o logado (se for executivo), senão o último escolhido.
  var inicial = root.dataset.executivoInicial;
  if (!inicial) {
    try { inicial = localStorage.getItem(CHAVE_EXECUTIVO) || ''; } catch (e) { inicial = ''; }
  }
  var existe = Array.prototype.some.call(el.executivo.options, function (o) { return o.value && o.value === inicial; });
  if (inicial && existe) el.executivo.value = inicial;
  // Fichas antes do rascunho: o rascunho aponta para a ficha que usou.
  carregarOfertas().then(function () {
    if (inicial && existe) carregar(inicial);
  });
})();
