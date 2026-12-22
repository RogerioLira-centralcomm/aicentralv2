import React, {useCallback, useEffect, useRef, useState} from 'react';
import {Button} from '../cadu-design-system/untitled-kit/button.tsx';
import {Badge} from '../cadu-design-system/untitled-kit/badges.tsx';
import {ReportsConfirmDialog} from './ReportsConfirmDialog.jsx';
import {ReportsDrawer} from './ReportsDrawer.jsx';
import {ReportsFieldInput} from './ReportsFieldInput.jsx';
import {ReportsNativeSelect} from './ReportsNativeSelect.jsx';
import {Alert, Card, DrawerActions, EmptyNote, Stats, TD, TH} from './ReportsBlocks.jsx';
import {integer, json} from './reportsCommon.jsx';
import {PageLoading} from './shell/loading.jsx';

const API = '/connect/api/v2/reports/account';
const money = value => new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'}).format(Number(value) || 0);
const moment = (value, options) => {
  const parsed = value ? new Date(value) : null;
  return !parsed ? '—' : Number.isNaN(parsed.getTime()) ? String(value) : new Intl.DateTimeFormat('pt-BR', options).format(parsed);
};
const day = value => moment(value, {timeZone: 'UTC'});
const dayTime = value => moment(value, {dateStyle: 'short', timeStyle: 'short'});
const tokens = value => `${integer(value)} ${Number(value) === 1 ? 'token' : 'tokens'}`;
const isAdmin = person => ['admin', 'superadmin'].includes(person.user_type);

function Table({columns, rows, empty}) {
  return rows.length ? <div className="overflow-x-auto"><table className="w-full min-w-[560px]">
    <thead><tr>{columns.map(column => <th key={column} className={TH}>{column}</th>)}</tr></thead>
    <tbody>{rows.map(([key, ...cells]) => <tr key={key}>{cells.map((cell, index) => <td key={index} className={TD}>{cell}</td>)}</tr>)}</tbody>
  </table></div> : <EmptyNote title={empty}/>;
}

/** Two columns of fields and one button; the whole form goes to `path`. */
function AccountForm({path, send, busy, label, note, children}) {
  return <form onSubmit={event => {event.preventDefault(); send(path, new FormData(event.currentTarget), 'Dados salvos.');}}>
    <div className="grid gap-5 sm:grid-cols-2">{children}</div>
    <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-secondary pt-4"><p className="text-sm text-tertiary">{note}</p>
      <Button type="submit" size="md" color="primary" isDisabled={busy} isLoading={busy}>{label}</Button></div>
  </form>;
}

function Profile({account, ...form}) {
  const person = account.current_user || {};
  return <Card title="Seu perfil" description="Como você aparece para a equipe.">
    <AccountForm path="/perfil" label="Salvar perfil" note="O e-mail é o do seu acesso e não muda aqui." {...form}>
      <input type="hidden" name="avatar_badge" value={person.cadu_avatar_badge || ''}/>
      <ReportsFieldInput label="Nome completo" name="name" defaultValue={person.nome_completo || ''} required/>
      <ReportsFieldInput label="E-mail" defaultValue={person.email || ''} disabled/>
      <ReportsFieldInput label="Telefone" name="phone" defaultValue={person.telefone || ''}/>
    </AccountForm>
  </Card>;
}

const COMPANY = [['trade_name', 'Nome da empresa', 'nome_fantasia'], ['legal_name', 'Razão social', 'razao_social'], ['document', 'CPF ou CNPJ', 'cnpj'], ['postal_code', 'CEP', 'cep'],
  ['street', 'Endereço', 'logradouro'], ['number', 'Número', 'numero'], ['complement', 'Complemento', 'complemento'], ['district', 'Bairro', 'bairro'], ['city', 'Cidade', 'cidade']];
function Company({account, admin, ...form}) {
  const org = account.organization || {};
  if (!admin) return <Card title={org.nome_fantasia || 'Sua empresa'} description="Só administradores da empresa alteram estes dados.">
    <dl className="grid gap-5 sm:grid-cols-2">{COMPANY.filter(([, , key]) => org[key]).map(([name, label, key]) => <div key={name}><dt className="text-sm text-tertiary">{label}</dt><dd className="text-sm font-medium text-primary">{org[key]}</dd></div>)}</dl>
  </Card>;
  return <Card title="Dados da empresa" description="Usados nas faturas e nos convites da equipe.">
    <AccountForm path="/agencia" label="Salvar empresa" {...form}>
      {COMPANY.map(([name, label, key]) => <ReportsFieldInput key={name} label={label} name={name} defaultValue={org[key] || ''} required={name === 'trade_name'}/>)}
      <ReportsNativeSelect label="Estado" name="state" defaultValue={org.estado_sigla || ''}><option value="">Não informado</option>
        {(account.states || []).map(state => <option key={state.sigla} value={state.sigla}>{state.descricao}</option>)}</ReportsNativeSelect>
    </AccountForm>
  </Card>;
}

