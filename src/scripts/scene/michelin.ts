// The Michelin scene: a tire warehouse gets checked one tire at a time, then all at once.
// Then a giant tire rolls across the screen and uncovers the page behind it.
import * as THREE from 'three'
import { TOOL, UPPER, blend, locate, solve, type Pose, type Rig } from './arm.ts'
import { LOOKS, MICHELIN, type LookName } from './looks.ts'
import { createStage, type ArmPose } from './stage.ts'

// Sizes from blender/build_michelin.py
const ROLL_R = 18, PITCHES = 36, TREAD_W = 12, TREAD_DEPTH = 0.9

const COLS = 5, ROWS = 3, CELL_X = 8, CELL_Z = 10
/** the slot the arm fills: column, row */
const LAST = { c: 3, r: 2 }

/** The story, in seconds */
const CRAWL = { from: 0.5, each: 0.42, to: 2.65 }
const SWEEP = { from: 3.05, to: 4.35 }
const ROLL = { from: 5.05, to: 7.6 }
const DURATION = 7.7
const BY_HAND = 150, AUTOMATED = 3.5

const clamp = (v: number) => Math.min(1, Math.max(0, v))
const smooth = (v: number) => { v = clamp(v); return v * v * v * (v * (v * 6 - 15) + 10) }
const mix = (a: number, b: number, t: number) => a + (b - a) * t
const slot = (c: number, r: number) => ({ x: (c - (COLS - 1) / 2) * CELL_X, z: (r - (ROWS - 1) / 2) * CELL_Z })

export interface MichelinState {
  /** minutes to show on the counter */
  minutes: number
  automated: boolean
  /** how much of the page is uncovered, 0 to 1 from the left */
  uncovered: number
  /** the tire's leading edge, 0 to 1 from the left */
  front: number
}

