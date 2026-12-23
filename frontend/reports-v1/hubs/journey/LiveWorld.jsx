import React, {useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore} from 'react';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import {CSS2DRenderer} from 'three/examples/jsm/renderers/CSS2DRenderer.js';
import {VolumeMax, VolumeX} from '@untitledui/icons';
import {apiUrl, isPublicLink} from '../../shell/useApi.js';
import {number} from '../shared.jsx';
import {LAST, buildFunnel, conversionLabel, placeAt, visitStage, windowVisits} from './liveFunnel.js';
import {Crowd} from './livePeople.js';
import {BOARD, Confetti, disposeTree, drawBoard, drawFunnel, glassLight, lighten, percent, riseOf} from './liveScenery.js';
import {LEVELS, LIGHT, Pace, firstLevel, paintsBySoftware} from './liveQuality.js';
import {speaker} from './liveSound.js';
import {ENTRANCE, LANE_END, LENGTH, WIDEST, groundAt, inside, levelAt, spot, stageAt, stageX} from './liveStage.js';
import {BLURS, SCENES, characterFor, find} from './liveTheme.js';
import './live-world.css';

/*
 * Vista 3D do Ao vivo: a funnel lying on the floor, from left to right. Each stage is as wide as the visits that reached
 * it (one strip per origin, in its colour) and what is lost between two stages leaves by a side lane, so the narrowing
 * and the loss are both on screen. Every visit is a small person in its origin's colour, who goes as far as the visit
 * went and walks out there. Live: whoever arrives walks in from the left and climbs the stages, with a note at each one
 * and a flourish at the conversion. Replay: the window's visits play back compressed into about a minute and a half, with
 * a clock, a scrubber and speed control. The characters, the funnel's style, the background and the sounds come from the
 * site's theme (liveTheme.js), the same for the team and for the public link.
 *
 * The scene is built once; the funnel is redrawn only when its numbers or its look change and the people are synced from a
 * ref, so the 10 s refresh never resets the camera or makes anyone jump. People are drawn in batches (livePeople.js).
 */
const WALK = 3.2;                 // units per second
const REPLAY_SECONDS = 90;        // whole window at 1×
const REPLAY_MS = 7 * 86400000;     // the replay goes back a week at most, whatever the window
const HOLD_SECONDS = 4;           // in a replay at 1×, a visit stays on screen at least this long (real seconds)
const ITEMS = 4;                  // lines of each stage in the panel under the scene
const CALM_MS = 30;               // nobody walking and the camera still: half of the frames are enough
const WARM_MS = 2500;             // opening the screen is heavy anywhere: the pace only counts after it
const AWAY_MS = 200;              // scrolled away: the visits go on, a few steps a second
const TOAST_MS = 5000;
const NEWS_MS = 5 * 60000;        // a conversion older than this, by the visit's own clock, is not announced

const visitsText = count => `${number(count)} ${count === 1 ? 'visita' : 'visitas'}`;
const hash = text => { let value = 2166136261; for (const char of String(text)) value = Math.imul(value ^ char.charCodeAt(0), 16777619);
  // Mixed once more: addresses that differ in one letter must not land side by side.
  value = Math.imul(value ^ (value >>> 16), 2246822507); value = Math.imul(value ^ (value >>> 13), 3266489909); value ^= value >>> 16;
  return (value >>> 0) / 4294967295; };

/** Address of the background picture. The team can look at one before saving; the link only gets the saved one. */
function backgroundUrl(site, background) {
  if (background.kind === 'none') return '';
  const version = Math.round(hash(`${background.path || ''}${background.id || ''}`) * 1e9);
  return apiUrl(`/supertag/sites/${site}/live/theme/background`, isPublicLink() ? {v: version} : {path: background.path, upload: background.id, v: version});
}

