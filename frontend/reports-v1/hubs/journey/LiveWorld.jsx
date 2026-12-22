import React, {useEffect, useMemo, useRef, useState} from 'react';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import {CSS2DObject, CSS2DRenderer} from 'three/examples/jsm/renderers/CSS2DRenderer.js';
import {LAST, buildFunnel, conversionLabel, placeAt, stageWidth, strips, visitStage} from './liveFunnel.js';
import {number} from '../shared.jsx';
import './live-world.css';

/*
 * Vista 3D do Ao vivo: a funnel lying on the floor, from left to right. Each stage is as wide as the visits that reached
 * it (one strip per origin, in its colour) and what is lost between two stages leaves by a side lane, so the narrowing
 * and the loss are both on screen. Every visit is a small person in its origin's colour, who goes as far as the visit
 * went and walks out there. Live: people stand in the stage they reached. Replay: the window's visits play back
 * compressed into about a minute and a half, with a clock, a scrubber and speed control.
 *
 * The scene is built once; the funnel is redrawn only when its numbers change and the people are synced every frame
 * from a ref, so the 10 s refresh never resets the camera or makes anyone jump.
 */
const STAGE_LENGTH = 8;
const TAPER = 4;                  // between two stages, where the funnel narrows
const WIDEST = 16, THINNEST = 1.8;
const FLOOR = .5;
const LANE_END = WIDEST / 2 + 4;  // where the side lanes end and people disappear
const LANE_MAX = STAGE_LENGTH * .85, LANE_MIN = .5;
const LENGTH = STAGE_LENGTH * (LAST + 1) + TAPER * LAST;
const WALK = 3.2;                 // units per second
const REPLAY_SECONDS = 90;        // whole window at 1×
const PERSON_SCALE = 1.5;         // people big enough to see and click with the whole funnel in view
const HOLD_SECONDS = 4;           // in a replay at 1×, a visit stays on screen at least this long (real seconds)
const ITEMS = 4;                  // lines of each stage in the panel under the scene

const stageX = index => index * (STAGE_LENGTH + TAPER) - LENGTH / 2 + STAGE_LENGTH / 2;
const percent = value => `${value.toLocaleString('pt-BR', {maximumFractionDigits: value < 10 ? 1 : 0})}%`;
const visitsText = count => `${number(count)} ${count === 1 ? 'visita' : 'visitas'}`;

const hash = text => { let value = 2166136261; for (const char of String(text)) value = Math.imul(value ^ char.charCodeAt(0), 16777619); return (value >>> 0) / 4294967295; };
/** A place to stand inside a stage; `seed` keeps each person's place. */
const spot = (index, width, seed) => new THREE.Vector3(stageX(index) + (seed - .5) * (STAGE_LENGTH - 1.6), FLOOR,
  (((seed * 7.233) % 1) - .5) * Math.max(.4, width - 1.4));

const SKINS = ['#f2d3bd', '#e0ac8a', '#c68863', '#8d5a3b', '#f6dcc8', '#b07250'];
const HAIRS = ['#2b1d14', '#4a3123', '#101828', '#7a4b26', '#c79a5b', '#5b5b5b'];

