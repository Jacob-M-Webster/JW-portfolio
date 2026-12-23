// Decides which brick goes where, in what order, and how it is held, so that every grab
// is one a real gripper could make. It takes a while, so blender/plan_grasps.mjs runs it ahead
// of time and the site only loads the answer:
//   - a letter is built in an order that leaves room for both fingers beside each brick
//   - only bricks with nothing resting on them leave the pile
//   - the hold on the brick is the same from pick-up to release
import { Quaternion, Vector3 } from 'three'
import { ARMS, TOOL, TOOLS, rigFor, slack, solve, type Tool } from './arm.ts'
import { nameSlots, type Slot } from './letters.ts'

/** `n` is the brick's turn to be picked, if it was laid down to be picked. */
export interface PileBrick { t: string; p: number[]; q: number[]; n?: number }

export interface Grasp {
  slot: Slot
  /** index into ARMS */
  arm: number
  /** place in this arm's queue */
  turn: number
  /** index into the pile */
  brick: number
  /** the brick's final rotation, in quarter turns */
  rest: number
  /** quarter turns from the brick's long side to the direction the tool points */
  quarter: number
  /** how far along the brick it is held */
  along: number
  /** seconds added on the way to the pile, to let another arm pass */
  wait?: number
}

const UP = new Vector3(0, 1, 0)
const QUARTER = Math.PI / 2
/** Finger space beside a brick, open, and how far a leaning finger trails behind its tip */
const FINGER = { near: 1, far: 1.72, back: 1.2, front: 0.5 }

const yaw = (a: number) => new Quaternion().setFromAxisAngle(UP, a)
const length = (type: string) => Number(type.slice(-1))
const wrap = (a: number) => Math.atan2(Math.sin(a), Math.cos(a))

/** The tool's rotation relative to the brick it holds. */
export function holdRotation(quarter: number, tool: Tool) {
  return yaw(quarter * QUARTER).multiply(new Quaternion().setFromAxisAngle(new Vector3(0, 0, 1), tool.lean))
}
/** The tool tip's position relative to the brick it holds. */
export function holdPoint(along: number, tool: Tool) {
  return new Vector3(along, tool.grip, 0)
}

type Rect = [number, number, number, number]
const slotRect = (s: Slot): Rect => {
  const l = length(s.type) / 2
  const [hx, hz] = s.vertical ? [1, l] : [l, 1]
  return [s.x - hx, s.x + hx, s.z - hz, s.z + hz]
}
const overlap = (a: Rect, b: Rect) =>
  a[0] < b[1] - 1e-3 && b[0] < a[1] - 1e-3 && a[2] < b[3] - 1e-3 && b[2] < a[3] - 1e-3

interface Hold { heading: number; along: number }

/** Every way of holding a brick, best first, that keeps both fingers clear of what's already built. */
function holds(slot: Slot, built: Slot[], ideal: number): Hold[] {
  const l = length(slot.type)
  const turn = slot.vertical ? QUARTER : 0
  const options: (Hold & { cost: number })[] = []
  const spots = Array.from({ length: (l - 2) * 4 + 1 }, (_, i) => i / 4 - (l - 2) / 2)
  for (const quarter of l === 2 ? [0, 1, 2, 3] : [0, 2]) {
    const heading = turn + quarter * QUARTER
    const dx = Math.round(Math.cos(heading)), dz = -Math.round(Math.sin(heading))
    for (const along of spots) {
      const cx = slot.x + Math.cos(turn) * along, cz = slot.z - Math.sin(turn) * along
      const fingers = [-1, 1].map((s): Rect => {
        const xs: number[] = [], zs: number[] = []
        for (const f of [-FINGER.back, FINGER.front]) for (const o of [FINGER.near, FINGER.far]) {
          xs.push(cx + dx * f - dz * o * s)
          zs.push(cz + dz * f + dx * o * s)
        }
        return [Math.min(...xs), Math.max(...xs), Math.min(...zs), Math.max(...zs)]
      })
      if (built.some((b) => fingers.some((f) => overlap(f, slotRect(b))))) continue
      options.push({ heading, along, cost: Math.abs(wrap(heading - ideal)) + Math.abs(along) * 0.15 })
    }
  }
  return options.sort((a, b) => a.cost - b.cost)
}