function Team({account, admin, userId, send, busy}) {
  const [question, setQuestion] = useState(null);
  const people = account.people || [], invites = (account.invites || []).filter(item => item.status === 'pending');
  const ask = (path, fields, title, description, danger = false) => setQuestion({path, fields, title, description, danger});
  const invite = event => {
    event.preventDefault();
    const form = event.currentTarget;
    send('/equipe/convites', new FormData(form), 'Convite enviado.').then(sent => {if (sent) form.reset();});
  };
  return <>
    {admin && <Card title="Convidar pessoa" description="Depois que a pessoa aceitar, libere os dados dela na aba Acessos.">
      <form className="grid items-end gap-4 sm:grid-cols-[1fr_200px_auto]" onSubmit={invite}>
        <ReportsFieldInput label="E-mail" type="email" name="email" required/>
        <ReportsNativeSelect label="Papel na empresa" name="role" defaultValue="member"><option value="member">Membro</option><option value="admin">Administrador</option></ReportsNativeSelect>
        <Button type="submit" size="md" color="primary" isDisabled={busy}>Enviar convite</Button>
      </form>
    </Card>}
    <Card flush title="Pessoas da empresa" badge={<Badge type="pill-color" size="sm" color="gray">{people.length}</Badge>}>
      <Table columns={['Pessoa', 'Papel', 'Situação', ...(admin ? ['Ações'] : [])]} empty="Ninguém na equipe ainda" rows={people.map(person => {
        const own = String(person.id_contato_cliente) === String(userId), path = `/equipe/${person.id_contato_cliente}`;
        const role = isAdmin(person) ? 'admin' : person.user_type === 'readonly' ? 'readonly' : 'client';
        return [person.id_contato_cliente,
          <><p className="font-medium text-primary">{person.nome_completo}</p><p className="text-xs text-tertiary">{person.email}</p></>,
          admin && !own ? <ReportsNativeSelect aria-label={`Papel de ${person.nome_completo}`} value={role} disabled={busy}
            onChange={event => ask(`${path}/papel`, {role: event.target.value}, 'Alterar papel', `Mudar o papel de ${person.nome_completo} na empresa?`)}>
            <option value="client">Membro</option><option value="admin">Administrador</option><option value="readonly">Somente leitura</option></ReportsNativeSelect>
            : {admin: 'Administrador', readonly: 'Somente leitura', client: 'Membro'}[role],
          own ? 'Você' : person.status ? 'Ativo' : 'Inativo',
          ...(admin ? [own ? '' : <Button size="sm" color={person.status ? 'link-destructive' : 'link-gray'} isDisabled={busy} onPress={() => ask(`${path}/status`, {}, person.status ? 'Desativar pessoa' : 'Reativar pessoa',
            person.status ? `${person.nome_completo} perde o acesso até ser reativada.` : `${person.nome_completo} volta a ter acesso.`, Boolean(person.status))}>{person.status ? 'Desativar' : 'Reativar'}</Button>] : [])];
      })}/>
    </Card>
    {invites.length > 0 && <Card flush title="Convites sem resposta">
      <Table columns={['E-mail', 'Papel', 'Validade', ...(admin ? ['Ações'] : [])]} rows={invites.map(item => [item.id, item.email, item.role === 'admin' ? 'Administrador' : 'Membro',
        `${new Date(item.expires_at) < new Date() ? 'Expirou em' : 'Até'} ${day(item.expires_at)}`,
        ...(admin ? [<span className="flex gap-4 whitespace-nowrap"><Button size="sm" color="link-gray" isDisabled={busy} onPress={() => send(`/equipe/convites/${item.id}/reenviar`, new FormData(), 'Convite reenviado.')}>Reenviar</Button>
          <Button size="sm" color="link-destructive" isDisabled={busy} onPress={() => ask(`/equipe/convites/${item.id}/cancelar`, {}, 'Cancelar convite', `O convite de ${item.email} deixa de valer.`, true)}>Cancelar</Button></span>] : [])])}/>
    </Card>}
    <ReportsConfirmDialog open={Boolean(question)} title={question?.title || ''} description={question?.description || ''} confirmLabel={question?.title || 'Confirmar'} tone={question?.danger ? 'danger' : 'primary'} busy={busy}
      onCancel={() => setQuestion(null)} onConfirm={async () => {
        const body = new FormData();
        Object.entries(question.fields).forEach(([name, value]) => body.set(name, value));
        await send(question.path, body, 'Equipe atualizada.');
        setQuestion(null);
      }}/>
  </>;
}

