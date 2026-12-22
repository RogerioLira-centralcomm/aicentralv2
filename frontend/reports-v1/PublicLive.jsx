// The public link of Ao vivo (/connect/public/live/<token>): the classic Ao vivo, read-only and only of the link's site.
// Its own small bundle, so whoever has the link does not download the logged-in app.
import React from 'react';
import {createRoot} from 'react-dom/client';
import {Live} from './hubs/journey/Live.jsx';
import {ReportsContext} from './shell/context.js';
import {setPublicBase} from './shell/useApi.js';
// Same order as main.jsx, so the screen looks the same in both.
import '../cadu-design-system/tokens.css';
import './styles.css';
import './reports-refinement.css';
import '../cadu-design-system/primitives.css';
import './shell/shell.css';
import './reports-ui.css';
import './reports-mobile.css';
import './public-live.css';

const NONE = () => {};

export function mount(root) {
  const {siteId, siteName, siteHost, publicBase, expiresAt} = root.dataset;
  document.documentElement.dataset.caduSkin = 'reports';
  setPublicBase(publicBase);
  const context = {period: null, setPeriod: NONE, switchClient: NONE, scope: {account: '', campaign: '', site: siteId}, setScope: NONE,
    narrow: {customer_id: '', site_id: siteId}, smallSample: false};
  createRoot(root).render(<ReportsContext.Provider value={context}><div data-cadu-skin="reports" className="reports-shell--live public-live">
    <header className="public-live__head">
      <span className="public-live__brand"><img src="/static/images/cadu/products/connect-icon.png" alt="" width="28" height="28"/>Super Tag</span>
      <div><h1><img src={`${publicBase}icon`} alt="" width="24" height="24"/>{siteName}</h1><p>Ao vivo{siteName !== siteHost ? ` · ${siteHost}` : ''}</p></div>
      <small>Link válido até {new Date(expiresAt).toLocaleDateString('pt-BR')}</small>
    </header>
    <main><Live/></main>
  </div></ReportsContext.Provider>);
}
