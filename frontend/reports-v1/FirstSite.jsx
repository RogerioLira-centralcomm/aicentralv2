import React from 'react';
import {Button} from '../cadu-design-system/untitled-kit/button.tsx';
import {NewSiteForm} from './NewSiteForm.jsx';

/** Whoever has no site starts on the same "Novo site" screen as everyone; an account that is already someone's shows who gives access. */
export function FirstSite({account, csrf}) {
  if (account.allowed) return <NewSiteForm first data={{csrf, customers: []}}/>;
  return <div className="ns untitled-scope">
    <header className="ns-bar"><span className="ns-brand"><img src="/static/images/cadu/products/connect-icon.png" alt=""/>Super Tag</span><Button size="sm" color="tertiary" href="/logout">Sair</Button></header>
    <main className="ns-scroll"><div className="ns-column"><div className="ns-title">
      <h1>Peça acesso à sua equipe</h1>
      <p>{account.client_name ? `Quem administra a conta ${account.client_name} libera a sua entrada em Configurações, Acessos.` : 'Sua conta não tem uma empresa ativa. Fale com a Centralcomm.'}</p>
    </div></div></main>
  </div>;
}
