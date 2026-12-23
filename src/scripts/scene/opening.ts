// The opening scene: camera, lights, materials and drawing. The motion lives in plan.ts.
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { BuildPlan, type PileBrick } from './plan.ts'
import { ELBOW_Y, TOOL, type ToolName } from './arm.ts'
import { NAME_BOTTOM } from './letters.ts'
import type { Grasp } from './grasp.ts'
import grasps from './grasps.json'
import pile from './pile.json'

export type { ToolName }
export type LookName = 'classic' | 'workshop' | 'mono'

interface Look {
  plate: string
  letters: string[]
  loose: string[]
  shell: string
  dark: string
  accent: string
  key: number
  fill: number
}

const LOOKS: Record<LookName, Look> = {
  classic: {
    plate: '#b4bcc1',
    letters: ['#c4120e', '#0a4aa3', '#f2a900', '#0f7a35', '#ea5504', '#0a4aa3', '#f2a900', '#c4120e', '#0f7a35', '#ea5504', '#0a4aa3', '#c4120e'],
    loose: ['#c4120e', '#0a4aa3', '#f2a900', '#0f7a35', '#ea5504', '#f3f1ea'],
    shell: '#c9cdd1', dark: '#1b1d20', accent: '#ea5504', key: 2.5, fill: 0.36,
  },
  workshop: {
    plate: '#3a4247',
    letters: ['#f1eee4'],
    loose: ['#f1eee4', '#f1eee4', '#f1eee4', '#ff5a1f', '#59636a'],
    shell: '#cdd1d4', dark: '#121416', accent: '#ff5a1f', key: 3.2, fill: 0.5,
  },
  mono: {
    plate: '#c23a1f',
    letters: ['#f2603c'],
    loose: ['#de4c2b', '#c23a1f'],
    shell: '#d6d3cf', dark: '#1d1816', accent: '#e4482a', key: 2.6, fill: 0.34,
  },
}

const FOV = 26
const NAME_HALF = 29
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

