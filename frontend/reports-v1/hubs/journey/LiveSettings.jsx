import React, {useEffect, useMemo, useRef, useState} from 'react';
import {Upload01, VolumeMax, XClose} from '@untitledui/icons';
import {apiUrl} from '../../shell/useApi.js';
import {json} from '../../reportsCommon.jsx';
import {BLURS, CHARACTERS, DEFAULT_THEME, FUNNELS, PLACES, SCENES, SOUNDS, normalizeTheme} from './liveTheme.js';
import {portraits} from './livePortraits.js';
import './live-settings.css';

/**
 * "Configurações" of Ao vivo, in two parts. "Aparência do site": the look of the 3D view, for who edits the site; every
 * choice shows in the scene at once and nothing changes for the others (the team and the public link) until "Salvar".
 * "Neste aparelho": sound, notices and how the screen opens, for anyone (the public link too), kept as soon as chosen.
 */
const MAX_MB = 8;

function Choices({label, list, value, onPick}) {
  return <div className="live-theme__pills" role="radiogroup" aria-label={label}>{list.map(item => <button type="button" key={item.id} role="radio" aria-checked={value === item.id} onClick={() => onPick(item)}>
    {item.top && <i style={{background: `linear-gradient(${item.top},${item.bottom})`}}/>}{item.label}</button>)}</div>;
}

