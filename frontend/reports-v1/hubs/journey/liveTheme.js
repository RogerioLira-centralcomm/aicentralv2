// The look and sound of the 3D view of Ao vivo, chosen per site. Pure data: no React, no Three.js.
// The server keeps the same ids and defaults (reports_live_theme.py); tests/test_reports_live_theme.py compares the two.

export const CHARACTERS = [
  {id: 'people', label: 'Pessoas', hint: 'O visitante padrão, com celular'},
  {id: 'students', label: 'Alunos', hint: 'Mochila e livro'},
  {id: 'graduates', label: 'Formandos', hint: 'Capelo, beca e diploma'},
  {id: 'patients', label: 'Pacientes', hint: 'Avental e curativo'},
  {id: 'health', label: 'Saúde', hint: 'Jaleco e estetoscópio'},
  {id: 'corporate', label: 'Corporativos', hint: 'Paletó, gravata e pasta'},
  {id: 'shoppers', label: 'Compradores', hint: 'Boné e sacolas'},
  {id: 'workers', label: 'Obra e indústria', hint: 'Capacete e colete'},
  {id: 'athletes', label: 'Atletas', hint: 'Faixa, bermuda e garrafa'},
  {id: 'travelers', label: 'Viajantes', hint: 'Chapéu e mala de rodinhas'},
];
// `scene` and `flow` are what goes well with the style: choosing the style in the panel also sets them.
export const FUNNELS = [
  {id: 'classic', label: 'Clássico', hint: 'Piso fosco com mureta', scene: 'light', flow: false},
  {id: 'glass', label: 'Vidro', hint: 'Placas translúcidas com brilho', scene: 'light', flow: false},
  {id: 'neon', label: 'Neon', hint: 'Piso escuro com bordas acesas', scene: 'night', flow: true},
  {id: 'steps', label: 'Escada', hint: 'Cada etapa sobe um degrau', scene: 'light', flow: false},
  {id: 'cascade', label: 'Cascata', hint: 'Vidro que desce até a conversão', scene: 'mint', flow: true},
  {id: 'bricks', label: 'Blocos', hint: 'Peças de montar coloridas', scene: 'warm', flow: false},
];
export const SCENES = [
  {id: 'light', label: 'Claro', top: '#ffffff', bottom: '#dfe9ff', dark: false},
  {id: 'mint', label: 'Menta', top: '#f4fffb', bottom: '#c9efe2', dark: false},
  {id: 'warm', label: 'Manhã', top: '#fffaf0', bottom: '#ffe3c2', dark: false},
  {id: 'dusk', label: 'Entardecer', top: '#46356e', bottom: '#e58a77', dark: true},
  {id: 'night', label: 'Noite', top: '#060b18', bottom: '#16264d', dark: true},
];
export const SOUNDS = [
  {id: 'chimes', label: 'Sinos'},
  {id: 'marimba', label: 'Marimba'},
  {id: 'arcade', label: 'Arcade'},
];
export const PLACES = [
  {id: 'backdrop', label: 'Fundo inteiro'},
  {id: 'board', label: 'Telão atrás do funil'},
];
export const BLURS = [
  {id: 'sharp', label: 'Nítida', px: 0, veil: .3},
  {id: 'soft', label: 'Suave', px: 5, veil: .4},
  {id: 'strong', label: 'Desfocada', px: 16, veil: .45},
];
export const DEFAULT_THEME = {
  characters: ['people'], funnel: 'neon', scene: 'night', color: '#2e90fa', flow: true,
  background: {kind: 'none', place: 'backdrop', blur: 'soft'}, sound: 'chimes', confetti: true,
};

export const find = (list, id) => list.find(item => item.id === id) || list[0];
const known = (list, id, fallback) => (list.some(item => item.id === id) ? id : fallback);

/** Any saved or partial choice as a complete one; what this version does not know falls back to the default.
 * `color: null` is a choice too: one colour per origin. */
export function normalizeTheme(value) {
  const theme = value && typeof value === 'object' ? value : {};
  const characters = CHARACTERS.map(item => item.id).filter(id => Array.isArray(theme.characters) && theme.characters.includes(id));
  const picture = theme.background && typeof theme.background === 'object' ? theme.background : {};
  const background = {kind: 'none', place: known(PLACES, picture.place, 'backdrop'), blur: known(BLURS, picture.blur, 'soft')};
  if (picture.kind === 'page' && typeof picture.path === 'string' && picture.path.startsWith('/')) Object.assign(background, {kind: 'page', path: picture.path});
  if (picture.kind === 'upload' && /^[0-9a-f]{32}$/.test(picture.id || '')) Object.assign(background, {kind: 'upload', id: picture.id});
  return {
    characters: characters.length ? characters : DEFAULT_THEME.characters, funnel: known(FUNNELS, theme.funnel, DEFAULT_THEME.funnel),
    scene: known(SCENES, theme.scene, DEFAULT_THEME.scene), color: theme.color === null ? null : /^#[0-9a-f]{6}$/i.test(theme.color || '') ? theme.color.toLowerCase() : DEFAULT_THEME.color,
    flow: typeof theme.flow === 'boolean' ? theme.flow : DEFAULT_THEME.flow, background, sound: known(SOUNDS, theme.sound, DEFAULT_THEME.sound), confetti: theme.confetti !== false,
  };
}

/** Which of the chosen characters a visit is: always the same one for the same visit. `seed` goes from 0 to 1. */
export const characterFor = (theme, seed) => theme.characters[Math.min(theme.characters.length - 1, Math.floor(((seed * 61.7) % 1) * theme.characters.length))];
