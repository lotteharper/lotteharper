"use strict";

// The game state lives in index.html; this renderer caches exposed voxel faces
// in small chunks so camera movement does not rebuild or project the world.
function createVoxelRenderer() {
  const CHUNK_SIZE = 8;
  const CAVE_RENDER_BAND = 10;
  const NAMETAG_RANGE = 16;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1;

  const scene = new THREE.Scene();
  // The original game uses a left-handed world (+Z forward, +X right).
  const world = new THREE.Group();
  world.scale.x = -1;
  scene.add(world);
  const selectionBox = new THREE.BoxGeometry(1.005, 1.005, 1.005);
  const selectionOutline = new THREE.LineSegments(
    new THREE.EdgesGeometry(selectionBox),
    new THREE.LineBasicMaterial({ color: 0x000000, depthWrite: false, toneMapped: false })
  );
  selectionBox.dispose();
  selectionOutline.name = "selectionOutline";
  selectionOutline.visible = false;
  selectionOutline.renderOrder = 1;
  world.add(selectionOutline);
  const view = new THREE.PerspectiveCamera(70, 1, 0.1, 150);
  const ambient = new THREE.HemisphereLight(0xb9d8ff, 0x59432b, 0.6);
  const fill = new THREE.AmbientLight(0xd1deef, 0.35);
  const sun = new THREE.DirectionalLight(0xffedcd, 1.5);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -24, right: 24, top: 24, bottom: -24, near: 0.5, far: 100 });
  sun.shadow.bias = -0.001;
  sun.shadow.normalBias = 0.05;
  const moonlight = new THREE.DirectionalLight(0xb9d1ff, 0);
  moonlight.name = "moonlight";
  scene.add(ambient, fill, sun, sun.target, moonlight, moonlight.target);

  const celestialGeometry = new THREE.CircleGeometry(5, 32);
  const sunDisc = new THREE.Mesh(celestialGeometry,
    new THREE.MeshBasicMaterial({ color: 0xffe27a, toneMapped: false, depthWrite: false, transparent: true }));
  const moonDisc = new THREE.Mesh(celestialGeometry,
    new THREE.MeshBasicMaterial({ color: 0xdce6f5, toneMapped: false, depthWrite: false, transparent: true }));
  sunDisc.name = "sunDisc";
  moonDisc.name = "moonDisc";
  sunDisc.renderOrder = moonDisc.renderOrder = -2;
  scene.add(sunDisc, moonDisc);
  const sunDayColor = new THREE.Color(0xffe27a);
  const sunHorizonColor = new THREE.Color(0xff773f);
  const skyDirection = new THREE.Vector3();
  const skyDome = new THREE.Mesh(
    new THREE.SphereGeometry(120, 32, 16),
    new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false, depthTest: false, toneMapped: false,
      uniforms: {
        daylight: { value: 0 },
        twilight: { value: 0 },
        sunDirection: { value: new THREE.Vector3() },
        nightZenith: { value: new THREE.Color(0x263957) },
        nightHorizon: { value: new THREE.Color(0x344961) },
        dayZenith: { value: new THREE.Color(0x79b9eb) },
        dayHorizon: { value: new THREE.Color(0xc5e2f4) },
        sunsetRed: { value: new THREE.Color(0xdf552e) },
        sunsetYellow: { value: new THREE.Color(0xffc15c) }
      },
      vertexShader: `
        varying vec3 skyPosition;
        void main() {
          skyPosition = position;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: `
        uniform float daylight;
        uniform float twilight;
        uniform vec3 sunDirection;
        uniform vec3 nightZenith;
        uniform vec3 nightHorizon;
        uniform vec3 dayZenith;
        uniform vec3 dayHorizon;
        uniform vec3 sunsetRed;
        uniform vec3 sunsetYellow;
        varying vec3 skyPosition;
        void main() {
          vec3 direction = normalize(skyPosition);
          float height = max(direction.y, 0.0);
          float horizon = 1.0 - smoothstep(0.0, 0.7, height);
          vec3 night = mix(nightZenith, nightHorizon, horizon);
          vec3 day = mix(dayZenith, dayHorizon, horizon);
          vec3 color = mix(night, day, daylight);
          vec2 horizontal = direction.xz / max(length(direction.xz), 0.0001);
          float towardSun = max(dot(horizontal, normalize(sunDirection.xz)), 0.0);
          float glow = twilight * pow(towardSun, 2.0) * (1.0 - smoothstep(0.0, 0.55, height));
          vec3 warm = mix(sunsetYellow, sunsetRed, smoothstep(0.02, 0.35, height));
          color = mix(color, warm, glow * 0.9);
          gl_FragColor = vec4(color, 1.0);
          #include <colorspace_fragment>
        }
      `
    })
  );
  skyDome.name = "skyDome";
  skyDome.renderOrder = -1000;
  skyDome.frustumCulled = false;
  scene.add(skyDome);

  // Keep the pattern stable between frames without affecting game randomness.
  let skySeed = 123456;
  const skyRandom = () => {
    skySeed = (Math.imul(skySeed, 1664525) + 1013904223) >>> 0;
    return skySeed / 4294967296;
  };
  const skyPoint = (radius, minY, maxY) => {
    const y = minY + skyRandom() * (maxY - minY);
    const azimuth = skyRandom() * Math.PI * 2;
    const horizontal = Math.sqrt(1 - y * y);
    return new THREE.Vector3(Math.cos(azimuth) * horizontal, y, Math.sin(azimuth) * horizontal)
      .multiplyScalar(radius);
  };
  const starPositions = [];
  const starSizes = [];
  for (let i = 0; i < 240; i++) {
    starPositions.push(...skyPoint(110, 0.02, 1).toArray());
    starSizes.push(1.2 + skyRandom() * 2.2);
  }
  const starGeometry = new THREE.BufferGeometry();
  starGeometry.setAttribute("position", new THREE.Float32BufferAttribute(starPositions, 3));
  starGeometry.setAttribute("size", new THREE.Float32BufferAttribute(starSizes, 1));
  const stars = new THREE.Points(starGeometry, new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, toneMapped: false,
    uniforms: { opacity: { value: 0 }, pixelRatio: { value: renderer.getPixelRatio() } },
    vertexShader: `
      attribute float size;
      uniform float pixelRatio;
      void main() {
        gl_PointSize = size * pixelRatio;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      uniform float opacity;
      void main() {
        gl_FragColor = vec4(0.94, 0.96, 1.0, opacity);
        #include <colorspace_fragment>
      }
    `
  }));
  stars.name = "stars";
  stars.renderOrder = -3;
  stars.frustumCulled = false;
  scene.add(stars);

  const cloudVertices = [];
  for (let i = 0; i < 28; i++) {
    const center = skyPoint(90, 0.12, 0.96);
    const normal = center.clone().normalize();
    const right = new THREE.Vector3(0, 1, 0).cross(normal).normalize();
    const up = normal.clone().cross(right).normalize();
    const width = 5 + skyRandom() * 7;
    const height = 2 + skyRandom() * 2;
    const addStrip = (left, bottom, rightEdge, top) => {
      const corner = (x, y) => center.clone().addScaledVector(right, x * width)
        .addScaledVector(up, y * height).toArray();
      const a = corner(left, bottom), b = corner(rightEdge, bottom);
      const c = corner(rightEdge, top), d = corner(left, top);
      cloudVertices.push(...a, ...b, ...c, ...a, ...c, ...d);
    };
    addStrip(-0.5, -0.5, 0.5, -0.15);
    addStrip(-0.42, -0.15, 0.4, 0.2);
    addStrip(-0.25, 0.2, 0.2, 0.5);
  }
  const cloudGeometry = new THREE.BufferGeometry();
  cloudGeometry.setAttribute("position", new THREE.Float32BufferAttribute(cloudVertices, 3));
  const clouds = new THREE.Mesh(cloudGeometry, new THREE.MeshBasicMaterial({
    color: 0xffffff, side: THREE.DoubleSide, transparent: true, opacity: 0.85,
    depthWrite: false, toneMapped: false
  }));
  clouds.name = "clouds";
  clouds.renderOrder = -1;
  clouds.frustumCulled = false;
  scene.add(clouds);
  const nightCloudColor = new THREE.Color(0x71819b);
  const dayCloudColor = new THREE.Color(0xffffff);

  const torchLights = new Map();
  const terrainMaterial = new THREE.MeshLambertMaterial({
    vertexColors: true, side: THREE.DoubleSide, shadowSide: THREE.FrontSide
  });
  const torchMaterial = new THREE.MeshLambertMaterial({
    vertexColors: true, side: THREE.DoubleSide, shadowSide: THREE.FrontSide, emissive: 0x8b3c05
  });
  const doorMaterial = new THREE.MeshLambertMaterial({ color: ITEM_DEFINITIONS.door.color });
  const chestMaterial = new THREE.MeshLambertMaterial({ color: ITEM_DEFINITIONS.chest.color });
  const chestSeamMaterial = new THREE.MeshLambertMaterial({ color: 0x4c2b17 });
  const chestBodyGeometry = new THREE.BoxGeometry(1, 0.73, 1);
  const chestSeamGeometry = new THREE.BoxGeometry(1, 0.02, 1);
  const chestLidGeometry = new THREE.BoxGeometry(1, 0.25, 1);
  const avatarBodyGeometry = new THREE.BoxGeometry(0.65, 0.85, 0.4);
  const avatarHeadGeometry = new THREE.BoxGeometry(0.42, 0.42, 0.42);
  const avatarEyeGeometry = new THREE.BoxGeometry(0.055, 0.065, 0.01);
  const avatarArmGeometry = new THREE.BoxGeometry(0.2, 0.6, 0.24);
  const avatarLegGeometry = new THREE.BoxGeometry(0.26, 0.24, 0.3);
  const avatarCapGeometry = new THREE.BoxGeometry(0.44, 0.15, 0.44);
  const avatarLeggingsGeometry = new THREE.BoxGeometry(0.28, 0.28, 0.32);
  const avatarBootGeometry = new THREE.BoxGeometry(0.29, 0.2, 0.33);
  const doorGeometry = new THREE.BoxGeometry(1, 1, DOOR_THICKNESS);
  const avatarHeadMaterial = new THREE.MeshLambertMaterial({ color: 0xe4bd96 });
  const avatarEyeMaterial = new THREE.MeshLambertMaterial({ color: 0x29211e });
  const avatarLegMaterial = new THREE.MeshLambertMaterial({ color: 0x394659 });
  const armorMaterials = Object.fromEntries(Object.keys(ARMOR_TIERS).map(tier =>
    [tier, new THREE.MeshLambertMaterial({ color: ITEM_DEFINITIONS[`${tier}_ore`].color })]
  ));
  const arrowShaftGeometry = new THREE.BoxGeometry(0.06, 0.06, 0.7);
  const arrowTipGeometry = new THREE.ConeGeometry(0.09, 0.18, 4);
  const arrowFletchingGeometry = new THREE.BoxGeometry(0.18, 0.18, 0.12);
  const dropGeometry = new THREE.PlaneGeometry(1, 1);
  const arrowShaftMaterial = new THREE.MeshLambertMaterial({ color: 0x9b6738 });
  const arrowTipMaterial = new THREE.MeshLambertMaterial({ color: 0xc7cbd0 });
  const arrowFletchingMaterial = new THREE.MeshLambertMaterial({ color: 0xf3eee2 });
  const chunks = new Map();
  const dirty = new Set();
  const avatars = new Map();
  const arrowMeshes = new Map();
  const dropMeshes = new Map();
  const dropTextures = new Map();
  const doorSwings = new Map();
  const chestSwings = new Map();
  let band = null;

  const keyForChunk = (x, z) => `${x},${z}`;
  const chunkAt = value => Math.floor(value / CHUNK_SIZE);

  function invalidate(key) {
    const [x, , z] = key.split(",").map(Number);
    // A changed voxel can expose faces in an adjacent chunk.
    for (const [dx, dz] of [[0, 0], [-1, 0], [1, 0], [0, -1], [0, 1]]) {
      dirty.add(keyForChunk(chunkAt(x + dx), chunkAt(z + dz)));
    }
  }

  function invalidateAll() {
    for (const key of chunks.keys()) dirty.add(key);
  }

  function removeChunk(key) {
    const chunk = chunks.get(key);
    if (!chunk) return;
    for (const mesh of chunk.meshes) {
      world.remove(mesh);
      mesh.geometry.dispose();
    }
    for (const door of chunk.doors) world.remove(door.mesh);
    for (const chest of chunk.chests) world.remove(chest.group);
    chunks.delete(key);
  }

  function buildChunk(cx, cz, cameraY) {
    const arrays = {
      terrain: { positions: [], normals: [], colors: [] },
      torch: { positions: [], normals: [], colors: [] }
    };
    const doors = [];
    const chests = [];
    const torches = [];
    const startX = cx * CHUNK_SIZE;
    const startZ = cz * CHUNK_SIZE;

    function quad(target, points, normal, color) {
      const rgb = new THREE.Color(color);
      const a = points[1].map((value, i) => value - points[0][i]);
      const b = points[2].map((value, i) => value - points[0][i]);
      const front = (a[1] * b[2] - a[2] * b[1]) * normal[0] +
        (a[2] * b[0] - a[0] * b[2]) * normal[1] +
        (a[0] * b[1] - a[1] * b[0]) * normal[2] > 0;
      const indices = front ? [0, 1, 2, 0, 2, 3] : [0, 2, 1, 0, 3, 2];
      for (const i of indices) {
        target.positions.push(...points[i]);
        target.normals.push(...normal);
        target.colors.push(rgb.r, rgb.g, rgb.b);
      }
    }

    function addBlock(block) {
      const type = blockType(block);
      const { x, y, z } = block;
      if (type === "chest") {
        const group = new THREE.Group();
        group.position.set(x, y, z);
        const body = new THREE.Mesh(chestBodyGeometry, chestMaterial);
        body.position.set(0.5, 0.365, 0.5);
        const seam = new THREE.Mesh(chestSeamGeometry, chestSeamMaterial);
        seam.position.set(0.5, 0.74, 0.5);
        const hinge = new THREE.Group();
        hinge.position.set(0.5, 0.75, 1);
        const lid = new THREE.Mesh(chestLidGeometry, chestMaterial);
        lid.position.set(0, 0.125, -0.5);
        for (const mesh of [body, seam, lid]) mesh.castShadow = mesh.receiveShadow = true;
        hinge.add(lid);
        group.add(body, seam, hinge);
        world.add(group);
        chests.push({ block, group, hinge });
        return;
      }
      if (type === "door" && doorStateFromColor(block.color)) {
        const state = doorStateFromColor(block.color);
        if (!state.upper) {
          const mesh = new THREE.Mesh(doorGeometry, doorMaterial);
          mesh.castShadow = true;
          mesh.receiveShadow = true;
          world.add(mesh);
          doors.push({ block, mesh });
        }
        return;
      }
      if (["flower_red", "flower_yellow", "flower_blue", "grass", "sapling", "crop"].includes(type)) {
        const stage = type === "crop" ? (cropStates.get(blockKey(x, y, z)) || 0) : 1;
        const height = type === "crop" ? 0.25 + stage * 0.1 : 0.72;
        const color = type === "crop" ? (stage >= 7 ? "#d6b63e" : "#6c9f32") : block.color;
        quad(arrays.terrain, [[x + 0.12, y, z + 0.12], [x + 0.88, y, z + 0.88],
          [x + 0.88, y + height, z + 0.88], [x + 0.12, y + height, z + 0.12]],
        [-Math.SQRT1_2, 0, Math.SQRT1_2], color);
        quad(arrays.terrain, [[x + 0.88, y, z + 0.12], [x + 0.12, y, z + 0.88],
          [x + 0.12, y + height, z + 0.88], [x + 0.88, y + height, z + 0.12]],
        [Math.SQRT1_2, 0, Math.SQRT1_2], color);
        return;
      }

      if (type === "ladder") {
        const [dx, dz] = ladderDirection(block.color);
        const centerX = x + 0.5 - dx * (0.5 - LADDER_THICKNESS);
        const centerZ = z + 0.5 - dz * (0.5 - LADDER_THICKNESS);
        const point = (u, v) => [centerX - dz * (u - 0.5), y + v,
          centerZ + dx * (u - 0.5)];
        for (const [left, right, bottom, top] of [
          [0.08, 0.2, 0, 1], [0.8, 0.92, 0, 1],
          [0.2, 0.8, 0.2, 0.3], [0.2, 0.8, 0.45, 0.55],
          [0.2, 0.8, 0.7, 0.8]
        ]) {
          quad(arrays.terrain, [point(left, bottom), point(right, bottom),
            point(right, top), point(left, top)], [dx, 0, dz], ITEM_DEFINITIONS.ladder.color);
        }
        return;
      }

      if (isSlantedSlab(type)) {
        const directions = slantedSlabDirections(block);
        const [dx, dz] = directions[0];
        const color = ITEM_DEFINITIONS[type.startsWith("wood_") ? "planks" : "stone"].color;
        if (directions.length === 2) {
          const [sx, sz] = directions[1];
          const point = (a, b, height) => [
            x + 0.5 + dx * (a - 0.5) + sx * (b - 0.5),
            y + height,
            z + 0.5 + dz * (a - 0.5) + sz * (b - 0.5)
          ];
          const low = point(0, 0, 0), sideA = point(1, 0, 0);
          const sideB = point(0, 1, 0), base = point(1, 1, 0);
          const peak = point(1, 1, 1);
          const faces = [
            [[-dx * Math.SQRT1_2, Math.SQRT1_2, -dz * Math.SQRT1_2], [low, sideB, peak, peak]],
            [[-sx * Math.SQRT1_2, Math.SQRT1_2, -sz * Math.SQRT1_2], [low, sideA, peak, peak]],
            [[dx, 0, dz], [sideA, base, peak, peak]],
            [[sx, 0, sz], [sideB, base, peak, peak]],
            [[0, -1, 0], [low, sideA, base, sideB]]
          ];
          for (const [normal, points] of faces) quad(arrays.terrain, points, normal, color);
          return;
        }
        const point = (along, across, height) => [
          x + 0.5 + dx * (along - 0.5) - dz * (across - 0.5),
          y + height,
          z + 0.5 + dz * (along - 0.5) + dx * (across - 0.5)
        ];
        const lowLeft = point(0, 0, 0), lowRight = point(0, 1, 0);
        const baseLeft = point(1, 0, 0), baseRight = point(1, 1, 0);
        const highLeft = point(1, 0, 1), highRight = point(1, 1, 1);
        const faces = [
          [[-dx * Math.SQRT1_2, Math.SQRT1_2, -dz * Math.SQRT1_2],
            [lowLeft, highLeft, highRight, lowRight]],
          [[dx, 0, dz], [baseLeft, baseRight, highRight, highLeft]],
          [[0, -1, 0], [lowLeft, lowRight, baseRight, baseLeft]],
          [[dz, 0, -dx], [lowLeft, baseLeft, highLeft, highLeft]],
          [[-dz, 0, dx], [lowRight, highRight, baseRight, baseRight]]
        ];
        for (const [normal, points] of faces) quad(arrays.terrain, points, normal, color);
        return;
      }

      if (isPartialBlock(type)) {
        const color = ITEM_DEFINITIONS[type.startsWith("wood_") ? "planks" : "stone"].color;
        for (const [index, box] of blockBoxes(block).entries()) {
          const { minX, maxX, minY, maxY, minZ, maxZ } = box;
          const faces = [
            [[0, 0, -1], [[minX, minY, minZ], [maxX, minY, minZ], [maxX, maxY, minZ], [minX, maxY, minZ]]],
            [[0, 0, 1], [[maxX, minY, maxZ], [minX, minY, maxZ], [minX, maxY, maxZ], [maxX, maxY, maxZ]]],
            [[0, 1, 0], [[minX, maxY, minZ], [maxX, maxY, minZ], [maxX, maxY, maxZ], [minX, maxY, maxZ]]],
            [[-1, 0, 0], [[minX, minY, maxZ], [minX, minY, minZ], [minX, maxY, minZ], [minX, maxY, maxZ]]],
            [[1, 0, 0], [[maxX, minY, minZ], [maxX, minY, maxZ], [maxX, maxY, maxZ], [maxX, maxY, minZ]]]
          ];
          if (index === 0) faces.push(
            [[0, -1, 0], [[minX, minY, maxZ], [maxX, minY, maxZ], [maxX, minY, minZ], [minX, minY, minZ]]]
          );
          for (const [normal, points] of faces) quad(arrays.terrain, points, normal, color);
        }
        return;
      }

      const direction = type === "torch" ? torchDirection(block.color) : null;
      if (direction) {
        const [dx, dz] = direction;
        const sine = Math.sin(Math.PI / 6), cosine = Math.cos(Math.PI / 6);
        const halfWidth = 0.09;
        const offset = halfWidth * cosine;
        const baseX = x + 0.5 - dx * (0.5 - offset);
        const baseZ = z + 0.5 - dz * (0.5 - offset);
        const transform = (u, v, w, point) => {
          const along = u * cosine + v * sine;
          return [dx * along - dz * w + (point ? baseX : 0),
            -u * sine + v * cosine + (point ? y + 0.28 : 0),
            dz * along + dx * w + (point ? baseZ : 0)];
        };
        const faces = [
          [[0, 0, -1], [[-halfWidth, 0, -halfWidth], [halfWidth, 0, -halfWidth], [halfWidth, 0.72, -halfWidth], [-halfWidth, 0.72, -halfWidth]]],
          [[0, 0, 1], [[halfWidth, 0, halfWidth], [-halfWidth, 0, halfWidth], [-halfWidth, 0.72, halfWidth], [halfWidth, 0.72, halfWidth]]],
          [[0, -1, 0], [[-halfWidth, 0, halfWidth], [halfWidth, 0, halfWidth], [halfWidth, 0, -halfWidth], [-halfWidth, 0, -halfWidth]]],
          [[0, 1, 0], [[-halfWidth, 0.72, -halfWidth], [halfWidth, 0.72, -halfWidth], [halfWidth, 0.72, halfWidth], [-halfWidth, 0.72, halfWidth]]],
          [[-1, 0, 0], [[-halfWidth, 0, halfWidth], [-halfWidth, 0, -halfWidth], [-halfWidth, 0.72, -halfWidth], [-halfWidth, 0.72, halfWidth]]],
          [[1, 0, 0], [[halfWidth, 0, -halfWidth], [halfWidth, 0, halfWidth], [halfWidth, 0.72, halfWidth], [halfWidth, 0.72, -halfWidth]]]
        ];
        for (const [normal, points] of faces) {
          quad(arrays.torch, points.map(p => transform(...p, true)),
            transform(...normal, false), ITEM_DEFINITIONS.torch.color);
        }
        torches.push(transform(0, 0.72, 0, true));
        return;
      }

      const thin = type === "fence" || type === "torch";
      if (type === "torch") torches.push([x + 0.5, y + 0.7, z + 0.5]);
      const target = type === "torch" ? arrays.torch : arrays.terrain;
      const inset = type === "torch" ? 0.375 : thin ? 0.25 : 0;
      const minX = x + inset;
      const maxX = x + 1 - inset;
      const minZ = z + inset;
      const maxZ = z + 1 - inset;
      const faces = [
        [[0, 0, -1], [[minX, y, minZ], [maxX, y, minZ], [maxX, y + 1, minZ], [minX, y + 1, minZ]]],
        [[0, 0, 1], [[maxX, y, maxZ], [minX, y, maxZ], [minX, y + 1, maxZ], [maxX, y + 1, maxZ]]],
        [[0, -1, 0], [[minX, y, maxZ], [maxX, y, maxZ], [maxX, y, minZ], [minX, y, minZ]]],
        [[0, 1, 0], [[minX, y + 1, minZ], [maxX, y + 1, minZ], [maxX, y + 1, maxZ], [minX, y + 1, maxZ]]],
        [[-1, 0, 0], [[minX, y, maxZ], [minX, y, minZ], [minX, y + 1, minZ], [minX, y + 1, maxZ]]],
        [[1, 0, 0], [[maxX, y, minZ], [maxX, y, maxZ], [maxX, y + 1, maxZ], [maxX, y + 1, minZ]]]
      ];
      for (const [normal, points] of faces) {
        const [nx, ny, nz] = normal;
        if (!thin && (isOpaqueCube(x + nx, y + ny, z + nz) ||
            (type === "water" && blockType(getBlock(x + nx, y + ny, z + nz)) === "water"))) continue;
        quad(target, points, normal, block.color);
      }
    }

    for (let x = startX; x < startX + CHUNK_SIZE; x++) {
      for (let z = startZ; z < startZ + CHUNK_SIZE; z++) {
        const top = terrainHeight(x, z);
        const lowestNeighbor = Math.min(top, terrainHeight(x - 1, z), terrainHeight(x + 1, z),
          terrainHeight(x, z - 1), terrainHeight(x, z + 1));
        const surfaceLow = Math.max(WORLD_MIN_Y, lowestNeighbor - 1);
        const bandLow = Math.max(WORLD_MIN_Y, cameraY - CAVE_RENDER_BAND);
        const bandHigh = Math.min(cameraY + CAVE_RENDER_BAND + CHUNK_SIZE - 1, surfaceLow - 1);
        for (let y = bandLow; y <= bandHigh; y++) {
          const block = getBlock(x, y, z);
          if (block) addBlock(block);
        }
        for (let y = surfaceLow; y < top + 7; y++) {
          const block = getBlock(x, y, z);
          if (block) addBlock(block);
        }
      }
    }

    for (const [key, block] of placedBlocks) {
      if (!blockEdits.has(key) && chunkAt(block.x) === cx && chunkAt(block.z) === cz &&
          block.y >= terrainHeight(block.x, block.z) + 7) addBlock(block);
    }
    for (const [key, block] of blockEdits) {
      if (block && chunkAt(block.x) === cx && chunkAt(block.z) === cz &&
          block.y >= terrainHeight(block.x, block.z) + 7) addBlock(block);
    }

    const meshes = [];
    for (const [name, data] of Object.entries(arrays)) {
      if (!data.positions.length) continue;
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.Float32BufferAttribute(data.positions, 3));
      geometry.setAttribute("normal", new THREE.Float32BufferAttribute(data.normals, 3));
      geometry.setAttribute("color", new THREE.Float32BufferAttribute(data.colors, 3));
      geometry.computeBoundingSphere();
      const mesh = new THREE.Mesh(geometry, name === "torch" ? torchMaterial : terrainMaterial);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      world.add(mesh);
      meshes.push(mesh);
    }
    chunks.set(keyForChunk(cx, cz), { meshes, doors, chests, torches });
  }

  function updateDoors(dt) {
    const visible = new Set();
    for (const chunk of chunks.values()) {
      for (const { block, mesh } of chunk.doors) {
        const key = blockKey(block.x, block.y, block.z);
        visible.add(key);
        const state = doorStateFromColor(block.color);
        const target = state.open ? 1 : 0;
        let value = doorSwings.has(key) ? doorSwings.get(key) : target;
        value += Math.max(-dt / DOOR_SWING_MS, Math.min(dt / DOOR_SWING_MS, target - value));
        doorSwings.set(key, value);
        const corners = doorFootprint(state, value * Math.PI / 2);
        const height = doorPartner(block.x, block.y, block.z) ? 2 : 1;
        mesh.position.set(block.x + corners.reduce((sum, p) => sum + p[0], 0) / 4,
          block.y + height / 2, block.z + corners.reduce((sum, p) => sum + p[1], 0) / 4);
        mesh.rotation.y = -Math.atan2(corners[1][1] - corners[0][1], corners[1][0] - corners[0][0]);
        mesh.scale.y = height;
      }
    }
    for (const key of doorSwings.keys()) if (!visible.has(key)) doorSwings.delete(key);
  }

  function updateChests(dt) {
    const visible = new Set();
    for (const chunk of chunks.values()) {
      for (const { block, hinge } of chunk.chests) {
        const key = blockKey(block.x, block.y, block.z);
        visible.add(key);
        const target = chestOpen && activeChestKey === key ? 1 : 0;
        let value = chestSwings.get(key) || 0;
        value += Math.max(-dt / DOOR_SWING_MS, Math.min(dt / DOOR_SWING_MS, target - value));
        chestSwings.set(key, value);
        hinge.rotation.x = value * Math.PI / 2;
      }
    }
    for (const key of chestSwings.keys()) if (!visible.has(key)) chestSwings.delete(key);
  }

  function updateAvatars(dt) {
    for (const [id, avatar] of avatars) {
      if (!remotePlayers.has(id)) {
        world.remove(avatar.group);
        avatar.material.dispose();
        if (avatar.held) avatar.held.material.dispose();
        if (avatar.nametag) {
          scene.remove(avatar.nametag);
          avatar.nametag.material.map.dispose();
          avatar.nametag.material.dispose();
        }
        avatars.delete(id);
      }
    }
    for (const [id, position] of remotePlayers) {
      if (!position || !Number.isFinite(position.x) || !Number.isFinite(position.y) ||
          !Number.isFinite(position.z)) continue;
      const yaw = Number.isFinite(position.yaw) ? position.yaw : 0;
      const pitch = Number.isFinite(position.pitch)
        ? Math.max(-Math.PI / 2, Math.min(Math.PI / 2, position.pitch)) : 0;
      let avatar = avatars.get(id);
      if (!avatar) {
        const group = new THREE.Group();
        const material = new THREE.MeshLambertMaterial({ color: playerColor(id) });
        const body = new THREE.Mesh(avatarBodyGeometry, material);
        const neck = new THREE.Group();
        const head = new THREE.Mesh(avatarHeadGeometry, avatarHeadMaterial);
        const cap = new THREE.Mesh(avatarCapGeometry, avatarHeadMaterial);
        cap.position.y = 0.35;
        cap.visible = false;
        body.position.y = 0.85;
        neck.position.y = 1.29;
        head.position.y = 0.21;
        for (const x of [-0.1, 0.1]) {
          const eye = new THREE.Mesh(avatarEyeGeometry, avatarEyeMaterial);
          eye.position.set(x, 0.04, 0.215);
          head.add(eye);
        }
        body.castShadow = head.castShadow = true;
        neck.add(head, cap);
        group.add(body, neck);
        const arms = [-1, 1].map(side => {
          const pivot = new THREE.Group();
          pivot.position.set(side * 0.43, 1.22, 0);
          const arm = new THREE.Mesh(avatarArmGeometry, material);
          arm.position.y = -0.3;
          arm.castShadow = true;
          pivot.add(arm);
          group.add(pivot);
          return pivot;
        });
        const legs = [-1, 1].map(side => {
          const pivot = new THREE.Group();
          pivot.position.set(side * 0.17, 0.48, 0);
          const leg = new THREE.Mesh(avatarLegGeometry, avatarLegMaterial);
          leg.position.y = -0.12;
          leg.castShadow = true;
          pivot.add(leg);
          const leggings = new THREE.Mesh(avatarLeggingsGeometry, avatarLegMaterial);
          leggings.position.y = -0.14;
          leggings.visible = false;
          pivot.add(leggings);
          const boot = new THREE.Mesh(avatarBootGeometry, avatarLegMaterial);
          boot.position.y = -0.38;
          boot.visible = false;
          pivot.add(boot);
          const shin = new THREE.Mesh(avatarLegGeometry, avatarLegMaterial);
          shin.position.y = -0.36;
          shin.castShadow = true;
          pivot.add(shin);
          group.add(pivot);
          return pivot;
        });
        world.add(group);
        group.rotation.y = Math.atan2(Math.sin(yaw), Math.cos(yaw));
        neck.rotation.x = -pitch;
        avatar = { group, body, cap, neck, material, arms, legs, phase: 0, movingFor: 0,
          lastX: position.x, lastZ: position.z };
        avatars.set(id, avatar);
      }
      if (Math.hypot(position.x - avatar.lastX, position.z - avatar.lastZ) > 0.001) {
        avatar.movingFor = 200;
      } else {
        avatar.movingFor = Math.max(0, avatar.movingFor - dt);
      }
      avatar.lastX = position.x;
      avatar.lastZ = position.z;
      avatar.phase += Math.max(0, dt) / 1000;
      const walking = avatar.movingFor > 0;
      const swing = walking ? Math.sin(avatar.phase * 9) * 0.6 : 0;
      const idle = Math.sin(avatar.phase * 2) * 0.07;
      const crawling = position.posture === "crawl";
      const crouching = position.posture === "crouch";
      avatar.body.position.set(0, crawling ? 0.42 : crouching ? 0.72 : 0.85, 0);
      avatar.body.rotation.x = crawling ? Math.PI / 2 : crouching ? 0.45 : 0;
      avatar.neck.position.set(0, crawling ? 0.35 : crouching ? 0.97 : 1.29,
        crawling ? 0.42 : crouching ? 0.2 : 0);
      for (const [index, arm] of avatar.arms.entries()) {
        arm.position.y = crawling ? 0.55 : crouching ? 0.97 : 1.22;
        arm.position.z = crawling ? 0.25 : crouching ? 0.16 : 0;
        arm.rotation.x = (crawling ? -1.15 : crouching ? -0.3 : 0) +
          (index === 0 ? -swing + idle : swing - idle);
      }
      for (const [index, leg] of avatar.legs.entries()) {
        leg.position.y = crawling ? 0.32 : crouching ? 0.4 : 0.48;
        leg.position.z = crawling ? -0.35 : crouching ? -0.12 : 0;
        leg.rotation.x = (crawling ? 1.2 : crouching ? -0.55 : 0) +
          (index === 0 ? swing : -swing);
        const knee = crouching ? 1.1 : crawling ? 0.4 : 0;
        const shin = leg.children[3], boot = leg.children[2];
        shin.rotation.x = boot.rotation.x = knee;
        shin.position.set(0, -0.24 - 0.12 * Math.cos(knee), -0.12 * Math.sin(knee));
        boot.position.set(0, -0.24 - 0.14 * Math.cos(knee), -0.14 * Math.sin(knee));
      }
      const equipped = Array.isArray(position.armor) ? position.armor : [];
      const armorMaterial = index => {
        const type = equipped[index];
        if (typeof type !== "string" || !type.endsWith(`_${ARMOR_PARTS[index]}`)) return null;
        const tier = type.slice(0, -ARMOR_PARTS[index].length - 1);
        return Object.hasOwn(armorMaterials, tier) ? armorMaterials[tier] : null;
      };
      const capMaterial = armorMaterial(0);
      avatar.cap.visible = !!capMaterial;
      if (capMaterial) avatar.cap.material = capMaterial;
      const chestMaterial = armorMaterial(1) || avatar.material;
      avatar.body.material = chestMaterial;
      for (const arm of avatar.arms) arm.children[0].material = chestMaterial;
      for (const [index, childIndex] of [[2, 1], [3, 2]]) {
        const material = armorMaterial(index);
        for (const leg of avatar.legs) {
          const piece = leg.children[childIndex];
          piece.visible = !!material;
          if (material) piece.material = material;
        }
      }
      const heldType = typeof position.held === "string" && ITEM_DEFINITIONS[position.held]
        ? position.held : null;
      if (avatar.heldType !== heldType) {
        if (avatar.held) {
          avatar.arms[1].remove(avatar.held);
          avatar.held.material.dispose();
          avatar.held = null;
        }
        avatar.heldType = heldType;
        if (heldType) {
          let texture = dropTextures.get(`held:${heldType}`);
          if (!texture) {
            const image = document.createElement("canvas");
            image.width = image.height = 128;
            const context = image.getContext("2d");
            const icon = itemIcon(heldType);
            if (icon) {
              context.font = "96px sans-serif";
              context.textAlign = "center";
              context.textBaseline = "middle";
              context.fillText(icon, 64, 68);
            } else {
              context.fillStyle = ITEM_DEFINITIONS[heldType].color;
              context.fillRect(22, 22, 84, 84);
              context.strokeStyle = "#333";
              context.lineWidth = 5;
              context.strokeRect(22, 22, 84, 84);
            }
            texture = new THREE.CanvasTexture(image);
            texture.colorSpace = THREE.SRGBColorSpace;
            dropTextures.set(`held:${heldType}`, texture);
          }
          avatar.held = new THREE.Sprite(new THREE.SpriteMaterial({
            map: texture, transparent: true, depthWrite: false, toneMapped: false
          }));
          avatar.held.position.set(0, -0.62, 0.12);
          avatar.held.scale.set(0.48, 0.48, 1);
          avatar.arms[1].add(avatar.held);
        }
      }
      avatar.group.position.set(position.x, position.y, position.z);
      const blend = 1 - Math.exp(-Math.max(0, dt) / 100);
      const yawDelta = yaw - avatar.group.rotation.y;
      avatar.group.rotation.y += Math.atan2(Math.sin(yawDelta), Math.cos(yawDelta)) * blend;
      avatar.neck.rotation.x += (-pitch + (crouching ? 0.2 : 0) - avatar.neck.rotation.x) * blend;
      const username = remotePlayerNames.get(id);
      if (avatar.username !== username) {
        if (avatar.nametag) {
          scene.remove(avatar.nametag);
          avatar.nametag.material.map.dispose();
          avatar.nametag.material.dispose();
          avatar.nametag = null;
        }
        avatar.username = username;
        if (username) {
          const image = document.createElement("canvas");
          const context = image.getContext("2d");
          context.font = "bold 32px sans-serif";
          image.width = Math.min(1024, Math.ceil(context.measureText(username).width) + 24);
          image.height = 48;
          context.font = "bold 32px sans-serif";
          context.textAlign = "center";
          context.textBaseline = "middle";
          context.fillStyle = "rgba(0, 0, 0, 0.65)";
          context.fillRect(0, 0, image.width, image.height);
          context.fillStyle = "#ffffff";
          context.fillText(username, image.width / 2, image.height / 2, image.width - 24);
          const texture = new THREE.CanvasTexture(image);
          texture.colorSpace = THREE.SRGBColorSpace;
          avatar.nametag = new THREE.Sprite(new THREE.SpriteMaterial({
            map: texture, transparent: true, depthWrite: false, toneMapped: false
          }));
          avatar.nametag.scale.set(image.width / image.height * 0.35, 0.35, 1);
          scene.add(avatar.nametag);
        }
      }
      if (avatar.nametag) {
        avatar.nametag.position.set(-position.x, position.y + postureHeight(position.posture) + 0.25, position.z);
        avatar.nametag.visible = Math.hypot(position.x - camera.pos[0],
          position.y - camera.pos[1], position.z - camera.pos[2]) <= NAMETAG_RANGE;
      }
    }
  }

  function updateArrowMeshes() {
    const active = new Set(arrows);
    for (const [arrow, mesh] of arrowMeshes) {
      if (!active.has(arrow)) {
        scene.remove(mesh);
        arrowMeshes.delete(arrow);
      }
    }
    for (const arrow of arrows) {
      let group = arrowMeshes.get(arrow);
      if (!group) {
        group = new THREE.Group();
        const shaft = new THREE.Mesh(arrowShaftGeometry, arrowShaftMaterial);
        const tip = new THREE.Mesh(arrowTipGeometry, arrowTipMaterial);
        tip.rotation.x = Math.PI / 2;
        tip.position.z = 0.44;
        const fletching = new THREE.Mesh(arrowFletchingGeometry, arrowFletchingMaterial);
        fletching.position.z = -0.29;
        group.add(shaft, tip, fletching);
        scene.add(group);
        arrowMeshes.set(arrow, group);
      }
      const position = arrow.pickupPosition || arrow.position;
      group.position.set(-position[0], position[1], position[2]);
      group.quaternion.setFromUnitVectors(
        new THREE.Vector3(0, 0, 1),
        new THREE.Vector3(-arrow.direction[0], arrow.direction[1], arrow.direction[2]).normalize()
      );
    }
  }

  function updateDropMeshes() {
    const active = new Set(drops);
    for (const [drop, mesh] of dropMeshes) {
      if (!active.has(drop)) {
        scene.remove(mesh);
        mesh.material.dispose();
        dropMeshes.delete(drop);
      }
    }
    for (const drop of drops) {
      let mesh = dropMeshes.get(drop);
      if (!mesh) {
        let texture = dropTextures.get(drop.type);
        if (!texture) {
          const image = document.createElement("canvas");
          image.width = image.height = 128;
          const context = image.getContext("2d");
          context.font = "96px sans-serif";
          context.textAlign = "center";
          context.textBaseline = "middle";
          context.fillText(itemIcon(drop.type), 64, 68);
          texture = new THREE.CanvasTexture(image);
          texture.colorSpace = THREE.SRGBColorSpace;
          dropTextures.set(drop.type, texture);
        }
        mesh = new THREE.Mesh(dropGeometry, new THREE.MeshLambertMaterial({
          map: texture, transparent: true, side: THREE.DoubleSide
        }));
        mesh.scale.set(0.65, 0.65, 1);
        scene.add(mesh);
        dropMeshes.set(drop, mesh);
      }
      const position = drop.pickupPosition ||
        [drop.position[0], drop.fallY ?? drop.position[1], drop.position[2]];
      mesh.position.set(-position[0], position[1], position[2]);
      mesh.quaternion.copy(view.quaternion);
    }
  }

  function updateLighting() {
    const cycle = 30 * 60 * 1000;
    const phase = (Date.now() % cycle) / cycle;
    const angle = phase * Math.PI * 2 - Math.PI / 2;
    const daylight = Math.max(0, Math.sin(angle));
    const moonAmount = Math.max(0, -Math.sin(angle));
    const twilight = Math.max(0, Math.min(1, (Math.sin(angle) + 0.15) / 0.3));
    ambient.intensity = 0.4 + daylight * 0.5;
    fill.intensity = 0.4 + daylight * 0.25;
    sun.intensity = twilight * (0.35 + daylight * 1.75);
    sun.color.setHSL(0.09 + daylight * 0.04, 0.65 - daylight * 0.35, 0.68 + daylight * 0.25);
    sun.target.position.set(-camera.pos[0], camera.pos[1], camera.pos[2]);
    sun.position.set(-camera.pos[0] - Math.cos(angle) * 40,
      camera.pos[1] + Math.max(0.05, Math.sin(angle)) * 40,
      camera.pos[2] + 20);
    moonlight.intensity = moonAmount * 0.5;
    moonlight.target.position.copy(sun.target.position);
    moonlight.position.set(-camera.pos[0] + Math.cos(angle) * 40,
      camera.pos[1] + moonAmount * 40, camera.pos[2] - 20);
    skyDirection.set(-Math.cos(angle), Math.sin(angle), 0.5).normalize().multiplyScalar(100);
    sunDisc.position.copy(view.position).add(skyDirection);
    moonDisc.position.copy(view.position).sub(skyDirection);
    skyDome.position.copy(view.position);
    stars.position.copy(view.position);
    stars.visible = Math.sin(angle) < 0;
    stars.material.uniforms.opacity.value = Math.min(1, moonAmount * 3);
    clouds.position.copy(view.position);
    clouds.material.color.copy(nightCloudColor).lerp(dayCloudColor, twilight * (0.35 + daylight * 0.65));
    skyDome.material.uniforms.sunDirection.value.copy(skyDirection).normalize();
    skyDome.material.uniforms.daylight.value = twilight * (0.35 + daylight * 0.65);
    skyDome.material.uniforms.twilight.value =
      Math.pow(Math.max(0, 1 - Math.abs(Math.sin(angle)) / 0.32), 1.5);
    sunDisc.material.color.copy(sunDayColor).lerp(
      sunHorizonColor, skyDome.material.uniforms.twilight.value);
    sunDisc.visible = Math.sin(angle) >= 0;
    moonDisc.visible = Math.sin(angle) < 0;
    sunDisc.lookAt(view.position);
    moonDisc.lookAt(view.position);
    const sky = new THREE.Color(0x263957).lerp(new THREE.Color(0xadd5f2), twilight * (0.35 + daylight * 0.65));
    scene.background = sky;
    const minutes = Math.floor(phase * 24 * 60);
    timeOfDayElement.textContent = `${String(Math.floor(minutes / 60)).padStart(2, "0")}:` +
      `${String(minutes % 60).padStart(2, "0")}` + (Math.sin(angle) < 0 ? " · Night" : " · Day");
    const activeTorches = new Set();
    for (const chunk of chunks.values()) {
      for (const position of chunk.torches) {
        const key = position.join(",");
        activeTorches.add(key);
        if (!torchLights.has(key)) {
          const light = new THREE.PointLight(0xffa044, 18, 10, 2);
          light.position.set(-position[0], position[1], position[2]);
          scene.add(light);
          torchLights.set(key, light);
        }
      }
    }
    for (const [key, light] of torchLights) {
      if (!activeTorches.has(key)) {
        scene.remove(light);
        light.dispose();
        torchLights.delete(key);
      }
    }
  }

  function render() {
    const cameraY = Math.floor(camera.pos[1] / CHUNK_SIZE) * CHUNK_SIZE;
    if (cameraY !== band) {
      band = cameraY;
      invalidateAll();
    }
    const minX = chunkAt(camera.pos[0] - RENDER_RADIUS);
    const maxX = chunkAt(camera.pos[0] + RENDER_RADIUS);
    const minZ = chunkAt(camera.pos[2] - RENDER_RADIUS);
    const maxZ = chunkAt(camera.pos[2] + RENDER_RADIUS);
    for (const key of chunks.keys()) {
      const [x, z] = key.split(",").map(Number);
      if (x < minX || x > maxX || z < minZ || z > maxZ) removeChunk(key);
    }
    const pending = [];
    for (let x = minX; x <= maxX; x++) {
      for (let z = minZ; z <= maxZ; z++) {
        const key = keyForChunk(x, z);
        if (!chunks.has(key) || dirty.has(key)) pending.push({ x, z, key,
          distance: Math.hypot((x + 0.5) * CHUNK_SIZE - camera.pos[0], (z + 0.5) * CHUNK_SIZE - camera.pos[2]) });
      }
    }
    pending.sort((a, b) => a.distance - b.distance);
    for (const chunk of pending.slice(0, 3)) {
      removeChunk(chunk.key);
      buildChunk(chunk.x, chunk.z, cameraY);
      dirty.delete(chunk.key);
    }
    // Dirty entries outside the render area need no storage: they will be
    // rebuilt from world state if the player later approaches them.
    for (const key of dirty) {
      const [x, z] = key.split(",").map(Number);
      if (x < minX || x > maxX || z < minZ || z > maxZ) dirty.delete(key);
    }
    view.position.set(-camera.pos[0], camera.pos[1] + eyeHeight(), camera.pos[2]);
    const [pitch, yaw] = camera.rot;
    view.lookAt(view.position.x - Math.sin(yaw) * Math.cos(pitch),
      view.position.y + Math.sin(pitch),
      view.position.z + Math.cos(yaw) * Math.cos(pitch));
    const selection = raycast();
    selectionOutline.visible = Boolean(selection);
    if (selection) {
      const [x, y, z] = selection.hit;
      selectionOutline.position.set(x + 0.5, y + 0.5, z + 0.5);
    }
    updateDoors(frameDeltaMs);
    updateChests(frameDeltaMs);
    updateAvatars(frameDeltaMs);
    updateArrowMeshes();
    updateDropMeshes();
    updateLighting();
    renderer.render(scene, view);
  }

  function resize(width, height, ratio) {
    renderer.setPixelRatio(ratio);
    renderer.setSize(width, height, false);
    const focalLength = Math.max(1, Math.min(width, height) * 0.55);
    view.fov = 2 * Math.atan(height / (2 * focalLength)) * 180 / Math.PI;
    view.aspect = width / height;
    view.updateProjectionMatrix();
  }

  return { render, resize, invalidate, invalidateAll, scene, view, chunks, renderer, arrowMeshes, dropMeshes };
}