/** A low-poly person: torso in the origin's colour, legs and arms on pivots so they can walk, read and wave. */
function makePerson(color, ring, seed) {
  const pick = list => list[Math.floor(seed * 997) % list.length];
  const flat = (value, roughness = .7) => new THREE.MeshStandardMaterial({color: value, roughness, flatShading: true});
  const cloth = flat(color, .6), pants = flat('#344054', .85), skin = flat(pick(SKINS)), hair = flat(pick(HAIRS), .9);
  const group = new THREE.Group();
  const limb = (material, length, radius) => {
    const pivot = new THREE.Group();
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius * .8, length, 6), material);
    mesh.position.y = -length / 2;
    pivot.add(mesh);
    return pivot;
  };
  const legs = [-.1, .1].map(x => { const leg = limb(pants, .56, .085); leg.position.set(x, .62, 0); return leg; });
  const arms = [-.29, .29].map(x => { const arm = limb(cloth, .5, .065); arm.position.set(x, 1.14, 0); return arm; });
  const hand = new THREE.Mesh(new THREE.BoxGeometry(.1, .17, .03), flat('#101828', .4));   // the phone, held up when reading
  hand.position.set(0, -.5, .05);
  arms[1].add(hand);
  const torso = new THREE.Mesh(new THREE.CylinderGeometry(.21, .25, .58, 7), cloth);
  torso.position.y = .9;
  const head = new THREE.Group();
  head.position.y = 1.36;
  const face = new THREE.Mesh(new THREE.IcosahedronGeometry(.2, 1), skin);
  const cap = new THREE.Mesh(new THREE.SphereGeometry(.215, 8, 6, 0, Math.PI * 2, 0, Math.PI / 2.1), hair);
  cap.position.y = .03;
  cap.rotation.x = -.25;
  head.add(face, cap);
  const shadow = new THREE.Mesh(new THREE.CircleGeometry(.38, 16), new THREE.MeshBasicMaterial({color: '#101828', transparent: true, opacity: .16}));
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = .02;
  group.add(torso, head, shadow, ...legs, ...arms);
  let halo = null;
  if (ring) {
    halo = new THREE.Mesh(new THREE.TorusGeometry(.22, .05, 8, 24), new THREE.MeshStandardMaterial({color: ring, emissive: ring, emissiveIntensity: .6}));
    halo.rotation.x = Math.PI / 2;
    halo.position.y = 1.82;
    group.add(halo);
  }
  return {group, torso, head, legs, arms, hand, halo};
}

/** Pose for the frame: walking (legs and arms swing), waving in a conversion place, or reading on the phone. */
function pose(figure, mode, phase, reduced) {
  const swing = reduced ? 0 : Math.sin(phase);
  const [legL, legR] = figure.legs, [armL, armR] = figure.arms;
  figure.hand.visible = mode === 'read';
  if (mode === 'walk') {
    legL.rotation.x = swing * .7; legR.rotation.x = -swing * .7;
    armL.rotation.set(-swing * .6, 0, -.08); armR.rotation.set(swing * .6, 0, .08);
    figure.torso.position.y = .9 + Math.abs(swing) * .04;
    figure.head.rotation.x = 0;
  } else if (mode === 'wave') {
    legL.rotation.x = 0; legR.rotation.x = 0;
    armL.rotation.set(0, 0, -.12);
    armR.rotation.set(0, 0, 2.6 + (reduced ? 0 : Math.sin(phase * 2.5) * .35));
    figure.torso.position.y = .9 + (reduced ? 0 : Math.max(0, Math.sin(phase * 1.2)) * .1);
    figure.head.rotation.x = -.15;
  } else {
    legL.rotation.x = 0; legR.rotation.x = 0;
    armL.rotation.set(0, 0, -.1);
    armR.rotation.set(-1.15, 0, .25);
    figure.torso.position.y = .9 + (reduced ? 0 : Math.sin(phase * .5) * .01);
    figure.head.rotation.x = .35 + (reduced ? 0 : Math.sin(phase * .3) * .05);   // looking down at the phone
  }
}

const disposeTree = object => object.traverse(item => {
  item.geometry?.dispose?.();
  [].concat(item.material || []).forEach(material => {material.map?.dispose?.(); material.dispose?.();});
});

/** A flat block with the given outline ([x, z] points) and height. */
function block(points, height, material) {
  const shape = new THREE.Shape(points.map(([x, z]) => new THREE.Vector2(x, -z)));
  const geometry = new THREE.ExtrudeGeometry(shape, {depth: height, bevelEnabled: false});
  geometry.rotateX(-Math.PI / 2);
  return new THREE.Mesh(geometry, material);
}

function tag(kind, lines, x, y, z) {
  const node = document.createElement('div');
  node.className = `live-world__tag is-${kind}`;
  lines.forEach(([name, text]) => { const line = document.createElement(name); line.textContent = text; node.append(line); });
  const label = new CSS2DObject(node);
  label.position.set(x, y, z);
  return label;
}

