// Works out the whole build ahead of time: who places which brick, and when.
// Everything is a pure function of time, so the scene can be paused, scrubbed or skipped.
import { Matrix4, Quaternion, Vector3 } from 'three'
import { REST_BASE, TILT, blend, locate, solve, type Arm, type Pose, type ToolName } from './arm.ts'
import { nameSlots, type BrickType } from './letters.ts'

export interface PileBrick { t: string; p: number[]; q: number[] }

interface Move {
  type: BrickType
  from: Vector3
  fromQ: Quaternion
  to: Vector3
  toQ: Quaternion
  letter: number
  start: number
  end: number
  /** -1 left arm, 1 right arm, 0 follows an arm on its own */
  arm: number
}
interface Trip { pick: number; place: number; move: Move }

export const BRICK_H = 1.2
const HOVER = 5.2
const FIRST_PICK = 0.75
const LAST_PLACE = 6.1
export const DURATION = 7
/** letters in the order each arm builds them */
const ORDER = { '-1': [0, 1, 2, 5, 6, 7], '1': [4, 3, 11, 10, 9, 8] }
const UP = new Vector3(0, 1, 0)

const clamp = (v: number) => Math.min(1, Math.max(0, v))
const smooth = (v: number) => { v = clamp(v); return v * v * v * (v * (v * 6 - 15) + 10) }
const yaw = (a: number) => new Quaternion().setFromAxisAngle(UP, a)

export class BuildPlan {
  moves: Move[] = []
  loose: PileBrick[] = []
  trips: Record<number, Trip[]> = { [-1]: [], 1: [] }
  baseX = REST_BASE
  baseZ = 14
  tool: ToolName = 'claw'

  constructor(pile: PileBrick[], pileZ: number) {
    const slots = nameSlots()
    const stock = [...pile].sort((a, b) => b.p[1] - a.p[1])
    const byLetter = new Map<number, typeof slots>()
    slots.forEach((s) => byLetter.set(s.letter, [...(byLetter.get(s.letter) ?? []), s]))

    for (const side of [-1, 1]) {
      // Two trips per letter. Each round trip is quicker than the last, down to a floor.
      const letters = ORDER[side as -1 | 1]
      const count = letters.length * 2
      const weights = Array.from({ length: count }, (_, i) => Math.max(0.42, 0.8 ** i))
      const total = weights.reduce((a, b) => a + b, 0)
      let clock = FIRST_PICK - 0.42
      const span = LAST_PLACE - 0.18 - (FIRST_PICK - 0.42)
      letters.forEach((letter, li) => {
        const all = byLetter.get(letter)!
        const carried = [all[0], all[all.length - 1]]
        const followers = all.slice(1, -1)
        const places: number[] = []
        carried.forEach((slot, k) => {
          const round = (weights[li * 2 + k] / total) * span
          // The right arm runs half a cycle behind, so one places while the other picks.
          const lag = side === 1 ? round / 2 : 0
          const pick = clock + lag + round * 0.42
          const place = clock + lag + round * 0.93
          clock += round
          places.push(place)
          const move = this.assign(slot, stock, side, pileZ)
          Object.assign(move, { start: pick, end: place, arm: side })
          this.trips[side].push({ pick, place, move })
        })
        // The rest of the letter streams in between the arm's two placements.
        followers.forEach((slot, i) => {
          const move = this.assign(slot, stock, side, pileZ)
          const end = places[0] + (places[1] - places[0]) * ((i + 1) / (followers.length + 1))
          Object.assign(move, { start: Math.max(0.9, end - 0.62), end, arm: 0 })
        })
      })
    }
    this.loose = stock
  }

  private assign(slot: ReturnType<typeof nameSlots>[number], stock: PileBrick[], side: number, pileZ: number): Move {
    // Highest free brick of the right size on this arm's half of the pile.
    const fits = (b: PileBrick) => b.t === slot.type
    let i = stock.findIndex((b) => fits(b) && b.p[0] * side > 2.5)
    if (i < 0) i = stock.findIndex(fits)
    if (i < 0) throw new Error(`The pile ran out of ${slot.type}`)
    const [b] = stock.splice(i, 1)
    const fromQ = new Quaternion(...(b.q as [number, number, number, number]))
    // Both ends of a brick look the same, so turn whichever way is shorter.
    const turns = [0, Math.PI].map((a) => yaw(a + (slot.vertical ? Math.PI / 2 : 0)))
    const toQ = turns.sort((p, q) => fromQ.angleTo(p) - fromQ.angleTo(q))[0]
    const move: Move = {
      type: slot.type, letter: slot.letter, fromQ, toQ,
      from: new Vector3(b.p[0], b.p[1], b.p[2] + pileZ),
      to: new Vector3(slot.x, 0, slot.z),
      start: 0, end: 0, arm: 0,
    }
    this.moves.push(move)
    return move
  }

