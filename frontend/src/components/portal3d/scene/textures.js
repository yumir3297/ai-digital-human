import * as THREE from "three";

function createCanvas(width, height) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

function makeSeededRandom(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

function makeTexture(canvas, { repeatX = 1, repeatY = 1, srgb = true, clamp = false } = {}) {
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  tex.wrapS = clamp ? THREE.ClampToEdgeWrapping : THREE.RepeatWrapping;
  tex.wrapT = clamp ? THREE.ClampToEdgeWrapping : THREE.RepeatWrapping;
  tex.repeat.set(repeatX, repeatY);
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Generates cohesive, zero-dependency procedural PBR textures tailored
 * to the Dawn Blue-Green Shan-Shui Lingshan diorama palette.
 */
export function createPortalTextures() {
  const owned = [];
  const register = (tex) => {
    owned.push(tex);
    return tex;
  };

  // 1. Warm carved granite / stone plaza paving
  const stoneCanvas = createCanvas(256, 256);
  const stoneCtx = stoneCanvas.getContext("2d");
  stoneCtx.fillStyle = "#e4dbc9";
  stoneCtx.fillRect(0, 0, 256, 256);
  const randStone = makeSeededRandom(104729);
  for (let row = 0; row < 8; row++) {
    const y = row * 32;
    const offset = (row % 2) * 32;
    for (let col = -1; col < 5; col++) {
      const x = col * 64 + offset;
      const shade = Math.floor((randStone() - 0.5) * 14);
      stoneCtx.fillStyle = `rgb(${227 + shade}, ${218 + shade}, ${200 + shade})`;
      stoneCtx.fillRect(x + 1, y + 1, 62, 30);
    }
  }
  for (let i = 0; i < 1600; i++) {
    const x = randStone() * 256;
    const y = randStone() * 256;
    const alpha = 0.035 + randStone() * 0.06;
    stoneCtx.fillStyle = randStone() > 0.5
      ? `rgba(255,250,240,${alpha})`
      : `rgba(92,86,74,${alpha})`;
    stoneCtx.fillRect(x, y, 2, 2);
  }
  const stoneColor = register(makeTexture(stoneCanvas, { repeatX: 4, repeatY: 4, srgb: true }));

  // 2. Warm Brahma Palace travertine sandstone
  const sandstoneCanvas = createCanvas(256, 256);
  const sandCtx = sandstoneCanvas.getContext("2d");
  sandCtx.fillStyle = "#ebd9bc";
  sandCtx.fillRect(0, 0, 256, 256);
  const randSand = makeSeededRandom(21941);
  for (let y = 0; y < 256; y += 16) {
    const tone = Math.floor((randSand() - 0.5) * 10);
    sandCtx.fillStyle = `rgb(${235 + tone}, ${216 + tone}, ${186 + tone})`;
    sandCtx.fillRect(0, y, 256, 15);
    sandCtx.fillStyle = "rgba(130, 108, 80, 0.13)";
    sandCtx.fillRect(0, y + 15, 256, 1);
  }
  for (let i = 0; i < 1200; i++) {
    const x = randSand() * 256;
    const y = randSand() * 256;
    sandCtx.fillStyle = randSand() > 0.45 ? "rgba(255,248,232,0.08)" : "rgba(122,98,70,0.08)";
    sandCtx.fillRect(x, y, 3, 2);
  }
  const sandstoneColor = register(makeTexture(sandstoneCanvas, { repeatX: 3, repeatY: 2, srgb: true }));

  // 3. Luminous oxidized antique bronze patina for Lingshan Grand Buddha & Nine Dragons
  const bronzeCanvas = createCanvas(256, 256);
  const brCtx = bronzeCanvas.getContext("2d");
  const brGrad = brCtx.createLinearGradient(0, 0, 0, 256);
  brGrad.addColorStop(0, "#b89562");
  brGrad.addColorStop(0.5, "#9c7c4e");
  brGrad.addColorStop(1, "#79603e");
  brCtx.fillStyle = brGrad;
  brCtx.fillRect(0, 0, 256, 256);
  const randBronze = makeSeededRandom(55021);
  for (let i = 0; i < 1500; i++) {
    const x = randBronze() * 256;
    const y = randBronze() * 256;
    const r = 1 + randBronze() * 4;
    brCtx.fillStyle = randBronze() > 0.74
      ? "rgba(88, 134, 114, 0.085)" // subtle verdigris patina
      : "rgba(235, 198, 128, 0.095)"; // sunlit bronze sheen
    brCtx.beginPath();
    brCtx.arc(x, y, r, 0, Math.PI * 2);
    brCtx.fill();
  }
  const bronzeColor = register(makeTexture(bronzeCanvas, { repeatX: 2, repeatY: 2, srgb: true }));

  // 4. Jiangnan slate-blue glazed roof tiles (refined daylight visibility, never pure black!)
  const tileCanvas = createCanvas(256, 256);
  const tileCtx = tileCanvas.getContext("2d");
  tileCtx.fillStyle = "#526872";
  tileCtx.fillRect(0, 0, 256, 256);
  for (let x = 0; x < 256; x += 16) {
    const ribGrad = tileCtx.createLinearGradient(x, 0, x + 16, 0);
    ribGrad.addColorStop(0, "#3a4c54");
    ribGrad.addColorStop(0.45, "#6c848e");
    ribGrad.addColorStop(0.82, "#4b6069");
    ribGrad.addColorStop(1, "#33444b");
    tileCtx.fillStyle = ribGrad;
    tileCtx.fillRect(x, 0, 16, 256);
  }
  for (let y = 0; y < 256; y += 22) {
    tileCtx.fillStyle = "rgba(220, 232, 236, 0.14)";
    tileCtx.fillRect(0, y, 256, 2);
    tileCtx.fillStyle = "rgba(28, 38, 44, 0.24)";
    tileCtx.fillRect(0, y + 2, 256, 2);
  }
  const roofTileColor = register(makeTexture(tileCanvas, { repeatX: 4, repeatY: 2, srgb: true }));

  // 5. Tibetan Mandala wall texture with crisp crimson-gold frieze & trapezoidal windows
  const tibetanCanvas = createCanvas(256, 128);
  const tibCtx = tibetanCanvas.getContext("2d");
  tibCtx.fillStyle = "#f4eee2";
  tibCtx.fillRect(0, 0, 256, 128);
  const randTib = makeSeededRandom(8871);
  for (let i = 0; i < 600; i++) {
    tibCtx.fillStyle = randTib() > 0.5 ? "rgba(255,255,255,0.1)" : "rgba(140,128,110,0.05)";
    tibCtx.fillRect(randTib() * 256, randTib() * 128, 4, 3);
  }
  tibCtx.fillStyle = "#9d322c";
  tibCtx.fillRect(0, 0, 256, 17);
  tibCtx.fillStyle = "#e3b558";
  tibCtx.fillRect(0, 15, 256, 4);
  for (let x = 18; x < 256; x += 32) {
    tibCtx.fillStyle = "#2b2523";
    tibCtx.fillRect(x, 42, 12, 22);
    tibCtx.fillStyle = "#9d322c";
    tibCtx.fillRect(x - 2, 37, 16, 6);
    tibCtx.fillStyle = "#e3b558";
    tibCtx.fillRect(x - 1, 35, 14, 2);
  }
  const tibetanWallColor = register(makeTexture(tibetanCanvas, { repeatX: 3, repeatY: 1, srgb: true }));

  // 6. Mineral Shan-Shui terrain brush-grain texture (adds delicate painterly tactile depth!)
  const terrainCanvas = createCanvas(512, 512);
  const tCtx = terrainCanvas.getContext("2d");
  tCtx.fillStyle = "#e7eae4";
  tCtx.fillRect(0, 0, 512, 512);
  const randTer = makeSeededRandom(90123);
  // Soft painterly moss / mineral strokes (Cunfa 皴法 inspired micro-texture)
  for (let i = 0; i < 3600; i++) {
    const x = randTer() * 512;
    const y = randTer() * 512;
    const w = 4 + randTer() * 14;
    const h = 2 + randTer() * 6;
    const light = randTer() > 0.52;
    tCtx.fillStyle = light
      ? `rgba(255, 252, 240, ${0.035 + randTer() * 0.05})`
      : `rgba(38, 66, 62, ${0.04 + randTer() * 0.06})`;
    tCtx.beginPath();
    tCtx.ellipse(x, y, w * 0.5, h * 0.5, (randTer() - 0.5) * 0.6, 0, Math.PI * 2);
    tCtx.fill();
  }
  const terrainDetailMap = register(makeTexture(terrainCanvas, { repeatX: 10, repeatY: 10, srgb: true }));

  // 7. Soft drifting mountain mist puff sprite
  const mistCanvas = createCanvas(256, 128);
  const mistCtx = mistCanvas.getContext("2d");
  mistCtx.clearRect(0, 0, 256, 128);
  const puffs = [
    [128, 66, 98, 42, 0.36],
    [82, 70, 68, 34, 0.28],
    [176, 68, 70, 34, 0.28],
    [118, 52, 62, 30, 0.22],
    [150, 56, 56, 28, 0.2],
  ];
  for (const [cx, cy, rx, ry, alpha] of puffs) {
    mistCtx.save();
    mistCtx.translate(cx, cy);
    mistCtx.scale(1, ry / rx);
    const g = mistCtx.createRadialGradient(0, 0, rx * 0.08, 0, 0, rx);
    g.addColorStop(0, `rgba(252, 247, 236, ${alpha})`);
    g.addColorStop(0.55, `rgba(232, 240, 236, ${alpha * 0.42})`);
    g.addColorStop(1, "rgba(232, 240, 236, 0)");
    mistCtx.fillStyle = g;
    mistCtx.beginPath();
    mistCtx.arc(0, 0, rx, 0, Math.PI * 2);
    mistCtx.fill();
    mistCtx.restore();
  }
  const mistSprite = register(makeTexture(mistCanvas, { srgb: true, clamp: true }));

  // 8. Soft contact shadow blob
  const shadowCanvas = createCanvas(128, 128);
  const shCtx = shadowCanvas.getContext("2d");
  const shGrad = shCtx.createRadialGradient(64, 64, 6, 64, 64, 62);
  shGrad.addColorStop(0, "rgba(24, 42, 42, 0.42)");
  shGrad.addColorStop(0.55, "rgba(24, 42, 42, 0.16)");
  shGrad.addColorStop(1, "rgba(24, 42, 42, 0)");
  shCtx.fillStyle = shGrad;
  shCtx.fillRect(0, 0, 128, 128);
  const contactShadow = register(makeTexture(shadowCanvas, { srgb: true, clamp: true }));

  return {
    stoneColor,
    sandstoneColor,
    bronzeColor,
    roofTileColor,
    tibetanWallColor,
    terrainDetailMap,
    mistSprite,
    contactShadow,
    dispose() {
      for (const tex of owned) tex.dispose();
      owned.length = 0;
    },
  };
}