/** The funnel itself: stages, the tapers between them, the lanes of who left, and the names. */
function drawFunnel(funnel, colors) {
  const group = new THREE.Group();
  const solid = (color, opacity = 1) => new THREE.MeshStandardMaterial({color, roughness: .85, transparent: opacity < 1, opacity});
  // Lighter than the clothes: the people in the same colour must stand out from the floor.
  const pale = origin => new THREE.Color(colors.get(origin)).lerp(new THREE.Color('#ffffff'), .28);
  const widths = funnel.stages.map(stage => stageWidth(stage.count, funnel.total, WIDEST, THINNEST));
  const parts = funnel.stages.map((stage, index) => strips(stage, funnel.order, widths[index]));
  funnel.stages.forEach((stage, index) => {
    const x = stageX(index), from = x - STAGE_LENGTH / 2, to = x + STAGE_LENGTH / 2, half = widths[index] / 2;
    if (!stage.count) group.add(block([[from, -half], [to, -half], [to, half], [from, half]], FLOOR * .5, solid('#e4e7ec')));
    parts[index].forEach(({origin, from: a, to: b}, order) => {
      if (b <= a) return;
      group.add(block([[from, a], [to, a], [to, b], [from, b]], FLOOR, solid(pale(origin))));
      const next = parts[index + 1]?.[order];
      if (next && next.to > next.from) group.add(block([[to, a], [to + TAPER, next.from], [to + TAPER, next.to], [to, b]], FLOOR * .7, solid(pale(origin), .6)));
    });
    // A low wall at the back: it follows the narrowing and leaves the front open for who walks out.
    const wall = solid(index === LAST ? '#a6f4c5' : '#c7d7fe', .9);
    group.add(block([[from, -half - .25], [to, -half - .25], [to, -half], [from, -half]], 1.5, wall));
    if (index < LAST) {
      const far = widths[index + 1] / 2;
      group.add(block([[to, -half - .25], [to + TAPER, -far - .25], [to + TAPER, -far], [to, -half]], 1.5, wall));
      if (stage.stopped) {
        const lane = Math.max(LANE_MIN, LANE_MAX * stage.stopped / funnel.total) / 2;
        group.add(block([[x - lane, half], [x + lane, half], [x + lane, LANE_END], [x - lane, LANE_END]], .12, solid('#fda29b', .55)));
        group.add(tag('lost', [['strong', number(stage.stopped)], ['span', stage.stopped === 1 ? 'parou aqui' : 'pararam aqui']], x, .2, LANE_END + .8));
      }
      const next = funnel.stages[index + 1];
      if (next.kept != null) group.add(tag('kept', [['strong', percent(next.kept)], ['span', next.count === 1 ? 'seguiu' : 'seguiram']], to + TAPER / 2, 1.6, 0));
    } else if (stage.count) {
      const arch = new THREE.Mesh(new THREE.TorusGeometry(Math.max(1.6, Math.min(3, half)), .18, 8, 32, Math.PI), new THREE.MeshStandardMaterial({color: '#12b76a', emissive: '#12b76a', emissiveIntensity: .35}));
      arch.position.set(to - .3, FLOOR, 0);
      arch.rotation.y = Math.PI / 2;
      group.add(arch);
    }
    group.add(tag(index === LAST ? 'signal' : 'stage', [['strong', stage.label], ['em', number(stage.count)]], x, 3.4, -WIDEST / 2 - .6));
  });
  return {group, widths};
}

