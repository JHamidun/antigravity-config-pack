// techno_hud.js — the HUD layer, redrawn every frame from t. g = glow canvas (goes through the bloom: thin lines,
// brackets, rings, scan bars), x = text canvas (crisp, after the bloom: labels and counters). Screen px, 1920x1080.
// HUD time freezes at STILL: on the poster nothing ticks, rotates or counts any more.
import { T, TURN, STILL, DUR, TITLE, TERM, CODE, HERO_C, POSTER, X, Y } from './techno_layout.js';
import { wipeX } from './techno_eval.js';
const K = window.K, { clamp, lerp, inv, E } = K;
const W = 1920, H = 1080;
const mix = (c1, c2, k, a) => `rgba(${Math.round(lerp(c1[0], c2[0], k))},${Math.round(lerp(c1[1], c2[1], k))},${Math.round(lerp(c1[2], c2[2], k))},${a})`;
const CY = [92, 222, 255], WM = [255, 190, 110], WH = [255, 246, 228];
const fmt = n => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');

function brackets(g, x0, y0, x1, y1, arm, off, col, lw) {
  g.strokeStyle = col; g.lineWidth = lw; g.beginPath();
  const P = [[x0 - off, y0 - off, 1, 1], [x1 + off, y0 - off, -1, 1], [x1 + off, y1 + off, -1, -1], [x0 - off, y1 + off, 1, -1]];
  for (const [px, py, sx, sy] of P) { g.moveTo(px + sx * arm, py); g.lineTo(px, py); g.lineTo(px, py + sy * arm); }
  g.stroke();
}
// the wipe edge: a thin bright bar that fades out at both ends (a filled trail rectangle read as a grey box in v2)
function scanBar(g, xx, y0, y1, a, rgb) {
  if (a <= 0.01) return;
  const m = (y0 + y1) / 2, h = (y1 - y0) / 2 + 30;
  for (const [w, al] of [[10, 0.18], [3, 0.95]]) {
    const gr = g.createLinearGradient(0, m - h, 0, m + h);
    gr.addColorStop(0, `rgba(${rgb},0)`); gr.addColorStop(0.5, `rgba(${w > 5 ? rgb : '255,255,255'},${al * a})`); gr.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = gr; g.fillRect(xx - w / 2, m - h, w, 2 * h);
  }
}

