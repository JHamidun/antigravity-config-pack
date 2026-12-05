// clay_shaders.js — the plasticine look as small patches of three's MeshPhysicalMaterial (r181), via onBeforeCompile:
//  * hand-made shape: every your-server moves by a smooth 3D noise VECTOR field in object space (crack-free on seams: equal
//    positions move equally), plus a per-drawing «re-pose» component (uBoil, set every drawing) — replacement boil;
//  * fingerprints, tool marks, lumps and grain = a procedural HEIGHT field in object space (no UVs, no stretching on tubes),
//    turned into a bumped normal from three samples (slopes along the screen axes); ridges fade out by the pixel footprint
//    (no aliasing on wide shots); dents darken the colour a little (cavity) and fingerprints are a touch shinier (skin oil);
//  * soft «subsurface» light: the direct diffuse term wraps past the terminator (uWrap) and the wrapped band is tinted
//    (uSss: a saturated, red-shifted copy of the base colour) — clay glows warm at its shadow edge instead of a hard line.
// Felt (wall and floor): sheen + fine fibre bump + soft colour mottling, same object-space approach.
// All maths is in the shader from object-space position and per-geometry seeds (attribute aSeed): deterministic on a GPU,
// no canvas textures (canvas rasters differ between Chromium launches — techno kit README).
import * as THREE from 'three';

export const NOISE_GLSL = /* glsl */`
float clayHash1(vec3 p) { p = fract(p * 0.1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y) * p.z); }
vec3 clayHash3(vec3 p) { p = fract(p * vec3(0.1031, 0.1030, 0.0973)); p += dot(p, p.yxz + 33.33); return fract((p.xxy + p.yxx) * p.zyx); }
float clayVnoise(vec3 x) {                 // value noise, quintic fade, -1..1
  vec3 i = floor(x), f = fract(x);
  vec3 u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
  float a = clayHash1(i), b = clayHash1(i + vec3(1, 0, 0)), c = clayHash1(i + vec3(0, 1, 0)), d = clayHash1(i + vec3(1, 1, 0));
  float e = clayHash1(i + vec3(0, 0, 1)), g = clayHash1(i + vec3(1, 0, 1)), h = clayHash1(i + vec3(0, 1, 1)), k = clayHash1(i + vec3(1, 1, 1));
  return 2.0 * mix(mix(mix(a, b, u.x), mix(c, d, u.x), u.y), mix(mix(e, g, u.x), mix(h, k, u.x), u.y), u.z) - 1.0;
}
`;

// ------------------------------------------------------------------------------------------------------------------
// clay
// ------------------------------------------------------------------------------------------------------------------
const CLAY_VERT_PARS = /* glsl */`
attribute vec3 aSeed;
uniform vec3 uBoil;
uniform float uShapeAmp, uShapeFreq, uBoilAmt;
varying vec3 vObjP;
varying vec3 vSeed;
${NOISE_GLSL}
`;
const CLAY_VERT_MAIN = /* glsl */`
#include <begin_vertex>
{
  vec3 q = position * uShapeFreq + aSeed * 7.31 + uBoil * uBoilAmt;
  vec3 dsp = vec3(clayVnoise(q), clayVnoise(q + vec3(19.1, 7.3, 3.7)), clayVnoise(q + vec3(5.2, 31.7, 11.9)));
  vec3 q2 = q * 2.13 + 4.7;
  dsp += 0.45 * vec3(clayVnoise(q2), clayVnoise(q2 + vec3(9.7, 2.1, 6.6)), clayVnoise(q2 + vec3(2.3, 13.3, 8.1)));
  transformed += dsp * uShapeAmp;
  vObjP = position;
  vSeed = aSeed;
}
`;

