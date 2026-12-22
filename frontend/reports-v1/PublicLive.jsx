// The public link of Ao vivo (/connect/public/live/<token>): the classic Ao vivo, read-only and only of the link's site.
// Its own small bundle, so whoever has the link does not download the logged-in app.
import React, {useState} from 'react';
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

/** One card for the whole top: site, Pessoas/Robôs, numbers and window (both drawn by Live) and the product. */
function PublicPage({siteName, siteHost, publicBase}) {
  const [tabs, setTabs] = useState(null);
  const [summary, setSummary] = useState(null);
  return <div data-cadu-skin="reports" className="reports-shell--live public-live">
    <header className="public-live__head">
      <div className="public-live__site"><img src={`${publicBase}icon`} alt="" width="28" height="28"/>
        <div><h1>{siteName}</h1><p>Ao vivo{siteName !== siteHost ? ` · ${siteHost}` : ''}</p></div></div>
      <div className="public-live__tabs" ref={setTabs}/>
      <div className="public-live__summary" ref={setSummary}/>
      <span className="public-live__brand"><img src="/static/images/cadu/products/connect-icon.png" alt="" width="24" height="24"/>Super Tag</span>
    </header>
    <main><Live tabsSlot={tabs} summarySlot={summary}/></main>
  </div>;
}

export function mount(root) {
  const {siteId, siteName, siteHost, publicBase} = root.dataset;
  document.documentElement.dataset.caduSkin = 'reports';
  setPublicBase(publicBase);
  const context = {period: null, setPeriod: NONE, switchClient: NONE, scope: {account: '', campaign: '', site: siteId}, setScope: NONE,
    narrow: {customer_id: '', site_id: siteId}, smallSample: false};
  createRoot(root).render(<ReportsContext.Provider value={context}><PublicPage siteName={siteName} siteHost={siteHost} publicBase={publicBase}/></ReportsContext.Provider>);
}
