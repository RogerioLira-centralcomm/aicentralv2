import React, {useEffect, useMemo, useRef, useState} from 'react';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import {CSS2DObject, CSS2DRenderer} from 'three/examples/jsm/renderers/CSS2DRenderer.js';
import './live-world.css';

/*
 * Vista 3D do Ao vivo (estudo): each page is an island, the conversion places (sign-up site, WhatsApp, contact) are
 * green islands on the right, and every visit is a small person in its origin's colour walking from the entrance to
 * the pages it saw, in order. Live: people stand where they are now and walk out when their visit ends. Replay: the
 * window's visits play back compressed into about a minute and a half, with a clock, a scrubber and speed control.
 *
 * The scene is built once per set of islands; the people are synced into it every frame from a ref, so the 10 s
 * refresh of the Ao vivo never resets the camera or makes anyone jump.
 */
const MAX_ROOMS = 8;
const SPACING = 10.5;
const ROW_SPACING = 14;           // rows are farther apart: seen from the front, depth looks shorter and names would overlap
const ROOM = 7;
const WALK = 3.2;                 // units per second
const REPLAY_SECONDS = 90;        // whole window at 1×
const PERSON_SCALE = 1.9;         // people big enough to see and click with the whole site in view
const HOLD_SECONDS = 4;           // in a replay at 1×, a visit stays on screen at least this long (real seconds)
const SIGNAL_ROOMS = {signup: 'Foi se inscrever', whatsapp: 'No WhatsApp', contact: 'Contato'};
const COLUMN_MAX = 7;             // height of the busiest room's column, in scene units
const COLUMN_WIDTH = ROOM * .34;
const FLOW_MIN = .3, FLOW_MAX = 4.5;   // width of the thinnest and the busiest path between two rooms

const pageKey = path => (String(path || '/').split('?')[0].replace(/\/+$/, '') || '/').toLowerCase();
export const stepRoom = step => {
  if (step.signal && SIGNAL_ROOMS[step.signal]) return `signal:${step.signal}`;
  if (step.kind === 'contact_click') return 'signal:contact';
  if (step.kind === 'page_view') return `page:${pageKey(step.path)}`;
  return null;
};

/** Islands: the most visited pages, "Outras páginas", the conversion places and the entrance, on a grid. */
export function buildRooms(people, pageName) {
  const counts = new Map();
  people.forEach(person => person.timeline.forEach(step => {
    if (step.room.startsWith('page:')) counts.set(step.room, (counts.get(step.room) || 0) + 1);
  }));
  const top = [...counts.entries()].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).slice(0, MAX_ROOMS).map(([key]) => key).sort();
  const columns = Math.max(3, Math.ceil(Math.sqrt(top.length + 1)) + 1);   // wider than deep: the stage is a wide screen
  const rows = Math.ceil((top.length + 1) / columns);
  const rooms = new Map();
  const names = top.map(key => pageName(key.slice(5)));
  // Two pages with the same title (the same landing page under /cbm and /cbb): add the address so they differ.
  const label = (key, index) => names.filter(name => name === names[index]).length > 1 ? `${names[index]} · ${key.slice(5)}` : names[index];
  [...top, 'page:*'].forEach((key, index) => rooms.set(key, {key, kind: key === 'page:*' ? 'other' : 'page',
    label: key === 'page:*' ? 'Outras páginas' : label(key, index), col: index % columns, row: Math.floor(index / columns)}));
  Object.entries(SIGNAL_ROOMS).forEach(([signal, label], index) => rooms.set(`signal:${signal}`,
    {key: `signal:${signal}`, kind: 'signal', label, col: columns + .3, row: index * Math.max(1, (rows - 1) / 2)}));
  rooms.set('entrance', {key: 'entrance', kind: 'entrance', label: 'Entrada', col: -1.25, row: (rows - 1) / 2});
  rooms.forEach(room => {room.x = room.col * SPACING; room.z = room.row * ROW_SPACING;});
  return rooms;
}

