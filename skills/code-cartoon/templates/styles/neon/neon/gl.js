// gl.js — the light of the neon style, WebGL2 + half-float targets:
//   emission canvas (8-bit, x GAIN) -> 13-tap downsample pyramid D0..D6 (half res .. 1/128) -> tent upsample chain
//   U6..U0 (U_k = D_k + w * up(U_{k+1})). U2/U4 = light that falls on the wall (spill: colour, falloff, direction from
//   the gradient), U0 = bloom (lens glow). The wall is procedural (bricks, mortar, chips, wet patches and drips) and lit
//   by: a cool night ambient, one street light above the frame (with the offset, blurred shadow of every tube, clip and
//   boot), the neon spill (diffuse with the brick relief + a wet sheen that glints on bevels facing the tube). The tube
//   glass layer is composited over it and lit by the same light; the discharge (emission) is added on top; the final pass
//   adds bloom, an exact directional motion blur for the camera truck (flat wall = uniform screen motion), per-channel
//   exponential tone mapping (a saturated halo with a white-hot core), vignette, gamma and a STATIC dither (the poster
//   stays pixel-identical frame to frame). Everything is a function of the uniforms: no time, no state.
(function (G) {
  'use strict';
  const VS = `#version 300 es
in vec2 aP; out vec2 vUv;
void main(){ vUv = aP * 0.5 + 0.5; gl_Position = vec4(aP, 0.0, 1.0); }`;

  const HASH = `
float h21(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float vnoise(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f * f * (3. - 2. * f);
  return mix(mix(h21(i), h21(i + vec2(1., 0.)), u.x), mix(h21(i + vec2(0., 1.)), h21(i + vec2(1., 1.)), u.x), u.y); }
float fbm(vec2 p){ float s = 0., a = 0.5; for (int k = 0; k < 5; k++){ s += a * vnoise(p); p = p * 2.03 + vec2(17.1, 9.7); a *= 0.5; } return s; }
float fbm3(vec2 p){ float s = 0., a = 0.5; for (int k = 0; k < 3; k++){ s += a * vnoise(p); p = p * 2.07 + vec2(5.3, 13.1); a *= 0.5; } return s / 0.875; }
`;

  const FS_DOWN = `#version 300 es
precision highp float;
in vec2 vUv; out vec4 o;
uniform sampler2D uSrc; uniform vec2 uTexel; uniform float uGain;
vec3 S(vec2 d){ return texture(uSrc, vUv + d * uTexel).rgb; }
void main(){
  vec3 a = S(vec2(-2., 2.)), b = S(vec2(0., 2.)), c = S(vec2(2., 2.));
  vec3 d = S(vec2(-2., 0.)), e = S(vec2(0., 0.)), f = S(vec2(2., 0.));
  vec3 g = S(vec2(-2., -2.)), h = S(vec2(0., -2.)), i = S(vec2(2., -2.));
  vec3 j = S(vec2(-1., 1.)), k = S(vec2(1., 1.)), l = S(vec2(-1., -1.)), m = S(vec2(1., -1.));
  vec3 r = e * 0.125 + (a + c + g + i) * 0.03125 + (b + d + f + h) * 0.0625 + (j + k + l + m) * 0.125;
  o = vec4(r * uGain, 1.0);
}`;

  const FS_UP = `#version 300 es
precision highp float;
in vec2 vUv; out vec4 o;
uniform sampler2D uLow, uHigh; uniform vec2 uTexelLow; uniform float uW;
vec3 T(vec2 d){ return texture(uLow, vUv + d * uTexelLow).rgb; }
void main(){
  vec3 up = (T(vec2(-1., 1.)) + 2. * T(vec2(0., 1.)) + T(vec2(1., 1.)) + 2. * T(vec2(-1., 0.)) + 4. * T(vec2(0., 0.))
           + 2. * T(vec2(1., 0.)) + T(vec2(-1., -1.)) + 2. * T(vec2(0., -1.)) + T(vec2(1., -1.))) / 16.;
  o = vec4(texture(uHigh, vUv).rgb + uW * up, 1.0);
}`;

  const FS_SCENE = `#version 300 es
precision highp float;
in vec2 vUv; out vec4 o;
uniform vec2 uRes; uniform vec3 uCam;
uniform sampler2D uG, uS, uE, uU2, uU4;
uniform float uGainE, uFlash, uSpill, uAmb, uSheen, uGlassAmb;
uniform vec3 uStreet, uStreetPos, uFlashCol, uFlashPos;   // uFlashPos: world x, y of the surge, z = radius
${HASH}
const vec2 BR = vec2(120., 38.);
const float MO = 6.5;
const vec2 CELL = BR + MO;
vec2 bid; float bsdf;
void brick(vec2 w){
  float row = floor(w.y / CELL.y);
  float off = mod(row, 2.) * 0.5 * CELL.x;
  vec2 q = vec2(w.x + off, w.y);
  vec2 id = vec2(floor(q.x / CELL.x), row);
  vec2 f = q - id * CELL - CELL * 0.5;
  vec2 hs = BR * 0.5 + (vec2(h21(id + 1.3), h21(id + 7.1)) - 0.5) * vec2(3.0, 1.8);
  f += (vec2(h21(id + 2.9), h21(id + 4.4)) - 0.5) * vec2(1.6, 1.2);
  float rr = 2.6;
  vec2 d = abs(f) - (hs - rr);
  float s = length(max(d, 0.)) + min(max(d.x, d.y), 0.) - rr;
  s += (vnoise(w * 0.21) - 0.5) * 2.0 + (vnoise(w * 0.055 + id * 3.1) - 0.5) * 2.4;
  // a chipped corner on some bricks
  float chip = step(0.72, h21(id + 8.8)) * smoothstep(9., 0., length(abs(f) - hs + vec2(2.)));
  s += chip * 4.0;
  bid = id; bsdf = s;
}
float heightAt(vec2 w){
  brick(w);
  float face = smoothstep(0.6, -3.6, bsdf);
  float hb = face * (0.92 + 0.08 * vnoise(w * 0.33 + bid * 1.7)) + (1. - face) * (-0.30 + 0.18 * vnoise(w * 0.7));
  hb += face * (fbm3(w * 0.075 + bid * 5.3) - 0.5) * 0.16;          // a brick face is nearly flat...
  hb += face * (vnoise(w * 1.15 + bid) - 0.5) * 0.11;                 // ...with a fine sandy grain (glints when wet)
  return hb;
}
const vec3 LUM = vec3(0.3, 0.55, 0.15);
void main(){
  vec2 sp = vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y);
  vec2 w = (sp - 0.5 * uRes) / uCam.z + uCam.xy;
  float e = 1.2 / uCam.z;
  float h0 = heightAt(w), hx = heightAt(w + vec2(e, 0.)), hy = heightAt(w + vec2(0., e));
  brick(w);
  vec2 id = bid; float face = smoothstep(0.6, -3.6, bsdf);
  vec3 N = normalize(vec3(-(hx - h0) / e * 1.9, -(hy - h0) / e * 1.9, 1.0));
  // albedo: red bricks with burnt, orange and sooty ones, mottling, pits; grey recessed mortar
  float r1 = h21(id + 0.17), r2 = h21(id + 3.9), r3 = h21(id + 9.4);
  vec3 c = vec3(0.30, 0.092, 0.058) * (0.70 + 0.60 * r1);
  if (r2 < 0.15) c = vec3(0.12, 0.050, 0.042) * (0.8 + 0.4 * r3);
  else if (r2 > 0.91) c = vec3(0.42, 0.175, 0.085) * (0.85 + 0.3 * r3);
  else if (r2 > 0.85) c = vec3(0.15, 0.122, 0.112) * (0.8 + 0.4 * r3);
  c *= 0.76 + 0.48 * fbm3(w * 0.05 + id * 7.7);
  c *= 1. - 0.5 * smoothstep(0.80, 0.90, vnoise(w * 0.45 + id * 2.0));
  c *= 0.86 + 0.28 * h21(floor(w * 0.9) + id);                       // sandy grain: the face is not a glaze
  vec3 mortar = vec3(0.25, 0.24, 0.225) * (0.72 + 0.56 * fbm3(w * 0.28));
  vec3 alb = mix(mortar, c, face);
  // wetness: large damp patches + vertical drip streaks; wet = darker and glossier
  float big = smoothstep(0.46, 0.70, fbm3(w * 0.0016 + vec2(3.1, 7.4)));
  float streak = smoothstep(0.56, 0.80, fbm3(vec2(w.x * 0.021, w.y * 0.0019) + 11.0));
  float wet = clamp(0.62 * big + 0.62 * streak - 0.04, 0., 1.);
  alb *= 1. - 0.42 * wet * face - 0.22 * wet * (1. - face);
  float gloss = 0.34 * pow(wet, 1.5) * mix(0.55, 1.0, face);
  float ao = mix(0.40, 1.0, face);
  vec2 uv = vUv;
  vec3 amb = uAmb * vec3(0.55, 0.68, 1.0) * (0.72 + 0.28 * clamp(0.5 - N.y * 2.0, 0., 1.)) * ao;
  // street light above the frame + the soft shadow of everything mounted on the wall
  vec3 Lp = uStreetPos - vec3(w, 0.);
  float dist = length(Lp); vec3 Ls = Lp / dist;
  float att = 1.0 / (1.0 + pow(dist / 1500., 2.));
  float shd = textureLod(uS, uv + vec2(-7., 9.) * uCam.z / uRes, 2.4).r;
  float shadow = 1. - 0.75 * shd;
  vec3 street = uStreet * max(dot(N, Ls), 0.) * att * shadow;
  // neon spill: colour and falloff from the blur pyramid, direction from its gradient (grazing near a tube)
  vec3 e2 = texture(uU2, uv).rgb, e4 = texture(uU4, uv).rgb;
  vec2 px = vec2(20.) * uCam.z / uRes;
  float gx = dot(texture(uU4, uv + vec2(px.x, 0.)).rgb - texture(uU4, uv - vec2(px.x, 0.)).rgb, LUM);
  float gy = dot(texture(uU4, uv + vec2(0., px.y)).rgb - texture(uU4, uv - vec2(0., px.y)).rgb, LUM);
  float lc = dot(e4, LUM) + 1e-4;
  vec2 g = vec2(gx, -gy) / lc;
  float gl = length(g);
  vec2 gd = gl > 1e-5 ? g / gl : vec2(0.);
  float tilt = clamp(gl * 2.5, 0., 1.);
  vec3 Ln = normalize(vec3(gd * tilt * 1.5, 1.0));
  vec3 spill = uSpill * (0.62 * e2 + 1.0 * e4);
  float sdl = max(dot(N, Ln), 0.) / max(Ln.z, 0.35);
  vec3 col = alb * (amb + street + spill * mix(1.0, sdl, 0.9) * ao);
  // wet sheen: glints on bevels and bumps that face the tube (and the street light)
  vec3 V = vec3(0., 0., 1.);
  float shin = mix(26., 120., wet);
  float spn = pow(max(dot(N, normalize(Ln + V)), 0.), shin) * (shin + 2.) / 8.;
  float sps = pow(max(dot(N, normalize(Ls + V)), 0.), shin) * (shin + 2.) / 8.;
  col += gloss * (uSheen * spn * (0.7 * e2 + 0.35 * e4) + sps * uStreet * att * shadow * 0.5);
  // the surge: a white-blue burst of light from the sign that takes the hit (falls off with distance)
  float fl = uFlash * exp(-length(w - uFlashPos.xy) / uFlashPos.z);
  col += alb * fl * uFlashCol;
  // the glass layer (premultiplied reflectance) lit by the same light, then the discharge
  vec4 gs = texture(uG, uv);
  vec3 glLight = uAmb * vec3(0.55, 0.68, 1.0) * uGlassAmb + uStreet * att * 0.9 + spill * 0.85 + fl * uFlashCol * 0.7;
  col = col * (1. - gs.a) + gs.rgb * glLight;
  col += texture(uE, uv).rgb * uGainE;
  o = vec4(col, 1.0);
}`;

  const FS_FINAL = `#version 300 es
precision highp float;
in vec2 vUv; out vec4 o;
uniform sampler2D uScene, uBloom, uU2;
uniform vec2 uRes; uniform float uExposure, uBloomK, uBlurLen; uniform vec2 uBlurDir;
uniform float uGroundY, uCamX, uAmbG;
${HASH}
// wet sidewalk below the wall: dark asphalt, a concrete kerb line, and the neon mirrored in it — stretched, rippled,
// blurred on asphalt and sharp in puddles. Noise is anchored to the world (x + camera x), so it travels with the truck.
vec3 ground(vec2 uv, float sy){
  float d = sy - uGroundY;                                  // px below the foot of the wall
  float wx = uv.x * uRes.x + uCamX;
  float persp = 1.0 + d * 0.022;                            // nearer rows = coarser texture
  float rip = (vnoise(vec2(wx * 0.010 * persp, d * 0.22)) - 0.5) * (5.0 + d * 0.16);
  float puddle = smoothstep(0.50, 0.66, fbm3(vec2(wx * 0.0042, d * 0.035 + 3.0)));
  float ys = uGroundY - d * 1.35;                           // the mirror image is stretched toward the viewer
  vec2 m = vec2(uv.x + rip / uRes.x, 1.0 - ys / uRes.y);
  vec3 sharp = texture(uScene, m).rgb;
  vec3 soft = vec3(0.);
  for (int k = 0; k < 6; k++) soft += texture(uBloom, m + vec2(0., (float(k) * (3.0 + 0.22 * d)) / uRes.y)).rgb;
  soft /= 6.0;
  vec3 refl = mix(soft * 0.9 + sharp * 0.25, sharp * 0.85 + soft * 0.4, puddle) * (0.42 + 0.4 * puddle);
  float grain = 0.72 + 0.56 * h21(floor(vec2(wx, d * 2.0) * 0.5 * persp));
  vec3 lit = texture(uU2, vec2(uv.x, 1.0 - (uGroundY - 6.0) / uRes.y)).rgb;   // the neon above lights the pavement
  vec3 sky = uAmbG * vec3(0.55, 0.68, 1.0);
  vec3 asphalt = vec3(0.055, 0.056, 0.062) * grain * (1.0 - 0.5 * puddle);
  vec3 c = asphalt * (sky * 1.6 + lit * 0.45) + refl;
  float kerb = smoothstep(7.0, 2.5, d);                     // concrete kerb at the foot of the wall
  c = mix(c, vec3(0.18, 0.175, 0.17) * (sky * 1.3 + lit * 0.6), kerb * 0.9);
  return c;
}
vec3 hdr(vec2 uv){
  float sy = (1.0 - uv.y) * uRes.y;
  vec3 b = uBloomK * texture(uBloom, uv).rgb;
  if (sy <= uGroundY) return texture(uScene, uv).rgb + b;
  return ground(uv, sy) + b;
}
void main(){
  vec3 c;
  if (uBlurLen > 0.5) {
    c = vec3(0.);
    for (int i = 0; i < 40; i++) { float t = (float(i) + 0.5) / 40. - 0.5; c += hdr(vUv + uBlurDir * (t * uBlurLen) / uRes); }
    c /= 40.;
  } else c = hdr(vUv);
  c *= uExposure;
  c = 1. - exp(-c);
  vec2 d = (vUv - 0.5) * vec2(1.3, 1.0);
  c *= 1. - 0.55 * dot(d, d);
  c = pow(max(c, 0.), vec3(1. / 2.2));
  c += (h21(gl_FragCoord.xy * 0.731 + 17.0) - 0.5) * (1.6 / 255.);
  o = vec4(c, 1.0);
}`;

  function make(cv, W, H) {
    const gl = cv.getContext('webgl2', { preserveDrawingBuffer: true, antialias: false, alpha: false, premultipliedAlpha: false, depth: false, stencil: false });
    if (!gl) throw new Error('no WebGL2');
    if (!gl.getExtension('EXT_color_buffer_float')) throw new Error('no EXT_color_buffer_float');
    const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error('shader: ' + gl.getShaderInfoLog(s)); return s; };
    const prog = fs => {
      const p = gl.createProgram(); gl.attachShader(p, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, fs));
      gl.bindAttribLocation(p, 0, 'aP'); gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error('link: ' + gl.getProgramInfoLog(p));
      const u = {}; const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
      for (let i = 0; i < n; i++) { const a = gl.getActiveUniform(p, i); u[a.name] = gl.getUniformLocation(p, a.name); }
      return { p, u };
    };
    const vb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, vb);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

    const tex = (w, h, internal, fmt, type, mip) => {
      const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mip ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      if (w) gl.texImage2D(gl.TEXTURE_2D, 0, internal, w, h, 0, fmt, type, null);
      return t;
    };
    const target = (w, h) => { const t = tex(w, h, gl.RGBA16F, gl.RGBA, gl.HALF_FLOAT); const f = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0); return { t, f, w, h }; };

    const P = { down: prog(FS_DOWN), up: prog(FS_UP), scene: prog(FS_SCENE), fin: prog(FS_FINAL) };
    const tG = tex(0, 0, 0, 0, 0, false), tS = tex(0, 0, 0, 0, 0, true), tE = tex(0, 0, 0, 0, 0, false);
    const D = [], U = [];
    let w = Math.round(W / 2), h = Math.round(H / 2);
    for (let k = 0; k <= 6; k++) { D.push(target(w, h)); U.push(target(w, h)); w = Math.max(1, Math.round(w / 2)); h = Math.max(1, Math.round(h / 2)); }
    const scene = target(W, H);

    function upload(t, canvas, premul, mip) {
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, !!premul);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, canvas);
      if (mip) gl.generateMipmap(gl.TEXTURE_2D);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    }
    const bind = (unit, t) => { gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t); };
    const draw = (tg, w2, h2) => { gl.bindFramebuffer(gl.FRAMEBUFFER, tg ? tg.f : null); gl.viewport(0, 0, w2, h2); gl.drawArrays(gl.TRIANGLES, 0, 3); };

    // u: { cam: {x,y,zoom}, gainE, flash, flashCol, spill, amb, sheen, street (rgb), streetPos, exposure, bloomK, blurLen, blurDir, upW }
    function render(u, layers) {
      if (layers) { upload(tG, layers.G, true, false); upload(tS, layers.S, false, true); upload(tE, layers.E, false, false); }
      gl.bindVertexArray(vao);
      // pyramid
      gl.useProgram(P.down.p);
      gl.uniform1i(P.down.u.uSrc, 0);
      bind(0, tE); gl.uniform2f(P.down.u.uTexel, 1 / W, 1 / H); gl.uniform1f(P.down.u.uGain, u.gainE); draw(D[0], D[0].w, D[0].h);
      for (let k = 1; k <= 6; k++) { bind(0, D[k - 1].t); gl.uniform2f(P.down.u.uTexel, 1 / D[k - 1].w, 1 / D[k - 1].h); gl.uniform1f(P.down.u.uGain, 1); draw(D[k], D[k].w, D[k].h); }
      gl.useProgram(P.up.p);
      gl.uniform1i(P.up.u.uLow, 0); gl.uniform1i(P.up.u.uHigh, 1); gl.uniform1f(P.up.u.uW, u.upW);
      // U6 = D6 (upsample of a black low level): copy through the same shader with w = 0
      bind(0, D[6].t); bind(1, D[6].t); gl.uniform2f(P.up.u.uTexelLow, 1 / D[6].w, 1 / D[6].h); gl.uniform1f(P.up.u.uW, 0); draw(U[6], U[6].w, U[6].h);
      gl.uniform1f(P.up.u.uW, u.upW);
      for (let k = 5; k >= 0; k--) { bind(0, U[k + 1].t); bind(1, D[k].t); gl.uniform2f(P.up.u.uTexelLow, 1 / U[k + 1].w, 1 / U[k + 1].h); draw(U[k], U[k].w, U[k].h); }
      // scene
      const S = P.scene;
      gl.useProgram(S.p);
      [['uG', tG], ['uS', tS], ['uE', tE], ['uU2', U[2].t], ['uU4', U[4].t]].forEach(([n, t], i) => { bind(i, t); gl.uniform1i(S.u[n], i); });
      gl.uniform2f(S.u.uRes, W, H); gl.uniform3f(S.u.uCam, u.cam.x, u.cam.y, u.cam.zoom);
      gl.uniform1f(S.u.uGainE, u.gainE); gl.uniform1f(S.u.uFlash, u.flash); gl.uniform1f(S.u.uSpill, u.spill);
      gl.uniform1f(S.u.uAmb, u.amb); gl.uniform1f(S.u.uSheen, u.sheen); gl.uniform1f(S.u.uGlassAmb, u.glassAmb);
      gl.uniform3fv(S.u.uStreet, u.street); gl.uniform3fv(S.u.uStreetPos, u.streetPos); gl.uniform3fv(S.u.uFlashCol, u.flashCol);
      gl.uniform3fv(S.u.uFlashPos, u.flashPos);
      draw(scene, W, H);
      // final
      const F = P.fin;
      gl.useProgram(F.p);
      bind(0, scene.t); bind(1, U[0].t); bind(2, U[2].t); gl.uniform1i(F.u.uScene, 0); gl.uniform1i(F.u.uBloom, 1); gl.uniform1i(F.u.uU2, 2);
      gl.uniform2f(F.u.uRes, W, H); gl.uniform1f(F.u.uExposure, u.exposure); gl.uniform1f(F.u.uBloomK, u.bloomK);
      gl.uniform1f(F.u.uGroundY, u.groundY); gl.uniform1f(F.u.uCamX, u.cam.x); gl.uniform1f(F.u.uAmbG, u.amb);
      gl.uniform1f(F.u.uBlurLen, u.blurLen || 0); gl.uniform2f(F.u.uBlurDir, (u.blurDir || [1, 0])[0], (u.blurDir || [1, 0])[1]);
      draw(null, W, H);
    }
    return { gl, render };
  }

  G.NEONGL = { make };
})(window);
