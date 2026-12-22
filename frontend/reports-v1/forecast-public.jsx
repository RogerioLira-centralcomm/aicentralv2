import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {ForecastReport} from './hubs/journey/ForecastReport.jsx';

/** The report behind a public link: the same component as the logged-in screen, fed only by the link's own data. */
function PublicForecast({source}) {
  const [state, setState] = useState({});
  useEffect(() => {
    fetch(source).then(response => {if (!response.ok) throw new Error(); return response.json();}).then(body => setState({body})).catch(() => setState({failed: true}));
  }, [source]);
  if (state.failed) return <p className="fc-public__state">Este link não está mais disponível. Peça um novo a quem enviou.</p>;
  if (!state.body) return <p className="fc-public__state" role="status">Carregando a previsão…</p>;
  const {result, reading, created_at: created} = state.body;
  return <main className="fc-public"><header><h1>{result.site.label}</h1><p>Previsão de tráfego e conversões · feita em {new Date(created).toLocaleDateString('pt-BR')}</p></header><ForecastReport result={result} reading={reading}/></main>;
}

const root = document.getElementById('forecast-public');
if (root) createRoot(root).render(<PublicForecast source={root.dataset.source}/>);