/** Order a letter's bricks so each can be held when its turn comes. */
function orderLetter(slots: Slot[], ideal: number) {
  const search = (left: Slot[], built: Slot[]): { slot: Slot; holds: Hold[] }[] | null => {
    if (!left.length) return []
    for (const slot of left) {
      const ways = holds(slot, built, ideal)
      if (!ways.length) continue
      const rest = search(left.filter((s) => s !== slot), [...built, slot])
      if (rest) return [{ slot, holds: ways }, ...rest]
    }
    return null
  }
  const found = search(slots, [])
  if (!found) throw new Error(`No build order leaves room for the gripper in letter ${slots[0].letter}`)
  return found
}

interface Solid { c: Vector3; q: Quaternion; inv: Quaternion; half: number; up: Vector3; hull: number[][] }

function solidOf(b: PileBrick): Solid {
  const q = new Quaternion(...(b.q as [number, number, number, number]))
  const c = new Vector3(...(b.p as [number, number, number]))
  const half = length(b.t) / 2
  const hull: number[][] = []
  for (const x of [-half, half]) for (const y of [0, 1.2]) for (const z of [-1, 1]) {
    hull.push(new Vector3(x, y, z).applyQuaternion(q).add(c).toArray())
  }
  return { c, q, inv: q.clone().invert(), half, up: UP.clone().applyQuaternion(q), hull }
}

/** Do two bricks overlap when seen from above? */
function covers(a: Solid, b: Solid) {
  const axes: [number, number][] = []
  for (const s of [a, b]) for (const v of [[1, 0, 0], [0, 1, 0], [0, 0, 1]]) {
    const w = new Vector3(...(v as [number, number, number])).applyQuaternion(s.q)
    const n = Math.hypot(w.x, w.z)
    if (n > 0.05) axes.push([w.x / n, w.z / n], [-w.z / n, w.x / n])
  }
  return axes.every(([x, z]) => {
    const pa = a.hull.map((p) => p[0] * x + p[2] * z), pb = b.hull.map((p) => p[0] * x + p[2] * z)
    return Math.min(...pa) < Math.max(...pb) - 0.3 && Math.min(...pb) < Math.max(...pa) - 0.3
  })
}

/** Which brick each arm places, in the order they are picked up. */
export function buildQueue() {
  const slots = nameSlots()
  return ARMS.flatMap((spec, arm) => {
    let turn = 0
    return spec.letters.flatMap((letter) => {
      const mine = slots.filter((s) => s.letter === letter)
      return orderLetter(mine, spec.side < 0 ? -0.4 : Math.PI + 0.4).map((o) => ({ ...o, arm, turn: turn++ }))
    })
  }).sort((a, b) => a.turn + ARMS[a.arm].phase - b.turn - ARMS[b.arm].phase)
}

