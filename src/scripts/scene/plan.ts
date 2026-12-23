// Turns the list of grasps into motion. Everything is a pure function of time, so the
// scene can be paused, scrubbed or skipped.
import { Matrix4, Quaternion, Vector3 } from 'three'
import { ARMS, REST_BASE, TOOL, TOOLS, UPPER, blend, locate, rigFor, solve, type Pose, type Rig, type ToolName } from './arm.ts'
import { holdPoint, holdRotation, type Grasp, type PileBrick } from './grasp.ts'

export type { PileBrick }

/** Seconds for one arm to fetch and place one brick. Change this to change the pace. */
export const CYCLE = 0.68
/** how far up the screen the middle of the pile is */
export const PILE_Z = -23
export const LEAD_IN = 0.4
export const LEAD_OUT = 0.55
/** How one cycle is shared out. The rest is the two swings. */
const GRIP = 0.12, RELEASE = 0.08
/** Finger angles, radians */
const WIDE = 0.15, NARROW = 0.06

export interface Trip {
  grasp: Grasp
  from: Vector3
  toQ: Quaternion
  fromQ: Quaternion
  to: Vector3
  /** sets off, arrives at the brick, has hold of it, arrives at the slot, has let go */
  start: number
  reach: number
  held: number
  down: number
  gone: number
}
interface Stop { pose: Pose; wrist: Vector3; q: Quaternion }

const clamp = (v: number) => Math.min(1, Math.max(0, v))
const smooth = (v: number) => { v = clamp(v); return v * v * v * (v * (v * 6 - 15) + 10) }
const mix = (a: number, b: number, t: number) => a + (b - a) * t

export class BuildPlan {
  /** each arm's trips, in order */
  trips: Trip[][] = ARMS.map(() => [])
  moves: Trip[] = []
  loose: PileBrick[] = []
  duration: number
  private tool: ToolName = 'claw'
  private shoulderX = REST_BASE
  private parked: Stop[] = []
  private stops = new Map<Trip, { pick: Stop; place: Stop }>()

  private pile: PileBrick[]
  private pileZ: number

  constructor(pile: PileBrick[], grasps: Grasp[], pileZ: number) {
    this.pile = pile
    this.pileZ = pileZ
    const used = new Set(grasps.map((g) => g.brick))
    this.loose = pile.filter((_, i) => !used.has(i))
    for (const grasp of grasps) {
      const trip = this.schedule(grasp, this.trips[grasp.arm].at(-1))
      this.trips[grasp.arm].push(trip)
      this.moves.push(trip)
    }
    this.duration = Math.max(0, ...this.moves.map((m) => m.gone)) + LEAD_OUT
  }

  /** When a trip happens, given the one before it on the same arm. */
  schedule(grasp: Grasp, before?: Trip): Trip {
    const b = this.pile[grasp.brick]
    // Each arm starts at a different point in the cycle, so they don't all move together.
    const start = before?.gone ?? LEAD_IN + ARMS[grasp.arm].phase * CYCLE
    const swing = (1 - GRIP - RELEASE) / 2
    const reach = start + swing * CYCLE + (grasp.wait ?? 0)
    const held = reach + GRIP * CYCLE
    const down = held + swing * CYCLE
    return {
      grasp, start,
      from: new Vector3(b.p[0], b.p[1], b.p[2] + this.pileZ),
      fromQ: new Quaternion(...(b.q as [number, number, number, number])),
      to: new Vector3(grasp.slot.x, 0, grasp.slot.z),
      toQ: new Quaternion().setFromAxisAngle(new Vector3(0, 1, 0), grasp.rest * Math.PI / 2),
      reach, held, down, gone: down + RELEASE * CYCLE,
    }
  }

  /**
   * Keep the shoulders off screen, whatever the window shape. On wide windows only the hidden end
   * of the upper arm moves out, so everything that matters looks and works the same everywhere.
   */
  setView(halfWidth: number) {
    this.shoulderX = Math.max(REST_BASE, halfWidth + 12)
  }
  setTool(tool: ToolName) {
    this.tool = tool
    this.stops.clear()
    this.parked = []
  }
  rig(arm: number) { return rigFor(ARMS[arm]) }

  /** Arm position for holding a brick that sits at p with rotation q. */
  private hold(rig: Rig, g: Grasp, p: Vector3, q: Quaternion): Stop {
    const tool = TOOLS[this.tool]
    const tq = q.clone().multiply(holdRotation(g.quarter, tool))
    const wrist = holdPoint(this.tool === 'claw' ? g.along : 0, tool).applyQuaternion(q).add(p)
      .add(new Vector3(0, TOOL, 0).applyQuaternion(tq))
    return { pose: solve(rig, wrist.x, wrist.y, wrist.z), wrist, q: tq }
  }

