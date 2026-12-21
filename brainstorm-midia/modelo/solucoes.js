/*
 * Media Brainstorm · catálogo de soluções de mídia da Centralcomm
 * Compartilhado por todos os clientes. Sem preços (valores só no simulador, como ilustração).
 * Fichas completas: pDOOH Max, CTV, Interativos, Portais especializados.
 * Fontes: centralcomm.media (pdooh-max, lp-ctv, especiais/formatos-interativos, /canal/*)
 * e o plano pDOOH InDrive (dez. 2026) para Sync Mobile, especificações e condições.
 * bomPara orienta as sugestões do palco: objetivos (mesmos rótulos de dados.js), grupos (B2C/B2B/Agro), praca (serve recorte local).
 */
// Métricas sugeridas por grupo, usadas quando a solução não tem `metricas` própria.
window.METRICAS_POR_GRUPO = {
  'Redes sociais': ['Alcance', 'Visualizações de vídeo (ThruPlay)', 'CTR', 'Leads ou conversas iniciadas'],
  'Vídeo e streaming': ['Alcance', 'Frequência', 'Visualizações completas (VCR)'],
  'Portais e conteúdo': ['Impressões visíveis', 'CTR', 'Leitura completa do conteúdo'],
  'Áudio e podcasts': ['Alcance', 'Escutas completas', 'Cliques no companion'],
  'Programática e interativos': ['Impressões visíveis', 'CTR', 'Conversões no destino', 'Custo por resultado'],
  'Telas e mobilidade': ['Impactos', 'Frequência', 'Cliques ou cupons resgatados']
};