/** The same funnel in words: who came, what took people forward and where they stopped. */
function StagePanel({funnel, colors, pageName}) {
  // Two pages with the same title: add the address so they differ.
  const pageLabel = (key, keys) => (keys.filter(other => pageName(other) === pageName(key)).length > 1 ? `${pageName(key)} · ${key}` : pageName(key));
  const name = (stage, key) => (stage.id === 'arrived' ? key : stage.id === 'converted' ? conversionLabel(key) : pageLabel(key, stage.items.map(([item]) => item)));
  return <ol className="live-funnel" aria-label="Etapas do funil">{funnel.stages.map((stage, index) => {
    const rest = stage.items.length - ITEMS;
    return <li key={stage.id} className={`is-${stage.id}${stage.count ? '' : ' is-empty'}`}>
      <header><h3>{stage.label}</h3><b>{number(stage.count)}</b></header>
      <p>{stage.rule}{stage.kept != null && <> · <strong>{percent(stage.kept)}</strong> da etapa anterior</>}</p>
      {stage.items.length > 0 && <ul>{stage.items.slice(0, ITEMS).map(([key, count]) => <li key={key} title={index && index < LAST ? key : undefined}>
        <span>{name(stage, key)}</span><b>{number(count)}</b>
        <i><u style={{width: `${100 * count / stage.items[0][1]}%`, background: index ? undefined : colors.get(key)}}/></i></li>)}</ul>}
      {stage.skipped > 0 && <small><b>{number(stage.skipped)}</b> {stage.skipped === 1 ? 'foi' : 'foram'} direto para uma etapa seguinte</small>}
      {rest > 0 && <small>e mais {rest}</small>}
      {stage.stopped > 0 && <small className="live-funnel__lost"><b>{number(stage.stopped)}</b> {stage.stopped === 1 ? 'parou' : 'pararam'} aqui, mais em <em title={stage.stops[0][0]}>{pageLabel(stage.stops[0][0], stage.stops.map(([item]) => item))}</em> ({number(stage.stops[0][1])})</small>}
      {stage.here > 0 && index < LAST && <small><b>{number(stage.here)}</b> ainda no site</small>}
    </li>;
  })}</ol>;
}

