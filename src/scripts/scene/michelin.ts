// The Michelin scene. The lamps in a dark tire warehouse come on bay by bay as each one is
// checked. Then a giant tire rolls across the screen and uncovers the page behind it.
//
// The warehouse is a Blender render (see blender/render_warehouse.py). The light from each group
// of lamps is rendered separately, so the page can switch any of them on. The giant tire is live 3D.
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js'
import { createView } from './stage.ts'

// Sizes from blender/build_michelin.py
const ROLL_R = 18, PITCHES = 36, TREAD_W = 12, TREAD_DEPTH = 0.9

/** When each group of lamps comes on, in seconds, in the order of GROUPS in render_warehouse.py */
const ON = [
  0.35, 0.95, 1.55, 2.15, // the first bays, one at a time
  2.9, 2.98, 3.06, 3.14, 3.24, 3.36, 3.5, // the rest of the main aisle, front to back
  2.94, 3.06, 3.18, 3.32, 3.48, // the side aisles, front to back
]
const FADE = 0.28
/** from blender/pack_warehouse.py */
const LIFT = '2.6'
const ROLL = { from: 4.45, to: 6.15 }
const DURATION = 6.2

const clamp = (v: number) => Math.min(1, Math.max(0, v))
const smooth = (v: number) => { v = clamp(v); return v * v * (3 - 2 * v) }

export interface Warehouse {
  /** every lamp off, every lamp on, where the painted checks are, and the sheet showing the light from each group */
  dark: string
  full: string
  ticks: string
  lights: string
}
export interface MichelinFiles {
  tread: string | ArrayBuffer
  wide: Warehouse
  tall: Warehouse
}

/** Each shape's proportions, columns in its sheet of lights, and how high up the aisle's far end is */
const SHAPES = { wide: { aspect: 16 / 9, columns: 4, end: 0.637 }, tall: { aspect: 9 / 16, columns: 8, end: 0.549 } }