/** Unordered pair of rooms: the key that links a path (stripe) to the flow counted between the two rooms. */
export const pairKey = (a, b) => [a, b].sort().join('|');

/**
 * Volume of the window: unique visits per room (conversion places too, as people who reached them), and the number of
 * passages between each pair of rooms, both directions together. The entrance counts every visit.
 */
export function buildVolume(people, rooms) {
  const visits = new Map([['entrance', people.length]]);
  const flows = new Map();
  const roomOf = key => (rooms.has(key) ? key : key.startsWith('page:') && rooms.has('page:*') ? 'page:*' : null);
  people.forEach(person => {
    const seen = new Set();
    let previous = 'entrance';
    person.timeline.forEach(step => {
      const key = roomOf(step.room);
      if (!key) return;
      if (!seen.has(key)) { seen.add(key); visits.set(key, (visits.get(key) || 0) + 1); }
      if (key !== previous) { const pair = pairKey(previous, key); flows.set(pair, (flows.get(pair) || 0) + 1); }
      previous = key;
    });
  });
  const maxVisits = Math.max(1, ...visits.values());
  const maxFlow = Math.max(1, ...flows.values());
  return {visits, flows, maxVisits, maxFlow};
}

/**
 * Where a visit is at time `at` (ms): a room key, 'exit' while walking out, or null (not there).
 * In a replay a visit lasts at least `hold` ms of window time (a few real seconds), its steps spread over it, so a
 * one-page visit of 20 seconds is still seen walking in, standing in its page and walking out.
 */
export function placeAt(person, at, live, hold = 0) {
  const steps = person.timeline, last = steps[steps.length - 1];
  if (!steps.length) return null;
  if (live) return person.active ? last.room : at - last.at < 5 * 60000 ? 'exit' : null;
  const start = steps[0].at, raw = last.at - start, span = Math.max(raw, hold * .65);
  if (at < start || at > start + span + hold * .35) return null;
  if (at > start + span) return 'exit';
  let current = steps[0].room;
  steps.forEach((step, index) => {
    const when = raw > 0 ? start + ((step.at - start) / raw) * span : start + (index / steps.length) * span;
    if (when <= at) current = step.room;
  });
  return current;
}

const hash = text => { let value = 2166136261; for (const char of String(text)) value = Math.imul(value ^ char.charCodeAt(0), 16777619); return (value >>> 0) / 4294967295; };
const spot = (room, seed) => {
  const share = (seed * 7.233) % 1, entrance = room.kind === 'entrance';
  // Beside the volume column: inside or behind it nobody is seen, and in front the island's name covers them.
  const inner = entrance ? .6 : COLUMN_WIDTH * Math.SQRT1_2 + .4, outer = entrance ? 2 : ROOM / 2 - .4;
  const angle = entrance ? seed * Math.PI * 2 : (seed < .5 ? 0 : Math.PI) + (seed < .5 ? 1 : -1) * (((seed * 2) % 1) * 1.3 - .9);
  const radius = inner + share * (outer - inner);
  return new THREE.Vector3(room.x + Math.cos(angle) * radius, .4, room.z + Math.sin(angle) * radius);
};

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