const CLAY_FRAG_PARS = /* glsl */`
uniform vec3 uBoil;
uniform float uBoilBump;
uniform float uFpScale, uFpAmp, uFpDensity, uFpFreq;
uniform float uLumpAmp, uLumpFreq, uToolAmp, uToolFreq, uToolDensity, uGrainAmp, uGrainFreq;
uniform float uWrap, uCavity, uSpeck;
uniform vec3 uSss, uSpeckCol;
varying vec3 vObjP;
varying vec3 vSeed;
${NOISE_GLSL}
// fingerprint pads: 3D jittered cells; each present cell = an elliptical shallow dent with concentric ridges (a whorl)
vec2 clayPrints(vec3 q, float rf) {
  vec3 i = floor(q), f = fract(q);
  float h = 0.0, m1 = 0.0;
  for (int z = -1; z <= 1; z++) for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
    vec3 c = vec3(float(x), float(y), float(z));
    vec3 r = clayHash3(i + c + 0.37);
    if (r.x > uFpDensity) continue;
    vec3 ctr = c + 0.15 + 0.7 * clayHash3(i + c + 17.13) - f;
    vec3 ax = normalize(clayHash3(i + c + 5.71) - 0.5);
    float along = dot(ctr, ax);
    float d = length(ctr + ax * along * 0.5);
    float R = 0.40 + 0.26 * r.y;
    float m = 1.0 - smoothstep(R * 0.35, R, d);
    float ph = d * uFpFreq * 6.2831853 + r.z * 6.2831853;
    float part = smoothstep(-0.2, 0.6, dot(normalize(ctr + 1e-4), ax));      // ridges print only where the pad pressed hardest
    h += m * (0.24 * rf * sin(ph) * part - 0.6 * m);
    m1 = max(m1, m);
  }
  return vec2(h, m1);
}
// modelling-tool marks: short straight gouges and rakes (3 fine teeth)
float clayTools(vec3 q) {
  vec3 i = floor(q), f = fract(q);
  float h = 0.0;
  for (int z = -1; z <= 1; z++) for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
    vec3 c = vec3(float(x), float(y), float(z));
    vec3 r = clayHash3(i + c + 41.7);
    if (r.x > uToolDensity) continue;
    vec3 rel = f - (c + clayHash3(i + c + 3.3));
    vec3 dir = normalize(clayHash3(i + c + 9.1) - 0.5);
    float along = dot(rel, dir);
    float dd = length(rel - dir * along);
    float L = 0.30 + 0.35 * r.y;
    float m = 1.0 - smoothstep(L * 0.55, L, abs(along));
    float prof = r.z < 0.55 ? -exp(-dd * dd / 0.0036) : -0.7 * exp(-dd * dd / 0.02) * (0.5 + 0.5 * cos(dd * 70.0));
    h += m * prof;
  }
  return h;
}
// the height field; returns (height, cavity, print mask)
vec3 clayH(vec3 p, float rf, float gf) {
  float lumps = clayVnoise(p * uLumpFreq) + 0.5 * clayVnoise(p * uLumpFreq * 2.07 + 3.1);
  vec2 pr = clayPrints(p * uFpScale, rf);
  float tl = clayTools(p * uToolFreq);
  float gr = gf * (clayVnoise(p * uGrainFreq) + 0.5 * clayVnoise(p * uGrainFreq * 2.3 + 1.7));
  float h = uLumpAmp * lumps + uFpAmp * pr.x + uToolAmp * tl + uGrainAmp * gr;
  float cav = clamp(-(0.55 * pr.x + 0.8 * tl), 0.0, 1.0);
  return vec3(h, cav, pr.y);
}
vec3 clayPerturb(vec3 surf_pos, vec3 surf_norm, vec2 slope, float faceDir) {
  vec3 vSigmaX = normalize(dFdx(surf_pos)), vSigmaY = normalize(dFdy(surf_pos));
  vec3 R1 = cross(vSigmaY, surf_norm), R2 = cross(surf_norm, vSigmaX);
  float fDet = dot(vSigmaX, R1) * faceDir;
  vec3 vGrad = sign(fDet) * (slope.x * R1 + slope.y * R2);
  return normalize(abs(fDet) * surf_norm - vGrad);
}
`;
const CLAY_FRAG_MAIN = /* glsl */`
#include <normal_fragment_maps>
{
  vec3 P = vObjP + vSeed * 3.7 + uBoil * uBoilBump;
  vec3 dpx = dFdx(vObjP), dpy = dFdy(vObjP);
  float lx = max(length(dpx), 1e-6), ly = max(length(dpy), 1e-6), fw = max(lx, ly);
  float rf = smoothstep(1.6, 3.2, 1.0 / (uFpScale * uFpFreq * fw));     // ridge period in pixels: fade below ~2.4 px
  float gf = smoothstep(1.4, 3.0, 1.0 / (uGrainFreq * fw));
  float e = 0.5 * fw;
  vec3 ex = dpx / lx * e, ey = dpy / ly * e;
  vec3 H0 = clayH(P, rf, gf);
  float hx = clayH(P + ex, rf, gf).x, hy = clayH(P + ey, rf, gf).x;
  normal = clayPerturb(-vViewPosition, normal, vec2(hx - H0.x, hy - H0.x) / e, faceDirection);
  diffuseColor.rgb *= 1.0 - uCavity * H0.y;
  // little specks of other-coloured clay kneaded in (every real lump has them)
  float sp = smoothstep(0.86, 0.93, clayVnoise(P * 61.0 + 7.7) * 0.5 + 0.5);
  diffuseColor.rgb = mix(diffuseColor.rgb, uSpeckCol, uSpeck * sp);
  roughnessFactor = clamp(roughnessFactor * (1.0 - 0.18 * H0.z) + 0.10 * H0.y, 0.04, 1.0);
}
`;
const WRAP_FIND = 'reflectedLight.directDiffuse += irradiance * BRDF_Lambert( material.diffuseColor );';
const WRAP_REPLACE = /* glsl */`{
  float clayNL = dot( geometryNormal, directLight.direction );
  float clayWr = saturate( ( clayNL + uWrap ) / ( 1.0 + uWrap ) );
  float clayBand = max( clayWr - dotNL, 0.0 );
  reflectedLight.directDiffuse += directLight.color * BRDF_Lambert( material.diffuseColor ) * ( mix( dotNL, clayWr, 0.55 ) + clayBand * uSss );
}`;