function Plan({account}) {
  const plan = account.plan || {}, usage = account.usage || {}, allowance = usage.allowance || {}, extras = usage.extras || {};
  const granted = Number(allowance.granted) || Number(plan.tokens_monthly) || 0;
  return <>
    <Stats items={[['Plano atual', plan.name || 'Não definido', plan.ends_on ? `Vigência até ${day(plan.ends_on)}` : ''],
      ['Tokens usados no ciclo', integer(granted ? allowance.used ?? usage.cycle_tokens : usage.cycle_tokens), granted ? `de ${tokens(granted)} do plano` : 'Plano sem franquia mensal'],
      ['Tokens extras', integer(extras.available), 'Não expiram']]}/>
    <Card title="Planos da Super Tag" description="Preços por volume de visitantes do site." actions={<Button size="md" color="secondary" href="/connect/a/planos" target="_blank">Ver planos</Button>}/>
    <Card flush title="Uso por ferramenta" description="Ciclo atual">
      <Table columns={['Ferramenta', 'Interações', 'Tokens']} empty="Nenhum consumo neste ciclo" rows={(usage.by_tool || []).map(item => [item.tool, item.tool, integer(item.interactions), integer(item.tokens)])}/>
    </Card>
    <Card flush title="Últimos usos">
      <Table columns={['Ferramenta', 'Quando', 'Tokens']} empty="Nenhum consumo registrado" rows={(account.interactions || []).map((item, index) => [index, item.tool, dayTime(item.created_at), integer(item.tokens)])}/>
    </Card>
  </>;
}

const REQUEST = {approved: 'Tokens liberados', pending: 'Aguardando confirmação', rejected: 'Recusado'};
const requestRows = items => (items || []).map(item => [item.id, `#${item.id} · ${item.package_name}`, day(item.created_at), item.billing_mode === 'postpaid' ? 'Pós-pago' : 'Antecipado', money(item.price_brl), REQUEST[item.status] || item.status]);
const REQUEST_COLUMNS = ['Pedido', 'Data', 'Cobrança', 'Valor', 'Situação'];

