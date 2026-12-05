// test_parts.js — calibration sheet for the anime cel painter (?scenes=test_parts.js): t 0 = day sky + heroes,
// t 1 = sunset sky + heroes + logo, t 2 = speed lines + sparkles + impact silhouettes. Not part of the video.
'use strict';
const CUES = []; window.CUES = CUES;
let CL = {};
const DAY = { shade: '#9DB7E2', mid: '#DCE8F8', lit: '#FFFFFF', rim: '#FFFFFF', dark: '#7C96CA', light: [0.45, -0.7, 0.55] };
const DUSK = { shade: '#7B62A8', mid: '#E088A6', lit: '#FFC696', rim: '#FFF0C6', dark: '#4C3E80', light: [0.85, -0.35, 0.4] };
function SETUP() {
  CL.d1 = CEL.cloudSprite({ seed: 1, w: 900, h: 420, n: 8, top: 4 }, DAY);
  CL.d2 = CEL.cloudSprite({ seed: 2, w: 700, h: 360, n: 7, top: 3 }, DAY);
  CL.s1 = CEL.cloudSprite({ seed: 1, w: 900, h: 420, n: 8, top: 4 }, DUSK);
  CL.s2 = CEL.cloudSprite({ seed: 2, w: 700, h: 360, n: 7, top: 3 }, DUSK);
}
function renderAt(t) {
  const W = CW, H = CH;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  if (t < 1) {
    CEL.sky(ctx, W, H, [[0, '#1E6EE6'], [0.45, '#57A2FF'], [0.8, '#A8DAFF'], [1, '#E2F6FF']]);
    CEL.drawCloud(ctx, CL.d1, 470, 760, 1); CEL.drawCloud(ctx, CL.d2, 1500, 700, 1);
    CEL.flare(ctx, W, H, 1780, 90, 1, { core: '#FFFFFF', halo: '#CDEBFF', ray: '#E8F6FF', ghosts: ['#9FE0FF', '#FFD9F0', '#B8FFE6', '#FFF0B0', '#C9C4FF'], seed: 3 });
  } else if (t < 2) {
    CEL.sky(ctx, W, H, [[0, '#2A3786'], [0.34, '#7A58B2'], [0.6, '#E86F98'], [0.82, '#FFA766'], [1, '#FFD98C']]);
    CEL.drawCloud(ctx, CL.s1, 470, 760, 1); CEL.drawCloud(ctx, CL.s2, 1500, 700, 1);
    CEL.flare(ctx, W, H, 1700, 300, 1, { core: '#FFF6E0', halo: '#FFB070', ray: '#FFE2B0', ghosts: ['#FF9FB8', '#FFD27A', '#C7A6FF', '#FF8A5C'], seed: 4 });
  } else {
    ctx.fillStyle = '#FFE9A8'; ctx.fillRect(0, 0, W, H);
    CEL.speedLines(ctx, W, H, 960, 540, { n: 90, r0: 330, wMin: 3, wMax: 26, color: '#FFFFFF', alpha: 0.8, seed: 1, d: Math.floor(t * 12) });
  }
  const poses = [
    { x: 330, y: 960, s: 1.45, eyes: 'open', mouth: 'open', open: 0.7, armR: { sh: -1.15, el: -0.55 }, spatAng: 0.15, shine: 1 },
    { x: 960, y: 960, s: 1.45, eyes: 'happy', mouth: 'open', open: 0.4, sweat: 1, sweatSlide: 0.5, brow: 0.6, armR: { sh: -1.0, el: -0.9 }, spatAng: -0.2 },
    { x: 1590, y: 960, s: 1.45, eyes: 'open', mouth: 'o', glint: 1, surprise: 1, look: [0, -0.5], brow: 1 },
  ];
  for (const p of poses) HERO_A.draw(ctx, p);
  if (t >= 1 && t < 2) {
    CEL.logo(ctx, 'Аниме', 1300, 300, { font: 'Black', size: 286, cap: 0.7, align: 'center', skew: -0.14, rot: -0.04,
      fill: [[0, '#FFF9C9'], [0.5, '#FFE27A'], [0.5, '#FFB13D'], [1, '#FF5E7E']], inner: { w: 22, color: '#FFFFFF' }, outer: { w: 46, color: '#3A1F5C' },
      shadow: { dx: 12, dy: 14, color: 'rgba(58,31,92,0.6)' } });
  } else if (t < 1) {
    CEL.logo(ctx, 'Мультик', 960, 250, { font: 'Black', size: 229, cap: 0.7, align: 'center', skew: -0.14, rot: -0.03,
      fill: [[0, '#FFFFFF'], [0.52, '#FFFFFF'], [0.52, '#BDEBFF'], [1, '#6CC6FF']], inner: { w: 18, color: '#1F63E0' }, outer: { w: 40, color: '#14204A' },
      shadow: { dx: 10, dy: 12, color: 'rgba(20,32,74,0.45)' } });
  }
  if (t >= 2) {
    for (let i = 0; i < 6; i++) CEL.kira(ctx, 200 + i * 300, 120, 30 + i * 8, { glow: '#FFF3A0', rot: i * 0.2, cross: i % 2 === 0 });
  }
  CEL.diffusion(ctx, W, H, { amount: 0.55, thr: 0.72, blur: 3 });
}
