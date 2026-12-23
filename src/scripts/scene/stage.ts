// What every scene shares: the renderer, lights, brick plate, models and robot arm.
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { TOOL, type Rig, type ToolName } from './arm.ts'
import { LOOKS, type LookName } from './looks.ts'

const FOV = 26
const LIGHT = new THREE.Vector3(-72, 64, -56)

/** Compressed models store small whole numbers. Turn them back into floats before reshaping them. */
function unpack(source: THREE.BufferGeometry) {
  const g = source.clone()
  for (const [name, a] of Object.entries(g.attributes)) {
    const out = new Float32Array(a.count * a.itemSize)
    for (let i = 0; i < a.count; i++) for (let k = 0; k < a.itemSize; k++) out[i * a.itemSize + k] = a.getComponent(i, k)
    g.setAttribute(name, new THREE.BufferAttribute(out, a.itemSize))
  }
  return g
}

/** A renderer with studio lighting, for looking straight down at a scene. */
export function createView(canvas: HTMLCanvasElement) {
  const small = Math.min(window.innerWidth, window.innerHeight) < 600
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = THREE.PCFShadowMap
  renderer.toneMapping = THREE.NeutralToneMapping

  const scene = new THREE.Scene()
  const pmrem = new THREE.PMREMGenerator(renderer)
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.05).texture
  pmrem.dispose()
  // Turn the studio so its bright ceiling isn't mirrored straight back at an overhead camera.
  scene.environmentRotation.set(Math.PI * 0.42, 0, 0.5)

  const key = new THREE.DirectionalLight('#fff4e6', 3)
  key.castShadow = true
  key.shadow.mapSize.setScalar(small ? 2048 : 4096)
  key.shadow.radius = 3
  key.shadow.bias = -0.0004
  key.shadow.normalBias = 0.03
  scene.add(key, key.target)

  const camera = new THREE.PerspectiveCamera(FOV, 1, 10, 600)
  /** Match the canvas to its size on the page. Returns false if it isn't showing. */
  function fit() {
    const w = canvas.clientWidth, h = canvas.clientHeight
    if (!w || !h) return false
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    return true
  }

  /** Look down so viewH studs fit the screen's height, starting from `top`. */
  function look(viewH: number, top: number) {
    const dist = viewH / 2 / Math.tan(THREE.MathUtils.degToRad(FOV / 2))
    camera.position.set(0, dist, top + viewH / 2)
    camera.up.set(0, 0, -1)
    camera.lookAt(0, 0, top + viewH / 2)
    camera.updateProjectionMatrix()
  }

  /** Light a view, aiming at aimZ, with shadows fitted to exactly what is on screen. */
  function light(viewH: number, top: number, aimZ: number) {
    const viewW = viewH * camera.aspect
    key.target.position.set(0, 0, aimZ)
    // Fit the shadow area to exactly what is on screen, as seen from the light.
    const cam = key.shadow.camera
    const eye = new THREE.Matrix4().lookAt(LIGHT, new THREE.Vector3(), new THREE.Vector3(0, 1, 0)).invert()
    const box = new THREE.Box3()
    for (const x of [-viewW / 2 - 2, viewW / 2 + 2]) for (const z of [top - 2, top + viewH + 2]) for (const y of [0, 34]) {
      box.expandByPoint(new THREE.Vector3(x, y, z).sub(key.target.position).applyMatrix4(eye))
    }
    Object.assign(cam, { left: box.min.x, right: box.max.x, bottom: box.min.y, top: box.max.y, near: 1, far: 220 })
    cam.updateProjectionMatrix()
  }

  function render(drift?: THREE.Vector2) {
    key.position.copy(LIGHT)
    if (drift) {
      key.position.x += drift.x * 18
      key.position.z += drift.y * 18
    }
    key.position.add(key.target.position)
    renderer.render(scene, camera)
  }

  return { renderer, scene, camera, key, fit, look, light, render }
}

/** Everything needed to draw an arm in one position. */
export interface ArmPose {
  rig: Rig
  /** hidden end of the upper arm, and its angle */
  sx: number; sz: number; shoulder: number
  ex: number; ez: number; heading: number; pitch: number
  wx: number; wy: number; wz: number
  q: THREE.Quaternion
  /** how far the fingers swing out, radians */
  open: number
}

export interface Frame {
  /** height of the view, in studs, and the edge of the plate at the top of the screen */
  viewH: number
  top: number
  /** how far down the light is aimed */
  aimZ: number
}

export type Stage = Awaited<ReturnType<typeof createStage>>

