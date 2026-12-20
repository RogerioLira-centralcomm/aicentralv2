import React, {useEffect, useState} from 'react';
import {Copy01, Share01} from '@untitledui/icons';
import {json} from '../../reportsCommon.jsx';
import './live.css';

/**
 * "Compartilhar": one public link at a time, valid for 7, 30 or 90 days, that can be replaced or turned off.
 * `url` is the authenticated share endpoint (GET reads, POST creates, DELETE turns off).
 */
export function SharePublicLink({url, title, description, csrf, canEdit, align = 'right'}) {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState({loading: true, ready: true, share: null, error: '', copied: false});
  const [days, setDays] = useState(30);
  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setState(current => ({...current, loading: true, error: ''}));
    json(url).then(body => {if (!cancelled) setState({loading: false, ready: body.ready, share: body.share, error: '', copied: false});})
      .catch(failure => {if (!cancelled) setState(current => ({...current, loading: false, error: failure.message || 'Não foi possível ler o link.'}));});
    return () => {cancelled = true;};
  }, [open, url]);
  const send = method => {
    setState(current => ({...current, loading: true, error: ''}));
    json(url, {method, headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: method === 'POST' ? JSON.stringify({days}) : undefined})
      .then(body => setState({loading: false, ready: body.ready, share: body.share, error: '', copied: false}))
      .catch(failure => setState(current => ({...current, loading: false, error: failure.message || 'Não foi possível salvar.'})));
  };
  const copy = () => navigator.clipboard?.writeText(state.share.url).then(() => setState(current => ({...current, copied: true})));
  return <div className="live-share">
    <button type="button" className="live-button" aria-expanded={open} onClick={() => setOpen(value => !value)}><Share01 size={16}/> Compartilhar</button>
    {open && <div className={`live-share__panel${align === 'left' ? ' is-left' : ''}`} role="dialog" aria-label={title}>
      <strong>{title}</strong>
      <p>{description}</p>
      {state.loading ? <p className="rs-loading live-note"><i className="rs-spinner" aria-hidden="true"/>Carregando…</p>
        : !state.ready ? <p className="live-note">O link público fica disponível depois da próxima atualização do servidor.</p>
        : state.share ? <>
          <div className="live-share__url"><input readOnly value={state.share.url} onFocus={event => event.target.select()} aria-label="Endereço do link"/>
            <button type="button" className="live-button is-primary" onClick={copy}><Copy01 size={16}/> {state.copied ? 'Copiado' : 'Copiar'}</button></div>
          <small>Válido até {new Date(state.share.expires_at).toLocaleDateString('pt-BR')}</small>
          {canEdit && <div className="live-share__actions">
            <button type="button" className="live-button" onClick={() => send('POST')}>Gerar outro (desativa este)</button>
            <button type="button" className="live-button is-danger" onClick={() => send('DELETE')}>Desativar link</button></div>}
        </>
        : canEdit ? <div className="live-share__actions">
          <label>Válido por <select value={days} onChange={event => setDays(Number(event.target.value))}>{[7, 30, 90].map(value => <option key={value} value={value}>{value} dias</option>)}</select></label>
          <button type="button" className="live-button is-primary" onClick={() => send('POST')}>Criar link</button></div>
        : <p className="live-note">Ainda não há link público. Peça a quem administra o site.</p>}
      {state.error && <p className="live-share__error" role="alert">{state.error}</p>}
    </div>}
  </div>;
}