export async function createMichelin(canvas: HTMLCanvasElement, look: LookName, sources: (string | ArrayBuffer)[], tell: (s: MichelinState) => void) {
  const stage = await createStage(canvas, look, sources)
  const { root, camera, geometry, parts, plastic } = stage
  const mat4 = new THREE.Matrix4()
  const color = new THREE.Color()

  // Everything in the warehouse moves together when the window changes shape.
  const store = new THREE.Group()
  root.add(store)
  parts.rubber.color.set(MICHELIN.rubber)
  parts.rubber.roughness = 0.62

  // Racks: posts with beams between them
  const racks: { type: string; x: number; y: number; z: number; color: string }[] = []
  for (let line = 0; line <= ROWS; line++) {
    const z = (line - ROWS / 2) * CELL_Z
    for (let c = 0; c <= COLS; c++) {
      for (let y = 0; y < 3; y++) racks.push({ type: 'brick_2x2', x: (c - COLS / 2) * CELL_X, y: y * 1.2, z, color: MICHELIN.post })
    }
    for (let c = 0; c < COLS; c++) {
      for (let y = 0; y < 2; y++) racks.push({ type: 'brick_2x6', x: slot(c, 0).x, y: y * 1.2, z, color: MICHELIN.beam })
    }
  }
  for (const type of ['brick_2x2', 'brick_2x6']) {
    const mine = racks.filter((b) => b.type === type)
    const mesh = new THREE.InstancedMesh(geometry[type], plastic, mine.length)
    mine.forEach((b, i) => {
      mesh.setMatrixAt(i, mat4.makeTranslation(b.x, b.y, b.z))
      mesh.setColorAt(i, color.set(b.color))
    })
    mesh.castShadow = mesh.receiveShadow = true
    store.add(mesh)
  }

  // Tires, each with a status light in the middle and a soft glow above it
  const cells = Array.from({ length: COLS * ROWS }, (_, i) => ({ c: i % COLS, r: Math.floor(i / COLS), ...slot(i % COLS, Math.floor(i / COLS)) }))
  const last = cells.findIndex((s) => s.c === LAST.c && s.r === LAST.r)
  const tires = new THREE.InstancedMesh(geometry.tire, parts.rubber, cells.length)
  tires.castShadow = tires.receiveShadow = true
  tires.frustumCulled = false
  const lamps = new THREE.InstancedMesh(new THREE.CylinderGeometry(1.2, 1.3, 0.3, 32).translate(0, 0.25, 0), new THREE.MeshBasicMaterial({ toneMapped: false }), cells.length)
  const glows = new THREE.InstancedMesh(new THREE.PlaneGeometry(13, 13).rotateX(-Math.PI / 2),
    new THREE.MeshBasicMaterial({ map: fade('radial'), blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, toneMapped: false }), cells.length)
  cells.forEach((s, i) => {
    tires.setMatrixAt(i, mat4.makeRotationY(i * 1.7).setPosition(s.x, 0.22, s.z))
    lamps.setMatrixAt(i, mat4.makeTranslation(s.x, 0, s.z))
    glows.setMatrixAt(i, mat4.makeTranslation(s.x, 4, s.z))
  })
  store.add(tires, lamps, glows)

  // The scan: a bright line with light spilling either side
  const beamMat = new THREE.MeshBasicMaterial({ map: fade('line'), color: MICHELIN.scan, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, toneMapped: false })
  const beam = new THREE.Mesh(new THREE.PlaneGeometry(11, ROWS * CELL_Z + 14).rotateX(-Math.PI / 2), beamMat)
  beam.position.y = 5
  store.add(beam)

  // The giant tire: a dark core wrapped in tread
  const roller = new THREE.Group()
  root.add(roller)
  const core = new THREE.Mesh(new THREE.CylinderGeometry(ROLL_R - TREAD_DEPTH, ROLL_R - TREAD_DEPTH, 1, 72).rotateX(Math.PI / 2), new THREE.MeshStandardMaterial({ color: MICHELIN.groove, roughness: 0.9 }))
  core.castShadow = true
  roller.add(core)
  let tread: THREE.InstancedMesh | null = null

  // One arm, coming in from the right
  const arm = stage.createArm()
  const rig: Rig = { side: 1, baseX: slot(LAST.c, 0).x + 36, baseZ: -8, elbowY: 27, scale: 1 }
  const lean = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), 0.2)
  const toolAt = (heading: number) => new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), heading).multiply(lean)
  const GRIP_Y = 0.8
  interface Stop { pose: Pose; wrist: THREE.Vector3 }
  /** Arm position that puts the claw's tip at a point. The tool follows the forearm, so settle in a few steps. */
  const reach = (x: number, y: number, z: number): Stop => {
    let heading = Math.PI, wrist = new THREE.Vector3(), pose: Pose = { shoulder: 0, elbow: 0 }
    for (let i = 0; i < 12; i++) {
      wrist = new THREE.Vector3(0, TOOL, 0).applyQuaternion(toolAt(heading)).add(new THREE.Vector3(x, y, z))
      pose = solve(rig, wrist.x, wrist.y, wrist.z)
      heading = pose.shoulder + pose.elbow
    }
    return { pose, wrist }
  }
  const target = slot(LAST.c, LAST.r)
  const down = reach(target.x, 0.22 + GRIP_Y, target.z)
  const away = reach(rig.baseX - 12, 9, -40)
  let shoulderX = rig.baseX

  function armAt(t: number): ArmPose & { tip: THREE.Vector3; holding: boolean } {
    const arriving = t < 1.5
    const u = arriving ? clamp((t + 0.15) / 1.5) : clamp((t - 1.62) / 1.05)
    const [a, b] = arriving ? [away, down] : [down, away]
    const swing = arriving ? smooth(u / 0.72) : smooth((u - 0.25) / 0.75)
    const high = away.wrist.y
    const y = arriving ? mix(high, b.wrist.y, smooth((u - 0.6) / 0.4)) : mix(a.wrist.y, high, smooth(u / 0.4))
    const level = locate(rig, blend(a.pose, b.pose, swing), mix(a.wrist.y, b.wrist.y, swing))
    const pose = solve(rig, level.wx, y, level.wz)
    const at = locate(rig, pose, y)
    const q = toolAt(at.heading)
    const shoulder = Math.atan2(rig.baseZ - at.ez, at.ex - shoulderX)
    // The claw holds a tire from the inside, by pushing its fingers outward.
    const open = arriving ? 0.115 : mix(0.115, 0.02, smooth((t - 1.5) / 0.12))
    return {
      ...at, rig, shoulder, q, open, holding: arriving,
      sx: at.ex - UPPER * Math.cos(shoulder), sz: at.ez + UPPER * Math.sin(shoulder),
      tip: new THREE.Vector3(0, -TOOL, 0).applyQuaternion(q).add(new THREE.Vector3(at.wx, at.wy, at.wz)),
    }
  }

  let time = 0
  let half = 46

  /** Color of each status light, and how strongly it glows. */
  function status(i: number): [string, number] {
    const s = cells[i]
    if (time < SWEEP.from) {
      const clear = 1 - smooth((time - CRAWL.to) / 0.25)
      const turn = (time - CRAWL.from) / CRAWL.each - i
      if (turn < 0 || time >= CRAWL.to + 0.25) return [MICHELIN.off, 0]
      if (turn < 0.75) return [MICHELIN.checking, 0.55 * clear]
      return [clear > 0.5 ? MICHELIN.pass : MICHELIN.off, 0.45 * clear]
    }
    const since = (sweepX() - s.x) / 6
    if (since < 0) return [MICHELIN.off, 0]
    return [MICHELIN.pass, 0.45 + 0.55 * (1 - clamp(since))]
  }
  const sweepX = () => mix(-27, 27, (time - SWEEP.from) / (SWEEP.to - SWEEP.from))

  function pose() {
    const a = armAt(time)
    if (time < 2.68) arm.set(a, 'claw')
    else arm.hide()
    const s = cells[last]
    tires.setMatrixAt(last, a.holding
      ? mat4.makeRotationY(a.heading).setPosition(a.tip.x, a.tip.y - GRIP_Y, a.tip.z)
      : mat4.makeRotationY(down.pose.shoulder + down.pose.elbow).setPosition(s.x, 0.22, s.z))
    tires.instanceMatrix.needsUpdate = true

    cells.forEach((_, i) => {
      const [name, strength] = status(i)
      lamps.setColorAt(i, color.set(name))
      glows.setColorAt(i, color.set(name).multiplyScalar(strength))
    })
    lamps.instanceColor!.needsUpdate = glows.instanceColor!.needsUpdate = true

    const sweeping = time > SWEEP.from && time < SWEEP.to
    beam.visible = sweeping
    beam.position.x = sweepX()

    // It turns exactly as far as it travels.
    const from = -half - ROLL_R * 1.5, to = half + ROLL_R * 2.1
    const u = clamp((time - ROLL.from) / (ROLL.to - ROLL.from))
    const x = mix(from, to, u)
    roller.visible = time > ROLL.from
    roller.position.set(x, ROLL_R, camera.position.z)
    roller.rotation.z = -(x - from) / ROLL_R

    // Both edges of the tire, as the camera sees them. The page shows up to the left one.
    const h = camera.position.y
    const middle = Math.atan2(x, h - ROLL_R), away = Math.hypot(x, h - ROLL_R)
    const edge = (side: number, radius: number) => clamp((h * Math.tan(middle + side * Math.asin(radius / away))) / half / 2 + 0.5)
    const rolling = time > ROLL.from
    const p = clamp((time - SWEEP.from) / (SWEEP.to - SWEEP.from))
    tell({
      minutes: BY_HAND * (AUTOMATED / BY_HAND) ** p,
      automated: time >= SWEEP.from - 0.2,
      uncovered: time >= DURATION ? 1 : rolling ? edge(-1, ROLL_R - 0.25) : 0,
      front: rolling ? edge(1, ROLL_R) : 0,
    })
  }

  /** Where the racks sit, so the page can put its text beside or below them. */
  let layout = { wide: true, below: 0 }

  function resize() {
    if (!stage.fit()) return false
    const wide = camera.aspect > 1.5
    const viewH = wide ? 50 : Math.max(62, 47 / camera.aspect)
    // Tall screens center the racks and the counter below them together.
    const top = wide ? -25 : -16 - (viewH - 54) / 2
    half = (viewH * camera.aspect) / 2
    store.position.x = wide ? Math.min(half - 25, 17) : 0
    shoulderX = Math.max(rig.baseX, half + 12 - store.position.x)
    stage.setFrame({ viewH, top, aimZ: top + viewH / 2 })

    // Long enough that its shadow reaches past the top of the screen too
    const length = 2 * Math.ceil((viewH + 80) / TREAD_W / 2) * TREAD_W
    core.scale.z = length
    if (tread) { roller.remove(tread); tread.dispose() }
    tread = new THREE.InstancedMesh(geometry.tread, parts.rubber, PITCHES * (length / TREAD_W))
    let i = 0
    for (let k = 0; k < PITCHES; k++) for (let z = -length / 2 + TREAD_W / 2; z < length / 2; z += TREAD_W) {
      tread.setMatrixAt(i++, mat4.makeRotationZ((k / PITCHES) * Math.PI * 2).multiply(new THREE.Matrix4().makeTranslation(0, ROLL_R - TREAD_DEPTH, z)))
    }
    tread.castShadow = tread.receiveShadow = true
    tread.frustumCulled = false
    roller.add(tread)

    layout = { wide, below: (18.5 - top) / viewH }
    pose()
    stage.render()
    return true
  }

  function paint() {
    stage.paint(look)
    parts.shell.color.set(LOOKS[look].shell)
  }
  // The arm is drawn in the warehouse's space, so it lines up with the racks.
  store.add(arm.group)
  paint()
  resize()
  return {
    seek(t: number) {
      time = Math.min(DURATION, Math.max(0, t))
      pose()
      // Nothing left to see once the page is uncovered.
      if (time < DURATION) stage.render()
    },
    duration: () => DURATION,
    layout: () => layout,
    resize,
  }
}

