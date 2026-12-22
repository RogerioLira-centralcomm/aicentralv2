import React from 'react';
import {Button} from '../../../cadu-design-system/untitled-kit/button.tsx';
import {reportUrl} from '../../reportsCommon.jsx';
import {EmptyState} from '../../shell/primitives.jsx';

/** Nothing to show in this period. Connecting the site always comes first; `connectSite` is that screen. */
export function OverviewSetup({sites, conflicts, connectSite}) {
  if (sites && !sites.some(site => !site.revoked_at)) return connectSite;
  if (conflicts) return <EmptyState title="Revise os dados importados" description="Há valores divergentes que precisam de confirmação antes de aparecerem nos relatórios."
    action={<Button size="md" color="primary" href={reportUrl('imports')}>Revisar importações</Button>}/>;
  return <EmptyState title="Nenhum sinal neste período" description="O site está conectado, mas não enviou sinais nas datas escolhidas. Escolha outro período ou confira a instalação da Super Tag."
    action={<Button size="md" color="secondary" href={reportUrl('supertag')}>Ver Sites e domínios</Button>}/>;
}