  private stopsFor(trip: Trip) {
    let s = this.stops.get(trip)
    if (!s) {
      const rig = this.rig(trip.grasp.arm)
      s = { pick: this.hold(rig, trip.grasp, trip.from, trip.fromQ), place: this.hold(rig, trip.grasp, trip.to, trip.toQ) }
      this.stops.set(trip, s)
    }
    return s
  }

  /** Where one arm is at time t. */
  arm(arm: number, t: number) {
    const rig = this.rig(arm)
    const { side } = rig
    const trips = this.trips[arm]
    const parked = this.parked[arm] ??= (() => {
      // Upper arms leave high and over the top, lower arms out to the side.
      const high = rig.elbowY > 25
      const wrist = new Vector3(side * (REST_BASE - 6), high ? 24 : 14, high ? -44 : 4)
      const lean = new Quaternion().setFromAxisAngle(new Vector3(0, 0, 1), TOOLS[this.tool].lean)
      const q = new Quaternion().setFromAxisAngle(new Vector3(0, 1, 0), side < 0 ? -0.3 : Math.PI + 0.3).multiply(lean)
      return { pose: solve(rig, wrist.x, wrist.y, wrist.z), wrist, q }
    })()

    let a = parked, b = parked, t0 = 0, t1 = 1, open = WIDE
    const i = trips.findIndex((tr) => t < tr.gone)
    const trip = trips[i]
    if (!trip) {
      const last = trips[trips.length - 1]
      a = this.stopsFor(last).place
      t0 = last.gone
      t1 = last.gone + LEAD_OUT * 0.95
      open = mix(NARROW, WIDE, smooth((t - t0) / 0.3))
    } else {
      const { pick, place } = this.stopsFor(trip)
      if (t < trip.reach) {
        const before = trips[i - 1]
        a = before ? this.stopsFor(before).place : parked
        b = pick
        t0 = trip.start - (before ? 0 : LEAD_IN * 0.9)
        t1 = trip.reach
        open = before ? mix(NARROW, WIDE, smooth((t - t0) / (t1 - t0) / 0.5)) : WIDE
      } else if (t < trip.down) {
        a = pick
        b = place
        t0 = trip.held
        t1 = trip.down
        open = WIDE * (1 - smooth((t - trip.reach) / (trip.held - trip.reach)))
      } else {
        a = b = place
        open = NARROW * smooth((t - trip.down) / (trip.gone - trip.down))
      }
    }

    const u = clamp((t - t0) / (t1 - t0))
    // Straight up, swing across, straight down. The ends stay vertical so bricks and fingers
    // slide past their neighbours, and the middle is rounded off so the arm never stops dead.
    const swing = smooth((u - 0.2) / 0.6)
    const travel = Math.max(a.wrist.y, b.wrist.y) + 3.6
    const y = a === b ? a.wrist.y
      : a.wrist.y + (travel - a.wrist.y) * smooth(u / 0.42) + (b.wrist.y - travel) * smooth((u - 0.58) / 0.42)
    const pose = blend(a.pose, b.pose, swing)
    const at = locate(rig, pose, y)
    // Rising and falling changes the forearm's flat length, so solve again for the exact spot.
    const level = locate(rig, pose, mix(a.wrist.y, b.wrist.y, swing))
    const exact = solve(rig, level.wx, at.wy, level.wz)
    const q = a.q.clone().slerp(b.q, swing)
    const now = locate(rig, exact, at.wy)
    // The upper arm hangs off the elbow and points back to the shoulder.
    const shoulder = Math.atan2(rig.baseZ - now.ez, now.ex - side * this.shoulderX)
    const back = UPPER * rig.scale
    return { ...now, rig, shoulder, sx: now.ex - back * Math.cos(shoulder), sz: now.ez + back * Math.sin(shoulder), q, open, trip, holding: !!trip && t >= trip.held && t < trip.down }
  }

  /** Position of a brick at time t: in the pile, in the gripper, or in the name. */
  brick(m: Trip, t: number, out: Matrix4) {
    const one = new Vector3(1, 1, 1)
    if (t <= m.held) return out.compose(m.from, m.fromQ, one)
    if (t >= m.down) return out.compose(m.to, m.toQ, one)
    const tool = TOOLS[this.tool]
    const a = this.arm(m.grasp.arm, t)
    // Held rigidly: undo the grip to get from the tool back to the brick.
    const q = a.q.clone().multiply(holdRotation(m.grasp.quarter, tool).invert())
    const tip = new Vector3(0, -TOOL, 0).applyQuaternion(a.q).add(new Vector3(a.wx, a.wy, a.wz))
    const p = tip.sub(holdPoint(this.tool === 'claw' ? m.grasp.along : 0, tool).applyQuaternion(q))
    return out.compose(p, q, one)
  }
}
