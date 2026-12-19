import React from 'react';
import {ORIGIN_COLORS, OriginIcon} from './FlowBase.jsx';

/*
 * Origins of a monitored flow, in a fixed column beside the map instead of cards on it. The map then holds only the
 * site's pages, so the arrival of the numbers (or of origins nobody drew) never moves anything on it.
 */
const n = value => value == null ? '–' : Number(value).toLocaleString('pt-BR');

export const isSourceNode = node => node?.type === 'source';

/** The map without its origins: what the canvas draws while monitoring. */
export function withoutSources(config) {
  if (!config) return config;
  const sources = new Set((config.nodes || []).filter(isSourceNode).map(node => node.id));
  if (!sources.size) return config;
  return {...config, nodes: config.nodes.filter(node => !sources.has(node.id)),
    edges: (config.edges || []).filter(edge => !sources.has(edge.from) && !sources.has(edge.to))};
}

export function originRows(config, journey) {
  const nodes = config?.nodes || [];
  const titles = Object.fromEntries(nodes.map(node => [node.id, node.title || node.path || 'Etapa']));
  const metrics = Object.fromEntries((journey?.nodes || []).map(item => [item.id, item]));
  const edgeMetrics = journey?.edges || [];
  const sessionsOf = edge => {
    const found = edgeMetrics.find(item => (edge.id && item.id === edge.id) || (item.from === edge.from && item.to === edge.to));
    return found?.sessions ?? null;
  };
  return nodes.filter(isSourceNode).map(node => ({
    id: node.id, title: node.title || 'Origem', platform: node.source || node.platform || '', sessions: metrics[node.id]?.sessions ?? null, synthetic: Boolean(node.synthetic),
    landings: (config.edges || []).filter(edge => edge.from === node.id && titles[edge.to])
      .map(edge => ({id: edge.to, title: titles[edge.to], sessions: sessionsOf(edge)}))
      .sort((a, b) => (b.sessions || 0) - (a.sessions || 0)),
  })).sort((a, b) => (b.sessions ?? -1) - (a.sessions ?? -1));
}

export function FlowOriginsRail({config, journey, loading, onSelectNode}) {
  const rows = originRows(config, journey);
  const total = rows.reduce((sum, row) => sum + (row.sessions || 0), 0);
  return <aside className="flow-origins-rail" aria-label="Origens do tráfego">
    <header><strong>Origens</strong><small>{loading && !journey ? 'Lendo a Super Tag…' : `${n(total)} visitas chegaram`}</small></header>
    {rows.length === 0 ? <p className="flow-origins-rail__empty">Nenhuma origem ainda.</p> : <ol>
      {rows.map(row => <li key={row.id} className={row.synthetic ? 'is-observed' : ''} style={{'--origin': ORIGIN_COLORS[row.platform] || '#2554eb'}}>
        <div className="flow-origins-rail__head"><OriginIcon platform={row.platform}/><span title={row.title}>{row.title}</span><b>{n(row.sessions)}</b></div>
        <i className="flow-origins-rail__bar"><b style={{width: total && row.sessions ? `${Math.max(2, 100 * row.sessions / total)}%` : 0}}/></i>
        {row.landings.length > 0 && <ul>{row.landings.slice(0, 3).map(item => <li key={item.id}>
          <button type="button" onClick={() => onSelectNode?.(item.id)} title={`Ver ${item.title} no mapa`}>→ {item.title}</button>
          <span>{n(item.sessions)}</span></li>)}</ul>}
        {row.synthetic && <small className="flow-origins-rail__note">Observada, não desenhada</small>}
      </li>)}
    </ol>}
  </aside>;
}
