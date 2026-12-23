// Small pictures of each character and of each funnel style, taken from the real 3D once, for the choices of the panel.
import * as THREE from 'three';
import {STAGES} from './liveFunnel.js';
import {Crowd} from './livePeople.js';
import {disposeTree, drawFunnel, glassLight} from './liveScenery.js';
import {CHARACTERS, DEFAULT_THEME, FUNNELS, SCENES, find} from './liveTheme.js';

const SAMPLE = {total: 100, order: ['a', 'b'], stages: [[60, 40], [36, 24], [21, 14], [12, 8]].map(([a, b], index) => (
  {...STAGES[index], count: a + b, stopped: 0, origins: new Map([['a', a], ['b', b]])}))};
const COLORS = new Map([['a', '#1570ef'], ['b', '#0e9384']]);
let taken = null;

function take() {
  const renderer = new THREE.WebGLRenderer({antialias: true, alpha: true});
  renderer.setPixelRatio(1);
  const lights = () => { const sun = new THREE.DirectionalLight('#ffffff', 1.8); sun.position.set(6, 12, 10); return [new THREE.HemisphereLight('#ffffff', '#dbe6ff', 2.4), sun]; };
  const pictures = {characters: {}, funnels: {}};
  const people = new THREE.Scene(), near = new THREE.PerspectiveCamera(24, 1, .1, 60);
  people.add(...lights());
  near.position.set(1.6, 2.7, 7.6); near.lookAt(0, 1.42, 0);
  const crowd = new Crowd(people);
  renderer.setSize(160, 160, false);
  CHARACTERS.forEach(({id}, index) => {
    crowd.draw([{id, kind: id, x: 0, y: 0, z: 0, turn: .25, scale: 1, seed: (index * .37 + .11) % 1, color: '#1570ef', ring: null, mode: 'walk', phase: .55}], false);
    renderer.render(people, near);
    pictures.characters[id] = renderer.domElement.toDataURL('image/png');
  });
  crowd.dispose();
  const glass = glassLight(renderer), wide = new THREE.PerspectiveCamera(24, 1.7, 1, 400);
  wide.position.set(-8, 37, 53); wide.lookAt(0, 0, 1);
  renderer.setSize(272, 160, false);
  FUNNELS.forEach(style => {
    const scene = new THREE.Scene(), {dark} = find(SCENES, style.scene);
    const {group} = drawFunnel(SAMPLE, COLORS, {...DEFAULT_THEME, color: null, funnel: style.id, flow: style.flow}, {dark, glass: glass.texture, names: false});
    scene.add(group, ...lights());
    renderer.render(scene, wide);
    pictures.funnels[style.id] = renderer.domElement.toDataURL('image/png');
    disposeTree(scene);
  });
  glass.dispose();
  renderer.dispose();
  renderer.forceContextLoss();
  return pictures;
}

/** {characters: {id: address}, funnels: {id: address}}; empty when the pictures cannot be taken. */
export function portraits() {
  if (!taken) { try { taken = take(); } catch { taken = {characters: {}, funnels: {}}; } }
  return taken;
}
