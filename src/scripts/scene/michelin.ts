// The Michelin scene. A tire warehouse gets checked one bay at a time, then all at once.
// Then a giant tire rolls across the screen and uncovers the page behind it.
//
// The warehouse is a Blender render (see blender/render_warehouse.py). The light from each pair
// of bays is rendered separately, so the page can switch any of them on. The giant tire is live 3D.
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js'
import { createView } from './stage.ts'

// Sizes from blender/build_michelin.py
const ROLL_R = 18, PITCHES = 36, TREAD_W = 12, TREAD_DEPTH = 0.9
const BAYS = 10

/** The story, in seconds */
const BY_HAND = { from: 0.45, each: 0.6, bays: 4, clear: 2.8 }
const ALL = { from: 3.15, each: 0.1, to: 4.3 }
const ROLL = { from: 4.95, to: 6.65 }
const DURATION = 6.7
const SLOW = 150, FAST = 3.5

const clamp = (v: number) => Math.min(1, Math.max(0, v))
const smooth = (v: number) => { v = clamp(v); return v * v * (3 - 2 * v) }
/** A light coming on: a quick stutter, then steady. */
const flicker = (s: number) => (s < 0 ? 0 : s < 0.05 ? 0.7 : s < 0.1 ? 0.15 : 0.55 + 0.45 * smooth((s - 0.1) / 0.18))

export interface MichelinState {
  /** minutes to show on the counter */
  minutes: number
  automated: boolean
  /** how much of the page is uncovered, 0 to 1 from the left */
  uncovered: number
  /** the tire's leading edge, 0 to 1 from the left */
  front: number
}

export interface Warehouse {
  /** the unlit picture, and the sheet of lights */
  picture: string
  lights: string
}
export interface MichelinFiles {
  tread: string | ArrayBuffer
  wide: Warehouse
  tall: Warehouse
}

/** How each shape's picture is laid out: proportions, and columns in its sheet of lights */
const SHAPES = { wide: { aspect: 16 / 9, columns: 2 }, tall: { aspect: 9 / 16, columns: 5 } }

export async function createMichelin(canvas: HTMLCanvasElement, files: MichelinFiles, tell: (s: MichelinState) => void) {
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
    picture: { value: null as THREE.Texture | null },
    lights: { value: null as THREE.Texture | null },
    columns: { value: 2 },
    cover: { value: new THREE.Vector2(1, 1) },
    zoom: { value: 1 },
    front: { value: -1 },
    on: { value: Array.from({ length: BAYS }, () => new THREE.Vector2()) },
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
      uniform sampler2D picture, lights;
      uniform vec2 cover;
      uniform float columns, zoom, front;
      uniform vec2 on[${BAYS}];
      void main() {
        // Fill the screen, creeping toward the far end of the aisle
        vec2 end = vec2(0.5, 0.68);
        // On short, wide windows, lose floor rather than the checks along the top
        vec2 p = vec2((at.x - 0.5) * cover.x + 0.5, at.y * cover.y + (1.0 - cover.y) * 0.94);
        p = (p - end) / zoom + end;
        vec3 color = texture2D(picture, p).rgb;
        vec3 spill = vec3(0.0);
        float right = smoothstep(0.46, 0.54, p.x);
        float rows = ${BAYS}.0 / columns;
        for (int i = 0; i < ${BAYS}; i++) {
          float strength = mix(on[i].x, on[i].y, right);
          float n = float(i);
          vec2 cell = vec2(mod(n, columns), rows - 1.0 - floor(n / columns));
          spill += strength * texture2D(lights, (cell + clamp(p, 0.002, 0.998)) / vec2(columns, rows)).rgb;
        }
        color += spill * vec3(0.62, 0.8, 0.42);
        // Keep the floor dark enough to read white text on
        color *= mix(0.34, 1.0, smoothstep(0.0, 0.42, at.y));
        // Shade ahead of the tire
        color *= mix(0.25, 1.0, smoothstep(0.0, 0.22, at.x - front));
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
    if (!loaded.has(next)) loaded.set(next, Promise.all([picture(files[next].picture), picture(files[next].lights)]))
    const [base, lights] = await loaded.get(next)!
    if (shape !== next) return // the window changed shape again while loading
    uniforms.picture.value = base
    uniforms.lights.value = lights
    uniforms.columns.value = SHAPES[next].columns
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
    uniforms.on.value.forEach((side, i) => {
      const lit = (n: number) => {
        // By hand: near left, near right, next left, and so on. Then every bay, front to back.
        const manual = n < BY_HAND.bays ? flicker(time - BY_HAND.from - n * BY_HAND.each) * (1 - smooth((time - BY_HAND.clear) / 0.2)) : 0
        return Math.max(manual, flicker(time - ALL.from - i * ALL.each))
      }
      side.set(lit(i * 2), lit(i * 2 + 1))
    })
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
    tell({
      minutes: SLOW * (FAST / SLOW) ** clamp((time - ALL.from) / (ALL.to - ALL.from)),
      automated: time >= ALL.from - 0.1,
      uncovered: time >= DURATION ? 1 : rolling ? clamp(edge(-1, ROLL_R - 0.25)) : 0,
      front: rolling ? clamp(edge(1, ROLL_R)) : 0,
    })
  }

  function frame() {
    pose()
    // Nothing left to see once the page is uncovered.
    if (time >= DURATION || !uniforms.picture.value) return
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