  /** Keep the shoulders off screen, whatever the window shape. */
  setView(halfWidth: number) {
    this.baseX = Math.max(REST_BASE, halfWidth + 9)
  }

  private rig(side: number): Arm {
    return { side, baseX: side * this.baseX, baseZ: this.baseZ, scale: this.baseX / REST_BASE, tilt: TILT[this.tool] }
  }

  /** Where one arm is at time t. */
  arm(side: number, t: number) {
    const rig = this.rig(side)
    const trips = this.trips[side]
    const stop = (time: number, x: number, y: number, z: number, brick: number | null) => {
      const pose = solve(rig, x, y, z)
      // Square the tool to the brick. It grips studs, so any quarter turn will do.
      const off = brick === null ? 0 : brick - (pose.shoulder + pose.elbow)
      return { t: time, pose, y, roll: Math.atan2(Math.sin(4 * off), Math.cos(4 * off)) / 4 }
    }
    const away = [side * (this.baseX - 1), HOVER, -26] as const
    const stops = [stop(trips[0].pick - 0.62, ...away, null)]
    for (const { pick, place, move } of trips) {
      const top = new Vector3(0, BRICK_H, 0).applyQuaternion(move.fromQ).add(move.from)
      stops.push(stop(pick, move.from.x, Math.max(top.y, move.from.y + 0.6), move.from.z, this.heading(move.fromQ)))
      stops.push(stop(place, move.to.x, BRICK_H, move.to.z, this.heading(move.toQ)))
    }
    stops.push(stop(stops[stops.length - 1].t + 0.75, ...away, null))

    let i = stops.findIndex((s) => s.t > t)
    if (i < 0) i = stops.length
    const a = stops[Math.max(0, i - 1)]
    const b = stops[Math.min(stops.length - 1, i)]
    const u = clamp((t - a.t) / Math.max(1e-6, b.t - a.t))
    // Rise, swing, then drop: the swing waits for the lift, like a real pick-and-place cycle.
    const swing = smooth((u - 0.12) / 0.76)
    const hover = Math.max(HOVER, a.y + 1.2, b.y + 1.2) + 1.2
    const y = a.y + (hover - a.y) * smooth(u / 0.34) + (b.y - hover) * smooth((u - 0.7) / 0.3)
    const busy = trips.some((tr) => t >= tr.pick && t < tr.place)
    // Fingers open ahead of a pick and just after a release.
    const gap = trips.reduce((g, tr) => Math.min(g, Math.abs(t - tr.pick), Math.abs(t - tr.place)), 1)
    return {
      ...locate(rig, blend(a.pose, b.pose, swing), y),
      shoulder: blend(a.pose, b.pose, swing).shoulder,
      roll: a.roll + (b.roll - a.roll) * swing,
      open: busy ? 0 : Math.min(1, gap / 0.07),
      scale: rig.scale,
    }
  }

  /** Direction a brick's long side points, seen from above. */
  private heading(q: Quaternion) {
    const v = new Vector3(1, 0, 0).applyQuaternion(q)
    return Math.atan2(-v.z, v.x)
  }

  /** Position of a travelling brick at time t. */
  brick(m: Move, t: number, out: Matrix4) {
    const u = clamp((t - m.start) / (m.end - m.start))
    const pos = new Vector3()
    const q = new Quaternion()
    if (u <= 0) {
      pos.copy(m.from)
      q.copy(m.fromQ)
    } else if (u >= 1) {
      // A quick press into the studs, then a tiny rebound.
      const s = (t - m.end) / 0.16
      pos.copy(m.to)
      if (s < 1) pos.y += Math.sin(s * Math.PI) * 0.07 * (1 - s)
      q.copy(m.toQ)
    } else if (m.arm) {
      const a = this.arm(m.arm, t)
      const level = smooth(u / 0.45)
      q.slerpQuaternions(m.fromQ, m.toQ, level)
      // Hang from the gripper, easing out of however the brick was lying.
      const start = this.arm(m.arm, m.start)
      const slack = new Vector3(start.x, start.y, start.z).sub(m.from).multiplyScalar(1 - level)
      pos.set(a.x, a.y - BRICK_H * level, a.z).sub(slack)
    } else {
      const s = smooth(u)
      pos.lerpVectors(m.from, m.to, s)
      pos.y += Math.sin(Math.PI * Math.min(1, u * 1.02)) * 5.5 * (1 - 0.35 * u)
      q.slerpQuaternions(m.fromQ, m.toQ, smooth(u * 1.25))
    }
    return out.compose(pos, q, new Vector3(1, 1, 1))
  }
}