window.SOLUCOES = [
  // ───────────── Soluções Centralcomm com ficha completa ─────────────
  {
    id: 'pdooh',
    metricas: ['Impactos', 'Frequência média', 'Telas e locais com Proof of Play', 'Alcance mobile (Sync Mobile)', 'Visitas ou ações após exposição'],
    nome: 'pDOOH Max',
    grupo: 'Telas e mobilidade',
    destaque: true,
    resumo: 'Telas digitais em ruas, edifícios, transporte e espaços de consumo, compradas de forma programática por cidade, ambiente e horário. Pode ser combinada com Sync Mobile, que leva a campanha da tela para o celular de quem passou por ela.',
    quandoUsar: [
      'A campanha precisa de presença física numa praça, bairro ou entorno de unidade.',
      'O público circula por ambientes previsíveis (ônibus, academias, shoppings, elevadores, supermercados).',
      'A marca quer reforçar no celular quem esteve perto da tela (Sync Mobile).',
      'Lançamentos regionais, datas do calendário local e ofertas por cidade.'
    ],
    bomPara: { objetivos: ['Presença regional', 'Aquisição', 'Engajamento'], grupos: ['B2C', 'B2B', 'Agro'], praca: true },
    formatos: ['Telas digitais por ambiente (proporção e duração seguem cada tela)', 'Sync Mobile: geocerca + mobile ads + retargeting'],
    ambientes: ['Elevadores e edifícios', 'Ruas e grandes centros (mobiliário urbano e painéis digitais)', 'Transporte e aeroportos', 'Comércio e consumo (shoppings, supermercados, centros comerciais)', 'Ônibus, academias e fast food (exemplos de categorias em planos recentes)'],
    redes: ['NEOOH', 'helloo', 'JCDecaux', 'RZK Digital', 'Kallas', 'b.drops', 'WE OOH'],
    fluxo: [
      { etapa: 'Tela pDOOH', texto: 'Exposição na tela da campanha.' },
      { etapa: 'Geocerca de 100 m', texto: 'Captura de dispositivos ao redor da tela.' },
      { etapa: 'Mobile Ads', texto: 'Reforço de impacto no celular.' },
      { etapa: 'Retargeting', texto: 'Recuperação de quem viu a tela.' }
    ],
    frase: 'DOOH é holofote, Sync Mobile é laser.',
    segmentacao: ['Cidade e raio no entorno de pontos de interesse (ex.: cooperativas, agências, lojas)', 'Categoria de local / ambiente', 'Dias e faixas de horário', 'Público e período orientam a seleção das telas', 'Sync Mobile: áreas, períodos e critérios de ativação definidos no planejamento'],
    comoCompra: [
      'Planejamento com executivo de contas: objetivo, público, cidades, período e investimento.',
      'Operação híbrida: conduzida pela Centralcomm, pelo cliente/agência ou compartilhada.',
      'Etapas: definir a campanha → preparar os anúncios → acompanhar a entrega.',
      'Sem reserva prévia de telas: a disponibilidade é confirmada no momento da compra.'
    ],
    mensuracao: [
      'Proof of Play (PoP): relatórios auditáveis do player de cada tela, comprovando cada inserção.',
      'Dashboard com impactos, frequência e locais de exibição durante a campanha.',
      'Sync Mobile: impressões mobile, dispositivos únicos (IDs), alcance estimado e frequência.',
      'Exibições, estimativas de audiência e resultados comerciais são medidas distintas; combinar antes qual é o KPI.'
    ],
    especificacoes: [
      'Vídeo padrão: 10 s, MP4 H.264 Baseline nível 1.3, até 30 fps.',
      'Bit rate até 2 Mbps (recomendado 1 Mbps); arquivo até 37 MB.',
      'Resoluções variam por tela: confirmar no plano de telas.',
      'Materiais com no mínimo 96 h de antecedência ao início.'
    ],
    condicoes: [
      'Indisponibilidade: até 20% do inventário é realocado para telas equivalentes, mantendo impactos; acima disso a proposta é revista.',
      'Telas podem mudar por problemas técnicos ou físicos; impactos vão para telas do mesmo perfil.',
      'Checking fotográfico amostral ao final da campanha.',
      'Brand safety: inventário premium curado. LGPD: dados de audiência anonimizados e agregados.'
    ],
    perguntasParaCliente: [
      'Em quais cidades, bairros ou entornos de unidade a campanha precisa aparecer?',
      'Que ambientes o seu público frequenta na rotina (transporte, academia, shopping, trabalho)?',
      'Vale reforçar no celular quem passou pela tela (Sync Mobile)? Para qual página ou ação?',
      'Existe peça em vídeo de 10 s ou precisamos adaptar?',
      'Como vamos medir: impactos, visitas à unidade, ações no app?'
    ],
    link: 'https://www.centralcomm.media/pdooh-max/'
  },
  {
    id: 'ctv',
    metricas: ['Alcance', 'Frequência', 'Visualizações completas (VCR)', 'Lembrança de marca (quando houver estudo)'],
    nome: 'CTV',
    grupo: 'Vídeo e streaming',
    destaque: true,
    resumo: 'Vídeo em TV conectada (streaming na tela grande), com a força de TV e a segmentação e mensuração do digital. Públicos e formatos são definidos pelo objetivo e pela disponibilidade de cada plataforma.',
    quandoUsar: [
      'Lançar ou explicar uma ideia com filme (15–30 s) para muita gente.',
      'Construir marca com controle de audiência e praça que a TV aberta não dá.',
      'Ampliar a vida de um filme já produzido para TV ou YouTube.'
    ],
    bomPara: { objetivos: ['Engajamento', 'Presença regional', 'Adoção do app'], grupos: ['B2C', 'B2B'], praca: true },
    formatos: ['Pre-roll e mid-roll', 'Pause ads (conforme plataforma)', 'Formatos de vídeo conforme disponibilidade de cada ambiente'],
    plataformas: ['Netflix', 'Prime Video', 'Globoplay', 'Pluto TV', 'Samsung TV Plus', 'Disney+', 'Max (HBO)', 'Paramount+'],
    segmentacao: ['Demografia', 'Interesses e comportamento', 'Localização (praça)', 'Audiência avaliada no briefing'],
    comoCompra: ['Do briefing ao ar em 4 etapas: briefing, planejamento, veiculação e resultados.', 'Proposta personalizada em até 24 h após o briefing.'],
    mensuracao: ['Critérios definidos conforme os recursos de cada ambiente (ex.: visualizações completas, alcance e frequência).', 'Brand safety: ambiente premium e controlado.'],
    especificacoes: ['Filmes de 15 ou 30 s; especificação final por plataforma.'],
    numeros: ['Netflix: +35 mi pessoas ativas/mês no plano com anúncios (BR)', 'Prime Video: +315 mi espectadores/mês com anúncios (global)'],
    perguntasParaCliente: [
      'Já existe filme pronto? Em que durações?',
      'A campanha é nacional ou por praça?',
      'O objetivo é lembrança de marca ou levar a uma ação depois do vídeo?'
    ],
    link: 'https://www.centralcomm.media/lp-ctv'
  },
  {
    id: 'interativos',
    metricas: ['Taxa de interação', 'Conclusão (quiz/jogo)', 'Cliques para o destino', 'Audiência para retargeting'],
    nome: 'Interativos',
    grupo: 'Programática e interativos',
    destaque: true,
    resumo: 'Anúncios em que a pessoa participa: quiz, roleta, cartas, hotspot, mini game, vídeo com escolhas. Rodam em DV360 e Amazon DSP, e a Centralcomm cuida de criativo, setup e veiculação.',
    quandoUsar: [
      'Explicar um produto com várias opções (cada escolha leva a um caminho).',
      'Educação financeira ou diagnóstico rápido (quiz que indica o próximo passo).',
      'Gerar dados de interesse para retargeting depois da interação.'
    ],
    bomPara: { objetivos: ['Engajamento', 'Adoção do app', 'Geração de oportunidades', 'Aquisição'], grupos: ['B2C', 'B2B'], praca: false },
    formatos: ['Hotspot', 'Cartas', '360º', '3D Carrossel', 'Roleta', 'Cartas Carrossel', 'Mini Game', 'Puxe e Descubra', 'Quiz', 'Cor Carrossel', 'Arraste e Descubra', 'Vídeo Interativo'],
    segmentacao: ['Audiências das DSPs (DV360, Amazon DSP)', 'Respostas do quiz alimentam retargeting'],
    comoCompra: ['Briefing → produção criativa (checklist, montagem e QA) → veiculação com relatório.', 'Mercados atendidos: varejo, imobiliário, utilities, governo, finanças, saúde.'],
    mensuracao: ['Leitura de entrega e engajamento nas DSPs (interações, conclusão, cliques).'],
    especificacoes: [
      'Quiz: 2 a 4 perguntas, 2 a 4 opções cada.',
      'Vídeo interativo: 15 a 30 s, até 2 pontos de decisão.',
      'Hotspot: imagem 1200x628 ou 300x250, 4 a 6 pontos.',
      'Cartas: 3 a 5 (1:1 ou 4:5). Roleta: 4 a 8 segmentos, até 3 palavras cada.',
      'Mini game: 15 a 30 s. 3D Carrossel: 3 a 8 imagens 600x600. 360º: 24 a 36 imagens.'
    ],
    perguntasParaCliente: [
      'Qual decisão a pessoa precisa tomar? Ela vira a mecânica (quiz, cartas, seletor).',
      'Para onde vai cada resposta: app, simulador, página da cooperativa, formulário?',
      'Podemos usar as respostas para reimpactar quem interagiu?'
    ],
    link: 'https://www.centralcomm.media/especiais/formatos-interativos'
  },
  {
    id: 'portais',
    metricas: ['Impressões visíveis', 'CTR', 'Leitura completa do conteúdo', 'Visualizações de vídeo'],
    nome: 'Portais especializados',
    grupo: 'Portais e conteúdo',
    destaque: true,
    resumo: 'Mídia no contexto editorial em que o público já está lendo sobre o assunto: economia, negócios, agro, esporte, tecnologia, notícias regionais. Combina display, native e conteúdo patrocinado.',
    quandoUsar: [
      'O produto precisa de explicação (crédito, consórcio, seguros, conta PJ).',
      'O público é de nicho e lê veículos específicos (agro, finanças, negócios, regionais).',
      'A campanha quer credibilidade ao lado de conteúdo jornalístico.'
    ],
    bomPara: { objetivos: ['Geração de oportunidades', 'Presença regional', 'Aquisição'], grupos: ['B2B', 'Agro', 'B2C'], praca: true },
    formatos: ['Display (billboard, half page, retângulo)', 'Native ads', 'Conteúdo patrocinado / branded content', 'Patrocínio de editorias', 'Newsletter', 'Pre-roll em vídeo'],
    veiculos: ['InfoMoney', 'CNN Brasil', 'G1 / Globo.com', 'GE', 'UOL', 'R7', 'TechTudo', 'SBT', 'Portais regionais e de agro'],
    segmentacao: ['Editoria e contexto do conteúdo', 'Praça (portais regionais)', 'Audiência e reimpacto via programática'],
    comoCompra: ['Plano por editoria/veículo; formatos premium e conteúdo sob consulta e disponibilidade.'],
    mensuracao: ['Impressões, cliques e tempo de leitura; visualizações de vídeo.', 'Conteúdo patrocinado: leitura completa e engajamento.'],
    numeros: ['CNN Brasil: +40 mi pageviews/mês'],
    perguntasParaCliente: [
      'Sobre quais assuntos o seu público lê quando está decidindo?',
      'Precisamos de veículos regionais nas praças das cooperativas?',
      'Existe especialista ou dado próprio para um conteúdo patrocinado?'
    ],
    link: 'https://www.centralcomm.media/'
  },
  // ───────────── Canais e veículos (ficha curta) ─────────────
  {"id": "spotify", "nome": "Spotify", "grupo": "Áudio e podcasts", "resumo": "Apresentar a marca ou reforçar uma mensagem curta ao longo da campanha.", "formatos": ["Audio Ad", "Display Overlay", "Homepage Takeover", "Podcast Ads", "Sponsored Playlist", "Video Takeover"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/spotify"},
  {"id": "deezer", "nome": "Deezer", "grupo": "Áudio e podcasts", "resumo": "Complementar a presença em áudio e testar uma abordagem ligada ao momento de escuta.", "formatos": ["Audio Ads", "Display Banner", "Video / Pre-roll", "Sponsored Editorial Playlist", "Sponsored Session / Escuta Patrocinada", "Sponsored Track"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/deezer"},
  {"id": "amazon-music", "nome": "Amazon Music", "grupo": "Áudio e podcasts", "resumo": "Adicionar áudio a uma campanha e conectar a mensagem à rotina de escuta.", "formatos": ["Audio Ads (spots em streaming)", "Podcast Audio Ads"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/amazon-music"},
  {"id": "netflix", "nome": "Netflix", "grupo": "Vídeo e streaming", "resumo": "Filmes e séries criam universos que os fãs reconhecem, comentam e levam para o cotidiano. Uma marca pode trabalhar essa força em diferentes níveis: apresentar sua história em um anúncio de vídeo, reforçar uma ideia visual na pausa ou avaliar uma associação a um título. A escolha depende de quanto a campanha precisa comunicar e do vínculo que deseja construir com o público.", "formatos": ["Mid-Roll Ad", "Pause Ad", "Pre-Roll Ad", "Projeto especial com título (sob consulta)"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/netflix"},
  {"id": "globoplay", "nome": "Globoplay", "grupo": "Vídeo e streaming", "resumo": "Conectar uma mensagem em vídeo a contextos de conteúdo relevantes para a marca.", "formatos": ["Video Ads", "Pre-roll", "Mid-roll"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/globoplay"},
  {"id": "paramount-plus", "nome": "Paramount+", "grupo": "Vídeo e streaming", "resumo": "Ampliar a presença de uma campanha audiovisual em ambientes de streaming.", "formatos": ["Pause Ads", "Pre-roll", "Video Ads", "Branded Content"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/paramount-plus"},
  {"id": "samsung-tv-plus", "nome": "Samsung TV Plus", "grupo": "Vídeo e streaming", "resumo": "Levar uma mensagem audiovisual à experiência de assistir televisão.", "formatos": ["Video Ads", "Pause Ads"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/samsung-tv-plus"},
  {"id": "g1-globo", "nome": "G1 / Globo.com", "grupo": "Portais e conteúdo", "resumo": "Dar visibilidade à marca em contexto jornalístico e explicar assuntos ligados ao seu negócio.", "formatos": ["Billboard 970x250", "Branded Content", "Half Page 300x600", "Native Ad", "Pre-roll Vídeo", "Retângulo 300x250", "Rich Media", "Takeover Home"], "bomPara": {"objetivos": ["Geração de oportunidades", "Engajamento"], "grupos": ["B2C", "B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/g1-globo"},
  {"id": "r7", "nome": "R7", "grupo": "Portais e conteúdo", "resumo": "Apresentar uma oferta ou aprofundar um tema em editorias relacionadas ao público desejado.", "formatos": ["Retângulo (300x250)", "Billboard (970x250)", "Super Banner / Stick Ad (728x90)", "Banner Mobile (320x50)", "Native Advertising / Native com vídeo", "Half Page (300x600)", "Galeria de Fotos", "Intervenção padrão (takeover de home)", "Conteúdo / Branded Content (R7 Estúdio)", "Conteúdo / Branded Content (R7 Estúdio, conteúdos patrocinados)"], "bomPara": {"objetivos": ["Geração de oportunidades", "Engajamento"], "grupos": ["B2C", "B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/r7"},
  {"id": "uol", "nome": "UOL", "grupo": "Portais e conteúdo", "resumo": "Combinar visibilidade e aprofundamento em editorias relacionadas à campanha.", "formatos": ["Display IAB (retângulos, super banner, skyscraper, rich media)", "Alto impacto / Takeover de Home", "Vídeo em player (pre-roll, pos-roll, in-article, floating)", "Native Ads / anúncios integrados ao conteúdo", "Projeto de conteúdo / branded content UOL", "Newsletter e e-mail UOL"], "bomPara": {"objetivos": ["Geração de oportunidades", "Engajamento"], "grupos": ["B2C", "B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/uol"},
  {"id": "tudogostoso", "nome": "TudoGostoso", "grupo": "Portais e conteúdo", "resumo": "Apresentar ingredientes, utensílios e soluções relacionados à experiência de cozinhar.", "formatos": ["Display", "Branded recipes", "Native Ads"], "bomPara": {"objetivos": ["Geração de oportunidades", "Engajamento"], "grupos": ["B2C", "B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/tudogostoso"},
  {"id": "techtudo", "nome": "TechTudo", "grupo": "Portais e conteúdo", "resumo": "Ajudar o público a compreender um produto tecnológico e seus usos.", "formatos": ["Display", "Native Ads", "Branded Content", "Reviews patrocinados", "Video"], "bomPara": {"objetivos": ["Geração de oportunidades", "Engajamento"], "grupos": ["B2C", "B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/techtudo"},
  {"id": "ge-globo-esporte", "nome": "GE (Globo Esporte)", "grupo": "Portais e conteúdo", "resumo": "Associar a comunicação a interesses esportivos e momentos relevantes do calendário.", "formatos": ["Mídia Display (banners)", "Billboard / topo de página", "Pré-roll em vídeo (Video Ad)", "Conteúdo patrocinado / Branded Content", "Patrocínio de editorias / seções", "Soluções multiplataforma GE / GE TV"], "bomPara": {"objetivos": ["Engajamento"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/ge-globo-esporte"},
  {"id": "infomoney", "nome": "InfoMoney", "grupo": "Portais e conteúdo", "resumo": "Explicar produtos e serviços relacionados à vida financeira ou à atividade empresarial.", "formatos": ["Billboard 970x250", "Branded Content", "Half Page 300x600", "Native Ad", "Newsletter Sponsor", "Retângulo 300x250", "Slot Mercado Premium"], "bomPara": {"objetivos": ["Geração de oportunidades", "Aquisição"], "grupos": ["B2B", "B2C", "Agro"], "praca": false}, "link": "https://www.centralcomm.media/canal/infomoney"},
  {"id": "youtube", "nome": "YouTube", "grupo": "Vídeo e streaming", "resumo": "Demonstrar um produto, contar uma história ou apresentar uma mensagem curta em vídeo.", "formatos": ["YouTube Bumper (6s)", "YouTube In-Stream Non-Skip", "YouTube In-Stream Skipável", "YouTube Masthead", "YouTube Shorts Ads"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/youtube"},
  {"id": "instagram", "nome": "Instagram", "grupo": "Redes sociais", "resumo": "Mostrar um produto, estimular interesse e conduzir a uma página, formulário ou conversa.", "formatos": ["Advantage+ Shopping", "Carousel Ads", "Click-to-WhatsApp", "Collection Ads", "Dynamic Ads (DPA)", "Feed Ad (Imagem)", "Feed Ad (Vídeo)", "Instant Experience", "Lead Ads (Formulário)", "Stories & Reels"], "bomPara": {"objetivos": ["Engajamento", "Aquisição", "Adoção do app"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/instagram"},
  {"id": "tiktok", "nome": "TikTok", "grupo": "Redes sociais", "resumo": "Demonstrar um uso do produto, apresentar uma novidade ou testar abordagens criativas.", "formatos": ["Branded Effects", "Branded Hashtag Challenge", "In-Feed Ads", "Search Ads", "Spark Ads", "TopView"], "bomPara": {"objetivos": ["Engajamento", "Adoção do app"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/tiktok"},
  {"id": "linkedin", "nome": "LinkedIn", "grupo": "Redes sociais", "resumo": "Explicar uma solução empresarial e gerar conversas ou contatos com interesse no tema.", "formatos": ["Carousel Ad", "Document Ad", "Event Ad", "Lead Gen Form", "Message Ad (InMail)", "Single Image Ad", "Text Ad", "Video Ad"], "bomPara": {"objetivos": ["Geração de oportunidades"], "grupos": ["B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/linkedin"},
  {"id": "disney-plus", "nome": "Disney+", "grupo": "Vídeo e streaming", "resumo": "Apresentar uma campanha audiovisual em contextos de entretenimento alinhados à marca.", "formatos": ["Video Ads 15s/30s (pre-roll e mid-roll)", "Pause Ads", "Pause+ (Billboard / Trivia / Carousel dentro de Pause Ads)", "Gateway Go", "Ad Selector"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/disney-plus"},
  {"id": "prime-video", "nome": "Prime Video", "grupo": "Vídeo e streaming", "resumo": "Combinar uma mensagem em vídeo com possibilidades de aprofundamento, quando disponíveis.", "formatos": ["Brand Sponsorship", "Interactive Overlay", "Mid-Roll Ad", "Pause Ad", "Pre-Roll Ad", "Shoppable Ad"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/prime-video"},
  {"id": "hbo-max", "nome": "Max (HBO)", "grupo": "Vídeo e streaming", "resumo": "Construir presença de marca com uma campanha audiovisual em streaming.", "formatos": ["Video Ads", "Pre-roll", "Mid-roll", "Pause ads", "Takeover", "Brand Block", "Sequential Ads"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/hbo-max"},
  {"id": "cnn-brasil", "nome": "CNN Brasil", "grupo": "Portais e conteúdo", "resumo": "Explicar uma solução e construir presença em assuntos ligados ao negócio, à economia ou à atualidade.", "formatos": ["Billboard 970x250", "Branded Content", "Daypart Premium", "Live Ad CNN", "Native Ad", "Pre-roll Vídeo", "Retângulo 300x250"], "bomPara": {"objetivos": ["Geração de oportunidades", "Presença regional"], "grupos": ["B2B", "B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/cnn-brasil"},
  {"id": "sbt", "nome": "SBT", "grupo": "Portais e conteúdo", "resumo": "Conectar uma campanha a contextos de entretenimento e avaliar formatos digitais de apresentação da marca.", "formatos": ["Billboard 970x250", "Branded Content", "Display 300x250", "Native Ad", "Pre-roll +SBT", "Smart TV +SBT", "YouTube SBT Instream"], "bomPara": {"objetivos": ["Geração de oportunidades", "Engajamento"], "grupos": ["B2C", "B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/sbt"},
  {"id": "gpt-ads", "nome": "GPT ADS", "grupo": "Programática e interativos", "resumo": "Avaliar uma proposta de presença em contexto conversacional quando o ambiente e a contratação estiverem documentados.", "formatos": ["Sponsored Response", "Product Recommendation", "Conversational Ad", "Image Card", "Action Button"], "bomPara": {"objetivos": ["Aquisição", "Adoção do app", "Geração de oportunidades"], "grupos": ["B2C", "B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/gpt-ads"},
  {"id": "google-dv360", "nome": "Google DV360", "grupo": "Programática e interativos", "resumo": "Reunir compras de mídia e acompanhar distribuição, frequência e resultados em diferentes ambientes.", "formatos": ["Display", "Video Ads", "Native Ads"], "bomPara": {"objetivos": ["Aquisição", "Geração de oportunidades", "Adoção do app"], "grupos": ["B2C", "B2B", "Agro"], "praca": false}, "link": "https://www.centralcomm.media/canal/google-dv360"},
  {"id": "podcast-ads", "nome": "Podcast Ads (Rede)", "grupo": "Áudio e podcasts", "resumo": "Explicar uma ideia em áudio e associar a mensagem a temas relevantes para a marca.", "formatos": ["Audio ads", "Host-read / testemunhal", "Anúncio inserido dinamicamente"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/podcast-ads"},
  {"id": "99", "nome": "99", "grupo": "Telas e mobilidade", "resumo": "Apresentar uma marca ou oferta em momentos da jornada de mobilidade.", "formatos": ["Splash Screen", "In-App Ads", "Cupom no app"], "bomPara": {"objetivos": ["Presença regional", "Aquisição"], "grupos": ["B2C"], "praca": true}, "link": "https://www.centralcomm.media/canal/99"},
  {"id": "eletromidia", "nome": "Eletromidia", "grupo": "Telas e mobilidade", "resumo": "Construir presença em ambientes físicos e reforçar a comunicação perto de regiões relevantes.", "formatos": ["Programática OOH", "DOOH / inventário digital", "Projetos especiais / campanhas customizadas", "DOOH", "Takeover"], "bomPara": {"objetivos": ["Presença regional", "Aquisição"], "grupos": ["B2C"], "praca": true}, "link": "https://www.centralcomm.media/canal/eletromidia"},
  {"id": "twitch", "nome": "Twitch", "grupo": "Vídeo e streaming", "resumo": "Apresentar uma marca em conteúdo ao vivo ou desenvolver uma ação ligada a uma comunidade.", "formatos": ["Video Ads (pre-roll e mid-roll em live stream)", "Display SDA (banner no terço inferior da tela)", "Display Homepage (Headliner / Super Leaderboard / Retângulo médio)", "Mid‑feed Ads (imagem vertical em feed mobile)", "Branded Content / Patrocínio de streamers"], "bomPara": {"objetivos": ["Engajamento", "Presença regional"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/twitch"},
  {"id": "kwai", "nome": "Kwai", "grupo": "Redes sociais", "resumo": "Apresentar uma oferta ou demonstrar um produto com criação adaptada ao vídeo vertical.", "formatos": ["In-feed", "Splash"], "bomPara": {"objetivos": ["Engajamento", "Aquisição", "Adoção do app"], "grupos": ["B2C"], "praca": false}, "link": "https://www.centralcomm.media/canal/kwai"},
  {"id": "uber", "nome": "Uber", "grupo": "Telas e mobilidade", "resumo": "Apresentar uma marca ou oferta em contexto de mobilidade e rotina urbana.", "formatos": ["Splash", "In-App Ads", "Receipt Ads"], "bomPara": {"objetivos": ["Presença regional", "Aquisição"], "grupos": ["B2C"], "praca": true}, "link": "https://www.centralcomm.media/canal/uber"},
  {"id": "ifood", "nome": "iFood", "grupo": "Telas e mobilidade", "resumo": "Ajudar uma oferta a ser encontrada e apresentar um incentivo relevante no momento de escolha.", "formatos": ["Banner na home", "Destaque em listas", "Cupom no checkout", "Busca patrocinada", "Notificação push"], "bomPara": {"objetivos": ["Presença regional", "Aquisição"], "grupos": ["B2C"], "praca": true}, "link": "https://www.centralcomm.media/canal/ifood"},
  {"id": "amazon-ads", "nome": "Amazon Ads", "grupo": "Programática e interativos", "resumo": "Ajudar o público a encontrar um produto e compreender a oferta antes da compra.", "formatos": ["Sponsored Products", "Sponsored Brands", "Sponsored Display"], "bomPara": {"objetivos": ["Aquisição", "Adoção do app", "Geração de oportunidades"], "grupos": ["B2C", "B2B"], "praca": false}, "link": "https://www.centralcomm.media/canal/amazon-ads"},
  {"id": "logan", "nome": "Logan", "grupo": "Programática e interativos", "resumo": "Coordenar presença em regiões relevantes e avaliar uma continuidade da mensagem em outros ambientes.", "formatos": ["Mídia em veículo", "Circuitos urbanos", "DOOH mobile"], "bomPara": {"objetivos": ["Aquisição", "Adoção do app", "Geração de oportunidades"], "grupos": ["B2C", "B2B"], "praca": true}, "link": "https://www.centralcomm.media/canal/logan"}
];
