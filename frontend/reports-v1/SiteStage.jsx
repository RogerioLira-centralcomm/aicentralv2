import React, {useEffect, useState} from 'react';
import {Button} from '../cadu-design-system/untitled-kit/button.tsx';
import {json, reportUrl} from './reportsCommon.jsx';
import {readingRows} from './siteSetup.js';
import './site-stage.css';

const MONITOR = {online: 'No ar', degraded: 'Com lentidão ou falhas', offline: 'Fora do ar'};

/** What is already known about a site that has no visits yet: the first reading, the page catalog and availability. */
function knownRows(site) {
  const rows = readingRows(site.setup?.items).filter(row => row.found);
  const monitor = MONITOR[site.monitor_status];
  return monitor ? [{key: 'monitor', label: 'Disponibilidade', text: monitor}, ...rows] : rows;
}

/**
 * Strip on top of the site screens while the site is starting. `site.stage` comes from the server: installing (no visit
 * ever), first (few sessions, new site) or low (few sessions, old site). An active site shows nothing.
 */
export function SiteStage({site, onLongerPeriod, onActive}) {
  const [state, setState] = useState(null);
  const installing = site.stage === 'installing';
  useEffect(() => {
    if (!installing) return undefined;
    let timer, stopped = false;
    const step = async () => {
      let result = null;
      if (!document.hidden) try {result = await json(`/connect/api/v2/reports/supertag/sites/${site.id}/verify-install?live=0`);} catch {/* tenta no próximo ciclo */}
      if (stopped) return;
      if (result) setState(result.state);
      if (result?.state === 'active') onActive?.(); else timer = setTimeout(step, 30000);
    };
    step();
    return () => {stopped = true; clearTimeout(timer);};
  }, [site.id, installing]);
  if (installing) {
    const rows = knownRows(site), installed = state === 'installed' || Boolean(site.setup?.tag_seen_at);
    return <section className="st untitled-scope" aria-labelledby="st-title">
      <div className="st-head"><div>
        <h2 id="st-title">{installed ? 'Tag instalada, aguardando a primeira visita' : 'Aguardando a Super Tag'}</h2>
        <p>{installed ? `Abra ${site.allowed_host} em outra aba para gerar a primeira visita.` : `Os dados aparecem aqui quando a tag estiver publicada em ${site.allowed_host} e o site receber uma visita.`}</p>
      </div><Button size="md" color={installed ? 'secondary' : 'primary'} href={`${reportUrl('supertag', {scope_site: site.id, site_tab: 'install'})}`}>Ver código e instalação</Button></div>
      {rows.length > 0 && <><h3>O que já sabemos do site</h3><dl>{rows.map(row => <div key={row.key}><dt>{row.label}</dt><dd>{row.text}</dd></div>)}</dl></>}
    </section>;
  }
  const low = site.stage === 'low', needed = site.sessions_needed;
  return <section className="st st--line untitled-scope" aria-label={low ? 'Pouco tráfego' : 'Primeiras visitas'}>
    <div className="st-head"><div>
      <h2>{low ? 'Pouco tráfego nos últimos 30 dias' : 'Primeiras visitas chegando'}</h2>
      <p>{low ? `Foram ${site.sessions_30d} de ${needed} sessões necessárias para comparar. Um período maior mostra mais.` : `${site.sessions_30d} de ${needed} sessões para começar a comparar. Até lá, mostramos os números sem variações.`}</p>
    </div>{low && onLongerPeriod && <Button size="md" color="secondary" onPress={onLongerPeriod}>Ver 90 dias</Button>}</div>
    <progress value={site.sessions_30d} max={needed} aria-label="Sessões recebidas"/>
  </section>;
}

const STEPS = [['Cadastre o endereço', 'Lemos o site e já preenchemos o resto.'], ['Instale a Super Tag', 'Um código, direto no site ou pelo Google Tag Manager.'],
  ['Reúna 24 horas de sinais', 'Você acompanha a contagem ao vivo e as análises abrem sozinhas.']];

/** A client with no site: connecting one is the first and only step, since every analysis comes from the Super Tag. */
export function ConnectSite({onConnect}) {
  return <section className="st st-first untitled-scope" aria-labelledby="st-connect">
    <div><h2 id="st-connect">Conecte o site para começar</h2>
      <p>Todas as análises vêm da Super Tag: visitas, páginas, fluxos e conversões.</p></div>
    <ol>{STEPS.map(([title, text], index) => <li key={title}><i aria-hidden="true">{index + 1}</i><strong>{title}</strong><p>{text}</p></li>)}</ol>
    {onConnect ? <Button size="lg" color="primary" onPress={onConnect}>Conectar site</Button> : <p>Peça a quem administra a conta para conectar o site.</p>}
  </section>;
}