function Tokens({account, send, busy, error, clearError}) {
  const [order, setOrder] = useState(null);
  const usage = account.usage || {}, allowance = usage.allowance || {}, extras = usage.extras || {};
  const choose = pack => {clearError(); setOrder({pack, key: crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`});};
  const buy = async event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const done = await send('/creditos', {package_slug: order.pack.slug, package_name: order.pack.name, billing_mode: form.get('billing'), note: form.get('note'), idempotency_key: order.key}, 'Compra registrada. Os tokens já estão no saldo.');
    if (done) setOrder(null);
  };
  return <>
    <Stats items={[['Tokens extras', integer(extras.available), 'Não expiram'],
      ['Franquia do plano', allowance.granted ? integer(allowance.active ? allowance.available : allowance.granted) : 'Sem franquia', allowance.active ? 'disponíveis no ciclo' : allowance.granted ? 'tokens por mês' : ''],
      ['Renovação', usage.cycle?.renews_on ? day(usage.cycle.renews_on) : '—', 'A franquia é usada antes dos extras']]}/>
    <Card title="Comprar tokens extras" description="Entram no saldo na hora. O financeiro lança a cobrança depois.">
      {(account.packages || []).length ? <div className="grid gap-4 md:grid-cols-3">{account.packages.map(pack => <article key={pack.slug} className="flex flex-col gap-1 rounded-lg p-5 ring-1 ring-secondary ring-inset">
        <h3 className="text-sm font-semibold text-secondary">{pack.name}</h3><p className="text-display-xs font-semibold text-primary">{money(pack.price_brl)}</p><p className="text-sm font-medium text-secondary">{tokens(pack.tokens)}</p>
        <p className="mb-4 flex-1 text-sm text-tertiary">{pack.description}</p><Button size="md" color="secondary" onPress={() => choose(pack)}>Comprar</Button></article>)}</div> : <EmptyNote title="Nenhum pacote disponível agora"/>}
    </Card>
    <Card flush title="Saldo por compra">
      <Table columns={['Origem', 'Vencimento', 'Disponível', 'Total']} empty="Nenhum pacote comprado" rows={(account.purchases || []).map((lot, index) => [lot.id || index, lot.package_name, lot.expires_at ? day(lot.expires_at) : 'Não expira', integer(lot.available), integer(lot.credits)])}/>
    </Card>
    <Card flush title="Pedidos"><Table columns={REQUEST_COLUMNS} empty="Nenhum pedido" rows={requestRows(account.credit_requests)}/></Card>
    <ReportsDrawer open={Boolean(order)} onOpenChange={open => {if (!open) setOrder(null);}} title="Confirmar compra" context={order?.pack.name} description={order ? `${tokens(order.pack.tokens)} por ${money(order.pack.price_brl)}` : ''}>
      <form className="untitled-scope flex flex-col gap-6" onSubmit={buy}>
        {error && <Alert>{error}</Alert>}
        <ReportsNativeSelect label="Forma de cobrança" name="billing" defaultValue="prepaid"><option value="prepaid">Pagamento antecipado</option><option value="postpaid">Pós-pago, na fatura</option></ReportsNativeSelect>
        <ReportsFieldInput label="Observação (opcional)" name="note" placeholder="Ex.: centro de custo"/>
        <DrawerActions onCancel={() => setOrder(null)} busy={busy} label="Confirmar compra"/>
      </form>
    </ReportsDrawer>
  </>;
}

const INVOICE = {paid: ['Paga', 'success'], overdue: ['Em atraso', 'error'], pending: ['Pendente', 'warning'], sent: ['Enviada', 'gray']};
function Invoices({account}) {
  const summary = account.summary || {};
  return <>
    <Stats items={[['Em aberto', money(summary.open_total), `${integer(summary.open_count)} ${Number(summary.open_count) === 1 ? 'fatura' : 'faturas'}`], ['Faturas pagas', integer(summary.paid_count), ''], ['Pedidos de tokens', integer(account.credit_requests?.length), '']]}/>
    <Card flush title="Faturas" description="Aparecem aqui quando o financeiro lança a cobrança.">
      <Table columns={['Fatura', 'Referência', 'Vencimento', 'Situação', 'Valor', 'Documento']} empty="Nenhuma fatura lançada" rows={(account.invoices || []).map((invoice, index) => {
        const [label, color] = INVOICE[invoice.status_normalized] || [invoice.status_normalized || '—', 'gray'];
        return [invoice.id || index, invoice.number, invoice.reference || '—', day(invoice.due_date), <Badge type="pill-color" size="sm" color={color}>{label}</Badge>, money(invoice.total),
          invoice.pdf_safe_url ? <a className="font-medium text-brand-secondary" href={invoice.pdf_safe_url} target="_blank" rel="noreferrer">Abrir PDF</a> : '—'];
      })}/>
    </Card>
    <Card flush title="Pedidos de tokens"><Table columns={REQUEST_COLUMNS} empty="Nenhum pedido" rows={requestRows(account.credit_requests)}/></Card>
  </>;
}

const SECTIONS = {profile: ['perfil', Profile], company: ['agencia', Company], team: ['equipe', Team], plan: ['plano', Plan], tokens: ['creditos', Tokens], invoices: ['faturamento', Invoices]};

/** Conta: the company of who signed in. Same data and rules as the Workspace account. */
export function AccountPage({section, csrf}) {
  const [name, Section] = SECTIONS[section];
  const [body, setBody] = useState(null), [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false), [saved, setSaved] = useState(0);
  const alive = useRef(true);
  const read = useCallback(() => json(`${API}/${name}`).then(value => {if (alive.current) setBody(value);}), [name]);
  useEffect(() => {
    alive.current = true;
    read().catch(failure => {if (alive.current) setError(failure.message);});
    return () => {alive.current = false;};
  }, [read]);
  /** Forms go as they are, `_csrf` included; a plain object goes as JSON. Says whether it was accepted. */
  const send = async (path, payload, done) => {
    setBusy(true); setError(''); setNotice('');
    const form = payload instanceof FormData;
    if (form) payload.set('_csrf', csrf);
    try {
      const result = await json(`${API}${path}`, {method: 'POST', headers: {'X-CSRF-Token': csrf, ...(form ? {} : {'Content-Type': 'application/json'})}, body: form ? payload : JSON.stringify(payload)});
      if (result.success === false) throw new Error(result.error || result.message || 'Não foi possível concluir.');
      if (alive.current) setNotice(result.message || done);
    } catch (failure) {
      if (alive.current) {setError(failure.message); setBusy(false);}
      return false;
    }
    // It was accepted: a failure to read it again is not a failure to save.
    await read().catch(() => {});
    if (alive.current) {setSaved(value => value + 1); setBusy(false);}
    return true;
  };
  if (!body) return error ? <div className="untitled-scope"><Alert>{error}</Alert></div> : <PageLoading/>;
  return <div className="untitled-scope flex flex-col gap-6">
    {error && <Alert>{error}</Alert>}{notice && <Alert tone="success">{notice}</Alert>}
    <Section key={section === 'team' ? 'team' : saved} account={body.account} admin={body.admin} userId={body.user_id} send={send} busy={busy} error={error} clearError={() => setError('')}/>
  </div>;
}
