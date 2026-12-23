// Measures the space between arms, for planning. The site itself doesn't load this.
import { Vector3 } from 'three'
import { TOOL, TOOLS } from './arm.ts'
import { holdRotation } from './grasp.ts'
import { PILE_Z, type BuildPlan } from './plan.ts'

/** A straight piece of arm, from a to b, with a radius at each end */
export interface Limb { a: Vector3; b: Vector3; ra: number; rb: number }

/** An arm at time t as a few thick lines, including any brick it is carrying. */
export function limbs(plan: BuildPlan, arm: number, t: number): Limb[] {
  const p = plan.arm(arm, t)
  const s = p.rig.scale
  const elbow = new Vector3(p.ex, p.rig.elbowY, p.ez)
  const wrist = new Vector3(p.wx, p.wy, p.wz)
  const down = new Vector3(0, -TOOL, 0).applyQuaternion(p.q)
  const tip = down.clone().add(wrist)
  const out: Limb[] = [
    { a: new Vector3(p.sx, p.rig.elbowY, p.sz), b: elbow, ra: 3.6 * s, rb: 3.6 * s },
    { a: elbow, b: wrist, ra: 2.9 * s, rb: 2.2 * s },
    { a: wrist, b: tip, ra: 2.2, rb: 1.4 },
  ]
  if (p.holding && p.trip) {
    const half = Number(p.trip.grasp.slot.type.slice(-1)) / 2 - 1
    const along = new Vector3(half, 0, 0).applyQuaternion(p.q.clone().multiply(holdRotation(p.trip.grasp.quarter, TOOLS.claw).invert()))
    out.push({ a: tip.clone().add(along), b: tip.clone().sub(along), ra: 1.2, rb: 1.2 })
  }
  return out
}

const clamp = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v)

/** Smallest gap between the surfaces of two arms, counting only what is on screen. */
export function gap(one: Limb[], two: Limb[], halfWidth: number, top: number) {
  let least = 99
  for (const p of one) for (const q of two) {
    const px = p.b.x - p.a.x, py = p.b.y - p.a.y, pz = p.b.z - p.a.z
    const qx = q.b.x - q.a.x, qy = q.b.y - q.a.y, qz = q.b.z - q.a.z
    const rx = p.a.x - q.a.x, ry = p.a.y - q.a.y, rz = p.a.z - q.a.z
    const a = px * px + py * py + pz * pz + 1e-9, e = qx * qx + qy * qy + qz * qz + 1e-9
    const f = qx * rx + qy * ry + qz * rz, c = px * rx + py * ry + pz * rz, b = px * qx + py * qy + pz * qz
    const den = a * e - b * b
    let u = den > 1e-6 ? clamp((b * f - c * e) / den) : 0
    let v = (b * u + f) / e
    if (v < 0 || v > 1) { v = clamp(v); u = clamp((b * v - c) / a) }
    const x1 = p.a.x + px * u, z1 = p.a.z + pz * u, x2 = q.a.x + qx * v, z2 = q.a.z + qz * v
    if (Math.min(Math.abs(x1), Math.abs(x2)) > halfWidth + 3 || Math.max(z1, z2) < top - 4) continue
    const d = Math.hypot(x1 - x2, p.a.y + py * u - q.a.y - qy * v, z1 - z2)
    least = Math.min(least, d - p.ra - (p.rb - p.ra) * u - q.ra - (q.rb - q.ra) * v)
  }
  return least
}

/**
 * What to plan for: half the visible width, top edge, and where the pile sits. Every window shape
 * uses the same motion. A phone just sees less of the sides.
 */
export const VIEWS = [{ name: 'laptop', half: 47, top: -30, pileZ: PILE_Z }]
