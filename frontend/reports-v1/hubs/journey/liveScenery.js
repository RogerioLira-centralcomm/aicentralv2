// What stands around the people in the 3D view: the funnel in each style, the big screen behind it and the confetti.
import * as THREE from 'three';
import {CSS2DObject} from 'three/examples/jsm/renderers/CSS2DRenderer.js';
import {RoomEnvironment} from 'three/examples/jsm/environments/RoomEnvironment.js';
import {mergeGeometries} from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import {number} from '../shared.jsx';
import {LAST, stageWidth, strips} from './liveFunnel.js';
import {FLOOR, LANE_END, LANE_MAX, LANE_MIN, LEAST, LENGTH, STAGE_LENGTH, TAPER, WIDEST, halfAt, levelAt, stageX} from './liveStage.js';

export const percent = value => `${value.toLocaleString('pt-BR', {maximumFractionDigits: value < 10 ? 1 : 0})}%`;
const WALL = 1.5;

/* What makes each style: how much the floor climbs per stage, how light the origin's colour gets on it, and its materials. */
const STYLES = {
  classic: {rise: 0, pale: .28, wall: .9},
  glass: {rise: 0, pale: 0, glass: true, edge: '#ffffff'},
  neon: {rise: 0, pale: 0, neon: true},
  steps: {rise: 1.15, pale: .34, wall: 0, edge: '#ffffff'},
  cascade: {rise: -1.15, pale: .06, glass: true, edge: '#ffffff'},
  bricks: {rise: 0, pale: .06, wall: 1, studs: true},
};
export const riseOf = theme => STYLES[theme.funnel].rise;

/** Frees what the card holds. Materials and geometries may be shared inside the tree: freeing twice does no harm. */
export const disposeTree = object => object.traverse(item => {
  item.element?.remove();                                  // the names are page elements: they do not leave with the group
  if (item.isInstancedMesh) item.dispose();
  item.geometry?.dispose?.();
  [].concat(item.material || []).forEach(material => {material.map?.dispose?.(); material.dispose?.();});
});

/** The same look with materials that cost little to paint, for a computer without a graphics card. */
export function lighten(group) {
  const made = new Map();
  group.traverse(item => {
    const from = item.material;
    if (!from?.isMeshStandardMaterial) return;
    if (!made.has(from)) {
      const {color, emissive, emissiveIntensity, transparent, opacity, depthWrite, side} = from;
      made.set(from, new THREE.MeshLambertMaterial({color, emissive, emissiveIntensity, transparent, opacity, depthWrite, side}));
      from.dispose();
    }
    item.material = made.get(from);
  });
}

/** Reflections for the glass, drawn once from a plain lit room. */
export function glassLight(renderer) {
  const maker = new THREE.PMREMGenerator(renderer), room = new RoomEnvironment(), target = maker.fromScene(room, .04);
  disposeTree(room);
  maker.dispose();
  return target;
}

/**
 * A flat block with the given outline ([x, z] points) and height. On a funnel that climbs, the top follows the floor and
 * the bottom stays on the ground; `floating` raises the whole block (the walls).
 */
function block(points, height, rise = 0, floating = false) {
  const shape = new THREE.Shape(points.map(([x, z]) => new THREE.Vector2(x, -z)));
  const geometry = new THREE.ExtrudeGeometry(shape, {depth: height, bevelEnabled: false});
  geometry.rotateX(-Math.PI / 2);
  if (rise) {
    const position = geometry.attributes.position;
    for (let index = 0; index < position.count; index += 1) {
      if (floating || position.getY(index) > height / 2) position.setY(index, position.getY(index) + levelAt(position.getX(index), rise));
    }
    geometry.computeVertexNormals();
  }
  geometry.deleteAttribute('uv');
  return geometry;
}

function tag(kind, lines, x, y, z) {
  const node = document.createElement('div');
  node.className = `live-world__tag is-${kind}`;
  lines.forEach(([name, text]) => { const line = document.createElement(name); line.textContent = text; node.append(line); });
  const label = new CSS2DObject(node);
  label.position.set(x, y, z);
  return label;
}

