export function paintCourtyardVista(
  canvas = document.createElement("canvas"),
  ctx = canvas.getContext("2d"),
) {
  if (!ctx) throw new Error("无法创建庭院远景 2D Canvas 上下文");
  canvas.width = 1536;
  canvas.height = 768;
  const W = canvas.width;
  const H = canvas.height;

  const path = (draw, fill, stroke, lineWidth = 1) => {
    ctx.beginPath();
    draw(ctx);
    if (fill) {
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = lineWidth;
      ctx.stroke();
    }
  };

  const gradient = (x0, y0, x1, y1, stops) => {
    const result = ctx.createLinearGradient(x0, y0, x1, y1);
    for (const [offset, color] of stops) result.addColorStop(offset, color);
    return result;
  };

  // A quiet, warm-grey sky: the sunrise is an atmospheric wash, not a disc.
  ctx.fillStyle = gradient(0, 0, 0, 520, [
    [0, "#c7c4b8"],
    [0.35, "#d5d0c0"],
    [0.72, "#d7d4c7"],
    [1, "#b8c5bd"],
  ]);
  ctx.fillRect(0, 0, W, H);

  const dawn = ctx.createRadialGradient(330, 205, 18, 330, 205, 620);
  dawn.addColorStop(0, "rgba(244, 216, 170, 0.46)");
  dawn.addColorStop(0.28, "rgba(235, 211, 176, 0.25)");
  dawn.addColorStop(1, "rgba(225, 214, 190, 0)");
  ctx.fillStyle = dawn;
  ctx.fillRect(0, 0, W, 590);

  const skyMist = ctx.createLinearGradient(0, 245, 0, 560);
  skyMist.addColorStop(0, "rgba(230, 226, 210, 0)");
  skyMist.addColorStop(0.65, "rgba(227, 225, 207, 0.34)");
  skyMist.addColorStop(1, "rgba(194, 211, 198, 0.48)");
  ctx.fillStyle = skyMist;
  ctx.fillRect(0, 220, W, 370);

  // Hand-shaped distant ridges. Their broad, low-contrast contours preserve
  // an uncluttered pocket of sky behind a foreground subject's face.
  path(
    (p) => {
      p.moveTo(0, 425);
      p.bezierCurveTo(72, 388, 121, 372, 188, 389);
      p.bezierCurveTo(246, 400, 279, 352, 342, 346);
      p.bezierCurveTo(407, 337, 442, 389, 506, 379);
      p.bezierCurveTo(564, 370, 604, 339, 650, 337);
      p.bezierCurveTo(679, 336, 691, 306, 723, 303);
      p.bezierCurveTo(751, 301, 761, 345, 794, 350);
      p.bezierCurveTo(829, 356, 846, 378, 882, 374);
      p.bezierCurveTo(940, 367, 982, 325, 1047, 341);
      p.bezierCurveTo(1110, 357, 1143, 392, 1210, 373);
      p.bezierCurveTo(1281, 352, 1323, 319, 1387, 338);
      p.bezierCurveTo(1450, 357, 1491, 384, 1536, 365);
      p.lineTo(1536, 570);
      p.lineTo(0, 570);
      p.closePath();
    },
    gradient(0, 336, 0, 556, [
      [0, "rgba(157, 174, 160, 0.40)"],
      [0.42, "rgba(143, 166, 152, 0.50)"],
      [1, "rgba(132, 157, 144, 0.62)"],
    ]),
  );

  path(
    (p) => {
      p.moveTo(0, 455);
      p.bezierCurveTo(95, 427, 135, 409, 211, 424);
      p.bezierCurveTo(279, 438, 313, 390, 385, 391);
      p.bezierCurveTo(461, 393, 489, 433, 555, 425);
      p.bezierCurveTo(604, 419, 625, 388, 667, 399);
      p.bezierCurveTo(696, 406, 714, 431, 745, 425);
      p.bezierCurveTo(773, 420, 786, 389, 818, 390);
      p.bezierCurveTo(849, 392, 868, 431, 909, 425);
      p.bezierCurveTo(962, 417, 1024, 385, 1097, 402);
      p.bezierCurveTo(1166, 420, 1207, 448, 1280, 426);
      p.bezierCurveTo(1363, 401, 1391, 374, 1460, 395);
      p.bezierCurveTo(1492, 405, 1515, 419, 1536, 415);
      p.lineTo(1536, 590);
      p.lineTo(0, 590);
      p.closePath();
    },
    gradient(0, 392, 0, 580, [
      [0, "rgba(130, 157, 143, 0.40)"],
      [0.52, "rgba(116, 146, 132, 0.58)"],
      [1, "rgba(108, 139, 124, 0.72)"],
    ]),
  );

  // Soft breaks in the distant slopes, painted as broad atmospheric veils.
  const ridgeVeil = ctx.createLinearGradient(0, 360, 0, 515);
  ridgeVeil.addColorStop(0, "rgba(225, 227, 209, 0.27)");
  ridgeVeil.addColorStop(0.55, "rgba(209, 220, 202, 0.10)");
  ridgeVeil.addColorStop(1, "rgba(177, 200, 185, 0)");
  path(
    (p) => {
      p.moveTo(0, 437);
      p.bezierCurveTo(170, 390, 247, 444, 382, 417);
      p.bezierCurveTo(552, 383, 667, 416, 803, 399);
      p.bezierCurveTo(944, 382, 1034, 444, 1186, 412);
      p.bezierCurveTo(1320, 385, 1418, 411, 1536, 385);
      p.lineTo(1536, 505);
      p.bezierCurveTo(1310, 472, 1203, 501, 1033, 475);
      p.bezierCurveTo(842, 448, 714, 485, 541, 460);
      p.bezierCurveTo(336, 431, 194, 490, 0, 473);
      p.closePath();
    },
    ridgeVeil,
  );

  // A middle-distance range, broken into shoulder-like landforms rather than
  // a repeated sawtooth silhouette.
  path(
    (p) => {
      p.moveTo(0, 482);
      p.bezierCurveTo(75, 468, 115, 435, 181, 444);
      p.bezierCurveTo(238, 452, 259, 484, 311, 474);
      p.bezierCurveTo(374, 463, 409, 421, 469, 432);
      p.bezierCurveTo(524, 443, 546, 478, 601, 476);
      p.bezierCurveTo(644, 475, 657, 449, 694, 453);
      p.bezierCurveTo(720, 456, 734, 488, 763, 482);
      p.bezierCurveTo(792, 476, 803, 447, 839, 450);
      p.bezierCurveTo(872, 453, 891, 489, 928, 483);
      p.bezierCurveTo(982, 474, 1026, 439, 1084, 447);
      p.bezierCurveTo(1147, 456, 1170, 490, 1231, 483);
      p.bezierCurveTo(1301, 475, 1341, 435, 1400, 442);
      p.bezierCurveTo(1457, 449, 1497, 477, 1536, 465);
      p.lineTo(1536, 616);
      p.lineTo(0, 616);
      p.closePath();
    },
    gradient(0, 430, 0, 620, [
      [0, "rgba(104, 135, 120, 0.66)"],
      [0.48, "rgba(91, 125, 108, 0.78)"],
      [1, "rgba(83, 117, 101, 0.88)"],
    ]),
  );

  // Distant tree masses and low wooded shoulders, softened into the mist.
  path(
    (p) => {
      p.moveTo(0, 509);
      p.bezierCurveTo(66, 489, 106, 487, 155, 496);
      p.bezierCurveTo(206, 506, 230, 481, 276, 487);
      p.bezierCurveTo(318, 493, 341, 513, 385, 506);
      p.bezierCurveTo(435, 499, 454, 479, 496, 484);
      p.lineTo(496, 594);
      p.lineTo(0, 603);
      p.closePath();
    },
    "rgba(65, 103, 83, 0.60)",
  );
  path(
    (p) => {
      p.moveTo(1032, 500);
      p.bezierCurveTo(1083, 485, 1128, 495, 1170, 502);
      p.bezierCurveTo(1223, 512, 1242, 481, 1292, 486);
      p.bezierCurveTo(1340, 491, 1361, 511, 1409, 500);
      p.bezierCurveTo(1454, 490, 1491, 487, 1536, 503);
      p.lineTo(1536, 599);
      p.lineTo(1032, 593);
      p.closePath();
    },
    "rgba(64, 101, 82, 0.58)",
  );

  // Near shore: dark, uneven banks frame the water without closing the view.
  path(
    (p) => {
      p.moveTo(0, 525);
      p.bezierCurveTo(79, 519, 124, 533, 181, 525);
      p.bezierCurveTo(232, 518, 273, 493, 325, 498);
      p.bezierCurveTo(374, 503, 408, 531, 463, 529);
      p.bezierCurveTo(510, 527, 535, 512, 577, 516);
      p.lineTo(631, 563);
      p.bezierCurveTo(547, 581, 462, 575, 388, 586);
      p.bezierCurveTo(278, 602, 167, 579, 0, 600);
      p.closePath();
    },
    gradient(0, 497, 0, 594, [
      [0, "#405f4d"],
      [0.48, "#355644"],
      [1, "#304d40"],
    ]),
  );
  path(
    (p) => {
      p.moveTo(1536, 516);
      p.bezierCurveTo(1480, 505, 1447, 523, 1400, 519);
      p.bezierCurveTo(1350, 515, 1321, 491, 1277, 499);
      p.bezierCurveTo(1236, 506, 1211, 532, 1164, 530);
      p.lineTo(1111, 565);
      p.bezierCurveTo(1200, 582, 1284, 574, 1365, 588);
      p.bezierCurveTo(1430, 599, 1490, 585, 1536, 594);
      p.closePath();
    },
    gradient(1536, 499, 1536, 594, [
      [0, "#42624f"],
      [0.5, "#365745"],
      [1, "#304e40"],
    ]),
  );

  // A few hand-placed pine silhouettes at the edges; deliberately subdued.
  const pine = (x, y, scale, color, lean = 0) => {
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(lean);
    ctx.scale(scale, scale);
    path(
      (p) => {
        p.moveTo(0, 0);
        p.lineTo(2, -126);
        p.lineTo(6, -2);
        p.closePath();
      },
      color,
    );
    const tiers = [
      [-105, 34, 24],
      [-82, 43, 30],
      [-57, 52, 36],
      [-32, 63, 43],
    ];
    for (const [cy, half, depth] of tiers) {
      path(
        (p) => {
          p.moveTo(3, cy - depth);
          p.bezierCurveTo(-half * 0.28, cy - depth * 0.28, -half * 0.75, cy - 3, -half, cy + 6);
          p.bezierCurveTo(-half * 0.56, cy + 4, -half * 0.32, cy + 12, 3, cy + 10);
          p.bezierCurveTo(half * 0.32, cy + 12, half * 0.62, cy + 4, half, cy + 7);
          p.bezierCurveTo(half * 0.73, cy - 4, half * 0.3, cy - depth * 0.32, 3, cy - depth);
          p.closePath();
        },
        color,
      );
    }
    ctx.restore();
  };

  pine(67, 543, 1.05, "rgba(44, 75, 58, 0.67)", -0.035);
  pine(125, 536, 0.76, "rgba(54, 83, 63, 0.56)", 0.025);
  pine(1471, 542, 0.94, "rgba(45, 75, 58, 0.64)", 0.04);
  pine(1416, 536, 0.69, "rgba(56, 84, 64, 0.52)", -0.025);
  pine(535, 521, 0.55, "rgba(69, 99, 82, 0.34)", -0.04);
  pine(610, 516, 0.38, "rgba(79, 107, 89, 0.29)", 0.025);
  pine(935, 521, 0.48, "rgba(69, 99, 82, 0.31)", 0.035);
  pine(1002, 526, 0.36, "rgba(79, 107, 89, 0.27)", -0.02);

  // Loose, overlapping tree canopies continue off the frame edges.
  path(
    (p) => {
      p.moveTo(0, 518);
      p.bezierCurveTo(28, 502, 32, 476, 59, 481);
      p.bezierCurveTo(63, 451, 94, 454, 100, 480);
      p.bezierCurveTo(120, 470, 139, 480, 142, 510);
      p.bezierCurveTo(166, 496, 190, 505, 197, 531);
      p.lineTo(0, 557);
      p.closePath();
    },
    "rgba(55, 85, 62, 0.40)",
  );
  path(
    (p) => {
      p.moveTo(1536, 517);
      p.bezierCurveTo(1511, 499, 1498, 478, 1473, 485);
      p.bezierCurveTo(1461, 455, 1433, 463, 1425, 487);
      p.bezierCurveTo(1399, 474, 1382, 489, 1380, 514);
      p.bezierCurveTo(1357, 502, 1337, 512, 1332, 535);
      p.lineTo(1536, 557);
      p.closePath();
    },
    "rgba(55, 85, 62, 0.37)",
  );

  // Seeded, clustered rock-and-scree marks on selected slopes. Sparse groups
  // follow the landforms instead of sprinkling uniform noise over the scene.
  let seed = 0x5eeda71;
  const random = () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  const rockGroups = [
    { x: 766, y: 465, count: 25, rx: 155, ry: 28, color: "rgba(205, 207, 183, 0.13)" },
    { x: 220, y: 460, count: 21, rx: 110, ry: 23, color: "rgba(196, 198, 169, 0.20)" },
    { x: 540, y: 457, count: 16, rx: 78, ry: 20, color: "rgba(190, 197, 165, 0.19)" },
    { x: 904, y: 461, count: 18, rx: 92, ry: 21, color: "rgba(186, 194, 163, 0.17)" },
    { x: 1273, y: 459, count: 19, rx: 100, ry: 23, color: "rgba(191, 198, 166, 0.18)" },
    { x: 347, y: 535, count: 13, rx: 93, ry: 14, color: "rgba(166, 173, 132, 0.24)" },
    { x: 1195, y: 535, count: 12, rx: 84, ry: 13, color: "rgba(164, 173, 132, 0.22)" },
  ];
  for (const group of rockGroups) {
    for (let i = 0; i < group.count; i++) {
      const x = group.x + (random() * 2 - 1) * group.rx;
      const y = group.y + (random() * 2 - 1) * group.ry;
      const len = 5 + random() * 17;
      const tilt = (random() - 0.5) * 0.28;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.quadraticCurveTo(x + len * 0.45, y - 2 - random() * 3, x + len, y + tilt * len);
      ctx.strokeStyle = group.color;
      ctx.lineWidth = 0.8 + random() * 2;
      ctx.lineCap = "round";
      ctx.stroke();
    }
  }

  const mountainMist = ctx.createLinearGradient(0, 438, 0, 558);
  mountainMist.addColorStop(0, "rgba(225, 228, 213, 0.02)");
  mountainMist.addColorStop(0.52, "rgba(221, 226, 211, 0.18)");
  mountainMist.addColorStop(1, "rgba(213, 222, 207, 0.12)");
  ctx.fillStyle = mountainMist;
  ctx.fillRect(0, 438, W, 120);

  // Water begins just below the middle distance, leaving roughly the lower
  // quarter as open water. The shoreline is irregular and lightly reflected.
  ctx.fillStyle = gradient(0, 552, 0, H, [
    [0, "#9aafa0"],
    [0.14, "#b4c3b4"],
    [0.52, "#c4cbbd"],
    [1, "#b7c1b4"],
  ]);
  ctx.fillRect(0, 552, W, H - 552);

  const reflection = ctx.createLinearGradient(175, 0, 750, 0);
  reflection.addColorStop(0, "rgba(239, 218, 179, 0)");
  reflection.addColorStop(0.42, "rgba(240, 218, 179, 0.16)");
  reflection.addColorStop(0.72, "rgba(239, 222, 189, 0.08)");
  reflection.addColorStop(1, "rgba(239, 218, 179, 0)");
  ctx.fillStyle = reflection;
  ctx.fillRect(0, 553, W, 215);

  // Reflected banks taper and break apart toward the viewer.
  path(
    (p) => {
      p.moveTo(0, 573);
      p.bezierCurveTo(102, 560, 189, 575, 270, 568);
      p.bezierCurveTo(353, 561, 425, 576, 511, 568);
      p.bezierCurveTo(434, 590, 362, 585, 278, 597);
      p.bezierCurveTo(183, 608, 100, 589, 0, 612);
      p.closePath();
    },
    "rgba(53, 83, 66, 0.24)",
  );
  path(
    (p) => {
      p.moveTo(1536, 570);
      p.bezierCurveTo(1469, 562, 1386, 579, 1316, 570);
      p.bezierCurveTo(1254, 562, 1197, 577, 1131, 568);
      p.bezierCurveTo(1203, 592, 1285, 584, 1352, 596);
      p.bezierCurveTo(1420, 607, 1471, 591, 1536, 608);
      p.closePath();
    },
    "rgba(53, 83, 66, 0.22)",
  );

  // Horizontal ripples: longer, quieter marks toward the horizon; broad,
  // separated strokes lower down, with no regular all-over pattern.
  const waveRows = [
    { y: 574, x: 170, span: 1190, n: 17, alpha: 0.17, width: [17, 66] },
    { y: 590, x: 75, span: 1390, n: 16, alpha: 0.20, width: [20, 92] },
    { y: 612, x: 0, span: 1536, n: 13, alpha: 0.20, width: [26, 118] },
    { y: 638, x: 30, span: 1476, n: 12, alpha: 0.18, width: [35, 136] },
    { y: 670, x: 0, span: 1536, n: 11, alpha: 0.16, width: [42, 154] },
    { y: 710, x: 45, span: 1446, n: 9, alpha: 0.13, width: [55, 174] },
    { y: 748, x: 0, span: 1536, n: 8, alpha: 0.12, width: [56, 190] },
  ];
  for (const row of waveRows) {
    for (let i = 0; i < row.n; i++) {
      const x = row.x + random() * row.span;
      const width = row.width[0] + random() * (row.width[1] - row.width[0]);
      const y = row.y + (random() - 0.5) * (row.y < 600 ? 5 : 10);
      const bend = (random() - 0.5) * 4;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.bezierCurveTo(
        x + width * 0.27,
        y - bend,
        x + width * 0.68,
        y + bend,
        x + width,
        y + (random() - 0.5) * 2,
      );
      ctx.strokeStyle = `rgba(246, 246, 225, ${row.alpha * (0.55 + random() * 0.7)})`;
      ctx.lineWidth = row.y < 600 ? 1 + random() * 1.2 : 1.2 + random() * 2.2;
      ctx.lineCap = "round";
      ctx.stroke();

      if (random() > 0.72) {
        ctx.beginPath();
        ctx.moveTo(x + width * 0.18, y + 3 + random() * 3);
        ctx.quadraticCurveTo(x + width * 0.55, y + 4, x + width * 0.82, y + 2);
        ctx.strokeStyle = `rgba(94, 126, 111, ${row.alpha * 0.55})`;
        ctx.lineWidth = 1 + random() * 1.4;
        ctx.stroke();
      }
    }
  }

  // A whisper of foreground mist keeps the water/land transition soft.
  const waterHaze = ctx.createLinearGradient(0, 520, 0, 616);
  waterHaze.addColorStop(0, "rgba(224, 225, 207, 0.04)");
  waterHaze.addColorStop(0.38, "rgba(224, 225, 207, 0.18)");
  waterHaze.addColorStop(0.72, "rgba(215, 224, 209, 0.16)");
  waterHaze.addColorStop(1, "rgba(215, 224, 209, 0)");
  ctx.fillStyle = waterHaze;
  ctx.fillRect(0, 520, W, 96);

  return canvas;
}