export async function createStage(canvas: HTMLCanvasElement, look: LookName, sources: (string | ArrayBuffer)[]) {
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
  const models = await Promise.all(sources.map(async (source) =>
    (await (typeof source === 'string' ? loader.loadAsync(source) : loader.parseAsync(source, ''))).scene))

  const view = createView(canvas)
  const { scene, camera, key } = view
  const root = new THREE.Group()
  scene.add(root)

  // Materials, shared by name with the Blender file
  const plastic = new THREE.MeshStandardMaterial({ roughness: 0.36, vertexColors: true })
  const plateMat = new THREE.MeshStandardMaterial({ roughness: 0.42, vertexColors: true })
  const groundMat = new THREE.MeshStandardMaterial({ roughness: 0.42 })
  const parts: Record<string, THREE.MeshStandardMaterial> = {}
  const geometry: Record<string, THREE.BufferGeometry> = {}
  for (const model of models) model.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return
    const m = o.material as THREE.MeshStandardMaterial
    m.vertexColors = true
    // Files that share a material name share the material.
    parts[m.name] ??= m
    o.material = parts[m.name]
    o.castShadow = o.receiveShadow = true
    // Compressed files store a scale on the mesh, so fold it into the shape.
    if (!/^(arm|tool|claw)_/.test(o.name)) {
      o.updateWorldMatrix(true, false)
      geometry[o.name] = unpack(o.geometry).applyMatrix4(o.matrixWorld)
    }
  })
  const part = (name: string) => {
    const p = models.map((m) => m.getObjectByName(name)).find(Boolean)
    if (!p) throw new Error(`No model has a part called ${name}`)
    const holder = new THREE.Group()
    holder.add(p.clone())
    return holder
  }

  // Baseplate
  const plate = new THREE.Mesh(new THREE.PlaneGeometry(600, 600).rotateX(-Math.PI / 2), groundMat)
  plate.receiveShadow = true
  root.add(plate)
  let studs: THREE.InstancedMesh | null = null

  const mat4 = new THREE.Matrix4()
  const drift = new THREE.Vector2()
  const mount = new THREE.Vector3()

  function paint(name: LookName) {
    const l = LOOKS[name]
    plateMat.color.set(l.plate)
    groundMat.color.set(l.plate)
    parts.shell?.color.set(l.shell)
    parts.dark?.color.set(l.dark)
    parts.accent?.color.set(l.accent)
    key.intensity = l.key
    scene.environmentIntensity = l.fill
    scene.background = new THREE.Color(l.plate)
  }

  /** An arm: upper arm > forearm > tool. Each part turns around its own joint. */
  function createArm() {
    const upper = part('arm_upper'), fore = part('arm_fore'), wrist = new THREE.Group()
    fore.rotation.order = 'YZX'
    const claw = part('tool_claw'), vacuum = part('tool_vacuum')
    const fingers = [0, Math.PI].map((turn) => {
      const mount = new THREE.Group(), finger = part('claw_finger')
      mount.rotation.y = turn
      finger.position.set(0, 5.6, 1.9)
      mount.add(finger)
      claw.add(mount)
      return finger
    })
    wrist.add(claw, vacuum)
    const group = new THREE.Group().add(upper, fore, wrist)
    root.add(group)
    return {
      group,
      hide() { upper.visible = fore.visible = wrist.visible = false },
      set(a: ArmPose, tool: ToolName) {
        upper.visible = fore.visible = wrist.visible = true
        upper.position.set(a.sx, a.rig.elbowY, a.sz)
        upper.rotation.y = a.shoulder
        upper.scale.setScalar(a.rig.scale)
        fore.position.set(a.ex, a.rig.elbowY, a.ez)
        fore.rotation.set(0, a.heading, -a.pitch)
        fore.scale.setScalar(a.rig.scale)
        wrist.quaternion.copy(a.q)
        wrist.position.set(0, -TOOL, 0).applyQuaternion(a.q).add(mount.set(a.wx, a.wy, a.wz))
        claw.visible = tool === 'claw'
        vacuum.visible = tool === 'vacuum'
        fingers.forEach((f) => { f.rotation.x = -a.open })
      },
    }
  }

  /** Point the camera and lights at a new frame, and lay the studs it can see. */
  function setFrame({ viewH, top, aimZ }: Frame) {
    const viewW = viewH * camera.aspect
    view.look(viewH, top)

    // Studs only where the camera can see them
    const cols = Math.ceil(viewW / 2) + 2
    const z0 = Math.floor(top) - 2, z1 = Math.ceil(top + viewH) + 2
    if (studs) { root.remove(studs); studs.dispose() }
    studs = new THREE.InstancedMesh(geometry.plate_stud, plateMat, cols * 2 * (z1 - z0))
    let i = 0
    for (let x = -cols; x < cols; x++) for (let z = z0; z < z1; z++) studs.setMatrixAt(i++, mat4.makeTranslation(x + 0.5, 0, z))
    studs.castShadow = studs.receiveShadow = true
    studs.frustumCulled = false
    root.add(studs)

    view.light(viewH, top, aimZ)
  }

  paint(look)
  return {
    scene, root, camera, plastic, parts, geometry, createArm, paint, setFrame, drift,
    fit: view.fit,
    render: () => view.render(drift),
  }
}