/** Arrows that run along the floor toward the conversion. */
function flowOverlay(widths, rise, dark) {
  const canvas = document.createElement('canvas');
  canvas.width = 128; canvas.height = 64;
  const pen = canvas.getContext('2d');
  pen.strokeStyle = '#ffffff'; pen.lineWidth = 9; pen.lineCap = 'round'; pen.lineJoin = 'round';
  pen.beginPath(); pen.moveTo(48, 14); pen.lineTo(72, 32); pen.lineTo(48, 50); pen.stroke();
  const map = new THREE.CanvasTexture(canvas);
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  map.colorSpace = THREE.SRGBColorSpace;
  const points = [], uvs = [], borders = [];
  for (let index = 0; index <= LAST; index += 1) borders.push(stageX(index) - STAGE_LENGTH / 2, stageX(index) + STAGE_LENGTH / 2);
  borders.slice(0, -1).forEach((from, index) => {
    const to = borders[index + 1], corner = (x, side) => {
      const half = halfAt(x, widths) * side;
      points.push(x, FLOOR + levelAt(x, rise) + .03, half); uvs.push(x / 4, half / 2 + .5);   // the arrow stays in the middle of its row
    };
    corner(from, -1); corner(from, 1); corner(to, 1); corner(from, -1); corner(to, 1); corner(to, -1);
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  const mesh = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({map, transparent: true, opacity: dark ? .3 : .55, depthWrite: false}));
  mesh.renderOrder = 2;
  return mesh;
}

/** The studs of the building blocks, one batch. */
function studs(parts, tints, rise) {
  const places = [], color = new THREE.Color();
  parts.forEach((list, index) => list.forEach(({origin, from, to}) => {
    for (let z = Math.ceil(from + .3); z <= to - .3; z += 1) {
      for (let step = 0; step < STAGE_LENGTH; step += 1) places.push([stageX(index) - STAGE_LENGTH / 2 + step + .5, z, tints(origin)]);
    }
  }));
  const mesh = new THREE.InstancedMesh(new THREE.CylinderGeometry(.27, .27, .1, 12), new THREE.MeshStandardMaterial({roughness: .45}), Math.max(1, places.length));
  const matrix = new THREE.Matrix4();
  mesh.count = places.length;
  places.forEach(([x, z, tint], index) => { mesh.setMatrixAt(index, matrix.makeTranslation(x, FLOOR + levelAt(x, rise) + .05, z)); mesh.setColorAt(index, color.copy(tint)); });
  return mesh;
}

/**
 * The funnel itself: stages, the tapers between them, the lanes of who left, and the names. `theme` says the style and,
 * when a colour is chosen, the floor uses it instead of one strip per origin. Everything of one material goes in one mesh.
 */
export function drawFunnel(funnel, colors, theme, {dark = false, glass = null, names = true} = {}) {
  const style = STYLES[theme.funnel], {rise} = style, group = new THREE.Group(), animated = [];
  const sets = new Map();
  const put = (key, make, geometry) => { if (!sets.has(key)) sets.set(key, {make, list: []}); sets.get(key).list.push(geometry); };
  const white = new THREE.Color('#ffffff'), black = new THREE.Color('#0b1220');
  const base = origin => new THREE.Color(theme.color || colors.get(origin) || '#2e90fa');
  // Lighter than the clothes: the people in the same colour must stand out from the floor.
  const tint = origin => (style.neon ? base(origin).lerp(black, .72) : base(origin).lerp(white, style.pale));
  const see = (color, opacity) => () => new THREE.MeshStandardMaterial({color, roughness: .85, transparent: opacity < 1, opacity, depthWrite: opacity === 1});
  const floor = (origin, faded) => () => {
    if (style.glass) return new THREE.MeshPhysicalMaterial({color: tint(origin), roughness: .06, metalness: 0, clearcoat: 1, clearcoatRoughness: .05,
      envMap: glass, envMapIntensity: dark ? .4 : .55, transparent: true, opacity: faded ? .34 : .6, depthWrite: false, side: THREE.DoubleSide});
    if (style.neon) return new THREE.MeshStandardMaterial({color: tint(origin), emissive: base(origin), emissiveIntensity: faded ? .1 : .2, roughness: .4});
    return new THREE.MeshStandardMaterial({color: tint(origin), roughness: style.studs ? .45 : .85, transparent: faded, opacity: faded ? .72 : 1});
  };
  const order = theme.color ? ['all'] : funnel.order;
  const widths = funnel.stages.map((stage, index) => stageWidth(stage.count, funnel.total, WIDEST, LEAST[index]));
  const parts = funnel.stages.map((stage, index) => (theme.color
    ? [{origin: 'all', from: stage.count ? -widths[index] / 2 : 0, to: stage.count ? widths[index] / 2 : 0}] : strips(stage, order, widths[index])));
  const top = x => FLOOR + levelAt(x, rise);
  const say = (...args) => { if (names) group.add(tag(...args)); };
  funnel.stages.forEach((stage, index) => {
    const x = stageX(index), from = x - STAGE_LENGTH / 2, to = x + STAGE_LENGTH / 2, half = widths[index] / 2;
    const far = index < LAST ? widths[index + 1] / 2 : 0;
    // Nobody got here: the floor is still there, plain, and it joins the stage before it.
    const plain = see(dark ? '#344054' : '#e4e7ec', 1), low = rise ? FLOOR : FLOOR * .7;
    if (!stage.count) put('empty', plain, block([[from, -half], [to, -half], [to, half], [from, half]], FLOOR, rise));
    if (index < LAST && !funnel.stages[index + 1].count) put('empty', plain, block([[to, -half], [to + TAPER, -far], [to + TAPER, far], [to, half]], low, rise));
    parts[index].forEach(({origin, from: a, to: b}, place) => {
      if (b <= a) return;
      put(`floor:${origin}`, floor(origin, false), block([[from, a], [to, a], [to, b], [from, b]], FLOOR, rise));
      const next = parts[index + 1]?.[place];
      if (!next || !funnel.stages[index + 1].count) return;
      // An origin that stops here closes in a point, so the narrowing has no hole.
      const ahead = next.to > next.from ? [[to + TAPER, next.from], [to + TAPER, next.to]] : [[to + TAPER, next.from]];
      put(`taper:${origin}`, floor(origin, true), block([[to, a], ...ahead, [to, b]], low, rise));
    });
    const last = index === LAST, wallKey = last ? 'wall:last' : 'wall';
    if (style.neon) {
      // Lit rails on both borders instead of walls.
      const lamp = last ? '#32d583' : theme.color || colors.get(order[0]) || '#53b1fd';
      const rail = (x0, z0, x1, z1) => put(`rail:${lamp}`, () => new THREE.MeshBasicMaterial({color: new THREE.Color(lamp).lerp(white, .25)}), block([[x0, z0 - .08], [x1, z1 - .08], [x1, z1 + .08], [x0, z0 + .08]], FLOOR + .14, rise));
      [-1, 1].forEach(side => { rail(from, side * half, to, side * half); if (!last) rail(to, side * half, to + TAPER, side * far); });
    } else if (style.glass || style.wall) {
      // A low wall at the back: it follows the narrowing and leaves the front open for who walks out.
      const wall = style.glass
        ? () => new THREE.MeshPhysicalMaterial({color: last ? '#a6f4c5' : '#eaf1ff', roughness: .05, clearcoat: 1, envMap: glass, envMapIntensity: .8, transparent: true, opacity: .28, depthWrite: false, side: THREE.DoubleSide})
        : see(last ? '#a6f4c5' : style.studs ? '#fdb022' : '#c7d7fe', style.wall);
      put(wallKey, wall, block([[from, -half - .25], [to, -half - .25], [to, -half], [from, -half]], WALL, rise, true));
      if (!last) put(wallKey, wall, block([[to, -half - .25], [to + TAPER, -far - .25], [to + TAPER, -far], [to, -half]], WALL, rise, true));
    }
    if (!last) {
      if (stage.stopped) {
        const lane = Math.max(LANE_MIN, LANE_MAX * stage.stopped / funnel.total) / 2;
        const ramp = block([[x - lane, half], [x + lane, half], [x + lane, LANE_END], [x - lane, LANE_END]], .12);
        const raised = levelAt(x, rise), position = ramp.attributes.position;
        // From a raised stage the lane is a ramp down to the ground.
        if (raised > 0) for (let point = 0; point < position.count; point += 1) if (position.getZ(point) < half + .01) position.setY(point, position.getY(point) + top(x) - .12);
        put('lane', see(dark ? '#f97066' : '#fda29b', dark ? .45 : .55), ramp);
        say('lost', [['strong', number(stage.stopped)], ['span', stage.stopped === 1 ? 'parou aqui' : 'pararam aqui']], x, .2, LANE_END + .8);
      }
      const next = funnel.stages[index + 1];
      if (next.kept != null) say('kept', [['strong', percent(next.kept)], ['span', next.count === 1 ? 'seguiu' : 'seguiram']], to + TAPER / 2, top(to + TAPER / 2) + 1.1, 0);
    } else if (stage.count) {
      const arch = new THREE.Mesh(new THREE.TorusGeometry(Math.max(1.6, Math.min(3, half)), .18, 8, 32, Math.PI), new THREE.MeshStandardMaterial({color: '#12b76a', emissive: '#12b76a', emissiveIntensity: dark ? .9 : .35}));
      arch.position.set(to - .3, top(to), 0);
      arch.rotation.y = Math.PI / 2;
      arch.name = 'arch';
      group.add(arch);
    }
    say(last ? 'signal' : 'stage', [['strong', stage.label], ['em', number(stage.count)]], x, 3.4 + levelAt(x, rise), -WIDEST / 2 - .6);
  });
  sets.forEach(({make, list}, key) => {
    const mesh = new THREE.Mesh(mergeGeometries(list), make());
    list.forEach(geometry => geometry.dispose());
    if (style.glass) mesh.renderOrder = key.startsWith('wall') ? 1 : 0;
    group.add(mesh);
    if (style.edge && (key.startsWith('floor') || key.startsWith('wall'))) {
      group.add(new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry, 30), new THREE.LineBasicMaterial({color: style.edge, transparent: true, opacity: .85})));
    }
  });
  if (style.studs) group.add(studs(parts, tint, rise));
  if (theme.flow && funnel.total) {
    const overlay = flowOverlay(widths, rise, dark);
    group.add(overlay);
    animated.push(delta => {overlay.material.map.offset.x -= delta * .45;});
  }
  return {group, widths, animated};
}

