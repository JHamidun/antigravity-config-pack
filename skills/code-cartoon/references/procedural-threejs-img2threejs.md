# Procedural Three.js From Reference Images & 3D Game Direction (`img2threejs/img2threejs` + `majidmanzarpour/threejs-game-skills`)

> **Sources**: Synthesized from **img2threejs** (`img2threejs/img2threejs`, Apache-2.0 — 85% human blind-study preference for procedural Three.js reconstruction from a single reference image) and **threejs-game-skills** (`majidmanzarpour/threejs-game-skills`, MIT).

Use this reference whenever building **procedural 3D heroes, interactive Three.js objects/mascots, 3D code-cartoons, or browser 3D micro-games** without external `.glb` assets.

---

## Part 1 — The `img2threejs` 8-Stage Procedural Reconstruction Pipeline

Attempting to generate a complex 3D object or scene from a reference image in a single LLM pass produces floating primitives ("snowman slop"), wrong left/right chirality, and flat plastic shading. Instead, execute these **8 sequential stages** with deterministic visual verification after each stage:

```
Reference Image
  └── 0. Detail Inventory (`detailInventory`) -> JSON part manifest + bounding ratios
       └── 1. Blockout (`blockout`)           -> Coarse silhouettes, proportions, ground contact
            └── 2. Structural (`structural`)   -> Primary sub-assemblies, joints, boolean cutouts
                 └── 3. Form (`form`)           -> ExtrudeGeometry, LatheGeometry, TubeGeometry, bevels
                      └── 4. Material (`material`) -> PBR roughness/metalness, clearcoat, transmission
                           └── 5. Surface (`surface`) -> Procedural canvas bump/normal/decal maps, seams
                                └── 6. Lighting (`lighting`) -> PMREM RoomEnvironment + 3-point + contact shadow
                                     └── 7. Interaction (`interaction`) -> Idle breathing, pointer tilt, click states
                                          └── 8. Optimization (`optimization`) -> Instancing, disposal, <60fps budget
```

### Stage 0 — Detail Inventory (`detailInventory`)
Before writing Three.js code, decompose the target object/scene into a structured manifest:
1. **Coordinate Frame & Overall Bounds**: Normalize total height `H = 2.0` units centered at `(0, H/2, 0)` resting on `y = 0`.
2. **Part Hierarchy Tree**: Group into parent `THREE.Group` nodes (`root -> chassis -> turret -> barrel`) so rotations pivot around true mechanical hinges, never world `(0,0,0)`.
3. **Chirality & Asymmetry Lock**: Explicitly list left (`-X`) vs right (`+X`) features (e.g., crown winder on `+X` right side of watch case; camera module on top-left `-X, +Y` of backplate).
4. **Interior vs. Exterior Cavities**: Identify hollow openings (exhaust nozzles, screen bezels, wheel wells, cup interiors) that require a dark recessed inner cylinder or `THREE.BackSide` / `DoubleSide` lining instead of a solid capped primitive.

### Stage 1 & 2 — Blockout & Structural (`blockout` -> `structural`)
- Verify silhouette proportions from **4 canonical camera angles** before adding fine details:
  - **Front (`0°`)**, **Right Quarter (`+45° yaw, +20° pitch`)**, **Left Quarter (`-45° yaw, +20° pitch`)**, and **Back/Top (`180° yaw, +35° pitch`)**.
- **Anti-Floating Gate**: Every sub-part must physically intersect or rest flush against its parent mount (`overlap >= 0.005` units). Floating geometry with visible air gaps is an immediate gate failure.

### Stage 3 — Form Sculpting Beyond Box/Sphere (`form`)
Never stop at `BoxGeometry` and `SphereGeometry`. Use Three.js's procedural curve and profile builders:
- **`THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: true, bevelThickness, bevelSize, bevelSegments: 5 })`**: For rounded hardware casings, machined brackets, custom logos, and ergonomic bodies.
- **`THREE.LatheGeometry(points, 48)`**: For radially symmetric turned objects (lenses, bottles, thruster bells, chess pieces, goblets, knobs) using a `THREE.SplineCurve` profile.
- **`THREE.TubeGeometry(CatmullRomCurve3, 64, radius, 16, false)`**: For cables, neon tubes, handlebars, exhaust pipes, and organic tentacles.
- **your-server Deformation**: Displace vertices of high-segment spheres/planes using smooth 3D Simplex noise or mathematical tapers (`pos.x *= 1 - 0.25 * normalizedY`) and call `geometry.computeVertexNormals()`.