/** Small gradient images for the glows and the scan line. */
function fade(kind: 'radial' | 'line') {
  const c = document.createElement('canvas')
  c.width = c.height = 128
  const g = c.getContext('2d')!
  const grad = kind === 'radial' ? g.createRadialGradient(64, 64, 0, 64, 64, 64) : g.createLinearGradient(0, 0, 128, 0)
  const stops: [number, number][] = kind === 'radial'
    ? [[0, 0.8], [0.25, 0.35], [0.6, 0.08], [1, 0]]
    : [[0, 0], [0.3, 0.05], [0.6, 0.22], [0.78, 0.5], [0.83, 1], [0.87, 1], [0.92, 0.2], [1, 0]]
  // Additive light, so brightness goes in the color rather than the transparency.
  stops.forEach(([at, v]) => grad.addColorStop(at, `rgb(${v * 255} ${v * 255} ${v * 255})`))
  g.fillStyle = grad
  g.fillRect(0, 0, 128, 128)
  if (kind === 'line') {
    // Soften both ends of the line
    const ends = g.createLinearGradient(0, 0, 0, 128)
    ;([[0, 0], [0.12, 255], [0.88, 255], [1, 0]] as const).forEach(([at, v]) => ends.addColorStop(at, `rgb(${v} ${v} ${v})`))
    g.globalCompositeOperation = 'multiply'
    g.fillStyle = ends
    g.fillRect(0, 0, 128, 128)
  }
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  return t
}