export async function createOpening(canvas: HTMLCanvasElement, look: LookName, tool: ToolName, source: string | ArrayBuffer) {
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
  const model = (await (typeof source === 'string' ? loader.loadAsync(source) : loader.parseAsync(source, ''))).scene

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
  const root = new THREE.Group()
  scene.add(root)

  // Materials, shared by name with the Blender file
  const plastic = new THREE.MeshStandardMaterial({ roughness: 0.36, vertexColors: true })
  const plateMat = new THREE.MeshStandardMaterial({ roughness: 0.42, vertexColors: true })
  const groundMat = new THREE.MeshStandardMaterial({ roughness: 0.42 })
  const parts: Record<string, THREE.MeshStandardMaterial> = {}
  const geometry: Record<string, THREE.BufferGeometry> = {}
  model.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return
    const m = o.material as THREE.MeshStandardMaterial
    m.vertexColors = true
    parts[m.name] = m
    o.material = parts[m.name]
    o.castShadow = o.receiveShadow = true
    // Compressed files store a scale on the mesh, so fold it into the shape.
    if (o.name.startsWith('brick_') || o.name.startsWith('plate_')) {
      o.updateWorldMatrix(true, false)
      geometry[o.name] = unpack(o.geometry).applyMatrix4(o.matrixWorld)
    }
  })
  const part = (name: string) => {
    const p = model.getObjectByName(name)
    if (!p) throw new Error(`opening.glb has no part called ${name}`)
    const holder = new THREE.Group()
    holder.add(p.clone())
    return holder
  }

  // Baseplate
  const plate = new THREE.Mesh(new THREE.PlaneGeometry(600, 600).rotateX(-Math.PI / 2), groundMat)
  plate.receiveShadow = true
  root.add(plate)
  let studs: THREE.InstancedMesh | null = null

  let plan = new BuildPlan(pile as PileBrick[], grasps as Grasp[], -22)
  let moving: { mesh: THREE.InstancedMesh; index: number }[] = []
  const pileMeshes: THREE.InstancedMesh[] = []
  const mat4 = new THREE.Matrix4()
  const color = new THREE.Color()

  function layBricks(pileZ: number) {
    pileMeshes.splice(0).forEach((m) => { root.remove(m); m.dispose() })
    plan = new BuildPlan(pile as PileBrick[], grasps as Grasp[], pileZ)
    moving = []
    for (const type of ['brick_2x2', 'brick_2x4', 'brick_2x6']) {
      const mine = plan.moves.filter((m) => m.grasp.slot.type === type)
      const rest = plan.loose.filter((b) => b.t === type)
      const mesh = new THREE.InstancedMesh(geometry[type], plastic, mine.length + rest.length)
      mesh.castShadow = mesh.receiveShadow = true
      mesh.frustumCulled = false
      plan.moves.forEach((m, i) => {
        if (m.grasp.slot.type === type) moving[i] = { mesh, index: mine.indexOf(m) }
      })
      rest.forEach((b, i) => mesh.setMatrixAt(mine.length + i, mat4.compose(
        new THREE.Vector3(b.p[0], b.p[1], b.p[2] + pileZ),
        new THREE.Quaternion(...(b.q as [number, number, number, number])),
        new THREE.Vector3(1, 1, 1))))
      pileMeshes.push(mesh)
      root.add(mesh)
    }
    paint()
  }

  function paint() {
    const l = LOOKS[look]
    plateMat.color.set(l.plate)
    groundMat.color.set(l.plate)
    parts.shell?.color.set(l.shell)
    parts.dark?.color.set(l.dark)
    parts.accent?.color.set(l.accent)
    key.intensity = l.key
    scene.environmentIntensity = l.fill
    scene.background = new THREE.Color(l.plate)
    plan.moves.forEach((m, i) => {
      const { mesh, index } = moving[i]
      mesh.setColorAt(index, color.set(l.letters[m.grasp.slot.letter % l.letters.length]))
    })
    pileMeshes.forEach((mesh) => {
      const used = moving.filter((m) => m.mesh === mesh).length
      for (let i = used; i < mesh.count; i++) mesh.setColorAt(i, color.set(l.loose[(i * 7 + (i >> 2)) % l.loose.length]))
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
    })
  }

  // Arms: upper arm > forearm > tool. Each part turns around its own joint.
  const arms = [-1, 1].map((side) => {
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
    root.add(upper, fore, wrist)
    return { side, upper, fore, wrist, claw, vacuum, fingers }
  })

  let time = 0
  const drift = new THREE.Vector2()
  const mount = new THREE.Vector3()

  function pose() {
    plan.moves.forEach((m, i) => moving[i].mesh.setMatrixAt(moving[i].index, plan.brick(m, time, mat4)))
    pileMeshes.forEach((m) => { m.instanceMatrix.needsUpdate = true })
    const visible = time > 0.05 && time < plan.duration - 0.02
    for (const { side, upper, fore, wrist, claw, vacuum, fingers } of arms) {
      const a = plan.arm(side, time)
      upper.visible = fore.visible = wrist.visible = visible
      upper.position.set(side * plan.base.x, ELBOW_Y, plan.base.z)
      upper.rotation.y = a.shoulder
      upper.scale.setScalar(a.scale)
      fore.position.set(a.ex, ELBOW_Y, a.ez)
      fore.rotation.set(0, a.heading, -a.pitch)
      fore.scale.setScalar(a.scale)
      wrist.quaternion.copy(a.q)
      wrist.position.set(0, -TOOL, 0).applyQuaternion(a.q).add(mount.set(a.wx, a.wy, a.wz))
      claw.visible = tool === 'claw'
      vacuum.visible = tool === 'vacuum'
      fingers.forEach((f) => { f.rotation.x = -a.open })
    }
  }

  function render() {
    key.position.copy(LIGHT)
    key.position.x += drift.x * 18
    key.position.z += drift.y * 18
    key.position.add(key.target.position)
    renderer.render(scene, camera)
  }

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight
    if (!w || !h) return
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    // Fit the name across the screen, or name plus pile down it, whichever needs more room.
    const viewH = Math.max((NAME_HALF * 2) / camera.aspect, 52)
    const viewW = viewH * camera.aspect
    const tall = viewH > 60
    // The pile sits against the top edge. On tall screens it moves closer to centre with the name.
    const top = tall ? -38 : -30
    const pileZ = tall ? -26 : -22
    const dist = viewH / 2 / Math.tan(THREE.MathUtils.degToRad(FOV / 2))
    camera.position.set(0, dist, top + viewH / 2)
    camera.up.set(0, 0, -1)
    camera.lookAt(0, 0, top + viewH / 2)
    camera.updateProjectionMatrix()

    layBricks(pileZ)
    plan.setTool(tool)
    plan.setView(viewW / 2)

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

    key.target.position.set(0, 0, (top + NAME_BOTTOM) / 2 + 2)
    // Fit the shadow area to exactly what is on screen, as seen from the light.
    const cam = key.shadow.camera
    const eye = new THREE.Matrix4().lookAt(LIGHT, new THREE.Vector3(), new THREE.Vector3(0, 1, 0)).invert()
    const box = new THREE.Box3()
    for (const x of [-viewW / 2 - 2, viewW / 2 + 2]) for (const z of [top - 2, top + viewH + 2]) for (const y of [0, 14]) {
      box.expandByPoint(new THREE.Vector3(x, y, z).sub(key.target.position).applyMatrix4(eye))
    }
    Object.assign(cam, { left: box.min.x, right: box.max.x, bottom: box.min.y, top: box.max.y, near: 1, far: 220 })
    cam.updateProjectionMatrix()
    pose()
    render()
  }

  resize()
  return {
    /** Draw the scene at t seconds. */
    seek(t: number) { time = Math.min(plan.duration, Math.max(0, t)); pose(); render() },
    /** Nudge the light, with x and y from -1 to 1. */
    light(x: number, y: number) { drift.set(x, y); render() },
    setLook(l: LookName) { look = l; paint(); render() },
    setTool(t: ToolName) { tool = t; plan.setTool(t); pose(); render() },
    resize,
    duration: () => plan.duration,
  }
}
