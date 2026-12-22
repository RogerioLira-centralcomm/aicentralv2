/* Escolha de volume e contrato na página de planos. Sem JavaScript, a tabela completa já mostra todos os preços. */
(function () {
  const { volumes, planos } = JSON.parse(document.getElementById('dados').textContent);
  const form = document.getElementById('escolha');
  // Sempre em centavos inteiros: metade de 397 é 198,50, sem erro de ponto flutuante.
  const PERIODOS = { mensal: { pct: 100, meses: 1 }, anual: { pct: 60, meses: 12, nome: '1 ano' }, bienal: { pct: 50, meses: 24, nome: '2 anos' } };
  const reais = centavos => 'R$ ' + (centavos / 100).toLocaleString('pt-BR', { minimumFractionDigits: centavos % 100 ? 2 : 0, maximumFractionDigits: 2 });

  function atualiza() {
    const i = Number(form.elements.volume.value);
    const chave = form.elements.periodo.value;
    const periodo = PERIODOS[chave];
    document.querySelectorAll('[data-plano]').forEach(cartao => {
      const plano = planos[cartao.dataset.plano];
      const mes = plano.preco[i] * periodo.pct;
      const escreve = (nome, texto) => { cartao.querySelector('[data-' + nome + ']').textContent = texto; };
      escreve('preco', reais(mes));
      escreve('total', chave === 'mensal' ? 'Cobrado todo mês.' :
        `${reais(mes * periodo.meses)} por ${chave === 'anual' ? 'ano' : '2 anos'}. No mensal, ${reais(plano.preco[i] * 100)} por mês.`);
      escreve('visitantes', volumes[i]);
      escreve('dominios', 'até ' + plano.dominios[i]);
      escreve('creditos', plano.creditos[i].toLocaleString('pt-BR'));
      const nome = cartao.querySelector('h3').textContent;
      const assunto = `Super Tag, plano ${nome}, ${volumes[i]}${volumes[i].endsWith('mil') ? '' : ' de'} visitantes, ${periodo.nome || 'mensal'}`;
      const link = cartao.querySelector('[data-contratar]');
      link.href = link.href.split('?')[0] + '?subject=' + encodeURIComponent(assunto);
    });
  }

  form.addEventListener('change', atualiza);
  form.addEventListener('submit', event => event.preventDefault());
  document.addEventListener('click', event => {
    const alvo = event.target.closest('[data-conversao]');
    if (alvo && window.CaduSuperTag) window.CaduSuperTag.event(alvo.dataset.conversao, { conversion: true });
  });
  atualiza();   // o navegador pode ter restaurado outra escolha ao voltar para a página
})();