/** The same funnel in words: who came, what took people forward and where they stopped. */
const StagePanel = React.memo(function StagePanel({funnel, colors, pageName}) {
  // Two pages with the same title: add the address so they differ.
  const labels = entries => {
    const uses = new Map();
    entries.forEach(([key]) => uses.set(pageName(key), (uses.get(pageName(key)) || 0) + 1));
    return key => (uses.get(pageName(key)) > 1 ? `${pageName(key)} · ${key}` : pageName(key));
  };
  return <ol className="live-funnel" aria-label="Etapas do funil">{funnel.stages.map((stage, index) => {
    const rest = stage.items.length - ITEMS;
    const name = stage.id === 'arrived' ? key => key : stage.id === 'converted' ? conversionLabel : labels(stage.items);
    return <li key={stage.id} className={`is-${stage.id}${stage.count ? '' : ' is-empty'}`}>
      <header><h3>{stage.label}</h3><b>{number(stage.count)}</b></header>
      <p>{stage.rule}{stage.kept != null && <> · <strong>{percent(stage.kept)}</strong> da etapa anterior</>}</p>
      {stage.items.length > 0 && <ul>{stage.items.slice(0, ITEMS).map(([key, count]) => <li key={key} title={index && index < LAST ? key : undefined}>
        <span>{name(key)}</span><b>{number(count)}</b>
        <i><u style={{width: `${100 * count / stage.items[0][1]}%`, background: index ? undefined : colors.get(key)}}/></i></li>)}</ul>}
      {stage.skipped > 0 && <small><b>{number(stage.skipped)}</b> {stage.skipped === 1 ? 'foi' : 'foram'} direto para uma etapa seguinte</small>}
      {rest > 0 && <small>e mais {rest}</small>}
      {stage.stopped > 0 && <small className="live-funnel__lost"><b>{number(stage.stopped)}</b> {stage.stopped === 1 ? 'parou' : 'pararam'} aqui, mais em <em title={stage.stops[0][0]}>{labels(stage.stops)(stage.stops[0][0])}</em> ({number(stage.stops[0][1])})</small>}
      {stage.here > 0 && index < LAST && <small><b>{number(stage.here)}</b> ainda no site</small>}
    </li>;
  })}</ol>;
});