export default function LiveWorld({sessions, periodTotal, intent, pageName, colorOf, onSelect, selectedId, live, windowStart, windowEnd}) {
  const box = useRef(null);
  const frameRef = useRef(null);
  const [full, setFull] = useState(false);
  useEffect(() => {
    const sync = () => setFull(document.fullscreenElement === frameRef.current);
    document.addEventListener('fullscreenchange', sync);
    return () => document.removeEventListener('fullscreenchange', sync);
  }, []);
  const toggleFull = () => (document.fullscreenElement ? document.exitFullscreen() : frameRef.current?.requestFullscreen?.())?.catch?.(() => {});
  const [clock, setClock] = useState(null);
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(1);
  const [status, setStatus] = useState([]);
  const people = useMemo(() => sessions.filter(session => !session.bot).map(session => ({
    id: session.session_id, active: session.active, color: colorOf(session), origin: session.origin_label,
    ring: session.signals?.length ? '#12b76a' : session.returning ? '#f79009' : null,
    start: Date.parse(session.started_at), end: Date.parse(session.last_seen_at), ...visitStage(session, intent),
  })).filter(person => Number.isFinite(person.start) && Number.isFinite(person.end)), [sessions, colorOf, intent]);
  const funnel = useMemo(() => buildFunnel(people), [people]);
  const colors = useMemo(() => new Map(people.map(person => [person.origin, person.color])), [people]);
  const range = useMemo(() => {
    if (!people.length) return {from: Date.now() - 3600000, to: Date.now(), last: Date.now(), hold: 0};
    const first = Math.min(...people.map(person => person.start));
    const last = Math.max(...people.map(person => person.end));
    const from = Math.max(Date.parse(windowStart) || first, first - 60000);
    const hold = Math.max(30000, ((last - from) / REPLAY_SECONDS) * HOLD_SECONDS);
    return {from, to: last + hold, last, hold};
  }, [people, windowStart, windowEnd]);
  const live$ = useRef({});
  Object.assign(live$.current, {people, selectedId, onSelect, range, playing, speed, funnel, colors, clock: setClock, status: setStatus});

  useEffect(() => {
    const node = box.current;
    if (!node) return undefined;
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#eef4ff');
    let renderer;
    try { renderer = new THREE.WebGLRenderer({antialias: true}); } catch { node.textContent = 'Este navegador não abriu o 3D (WebGL desligado). O funil está em números logo abaixo.'; return undefined; }
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    node.appendChild(renderer.domElement);
    const labels = new CSS2DRenderer();
    labels.domElement.className = 'live-world__labels';
    node.appendChild(labels.domElement);
    const center = new THREE.Vector3(0, 0, 1.5);
    // A real perspective camera, backed off to the closest distance at which the whole funnel is in view.
    const camera = new THREE.PerspectiveCamera(30, 1, .5, 900);
    const corners = [-LENGTH / 2, LENGTH / 2].flatMap(x => [[4, -WIDEST / 2 - 1], [0, LANE_END + 1.5]].map(([y, z]) => new THREE.Vector3(x, y, z)));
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
        const inside = corners.every(corner => { const point = corner.clone().project(camera); return Math.abs(point.x) < .95 && Math.abs(point.y) < .88; });
        if (inside) far = middle; else near = middle;
      }
      distance = far;
      look(distance);
    };
    place();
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
    scene.add(new THREE.HemisphereLight('#ffffff', '#dbe6ff', 2.4));
    const sun = new THREE.DirectionalLight('#ffffff', 1.8);
    sun.position.set(20, 40, 10);
    scene.add(sun);
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(600, 600), new THREE.MeshBasicMaterial({color: '#eef4ff'}));
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = -.05;
    scene.add(ground);
    let drawn = null, drawnKey = '';
    const clear = () => {
      if (!drawn) return;
      drawn.group.traverse(item => item.element?.remove());   // the names are page elements: they do not leave with the group
      scene.remove(drawn.group);
      disposeTree(drawn.group);
    };
    const draw = ({funnel: next, colors: tints}) => {
      const key = JSON.stringify(next.stages.map(stage => [stage.count, stage.stopped, next.order.map(origin => [origin, stage.origins.get(origin) || 0])]));
      if (drawn && key === drawnKey) return false;
      clear();
      drawn = drawFunnel(next, tints);
      drawnKey = key;
      scene.add(drawn.group);
      return true;
    };
    const figures = new Map();
    const fit = () => {
      const {width, height} = node.getBoundingClientRect();
      if (!width || !height) return;
      renderer.setSize(width, height, false);   // the CSS sizes the canvas: it must never size its box
      labels.setSize(width, height);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      if (moved) return;
      place();
      controls.minDistance = distance * .35;
      controls.maxDistance = distance * 2;
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(node);
    const raycaster = new THREE.Raycaster(), pointer = new THREE.Vector2();
    let downAt = null;
    const down = event => {downAt = [event.clientX, event.clientY];};
    const up = event => {
      if (!downAt || Math.hypot(event.clientX - downAt[0], event.clientY - downAt[1]) > 4) return;   // a drag turned the view
      const rect = labels.domElement.getBoundingClientRect();
      pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1);
      raycaster.setFromCamera(pointer, camera);
      const meshes = [];
      figures.forEach(figure => { if (figure.group.visible) figure.group.traverse(item => { if (item.isMesh) meshes.push(item); }); });
      let target = raycaster.intersectObjects(meshes, false)[0]?.object;
      while (target && !target.userData.personId) target = target.parent;
      if (target) live$.current.onSelect?.(target.userData.personId);
    };
    labels.domElement.addEventListener('pointerdown', down);
    labels.domElement.addEventListener('pointerup', up);
    let frame, last = performance.now(), replayAt = null, lastClock = 0, lastStatus = 0, source = null;
    const loop = now => {
      const delta = Math.min(.1, (now - last) / 1000);
      last = now;
      const state = live$.current;
      if (state.funnel !== source) {
        source = state.funnel;
        // Other widths: whoever is standing finds a place inside the new ones.
        if (draw(state)) figures.forEach(figure => {figure.where = '';});
      }
      const {from, to} = state.range;
      if (replayAt == null || replayAt < from || replayAt > to) replayAt = from;
      if (state.seek != null) { replayAt = state.seek; state.seek = null; }
      if (!live && state.playing) {
        replayAt += delta * ((to - from) / REPLAY_SECONDS) * state.speed;
        if (replayAt > to) replayAt = from;
      }
      const at = live ? Date.now() : replayAt;
      // Sync the people: new visits get a figure, visits gone from the data lose theirs.
      const seen = new Set();
      state.people.forEach(person => {
        seen.add(person.id);
        let figure = figures.get(person.id);
        if (figure && figure.person.ring !== person.ring) {   // just converted: the figure gets its ring
          scene.remove(figure.group);
          disposeTree(figure.group);
          const kept = {where: figure.where, target: figure.target, phase: figure.phase, spot: figure.group.position.clone(), visible: figure.group.visible};
          figure = {...makePerson(person.color, person.ring, hash(person.id)), seed: hash(person.id), where: kept.where, target: kept.target, phase: kept.phase};
          figure.group.position.copy(kept.spot);
          figure.group.visible = kept.visible;
        } else if (!figure) {
          figure = {...makePerson(person.color, person.ring, hash(person.id)), seed: hash(person.id), where: '', target: null, phase: hash(person.id) * 6};
          figure.group.visible = false;
        }
        if (figures.get(person.id) !== figure) {
          figure.group.userData.personId = person.id;
          scene.add(figure.group);
          figures.set(person.id, figure);
        }
        figure.person = person;
      });
      figures.forEach((figure, id) => { if (!seen.has(id)) { scene.remove(figure.group); disposeTree(figure.group); figures.delete(id); } });
      const tally = new Map();
      const pace = WALK * delta * (live ? 1 : 4.5 * Math.max(1, state.speed));
      figures.forEach(figure => {
        const found = placeAt(figure.person, at, live, state.range.hold);
        if (!found) { figure.group.visible = false; figure.where = ''; return; }
        const {stage, leaving} = found, width = drawn.widths[stage];
        if (!figure.group.visible) {
          if (leaving) return;   // never seen walking in: no need to show it walking out
          // Live, whoever is already on the site is standing in the stage; in the replay everyone comes from the left.
          figure.group.position.copy(live ? spot(stage, width, figure.seed) : new THREE.Vector3(-LENGTH / 2 - 2.5, FLOOR, spot(0, drawn.widths[0], figure.seed).z));
          figure.group.visible = true;
        }
        const where = `${stage}${leaving ? ':out' : ''}`;
        if (figure.where !== where) {
          figure.where = where;
          figure.target = spot(stage, width, figure.seed);
          if (leaving) figure.target.set(stageX(stage) + (figure.seed - .5) * .8, FLOOR, LANE_END);
        }
        if (!leaving) {
          const entry = tally.get(stage) || {count: 0, origins: new Map()};
          entry.count += 1;
          entry.origins.set(figure.person.origin, (entry.origins.get(figure.person.origin) || 0) + 1);
          tally.set(stage, entry);
        }
        const toward = figure.target.clone().sub(figure.group.position);
        toward.y = 0;
        const gap = toward.length(), moving = gap > .06;
        if (moving) {
          toward.normalize();
          figure.group.position.addScaledVector(toward, Math.min(gap, pace));
          figure.group.rotation.y = Math.atan2(toward.x, toward.z);
        } else if (leaving) {
          figure.group.visible = false;
        } else if (!reduced && Math.random() < delta * .2) {
          figure.target = spot(stage, width, Math.random());   // standing in the stage: a step now and then
        }
        figure.phase += delta * (moving ? 9 : 3);
        pose(figure, moving ? 'walk' : stage === LAST ? 'wave' : 'read', figure.phase, reduced);
        if (figure.halo && !reduced) figure.halo.rotation.z += delta * 2;
        figure.group.scale.setScalar(PERSON_SCALE * (figure.person.id === state.selectedId ? 1.35 : 1));
      });
      // The status layer: where the people are, in sentences, a few times a second (not every frame).
      if (now - lastStatus > 600) {
        lastStatus = now;
        state.status?.([...tally.entries()].sort((a, b) => b[0] - a[0]).map(([stage, entry]) => {
          const [origin, count] = [...entry.origins.entries()].sort((a, b) => b[1] - a[1])[0];
          return {stage, label: state.funnel.stages[stage].label, count: entry.count, origin, originCount: count};
        }));
      }
      if (!live && now - lastClock > 250) { lastClock = now; state.clock?.(replayAt); }
      controls.update();
      renderer.render(scene, camera);
      labels.render(scene, camera);
      frame = requestAnimationFrame(loop);
    };
    frame = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      labels.domElement.removeEventListener('pointerdown', down);
      labels.domElement.removeEventListener('pointerup', up);
      controls.dispose();
      disposeTree(scene);
      renderer.dispose();
      node.replaceChildren();
    };
  }, [live]);

  const progress = clock != null && range.to > range.from ? (clock - range.from) / (range.to - range.from) : 0;
  const when = value => new Date(value).toLocaleString('pt-BR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
  return <div className="live-world">
    <div ref={frameRef} className={`live-world__frame${full ? ' is-full' : ''}`}>
      {document.fullscreenEnabled && <button type="button" className="live-world__full" onClick={toggleFull}>{full ? 'Sair da tela cheia' : 'Tela cheia'}</button>}
      <div ref={box} className="live-world__canvas" role="img" aria-label={`Funil 3D: ${funnel.stages.map(stage => `${stage.label.toLowerCase()} ${visitsText(stage.count)}`).join(', ')}`}/>
      <ul className="live-world__status" aria-live={live ? 'polite' : 'off'}>
        {!live && clock && <li className="is-clock">{when(clock)}</li>}
        {status.map(item => <li key={item.stage} className={item.stage === LAST ? 'is-signal' : ''}>
          <b>{item.count}</b> em “{item.label}”<small> · {item.count === 1 || item.originCount === item.count ? item.origin : `maioria de ${item.origin}`}</small></li>)}
      </ul>
      {live && !people.some(person => person.active) && <p className="live-world__empty">Ninguém no site agora. Os números são das visitas da janela; para ver o movimento, escolha 1 dia, Ontem, 1 semana ou Mês.</p>}
    </div>
    {!live && <div className="live-world__player">
      <button type="button" onClick={() => setPlaying(value => !value)}>{playing ? 'Pausar' : 'Reproduzir'}</button>
      <input type="range" min="0" max="1000" value={Math.round(progress * 1000)} aria-label="Momento do replay"
        onChange={event => {live$.current.seek = range.from + (Number(event.target.value) / 1000) * (range.to - range.from);}}/>
      <span className="live-world__clock">{clock ? when(clock) : '—'}</span>
      <select value={speed} onChange={event => setSpeed(Number(event.target.value))} aria-label="Velocidade do replay">
        {[.5, 1, 2, 4].map(value => <option key={value} value={value}>{String(value).replace('.', ',')}×</option>)}</select>
    </div>}
    {periodTotal > people.length && <p className="live-world__partial" role="note">Funil das <b>{number(people.length)}</b> visitas carregadas, de {when(range.from)} a {when(range.last)}. O período inteiro tem <b>{number(periodTotal)}</b>; as outras páginas ficam no fim da lista de visitas.</p>}
    <StagePanel funnel={funnel} colors={colors} pageName={pageName}/>
    <p className="live-world__hint">{live
      ? 'Cada bonequinho é uma pessoa no site agora, na cor da origem, na etapa mais avançada da visita. Anel verde: converteu; laranja: voltou ao site. Arraste para girar, role para aproximar, clique numa pessoa para ver a visita.'
      : `Replay de ${when(range.from)} a ${when(range.to)} em cerca de ${Math.round(REPLAY_SECONDS / speed)} s, com as ${people.length} visitas desta página da lista. Os números são do conjunto, não do momento do replay. Clique numa pessoa para ver a visita.`}</p>
  </div>;
}