/** `luck` returns a number from 0 to 1. Varying it explores different choices. */
export function planGrasps(pile: PileBrick[], pileZ: number, luck: () => number = () => 0) {
  const solids = pile.map(solidOf)
  const near = solids.map((s, i) => solids.map((_, j) => j).filter((j) => j !== i && solids[j].c.distanceTo(s.c) < 9))
  const above = solids.map((s, i) => near[i].filter((j) => solids[j].c.y + solids[j].up.y * 0.6 > s.c.y + s.up.y * 0.6 && covers(s, solids[j])))
  const free = new Set(pile.map((_, i) => i))

  const queue = buildQueue()
  const tool = TOOLS.claw
  /** finger points inside another brick, for each grasp */
  const touches: number[] = []
  const report = { blocked: 0, brushing: 0, crossed: 0, steepest: 1 }
  const grasps = queue.map(({ slot, holds: ways, arm, turn }, n): Grasp => {
    const rig = rigFor(ARMS[arm])
    const [inner, outer] = ARMS[arm].zone
    const wristOf = (tip: Vector3, tq: Quaternion) => new Vector3(0, TOOL, 0).applyQuaternion(tq).add(tip)
    let best: { cost: number; grasp: Grasp; buried: number; touch: number; steep: number } | null = null

    const places = ways.flatMap((w) => [0, 1].map((flip) => {
      // A brick looks the same turned half way round, so both are allowed.
      const rest = yaw((slot.vertical ? QUARTER : 0) + flip * Math.PI)
      const base = (slot.vertical ? QUARTER : 0) + flip * Math.PI
      const quarter = ((Math.round((w.heading - base) / QUARTER) % 4) + 4) % 4
      const along = flip ? -w.along : w.along
      const wrist = wristOf(holdPoint(along, tool).applyQuaternion(rest).add(new Vector3(slot.x, 0, slot.z)),
        rest.clone().multiply(holdRotation(quarter, tool)))
      const pose = solve(rig, wrist.x, wrist.y, wrist.z)
      const cost = Math.abs(wrap(w.heading - pose.shoulder - pose.elbow)) + Math.abs(along) * 0.15
      return { rest, flip, quarter, along, cost, ok: slack(rig, wrist.x, wrist.y, wrist.z) > 0.5 }
    })).filter((p) => p.ok).sort((a, b) => a.cost - b.cost).slice(0, 8)

    for (const i of free) {
      if (pile[i].t !== slot.type) continue
      const s = solids[i]
      if (s.up.y < 0.7) continue // on its side or upside down
      const buried = above[i].filter((j) => free.has(j)).length
      const out = s.c.x * rig.side
      const wrongSide = Math.max(0, inner - 0.8 - out, out - outer - 1.5)
      const fancy = luck() * 5 + (pile[i].n === n ? 0 : pile[i].n === undefined ? 10 : 30)
      const lift = s.c.clone().setZ(s.c.z + pileZ)
      for (const p of places) {
        const tq = s.q.clone().multiply(holdRotation(p.quarter, tool))
        const tip = holdPoint(p.along, tool).applyQuaternion(s.q).add(lift)
        const wrist = wristOf(tip, tq)
        if (wrist.y < tip.y + TOOL * 0.55 || slack(rig, wrist.x, wrist.y, wrist.z) < 0.5) continue
        const pose = solve(rig, wrist.x, wrist.y, wrist.z)
        const point = new Vector3(1, 0, 0).applyQuaternion(tq)
        const bend = Math.abs(wrap(Math.atan2(-point.z, point.x) - pose.shoulder - pose.elbow))
        // Count finger points that would be inside another brick, or below the plate.
        let touch = 0
        for (const o of [1.12, -1.12, 1.6, -1.6]) for (const u of [0.05, 0.7, 1.4, 2.2]) for (const w of [-0.3, 0.3]) {
          const v = new Vector3(w, u, o).applyQuaternion(tq).add(tip)
          if (v.y < 0.05) touch += 0.5
          v.z -= pileZ
          for (const j of near[i]) {
            if (!free.has(j)) continue
            const l = v.clone().sub(solids[j].c).applyQuaternion(solids[j].inv)
            if (Math.abs(l.x) < solids[j].half && l.y > 0 && l.y < 1.2 && Math.abs(l.z) < 1) { touch++; break }
          }
        }
        const cost = buried * 40 + touch * 1.5 + wrongSide * 25 + p.cost + bend + (1 - s.up.y) * 3 + fancy + luck() * 3
        if (!best || cost < best.cost) {
          best = { cost, buried, touch, steep: s.up.y, grasp: { slot, arm, turn, brick: i, rest: (slot.vertical ? 1 : 0) + p.flip * 2, quarter: p.quarter, along: p.along } }
        }
      }
    }
    if (!best) throw new Error(`No reachable ${slot.type} left in the pile`)
    if (best.buried) report.blocked++
    if (solids[best.grasp.brick].c.x * rig.side < 2) report.crossed++
    if (best.touch > 2) report.brushing++
    report.steepest = Math.min(report.steepest, best.steep)
    touches.push(best.touch)
    free.delete(best.grasp.brick)
    return best.grasp
  })
  return { grasps, report, touches }
}
