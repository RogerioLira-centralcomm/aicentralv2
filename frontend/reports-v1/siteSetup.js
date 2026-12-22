// Words shared by the new-site form and the strip of a site that is still starting.
export const OBJECTIVES = [['leads', 'Leads'], ['sales', 'Vendas'], ['whatsapp', 'WhatsApp'], ['enrollment', 'Inscrições'], ['content', 'Conteúdo']];

const HOST = /^(?=.{4,253}$)[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.[a-z]{2,}$/;

/** The domain typed by the person ("https://www.Loja.com.br/x" → "www.loja.com.br"), or '' when it is not one. */
export function typedHost(value) {
  const text = String(value || '').trim();
  if (!text || /\s|@/.test(text)) return '';
  try {
    const {hostname, protocol} = new URL(text.includes('://') ? text : `https://${text}`);
    return /^https?:$/.test(protocol) && HOST.test(hostname) ? hostname : '';
  } catch {return '';}
}

const listed = (names, limit = 3) => names.length > limit ? `${names.slice(0, limit).join(', ')} e mais ${names.length - limit}` : names.join(', ');

/** [{key, label, text, found}] of a reading. "Não encontrado" is information; "Não verificado" says we could not look. */
export function readingRows(items) {
  if (!items) return [];
  const gtm = items.gtm?.status === 'ok';
  const row = (key, label, text) => {
    const item = items[key] || {};
    return {key, label, found: item.status === 'ok', text: item.status === 'ok' ? text(item) : item.status === 'absent' ? 'Não encontrado' : gtm && ['analytics', 'pixels'].includes(key) ? 'Pode estar dentro do GTM' : 'Não verificado'};
  };
  const ids = item => `${listed(item.ids || []) || 'Encontrado'}${item.via === 'gtm' ? ', pelo GTM' : ''}`;
  return [
    row('sitemap', 'Sitemap', item => `${item.truncated ? 'Mais de ' : ''}${Number(item.pages).toLocaleString('pt-BR')} ${item.pages === 1 ? 'página' : 'páginas'}`),
    row('llms', 'llms.txt', item => item.links ? `Encontrado, com ${item.links} ${item.links === 1 ? 'link' : 'links'}` : 'Encontrado'),
    row('analytics', 'Google Analytics', ids),
    row('gtm', 'Google Tag Manager', item => listed(item.ids || [])),
    row('pixels', 'Pixels de mídia', item => listed(item.names || [])),
    row('consent', 'Aviso de cookies', item => listed(item.names || [])),
  ];
}