/** `uncover` is told how much of the page is showing, 0 to 1 from the left. */
export async function createMichelin(canvas: HTMLCanvasElement, files: MichelinFiles, uncover: (amount: number) => void) {
  const view = createView(canvas)
  const { renderer, scene, camera, key } = view
  renderer.autoClear = false
  key.intensity = 3.2
  scene.environmentIntensity = 0.5

  // The warehouse, drawn behind everything
  const picture = async (url: string) => {
    const t = await new THREE.TextureLoader().loadAsync(url)
    t.colorSpace = THREE.SRGBColorSpace
    t.generateMipmaps = false
    t.minFilter = THREE.LinearFilter
    return t
  }
  const uniforms = {
    dark: { value: null as THREE.Texture | null },
    full: { value: null as THREE.Texture | null },
    ticks: { value: null as THREE.Texture | null },
    lights: { value: null as THREE.Texture | null },
    columns: { value: 4 },
    cover: { value: new THREE.Vector2(1, 1) },
    zoom: { value: 1 },
    end: { value: 0.6 },
    front: { value: -1 },
    on: { value: ON.map(() => 0) },
  }
  const room = new THREE.Scene()
  const flat = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1)
  room.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
    uniforms,
    depthTest: false,
    depthWrite: false,
    vertexShader: 'varying vec2 at; void main() { at = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
    fragmentShader: `
      varying vec2 at;
      uniform sampler2D dark, full, ticks, lights;
      uniform vec2 cover;
      uniform float columns, zoom, end, front;
      uniform float on[${ON.length}];
      void main() {
        // Fill the screen, creeping toward the far end of the aisle.
        // On short, wide windows, lose floor rather than ceiling.
        vec2 goal = vec2(0.5, end);
        vec2 p = vec2((at.x - 0.5) * cover.x + 0.5, at.y * cover.y + (1.0 - cover.y) * 0.6);
        p = (p - goal) / zoom + goal;
        vec3 off = texture2D(dark, p).rgb;
        vec3 all = texture2D(full, p).rgb;
        float rows = ${ON.length}.0 / columns;
        vec3 lit = vec3(0.0), total = vec3(0.002);
        for (int i = 0; i < ${ON.length}; i++) {
          float n = float(i);
          vec2 cell = vec2(mod(n, columns), rows - 1.0 - floor(n / columns));
          vec3 light = texture2D(lights, (cell + clamp(p, 0.002, 0.998)) / vec2(columns, rows)).rgb;
          lit += on[i] * light;
          total += light;
        }
        // The light sheets are small, so they only say what share of the light is on.
        // The sharp detail comes from the full picture.
        vec3 share = clamp(lit / total, 0.0, 1.0);
        // A sign stays blank until its own lamp is on, whatever light spills over from the others
        float own = smoothstep(0.35, 0.8, share.g);
        vec3 gain = share * mix(1.0, mix(0.17, 1.0, own), texture2D(ticks, p).g);
        // The dark picture is stored brighter than it was rendered. That suits the start, where
        // the shelves should just be visible, and fades back to the real level as lamps come on.
        vec3 real = off / ${LIFT};
        // Hold the skylights down to dusk, so the eye goes to the lamps
        vec3 dusk = off / (1.0 + off * vec3(4.6, 3.6, 2.8));
        vec3 color = mix(dusk, real, share.g) + max(all - real, 0.0) * gain;
        // Shade ahead of the tire
        color *= mix(0.25, 1.0, smoothstep(0.0, 0.22, at.x - front));
        // Film-like response, so bright lamps roll off softly
        color = clamp(color * (2.51 * color + 0.03) / (color * (2.43 * color + 0.59) + 0.14), 0.0, 1.0);
        gl_FragColor = vec4(color, 1.0);
        #include <colorspace_fragment>
      }`,
  })))
  room.children[0].frustumCulled = false

  const loaded = new Map<string, Promise<THREE.Texture[]>>()
  let shape: keyof typeof SHAPES | null = null
  async function choose(next: keyof typeof SHAPES) {
    if (shape === next) return
    shape = next
    if (!loaded.has(next)) loaded.set(next, Promise.all([files[next].dark, files[next].full, files[next].ticks, files[next].lights].map(picture)))
    const [dark, full, ticks, lights] = await loaded.get(next)!
    if (shape !== next) return // the window changed shape again while loading
    uniforms.dark.value = dark
    uniforms.full.value = full
    uniforms.ticks.value = ticks
    uniforms.lights.value = lights
    uniforms.columns.value = SHAPES[next].columns
    uniforms.end.value = SHAPES[next].end
    frame()
  }

  // The giant tire: a dark core wrapped in tread
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
  const model = (await (typeof files.tread === 'string' ? loader.loadAsync(files.tread) : loader.parseAsync(files.tread, ''))).scene
  const block = model.getObjectByName('tread') as THREE.Mesh
  block.updateWorldMatrix(true, false)
  const rubber = block.material as THREE.MeshStandardMaterial
  rubber.color.set('#24272a')
  rubber.roughness = 0.62
  rubber.vertexColors = true
  const roller = new THREE.Group()
  scene.add(roller)
  const core = new THREE.Mesh(
    new THREE.CylinderGeometry(ROLL_R - TREAD_DEPTH, ROLL_R - TREAD_DEPTH, 1, 72).rotateX(Math.PI / 2),
    new THREE.MeshStandardMaterial({ color: '#0d0f10', roughness: 0.9 }))
  core.receiveShadow = true
  roller.add(core)
  let tread: THREE.InstancedMesh | null = null

  let time = 0
  let half = 46

  function pose() {
    ON.forEach((from, i) => { uniforms.on.value[i] = smooth((time - from) / FADE) })
    uniforms.zoom.value = 1.02 + 0.07 * smooth(time / DURATION)

    // The tire rolls along the screen, not the floor: the tread facing us stays put as it passes.
    const from = -half - ROLL_R * 1.5, to = half + ROLL_R * 2.1
    const x = from + (to - from) * clamp((time - ROLL.from) / (ROLL.to - ROLL.from))
    const rolling = time > ROLL.from
    roller.visible = rolling
    roller.position.set(x, ROLL_R, camera.position.z)
    roller.rotation.z = (x - from) / ROLL_R

    // Both edges of the tire, as the camera sees them. The page shows up to the left one.
    const h = camera.position.y
    const middle = Math.atan2(x, h - ROLL_R), away = Math.hypot(x, h - ROLL_R)
    const edge = (side: number, radius: number) => (h * Math.tan(middle + side * Math.asin(radius / away))) / half / 2 + 0.5
    uniforms.front.value = rolling ? edge(1, ROLL_R) : -1
    uncover(time >= DURATION ? 1 : rolling ? clamp(edge(-1, ROLL_R - 0.25)) : 0)
  }

  function frame() {
    pose()
    // Nothing left to see once the page is uncovered.
    if (time >= DURATION || !uniforms.full.value) return
    renderer.clear()
    renderer.render(room, flat)
    if (roller.visible) view.render()
  }

  function resize() {
    if (!view.fit()) return Promise.resolve()
    const next = camera.aspect > 1 ? 'wide' : 'tall'
    const ratio = camera.aspect / SHAPES[next].aspect
    uniforms.cover.value.set(Math.min(1, ratio), Math.min(1, 1 / ratio))

    // The tire always fills the screen from top to bottom.
    const viewH = Math.max(50, 47 / camera.aspect)
    half = (viewH * camera.aspect) / 2
    view.look(viewH, -viewH / 2)
    view.light(viewH, -viewH / 2, 0)
    const length = 2 * Math.ceil((viewH + 8) / TREAD_W / 2) * TREAD_W
    core.scale.z = length
    if (tread) { roller.remove(tread); tread.dispose() }
    tread = new THREE.InstancedMesh(block.geometry, rubber, PITCHES * (length / TREAD_W))
    const place = new THREE.Matrix4()
    let i = 0
    for (let k = 0; k < PITCHES; k++) for (let z = -length / 2 + TREAD_W / 2; z < length / 2; z += TREAD_W) {
      tread.setMatrixAt(i++, place.makeRotationZ((k / PITCHES) * Math.PI * 2)
        .multiply(new THREE.Matrix4().makeTranslation(0, ROLL_R - TREAD_DEPTH, z)).multiply(block.matrixWorld))
    }
    tread.castShadow = tread.receiveShadow = true
    tread.frustumCulled = false
    roller.add(tread)
    frame()
    return choose(next)
  }

  await resize()
  return {
    seek(t: number) { time = Math.min(DURATION, Math.max(0, t)); frame() },
    duration: () => DURATION,
    resize,
  }
}