let CLAY_ID = 0;
// opts: shape (your-server noise amplitude, object units), shapeF (its frequency), boil (re-pose amplitude 0..1),
//       fp (fingerprint slope strength), fpScale (prints per object unit), fpDensity, fpFreq (ridges per print radius unit),
//       lump, lumpF, tool, toolF, toolDensity, grain, grainF, wrap, sss (0..1 tint strength), cavity, speck, speckCol,
//       rough, sheen, map
export function clayMat(hex, o = {}) {
  const base = new THREE.Color(hex);
  const hsl = {}; base.getHSL(hsl);
  // SSS tint: more saturated, slightly red-shifted and darker copy of the colour (light that travelled through the clay)
  const sssC = new THREE.Color().setHSL((hsl.h - 0.025 + 1) % 1, Math.min(1, hsl.s * 1.35 + 0.15), Math.max(0.12, hsl.l * 0.62));
  const m = new THREE.MeshPhysicalMaterial({
    color: base, roughness: o.rough == null ? 0.56 : o.rough, metalness: 0,
    specularIntensity: o.spec == null ? 0.55 : o.spec,
    sheen: o.sheen == null ? 0.35 : o.sheen, sheenRoughness: 0.55,
    sheenColor: base.clone().lerp(new THREE.Color('#ffffff'), 0.55),
    map: o.map || null,
  });
  const U = m.userData.U = {
    uBoil: { value: SHARED.boil }, uBoilAmt: { value: o.boil == null ? 0.06 : o.boil }, uBoilBump: { value: o.boilBump == null ? 0.0 : o.boilBump },
    uShapeAmp: { value: o.shape == null ? 0.012 : o.shape }, uShapeFreq: { value: o.shapeF == null ? 2.2 : o.shapeF },
    uFpScale: { value: o.fpScale == null ? 3.2 : o.fpScale }, uFpAmp: { value: o.fp == null ? 0.010 : o.fp },
    uFpDensity: { value: o.fpDensity == null ? 0.42 : o.fpDensity }, uFpFreq: { value: o.fpFreq == null ? 10.0 : o.fpFreq },
    uLumpAmp: { value: o.lump == null ? 0.010 : o.lump }, uLumpFreq: { value: o.lumpF == null ? 5.0 : o.lumpF },
    uToolAmp: { value: o.tool == null ? 0.004 : o.tool }, uToolFreq: { value: o.toolF == null ? 2.4 : o.toolF },
    uToolDensity: { value: o.toolDensity == null ? 0.22 : o.toolDensity },
    uGrainAmp: { value: o.grain == null ? 0.0016 : o.grain }, uGrainFreq: { value: o.grainF == null ? 90.0 : o.grainF },
    uWrap: { value: o.wrap == null ? 0.45 : o.wrap }, uSss: { value: new THREE.Vector3(sssC.r, sssC.g, sssC.b).multiplyScalar(o.sss == null ? 1.1 : o.sss) },
    uCavity: { value: o.cavity == null ? 0.22 : o.cavity }, uSpeck: { value: o.speck == null ? 0.35 : o.speck },
    uSpeckCol: { value: new THREE.Color(o.speckCol || base.clone().offsetHSL(0.05, 0.05, -0.18)) },
  };
  m.onBeforeCompile = sh => {
    Object.assign(sh.uniforms, U);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\n' + CLAY_VERT_PARS)
      .replace('#include <begin_vertex>', CLAY_VERT_MAIN);
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\n' + CLAY_FRAG_PARS)
      .replace('#include <lights_physical_pars_fragment>', THREE.ShaderChunk.lights_physical_pars_fragment.replace(WRAP_FIND, WRAP_REPLACE))
      .replace('#include <normal_fragment_maps>', CLAY_FRAG_MAIN);
    if (!sh.fragmentShader.includes('clayBand')) console.error('clay wrap patch did not apply (three version?)');
  };
  m.customProgramCacheKey = () => 'clay' + (o.map ? 'M' : '');
  m.name = 'clay' + (CLAY_ID++);
  return m;
}