const MOMENTS = [{id: 'all', label: 'Entrada, etapas e conversão'}, {id: 'conversions', label: 'Só conversões'}];
const STAGES = [{id: '3d', label: 'Vista 3D'}, {id: 'screens', label: 'Telas'}];
function DeviceSettings({prefs, onPrefs, soundMode, onToggleSound, onPreviewSound, windows}) {
  return <div className="live-theme__body">
    <h4>Som</h4>
    <label className="live-theme__check" data-sound><input type="checkbox" role="switch" checked={prefs.sound} onChange={() => (prefs.sound ? onPrefs({sound: false}) : onToggleSound())}/> Som ligado</label>
    {soundMode === 'waiting' && <small>O navegador libera o som depois do primeiro clique na página.</small>}
    <label className="live-theme__range">Volume <input type="range" min="0" max="100" step="5" value={prefs.volume} onChange={event => onPrefs({volume: Number(event.target.value)})}/> <output>{prefs.volume}%</output></label>
    <Choices label="Quando tocar" list={MOMENTS} value={prefs.moments} onPick={item => onPrefs({moments: item.id})}/>
    <button type="button" className="live-button" onClick={onPreviewSound}><VolumeMax size={16}/>Ouvir da entrada à conversão</button>
    <h4>Avisos</h4>
    <label className="live-theme__check"><input type="checkbox" checked={prefs.notices} onChange={event => onPrefs({notices: event.target.checked})}/> Aviso “Nova conversão” sobre a cena</label>
    <h4>Ao abrir a tela</h4>
    <Choices label="Vista inicial" list={STAGES} value={prefs.stage} onPick={item => onPrefs({stage: item.id})}/>
    <label className="live-theme__select">Janela <select value={prefs.window} onChange={event => onPrefs({window: event.target.value})}>{windows.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
    <small>Vale na próxima vez que você abrir o Ao vivo.</small>
    <h4>Desempenho</h4>
    <label className="live-theme__check"><input type="checkbox" checked={prefs.light} onChange={event => onPrefs({light: event.target.checked})}/> Economizar bateria</label>
    <small>A vista 3D fica um pouco menos nítida e fluida. Bom para notebook ou celular mais lento.</small>
  </div>;
}

export default function LiveSettings({site, csrf, canEdit, pages, pageName, theme, saved, prefs, onPrefs, soundMode, onToggleSound, windows, onChange, onPreviewSound, onClose, onSaved}) {
  const [tab, setTab] = useState(canEdit ? 'site' : 'device');
  const [pictures, setPictures] = useState(null);
  const [state, setState] = useState({busy: '', error: ''});
  const [screens, setScreens] = useState([]);
  const file = useRef(null);
  const url = `/connect/api/v2/reports/supertag/sites/${site}/live/theme`;
  // After the panel is on screen: taking the pictures holds the page for a moment.
  useEffect(() => {
    if (!canEdit) return undefined;
    const timer = setTimeout(() => setPictures(portraits()), 30);
    return () => clearTimeout(timer);
  }, [canEdit]);
  useEffect(() => {
    if (!canEdit) return undefined;
    let gone = false;
    json(`${url}/screens`).then(body => {if (!gone) setScreens(body.screens || []);}).catch(() => {});
    return () => {gone = true;};
  }, [url, canEdit]);
  useEffect(() => {
    const leave = event => {if (event.key === 'Escape') onClose();};
    document.addEventListener('keydown', leave);
    return () => document.removeEventListener('keydown', leave);
  });
  const {background} = theme;
  // Pictures that already exist: the pages of the window and the ones of the site's flows. Never a new capture.
  const options = useMemo(() => {
    const found = new Map(screens.map(path => [path, apiUrl(`/supertag/sites/${site}/live/screen`, {path})]));
    Object.entries(pages || {}).forEach(([path, card]) => {if (card.image_url) found.set(path, card.image_url);});
    if (background.kind === 'page' && !found.has(background.path)) found.set(background.path, apiUrl(`/supertag/sites/${site}/live/screen`, {path: background.path}));
    return [...found].slice(0, 12);
  }, [screens, pages, site, background]);
  // An upload takes a while: its answer goes on top of what is chosen by then, and nowhere if the panel was closed.
  const latest = useRef(theme), closed = useRef(false);
  latest.current = theme;
  useEffect(() => {closed.current = false; return () => {closed.current = true;};}, []);
  const change = patch => onChange(normalizeTheme({...latest.current, ...patch}));
  const picture = patch => change({background: {...latest.current.background, ...patch}});
  const toggle = id => change({characters: theme.characters.includes(id) ? theme.characters.filter(item => item !== id) : [...theme.characters, id]});
  const dirty = JSON.stringify(theme) !== JSON.stringify(saved);
  const upload = async event => {
    const chosen = event.target.files?.[0];
    event.target.value = '';
    if (!chosen) return;
    if (chosen.size > MAX_MB * 1024 * 1024) { setState({busy: '', error: `A imagem passa de ${MAX_MB} MB.`}); return; }
    setState({busy: 'upload', error: ''});
    const form = new FormData();
    form.append('image', chosen);
    try {
      const body = await json(`${url}/background`, {method: 'POST', headers: {'X-CSRF-Token': csrf}, body: form});
      if (closed.current) return;
      picture({kind: 'upload', id: body.id});
      setState({busy: '', error: ''});
    } catch (failure) { setState({busy: '', error: failure.message || 'Não foi possível enviar a imagem.'}); }
  };
  const save = async () => {
    setState({busy: 'save', error: ''});
    try {
      const body = await json(url, {method: 'PUT', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: JSON.stringify({theme})});
      onSaved(normalizeTheme(body.theme));
    } catch (failure) { setState({busy: '', error: failure.message || 'Não foi possível salvar.'}); }
  };
  return <section className="live-theme" aria-label="Configurações do Ao vivo">
    <header><div><h3>Configurações do Ao vivo</h3><p>{tab === 'site' ? 'Vale para este site, no painel e no link público, depois de salvar.' : 'Vale só neste aparelho e muda na hora.'}</p></div>
      <button type="button" className="live-theme__close" aria-label={dirty ? 'Fechar sem salvar' : 'Fechar'} onClick={onClose}><XClose size={18}/></button></header>
    {canEdit && <div className="live-theme__tabs" role="tablist" aria-label="Partes das configurações">
      <button type="button" role="tab" aria-selected={tab === 'site'} onClick={() => setTab('site')}>Aparência do site</button>
      <button type="button" role="tab" aria-selected={tab === 'device'} onClick={() => setTab('device')}>Neste aparelho</button></div>}
    {tab === 'device' && <DeviceSettings prefs={prefs} onPrefs={onPrefs} soundMode={soundMode} onToggleSound={onToggleSound} onPreviewSound={onPreviewSound} windows={windows}/>}
    {tab === 'site' && <div className="live-theme__body">
      <h4>Bonecos</h4>
      <p>Escolha um ou mais; com mais de um, eles se misturam. A roupa segue a cor da origem.</p>
      <div className="live-theme__cards is-people">{CHARACTERS.map(item => <button type="button" key={item.id} aria-pressed={theme.characters.includes(item.id)} title={item.hint} onClick={() => toggle(item.id)}>
        <span>{pictures?.characters[item.id] && <img src={pictures.characters[item.id]} alt=""/>}</span>{item.label}</button>)}</div>
      <h4>Funil</h4>
      <div className="live-theme__cards" role="radiogroup" aria-label="Estilo do funil">{FUNNELS.map(item => <button type="button" key={item.id} role="radio" aria-checked={theme.funnel === item.id} title={item.hint}
        onClick={() => change({funnel: item.id, scene: item.scene, flow: item.flow})}>
        <span className={item.scene === 'night' ? 'is-dark' : ''}>{pictures?.funnels[item.id] && <img src={pictures.funnels[item.id]} alt=""/>}</span>{item.label}</button>)}</div>
      <label className="live-theme__check"><input type="checkbox" checked={theme.flow} onChange={event => change({flow: event.target.checked})}/> Setas em movimento no piso</label>
      <label className="live-theme__check"><input type="checkbox" checked={Boolean(theme.color)} onChange={event => change({color: event.target.checked ? '#2e90fa' : null})}/> Usar uma cor da marca no piso
        {theme.color && <input type="color" value={theme.color} aria-label="Cor do piso" onChange={event => change({color: event.target.value})}/>}</label>
      {!theme.color && <small>Sem cor da marca, cada faixa do piso tem a cor da origem.</small>}
      <h4>Ambiente</h4>
      <Choices label="Ambiente" list={SCENES} value={theme.scene} onPick={item => change({scene: item.id})}/>
      <h4>Imagem de fundo</h4>
      <div className="live-theme__screens">
        <button type="button" aria-pressed={background.kind === 'none'} onClick={() => picture({kind: 'none'})}><span>Sem imagem</span></button>
        {background.kind === 'upload' && <button type="button" aria-pressed="true"><img src={apiUrl(`/supertag/sites/${site}/live/theme/background`, {upload: background.id})} alt=""/><em>Enviada</em></button>}
        {options.map(([path, address]) => <button type="button" key={path} title={path} aria-pressed={background.kind === 'page' && background.path === path} onClick={() => picture({kind: 'page', path})}>
          <img src={address} alt="" loading="lazy"/><em>{pageName(path)}</em></button>)}
      </div>
      <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={upload}/>
      <button type="button" className="live-button" disabled={Boolean(state.busy)} onClick={() => file.current.click()}><Upload01 size={16}/>{state.busy === 'upload' ? 'Enviando…' : 'Enviar imagem'}</button>
      {!options.length && <small>Este site ainda não tem páginas capturadas. Envie uma foto do lugar ou uma tela do site.</small>}
      {background.kind !== 'none' && <><Choices label="Onde a imagem aparece" list={PLACES} value={background.place} onPick={item => picture({place: item.id})}/>
        {background.place === 'backdrop' && <Choices label="Nitidez da imagem" list={BLURS} value={background.blur} onPick={item => picture({blur: item.id})}/>}</>}
      <h4>Timbre e conversão</h4>
      <Choices label="Som" list={SOUNDS} value={theme.sound} onPick={item => change({sound: item.id})}/>
      <button type="button" className="live-button" onClick={onPreviewSound}><VolumeMax size={16}/>Ouvir da entrada à conversão</button>
      <label className="live-theme__check"><input type="checkbox" checked={theme.confetti} onChange={event => change({confetti: event.target.checked})}/> Confete quando alguém converte</label>
      <small>Ligar o som e ajustar o volume fica em “Neste aparelho”.</small>
    </div>}
    {canEdit && (tab === 'site' || dirty) && <footer>
      {state.error && <p role="alert">{state.error}</p>}
      <button type="button" className="live-button" onClick={() => onChange(DEFAULT_THEME)}>Restaurar padrão</button>
      <button type="button" className="live-button" onClick={onClose}>Cancelar</button>
      <button type="button" className="live-button is-primary" disabled={!dirty || Boolean(state.busy)} onClick={save}>{state.busy === 'save' ? 'Salvando…' : 'Salvar'}</button>
    </footer>}
  </section>;
}
