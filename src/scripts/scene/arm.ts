// Kinematics for the arms. Seen from above, the elbow swings out sideways. Seen from the
// side, the forearm dips from the elbow. The wrist can point the tool in any direction.

export const UPPER = 38
export const FORE = 30
export const REST_BASE = 54
/** wrist to tool tip */
export const TOOL = 11

export interface ArmSpec {
  /** -1 enters from the left, 1 from the right */
  side: number
  /** how far down the screen the shoulder is */
  baseZ: number
  /** elbow height. The arms work on two levels, so one can pass over another */
  elbowY: number
  /** how big the arm is, compared to the model */
  size: number
  /** the part of the pile it picks from, measured outward from the middle */
  zone: [number, number]
  /** letters it builds, in order */
  letters: number[]
  /** where in the cycle it starts, 0 to 1 */
  phase: number
}
export const ARMS: ArmSpec[] = [
  { side: -1, baseZ: -23.32, elbowY: 29, size: 1.192, zone: [3.4, 11.7], letters: [2, 7, 1], phase: 0.009 },
  { side: 1, baseZ: -22.82, elbowY: 36.6, size: 1.087, zone: [3.4, 11.7], letters: [9, 3, 8], phase: 0.77 },
  { side: -1, baseZ: 19.14, elbowY: 18.03, size: 0.91, zone: [12.7, 22], letters: [0, 5, 6], phase: 0.634 },
  { side: 1, baseZ: 21.05, elbowY: 13.69, size: 0.949, zone: [12.7, 22], letters: [11, 10, 4], phase: 0 },
]

export type ToolName = 'claw' | 'vacuum'
export interface Tool {
  /** how far the tool leans over, so it isn't hidden under the wrist from above */
  lean: number
  /** height on the brick where the tip holds it */
  grip: number
}
export const TOOLS: Record<ToolName, Tool> = {
  claw: { lean: 0.62, grip: 0.5 },
  vacuum: { lean: 0.22, grip: 1.42 },
}

export interface Pose {
  /** angle of the upper arm, radians, counter-clockwise from above */
  shoulder: number
  /** angle of the forearm relative to the upper arm */
  elbow: number
}

export interface Rig { baseX: number; baseZ: number; elbowY: number; scale: number; side: number }

/** An arm's fixed measurements. */
export function rigFor(spec: ArmSpec): Rig {
  return { side: spec.side, baseX: spec.side * REST_BASE, baseZ: spec.baseZ, elbowY: spec.elbowY, scale: spec.size }
}

/** Forearm length as seen from above when the wrist is at height y. */
const flat = (rig: Rig, y: number) => Math.sqrt((FORE * rig.scale) ** 2 - (rig.elbowY - y) ** 2)

/** How much reach is left over with the wrist at (x, y, z). Negative means out of range. */
export function slack(rig: Rig, x: number, y: number, z: number) {
  return UPPER * rig.scale + flat(rig, y) - Math.hypot(x - rig.baseX, z - rig.baseZ)
}

/** Joint angles that put the wrist at (x, y, z). */
export function solve(rig: Rig, x: number, y: number, z: number): Pose {
  const a = UPPER * rig.scale
  const b = flat(rig, y)
  const dx = x - rig.baseX
  const dy = rig.baseZ - z
  // Stay between fully folded and fully stretched.
  const d = Math.max(Math.abs(a - b) + 0.001, Math.min(Math.hypot(dx, dy), a + b - 0.001))
  // Elbows point up the screen, away from the name.
  const elbow = rig.side * (Math.PI - Math.acos((a * a + b * b - d * d) / (2 * a * b)))
  return { shoulder: Math.atan2(dy, dx) - Math.atan2(b * Math.sin(elbow), a + b * Math.cos(elbow)), elbow }
}

/** Where the elbow and wrist end up for a set of joint angles, with the wrist at height y. */
export function locate(rig: Rig, p: Pose, y: number) {
  const b = flat(rig, y)
  const ex = rig.baseX + UPPER * rig.scale * Math.cos(p.shoulder)
  const ez = rig.baseZ - UPPER * rig.scale * Math.sin(p.shoulder)
  const heading = p.shoulder + p.elbow
  return {
    ex, ez, heading, pitch: Math.atan2(rig.elbowY - y, b),
    wx: ex + b * Math.cos(heading), wy: y, wz: ez - b * Math.sin(heading),
  }
}

/** Blend two poses the short way round, so the wrist swings in an arc like a real arm. */
export function blend(a: Pose, b: Pose, t: number): Pose {
  const turn = Math.atan2(Math.sin(b.shoulder - a.shoulder), Math.cos(b.shoulder - a.shoulder))
  return { shoulder: a.shoulder + turn * t, elbow: a.elbow + (b.elbow - a.elbow) * t }
}