export default function LiveWorld({sessions, pages = {}, pageName, colorOf, onSelect, selectedId, live, windowStart, windowEnd}) {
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
    timeline: session.steps.map(step => ({at: Date.parse(step.at), room: stepRoom(step)})).filter(step => step.room && Number.isFinite(step.at)),
  })).filter(person => person.timeline.length), [sessions, colorOf]);
  // The islands only change when the set of pages changes: same keys, same scene.
  const built = buildRooms(people, pageName);
  const screenOf = key => key.startsWith('page:') ? pages[key.slice(5)]?.image_url || '' : '';
  const signature = [...built.keys()].map(key => `${key}>${screenOf(key)}`).join('|') + `|${live}`;
  const roomsRef = useRef({signature: '', rooms: built});
  if (roomsRef.current.signature !== signature) roomsRef.current = {signature, rooms: built};
  const rooms = roomsRef.current.rooms;
  const range = useMemo(() => {
    if (!people.length) return {from: Date.now() - 3600000, to: Date.now(), hold: 0};
    const first = Math.min(...people.map(person => person.timeline[0].at));
    const last = Math.max(...people.map(person => person.timeline[person.timeline.length - 1].at));
    const from = Math.max(Date.parse(windowStart) || first, first - 60000);
    const hold = Math.max(30000, ((last - from) / REPLAY_SECONDS) * HOLD_SECONDS);
    return {from, to: last + hold, hold};
  }, [people, windowStart, windowEnd]);
  const volume = useMemo(() => buildVolume(people, rooms), [people, rooms]);
  const live$ = useRef({});
  Object.assign(live$.current, {people, selectedId, onSelect, range, playing, speed, volume, clock: setClock, status: setStatus, screenOf});

  useEffect(() => {
    const node = box.current;
    if (!node) return undefined;
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#eef4ff');
    let renderer;
    try { renderer = new THREE.WebGLRenderer({antialias: true}); } catch { node.textContent = 'Este navegador não abriu o 3D (WebGL desligado).'; return undefined; }
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    node.appendChild(renderer.domElement);
    const labels = new CSS2DRenderer();
    labels.domElement.className = 'live-world__labels';
    node.appendChild(labels.domElement);
    const bounds = new THREE.Box3();
    rooms.forEach(room => {bounds.expandByPoint(new THREE.Vector3(room.x - ROOM / 2, 0, room.z - ROOM / 2)); bounds.expandByPoint(new THREE.Vector3(room.x + ROOM / 2, 0, room.z + ROOM / 2));});
    const center = bounds.getCenter(new THREE.Vector3());
    // A real perspective camera (depth and columns read as 3D), backed off so the whole stage fills the view.
    const camera = new THREE.PerspectiveCamera(32, 1, .5, 900);
    // The distance is measured, not guessed: the closest one at which every corner of the stage (columns included) is in view.
    const corners = [bounds.min.x, bounds.max.x].flatMap(x => [bounds.min.z, bounds.max.z].flatMap(z => [0, COLUMN_MAX].map(y => new THREE.Vector3(x, y, z))));
    const direction = new THREE.Vector3(.12, .85, .9).normalize();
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
        const inside = corners.every(corner => { const point = corner.clone().project(camera); return Math.abs(point.x) < .9 && Math.abs(point.y) < .84; });
        if (inside) far = middle; else near = middle;
      }
      distance = far;
      look(distance);
    };
    place();
    const controls = new OrbitControls(camera, labels.domElement);
    controls.target.copy(center);
    controls.enableDamping = true;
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
    const entrance = rooms.get('entrance');
    // A stripe for every pair of rooms (entrance included); its width follows the passages counted in the window.
    const stripes = new Map();
    const keys = [...rooms.keys()];
    keys.forEach((a, index) => keys.slice(index + 1).forEach(b => {
      const ra = rooms.get(a), rb = rooms.get(b);
      const from = new THREE.Vector3(ra.x, 0, ra.z), to = new THREE.Vector3(rb.x, 0, rb.z);
      const stripe = new THREE.Mesh(new THREE.PlaneGeometry(.5, from.distanceTo(to)), new THREE.MeshBasicMaterial({color: '#7aa7ff', transparent: true, opacity: .6, depthWrite: false}));
      stripe.rotation.order = 'YXZ';
      stripe.rotation.y = Math.atan2(to.x - from.x, to.z - from.z);
      stripe.rotation.x = -Math.PI / 2;
      stripe.position.set((from.x + to.x) / 2, .01, (from.z + to.z) / 2);
      stripe.visible = false;
      scene.add(stripe);
      stripes.set(pairKey(a, b), stripe);
    }));
    const counters = new Map();
    const totals = new Map();
    const columns = new Map();
    const loader = new THREE.TextureLoader();
    const flat = (color, extra = {}) => new THREE.MeshStandardMaterial({color, roughness: .85, flatShading: true, ...extra});
    rooms.forEach(room => {
      const palette = {signal: ['#ecfdf3', '#32d583'], entrance: ['#fffaeb', '#fdb022'], other: ['#f2f4f7', '#d0d5dd'], page: ['#f8fafc', '#b2ccff']}[room.kind];
      const size = room.kind === 'entrance' ? ROOM * .7 : ROOM;
      const sideMaterial = flat(palette[1]);
      const floor = new THREE.Mesh(new THREE.BoxGeometry(size, .4, size), [sideMaterial, sideMaterial, flat(palette[0]), sideMaterial, sideMaterial, sideMaterial]);
      floor.position.set(room.x, .2, room.z);
      scene.add(floor);
      if (room.kind !== 'entrance') {
        // The room's volume: a column whose height follows its visits (or conversions, in the green places).
        const tint = {signal: '#12b76a', other: '#98a2b3', page: '#2e90fa'}[room.kind];
        const column = new THREE.Mesh(new THREE.BoxGeometry(COLUMN_WIDTH, 1, COLUMN_WIDTH), flat(tint, {transparent: true, opacity: .92}));
        column.position.set(room.x, 0, room.z);
        column.visible = false;
        scene.add(column);
        columns.set(room.key, column);
      }
      if (room.kind === 'page' || room.kind === 'other') {
        // A room: two low walls at the back and left, and the page itself on a big phone-shaped screen.
        const wall = flat('#dfe7f7');
        const back = new THREE.Mesh(new THREE.BoxGeometry(size, 1.1, .22), wall);
        back.position.set(room.x, .95, room.z - size / 2 + .11);
        const left = new THREE.Mesh(new THREE.BoxGeometry(.22, 1.1, size), wall);
        left.position.set(room.x - size / 2 + .11, .95, room.z);
        scene.add(back, left);
        if (room.kind === 'page') {
          const screenMaterial = new THREE.MeshBasicMaterial({color: '#e4e7ec'});
          const url = live$.current.screenOf(room.key);
          if (url) loader.load(url, texture => {texture.colorSpace = THREE.SRGBColorSpace; screenMaterial.map = texture; screenMaterial.color.set('#ffffff'); screenMaterial.needsUpdate = true;});
          const bezel = new THREE.Mesh(new THREE.BoxGeometry(2.25, 3.85, .16), flat('#1d2939', {roughness: .4}));
          bezel.position.set(room.x + .9, 2.45, room.z - size / 2 + .45);
          const glass = new THREE.Mesh(new THREE.PlaneGeometry(2.05, 3.64), screenMaterial);
          glass.position.set(room.x + .9, 2.45, room.z - size / 2 + .54);
          const foot = new THREE.Mesh(new THREE.BoxGeometry(1, .14, .7), flat('#1d2939'));
          foot.position.set(room.x + .9, .47, room.z - size / 2 + .5);
          scene.add(bezel, glass, foot);
        }
      } else if (room.kind === 'signal') {
        const portal = new THREE.Mesh(new THREE.TorusGeometry(1.5, .16, 8, 28, Math.PI), new THREE.MeshStandardMaterial({color: '#12b76a', emissive: '#12b76a', emissiveIntensity: .35}));
        portal.position.set(room.x, .4, room.z - size / 2 + .6);
        scene.add(portal);
      } else if (room.kind === 'entrance') {
        const post = flat('#f79009');
        [-1, 1].forEach(side => { const column = new THREE.Mesh(new THREE.BoxGeometry(.25, 2.4, .25), post); column.position.set(room.x + side * 1.1, 1.6, room.z); scene.add(column); });
        const lintel = new THREE.Mesh(new THREE.BoxGeometry(2.5, .25, .3), post);
        lintel.position.set(room.x, 2.85, room.z);
        scene.add(lintel);
      }
      const tag = document.createElement('div');
      tag.className = `live-world__tag is-${room.kind}`;
      const name = document.createElement('strong');
      name.textContent = room.label;
      const count = document.createElement('span');
      const total = document.createElement('em');
      total.className = 'live-world__total';
      tag.append(name, count, total);
      totals.set(room.key, total);
      const label = new CSS2DObject(tag);
      label.position.set(room.x, .5, room.z + size / 2 + .3);
      scene.add(label);
      counters.set(room.key, count);
    });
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
    let frame, last = performance.now(), replayAt = null, lastClock = 0, lastStatus = 0;
    const loop = now => {
      const delta = Math.min(.1, (now - last) / 1000);
      last = now;
      const state = live$.current;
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
        if (!figure) {
          figure = {...makePerson(person.color, person.ring, hash(person.id)), seed: hash(person.id), room: null, target: null, phase: hash(person.id) * 6};
          figure.group.userData.personId = person.id;
          figure.group.visible = false;
          scene.add(figure.group);
          figures.set(person.id, figure);
        }
        figure.person = person;
      });
      figures.forEach((figure, id) => { if (!seen.has(id)) { scene.remove(figure.group); disposeTree(figure.group); figures.delete(id); } });
      const tally = new Map();
      const pace = WALK * delta * (live ? 1 : 3.5 * Math.max(1, state.speed));
      figures.forEach(figure => {
        const key = placeAt(figure.person, at, live, state.range.hold);
        if (!key) { figure.group.visible = false; figure.room = null; return; }
        const room = key === 'exit' ? entrance : rooms.get(key) || (key.startsWith('page:') ? rooms.get('page:*') : null);
        if (!room) { figure.group.visible = false; return; }
        if (!figure.group.visible) {
          if (key === 'exit') return;   // never seen walking in: no need to show it walking out
          figure.group.position.copy(spot(entrance, figure.seed));
          figure.group.visible = true;
        }
        if (figure.room !== room.key) { figure.room = room.key; figure.target = spot(room, figure.seed); }
        if (key !== 'exit') {
          const entry = tally.get(room.key) || {count: 0, origins: new Map()};
          entry.count += 1;
          entry.origins.set(figure.person.origin, (entry.origins.get(figure.person.origin) || 0) + 1);
          tally.set(room.key, entry);
        }
        const toward = figure.target.clone().sub(figure.group.position);
        toward.y = 0;
        const distance = toward.length();
        const moving = distance > .06;
        if (moving) {
          toward.normalize();
          figure.group.position.addScaledVector(toward, Math.min(distance, pace));
          figure.group.rotation.y = Math.atan2(toward.x, toward.z);
        } else if (key === 'exit') {
          figure.group.visible = false;
        } else if (!reduced && Math.random() < delta * .2) {
          figure.target = spot(room, Math.random());   // standing in the page: a step now and then
        }
        figure.phase += delta * (moving ? 9 : 3);
        pose(figure, moving ? 'walk' : room.kind === 'signal' ? 'wave' : 'read', figure.phase, reduced);
        if (figure.halo && !reduced) figure.halo.rotation.z += delta * 2;
        figure.group.scale.setScalar(PERSON_SCALE * (figure.person.id === state.selectedId ? 1.35 : 1));
      });
      // Volume of the window: columns and stripes follow the data each frame, so a 10 s refresh never rebuilds the scene.
      const volume = state.volume;
      if (volume) {
        columns.forEach((column, key) => {
          const share = (volume.visits.get(key) || 0) / volume.maxVisits;
          column.visible = share > 0;
          column.scale.y = Math.max(.001, share * COLUMN_MAX);
          column.position.y = column.scale.y / 2;
        });
        stripes.forEach((stripe, key) => {
          const count = volume.flows.get(key) || 0;
          stripe.visible = count > 0;
          stripe.scale.x = (FLOW_MIN + (FLOW_MAX - FLOW_MIN) * (count / volume.maxFlow)) / .5;
        });
        totals.forEach((span, key) => {
          const value = volume.visits.get(key) || 0;
          const text = !value ? '' : key.startsWith('signal:') ? `${value} ${value === 1 ? 'conversão' : 'conversões'}` : `${value} ${value === 1 ? 'visita' : 'visitas'}`;
          if (span.textContent !== text) span.textContent = text;
        });
      }
      counters.forEach((span, key) => {
        const value = tally.get(key)?.count || 0;
        span.textContent = value ? `${value} ${value === 1 ? 'pessoa' : 'pessoas'}` : '';
      });
      // The status layer: where the people are, in sentences, a few times a second (not every frame).
      if (now - lastStatus > 600) {
        lastStatus = now;
        state.status?.([...tally.entries()].map(([key, entry]) => {
          const [origin, count] = [...entry.origins.entries()].sort((a, b) => b[1] - a[1])[0] || [];
          return {key, label: rooms.get(key)?.label || 'Outras páginas', kind: rooms.get(key)?.kind, count: entry.count, origin, originCount: count};
        }).sort((a, b) => (b.kind === 'signal') - (a.kind === 'signal') || b.count - a.count).slice(0, 4));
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
  }, [rooms, live]);

  const progress = clock != null && range.to > range.from ? (clock - range.from) / (range.to - range.from) : 0;
  const when = value => new Date(value).toLocaleString('pt-BR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
  return <div className="live-world">
    <div ref={frameRef} className={`live-world__frame${full ? ' is-full' : ''}`}>
      <button type="button" className="live-world__full" onClick={toggleFull}>{full ? 'Sair da tela cheia' : 'Tela cheia'}</button>
      <div ref={box} className="live-world__canvas" role="img" aria-label="Vista 3D das visitas: cada ilha é uma página e cada bonequinho uma pessoa"/>
      <ul className="live-world__status" aria-live="polite">
        {!live && clock && <li className="is-clock">{when(clock)}</li>}
        {status.map(item => <li key={item.key} className={item.kind === 'signal' ? 'is-signal' : ''}>
          <b>{item.count}</b> {item.kind === 'signal' ? (item.count === 1 ? 'pessoa' : 'pessoas') + ' · ' + item.label.toLowerCase()
            : `${item.count === 1 ? 'pessoa' : 'pessoas'} em ${item.label}`}{item.origin && item.count > 1 ? <small> · {item.originCount === item.count ? 'todas' : 'maioria'} do {item.origin}</small> : item.origin ? <small> · {item.origin}</small> : null}</li>)}
      </ul>
      {live && !people.some(person => person.active) && <p className="live-world__empty">Ninguém no site agora. Quem sai aparece andando até a entrada; para ver o movimento da janela, escolha 1 dia, Ontem, 1 semana ou Mês.</p>}
    </div>
    {!live && <div className="live-world__player">
      <button type="button" onClick={() => setPlaying(value => !value)}>{playing ? 'Pausar' : 'Reproduzir'}</button>
      <input type="range" min="0" max="1000" value={Math.round(progress * 1000)} aria-label="Momento do replay"
        onChange={event => {live$.current.seek = range.from + (Number(event.target.value) / 1000) * (range.to - range.from);}}/>
      <span className="live-world__clock">{clock ? when(clock) : '—'}</span>
      <select value={speed} onChange={event => setSpeed(Number(event.target.value))} aria-label="Velocidade do replay">
        {[.5, 1, 2, 4].map(value => <option key={value} value={value}>{String(value).replace('.', ',')}×</option>)}</select>
    </div>}
    <p className="live-world__hint">{live
      ? 'Cada bonequinho é uma pessoa no site agora, na cor da origem. Anel verde: sinal de conversão; laranja: voltou ao site. Arraste para girar, role para aproximar, clique numa pessoa para ver a visita.'
      : `Replay de ${when(range.from)} a ${when(range.to)} em cerca de ${Math.round(REPLAY_SECONDS / speed)} s, com as ${people.length} visitas desta página da lista. Clique numa pessoa para ver a visita.`}</p>
  </div>;
}
