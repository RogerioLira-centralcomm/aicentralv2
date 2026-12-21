/*
 * Media Brainstorm · dados do cliente (esqueleto)
 * 1. Copie esta pasta para clientes/<id-do-cliente>/
 * 2. Preencha os blocos abaixo. Todo fato vem com a chave de uma fonte em `sources`.
 * 3. Coloque as imagens das campanhas anteriores e a logo em img/
 * 4. Abra clientes/<id>/index.html (por servidor local; veja README).
 * Ids de soluções em `channels` e `solucoesFixas` são os de modelo/solucoes.js.
 */
(function () {
  // Fontes públicas: chave → [texto do link, URL]
  const sources = {
    site: ['Site institucional do cliente', 'https://www.exemplo.com.br']
  };

  // Campanhas do ano anterior (faixa de cima do quadro). start/end = mês 0 a 11.
  const archive = [
    {
      id: 'campanha-1', start: 2, end: 3, image: 'img/campanha-1.webp', alt: 'Peça da campanha',
      title: 'Nome da campanha', date: 'Mar e abr 2026', tags: ['YouTube', 'Instagram'], source: 'site',
      description: 'O que a campanha comunicou.',
      detail: 'O que se sabe sobre canais, alcance e resultados (só o que foi divulgado).',
      takeaway: 'O que levar para o próximo ano.'
    }
  ];

  // Públicos do cliente. group: B2C, B2B ou Agro (usado nas sugestões de solução).
  const segments = [
    { id: 'publico-1', title: 'Público principal', group: 'B2C', product: 'Produtos que interessam', signal: 'Sinais de interesse ou momento de vida.', source: 'site' }
  ];

  // Objetivos usados nos cards e nas sugestões (mesmos rótulos de bomPara em solucoes.js).
  const goalList = ['Adoção do app', 'Engajamento', 'Aquisição', 'Presença regional', 'Geração de oportunidades'];

  // Ideias prontas (opcional): o grupo coloca no quadro e ajusta.
  const campaignCatalog = [
    // { id: 'ideia-1', title: '...', start: 0, end: 1, type: 'B2C', product: '...', goal: 'Aquisição', kpi: '...',
    //   audience: '...', theme: '...', opportunity: '...', history: ['campanha-1'], target: ['publico-1'],
    //   source: 'site', proof: 'Por que faz sentido, com base pública.',
    //   channels: [['pdooh', 'Como usar'], ['ctv', 'Como usar']] }
  ];

  window.BRAINSTORM = {
    cliente: {
      id: 'novo-cliente',            // também é a chave do que fica salvo no navegador
      nome: 'Cliente',
      descricao: 'Uma frase sobre o cliente',
      logo: 'img/logo-cliente.svg',  // se faltar, o quadro mostra o nome
      cor: '#2f6fd6',
      corEscura: '#173d82',
      ano: 2027,
      anoAnterior: 2026,
      numeros: [],                   // ex.: { rotulo: 'Lojas', valor: '1.200' }
      fonteNumeros: 'site'
    },
    fontes: sources,
    campanhasAnteriores: archive,
    publicos: segments,
    objetivos: goalList,
    objetivosNegocio: [
      { id: 'obj-1', titulo: 'O que o cliente precisa mover', objetivo: 'Aquisição', nota: 'Contexto curto.' }
    ],
    temasAnunciados: [{ titulo: 'Tema que o cliente já comunica', fonte: 'site' }],
    sugestoes: campaignCatalog,
    solucoesFixas: ['portais', 'ctv', 'interativos', 'pdooh'],
    perguntasExtras: {}            // ex.: { praca: ['Pergunta específica deste cliente'] }
  };
})();
