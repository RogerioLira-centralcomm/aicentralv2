import * as T from "three";

function buildAvatar(color, variant) {
  const group = new T.Group();
  const material = (c) =>
    new T.MeshStandardMaterial({ color: c, roughness: 0.85 });
  const skin = material([0xab6849, 0xf5b984, 0x77442b, 0xd49268][variant % 4]);
  const cloth = material(color);
  const pants = material(variant % 3 === 0 ? 0xbfa584 : 0x233253);
  const shoes = material(0xe8ebf2);
  const hair = material(0x2c2430);
  function part(parent, geometry, finish, x, y, z) {
    const mesh = new T.Mesh(geometry, finish);
    mesh.position.set(x, y, z);
    parent.add(mesh);
    return mesh;
  }
  part(group, new T.CapsuleGeometry(5, 8, 4, 9), cloth, 0, 26, 0);
  const head = part(group, new T.SphereGeometry(5.3, 16, 8), skin, 0, 39, 0);
  head.scale.set(1, 1.14, 0.96);
  part(
    group,
    new T.SphereGeometry(5.3, 16, 8, 0, Math.PI * 2, 0, Math.PI * 0.47),
    hair,
    0,
    40.3,
    -0.4,
  );
  for (const side of [-1, 1]) {
    part(head, new T.SphereGeometry(0.52, 8, 6), hair, side * 1.95, -0.4, 4.95);
    part(group, new T.SphereGeometry(1.2, 8, 6), skin, side * 4.9, 39, 0);
  }
  if (variant % 2)
    part(group, new T.SphereGeometry(3.6, 12, 8), hair, 0, 42, -4.4);
  part(
    group,
    new T.CapsuleGeometry(4, 4, 4, 10),
    material(0x263953),
    0,
    26,
    -4.6,
  );
  const shadow = part(
    group,
    new T.CircleGeometry(9, 32),
    new T.MeshBasicMaterial({
      color: 0x193165,
      transparent: true,
      opacity: 0.15,
    }),
    0,
    -0.1,
    0,
  );
  shadow.rotation.x = -Math.PI / 2;

  const limbs = [];
  for (const side of [-1, 1]) {
    const leg = new T.Group();
    leg.position.set(side * 2.3, 20, 0);
    part(leg, new T.CapsuleGeometry(1.7, 13, 4, 7), pants, 0, -8, 0);
    part(leg, new T.BoxGeometry(3.8, 2.7, 5.4), shoes, 0, -17, 1);
    group.add(leg);
    const arm = new T.Group();
    arm.position.set(side * 5.1, 31, 0);
    part(arm, new T.CapsuleGeometry(1.35, 5, 3, 7), cloth, 0, -3, 0);
    part(arm, new T.CapsuleGeometry(1.1, 6, 3, 7), skin, 0, -9, 0);
    group.add(arm);
    limbs.push({ leg, arm });
  }
  const ring = new T.Mesh(
    new T.RingGeometry(8, 9.4, 40),
    new T.MeshBasicMaterial({
      color,
      transparent: true,
      opacity: 0.68,
      side: T.DoubleSide,
    }),
  );
  ring.rotation.x = -Math.PI / 2;
  group.add(ring);
  return { group, limbs, ring, head };
}