// ------------------------------------------------------------------------------------------------------------------
// felt (the set: wall and floor)
// ------------------------------------------------------------------------------------------------------------------
const FELT_VERT_PARS = /* glsl */`varying vec3 vObjP;`;
const FELT_VERT_MAIN = /* glsl */`#include <begin_vertex>\nvObjP = position;`;
const FELT_FRAG_PARS = /* glsl */`
uniform float uFiber, uMottle, uFiberF;
uniform vec3 uTintA, uTintB;
varying vec3 vObjP;
${NOISE_GLSL}
float feltH(vec3 p, float ff) {
  // fibres: noise stretched along a few directions, summed (short hairs in all directions)
  float h = 0.0;
  h += clayVnoise(vec3(p.x * uFiberF, p.y * uFiberF * 0.22, p.z * uFiberF * 0.22));
  h += clayVnoise(vec3(p.x * uFiberF * 0.22, p.y * uFiberF, p.z * uFiberF) + 3.3);
  h += clayVnoise(vec3((p.x + p.y) * uFiberF * 0.7, (p.x - p.y) * uFiberF * 0.16, p.z * uFiberF * 0.7) + 7.1);
  h += clayVnoise(vec3((p.x - p.y + p.z) * uFiberF * 0.7, (p.x + p.y) * uFiberF * 0.16, (p.z - p.y) * uFiberF * 0.7) + 1.9);
  return ff * h * 0.25 + 0.5 * clayVnoise(p * 9.0) * 0.6 + 0.4 * clayVnoise(p * 23.0) * ff;
}
`;
const FELT_FRAG_MAIN = /* glsl */`
#include <normal_fragment_maps>
{
  vec3 dpx = dFdx(vObjP), dpy = dFdy(vObjP);
  float lx = max(length(dpx), 1e-6), ly = max(length(dpy), 1e-6), fw = max(lx, ly);
  float ff = smoothstep(1.3, 3.0, 1.0 / (uFiberF * fw));
  float e = 0.5 * fw;
  float h0 = feltH(vObjP, ff), hx = feltH(vObjP + dpx / lx * e, ff), hy = feltH(vObjP + dpy / ly * e, ff);
  vec3 vSigmaX = normalize(dFdx(-vViewPosition)), vSigmaY = normalize(dFdy(-vViewPosition));
  vec3 R1 = cross(vSigmaY, normal), R2 = cross(normal, vSigmaX);
  float fDet = dot(vSigmaX, R1) * faceDirection;
  vec2 sl = uFiber * vec2(hx - h0, hy - h0) / e;
  normal = normalize(abs(fDet) * normal - sign(fDet) * (sl.x * R1 + sl.y * R2));
  // soft mottling: big cloudy patches + finer felting, two tints
  float mt = 0.6 * clayVnoise(vObjP * 0.9 + 1.3) + 0.4 * clayVnoise(vObjP * 3.1 + 7.9);
  diffuseColor.rgb *= 1.0 + uMottle * mt;
  diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * uTintA, smoothstep(0.2, 0.9, clayVnoise(vObjP * 1.7 + 4.4)) * 0.5);
  diffuseColor.rgb *= 1.0 - 0.06 * ff * smoothstep(0.3, 1.0, h0);
}
`;
export function feltMat(hex, o = {}) {
  const base = new THREE.Color(hex);
  const m = new THREE.MeshPhysicalMaterial({
    color: base, roughness: 0.94, metalness: 0, specularIntensity: 0.25,
    sheen: o.sheen == null ? 0.9 : o.sheen, sheenRoughness: 0.75, sheenColor: base.clone().lerp(new THREE.Color('#ffffff'), 0.4),
  });
  const U = m.userData.U = {
    uFiber: { value: o.fiber == null ? 0.0016 : o.fiber }, uFiberF: { value: o.fiberF == null ? 140.0 : o.fiberF },
    uMottle: { value: o.mottle == null ? 0.07 : o.mottle },
    uTintA: { value: new THREE.Color(o.tintA || '#ffffff') }, uTintB: { value: new THREE.Color(o.tintB || '#ffffff') },
  };
  m.onBeforeCompile = sh => {
    Object.assign(sh.uniforms, U);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\n' + FELT_VERT_PARS).replace('#include <begin_vertex>', FELT_VERT_MAIN);
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\n' + FELT_FRAG_PARS).replace('#include <normal_fragment_maps>', FELT_FRAG_MAIN);
  };
  m.customProgramCacheKey = () => 'felt';
  return m;
}

// one per-drawing random vector shared by every clay material (set by the scene each drawing)
export const SHARED = { boil: new THREE.Vector3() };