export function drawHud(g, x, t, o) {
  const { F, project, cursorX, camera } = o;
  g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, W, H);
  x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, W, H);
  const tf = Math.min(t, STILL), warm = E.ioQ(inv(TURN, TURN + 0.8, t));
  const acc = a => mix(CY, WM, warm, a);
  g.lineCap = 'square';

  // frame corners, rails, rulers (draw in over the first ~0.8 s, then stay)
  // already half drawn on frame 0: the autoplay cover shows the HUD frame, not only particles
  const L = 64 * E.outC(inv(-0.3, 0.3, t));
  if (L > 0.5) brackets(g, 56, 56, W - 56, H - 56, L, 0, acc(0.75), 2.5);
  const hl = 760 * E.outC(inv(-0.25, 0.6, t));
  if (hl > 1) {
    g.strokeStyle = acc(0.24); g.lineWidth = 1.5; g.beginPath(); g.moveTo(960 - hl, 74); g.lineTo(960 + hl, 74); g.stroke();
    g.beginPath();
    for (let xx = 200; xx <= 1720; xx += 40) if (Math.abs(xx - 960) <= hl) { const l = (xx - 200) % 200 === 0 ? 11 : 5; g.moveTo(xx, 74); g.lineTo(xx, 74 + l); }
    g.stroke();
    const ph = 200 + 1520 * tf / DUR;
    if (Math.abs(ph - 960) <= hl) { g.fillStyle = acc(0.95); g.beginPath(); g.moveTo(ph, 66); g.lineTo(ph + 6, 74); g.lineTo(ph, 82); g.lineTo(ph - 6, 74); g.fill(); }
  }
  const rl = 660 * E.outC(inv(-0.2, 0.7, t));
  if (rl > 1) for (const rx of [74, W - 74]) {
    const sgn = rx < 960 ? 1 : -1;
    g.strokeStyle = acc(0.2); g.lineWidth = 1.5; g.beginPath(); g.moveTo(rx, 210); g.lineTo(rx, 210 + rl); g.stroke();
    g.beginPath();
    for (let yy = 210; yy <= 210 + rl; yy += 22) { const l = (yy - 210) % 110 === 0 ? 14 : 6; g.moveTo(rx, yy); g.lineTo(rx + sgn * l, yy); }
    g.stroke();
  }
  if (rl > 600) {                                        // zoom marker on the left ruler
    const my = 540 - (camera.zoom - 1) * 2600;
    g.fillStyle = acc(0.85); g.beginPath(); g.moveTo(84, my); g.lineTo(96, my - 6); g.lineTo(96, my + 6); g.fill();
  }

  // title: target brackets + the scan bar of the crisp wipe
  const tb = F.titleBox, ta = clamp(inv(1.0, 1.2, t)) * (1 - clamp(inv(1.95, 2.25, t)));
  if (ta > 0.01) {
    const [ax, ay] = project(X(tb.x0), Y(tb.y0), 0), [bx, by] = project(X(tb.x1), Y(tb.y1), 0);
    brackets(g, ax - 30, ay - 26, bx + 30, by + 22, 34, 50 * (1 - E.outC(inv(1.0, 1.42, t))), mix(CY, CY, 0, 0.8 * ta), 2.5);
  }
  if (t > T.wipe0 && t < T.wipe1) {
    const [sx, sy0] = project(X(wipeX(F, t)), Y(tb.y0 - 16), 0), [, sy1] = project(X(wipeX(F, t)), Y(tb.y1 + 10), 0);
    scanBar(g, sx, sy0, sy1, Math.sin(Math.PI * inv(T.wipe0, T.wipe1, t)), '120,230,255');
  }

  // terminal: a faint solid window line under the particle outline + header rule; the charge glyph before the click
  const tw = clamp(inv(T.term0 + 0.7, T.term0 + 1.2, t)) * (1 - clamp(inv(TURN, TURN + 0.22, t)));
  if (tw > 0.01) {
    const [ax, ay] = project(X(TERM.cx - TERM.w / 2), Y(TERM.cy - TERM.h / 2), 0), [bx, by] = project(X(TERM.cx + TERM.w / 2), Y(TERM.cy + TERM.h / 2), 0);
    g.strokeStyle = mix(CY, CY, 0, 0.3 * tw); g.lineWidth = 1.5; g.beginPath(); g.roundRect(ax, ay, bx - ax, by - ay, TERM.r * (bx - ax) / TERM.w); g.stroke();
    const [, hy] = project(0, Y(TERM.cy - TERM.h / 2 + TERM.head), 0);
    g.fillStyle = mix(CY, CY, 0, 0.06 * tw); g.fillRect(ax, ay, bx - ax, hy - ay);
  }
  const chg = clamp(inv(T.charge0, TURN, t)) * (t < TURN ? 1 : 0);
  if (chg > 0) {
    const [cx, cy] = project(X(cursorX(F, t) + 28), Y(CODE.base - 30), 0), rr = lerp(96, 38, E.inQ(chg));
    g.strokeStyle = `rgba(200,250,255,${0.25 + 0.7 * chg})`; g.lineWidth = 2;
    for (let k = 0; k < 3; k++) { const a0 = t * (5 + 7 * chg) + k * 2.094; g.beginPath(); g.arc(cx, cy, rr, a0, a0 + 1.1); g.stroke(); }
  }

  // the pulse: two rings + a flash from the cursor
  if (t >= TURN && t < TURN + 0.8) {
    const q = (t - TURN) / 0.8, [cx, cy] = project(F.pulseC[0], F.pulseC[1], 0), r = (t - TURN) * T.pulseV * camera.zoom;
    g.strokeStyle = mix(WH, WH, 0, Math.pow(1 - q, 1.4)); g.lineWidth = 8 * (1 - q) + 1.5; g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.stroke();
    g.strokeStyle = mix(CY, CY, 0, 0.7 * Math.pow(1 - q, 2)); g.lineWidth = 3; g.beginPath(); g.arc(cx, cy, r * 0.8, 0, Math.PI * 2); g.stroke();
    g.strokeStyle = mix(WM, WM, 0, 0.5 * Math.pow(1 - q, 2)); g.lineWidth = 2; g.beginPath(); g.arc(cx, cy, r * 0.62, 0, Math.PI * 2); g.stroke();
    const fq = clamp(q / 0.22);
    if (fq < 1) { const rad = 60 + 260 * fq, gr = g.createRadialGradient(cx, cy, 0, cx, cy, rad);
      gr.addColorStop(0, `rgba(255,250,240,${Math.pow(1 - fq, 2)})`); gr.addColorStop(1, 'rgba(255,200,140,0)'); g.fillStyle = gr; g.fillRect(cx - rad, cy - rad, rad * 2, rad * 2); }
  }

  // hero reticle: closes in on the lock, rotates slowly, freezes on the poster
  const lk = E.outC(inv(T.lock - 0.3, T.lock + 0.12, t)) * (1 - 0.45 * clamp(inv(T.ring0, STILL, t)));
  if (lk > 0.01) {
    const [cx, cy] = project(X(HERO_C.x), Y(HERO_C.y), 0), R = lerp(470, 300, E.outC(inv(T.lock - 0.3, T.lock + 0.12, t))), rot = 0.5 * tf;
    g.strokeStyle = mix(WM, WM, 0, 0.62 * lk); g.lineWidth = 2.5;
    for (let k = 0; k < 4; k++) { const a0 = rot + k * Math.PI / 2; g.beginPath(); g.arc(cx, cy, R, a0, a0 + 0.9); g.stroke(); }
    g.strokeStyle = mix(WM, WM, 0, 0.16 * lk); g.lineWidth = 1.2; g.beginPath(); g.arc(cx, cy, R - 18, 0, Math.PI * 2); g.stroke();
    g.beginPath();
    for (let k = 0; k < 36; k++) { const a = -rot * 0.6 + k * Math.PI / 18, l = k % 9 === 0 ? 16 : 7; g.moveTo(cx + Math.cos(a) * (R + 8), cy + Math.sin(a) * (R + 8)); g.lineTo(cx + Math.cos(a) * (R + 8 + l), cy + Math.sin(a) * (R + 8 + l)); }
    g.strokeStyle = mix(WM, WM, 0, 0.32 * lk); g.stroke();
    const la2 = lk * (1 - clamp(inv(T.ring0, T.ring0 + 0.35, t)));        // the label leaves before the poster
    if (la2 > 0.01) {
      x.font = "20px 'Code'"; x.fillStyle = `rgba(255,214,160,${0.85 * la2})`; x.textAlign = 'left';
      const lx = cx + R + 34, ly = cy - 24;
      x.fillText('TARGET LOCK', lx, ly); x.fillStyle = `rgba(255,214,160,${0.5 * la2})`; x.fillText('hero.wave() ▸ ok', lx, ly + 26);
    }
  }

  // poster: brackets + the warm scan bar of its crisp wipe
  const pb = F.posterBox, pa = clamp(inv(T.pwipe0, T.pwipe0 + 0.2, t));
  if (pa > 0.01) {
    const [ax, ay] = project(X(pb.x0), Y(pb.y0), 0), [bx, by] = project(X(pb.x1), Y(pb.y1), 0);
    brackets(g, ax - 34, ay - 30, bx + 34, by + 26, 40, 44 * (1 - E.outC(inv(T.pwipe0, T.pwipe1, t))), mix(WM, WM, 0, 0.7 * pa), 2.5);
  }
  if (t > T.pwipe0 && t < T.pwipe1) {
    const k = inv(T.pwipe0, T.pwipe1, t), xx = lerp(pb.x0 - 80, pb.x0 + pb.w1 + 80, E.ioC(k));
    const [sx, sy0] = project(X(xx), Y(pb.y0 - 10), 0), [, sy1] = project(X(xx), Y(POSTER.base + 30), 0);
    scanBar(g, sx, sy0, sy1, Math.sin(Math.PI * k), '255,214,150');
  }

  // labels and counters (crisp, small: HUD texture, not story text)
  const la = clamp(inv(-0.25, 0.45, t));
  if (la > 0) {
    x.textAlign = 'left'; x.font = "26px 'CodeB'"; x.fillStyle = mix(CY, WM, warm, 0.9 * la); x.fillText('TECHNO // MOTION', 96, 124);
    x.font = "20px 'Code'"; x.fillStyle = `rgba(200,220,240,${0.5 * la})`; x.fillText('code-cartoon · style test 01', 96, 154);
    x.fillText('T+' + tf.toFixed(2).padStart(5, '0') + 's   24 fps', 96, 182);
    x.textAlign = 'right'; x.font = "20px 'Code'"; x.fillStyle = `rgba(200,220,240,${0.55 * la})`; x.fillText('PARTICLES', W - 96, 124);
    x.font = "34px 'CodeB'"; x.fillStyle = mix(CY, WM, warm, 0.95 * la); x.fillText(fmt(o.N * E.outC(inv(0.05, 1.5, tf))), W - 96, 162);
    const beats = [[0, 'TITLE'], [T.term0, 'TERMINAL'], [TURN, 'HERO'], [T.ring0, 'POSTER']];
    let bi = 0; beats.forEach(([bt], i) => { if (tf >= bt) bi = i; });
    const s = '▸ ' + beats[bi][1], n = Math.min(s.length, Math.floor((tf - beats[bi][0]) / 0.03) + 2);
    x.font = "22px 'Code'"; x.fillStyle = mix(CY, WM, warm, 0.8 * la); x.fillText(s.slice(0, n), W - 96, 194);
  }
}