// A visitor can leave while the simulator has already reused its active slot.
export function departingActors(sessions, time) {
  const result = [];
  for (const session of sessions) {
    const elapsed = time - session.end;
    if (elapsed < 0 || elapsed >= 3.2) continue;
    const progress = elapsed / 3.2;
    result.push({
      ...session,
      i: session.i + 1e9, // same look as +1000, but never the number of a real visit
      leaving: true,
      walking: true,
      progress,
      phase: elapsed * 10,
      scale: 0.94 * Math.min(1, (1 - progress) * 5),
    });
  }
  return result;
}
export function startWorld(host, read) {
  let renderer;
  try {
    renderer = new T.WebGLRenderer({ alpha: true, antialias: true });
  } catch {
    return null;
  }
  const scene = new T.Scene();
  const camera = new T.OrthographicCamera();
  const light = new T.DirectionalLight(0xffffff, 2.2);
  light.position.set(-180, 380, 220);
  scene.add(light, new T.HemisphereLight(0xffffff, 0xb0bed8, 2.25));
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.setClearColor(0, 0);
  host.append(renderer.domElement);
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  let width = 1,
    height = 1;
  const resize = new ResizeObserver(() => {
    width = host.clientWidth || 1;
    height = host.clientHeight || 1;
    camera.left = -width / 2;
    camera.right = width / 2;
    camera.top = height / 2;
    camera.bottom = -height / 2;
    camera.near = 0.1;
    camera.far = 3500;
    camera.position.set(0, 700, 700);
    camera.lookAt(0, 0, 0);
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
  });
  resize.observe(host);
  const avatars = new Map();
  renderer.setAnimationLoop(() => {
    const state = read();
    for (const {
      i: variant,
      scale = 1,
      color,
      x,
      y,
      progress,
      phase = progress * 24,
      walking,
      direction,
      selected,
      leaving,
      quietExit,
      muted = false,
      glow,
    } of state) {
      if (!avatars.has(variant)) {
        const avatar = buildAvatar(color, variant);
        avatars.set(variant, avatar);
        scene.add(avatar.group);
      }
      const { group, limbs, ring, head } = avatars.get(variant);
      if ((group.userData.muted ?? false) !== muted) {
        group.userData.muted = muted;
        group.traverse(({ material }) => {
          if (!material) return;
          const original = (material.userData.original ??= {
            transparent: material.transparent,
            opacity: material.opacity,
            depthWrite: material.depthWrite,
          });
          material.transparent = muted || original.transparent;
          material.opacity = original.opacity * (muted ? 0.075 : 1);
          material.depthWrite = !muted && original.depthWrite;
          material.needsUpdate = true;
        });
      }
      group.visible = true;
      group.position.set(
        (x / 100 - 0.5) * width,
        0,
        (y / 100 - 0.5) * height * Math.SQRT2,
      );
      group.rotation.y = direction;
      group.scale.setScalar(scale * (selected ? 1.55 : 1.32));
      ring.visible = selected || (leaving && !quietExit);
      if (leaving) ring.material.color.set(0xe55721);
      const swing = walking && !reduce.matches ? Math.sin(phase) * 0.62 : 0;
      limbs.forEach(({ leg, arm }, index) => {
        leg.rotation.x = index ? swing : -swing;
        leg.position.y = 20 + Math.max(0, leg.rotation.x) * 2.4;
        arm.rotation.z = (index ? 1 : -1) * 0.09;
        arm.rotation.x = -leg.rotation.x * 0.82;
      });
      group.rotation.z = swing * 0.065;
      if (glow && !walking && !reduce.matches) {
        // Whoever just reached a result jumps with the arms up, so the eye finds them in the crowd.
        const beat = performance.now() / 170;
        group.position.y = Math.abs(Math.sin(beat)) * 11 * scale;
        limbs.forEach(({ arm }, index) => (arm.rotation.z = (index ? 1 : -1) * (2.7 + Math.sin(beat * 2) * 0.2)));
      }
      head.rotation.x = walking ? 0.06 + Math.abs(swing) * 0.12 : 0.15;
    }
    // A screen left open for days meets thousands of visits: an avatar not drawn for a minute is freed.
    const shown = new Set(state.map((actor) => actor.i));
    const stamp = performance.now();
    for (const [id, avatar] of avatars) {
      avatar.group.visible = shown.has(id);
      if (shown.has(id)) avatar.seen = stamp;
      else if (stamp - (avatar.seen ?? stamp) > 60000) {
        scene.remove(avatar.group);
        avatar.group.traverse(({ geometry, material }) => {
          geometry?.dispose();
          material?.dispose();
        });
        avatars.delete(id);
      }
    }
    renderer.render(scene, camera);
  });
  return () => {
    resize.disconnect();
    renderer.setAnimationLoop(null);
    scene.traverse((object) => {
      object.geometry?.dispose();
      object.material?.dispose();
    });
    renderer.dispose();
    renderer.domElement.remove();
  };
}
