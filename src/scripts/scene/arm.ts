// Kinematics for the arms. Seen from above, the elbow swings out sideways. Seen from the
// side, the forearm dips from the elbow so the tool can reach down.

export const UPPER = 38
export const FORE = 30
export const REST_BASE = 54
export const ELBOW_Y = 15
/** wrist to tool tip */
export const TOOL = 11

export type ToolName = 'claw' | 'vacuum'
/** How far each tool leans forward, so it isn't hidden under the wrist from above. */
export const TILT: Record<ToolName, number> = { claw: 0.86, vacuum: 0.5 }

export interface Pose {
  /** angle of the upper arm, radians, counter-clockwise from above */
  shoulder: number
  /** angle of the forearm relative to the upper arm */
  elbow: number
}

export interface Arm { baseX: number; baseZ: number; scale: number; side: number; tilt: number }

/** Forearm plus leaning tool, as one straight length seen from above, with the tip at height y. */
function reach(arm: Arm, y: number) {
  const drop = ELBOW_Y - (y + TOOL * Math.cos(arm.tilt))
  const fore = Math.sqrt((FORE * arm.scale) ** 2 - drop * drop)
  return { drop, fore, total: fore + TOOL * Math.sin(arm.tilt) }
}

/** Joint angles that put the tool tip at (x, y, z). */
export function solve(arm: Arm, x: number, y: number, z: number): Pose {
  const a = UPPER * arm.scale
  const b = reach(arm, y).total
  const dx = x - arm.baseX
  const dy = arm.baseZ - z
  const d = Math.min(Math.hypot(dx, dy), a + b - 0.001)
  // Elbows point up the screen, away from the name.
  const elbow = arm.side * (Math.PI - Math.acos((a * a + b * b - d * d) / (2 * a * b)))
  return { shoulder: Math.atan2(dy, dx) - Math.atan2(b * Math.sin(elbow), a + b * Math.cos(elbow)), elbow }
}

/** Where everything ends up for a set of joint angles, with the tip at height y. */
export function locate(arm: Arm, p: Pose, y: number) {
  const { drop, fore, total } = reach(arm, y)
  const ex = arm.baseX + UPPER * arm.scale * Math.cos(p.shoulder)
  const ez = arm.baseZ - UPPER * arm.scale * Math.sin(p.shoulder)
  const heading = p.shoulder + p.elbow
  return {
    ex, ez, heading, pitch: Math.atan2(drop, fore),
    x: ex + total * Math.cos(heading), y, z: ez - total * Math.sin(heading),
  }
}

/** Blend two poses the short way round, so the tool swings in an arc like a real arm. */
export function blend(a: Pose, b: Pose, t: number): Pose {
  const turn = Math.atan2(Math.sin(b.shoulder - a.shoulder), Math.cos(b.shoulder - a.shoulder))
  return { shoulder: a.shoulder + turn * t, elbow: a.elbow + (b.elbow - a.elbow) * t }
}