/* ------------------------------------------------------------------------------------------------------- the big screen */
export const BOARD = {height: 11, z: -WIDEST / 2 - 5, y: 7};
/** The site's picture on a screen behind the funnel. `done(width)` runs when the picture arrives. */
export function drawBoard(url, dark, done) {
  const group = new THREE.Group();
  let gone = false;
  new THREE.TextureLoader().load(url, map => {
    if (gone) { map.dispose(); return; }
    map.colorSpace = THREE.SRGBColorSpace;
    map.anisotropy = 4;
    const width = Math.min(LENGTH * .8, BOARD.height * map.image.width / map.image.height);
    const screen = new THREE.Mesh(new THREE.PlaneGeometry(width, BOARD.height), new THREE.MeshBasicMaterial({map}));
    const frame = new THREE.Mesh(new THREE.BoxGeometry(width + .5, BOARD.height + .5, .3), new THREE.MeshStandardMaterial({color: dark ? '#1d2939' : '#ffffff', roughness: .5}));
    frame.position.z = -.17;
    const legs = [-1, 1].map(side => { const leg = new THREE.Mesh(new THREE.BoxGeometry(.35, 3, .35), frame.material); leg.position.set(side * width * .36, -BOARD.height / 2 - 1.2, -.2); return leg; });
    group.add(frame, screen, ...legs);
    group.position.set(0, BOARD.y, BOARD.z);
    group.rotation.x = -.12;
    done?.(width);
  }, undefined, () => {});                                 // no picture: the scene goes on without the screen
  return {group, dispose() { gone = true; disposeTree(group); }};
}

