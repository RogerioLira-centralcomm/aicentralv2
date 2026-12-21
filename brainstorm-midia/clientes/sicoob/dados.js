/*
 * Media Brainstorm · dados do cliente Sicoob
 * Este é o único arquivo que muda de um cliente para outro.
 * Campos e regras: veja brainstorm-midia/README.md e clientes/_novo-cliente/dados.js.
 * Fonte: pesquisa pública feita antes da reunião (nov./dez. 2026). Cada item cita a sua fonte.
 */
(function () {
  const sources = {
    inteligencia: ['Comunicado do Sicoob sobre “Inteligências”', 'https://www.sicoob.com.br/web/sicoobcentralscrs/noticias/-/asset_publisher/xAioIawpOI5S/content/id/329860332'],
    socorro: ['Resultados de “Socorro, Sicoob!”', 'https://www.sicoob.com.br/web/sicoobcentralscrs/noticias/-/asset_publisher/xAioIawpOI5S/content/id/329429340'],
    goleada: ['Comunicado oficial sobre a “Goleada de Ofertas”', 'https://www.sicoob.com.br/web/sicoobintegrado/noticias/-/asset_publisher/xAioIawpOI5S/content/id/321076677'],
    reg: ['Regulamento de “Goleada de Ofertas”', 'https://www.sicoob.com.br/documents/d/guest/regulamento_goleada_de_ofertas'],
    goleadaVideo: ['Vídeo publicado no canal Sicoob no YouTube', 'https://www.youtube.com/watch?v=glCP2w8yvNU'],
    indique: ['Comunicado de “Indique e Ganhe”', 'https://www.sicoob.com.br/web/sicoob/noticias/-/asset_publisher/xAioIawpOI5S/content/id/135204416'],
    programa: ['Página do programa de indicações', 'https://www.sicoob.com.br/web/sicoob/indiqueganhe'],
    marca: ['Sicoob: perfil institucional', 'https://www.sicoob.com.br/web/sicoob'],
    pix: ['Pix no Sicoob', 'https://www.sicoob.com.br/web/sicoob/pix'],
    pj: ['Conta para empresas no Sicoob', 'https://www.sicoob.com.br/web/sicoob/contas-empresa'],
    painel: ['Painel PJ do Sicoob', 'https://www.sicoob.com.br/web/sicoobunisudeste/servicos-empresa/-/asset_publisher/lPNqdz0jZZX1/content/id/323399241'],
    sipag: ['Soluções Sipag no Sicoob', 'https://www.sicoob.com.br/web/sicoob/sipag'],
    agro: ['Soluções de agronegócio do Sicoob', 'https://www.sicoob.com.br/web/sicoob-personalization/solucoes-agronegocio'],
    pf: ['Conta para você no Sicoob', 'https://www.sicoob.com.br/web/sicoob/contas-voce'],
    seguros: ['Seguros para você no Sicoob', 'https://www.sicoob.com.br/web/sicoob/seguros-voce'],
    consorcio: ['Consórcios e simulador do Sicoob', 'https://www.sicoob.com.br/web/sicoob/consorcios-voce']
  };

  const archive = [
    { id: 'inteligencias', start: 10, end: 10, image: 'img/inteligencias.webp', title: 'Inteligências', date: '25 nov 2026', picture: 'inteligencias', alt: 'Imagem da campanha Inteligências publicada pelo Sicoob', tags: ['Vídeos curtos', 'Novela vertical', 'Creators'], source: 'inteligencia',
      description: 'Campanha multiplataforma sobre a combinação entre os recursos do App Sicoob e o atendimento das cooperativas.',
      detail: 'O comunicado descreve filme, versões curtas, novela vertical e criadores de milhas, moda e games. As redes específicas do plano não foram enumeradas.',
      takeaway: 'Manter vídeos verticais e creators nas propostas sobre o app. Tratar Reels e Shorts como recomendações de 2027.'
    },
    { id: 'goleada', start: 5, end: 6, image: 'img/goleada.webp', title: 'Goleada de Ofertas', date: 'Jun e jul 2026 no regulamento', picture: 'goleada', alt: 'Peça da Goleada de Ofertas divulgada pelo Sicoob', tags: ['Redes sociais', 'YouTube', 'Creators'], source: 'goleada', extra: ['reg', 'goleadaVideo'],
      description: 'O Sicoob anunciou Zico, Endrick e mais de 30 criadores de esporte e humor para divulgar ofertas a cooperados elegíveis.',
      detail: 'O canal do Sicoob publicou conteúdo no YouTube em junho. O regulamento descreve rodadas em junho e julho. As páginas de divulgação consultadas têm publicação em setembro.',
      takeaway: 'Manter creators de esporte e YouTube na proposta. Avaliar Reels e TikTok como ampliação.'
    },
    { id: 'socorro', start: 7, end: 8, image: 'img/socorro.webp', title: 'Socorro, Sicoob!', date: '10 ago a 10 set 2026', picture: 'socorro', alt: 'Cartaz de Socorro, Sicoob! divulgado na notícia oficial', tags: ['TikTok', 'Série de 14 episódios'], source: 'socorro',
      description: 'Série de educação financeira para a geração Z, com histórias sobre dinheiro e a vida adulta.',
      detail: 'O Sicoob divulgou 29,2 milhões de pessoas alcançadas e mais de 145 milhões de impressões entre 10 de agosto e 10 de setembro.',
      takeaway: 'Manter TikTok como canal principal na proposta de educação financeira e testar adaptações para Reels.'
    },
    { id: 'indique', start: 8, end: 9, image: 'img/indique.webp', title: 'Indique e Ganhe', date: '12 set a 16 out 2026', picture: 'indique', alt: 'Material de divulgação do programa Indique e Ganhe do Sicoob', tags: ['App Sicoob', 'Agências', 'Indicação'], source: 'indique', extra: ['programa'],
      description: 'Ação que mobilizou cooperados para convidar novos associados, com atribuição pelo código de indicação.',
      detail: 'O comunicado inclui cadastros via app e nas agências. O programa atual explica o compartilhamento do código. Mídia social paga não foi detalhada no comunicado.',
      takeaway: 'Preservar app e agência no caminho de adesão. Usar mídia para explicar a mecânica e encaminhar aos canais próprios.'
    }
  ];

  const segments = [
    { id: 'cooperados', title: 'Cooperados pessoa física', group: 'B2C', product: 'Conta, app, Pix, cartões e benefícios', signal: 'Uso do app, interesse em benefícios e relacionamento com a cooperativa.', source: 'pf' },
    { id: 'jovens', title: 'Jovens adultos', group: 'B2C', product: 'Educação financeira, conta e Pix', signal: 'Primeiro emprego, organização do orçamento e uso de vídeo curto.', source: 'socorro' },
    { id: 'familias', title: 'Famílias e planejadores', group: 'B2C', product: 'Seguros, consórcios e planejamento', signal: 'Proteção da casa, troca de veículo e planejamento de compras.', source: 'consorcio' },
    { id: 'locais', title: 'Pessoas nas praças atendidas', group: 'B2C', product: 'Associação, conta e atendimento local', signal: 'Residência ou circulação em municípios com cooperativas envolvidas.', source: 'pf' },
    { id: 'mei', title: 'MEIs e pequenas empresas', group: 'B2B', product: 'Conta PJ, Pix e gestão financeira', signal: 'Formalização, separação de contas e organização do caixa.', source: 'pj' },
    { id: 'varejo', title: 'Comércio e prestadores', group: 'B2B', product: 'Sipag, recebimentos e conciliação', signal: 'Vendas presenciais, meios de pagamento e necessidades de caixa.', source: 'sipag' },
    { id: 'gestores', title: 'Gestores financeiros de empresas', group: 'B2B', product: 'Conta PJ e Painel PJ', signal: 'Acompanhar saldos, recebíveis e gestão financeira empresarial.', source: 'painel' },
    { id: 'rural', title: 'Produtores rurais e agro', group: 'Agro', product: 'Crédito rural para custeio e investimento', signal: 'Ciclo da cultura, investimento e cooperativa da região. Pode incluir PF ou PJ.', source: 'agro' }
  ];

  const goalList = ['Adoção do app', 'Engajamento', 'Aquisição', 'Presença regional', 'Geração de oportunidades'];
  const campaignCatalog = [
    { id: 'pix', title: 'Pix no dia a dia', start: 0, end: 1, type: 'B2C', product: 'Pix e App Sicoob', goal: 'Adoção do app', kpi: 'Primeiras transações Pix pelo app',
      audience: 'Cooperados com pouca atividade digital e jovens adultos em processo de adoção do app.',
      theme: 'Retratar situações simples de pagamento e transferência. Cada vídeo termina com a ação correspondente no App Sicoob.',
      opportunity: 'Organização financeira de início de ano', history: ['inteligencias'], target: ['cooperados', 'jovens'], optional: ['locais'],
      source: 'pix', proof: 'O Pix do Sicoob opera todos os dias e permite pagar ou transferir entre instituições. A página oficial encaminha para o App Sicoob.',
      channels: [['instagram', 'Reels de pagamentos cotidianos com passo a passo.'], ['interativos', 'Peça com escolha do tipo de pagamento e link para o app.'], ['youtube', 'Shorts sobre uma tarefa por vídeo.'], ['techtudo', 'Anúncio contextual próximo de guias sobre Pix e tecnologia.']]
    },
    { id: 'app', title: 'App que aproxima', start: 1, end: 2, type: 'B2C e B2B', product: 'App Sicoob e relacionamento', goal: 'Adoção do app', kpi: 'Ativações de recursos prioritários do app',
      audience: 'Cooperados pessoa física com baixo uso digital. Criativo B2B separado para cooperados de pequenas empresas.',
      theme: 'Série vertical em que a cooperativa ajuda a resolver tarefas financeiras do dia a dia pelo app.',
      opportunity: 'Retomada do relacionamento digital', history: ['inteligencias'], target: ['cooperados'], optional: ['mei', 'locais'],
      source: 'inteligencia', proof: 'A campanha “Inteligências” já articulou demonstração das funcionalidades do app, vídeo curto, atendimento humano e criadores.',
      channels: [['instagram', 'Novela curta em Reels com personagens e tarefas distintas.'], ['interativos', 'Escolha um recurso e avance para o passo a passo.'], ['youtube', 'Shorts de criadores e versões do filme para vídeo.'], ['ctv', 'Filme de 15–30 segundos sobre a ajuda da cooperativa.'], ['portais', 'Guias contextuais de tecnologia e finanças.']]
    },
    { id: 'negocio', title: 'Negócio em movimento', start: 2, end: 3, type: 'B2B', product: 'Conta PJ e Painel PJ', goal: 'Geração de oportunidades', kpi: 'Contatos qualificados de MEI e PME',
      audience: 'MEIs, donos de pequenas empresas e responsáveis pelo financeiro.',
      theme: 'Mostrar como organizar recebimentos e acompanhar o caixa. Converter interesse em conversa com a cooperativa da região.',
      opportunity: 'Revisão do caixa do primeiro trimestre', history: ['inteligencias'], target: ['mei', 'gestores'], optional: ['varejo'],
      source: 'painel', proof: 'A página do Painel PJ descreve Pix, Sipag e visualização de saldos de outras instituições mediante compartilhamento pelo Open Finance.',
      channels: [['linkedin', 'Carrossel para decisores com formulário de interesse.'], ['infomoney', 'Anúncio nativo em contexto editorial de negócios.'], ['instagram', 'Reels para MEIs e empresários locais.'], ['google-dv360', 'Reimpacto de quem visitou a página, quando elegível.']]
    },
    { id: 'grana', title: 'Grana na vida real', start: 3, end: 4, type: 'B2C', product: 'Educação financeira', goal: 'Engajamento', kpi: 'Conclusão do quiz e retenção dos episódios',
      audience: 'Jovens adultos no início da vida profissional.',
      theme: 'Microepisódios com decisões comuns sobre orçamento, primeira renda e organização de despesas, apoiados por um quiz.',
      opportunity: 'Educação financeira no segundo trimestre', history: ['socorro'], target: ['jovens'], optional: ['cooperados'],
      source: 'socorro', proof: 'A série de 14 episódios no TikTok alcançou 29,2 milhões de pessoas, segundo divulgação do Sicoob em novembro de 2026.',
      channels: [['tiktok', 'Manter o canal original com episódios nativos e creators.'], ['instagram', 'Adaptar tópicos para Reels e cards salváveis.'], ['interativos', 'Quiz com um próximo passo concreto após cada resposta.'], ['spotify', 'Áudio curto para apresentar o tema e convidar à série.']]
    },
    { id: 'sipag', title: 'Maquininha que acompanha', start: 4, end: 5, type: 'B2B', product: 'Sipag e recebimentos', goal: 'Geração de oportunidades', kpi: 'Pedidos qualificados de contato sobre Sipag',
      audience: 'Comércio, prestadores de serviço e MEIs que recebem presencialmente.',
      theme: 'Demonstrar formas de pagamento em situações reais de loja. Direcionar para conversa sobre a solução de recebimento.',
      opportunity: 'Preparação do varejo para vendas sazonais', history: ['inteligencias'], target: ['varejo', 'mei'], optional: ['gestores'],
      source: 'sipag', proof: 'Na página oficial, o Sicoob apresenta pagamentos por Pix, QR Code e aproximação com soluções Sipag.',
      channels: [['instagram', 'Vídeos de balcão mostrando cada forma de pagamento.'], ['linkedin', 'Mensagem para gestores de loja e operações.'], ['youtube', 'Demonstrações rápidas dos meios de pagamento.'], ['pdooh', 'Telas em corredores comerciais de praças atendidas.']]
    },
    { id: 'torcida', title: 'Torcida cooperada', start: 5, end: 6, type: 'B2C', product: 'Cartões e benefícios', goal: 'Engajamento', kpi: 'Usos confirmados das ofertas ativas',
      audience: 'Cooperados com afinidade por futebol e elegibilidade para benefícios.',
      theme: 'Creators reagem a situações de torcida e apresentam benefícios aprovados para cada praça ou janela esportiva.',
      opportunity: 'Calendário esportivo e férias de julho', history: ['goleada'], target: ['cooperados'], optional: ['jovens', 'familias'],
      source: 'goleada', proof: 'Em 2026, o Sicoob anunciou mais de 30 criadores de esporte e humor e relacionou ofertas ao cartão de crédito Sicoob para elegíveis.',
      channels: [['youtube', 'Manter vídeo da campanha no YouTube, com versões ligadas às rodadas.'], ['instagram', 'Reels com creators de esporte e humor.'], ['tiktok', 'Testar conteúdo nativo com reações e participações.'], ['ge-globo-esporte', 'Mídia ao redor de conteúdo de futebol, conforme inventário.'], ['ctv', 'Filme de marca em programação esportiva elegível.'], ['pdooh', 'Reforço local nas praças com ofertas ativas.']]
    },
    { id: 'agro', title: 'Crédito no ritmo do campo', start: 6, end: 7, type: 'Agro', product: 'Crédito rural', goal: 'Geração de oportunidades', kpi: 'Conversas qualificadas com cooperativas rurais',
      audience: 'Produtores rurais, com recortes por ciclo da cultura, região e porte.',
      theme: 'Apresentar a diferença entre custeio e investimento com exemplos ligados à cultura de cada praça.',
      opportunity: 'Preparação do ciclo agrícola por cultura e praça', history: ['inteligencias'], target: ['rural'], optional: ['gestores'],
      source: 'agro', proof: 'O portfólio do Sicoob descreve linhas voltadas à atividade agropecuária, incluindo custeio e investimento. O planejamento deve validar calendário e elegibilidade locais.',
      channels: [['portais', 'Contexto editorial de agro, economia regional e gestão rural.'], ['youtube', 'Vídeo explicativo exibido em praças prioritárias.'], ['pdooh', 'Cobertura na sede regional e em ambientes coerentes com o briefing.'], ['spotify', 'Áudio geográfico de lembrete durante a janela local.']]
    },
    { id: 'cooperar', title: 'Cooperar vale mais', start: 7, end: 8, type: 'B2C', product: 'Associação e indicação', goal: 'Aquisição', kpi: 'Adesões confirmadas por código de indicação',
      audience: 'Cooperados atuais e convidados que moram nas praças participantes.',
      theme: 'Nova edição com tutorial para indicar pelo app e orientação para novos cooperados concluírem a adesão.',
      opportunity: 'Onda de aquisição de cooperados', history: ['indique', 'inteligencias'], target: ['cooperados', 'locais'], optional: ['familias'],
      source: 'programa', proof: 'O programa informa que o código é consultado no App Sicoob. A ação de 2026 considerou cadastros do app e de agências participantes.',
      channels: [['instagram', 'Peças de apoio à indicação, com compartilhamento voluntário.'], ['interativos', 'Guia simples sobre como indicar e acompanhar o status.'], ['portais', 'Mídia em pautas sobre economia local e cooperativismo.'], ['pdooh', 'Reforço perto das cooperativas participantes.']]
    },
    { id: 'bairro', title: 'Sicoob no seu bairro', start: 8, end: 9, type: 'B2C e B2B', product: 'Atendimento e presença local', goal: 'Presença regional', kpi: 'Visitas às páginas de cooperativas por praça',
      audience: 'Moradores e empreendedores em praças com cooperativas participantes.',
      theme: 'Contar histórias de atendimento e negócios de cada praça e levar moradores à página da cooperativa local.',
      opportunity: 'Agenda comunitária no segundo semestre', history: ['inteligencias', 'indique'], target: ['locais', 'mei'], optional: ['varejo', 'familias'],
      source: 'socorro', proof: 'Em novembro de 2026, o Sicoob informou 4,7 mil pontos de atendimento e presença em todos os estados e no Distrito Federal.',
      channels: [['pdooh', 'Telas no entorno da cooperativa e nos pontos de circulação.'], ['instagram', 'Histórias localizadas de moradores e negócios.'], ['portais', 'Anúncios e conteúdo em veículos de cobertura regional.'], ['ctv', 'Filme institucional por praça, conforme disponibilidade.']]
    },
    { id: 'seguros', title: 'Proteção em cada etapa', start: 9, end: 10, type: 'B2C', product: 'Seguros para pessoa física', goal: 'Geração de oportunidades', kpi: 'Pedidos qualificados de cotação',
      audience: 'Famílias e cooperados revendo a proteção da casa ou da família.',
      theme: 'Mostrar situações cotidianas que ajudam a reconhecer a necessidade de proteção e encaminhar para consulta de coberturas.',
      opportunity: 'Revisão de coberturas antes do fim do ano', history: ['inteligencias', 'socorro'], target: ['familias'], optional: ['cooperados'],
      source: 'seguros', proof: 'O Sicoob apresenta seguros pessoais no portfólio para pessoa física. A peça deve nomear somente coberturas confirmadas na oferta da cooperativa.',
      channels: [['instagram', 'Cards de cenários e perguntas para a conversa de cotação.'], ['portais', 'Mídia em contexto de casa, família e organização financeira.'], ['interativos', 'Checklist para encaminhar ao produto apropriado.'], ['ctv', 'Filme de marca sobre situações familiares.']]
    },
    { id: 'consorcio', title: 'Planeje o próximo passo', start: 10, end: 11, type: 'B2C', product: 'Consórcio', goal: 'Geração de oportunidades', kpi: 'Simulações concluídas no ambiente oficial',
      audience: 'Pessoas que planejam comprar um imóvel, veículo ou contratar um serviço.',
      theme: 'Histórias de planejamento com metas reais e um convite à simulação. Explicar o funcionamento antes de mencionar parcelas.',
      opportunity: 'Planejamento de metas para 2028', history: ['socorro', 'inteligencias'], target: ['familias'], optional: ['cooperados', 'jovens'],
      source: 'consorcio', proof: 'A página oficial do Sicoob traz opções para imóveis, veículos e serviços e encaminha para o simulador.',
      channels: [['infomoney', 'Conteúdo para explicar o funcionamento do produto.'], ['instagram', 'Carrossel para comparar objetivos e prazos de planejamento.'], ['youtube', 'Vídeo curto sobre como ler uma simulação.'], ['interativos', 'Seletor de objetivo com saída para o simulador oficial.']]
    },
    { id: 'fim', title: 'Fim de ano sem aperto', start: 10, end: 11, type: 'B2C', product: 'Educação financeira e App Sicoob', goal: 'Adoção do app', kpi: 'Conclusões do guia e ações no app',
      audience: 'Cooperados e jovens adultos organizando despesas de novembro e dezembro.',
      theme: 'Checklist de gastos sazonais com vídeos sobre planejamento e uso dos recursos do app ao longo das compras de fim de ano.',
      opportunity: 'Compras de novembro e despesas de dezembro', history: ['socorro', 'inteligencias'], target: ['cooperados', 'jovens'], optional: ['familias'],
      source: 'socorro', proof: 'O Sicoob já levou educação financeira a jovens no TikTok e usou vídeos curtos para demonstrar funcionalidades do app em “Inteligências”.',
      channels: [['tiktok', 'Manter a linguagem e o canal da série de educação financeira.'], ['instagram', 'Checklist em carrossel e lembretes em Reels.'], ['portais', 'Anúncios próximos de guias de compras e orçamento.'], ['interativos', 'Lista de verificação e encaminhamento ao app.']]
    }
  ];

  window.BRAINSTORM = {
    cliente: {
      id: 'sicoob',
      nome: 'Sicoob',
      descricao: 'Sistema de cooperativas financeiras',
      logo: 'img/logo-cliente.svg',
      cor: '#00AE9D',
      corEscura: '#003641',
      ano: 2027,
      anoAnterior: 2026,
      numeros: [
        { rotulo: 'Cooperados', valor: '+ de 10,6 mi' },
        { rotulo: 'Pontos de atendimento', valor: '4,7 mil' }
      ],
      fonteNumeros: 'socorro'
    },
    fontes: sources,
    campanhasAnteriores: archive,
    publicos: segments,
    objetivos: goalList,
    objetivosNegocio: [
      { id: 'app', titulo: 'Mais cooperados usando o App Sicoob', objetivo: 'Adoção do app', nota: 'Pix, recursos do app e atendimento da cooperativa juntos.' },
      { id: 'aquisicao', titulo: 'Novos cooperados', objetivo: 'Aquisição', nota: 'Indicação, adesão pelo app e nas agências.' },
      { id: 'pj', titulo: 'Crescer em MEI, PME e varejo', objetivo: 'Geração de oportunidades', nota: 'Conta PJ, Painel PJ e Sipag.' },
      { id: 'agro', titulo: 'Crédito rural no ciclo certo', objetivo: 'Geração de oportunidades', nota: 'Custeio e investimento por cultura e praça.' },
      { id: 'regional', titulo: 'Presença nas praças das cooperativas', objetivo: 'Presença regional', nota: 'Comunicação local, perto das unidades.' },
      { id: 'jovens', titulo: 'Relação com a geração Z', objetivo: 'Engajamento', nota: 'Educação financeira em vídeo curto (Socorro, Sicoob!).' }
    ],
    temasAnunciados: [
      { titulo: 'App + atendimento humano', fonte: 'inteligencia' },
      { titulo: 'Futebol e creators de esporte', fonte: 'goleada' },
      { titulo: 'Educação financeira para jovens', fonte: 'socorro' },
      { titulo: 'Indicação de novos cooperados', fonte: 'indique' }
    ],
    sugestoes: campaignCatalog,
    // Laterais do quadro. Esquerda: portais escolhidos para este cliente. Direita: mídia digital.
    trilhos: {
      esq: { titulo: 'Portais para o Sicoob', ids: ['infomoney', 'valor-economico', 'pegn', 'cnn-brasil', 'canal-rural', 'globo-rural', 'ge-globo-esporte', 'techtudo', 'portais-regionais-sicoob'] },
      dir: { titulo: 'Mídia digital', ids: ['pdooh', 'interativos', 'google-dv360', 'globoplay', 'netflix', 'prime-video', 'disney-plus', 'hbo-max', 'paramount-plus', 'samsung-tv-plus', 'youtube', 'spotify', 'deezer', 'amazon-music', 'podcast-ads', 'linkedin', 'tiktok'] }
    },
    // Motivo de cada solução para este cliente (aparece na ficha e no cartão).
    porQue: {
      infomoney: 'Leitor que decide sobre conta, investimento e crédito; contexto para explicar produtos financeiros.',
      'cnn-brasil': 'Editorias de economia e negócios para marca e para MEI/PME.',
      'ge-globo-esporte': 'Continuação natural de “Goleada de Ofertas” e dos creators de futebol.',
      techtudo: 'Tutoriais de app e Pix: apoio às campanhas de adoção do App Sicoob.',
      pdooh: 'Telas no entorno das cooperativas e nas praças atendidas, com Sync Mobile.',
      ctv: 'Filme de marca com recorte por praça, sem a dispersão da TV aberta.',
      interativos: 'Quiz e seletores para educação financeira e escolha de produto.',
      youtube: 'Canal já usado pelo Sicoob em 2026 (Goleada de Ofertas).',
      tiktok: 'Canal de “Socorro, Sicoob!” (29,2 mi de pessoas alcançadas, segundo o Sicoob).',
      linkedin: 'Decisores de PME e gestores financeiros para Conta PJ e Painel PJ.',
      spotify: 'Áudio curto para jovens adultos e reforço regional.',
      'google-dv360': 'Reimpacto de quem visitou páginas de produto e compra programática unificada.'
    },
    // Portais fora do catálogo da Centralcomm, escolhidos para este cliente. Marcados "a cotar":
    // confirmar formato, disponibilidade e compra com o time de mídia antes de apresentar valores.
    solucoesCliente: [
      { id: 'valor-economico', nome: 'Valor Econômico', grupo: 'Portais e conteúdo', aValidar: true,
        resumo: 'Jornal de economia e negócios. Contexto para crédito, PJ e resultados do cooperativismo.',
        porQue: 'Decisores de empresas e gestores financeiros; reputação do sistema cooperativo.',
        formatos: ['Display', 'Conteúdo patrocinado (Valor Studio)', 'Newsletter'],
        bomPara: { objetivos: ['Geração de oportunidades', 'Presença regional'], grupos: ['B2B', 'Agro'], praca: false },
        metricas: ['Impressões visíveis', 'Leitura completa do conteúdo', 'CTR'], link: 'https://valor.globo.com/' },
      { id: 'pegn', nome: 'PEGN',  grupo: 'Portais e conteúdo', aValidar: true,
        resumo: 'Pequenas Empresas & Grandes Negócios: conteúdo para quem empreende: gestão, finanças e crescimento de pequenos negócios.',
        porQue: 'MEIs e pequenas empresas: Conta PJ, Sipag e Painel PJ.',
        formatos: ['Display', 'Conteúdo patrocinado', 'Newsletter'],
        bomPara: { objetivos: ['Geração de oportunidades', 'Aquisição'], grupos: ['B2B'], praca: false },
        metricas: ['Impressões visíveis', 'Leitura completa do conteúdo', 'Leads'], link: 'https://revistapegn.globo.com/' },
      { id: 'canal-rural', nome: 'Canal Rural', grupo: 'Portais e conteúdo', aValidar: true,
        resumo: 'Portal e TV do agronegócio: mercado, clima, safra e crédito rural.',
        porQue: 'Produtores rurais no ciclo de custeio e investimento.',
        formatos: ['Display', 'Vídeo', 'Conteúdo patrocinado'],
        bomPara: { objetivos: ['Geração de oportunidades', 'Presença regional'], grupos: ['Agro'], praca: true },
        metricas: ['Impressões visíveis', 'Visualizações de vídeo', 'Conversas com a cooperativa'], link: 'https://www.canalrural.com.br/' },
      { id: 'globo-rural', nome: 'Globo Rural', grupo: 'Portais e conteúdo', aValidar: true,
        resumo: 'Jornalismo de agro com cobertura de produção, tecnologia e gestão rural.',
        porQue: 'Reforço de marca e explicação de linhas de crédito rural por cultura.',
        formatos: ['Display', 'Native', 'Conteúdo patrocinado'],
        bomPara: { objetivos: ['Geração de oportunidades', 'Engajamento'], grupos: ['Agro'], praca: false },
        metricas: ['Impressões visíveis', 'Leitura completa do conteúdo'], link: 'https://globorural.globo.com/' },
      { id: 'portais-regionais-sicoob', nome: 'Portais regionais', grupo: 'Portais e conteúdo', aValidar: true,
        resumo: 'Veículos de notícia locais nas praças das cooperativas. Exemplos a validar por praça: GZH (RS), NSC Total (SC), Gazeta do Povo (PR), Estado de Minas (MG), O Popular (GO).',
        porQue: 'Presença perto das unidades e histórias locais de cooperação.',
        formatos: ['Display', 'Native', 'Conteúdo patrocinado local'],
        bomPara: { objetivos: ['Presença regional', 'Aquisição'], grupos: ['B2C', 'B2B', 'Agro'], praca: true },
        metricas: ['Impressões visíveis por praça', 'CTR', 'Visitas à página da cooperativa'] }
    ],
    perguntasExtras: {
      praca: ['Quais cooperativas ou centrais entram nesta campanha?'],
      mensagem: ['A oferta vale para todo cooperado ou só para elegíveis?']
    }
  };
})();
