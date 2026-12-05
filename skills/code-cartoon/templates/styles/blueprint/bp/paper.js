// paper.js — blueprint paper and the physical props of the style, all rendered once in SETUP (pure functions of seeds):
//   BPP.paper()        cyanotype sheet: Prussian blue, uneven brush coating, mottling, fibres, tide marks, folds, grain;
//   BPP.grid(...)      faint drafting grid inside the sheet frame (vector, 1 px, every frame);
//   BPP.pen()          the plotter's technical pen (рапидограф, ISO 0.7 blue ring) + its blurred shadow;
//   BPP.stampInk()     the rubber-stamp imprint «УТВЕРЖДАЮ» with uneven ink;  BPP.stampBody() the stamp seen from above.
(function (G) {
  'use strict';
  const K = G.K, RAD = Math.PI / 180;
  const COL = {
    paper: '#1C4A8C', deep: '#112F5C', light: '#2C62AA', vignette: 'rgba(5,16,40,0.46)',
    grid: 'rgba(170,215,255,0.055)', gridMajor: 'rgba(170,215,255,0.115)',
    ink: '#F3F9FF', warm: '#FF6136', amber: '#FFD15C', light2: 'rgb(170,225,255)',
  };
  const canvas = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };

  // ---------- the sheet ----------
  // world rect covered by the paper canvas (1 px = 1 world unit): x0..x0+W, y0..y0+H
  const PAPER = { x0: -1010, y0: -1160, W: 2020, H: 1760 };
  function paper() {
    const { W, H, x0, y0 } = PAPER, c = canvas(W, H), x = c.getContext('2d'), r = K.rngOf('bp-paper');
    x.fillStyle = COL.paper; x.fillRect(0, 0, W, H);
    // uneven coating: the sensitiser was brushed on — long soft streaks across the sheet
    for (let i = 0; i < 16; i++) {
      const yy = r() * H, ang = (r() - 0.5) * 0.12, len = W * (0.5 + r() * 0.8), xx = r() * W - len * 0.3, wd = 40 + r() * 120;
      x.save(); x.translate(xx, yy); x.rotate(ang);
      const g = x.createLinearGradient(0, -wd, 0, wd), lighter = r() < 0.5, a = 0.035 + r() * 0.05;
      const cc = lighter ? '62,120,200' : '8,28,70';
      g.addColorStop(0, `rgba(${cc},0)`); g.addColorStop(0.5, `rgba(${cc},${a})`); g.addColorStop(1, `rgba(${cc},0)`);
      x.fillStyle = g; x.fillRect(0, -wd, len, wd * 2); x.restore();
    }
    // exposure mottling: soft blobs, a little lighter or deeper
    for (let i = 0; i < 90; i++) {
      const cx = r() * W, cy = r() * H, rad = 90 + r() * 420, lighter = r() < 0.48, a = 0.05 + r() * 0.11;
      const g = x.createRadialGradient(cx, cy, 0, cx, cy, rad), cc = lighter ? '58,112,190' : '10,30,72';
      g.addColorStop(0, `rgba(${cc},${a})`); g.addColorStop(1, `rgba(${cc},0)`);
      x.fillStyle = g; x.fillRect(cx - rad, cy - rad, rad * 2, rad * 2);
    }
    // (tide-mark rings were tried: on 1080p they read as UI circles, not as stains — removed)
    // fibres
    x.lineCap = 'round';
    for (let i = 0; i < 900; i++) {
      const fx = r() * W, fy = r() * H, a = r() * 6.28, l = 8 + r() * 34, bend = (r() - 0.5) * 8;
      x.strokeStyle = r() < 0.7 ? `rgba(150,200,250,${0.035 + r() * 0.05})` : `rgba(6,20,50,${0.05 + r() * 0.05})`;
      x.lineWidth = 0.5 + r() * 0.8;
      x.beginPath(); x.moveTo(fx, fy); x.quadraticCurveTo(fx + Math.cos(a) * l / 2 - Math.sin(a) * bend, fy + Math.sin(a) * l / 2 + Math.cos(a) * bend, fx + Math.cos(a) * l, fy + Math.sin(a) * l); x.stroke();
    }
    // folds: the sheet was folded to A4 — a crease with a light and a dark side
    const fold = (vertical, at) => {
      const p = (vertical ? at - x0 : at - y0);
      const g = vertical ? x.createLinearGradient(p - 10, 0, p + 10, 0) : x.createLinearGradient(0, p - 10, 0, p + 10);
      g.addColorStop(0, 'rgba(8,24,60,0)'); g.addColorStop(0.42, 'rgba(8,24,60,0.10)'); g.addColorStop(0.5, 'rgba(150,200,250,0.11)');
      g.addColorStop(0.6, 'rgba(150,200,250,0.03)'); g.addColorStop(1, 'rgba(150,200,250,0)');
      x.fillStyle = g;
      if (vertical) x.fillRect(p - 10, 0, 20, H); else x.fillRect(0, p - 10, W, 20);
    };
    fold(true, 18); fold(false, -246);
    // grain and specks (per pixel)
    const img = x.getImageData(0, 0, W, H), d = img.data;
    for (let i = 0; i < W * H; i++) {
      const v = r();
      let gr = (r() - 0.5) * 7;
      if (v < 0.0035) gr += 16; else if (v > 0.9965) gr -= 13;
      d[i * 4] = Math.max(0, Math.min(255, d[i * 4] + gr * 0.7));
      d[i * 4 + 1] = Math.max(0, Math.min(255, d[i * 4 + 1] + gr * 0.85));
      d[i * 4 + 2] = Math.max(0, Math.min(255, d[i * 4 + 2] + gr));
    }
    x.putImageData(img, 0, 0);
    return c;
  }

  // drafting grid, clipped to the sheet frame; lineWidth = 1 screen px
  function grid(ctx, R, zoom, step = 24, major = 5) {
    ctx.save();
    ctx.beginPath(); ctx.rect(R.x0, R.y0, R.x1 - R.x0, R.y1 - R.y0); ctx.clip();
    const fine = new Path2D(), big = new Path2D();
    let i = 0;
    for (let x = R.x0; x <= R.x1 + 0.1; x += step, i++) (i % major ? fine : big).moveTo(x, R.y0), (i % major ? fine : big).lineTo(x, R.y1);
    i = 0;
    for (let y = R.y1; y >= R.y0 - 0.1; y -= step, i++) (i % major ? fine : big).moveTo(R.x0, y), (i % major ? fine : big).lineTo(R.x1, y);
    ctx.lineWidth = 1 / zoom;
    ctx.strokeStyle = COL.grid; ctx.stroke(fine);
    ctx.strokeStyle = COL.gridMajor; ctx.stroke(big);
    ctx.restore();
  }
  function vignette(ctx, W, H) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    const g = ctx.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.42, W / 2, H / 2, Math.hypot(W, H) * 0.6);
    g.addColorStop(0, 'rgba(5,16,40,0)'); g.addColorStop(1, COL.vignette);
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  }

  // ---------- the plotter's pen ----------
  // a technical pen leaning up-right (tip at the anchor), metal tip tube and cone, the ISO colour ring of its line
  // width (0.7 mm = blue), knurled grip, barrel with a gloss stripe. Shadow = the same silhouette, blurred.
  function pen() {
    const W = 470, H = 470, ax = 40, ay = 430, ang = -54 * RAD, dx = Math.cos(ang), dy = Math.sin(ang), nx = -dy, ny = dx;
    const P = (u, w) => [ax + dx * u + nx * w, ay + dy * u + ny * w];
    const parts = [   // u0, u1, w0, w1, colours across the cylinder [edge, light, mid, edge]
      [0, 26, 3.4, 4.2, ['#5D6874', '#F2F6FA', '#B8C4CF', '#4A545F']],
      [26, 54, 5, 18, ['#56616C', '#EEF3F8', '#A9B6C2', '#3E4852']],
      [54, 64, 20, 20, ['#173B7A', '#7FB2FF', '#2F6FD6', '#122C5C']],
      [64, 132, 22, 22, ['#15181C', '#4A525C', '#262B31', '#101215']],
      [132, 372, 26, 26, ['#181B20', '#69727E', '#30363F', '#121418']],
    ];
    const silhouette = x => {
      x.beginPath();
      const L = [P(0, -1.7), P(26, -2.1), P(54, -9), P(54, -10), P(372, -13), P(372, 13), P(54, 10), P(54, 9), P(26, 2.1), P(0, 1.7)];
      x.moveTo(...L[0]); for (const q of L.slice(1)) x.lineTo(...q);
      const e = P(372, 0); x.arc(e[0], e[1], 13, ang - Math.PI / 2, ang + Math.PI / 2); x.closePath();
    };
    const c = canvas(W, H), x = c.getContext('2d');
    for (const [u0, u1, w0, w1, cs] of parts) {
      const m = (u0 + u1) / 2, wm = Math.max(w0, w1) / 2, g = x.createLinearGradient(...P(m, -wm), ...P(m, wm));
      g.addColorStop(0, cs[0]); g.addColorStop(0.28, cs[1]); g.addColorStop(0.55, cs[2]); g.addColorStop(1, cs[3]);
      x.fillStyle = g; x.beginPath(); x.moveTo(...P(u0, -w0 / 2)); x.lineTo(...P(u1, -w1 / 2)); x.lineTo(...P(u1, w1 / 2)); x.lineTo(...P(u0, w0 / 2)); x.closePath(); x.fill();
    }
    // end cap
    { const e = P(372, 0), g = x.createLinearGradient(...P(372, -13), ...P(372, 13)); g.addColorStop(0, '#181B20'); g.addColorStop(0.3, '#69727E'); g.addColorStop(1, '#121418');
      x.fillStyle = g; x.beginPath(); x.arc(e[0], e[1], 13, ang - Math.PI / 2, ang + Math.PI / 2); x.fill(); }
    // knurl on the grip, gloss on the barrel, a pocket clip
    x.strokeStyle = 'rgba(160,170,182,0.35)'; x.lineWidth = 1;
    for (let u = 68; u < 130; u += 4) { x.beginPath(); x.moveTo(...P(u, -10.5)); x.lineTo(...P(u + 1.5, 10.5)); x.stroke(); }
    x.strokeStyle = 'rgba(255,255,255,0.32)'; x.lineWidth = 2.2; x.beginPath(); x.moveTo(...P(140, -6.5)); x.lineTo(...P(364, -6.5)); x.stroke();
    x.fillStyle = '#AEB8C2'; x.beginPath(); x.moveTo(...P(250, 9)); x.lineTo(...P(352, 9)); x.lineTo(...P(352, 14)); x.lineTo(...P(250, 14)); x.closePath(); x.fill();
    x.strokeStyle = 'rgba(255,255,255,0.7)'; x.lineWidth = 1; x.beginPath(); x.moveTo(...P(252, 10)); x.lineTo(...P(350, 10)); x.stroke();
    // shadow
    const s = canvas(W, H), y = s.getContext('2d');
    y.filter = 'blur(5px)'; y.fillStyle = 'rgba(2,8,22,1)'; silhouette(y); y.fill(); y.filter = 'none';
    return { img: c, shadow: s, ax, ay };
  }

  // ---------- the stamp ----------
  // imprint: double frame, «УТВЕРЖДАЮ» in Bahnschrift condensed bold, a small line; the rubber leaves gaps and specks
  function stampInk() {
    const W = 470, H = 196, c = canvas(W, H), x = c.getContext('2d'), r = K.rngOf('bp-stamp');
    x.fillStyle = COL.warm; x.strokeStyle = COL.warm;
    const rr = (px, py, w, h, rad) => { x.beginPath(); x.moveTo(px + rad, py); x.arcTo(px + w, py, px + w, py + h, rad); x.arcTo(px + w, py + h, px, py + h, rad); x.arcTo(px, py + h, px, py, rad); x.arcTo(px, py, px + w, py, rad); x.closePath(); };
    x.lineWidth = 7; rr(18, 18, W - 36, H - 36, 16); x.stroke();
    x.lineWidth = 2.6; rr(31, 31, W - 62, H - 62, 9); x.stroke();
    x.textAlign = 'center'; x.textBaseline = 'alphabetic';
    x.font = 'bold 86px Stamp'; try { x.fontStretch = 'condensed'; } catch (e) { /* older canvas */ }
    const word = 'УТВЕРЖДАЮ', mw = x.measureText(word).width, sx = Math.min(1, 368 / mw);
    x.save(); x.translate(W / 2, 118); x.scale(sx, 1); x.fillText(word, 0, 0); x.restore();
    x.font = 'bold 24px Stamp';
    x.fillText('ОТК  ·  05.10.2026  ·  VA', W / 2, 152);
    // rubber texture: missing ink where the rubber did not touch, one side pressed lighter
    x.globalCompositeOperation = 'destination-out';
    for (let i = 0; i < 3200; i++) { x.globalAlpha = 0.25 + r() * 0.7; x.beginPath(); x.arc(r() * W, r() * H, 0.5 + r() * 1.9, 0, Math.PI * 2); x.fill(); }
    for (let i = 0; i < 26; i++) { x.globalAlpha = 0.25 + r() * 0.35; x.beginPath(); x.ellipse(r() * W, r() * H, 6 + r() * 26, 2 + r() * 6, r() * 3, 0, Math.PI * 2); x.fill(); }
    x.globalAlpha = 1;
    const g = x.createLinearGradient(0, 0, W, H); g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(0.65, 'rgba(0,0,0,0.05)'); g.addColorStop(1, 'rgba(0,0,0,0.38)');
    x.fillStyle = g; x.fillRect(0, 0, W, H);
    x.globalCompositeOperation = 'source-over';
    // a few specks of ink around the frame
    for (let i = 0; i < 40; i++) { x.globalAlpha = 0.4 + r() * 0.5; x.beginPath(); x.arc(8 + r() * (W - 16), 8 + r() * (H - 16), 0.6 + r() * 1.4, 0, Math.PI * 2); x.fill(); }
    x.globalAlpha = 1;
    return { img: c, W, H };
  }
  // the stamp itself, seen from above: dark base plate with a bevel, round handle knob; + blurred shadow
  function stampBody() {
    const W = 520, H = 250, c = canvas(W, H), x = c.getContext('2d');
    const rr = (ctx, px, py, w, h, rad) => { ctx.beginPath(); ctx.moveTo(px + rad, py); ctx.arcTo(px + w, py, px + w, py + h, rad); ctx.arcTo(px + w, py + h, px, py + h, rad); ctx.arcTo(px, py + h, px, py, rad); ctx.arcTo(px, py, px + w, py, rad); ctx.closePath(); };
    let g = x.createLinearGradient(0, 40, 0, 210); g.addColorStop(0, '#5B4436'); g.addColorStop(0.5, '#3E2C22'); g.addColorStop(1, '#2A1D16');
    x.fillStyle = g; rr(x, 30, 45, 460, 160, 18); x.fill();
    x.strokeStyle = 'rgba(255,220,190,0.25)'; x.lineWidth = 3; rr(x, 34, 49, 452, 152, 15); x.stroke();
    x.fillStyle = '#C84A2C'; rr(x, 30, 192, 460, 13, 6); x.fill();          // inked rubber edge peeking out
    g = x.createRadialGradient(240, 110, 6, 260, 125, 64); g.addColorStop(0, '#8A6A55'); g.addColorStop(0.45, '#4B3427'); g.addColorStop(1, '#1E140F');
    x.fillStyle = g; x.beginPath(); x.arc(260, 125, 60, 0, Math.PI * 2); x.fill();
    x.strokeStyle = 'rgba(255,230,210,0.35)'; x.lineWidth = 2; x.beginPath(); x.arc(260, 125, 56, 3.6, 5.2); x.stroke();
    const s = canvas(W, H), y = s.getContext('2d');
    y.filter = 'blur(10px)'; y.fillStyle = 'rgba(2,8,22,1)'; rr(y, 30, 45, 460, 160, 18); y.fill(); y.filter = 'none';
    return { img: c, shadow: s, W, H };
  }

  G.BPP = { COL, PAPER, paper, grid, vignette, pen, stampInk, stampBody };
})(window);
