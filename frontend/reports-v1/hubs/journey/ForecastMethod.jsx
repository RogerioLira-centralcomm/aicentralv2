import React, {useEffect, useRef} from 'react';

const METHOD = {combination: 'média dos três métodos', last_week: 'repetição da última semana', weekday_mean: 'média das últimas quatro semanas'};
const SOURCES = [
  ['Hyndman e Athanasopoulos. Forecasting: Principles and Practice, 3ª ed.', 'https://otexts.com/fpp3/tscv.html', 'É a base do método: refazer a previsão em datas passadas para medir o erro, e combinar métodos simples.'],
  ['Makridakis, Spiliotis e Assimakopoulos (2020). The M4 Competition.', 'https://econpapers.repec.org/RePEc:eee:intfor:v:36:y:2020:i:1:p:54-74', 'Comparou 61 métodos em 100 mil séries: 12 dos 17 mais precisos eram combinações.'],
  ['Assimakopoulos e Nikolopoulos (2000). The theta model.', 'https://ideas.repec.org/a/eee/intfor/v16y2000i4p521-530.html', 'Um dos três métodos combinados aqui.'],
  ['Browne e Swarbrick Jones (2017). What works in e-commerce: a meta-analysis of 6700 online experiments.', 'https://gwern.net/doc/economics/advertising/2017-browne.pdf', 'Origem dos efeitos de mudanças na página. Testes A/B da empresa Qubit; em 90% deles o efeito foi menor que 1,2%.'],
  ['Deloitte e 55 (2020). Milliseconds make millions.', 'https://web.dev/case-studies/milliseconds-make-millions', 'Em sites de leads, 0,1 s a menos no celular veio junto com 21,6% mais avanço do formulário ao envio. Estudo encomendado pelo Google e sem sorteio: mostra associação, não prova causa. Por isso não vira ganho no simulador.'],
];

/** "Como calculamos": the method, its limits and where it comes from. */
export function ForecastMethod({result, onClose}) {
  const dialog = useRef(null);
  useEffect(() => {
    const node = dialog.current;
    if (node && !node.open) node.showModal();
    return () => node?.close();
  }, []);
  return <dialog ref={dialog} className="fc-dialog" aria-labelledby="fc-method-title" onCancel={event => {event.preventDefault(); onClose();}} onClick={event => {if (event.target === dialog.current) onClose();}}>
    <div className="fc-dialog__body">
      <header><h2 id="fc-method-title">Como calculamos</h2><button type="button" className="fc-button" onClick={onClose}>Fechar</button></header>
      <h3>A previsão</h3>
      <p>Para cada origem, calculamos as visitas dos próximos dias de três formas: repetindo a última semana, pela média do mesmo dia nas últimas quatro semanas e pelo método Theta, que considera a tendência. O padrão é a média das três.</p>
      <p>Depois refazemos a conta em datas passadas deste site e comparamos com o que aconteceu. O erro encontrado define a faixa. Se um método mais simples errou menos aqui, usamos ele. <b>Neste relatório: {METHOD[result.forecast.method]}.</b></p>
      <p>As conversões são as visitas previstas vezes a taxa de cada origem nas últimas quatro semanas. Quando a origem tem poucas visitas, a taxa usada é aproximada da média do site, para que quatro conversões em quatro visitas não virem 100%.</p>
      <h3>As melhorias</h3>
      <p>O ganho no celular compara celular e computador <b>dentro da mesma origem</b>, porque os anúncios que trazem cada público são diferentes. Quem usa computador também pode ser outro tipo de pessoa, então a distância inteira é um teto, não uma meta.</p>
      <p>As mudanças na página usam a média de um estudo externo, com efeitos pequenos e às vezes negativos. Confirme qualquer melhoria com teste A/B.</p>
      <h3>As notas do pentágono</h3>
      <ul>{result.radar.map(axis => <li key={axis.key}><b>{axis.label}:</b> {axis.why}</li>)}</ul>
      <h3>Limites</h3>
      <ul><li>Usamos {result.measured_days} dias medidos, desde {new Date(`${result.first_day}T12:00:00`).toLocaleDateString('pt-BR')}. Sem um ano de histórico, a previsão não conhece datas sazonais.</li>
        <li>Mudança de verba, campanha nova, feriado ou queda do site mudam o resultado e não estão na conta.</li>
        <li>Robôs identificados e visitas à área administrativa ficam de fora.</li></ul>
      <h3>Fontes</h3>
      <ol className="fc-sources">{SOURCES.map(([title, href, note]) => <li key={href}><a href={href} target="_blank" rel="noopener noreferrer">{title}</a><span>{note}</span></li>)}</ol>
    </div>
  </dialog>;
}