### Stage 4 & 5 — PBR Materials & Procedural Canvas Textures (`material` + `surface`)
- **Ban `MeshBasicMaterial` and `MeshLambertMaterial`** on hero objects. Always use `THREE.MeshStandardMaterial` or `THREE.MeshPhysicalMaterial`.
- **Material Recipes**:
  - **Anodized Aluminum / Brushed Metal**: `metalness: 0.88, roughness: 0.24`, plus a procedural 512×512 `<canvas>` directional noise texture passed to `roughnessMap` and `bumpMap` (`bumpScale: 0.004`).
  - **Optical Glass / Lens / Liquid Crystal**: `MeshPhysicalMaterial({ transmission: 0.92, ior: 1.5, thickness: 0.35, roughness: 0.05, clearcoat: 1.0 })`.
  - **Matte Industrial Polymer**: `metalness: 0.05, roughness: 0.65, clearcoat: 0.15, clearcoatRoughness: 0.4`.
  - **Car Paint / Ceramic Glaze**: `metalness: 0.2, roughness: 0.18, clearcoat: 1.0, clearcoatRoughness: 0.06`.
- **Procedural 2D Canvas Decals (`THREE.CanvasTexture`)**: Generate crisp dials, gauge markings, LED matrices, typography labels, carbon-fiber weaves, and panel seam lines on an offscreen HTML5 `<canvas>` with `anisotropy = renderer.capabilities.getMaxAnisotropy()`.

### Stage 6 — Studio Lighting & Grounding (`lighting`)
1. **IBL Environment (Mandatory for Metals/Glass)**: Without an environment map, metallic PBR materials render pitch black. Always initialize `THREE.PMREMGenerator` with `RoomEnvironment` from `three/addons/environments/RoomEnvironment.js`:
   ```javascript
   import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
   const pmremGenerator = new THREE.PMREMGenerator(renderer);
   scene.environment = pmremGenerator.fromScene(new RoomEnvironment(), 0.04).texture;
   ```
2. **Tone Mapping**: Set `renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.1;`.
3. **3-Point Rig + Contact Shadow**:
   - Warm Key `DirectionalLight` (`0xfff5e6`, intensity `2.2`, `castShadow = true`, `shadow.mapSize.set(2048, 2048)`, `shadow.bias = -0.0005`).
   - Cool Fill `DirectionalLight` (`0x9ec5ff`, intensity `0.85`) opposite the key.
   - Rim/Backlight `SpotLight` (`0xffffff`, intensity `1.8`) to carve silhouette separation against dark backgrounds.
   - Soft contact shadow plane at `y = 0` (`ShadowMaterial({ opacity: 0.28 })` or radial blurred `<canvas>` shadow decal).

---

## Part 2 — Three.js Game & Interactive Scene Architecture (`threejs-game-skills`)

When building an interactive 3D mini-game, playable hero, or 3D web experience in Vite + TypeScript + Three.js:

### 1. Clean Module Architecture
Separate concerns into 5 deterministic modules instead of a 2,000-line monolith:
- `core/Engine.ts`: `WebGLRenderer`, `PerspectiveCamera`, `Clock`, resize handler (`Math.min(window.devicePixelRatio, 2)`), fixed-timestep update loop (`dt = Math.min(clock.getDelta(), 0.1)`).
- `world/Environment.ts`: `RoomEnvironment`, sky/fog, ground plane, lighting rig, post-processing (`EffectComposer`, `UnrealBloomPass`).
- `entities/`: Self-contained classes with `mesh: THREE.Group`, `update(dt, elapsed)`, and `dispose()`.
- `input/InputManager.ts`: Unified pointer/keyboard/touch controller with damped interpolation (`THREE.MathUtils.damp(current, target, lambda, dt)` — frame-rate independent!).
- `ui/HUD.ts`: Crisp HTML/CSS overlay (`pointer-events: none` container with interactive child buttons) for score, telemetry, and controls.

### 2. The 10-Category Visual & Technical Scorecard (Target `>= 8.5 / 10`)
Before delivering any Three.js scene, grade it in headless Playwright (`1440×900`) across these 10 criteria:
1. **Silhouette Readability**: Object/character is unmistakably recognizable even as a solid black silhouette.
2. **Proportion & Scale Fidelity**: Sub-part ratios match real-world or reference anatomy (`0` squashed/stretched primitives).
3. **Geometric Richness**: Uses bevels, lathes, extrusions, and fillets (`0` sharp un-beveled `BoxGeometry` edges).
4. **Structural Connectivity**: `0` floating parts; every element has collars, bolts, seams, or recessed sockets.
5. **PBR Material Contrast**: Distinct roughness/metalness separation between metal, glass, rubber, and emissive parts.
6. **Procedural Surface Detail**: Crisp `CanvasTexture` markings, vents, or normal/bump micro-texture.
7. **Lighting & Reflections**: `RoomEnvironment` IBL active + `ACESFilmicToneMapping` + grounded contact shadow.
8. **Chirality & Orientation**: Left/right asymmetry and front/back orientation match reference 100%.
9. **Frame-Rate Independent Motion**: Uses `THREE.MathUtils.damp(a, b, lambda, dt)` (`60fps` steady, `< 100` draw calls).
10. **Console & Memory Hygiene**: `0` WebGL warnings, `0` runtime errors, proper `.dispose()` on geometries/materials/textures.
