import React from 'react';
import {Announcement01, ArrowRight, Link01, Mail01, MessageSquare01, SearchMd, Share07, Zap} from '@untitledui/icons';

// The official logo of each origin the visit can come from (keys of PLATFORM_LABELS, on the server).
const LOGOS = {
  meta: '/static/images/canais/meta-icon.svg',
  google: '/static/images/canais/google-ads.png',
  youtube: '/static/images/creative-viewers/youtube.svg',
  linkedin: '/static/images/creative-viewers/linkedin.svg',
  tiktok: '/static/images/canais/tiktok.png',
  whatsapp: '/static/images/canais/whatsapp.svg',
  chatgpt: '/static/images/cadu/technology-logos/openai.svg',
  gemini: '/static/images/canais/gemini.svg',
  claude: '/static/images/cadu/technology-logos/claude.svg',
};
// "Redes sociais" and "Outros sites" group many senders: the app or site named in the visit's context tells which.
const SENDERS = {
  Instagram: '/static/images/creative-viewers/instagram.svg',
  Facebook: '/static/images/creative-viewers/facebook.svg',
  LinkedIn: LOGOS.linkedin,
  TikTok: LOGOS.tiktok,
  YouTube: LOGOS.youtube,
  WhatsApp: LOGOS.whatsapp,
};
// "Busca orgânica" is every search engine: the logo only when the visit says it was Google.
const GOOGLE = '/static/images/cadu/technology-logos/google.svg';
// Origins that are not a brand get a plain icon.
const ICONS = {direct: ArrowRight, referral: Link01, social: Share07, email: Mail01, sms: MessageSquare01, campaign: Announcement01, organic: SearchMd};

/** Where a visit came from: the channel's logo on a white disc, with a dot for "online now". Decorative: the label is always next to it. */
export function ChannelMark({session, size = 28, online = false}) {
  const sender = ['social', 'referral'].includes(session.origin) ? SENDERS[session.context?.referrer] || SENDERS[session.context?.in_app] : session.origin === 'organic' && session.context?.referrer === 'busca do Google' ? GOOGLE : null;
  const logo = session.bot ? null : sender || LOGOS[session.origin];
  const Icon = session.bot ? Zap : ICONS[session.origin] || Link01;
  return <span className={`live-mark${online ? ' is-online' : ''}`} style={{width: size, height: size}} aria-hidden="true">
    {logo ? <img src={logo} alt="" draggable="false" width={Math.round(size * .58)} height={Math.round(size * .58)}/> : <Icon size={Math.round(size * .54)}/>}</span>;
}