const WHEN = new Intl.DateTimeFormat('pt-BR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
const when = value => WHEN.format(value);

/** A value the scene writes several times a second: only the small part that shows it is drawn again, never the whole view. */
const signal = first => {
  let value = first;
  const readers = new Set();
  return {get: () => value, set: next => {value = next; readers.forEach(read => read());}, subscribe: read => {readers.add(read); return () => readers.delete(read);}};
};
const useSignal = item => useSyncExternalStore(item.subscribe, item.get);

/** The moment of the replay and where the people are, in words. */
function Status({clock$, status$, live}) {
  const clock = useSignal(clock$), status = useSignal(status$);
  return <ul className="live-world__status" aria-live={live ? 'polite' : 'off'}>
    {!live && clock && <li className="is-clock">{when(clock)}</li>}
    {status.map(item => <li key={item.stage} className={item.stage === LAST ? 'is-signal' : ''}>
      <b>{item.count}</b> em “{item.label}”<small> · {item.count === 1 || item.originCount === item.count ? item.origin : `maioria de ${item.origin}`}</small></li>)}
  </ul>;
}

function Scrubber({clock$, range, onSeek}) {
  const clock = useSignal(clock$);
  const progress = clock != null && range.to > range.from ? (clock - range.from) / (range.to - range.from) : 0;
  return <><input type="range" min="0" max="1000" value={Math.round(progress * 1000)} aria-label="Momento do replay"
    onChange={event => onSeek(range.from + (Number(event.target.value) / 1000) * (range.to - range.from))}/>
    <span className="live-world__clock">{clock ? when(clock) : '—'}</span></>;
}

let learned = null;                 // the level this page settled on: opening another window does not start heavy again

export default React.memo(function LiveWorld({sessions, whole, listed, intent, pageName, colorOf, onSelect, selectedId, live, windowStart, windowEnd, theme, site, prefs, soundMode, onToggleSound}) {
  const box = useRef(null);
  const frameRef = useRef(null);
  const [full, setFull] = useState(false);
  useEffect(() => {
    const sync = () => setFull(document.fullscreenElement === frameRef.current);
    document.addEventListener('fullscreenchange', sync);
    return () => document.removeEventListener('fullscreenchange', sync);
  }, []);
  const toggleFull = () => (document.fullscreenElement ? document.exitFullscreen() : frameRef.current?.requestFullscreen?.())?.catch?.(() => {});
  const [clock$] = useState(() => signal(null)), [status$] = useState(() => signal([]));
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(1);
  const [wins, setWins] = useState([]);
  const timers = useRef(new Set());
  useEffect(() => () => timers.current.forEach(clearTimeout), []);
  const announce = useCallback(person => {
    const key = `${person.id}:${performance.now()}`;
    setWins(list => [{key, kind: [].concat(person.via?.[LAST] || []).map(conversionLabel)[0] || 'Conversão', origin: person.origin}, ...list].slice(0, 2));
    const timer = setTimeout(() => { timers.current.delete(timer); setWins(list => list.filter(item => item.key !== key)); }, TOAST_MS);
    timers.current.add(timer);
  }, []);
  const loaded = useMemo(() => sessions.filter(session => !session.bot).map(session => ({
    id: session.session_id, active: session.active, color: colorOf(session), origin: session.origin_label,
    ring: session.signals?.length ? '#12b76a' : session.returning ? '#f79009' : null,
    won: Math.max(0, ...(session.steps || []).filter(step => step.signal).map(step => Date.parse(step.at) || 0)),
    start: Date.parse(session.started_at), end: Date.parse(session.last_seen_at), ...visitStage(session, intent),
  })).filter(person => Number.isFinite(person.start) && Number.isFinite(person.end)), [sessions, colorOf, intent]);
  // The scene of a replay goes back a week from its latest visit; the numbers never lose the older ones.
  const people = useMemo(() => {
    if (live) return loaded;
    const since = Math.max(...loaded.map(person => person.end)) - REPLAY_MS;
    return loaded.filter(person => person.end >= since);
  }, [loaded, live]);
  // Conversions already told, live: the ones from before the screen opened are not news, nor an old one of who came back. In a background tab nothing is drawn,
  // so nobody would reach the end of the funnel: there the sound comes with the data.
  const told = useRef(null);
  useEffect(() => {
    if (!live) return;
    const converted = people.filter(person => person.reach === LAST);
    if (!told.current) { told.current = new Set(converted.map(person => person.id)); return; }
    converted.forEach(person => {if (person.end - person.won > NEWS_MS) told.current.add(person.id);});
    if (!document.hidden) return;
    const news = converted.filter(person => !told.current.has(person.id));
    news.forEach(person => {told.current.add(person.id); if (prefs.notices) announce(person);});
    if (news.length) speaker.win();
  }, [people, live, prefs.notices, announce]);
  // With more visits than the ones loaded, the numbers are of the whole window and the figures are the loaded ones.
  const visits = useMemo(() => (whole ? windowVisits(whole, intent) : loaded), [whole, loaded, intent]);
  const funnel = useMemo(() => buildFunnel(visits), [visits]);
  const colors = useMemo(() => new Map(visits.map(visit => [visit.origin, visit.color || colorOf({origin: visit.source})])), [visits, colorOf]);
  const range = useMemo(() => {
    if (!people.length) return {from: Date.now() - 3600000, to: Date.now(), last: Date.now(), hold: 0};
    const first = Math.min(...people.map(person => person.start));
    const last = Math.max(...people.map(person => person.end));
    const from = Math.max(Date.parse(windowStart) || first, first - 60000);
    const hold = Math.max(30000, ((last - from) / REPLAY_SECONDS) * HOLD_SECONDS);
    return {from, to: last + hold, last, hold};
  }, [people, windowStart, windowEnd]);
  const {background} = theme, mood = find(SCENES, theme.scene), blur = find(BLURS, background.blur);
  const picture = backgroundUrl(site, background);
  const live$ = useRef({});
  Object.assign(live$.current, {people, selectedId, onSelect, range, playing, speed, funnel, colors, theme, dark: mood.dark, announce, notices: prefs.notices, light: prefs.light,
    board: background.place === 'board' ? picture : '', clock: clock$.set, status: status$.set});

  useEffect(() => {
    const node = box.current;
    if (!node) return undefined;
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const scene = new THREE.Scene();
    let renderer;
    // Transparent: the colours and the picture behind the scene are plain page elements, which cost nothing to draw.
    const software = paintsBySoftware();
    try { renderer = new THREE.WebGLRenderer({antialias: !software, alpha: true, powerPreference: 'high-performance'}); } catch { node.textContent = 'Este navegador não abriu o 3D (WebGL desligado). O funil está em números logo abaixo.'; return undefined; }
    const sharp = window.devicePixelRatio || 1, pace$ = new Pace(firstLevel({software, sharp, cores: navigator.hardwareConcurrency, memory: navigator.deviceMemory, learned}), firstLevel({software, sharp}));
    let level = null;
    /** What is being asked of the computer now: "Economizar bateria" never goes above its own level. */
    const asked = () => Math.max(pace$.level, live$.current.light ? LIGHT : 0);
    /** Applies the level: true when it changed. */
    const settle = () => {
      if (level === asked()) return false;
      level = asked();
      renderer.setPixelRatio(Math.min(sharp, LEVELS[level].ratio));
      renderer.domElement.dataset.quality = level;
      return true;
    };
    settle();
    node.appendChild(renderer.domElement);
    const labels = new CSS2DRenderer();
    labels.domElement.className = 'live-world__labels';
    node.appendChild(labels.domElement);
    const center = new THREE.Vector3(0, 0, 1.5);
    // A real perspective camera, backed off to the closest distance at which the whole funnel is in view.
    const camera = new THREE.PerspectiveCamera(30, 1, .5, 900);
    let corners = [];
    const direction = new THREE.Vector3(-.1, .8, .9).normalize();
    let distance = 100;
    const look = value => {
      camera.position.copy(center).addScaledVector(direction, value);
      camera.lookAt(center);
      camera.updateMatrixWorld();
    };
    const place = () => {
      camera.updateProjectionMatrix();
      let near = 10, far = 800;
      for (let step = 0; step < 24; step += 1) {
        const middle = (near + far) / 2;
        look(middle);
        const fits = corners.every(corner => { const point = corner.clone().project(camera); return Math.abs(point.x) < .95 && Math.abs(point.y) < .88; });
        if (fits) far = middle; else near = middle;
      }
      distance = far;
      look(distance);
    };
    const controls = new OrbitControls(camera, labels.domElement);
    controls.target.copy(center);
    controls.enableDamping = true;
    // A finger going up or down scrolls the page; sideways turns the scene. Without this the scene traps the scroll on touch.
    labels.domElement.style.touchAction = 'pan-y';
    let moved = false, holding = false;   // once someone turns or zooms the view (a plain click does not), a resize must not undo it
    controls.addEventListener('start', () => {holding = true;});
    controls.addEventListener('end', () => {holding = false;});
    controls.addEventListener('change', () => {if (holding) moved = true;});
    controls.minPolarAngle = Math.PI / 7;
    controls.maxPolarAngle = Math.PI / 2.6;
    controls.screenSpacePanning = true;
    const sky = new THREE.HemisphereLight(), sun = new THREE.DirectionalLight('#ffffff');
    sun.position.set(20, 40, 10);
    scene.add(sky, sun);

    const crowd = new Crowd(scene), confetti = new Confetti(scene);
    let drawn = null, drawnKey = '', board = null, boardKey = null, boardWidth = 0, glass = null, stale = true;
    const fit = () => {
      const {width, height} = node.getBoundingClientRect();
      if (!width || !height) return;
      renderer.setSize(width, height, false);   // the CSS sizes the canvas: it must never size its box
      labels.setSize(width, height);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      stale = true;
      if (moved) return;
      const rise = riseOf(live$.current.theme);
      corners = [-LENGTH / 2, LENGTH / 2].flatMap(x => [new THREE.Vector3(x, 4 + levelAt(x, rise), -WIDEST / 2 - 1), new THREE.Vector3(x, 0, LANE_END + 1.5)]);
      if (boardWidth) corners.push(...[-1, 1].map(side => new THREE.Vector3(side * boardWidth / 2, BOARD.y + BOARD.height / 2, BOARD.z)));
      place();
      controls.minDistance = distance * .35;
      controls.maxDistance = distance * 2;
    };
    /** Draws the funnel again when its numbers or its look changed: true when it did. */
    const draw = ({funnel: next, colors: tints, theme: look$, dark, board: url}) => {
      if (url !== boardKey) {
        if (board) { scene.remove(board.group); board.dispose(); }
        boardKey = url; board = null; boardWidth = 0;
        if (url) { board = drawBoard(url, dark, width => {boardWidth = width; fit();}); scene.add(board.group); } else fit();
      }
      const plain = Boolean(LEVELS[level].plain);
      const key = JSON.stringify([plain, look$.funnel, look$.scene, look$.color, look$.flow, next.stages.map(stage => [stage.count, stage.stopped, next.order.map(origin => [origin, stage.origins.get(origin) || 0])])]);
      if (drawn && key === drawnKey) return false;
      const rise = drawn?.rise;
      if (drawn) { scene.remove(drawn.group); disposeTree(drawn.group); }
      if (!plain && ['glass', 'cascade'].includes(look$.funnel)) glass ||= glassLight(renderer);
      drawn = {...drawFunnel(next, tints, look$, {dark, glass: glass?.texture}), rise: riseOf(look$)};
      if (plain) lighten(drawn.group);
      drawnKey = key;
      scene.add(drawn.group);
      sky.color.set(dark ? '#c7d7fe' : '#ffffff'); sky.groundColor.set(dark ? '#293056' : '#dbe6ff'); sky.intensity = dark ? 1.9 : 2.4;
      sun.intensity = dark ? 1.5 : 1.8;
      if (rise !== drawn.rise) fit();
      stale = true;
      return true;
    };

    const figures = new Map();
    let source = null, look$ = null, settled = false;
    /** New visits get a figure and visits gone from the data lose theirs: only when the data or the look changed. */
    const sync = state => {
      const redrawn = draw(state), seen = new Set();
      state.people.forEach(person => {
        seen.add(person.id);
        let figure = figures.get(person.id);
        if (!figure) {
          const seed = hash(person.id);
          figure = {id: person.id, seed, phase: seed * 6, visible: false, where: '', heard: -1, scale: 1, turn: 0, x: 0, y: 0, z: 0, goal: null, out: false, mode: 'read'};
          figures.set(person.id, figure);
        }
        figure.person = person; figure.color = person.color; figure.ring = person.ring;
        figure.kind = characterFor(state.theme, figure.seed);
        if (redrawn) figure.where = '';                    // other widths: whoever is standing finds a place inside the new ones
      });
      figures.forEach((figure, id) => { if (!seen.has(id)) figures.delete(id); });
    };
    draw(live$.current);
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(node);
    let onScreen = true;
    const watcher = new IntersectionObserver(entries => {onScreen = entries[entries.length - 1].isIntersecting; stale = true;});
    watcher.observe(node);

    const raycaster = new THREE.Raycaster(), pointer = new THREE.Vector2();
    let downAt = null, visible = [];
    const down = event => {downAt = [event.clientX, event.clientY];};
    const up = event => {
      if (!downAt || Math.hypot(event.clientX - downAt[0], event.clientY - downAt[1]) > 4) return;   // a drag turned the view
      const rect = labels.domElement.getBoundingClientRect();
      pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1);
      raycaster.setFromCamera(pointer, camera);
      const target = crowd.pick(raycaster, visible);
      if (target) live$.current.onSelect?.(target.id);
    };
    labels.domElement.addEventListener('pointerdown', down);
    labels.domElement.addEventListener('pointerup', up);

    /** One step of one person toward where the visit is; false when not on the board. */
    const advance = (figure, at, delta, pace, state, tally) => {
      const found = placeAt(figure.person, at, live, state.range.hold);
      if (!found) { figure.visible = false; figure.where = ''; figure.heard = -1; return false; }
      const {stage, leaving} = found, {widths, rise} = drawn;
      if (!figure.visible) {
        if (leaving) return false;   // never seen walking in: no need to show it walking out
        // On opening, whoever is already on the site is standing in the stage; everyone after that comes in from the left.
        const start = live && !settled ? spot(stage, widths[stage], figure.seed) : {x: ENTRANCE, z: spot(0, widths[0], figure.seed).z};
        Object.assign(figure, start, {visible: true, where: '', out: false, heard: live && !settled ? stage : -1});
      }
      const where = `${stage}${leaving ? ':out' : ''}`;
      if (figure.where !== where) {
        figure.where = where;
        figure.out = false;
        // Who leaves goes to the border first and then down the lane.
        figure.goal = leaving ? {x: stageX(stage) + (figure.seed - .5) * .8, z: widths[stage] / 2 - .1} : spot(stage, widths[stage], figure.seed);
      }
      if (!leaving) {
        const entry = tally.get(stage) || {count: 0, origins: new Map()};
        entry.count += 1;
        entry.origins.set(figure.person.origin, (entry.origins.get(figure.person.origin) || 0) + 1);
        tally.set(stage, entry);
      }
      let dx = figure.goal.x - figure.x, dz = figure.goal.z - figure.z, gap = Math.hypot(dx, dz);
      if (leaving && !figure.out && gap <= .3) {
        figure.out = true;
        figure.goal = {x: figure.goal.x, z: LANE_END};
        dx = 0; dz = LANE_END - figure.z; gap = Math.abs(dz);
      }
      const moving = gap > .06;
      let facing = (figure.seed - .5) * 1.8;               // standing: more or less toward whoever is watching
      if (moving) {
        const step = Math.min(gap, pace) / gap;
        figure.x += dx * step;
        figure.z += dz * step;
        if (!leaving && figure.x > -LENGTH / 2) figure.z = inside(figure.x, figure.z, widths);
        facing = Math.atan2(dx, dz);
      } else if (leaving) {
        figure.visible = false;
        return false;
      } else if (!reduced && Math.random() < delta * .2) {
        figure.goal = spot(stage, widths[stage], Math.random());   // standing in the stage: a step now and then
      }
      figure.y = groundAt(figure.x, figure.z, widths, rise);
      figure.turn += Math.atan2(Math.sin(facing - figure.turn), Math.cos(facing - figure.turn)) * Math.min(1, delta * 9);
      figure.scale += ((figure.id === state.selectedId ? 1.35 : 1) - figure.scale) * Math.min(1, delta * 8);
      figure.mode = moving ? 'walk' : stage === LAST ? 'wave' : 'read';
      figure.phase += delta * (moving ? 9 : 3);
      // The signal of the path: a note on coming in and on each new stage, and the flourish on converting.
      const reached = figure.x >= -LENGTH / 2 ? stageAt(figure.x) : -1;
      if (!leaving && reached > figure.heard) {
        figure.heard = reached;
        if (reached < LAST) speaker.step(reached);
        else if (!live || !told.current?.has(figure.id)) {   // back on the site after leaving: the same conversion, already told
          told.current?.add(figure.id);
          speaker.win();
          if (state.notices) state.announce(figure.person);
          if (state.theme.confetti && !reduced) confetti.burst(figure.x, figure.y, figure.z);
        }
      }
      return moving;
    };

    let frame, last = performance.now(), lastDraw = 0, replayAt = null, lastClock = 0, lastStatus = 0, said = '', pending = 0;
    const opened = performance.now();
    const seenFrom = new THREE.Matrix4();
    const loop = now => {
      frame = requestAnimationFrame(loop);
      const state = live$.current, passed = now - last;
      last = now;
      pending = Math.min(.25, pending + passed / 1000);
      // A slow computer gets fewer pixels and fewer drawings, never fewer people. The opening and a hidden tab
      // say nothing about the computer.
      if (!onScreen) { if (now - lastDraw < AWAY_MS) return; }
      else if (passed < 3000 && now - opened > WARM_MS && pace$.tick(passed)) learned = pace$.level;
      if (settle()) { fit(); draw(state); figures.forEach(figure => {figure.where = '';}); }
      if (now - lastDraw < LEVELS[level].gap) return;
      controls.update();
      const turned = !camera.matrixWorld.equals(seenFrom);
      if (!stale && !turned && now - lastDraw < CALM_MS && lastDraw && loop.calm && state.people === source && state.theme === look$) return;
      lastDraw = now;
      const delta = pending;
      pending = 0;
      if (state.people !== source || state.theme !== look$) { source = state.people; look$ = state.theme; sync(state); }
      const {from, to} = state.range;
      if (replayAt == null || replayAt < from || replayAt > to) replayAt = from;
      if (state.seek != null) { replayAt = state.seek; state.seek = null; }
      if (!live && state.playing) {
        replayAt += delta * ((to - from) / REPLAY_SECONDS) * state.speed;
        if (replayAt > to) replayAt = from;
      }
      const at = live ? Date.now() : replayAt, tally = new Map();
      const pace = WALK * delta * (live ? 1 : 4.5 * Math.max(1, state.speed));
      let walking = 0;
      figures.forEach(figure => { if (advance(figure, at, delta, pace, state, tally)) walking += 1; });
      settled = true;
      loop.calm = !walking && !confetti.active;
      // The status layer: where the people are, in sentences, a few times a second (not every frame) and only when it changes.
      if (now - lastStatus > 600) {
        lastStatus = now;
        const lines = [...tally.entries()].sort((a, b) => b[0] - a[0]).map(([stage, entry]) => {
          const [origin, count] = [...entry.origins.entries()].sort((a, b) => b[1] - a[1])[0];
          return {stage, label: state.funnel.stages[stage].label, count: entry.count, origin, originCount: count};
        });
        const text = JSON.stringify(lines);
        if (text !== said) { said = text; state.status?.(lines); }
      }
      if (!live && now - lastClock > 250) { lastClock = now; state.clock?.(replayAt); }
      visible = [...figures.values()].filter(figure => figure.visible);
      if (!onScreen) return;                               // scrolled away: the visits go on, nothing is drawn
      if (!reduced) drawn.animated.forEach(tick => tick(delta));
      confetti.tick(delta);
      crowd.draw(visible, reduced);
      renderer.render(scene, camera);
      // The names only move with the camera.
      if (stale || turned) { labels.render(scene, camera); seenFrom.copy(camera.matrixWorld); stale = false; }
    };
    frame = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      watcher.disconnect();
      labels.domElement.removeEventListener('pointerdown', down);
      labels.domElement.removeEventListener('pointerup', up);
      controls.dispose();
      crowd.dispose();
      confetti.dispose();
      board?.dispose();
      glass?.dispose();
      disposeTree(scene);
      renderer.dispose();
      node.replaceChildren();
    };
  }, [live]);

  const gradient = (alpha = '') => `linear-gradient(${mood.top}${alpha},${mood.bottom}${alpha})`;
  const veil = Math.round(blur.veil * 255).toString(16).padStart(2, '0');
  const soundText = {off: 'Ligar som', waiting: 'Som ligado: toque na tela', on: 'Som ligado'}[soundMode];
  return <div className="live-world">
    <div ref={frameRef} className={`live-world__frame${full ? ' is-full' : ''}${mood.dark ? ' is-dark' : ''}`}>
      <div className="live-world__backdrop" aria-hidden="true" style={{background: gradient()}}>
        {picture && background.place === 'backdrop' && <><i style={{backgroundImage: `url("${picture}")`, filter: blur.px ? `blur(${blur.px}px)` : undefined, inset: -2 * blur.px}}/><u style={{background: gradient(veil)}}/></>}
      </div>
      <div className="live-world__tools">
        <button type="button" data-sound aria-pressed={soundMode !== 'off'} className={soundMode === 'on' ? 'is-on' : ''} aria-label={soundText} onClick={onToggleSound} title="Um som na entrada, um em cada etapa e um especial na conversão">
          {soundMode === 'off' ? <VolumeX size={16}/> : <VolumeMax size={16}/>}<span>{soundText}</span></button>
        {document.fullscreenEnabled && <button type="button" onClick={toggleFull}>{full ? 'Sair da tela cheia' : 'Tela cheia'}</button>}
      </div>
      <div ref={box} className="live-world__canvas" role="img" aria-label={`Funil 3D: ${funnel.stages.map(stage => `${stage.label.toLowerCase()} ${visitsText(stage.count)}`).join(', ')}`}/>
      <Status clock$={clock$} status$={status$} live={live}/>
      {wins.length > 0 && <ul className="live-world__wins" aria-live={live ? 'polite' : 'off'}>{wins.map(item => <li key={item.key}><strong>{live ? 'Nova conversão' : 'Conversão'}</strong><span>{item.kind} · {item.origin}</span></li>)}</ul>}
      {live && !people.some(person => person.active) && <p className="live-world__empty">Ninguém no site agora. Os números são das visitas da janela; para ver o movimento, escolha 1 dia, Ontem, 1 semana ou Mês.</p>}
    </div>
    {!live && <div className="live-world__player">
      <button type="button" onClick={() => setPlaying(value => !value)}>{playing ? 'Pausar' : 'Reproduzir'}</button>
      <Scrubber clock$={clock$} range={range} onSeek={at => {live$.current.seek = at;}}/>
      <select value={speed} onChange={event => setSpeed(Number(event.target.value))} aria-label="Velocidade do replay">
        {[.5, 1, 2, 4].map(value => <option key={value} value={value}>{String(value).replace('.', ',')}×</option>)}</select>
    </div>}
    {whole && <p className="live-world__partial" role="note">O funil conta as <b>{number(funnel.total)}</b> visitas do período. {live ? <>Os bonequinhos são as <b>{number(people.length)}</b> mais recentes.</> : <>O replay mostra <b>{number(people.length)}</b> delas, de {when(range.from)} a {when(range.last)}{people.length > listed ? ', espalhadas pelos últimos dias' : ''}.</>}</p>}
    <StagePanel funnel={funnel} colors={colors} pageName={pageName}/>
    <p className="live-world__hint">{live
      ? 'Cada bonequinho é uma pessoa no site agora, na cor da origem, na etapa mais avançada da visita. Anel verde: converteu; laranja: voltou ao site. Arraste para girar, role para aproximar, clique numa pessoa para ver a visita.'
      : `Replay de ${when(range.from)} a ${when(range.to)} em cerca de ${Math.round(REPLAY_SECONDS / speed)} s, com ${people.length} visitas. Os números são do conjunto, não do momento do replay. Clique numa pessoa para ver a visita.`}</p>
  </div>;
});