/* ------------------------------------------------------------------------------------------------------------ confetti */
const PIECES = 160, BURST = 36, LIFE = 1.7;
const PAPER = ['#12b76a', '#fdb022', '#2e90fa', '#f670c7', '#ffffff'].map(value => new THREE.Color(value));
/** Thrown where someone converts: one batch, reused. */
export class Confetti {
  constructor(scene) {
    this.scene = scene;
    this.mesh = new THREE.InstancedMesh(new THREE.PlaneGeometry(.2, .3), new THREE.MeshBasicMaterial({side: THREE.DoubleSide}), PIECES);
    this.mesh.frustumCulled = false;
    this.mesh.count = 0;
    this.pieces = []; this.next = 0;
    this.dummy = new THREE.Object3D();
    scene.add(this.mesh);
  }

  burst(x, y, z) {
    for (let index = 0; index < BURST; index += 1) {
      const angle = Math.random() * Math.PI * 2, push = 1.2 + Math.random() * 2.6;
      this.pieces[this.next] = {x, y: y + 2.6, z, vx: Math.cos(angle) * push, vy: 4.5 + Math.random() * 4, vz: Math.sin(angle) * push, age: 0, spin: Math.random() * 9};
      this.mesh.setColorAt(this.next, PAPER[index % PAPER.length]);
      this.next = (this.next + 1) % PIECES;
    }
    this.mesh.instanceColor.needsUpdate = true;
    this.active = true;
  }

  tick(delta) {
    if (!this.active) return;
    let alive = false;
    this.pieces.forEach((piece, index) => {
      piece.age += delta;
      const left = Math.max(0, 1 - piece.age / LIFE);
      if (left) {
        alive = true;
        piece.vy -= 11 * delta;
        piece.x += piece.vx * delta; piece.y += piece.vy * delta; piece.z += piece.vz * delta;
      }
      this.dummy.position.set(piece.x, piece.y, piece.z);
      this.dummy.rotation.set(piece.age * piece.spin, piece.age * 4, piece.age * piece.spin * .6);
      this.dummy.scale.setScalar(Math.min(1, left * 2));
      this.dummy.updateMatrix();
      this.mesh.setMatrixAt(index, this.dummy.matrix);
    });
    this.mesh.count = alive ? this.pieces.length : 0;
    this.mesh.instanceMatrix.needsUpdate = true;
    this.active = alive;
  }

  dispose() { this.scene.remove(this.mesh); this.mesh.geometry.dispose(); this.mesh.material.dispose(); this.mesh.dispose(); }
}
